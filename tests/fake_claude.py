#!/usr/bin/env python3
"""Stands in for `claude -p`: plays a role from a script, so the conductor is tested without a model.

FAKE_SLIP names a function in slips.py that may play a role's turn differently; whatever it doesn't handle is played right.
Every call is logged in FAKE_LOG, so a test can count what the user would have paid for."""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slips

args = sys.argv[1:]
role = Path(args[args.index("--append-system-prompt-file") + 1]).stem
prompt = sys.stdin.read()
log = Path(os.environ["FAKE_LOG"])
calls = [json.loads(ln) for ln in log.read_text().splitlines()] if log.is_file() else []
task = (re.search(r"Your task now, (T\d+)", prompt) or [None, ""])[1]
turn = {"role": "test" if role == "test" else role, "task": task, "n": 1 + sum(c["role"] == role for c in calls), "model": args[args.index("--model") + 1],
        "budget": float(args[args.index("--max-budget-usd") + 1]), "resumed": "--resume" in args,
        "session": args[args.index("--resume" if "--resume" in args else "--session-id") + 1], "longest": int(os.environ["CLAUDE_CODE_MAX_OUTPUT_TOKENS"])}
with open(log, "a") as f:
    f.write(json.dumps({**turn, "prompt": prompt[-3000:]}) + "\n")
plan = json.loads(Path(os.environ["FAKE_PLAN"]).read_text())
slip = getattr(slips, os.environ.get("FAKE_SLIP") or "none")
cwd = Path.cwd()


def right() -> dict:
    if role == "brain":
        return plan
    if role == "test":
        slips.write_checks(cwd, plan)
        return {"status": "written", "gaps": []}
    if role == "try":
        (cwd / "checks" / "C1.py").write_text("import drive\ngot = drive.run('a b.txt')\nprint(got.out)\nassert got.code == 0 and '3' in got.out\n")
        return {"criteria": [{"id": "C1", "text": "it counts the words"}], "not_tested": ["very big files"]}
    if role == "work":
        for t in plan["tasks"]:
            if t["id"] == task or not task:
                for c in t["criteria"]:
                    slips.part(cwd, c)
        return {"status": "done", "what": "built it"}
    if "second look" in prompt:
        return {"still_there": [], "broken_by_the_repair": [], "look": [], "also_noticed": ["the font is small"], "read": ["src/main.py", "src/p1.py"]}
    return {"faults": [], "extra_code": [], "look": [], "not_tested": [], "read": ["src/main.py", "src/p1.py"]}


answer = slip(turn, prompt, cwd, plan, right)
if answer is None:
    answer = right()
cost = float(os.environ.get("FAKE_COST", "0.01"))
if isinstance(answer, str):  # Claude Code itself failed
    print(json.dumps({"is_error": True, "subtype": answer, "total_cost_usd": cost}))
else:
    print(json.dumps({"is_error": False, "subtype": "success", "structured_output": answer, "total_cost_usd": cost,
                      "session_id": args[args.index("--resume" if turn["resumed"] else "--session-id") + 1], "permission_denials": []}))
