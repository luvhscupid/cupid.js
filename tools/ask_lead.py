"""One message to Lead from a script, inside a hard total for the whole try. Paid by the plan the user is signed in with, never by a key.

    python ask_lead.py <the app's folder> <a file with the user's words> [--new-try 1.40]

The answer is printed and kept in answer.txt beside the app's folder, next to lead.json, which holds what was spent.
Everything counts: each call to Lead, and the roles' whole share from the start, used or not. It refuses a call that could pass
the total. --new-try starts a new total, only after the user agreed to one. What the team already did for the app stays."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

TOTAL, ROLES = 1.40, 0.50    # the whole try, and the roles' share of it
LAST_ANSWER = 0.22           # Claude Code checks its budget after an answer. This is the most one more can cost: 100,000 tokens read again,
                             # 10,000 new ones, 6,000 written, at Opus 5.6's list price
WARM, COLD = 0.20, 0.42      # what a call needs to be worth starting. After an hour the whole chat is paid for again, about $0.40
SRC = Path(__file__).resolve().parent.parent / "src"


def stop(why: str) -> None:
    print(f"STOP. {why} Tell the user.", flush=True)
    raise SystemExit(1)


def plan_only() -> dict:
    """The user's settings without anything that would bill a key, another account or a cloud provider."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_")) and k.upper() != "CLAUDE_PROJECT_DIR"}


def main() -> None:
    for out in (sys.stdout, sys.stderr):
        out.reconfigure(encoding="utf-8", errors="replace")  # Windows: a check mark in a piped answer would crash the print
    app, words = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).read_bytes()
    words = words.decode("utf-16" if words[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")  # PowerShell writes either
    note_file, out_there = app.parent / "lead.json", app.parent / "lead-open.txt"
    if not app.is_dir() or not words.strip():
        stop(f"{app} isn't there, or the file with the words is empty. Nothing was started.")

    claude, env = os.environ.get("CLAUDE") or shutil.which("claude") or "claude", plan_only()
    try:
        version = subprocess.run([claude, "--version"], capture_output=True, env=env, cwd=app).stdout.decode("utf-8", "replace")
        login = json.loads(subprocess.run([claude, "auth", "status"], capture_output=True, env=env, cwd=app).stdout.decode("utf-8", "replace"))
        old = tuple(map(int, re.search(r"(\d+)\.(\d+)\.(\d+)", version).groups())) < (2, 1, 277)
        paid = login["authMethod"] in ("claude.ai", "oauth_token") and login.get("apiProvider", "firstParty") == "firstParty"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        stop(f"I can't tell which Claude Code this is or what would pay for it ({type(e).__name__}: {e}). Nothing was started.")
    if old:
        stop(f"Claude Code {version.strip()} is older than 2.1.277 and reports a longer chat's cost another way. Nothing was started.")
    if not paid:
        stop(f"Claude Code isn't signed in with a plan here (it says {login['authMethod']}), so this could bill real money. Nothing was started.")

    if "--new-try" in sys.argv:
        total = float(sys.argv[sys.argv.index("--new-try") + 1])
        for f in (note_file, out_there):
            if f.exists():
                f.replace(f.with_name(f"{f.stem}-until-{time.strftime('%Y%m%d-%H%M%S')}{f.suffix}"))
        sys.path.insert(0, str(SRC / "lib"))
        from store import load_record
        note = {"total": total, "before": load_record(app).get("ever", 0), "spent": 0, "session": "", "last": 0}
    elif note_file.is_file():
        note = json.loads(note_file.read_text(encoding="utf-8"))
    else:
        note = {"total": TOTAL, "before": 0, "spent": 0, "session": "", "last": 0}

    left = note["total"] - ROLES - LAST_ANSWER - note["spent"]
    need = WARM if note["session"] and time.time() - note["last"] < 55 * 60 else COLD
    if left < need:
        stop(f"Lead has used ${note['spent']:.2f}. ${max(left, 0):.2f} is left for another message and it needs ${need:.2f}. Nothing was started. "
             "What's built so far is kept.")
    budget = min(left, 0.60)
    try:
        with open(out_there, "x", encoding="utf-8") as f:  # only one can make this file
            f.write(f"up to ${budget + LAST_ANSWER:.2f}, since {time.strftime('%H:%M:%S')}")
    except FileExistsError:
        stop("Another message to Lead is still out, or one was cut off. If it's still going, wait for it. If not, all of its money counts as used "
             "and this try is over. Nothing was started. What's built so far is kept.")
    save(note_file, note)

    env.update(CUPID_MOST_USD=f"{note['before'] + ROLES:.4f}", CLAUDE_CODE_MAX_OUTPUT_TOKENS="6000", CLAUDE_CODE_AUTO_COMPACT_WINDOW="100000",
               CLAUDE_CODE_PROMPT_CACHE_TTL="1h", CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="6900000")
    r = subprocess.run([claude, "-p", "--model", "claude-opus-5-6", "--plugin-dir", str(SRC), "--setting-sources", "project,local",
                        "--strict-mcp-config", "--no-chrome", "--permission-mode", "auto", "--output-format", "json", "--disallowedTools",
                        "Agent,Workflow,WebSearch,WebFetch,CronCreate,ScheduleWakeup,Artifact,ArtifactComments,ArtifactData,SendUserFile,PushNotification,SavePlugin",
                        "--max-budget-usd", f"{budget:.2f}", *(["--resume", note["session"]] if note["session"] else [])],
                       input=words.encode("utf-8"), capture_output=True, env=env, cwd=app)
    said = r.stdout.decode("utf-8", "replace").strip()
    try:
        got = json.loads(said.splitlines()[-1])
        session, cost = got["session_id"], float(got["total_cost_usd"])  # a resumed chat counts from its start
    except (ValueError, KeyError, TypeError, IndexError):
        (app.parent / "answer.txt").write_text(said, encoding="utf-8")
        stop(f"Lead gave no figure, so all of this call's money counts as used and this try is over. It said:\n{(said + r.stderr.decode('utf-8', 'replace'))[-1500:]}\n")
    answer = got.get("result") or f"(no words: {got.get('subtype')})"
    (app.parent / "answer.txt").write_text(answer, encoding="utf-8")  # first of all: it's paid for
    note.update(spent=cost if cost >= note["spent"] else note["spent"] + cost, session=session, last=time.time())
    save(note_file, note)
    out_there.unlink()
    print(answer)
    print(f"\n--- Lead has used ${note['spent']:.2f}. With the roles' ${ROLES:.2f} that's ${note['spent'] + ROLES:.2f} of ${note['total']:.2f} at most.", flush=True)


def save(file: Path, note: dict) -> None:
    file.with_suffix(".new").write_text(json.dumps(note), encoding="utf-8")
    file.with_suffix(".new").replace(file)


if __name__ == "__main__":
    main()
