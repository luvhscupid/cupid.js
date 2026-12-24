"""tools/ask_lead.py with a stand-in for Claude Code, in folders with a space. No model.

    python3 tests/ask_lead.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
sys.path.insert(0, str(ROOT / "src" / "lib"))
from roles import kill_tree  # noqa: E402

FAKE = r'''import json, os, sys, time
a = sys.argv[1:]
if a[0] == "--version": print(os.environ.get("VERSION", "2.1.358 (Claude Code)")); sys.exit()
if a[0] == "auth": print(json.dumps({"loggedIn": True, "authMethod": os.environ.get("LOGIN", "claude.ai"), "apiProvider": "firstParty"})); sys.exit()
words = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": a, "words": words, "cwd": os.getcwd(), "most": os.environ.get("CUPID_MOST_USD"),
                        "billing": [k for k in os.environ if k.upper().startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_"))]}) + "\n")
time.sleep(float(os.environ.get("SLOW", "0")))
how, cost = os.environ.get("HOW", "ok"), float(os.environ.get("COST", "0.45"))
r = {"type": "result", "subtype": "success", "result": os.environ.get("SAY", "the plan"), "session_id": "s1", "total_cost_usd": cost}
if how == "dead": os._exit(1)
if how == "budget": r["subtype"] = "error_max_budget_usd"; del r["result"]
if how == "junk": print("warning: something first", flush=True)
if how == "no cost": del r["total_cost_usd"]
if how == "null": r["total_cost_usd"] = None
if how == "nested": r["total_cost_usd"] = {"usd": cost}
if how == "list": r = [r]
sys.stdout.buffer.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
'''


class Try:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ask lead "))
        self.app = self.dir / "my app"
        self.app.mkdir()
        shutil.copytree(ROOT / "src", self.dir / "slim copy" / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "tools", self.dir / "slim copy" / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        programs = self.dir / "some programs"  # found on the PATH, like the real one: claude.cmd on Windows
        programs.mkdir()
        (programs / "fake.py").write_text(FAKE, encoding="utf-8")
        if WINDOWS:
            (programs / "claude.cmd").write_text(f'@echo off\r\n"{sys.executable}" "%~dp0fake.py" %*\r\n')
        else:
            (programs / "claude").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake.py" "$@"\n')
            (programs / "claude").chmod(0o755)
        drop = ("CLAUDE", "ANTHROPIC", "CUPID", "PYTHON")
        self.env = {**{k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}, "LOG": str(self.dir / "log"),
                    "CUPID_DATA_DIR": str(self.dir / "data")}
        self.env["PATH"] = str(programs) + os.pathsep + self.env.get("PATH", "")

    def start(self, words="hi", *more, **env):
        (self.dir / "words.txt").write_bytes(words if isinstance(words, bytes) else words.encode("utf-8"))
        return subprocess.Popen([sys.executable, str(self.dir / "slim copy" / "tools" / "ask_lead.py"), "my app", "words.txt", *more], cwd=self.dir,
                                env={**self.env, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=not WINDOWS)

    def ask(self, words="hi", *more, **env):
        p = self.start(words, *more, **env)
        out = p.communicate()[0].decode("utf-8")  # piped, as a program reads it
        assert "Traceback" not in out, out
        assert (p.returncode != 0) == ("STOP." in out), (p.returncode, out)
        return out

    @property
    def calls(self):
        log = self.dir / "log"
        return [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []

    @property
    def spent(self):
        return json.loads((self.dir / "lead.json").read_text())["spent"]

    def budget(self, n=-1):
        return float(self.calls[n]["args"][self.calls[n]["args"].index("--max-budget-usd") + 1])


def an_answer_with_an_emoji_isnt_lost():
    t = Try()
    says = "✅ Käse → Shall I build it? 🎉"
    out = t.ask(SAY=says)
    assert says in out and (t.dir / "answer.txt").read_text(encoding="utf-8") == says, out
    assert Path(t.calls[0]["cwd"]).name == "my app" and "my app" not in t.calls[0]["args"], t.calls
    src = t.calls[0]["args"][t.calls[0]["args"].index("--plugin-dir") + 1]
    assert (Path(src) / "bin" / "cupid").is_file() and " " in src, src


def his_words_arrive_whole():
    t = Try()
    for words in ("yes, up to $1.50 `now` \"ok\" 'ä' 🎉", ):
        for kind in ("utf-8", "utf-8-sig", "utf-16"):  # what PowerShell 7 and 5 write
            t.ask(words.encode(kind), COST="0.1")
            assert t.calls[-1]["words"] == words, (kind, t.calls[-1]["words"])


def the_total_holds():
    t = Try()
    t.ask(COST="0.40")
    t.ask(COST="0.60")
    first, second = t.budget(0), t.budget(1)
    assert first == 0.6 and second == 0.28 and "--resume" in t.calls[1]["args"] and "--resume" not in t.calls[0]["args"], (first, second)
    out = t.ask()
    assert "STOP." in out and "$0.60" in out and len(t.calls) == 2, out
    assert t.calls[0]["most"] == "0.5000"
    for n in range(2):  # whatever a call does, its budget and one more answer still fit
        assert [0, 0.40][n] + t.budget(n) + 0.22 + 0.50 <= 1.401


def older_chats_wait_for_more_money():
    t = Try()
    t.ask(COST="0.40")
    note = json.loads((t.dir / "lead.json").read_text())
    (t.dir / "lead.json").write_text(json.dumps({**note, "last": time.time() - 4000}))
    assert "it needs $0.42" in t.ask() and len(t.calls) == 1


def no_figure_ends_the_try():
    for how in ("dead", "no cost", "null", "nested", "list"):
        t = Try()
        assert "all of this call's money counts" in t.ask(HOW=how), how
        assert "this try is over" in t.ask() and len(t.calls) == 1, how


def odd_answers_that_still_count():
    for how in ("junk", "budget"):
        t = Try()
        assert "Lead has used $0.45" in t.ask(HOW=how), how


def killed_midway_counts_it_all():
    t = Try()
    p = t.start(SLOW="30")
    end = time.time() + 20
    while not t.calls and time.time() < end:
        time.sleep(.1)
    kill_tree(p)
    p.stdout.close()
    assert "was cut off" in t.ask() and len(t.calls) == 1


def started_twice_only_one_goes():
    t = Try()
    both = [t.start(SLOW="3"), t.start(SLOW="3")]
    out = [p.communicate()[0].decode("utf-8") for p in both]
    assert len(t.calls) == 1 and sum("STOP." in o for o in out) == 1, out
    assert "Lead has used" in t.ask(COST="0.5"), "the one that went through has to count as finished"


def only_the_plan_pays():
    t = Try()
    keys = dict(ANTHROPIC_API_KEY="k", ANTHROPIC_AUTH_TOKEN="k", ANTHROPIC_BASE_URL="http://x", CLAUDE_CODE_USE_BEDROCK="1", CLAUDE_CODE_USE_VERTEX="1")
    t.ask(**keys)
    assert t.calls[0]["billing"] == [], t.calls[0]["billing"]
    for env, why in ((dict(LOGIN="api_key"), "bill real money"), (dict(LOGIN="none"), "bill real money"), (dict(VERSION="2.1.200"), "older than")):
        t = Try()
        assert why in t.ask(**env) and not t.calls and not (t.dir / "lead.json").exists()


def a_new_try_has_its_own_total():
    t = Try()
    t.ask(HOW="dead")
    sys.path.insert(0, str(ROOT / "src" / "lib"))
    import store
    os.environ["CUPID_DATA_DIR"] = t.env["CUPID_DATA_DIR"]
    store.save_record(t.app.resolve(), {"run": "001-x", "ever": 0.31})
    out = t.ask("yes", "--new-try", "1.20", COST="0.1")
    assert "$0.60 of $1.20" in out and t.calls[-1]["most"] == "0.8100" and "--resume" not in t.calls[-1]["args"], (out, t.calls[-1])
    assert "$0.70 of $1.20" in t.ask("yes", COST="0.2"), "the next message belongs to the new try"
    assert len(list(t.dir.glob("lead*-until-*"))) == 2


def main():
    failed = 0
    for name, test in [(n, f) for n, f in globals().items() if callable(f) and getattr(f, "__module__", "") == "__main__"
                       and n not in ("main", "Try") and (len(sys.argv) < 2 or n in sys.argv[1:])]:
        try:
            test()
            print("pass ", name, flush=True)
        except Exception as e:
            failed += 1
            print(f"FAIL  {name}: {type(e).__name__}: {str(e)[-1500:]}", flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
