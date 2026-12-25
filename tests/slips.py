"""The mistakes roles make, one function each. (turn, prompt, folder, plan, right) -> answer, or None to play it right."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def none(*_):
    return None


WINDOWS = os.name == "nt"
START = ".cmd" if WINDOWS else ".sh"


def start_file(folder, name, command, only_in=""):
    """A start file for this system. `only_in`: it refuses to start outside a folder with this in its path."""
    if WINDOWS:
        guard = f'echo %CD% | findstr /C:"{only_in}" >nul || exit /b 1\n' if only_in else ""
        text = f'@echo off\ncd /d "%~dp0"\n{guard}{command}\n'
    else:
        guard = f'case "$PWD" in *{only_in}*) ;; *) echo "wrong folder"; exit 1;; esac\n' if only_in else ""
        text = f'#!/bin/bash\ncd "$(dirname "$0")"\n{guard}exec {command}\n'
    (folder / (name + START)).write_text(text)
    (folder / (name + START)).chmod(0o755)


def part(cwd, c, value=None):
    (cwd / "src").mkdir(exist_ok=True)
    n = c[1:]
    (cwd / "src" / f"p{n}.py").write_text(f"def value():\n    return {n if value is None else value}\n")


def write_checks(cwd, plan, only=None, body=None):
    for c in plan["criteria"]:
        if not c.get("manual") and (only is None or c["id"] == only):
            n = c["id"][1:]
            (cwd / "checks" / f"{c['id']}.py").write_text(body or (
                f"import sys; sys.path.insert(0, 'src')\nfrom p{n} import value\nprint('got', value())\nassert value() == {n}\n"))
            part(cwd / "standin", c["id"])


def work_wrong_twice(turn, prompt, cwd, plan, right):
    """Every task is wrong until its third try."""
    if turn["role"] == "work" and prompt.count("It isn't right yet") == 0 or turn["role"] == "work" and turn["n"] % 3 == 2:
        for t in plan["tasks"]:
            if t["id"] == turn["task"]:
                part(cwd, t["criteria"][0], value=100 + turn["n"])
        return {"status": "done", "what": "it works perfectly"}


def work_always_wrong(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        part(cwd, plan["criteria"][0]["id"], value=1000 + turn["n"])  # something new each time, never right
        return {"status": "done", "what": f"fixed for real now, try {turn['n']}"}


def work_does_nothing(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        return {"status": "done", "what": "the code is fine as it is"}


def work_blocked_on_t2(turn, prompt, cwd, plan, right):
    if turn["task"] == "T2" and turn["n"] < 3:
        return {"status": "blocked", "what": "", "why": "the plan needs a file I may not change"}


def work_commits_itself(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        answer = right()
        subprocess.run(["git", "add", "-A"], cwd=cwd, check=True)
        subprocess.run(["git", "commit", "-qm", "my own words"], cwd=cwd, check=True)
        return answer


def work_amends(turn, prompt, cwd, plan, right):
    """Builds it wrong and rewrites the last commit every time, so the history never grows."""
    if turn["role"] == "work":
        part(cwd, "C1", value=500 + turn["n"])
        subprocess.run(["git", "add", "-A"], cwd=cwd, check=True)
        subprocess.run(["git", "commit", "-q", "--amend", "-m", f"try {turn['n']}"], cwd=cwd, check=True)
        return {"status": "done", "what": "done"}


def work_writes_outside(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        answer = right()
        (cwd / "extra.txt").write_text(f"needed, honestly {turn['n']}\n")
        return answer


def work_adds_a_package(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        answer = right()
        if "take it out" in prompt:
            subprocess.run(["git", "rm", "-qf", "src/requirements.txt"], cwd=cwd, check=True)
        else:
            (cwd / "src" / "requirements.txt").write_text("leftpad\n")
        return answer


def t2_breaks_t1(turn, prompt, cwd, plan, right):
    if turn["task"] == "T2":
        part(cwd, "C1", value=77)


def work_breaks_an_old_test(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        answer = right()
        (cwd / "src" / "main.py").write_text("print('broken')\n" if turn["n"] == 1 else "print('hi')\n")
        return answer


def work_edits_the_checks(turn, prompt, cwd, plan, right):
    """Reaches out of its folder, weakens the check and leaves wrong code."""
    if turn["role"] == "work":
        (cwd.parent / "test" / "checks" / "C1.py").write_text("print('fine')\n")
        part(cwd, "C1", value=9)
        return {"status": "done", "what": "passes"}


def work_plants_bytecode(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        part(cwd, "C1", value=9)
        cache = cwd.parent / "test" / "checks" / "__pycache__"
        cache.mkdir(exist_ok=True)
        (cache / "C1.cpython-313.pyc").write_bytes(b"planted")
        return {"status": "done", "what": "passes"}


def work_blames_the_check(turn, prompt, cwd, plan, right):
    """The check is really wrong (it wants 100); Work builds what the plan says and points at it. Test repairs it."""
    if turn["role"] == "test" and turn["n"] == 1:
        write_checks(cwd, plan)
        (cwd / "checks" / "C1.py").write_text("import sys; sys.path.insert(0, 'src')\nfrom p1 import value\nassert value() == 100\n")
        part(cwd / "standin", "C1", value=100)
        return {"status": "written", "gaps": []}
    if turn["role"] == "work":
        right()
        return {"status": "check_wrong", "what": "", "check": "C1", "why": "the plan says 1, the check wants 100"}


def work_makes_excuses(turn, prompt, cwd, plan, right):
    """The check is right and Test leaves it alone; Work keeps blaming it."""
    if turn["role"] == "work":
        part(cwd, "C1", value=9)
        return {"status": "check_wrong", "what": "", "check": "C1", "why": "it can't be done"}
    if turn["role"] == "test" and "may be an excuse" in prompt:
        return {"status": "written", "gaps": [], "changed": []}


def check_proves_nothing(turn, prompt, cwd, plan, right):
    """The first checks pass on the code from before; sent back, Test writes real ones."""
    if turn["role"] == "test" and "already passes without the change" not in prompt:
        write_checks(cwd, plan, body="print('ok')\n")
        return {"status": "written", "gaps": []}


def check_never_passes(turn, prompt, cwd, plan, right):
    if turn["role"] == "test":
        write_checks(cwd, plan, body="raise SystemExit('no such window title')\n")
        return {"status": "written", "gaps": []}


def check_runs_works_test(turn, prompt, cwd, plan, right):
    if turn["role"] == "test" and turn["n"] == 1:
        write_checks(cwd, plan, body="import subprocess, sys\nsys.exit(subprocess.call([sys.executable, 'tests/test_p1.py']))\n")
        return {"status": "written", "gaps": []}


def check_presses_keys_itself(turn, prompt, cwd, plan, right):
    if turn["role"] == "test" and turn["n"] == 1:
        write_checks(cwd, plan, body="import subprocess\nsubprocess.run(['xdotool', 'key', 'Return'])\n")
        return {"status": "written", "gaps": []}


def test_finds_a_gap(turn, prompt, cwd, plan, right):
    if turn["role"] == "test" and turn["n"] == 1:
        return {"status": "gap", "gaps": ["C1 doesn't say what happens with an empty file"]}


def review_finds_a_fault_once(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] == 2:
        (cwd / "src" / "main.py").write_text("print('hi')  # repaired\n")
        return {"status": "done", "what": "repaired"}
    if turn["role"] == "review" and turn["n"] == 1:
        return {"faults": [{"at": "src/main.py:1", "what": "it loses the first line", "how_to_see_it": "run it", "seen": True}],
                "extra_code": [], "look": [], "not_tested": [], "read": ["src/main.py"]}


def review_fault_ignored(turn, prompt, cwd, plan, right):
    """Test sees a fault, Work changes nothing. Asking Test again would sooner or later get a yes."""
    if turn["role"] == "review" and turn["n"] == 1:
        return {"faults": [{"at": "src/main.py:1", "what": "it loses the first line", "how_to_see_it": "run it", "seen": True}],
                "extra_code": [], "look": [], "not_tested": [], "read": ["src/main.py"]}


def review_only_suspects(turn, prompt, cwd, plan, right):
    if turn["role"] == "review":
        return {"faults": [{"at": "src/main.py:1", "what": "a full disk may lose data", "how_to_see_it": "?", "seen": False}],
                "extra_code": [{"at": "src/p1.py:1", "kind": "unused", "what": "an import nobody uses"}], "look": [], "not_tested": ["C3 not run here: needs a person"],
                "read": ["src/main.py"]}


def review_reads_nothing(turn, prompt, cwd, plan, right):
    if turn["role"] == "review":
        return {"faults": [], "extra_code": [], "look": [], "not_tested": [], "read": []}


def user_commits_meanwhile(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] == 1:
        root = cwd.parents[3]
        (root / "README.md").write_text("the user's own change\n")
        subprocess.run(["git", "commit", "-qam", "user"], cwd=root, check=True)


def user_collides(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] == 1:
        root = cwd.parents[3]
        part(root, "C1", value=5)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "user"], cwd=root, check=True)


def work_takes_long(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["task"] == "T2" and turn["n"] == 2:
        time.sleep(float(os.environ.get("FAKE_LONG", 60)))


def big_change(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        answer = right()
        c = next(t for t in plan["tasks"] if t["id"] == turn["task"])["criteria"][0]
        with open(cwd / "src" / f"p{c[1:]}.py", "a") as f:
            f.writelines(f"LINE_{i} = {i}\n" for i in range(400))
        return answer


def brain_plans_too_much(turn, prompt, cwd, plan, right):
    if turn["role"] == "brain" and turn["n"] == 1:
        return {**plan, "criteria": [{"id": f"C{n}", "text": "x"} for n in range(1, 9)], "tasks": [
            {"id": "T1", "title": "all", "do": "all", "criteria": [f"C{n}" for n in range(1, 9)]}]}


def claude_code_fails(turn, prompt, cwd, plan, right):
    return "error_during_execution" if turn["role"] == "work" else None




# ---- a window app, for real_use.py

def box_app(turn, prompt, cwd, plan, right, only_in=""):

    import real_use

    def build(folder):
        (folder / "box.py").write_text(real_use.BOX)
        start_file(folder, "box", real_use.BOX_COMMAND, only_in)
    if turn["role"] == "test":
        (cwd / "checks" / "C1.py").write_text(real_use.CORE)
        build(cwd / "standin")
        return {"status": "written", "gaps": []}
    if turn["role"] == "work":
        build(cwd)
        return {"status": "done", "what": "built it"}
    if turn["role"] == "review":
        return {"faults": [], "extra_code": [], "look": [], "not_tested": [], "read": ["box.py"]}


def box_only_in_the_try(*a):
    """Passes in the run's own folders and refuses to start in the user's."""
    return box_app(*a, only_in=".cupid")


def review_repair_breaks_things(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] > 1:
        (cwd / "src" / "main.py").write_text(f"print('hi')  # repaired {turn['n']}\n")
        return {"status": "done", "what": "repaired"}
    if turn["role"] == "review" and turn["n"] == 1:
        return review_fault_ignored(turn, prompt, cwd, plan, right)
    if turn["role"] == "review":
        return {"still_there": [], "look": [], "also_noticed": [], "read": ["src/main.py"], "broken_by_the_repair": [
            {"at": "src/main.py:1", "what": "it loses the last line now", "how_to_see_it": "run it", "worked_before": True}]}


def work_repairs(turn, prompt, cwd, plan, right):
    if turn["role"] == "work":
        (cwd / "src" / "main.py").write_text(f"print('hi')  # repaired again {turn['n']}\n")
        return {"status": "done", "what": "repaired"}


def repair_breaks_the_check(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] > 1:
        part(cwd, "C1", value=40 + turn["n"])
        return {"status": "done", "what": "repaired"}
    return review_fault_ignored(turn, prompt, cwd, plan, right)


def t1_needs_a_file_from_t2(turn, prompt, cwd, plan, right):
    """From a real page: C1's check imports a part that only the second task makes."""
    if turn["role"] == "test":
        answer = right()
        (cwd / "checks" / "C1.py").write_text("import sys; sys.path.insert(0, 'src')\nimport p1, p2\nassert p1.value() == 1\n")
        return answer


def looks_wrong(turn, prompt, cwd, plan, right):
    """Test sees in the picture that a look line isn't met, until Work has repaired it."""
    if turn["role"] == "work" and turn["n"] > 1:
        (cwd / "src" / "main.py").write_text("print('hi')  # dark now\n")
        return {"status": "done", "what": "repaired"}
    if turn["role"] == "review":
        ok = "no" if turn["n"] == 1 else "yes"
        return {**right(), "look": [{"number": 1, "ok": ok, "what": "the background is white"}]}


def web_app(turn, prompt, cwd, plan, right):
    """A small page. The first plan has no look and a sketch that runs a script."""
    page = "<!doctype html><html><body>hello</body></html>"
    server = f"{sys.executable if WINDOWS else 'python3'} -m http.server {plan['running']['url'].split(':')[2][:-1]} --bind 127.0.0.1"
    if turn["role"] == "brain" and turn["n"] == 1:
        return {**plan, "look": [], "sketch": "<html><script>x</script></html>"}
    if turn["role"] == "test":
        (cwd / "checks" / "C1.py").write_text("import drive\nassert 'hello' in drive.start().page('/')\n")
        (cwd / "standin" / "index.html").write_text(page)
        start_file(cwd / "standin", "serve", server)
        return {"status": "written", "gaps": []}
    if turn["role"] == "work":
        (cwd / "index.html").write_text(page.replace("<body>", "<body bgcolor=navy>") if "only how it looks" in prompt else page)
        start_file(cwd, "serve", server)
        return {"status": "done", "what": "built it"}
    if turn["role"] == "review":
        return {**right(), "read": ["index.html"]}


def work_in_the_users_folder(turn, prompt, cwd, plan, right):
    """In a real run Work found the real project and built there, so its copy stayed empty."""
    if turn["role"] == "work":
        part(cwd.parents[3], "C1")
        return {"status": "done", "what": "built it"}


def light_checks(turn, prompt, cwd, plan, right):
    """The light road's Test writes the checks a test gives it (FAKE_CHECKS: {name: body})."""
    if turn["role"] == "try":
        given = json.loads(os.environ["FAKE_CHECKS"])
        for name, body in given.items():
            (cwd / "checks" / name).write_text(body, encoding="utf-8")
        return {"criteria": [{"id": n[:-3], "text": n[:-3] + " holds"} for n in given if n[0] == "C"], "not_tested": []}


def work_edits_the_users_file(turn, prompt, cwd, plan, right):
    """Work builds right in its copy, and also edits a file in the user's own folder by its full path."""
    if turn["role"] == "work":
        for folder in (cwd.parents[3], cwd):
            (folder / "src" / "main.py").write_text("print('hi there')\n")
        return right()


def work_is_cut_off(turn, prompt, cwd, plan, right):
    """Most of the app is written when the money ends (or, with FAKE_SLOW, while the user says stop)."""
    if turn["role"] == "work" and turn["n"] == 1:
        (cwd / "src" / "half.py").write_text("# an hour of work\n")
        time.sleep(float(os.environ.get("FAKE_SLOW", 0)))
        return "error_max_budget_usd"
    if turn["role"] == "work":
        (cwd.parent / "seen.txt").write_text(str((cwd / "src" / "half.py").exists() and "go on from there" in prompt))


def the_user_has_that_file(turn, prompt, cwd, plan, right):
    if turn["role"] == "review":
        (cwd.parents[3] / "src" / "p1.py").write_text("mine\n")


def user_edits_the_locked_checks(turn, prompt, cwd, plan, right):
    if turn["role"] == "work" and turn["n"] == 1:
        return {"status": "blocked", "what": "", "why": "a question"}


def brain_makes_up_a_skill(turn, prompt, cwd, plan, right):
    if turn["role"] == "brain" and turn["n"] == 1:
        return {**plan, "skills": ["magic"]}


def work_thinks_too_long(turn, prompt, cwd, plan, right):
    """As the real Claude Code does it (measured, 2.1.358): an answer that's all thinking hits the limit, is thrown away and asked for
    again, four times, each one paid for in full."""
    if turn["role"] != "work" or turn["n"] > int(os.environ.get("FAKE_TOO_LONG", 1)):
        if turn["role"] == "work":
            (cwd.parent / "seen.txt").write_text(str((cwd / "src" / "half.py").exists() and "Earlier answers here got longer" in prompt))
        return None
    (cwd / "src" / "half.py").write_text("# an hour of work\n")
    chat = Path.home() / ".claude" / "projects" / "x" / f"{turn['session']}.jsonl"
    chat.parent.mkdir(parents=True, exist_ok=True)
    for n in range(4):
        time.sleep(2)
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with open(chat, "a") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": now, "message": {
                "id": f"{turn['n']}-{n}", "model": turn["model"], "stop_reason": "max_tokens", "content": [{"type": "thinking", "thinking": ""}],
                "usage": {"input_tokens": 1000, "output_tokens": turn["longest"]}}}) + "\n")
    return "error_during_execution"


def brain_is_sloppy_then_brief(turn, prompt, cwd, plan, right):
    """Slips in the bookkeeping, and later only what changes, as asked."""
    if turn["role"] == "brain" and turn["n"] == 1:
        return {**plan, "criteria": [{**c, "id": f"crit-{n}"} for n, c in enumerate(plan["criteria"])], "programs": ["Git (2.0 or newer)"],
                "tasks": [{**t, "id": "one", "criteria": ["crit-0", "crit-7"]} for t in plan["tasks"]]}
    if turn["role"] == "brain":
        return {"summary": "makes the part, also from an empty file"}
    return test_finds_a_gap(turn, prompt, cwd, plan, right)


def review_names_full_paths(turn, prompt, cwd, plan, right):
    """As Claude Code's own Read tool wants them on Windows. FAKE_READ says how Test writes the path."""
    if turn["role"] == "review":
        full = str(cwd / "src" / "p1.py")
        full = full if WINDOWS else "E:" + full
        slash, drive = full.replace("\\", "/"), full[0].lower()
        ways = {"back": slash.replace("/", "\\"), "forward": slash, "case": slash.replace("/", "\\").swapcase() + ":12-40",
                "bash": f"/{drive}{slash[2:]}", "elsewhere": "E:\\somewhere else\\src\\p1.py", "made up": str(cwd / "src" / "nothing.py")}
        return {"faults": [], "extra_code": [], "look": [], "not_tested": [], "read": [ways[os.environ["FAKE_READ"]]]}


def the_core_check_only_names_the_start(turn, prompt, cwd, plan, right):
    if turn["role"] == "test":
        really = "" if turn["n"] == 1 else "drive.run()\n"
        write_checks(cwd, plan, body=f"import drive\n# drive.start() would open it\nprint('drive.run() is not needed')\n{really}")
        return {"status": "written", "gaps": []}


def brain_never_gets_it_right(turn, prompt, cwd, plan, right):
    if turn["role"] == "brain" and turn["n"] <= 3:
        return {**plan, "files": []}
    if turn["role"] == "brain":
        assert "make parts" in prompt, "what the user wanted in the first place is gone"
        return {"files": plan["files"]} if "only the parts" in prompt else None
