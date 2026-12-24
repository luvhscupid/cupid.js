"""The `cupid` command: what Lead runs, and the two hooks. Standard library only, Python 3.9 or newer."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import light
import run
import screen
import tools
from plan import has_code
from store import (MODELS, WINDOWS, Stop, base_data_dir, cap, data_dir, load_record, messages_file, model_for, project_root, read_json,
                   remember_message, settings, write_json)


def stdin_text() -> str:
    return "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()


# ------------------------------------------------------------------ hooks

def hook_said(event: dict, root: Path) -> None:
    """Keep what the user typed, or tapped as an answer, so a yes can be checked against their own words."""
    if event.get("hook_event_name") == "PostToolUse":
        answer = event.get("tool_response")
        answers = answer.get("answers") if isinstance(answer, dict) else None
        text = ". ".join(str(v) for v in answers.values()) if isinstance(answers, dict) else ""
    else:
        text = str(event.get("prompt") or "")
    remember_message(root, text)


def hook_guard(event: dict, root: Path) -> None:
    """Lead can't edit the project while a run is going, nor what Cupid keeps, at any time."""
    given = event.get("tool_input") or {}
    if event.get("tool_name") == "Bash":
        cmd = str(given.get("command") or "")
        if re.search(r"\bhook[\s'\"]+said\b", cmd):
            deny("Only the user's own messages go in there.")
        if re.search(r"plugins[/\\]+data[/\\]+js|CUPID_(DATA_DIR|NESTED|CLAUDE)\s*=", cmd) or data_dir().as_posix().split(":")[-1] in cmd.replace("\\", "/"):
            deny("That's where Cupid.js keeps what the user said and how the run stands. Use the `cupid` commands instead.")
        return
    raw = given.get("file_path") or given.get("notebook_path")
    if not raw:
        return
    target = (Path(event.get("cwd") or root) / raw).resolve()
    root = next((p for p in target.parents if (p / ".cupid").is_dir()), root)  # Lead may have made a folder for the app
    inside = lambda folder: folder.resolve() in [target, *target.parents]
    if inside(data_dir()) or inside(root / ".cupid"):
        deny("Cupid.js writes its own files (the plan, the checks, its records). To change the plan: cupid plan --change.")
    if inside(root) and run.alive(root):
        deny("A run is going in this project, and only Work changes its code. `cupid stop` ends the run.")


def deny(why: str) -> None:
    print(why, file=sys.stderr)
    raise SystemExit(2)


# ------------------------------------------------------------------ settings and health

def cmd_set(root: Path, key: str, value: str, everywhere: bool) -> str:
    file = base_data_dir() / "settings.json" if everywhere else root / ".cupid" / "settings.json"
    kept = read_json(file, {}) or {}
    if key in MODELS:
        kept.setdefault("models", {})[key] = value
    elif key == "cap_usd":
        kept[key] = float(value)
    elif key == "without":
        kept[key] = "" if value == "nothing" else value
    else:
        raise Stop(f"I can set {', '.join(MODELS)} (a model, like sonnet or sonnet:high), cap_usd, and without "
                   "(codanna, context-mode or nothing).")
    write_json(file, kept)
    if key in MODELS:
        model_for(root, key)  # says so at once when it isn't a model
    return f"{key} is {value} " + ("in every project" if everywhere else "in this project")


def cmd_doctor(root: Path) -> str:
    def version(*cmd: str) -> str:
        path = shutil.which(cmd[0])
        if not path:
            return "MISSING"
        r = subprocess.run([path, *cmd[1:]], capture_output=True, text=True, errors="replace")
        return (r.stdout or r.stderr).strip().splitlines()[0] if (r.stdout or r.stderr).strip() else "found"
    lines = [f"python: {sys.version.split()[0]}", f"git: {version('git', '--version')}", f"claude: {version('claude', '--version')}"]
    if WINDOWS:
        lines.append(f"Git Bash: {os.environ.get('CLAUDE_CODE_GIT_BASH_PATH') or version('bash', '--version')}")
    for t in tools.WHAT:
        lines.append(f"{t}: " + ("found" if tools.found(t) else f"not installed; the next plan offers `{tools.command(t)}`" if tools.command(t)
                                 else "not installed; on Windows: cargo install codanna --locked, or see docs.codanna.sh"))
    lines.append("trying window apps: " + (f"no, {screen.trouble()}" if screen.trouble() else "yes"))
    chosen = settings(root)["models"]
    lines += [f"{r}: {':'.join(x for x in model_for(root, r) if x)} ({'your choice' if r in chosen else 'default'})" for r in MODELS]
    lines.append(f"spending cap for the roles, per run: ${cap(root):.2f}")
    lines.append("your messages are recorded: " + ("yes" if messages_file(root).is_file() else "not seen yet in this project (it starts with the first plan)"))
    lines.append(f"code here: {'yes' if has_code(root) else 'none yet'}. " + (f"last run: {load_record(root).get('run')}" if load_record(root) else "no runs yet"))
    return "\n".join(lines)


# ------------------------------------------------------------------ the command line

def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # Windows consoles default to an old code page
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="cupid", description="Cupid.js: plan, build and try an app with a team of roles.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="make a plan from the words on stdin")
    p.add_argument("--change", action="store_true", help="change the plan that's open")
    p = sub.add_parser("go", help="build it, after the user's yes; also goes on after a stop")
    p.add_argument("--fix", action="store_true", help="hand the user's answer to Work instead")
    p = sub.add_parser("try", help="the light road: have Test try the small app Lead built, with the user's words on stdin")
    for name in ("start", "window", "url"):
        p.add_argument(f"--{name}", default="")
    p.add_argument("--again", action="store_true", help="the same checks once more, after a repair")
    p = sub.add_parser("read", help="review the code that's here")
    p.add_argument("what", nargs="*")
    p = sub.add_parser("set", help="a role's model, or cap_usd")
    p.add_argument("key")
    p.add_argument("value")
    p.add_argument("--global", dest="everywhere", action="store_true")
    for name in ("status", "stop", "drop", "doctor"):
        sub.add_parser(name)
    p = sub.add_parser("hook")
    p.add_argument("name", choices=["said", "guard"])
    a, root = ap.parse_args(), project_root()

    if os.environ.get("CUPID_NESTED"):  # inside a role: no second conductor, and the user isn't talking here
        return 0 if a.cmd == "hook" else deny("Roles don't run cupid.") or 2
    if a.cmd == "hook":
        try:
            event = json.loads(stdin_text() or "{}")
        except ValueError:
            return 0
        {"said": hook_said, "guard": hook_guard}[a.name](event, root)
        return 0
    try:
        print({"plan": lambda: run.cmd_plan(root, stdin_text(), a.change), "go": lambda: run.cmd_go(root, a.fix),
               "try": lambda: light.cmd_try(root, "" if a.again else stdin_text(), a.window, a.url, a.start, a.again),
               "read": lambda: run.cmd_read(root, " ".join(a.what)), "set": lambda: cmd_set(root, a.key, a.value, a.everywhere),
               "status": lambda: run.cmd_status(root), "stop": lambda: run.cmd_stop(root), "drop": lambda: run.cmd_drop(root), "doctor": lambda: cmd_doctor(root)}[a.cmd]())
    except Stop as s:
        print(s.say + (f"\nASK THE USER: {s.ask}" if s.ask else ""), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
