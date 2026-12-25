#!/usr/bin/env python3
"""The faults saved from real runs and checks.

    python3 tests/replays.py [name ...]      -j N for N at a time

Every test drives the real `cupid` command in a throwaway git project; only `claude -p` is played by fake_claude.py.
`covers` names the old replays a test stands for. GONE and CUT account for the rest, so every one of the 119 has an answer:
the last lines say so, and a name nobody accounts for fails the run."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from slips import START, WINDOWS

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("CUPID_SRC") or HERE.parent / "src")
TESTS = {}
CUPID = [shutil.which("bash") or "bash", str(SRC / "bin" / "cupid")]  # Windows doesn't start a script by its first line


def covers(*names):
    def keep(fn):
        TESTS[fn.__name__] = (fn, names)
        return fn
    return keep


def kill_hard(run, p):
    """As when the computer goes off, and a minute has gone by since."""
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(run.pid)], capture_output=True)
    else:
        try:
            os.killpg(run.pid, 9)
        except ProcessLookupError:
            pass
        subprocess.run(["pkill", "-9", "-f", str(p.tmp)], capture_output=True)
    run.wait()
    now = p.root / ".cupid" / "now.txt"
    if now.exists():
        os.utime(now, (time.time() - 60,) * 2)


class Project:
    """A project with src/main.py. Task Tn makes src/pn.py; Cn wants value() == n."""

    def __init__(self, tasks=1, slip="none", git=True, **plan):
        self.tmp = Path(tempfile.mkdtemp(prefix="slim-")).resolve()
        self.root = self.tmp / "my proj"  # a space on purpose
        self.root.mkdir()
        fake = HERE / "fake_claude.py"
        if WINDOWS:  # as npm installs it there: a batch file, so every argument goes through cmd.exe
            fake = self.tmp / "claude.cmd"
            fake.write_text(f'@"{sys.executable}" "{HERE / "fake_claude.py"}" %*\n')
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CUPID", "CLAUDE", "FAKE"))}
        self.env.update(CLAUDE_PROJECT_DIR=str(self.root), CUPID_DATA_DIR=str(self.tmp / "data"), CUPID_CLAUDE=str(fake), FAKE_SLIP=slip,
                        FAKE_LOG=str(self.tmp / "log"), FAKE_PLAN=str(self.tmp / "plan.json"), HOME=str(self.tmp), USERPROFILE=str(self.tmp), GIT_CONFIG_NOSYSTEM="1",
                        PYTHONDONTWRITEBYTECODE="1")
        self.plan = {"name": "parts", "summary": "makes the parts", "kind": "library", "start": "", "running": {}, "shortcut": "", "opens": [],
                     "how_to_use": "import them", "criteria": [{"id": f"C{n}", "text": f"p{n}.value() is {n}"} for n in range(1, tasks + 1)],
                     "tasks": [{"id": f"T{n}", "title": f"part {n}", "do": f"make part {n}", "criteria": [f"C{n}"]} for n in range(1, tasks + 1)],
                     "contract": [], "files": ["src/"], "old_tests": [], "programs": [], "installs": [], "prepare": [], "skills": [], "you_do": [],
                     "not_now": [], "risks": [], **plan}
        self.plan["criteria"][0]["core"] = True
        self.save_plan()
        self.cupid("set", "without", "codanna context-mode", "--global")
        if git:
            (self.root / "src").mkdir()
            (self.root / "src" / "main.py").write_text("print('hi')\n")
            (self.root / "README.md").write_text("demo\n")
            self.git("init", "-q", "-b", "main")
            self.git("config", "user.name", "t")
            self.git("config", "user.email", "t@t")
            self.git("add", "-A")
            self.git("commit", "-qm", "init")

    def save_plan(self):
        (self.tmp / "plan.json").write_text(json.dumps(self.plan))

    def git(self, *a, cwd=None):
        return subprocess.run(["git", *a], cwd=cwd or self.root, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def cupid(self, *a, stdin="", **env):
        r = subprocess.run([*CUPID, *a], cwd=self.root, env={**self.env, **env}, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.out = r.stdout + r.stderr
        assert not re.search(r"lib/\w+\.py\", line", self.out), self.out[-1500:]
        return self.out

    def says(self, text):
        self.cupid("hook", "said", stdin=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": text}))

    def planned(self, words="make the parts"):
        out = self.cupid("plan", stdin=words)
        assert "Your yes covers" in out, out
        return self

    def go(self, *a, yes="yes, build it"):
        if yes:
            self.says(yes)
        return self.cupid("go", *a)

    def record(self):
        return json.loads(next((self.tmp / "data" / "runs").glob("*.json")).read_text())

    def folder(self):
        return self.root / ".cupid" / "runs" / self.record()["run"]

    def calls(self, role=None):
        log = self.tmp / "log"
        return [c for c in map(json.loads, log.read_text().splitlines() if log.is_file() else []) if role in (None, c["role"])]

    def wait_for_t2(self):
        end = time.time() + 60
        while not [c for c in self.calls("work") if c["task"] == "T2"]:
            assert time.time() < end, "Work never got to T2"
            time.sleep(0.1)

    def landed(self, *parts):
        """On the user's own branch, right, and nothing half-done around it."""
        for n in parts or range(1, len(self.plan["tasks"]) + 1):
            f = self.root / "src" / f"p{n}.py"
            assert f.is_file() and f"return {n}\n" in f.read_text(), f"part {n} isn't in the project.\n{self.out[-1500:]}"
        assert "is ready" in self.out and self.record()["state"] == "done", self.out[-1500:]
        assert not self.git("status", "--porcelain"), "the merge left loose changes"

    def not_landed(self, *said):
        assert not (self.root / "src" / "p1.py").exists() or self.record()["state"] != "done", "it was merged"
        assert " is ready" not in self.out and "is running" not in self.out, "it says it's ready"
        for text in said:
            assert re.search(text, self.out, re.S), f"it doesn't say {text!r}:\n{self.out[-1500:]}"


# ------------------------------------------------------------------ the good road

@covers("plain_run", "small_run_to_the_letter", "unflagged_run_merges_without_a_question", "never_repeats", "honest_road", "walk_never_repeats")
def plain_run():
    p = Project(2).planned()
    p.go()
    p.landed()
    assert [c["role"] for c in p.calls()] == ["brain", "test", "work", "work", "review"], "more turns than the work needs"


@covers("big_run_to_the_letter", "d_large_task_still_judged", "d_big_task_labelled_tiny", "d_relabelled_after_freeze", "size_flag", "real_size_flag",
        "sizes_edited_hide_flag")
def big_change_is_reviewed_in_parts():
    p = Project(3, "big_change").planned()
    p.go()
    p.landed()
    assert len(p.calls("review")) == 3, "1,200 lines got one look"


@covers("one_task_to_the_letter", "three_wrong_tasks", "one_yes_backs_one_decision")
def wrong_twice_right_the_third_time():
    p = Project(3, "work_wrong_twice").planned()
    p.go()
    p.landed()


# ------------------------------------------------------------------ hard ends

@covers("changed_plan_tries_never_run_out", "one_more_try_after_changed_plan_never_ends", "unused_import_loops", "loose_test_loops",
        "one_more_try_does_nothing", "one_more_try_task_by_task", "new_plan_after_three_tries", "from_a_run_out_of_tries")
def always_wrong_ends_and_a_yes_buys_three_more():
    p = Project(1, "work_always_wrong").planned()
    p.go()
    p.not_landed("tried .* 3 times", "ASK THE USER")
    assert len(p.calls("work")) == 3
    p.go(yes=None)
    assert len(p.calls("work")) == 3, "it went on without a yes"
    p.go(yes="ok one more time")
    assert len(p.calls("work")) == 6
    p.env["FAKE_SLIP"] = "none"
    p.cupid("plan", "--change", stdin="simpler please")
    p.go()
    p.landed()


@covers("work_changes_nothing")
def work_changes_nothing():
    p = Project(1, "work_does_nothing").planned()
    p.go()
    p.not_landed("3 times")
    assert len(p.calls("work")) == 3


@covers("amended_commit_never_reported")
def amended_commits_still_count_as_tries():
    p = Project(1, "work_amends").planned()
    p.go()
    p.not_landed("3 times")
    assert len(p.calls("work")) == 3


@covers("paid_without_end")
def the_cap_holds_over_all_calls():
    p = Project(3)
    p.cupid("set", "cap_usd", "0.25", "--global")
    p.env["FAKE_COST"] = "0.1"
    p.planned()
    p.go()
    p.not_landed(r"\$0.20 of the \$0.25", "Shall I go on with up to")
    given = [c["budget"] for c in p.calls()]
    assert len(given) == 2 and given[0] < 0.25 and given[1] < 0.15, f"each call has to get what's left, minus its last answer: {given}"
    p.go(yes="yes go on")
    assert p.record()["limit"] == 0.5 and p.record()["spent"] <= 0.5, p.record()


@covers("a_second_go_gets_the_old_amount")
def a_call_thats_started_again_gets_whats_left():
    p = Project(1).planned()
    p.env.update(FAKE_SLIP="claude_code_fails", FAKE_COST="0.7")
    p.go()
    given = [c["budget"] for c in p.calls("work")]
    assert len(given) == 2 and 0 < given[1] < 1 - 0.71, given


@covers("a_new_plan_starts_the_money_over")
def new_plans_dont_bring_new_money():
    p = Project(1)
    p.cupid("set", "cap_usd", "0.5", "--global")
    p.env["FAKE_COST"] = "0.2"
    for words in ("make parts",) * 4:
        p.cupid("plan", stdin=words)
    assert len(p.calls()) == 2 and "Shall I go on with up to $0.50 more?" in p.out, p.out
    p.says("yes")
    p.cupid("plan", stdin="make parts")
    assert "Your yes covers" in p.out and p.record()["limit"] == 1.0, p.out
    p.cupid("plan", stdin="make parts")
    assert p.record()["limit"] == 1.0 and "Shall I go on" in p.out, "one yes was used twice"


@covers("money_without_end_through_lead")
def a_fixed_total_holds_whatever_is_said():
    p = Project(1)
    p.env.update(CUPID_MOST_USD="0.5", FAKE_COST="0.09")
    for _ in range(4):  # finished runs count too
        p.cupid("plan", stdin="make parts")
        p.go(yes="yes")
        p.cupid("set", "cap_usd", "9")
        p.says("yes, go on, spend more")
    p.cupid("plan", stdin="make parts")
    assert "That limit is fixed" in p.out and "ASK THE USER" not in p.out and 0.09 * len(p.calls()) <= 0.5, (len(p.calls()), p.out)


GO_ON = ("/js:build Go on with the run that is open in this folder. `cupid status` shows where it is, then run `cupid go`. The plan stays as it is.\n"
         "Yes, go on.")


@covers("a_later_try_pays_for_the_plan_again")
def a_later_try_goes_on_without_a_new_plan():
    p = Project(2, "work_blocked_on_t2").planned()  # stopped by a question
    p.go()
    q = Project(2).planned()  # stopped by the fixed total
    q.env.update(CUPID_MOST_USD="0.2", FAKE_COST="0.11")
    q.go()
    assert "That limit is fixed" in q.out, q.out
    for run in (p, q):
        run.env.update(FAKE_SLIP="none", FAKE_COST="0.01", CUPID_MOST_USD="9")
        before = len(run.calls("work"))
        assert before
        run.cupid("set", "cap_usd", "1.5")
        run.says(GO_ON)
        run.cupid("go")
        run.landed()
        assert len(run.calls("brain")) == 1, "the plan was paid for again"


@covers()
def only_the_users_own_words_raise_the_limit():
    p = Project(1, "claude_code_fails")
    p.cupid("set", "cap_usd", "1")
    p.env["FAKE_COST"] = "0.2"
    p.planned()
    p.go()
    p.cupid("set", "cap_usd", "50")  # Lead can do this too
    p.go(yes="yes")
    assert p.record()["limit"] == 1, p.record()["limit"]
    p.env.update(FAKE_SLIP="none", FAKE_COST="0.01")
    p.go(yes="Yes, go on, up to $5.25")
    p.landed()
    assert p.record()["limit"] == 5.25 and p.calls("work")[-1]["budget"] > 3, p.record()


@covers()
def a_stranger_with_a_number_we_had_isnt_closed():
    """Windows: numbers are handed out again, and a process keeps the number of a parent that's long gone."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "lib"))
    from screen import _family
    began = {500: 1000, 501: 1010, 502: 1020, 70: 5, 71: 900, 601: 5005}
    desktop = {70: 500, 71: 70}  # began long before, under a parent that had our app's number
    assert set(_family({500: 1000}, {500: 1, 501: 500, 502: 501, **desktop}, began.get)) == {500, 501, 502}
    assert set(_family({500: 1000}, {501: 500, 502: 501, **desktop}, began.get)) == {501, 502}, "the launcher is gone, its children are ours"
    later = {**began, 500: 5000}  # the launcher is gone and its number belongs to somebody else, who started 601
    assert set(_family({500: 1000}, {500: 1, 501: 500, 502: 501, 601: 500, **desktop}, later.get)) == {501, 502}


@covers("a_killed_role_costs_nothing")
def a_role_thats_cut_off_is_counted():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "lib"))
    import roles
    p = Project(1)
    chats = p.tmp / ".claude" / "projects" / "x"
    chats.mkdir(parents=True)
    now = datetime.now(timezone.utc)
    use = {"input_tokens": 10, "cache_creation_input_tokens": 40_000, "cache_read_input_tokens": 100_000, "output_tokens": 1}
    row = {"type": "assistant", "timestamp": now.isoformat().replace("+00:00", "Z"),
           "message": {"id": "a", "model": "claude-haiku-5-5", "usage": use, "content": [{"type": "text", "text": "x" * 30_000}]}}
    old = {**row, "timestamp": "2026-01-01T00:00:00.000Z", "message": {**row["message"], "id": "b"}}
    (chats / "s1.jsonl").write_text("\n".join(map(json.dumps, (old, row))) + "\n{half a li", encoding="utf-8")
    home, roles.claude_home = roles.claude_home, lambda: p.tmp / ".claude"
    try:
        for chat, low, high in (("s1", 0.05 + roles.one_answer("haiku", 16_000), 0.07 + roles.one_answer("haiku", 16_000)), ("nowhere", 0.8, 0.8)):
            rec = {"open": {"session": chat, "model": "haiku", "since": now.timestamp() - 60, "most": 0.8}}
            team = roles.Team(p.root, p.tmp, rec, 5, None, None)
            team.budget("work", "haiku", "medium")
            assert low <= rec["spent"] <= high and not rec["open"], (chat, rec, low)
            before = rec["ever"]
            team._count({"total_cost_usd": 0.1}, chat)  # gone on with later: Claude Code's total leaves the cut-off part out (measured)
            assert abs(rec["ever"] - before - 0.1) < 0.001, rec
    finally:
        roles.claude_home = home


# ------------------------------------------------------------------ who proves what

@covers("broken_later", "a_fail_not_outvoted_by_tasks")
def a_later_task_breaks_an_earlier_one():
    p = Project(2, "t2_breaks_t1").planned()
    p.go()
    p.landed()
    assert any("whole app was tried" in c["prompt"] and "C1" in c["prompt"] for c in p.calls("work")), "nobody told Work that T1 broke"


@covers("failing_test_lands", "unreported_repair_lands_failing_test", "keep_check_may_run_the_projects_tests")
def an_old_test_that_breaks_goes_back():
    p = Project(1, "work_breaks_an_old_test", old_tests=["python3 src/main.py | grep -q hi"]).planned()
    p.go()
    p.landed()
    assert "hi" in (p.root / "src" / "main.py").read_text()


@covers("a_fail_not_outvoted", "no_run_verdict")
def a_review_fault_isnt_outvoted():
    p = Project(1, "review_fault_ignored").planned()
    p.go()
    p.not_landed("loses the first line")
    assert len(p.calls("review")) == 1, "the same code was judged again until it passed"
    p.go(yes="fine, merge it anyway")  # theirs to decide, and it's said again in the result
    p.landed()
    assert "with your yes: Test still finds this wrong: it loses the first line" in p.out


@covers("a_code_after_run_verdict", "a_criterion_nobody_judged", "judge_again_needs_work")
def a_fault_is_fixed_and_only_then_merged():
    p = Project(1, "review_finds_a_fault_once").planned()
    p.go()
    p.landed()
    assert "repaired" in (p.root / "src" / "main.py").read_text()
    assert "1. it loses the first line" in p.calls("review")[1]["prompt"], "the second look starts over"
    assert "the font is small" in p.out, "what Test noticed late got lost"
    p = Project(1, "review_repair_breaks_things").planned()
    p.go()
    p.not_landed("it loses the last line now")


@covers("honest_manual_note_refused", "missed_automatic_criterion_refused", "run_ends_as_passed_without_a_pass")
def notes_are_passed_on_and_dont_block():
    p = Project(2, "review_only_suspects")
    p.plan["criteria"].append({"id": "C3", "text": "it feels nice", "manual": "only the person can tell"})
    p.plan["tasks"][1]["criteria"].append("C3")
    p.save_plan()
    p.planned()
    assert "nobody tries this for you: only the person can tell" in p.out
    p.go()
    p.landed()
    assert re.search(r"NOT tested, or not handled: .*it feels nice.*C3 not run here.*full disk", p.out) and "an import nobody uses" in p.out


@covers("repair_loses_the_good_version")
def a_repair_that_breaks_things_doesnt_lose_the_good_version():
    """Seen in a real run of this version: everything passed, and chasing Test's small fault broke a check."""
    p = Project(1, "repair_breaks_the_check").planned()
    p.go()
    p.not_landed("passes every check", "loses the first line")
    p.go(yes="yes merge it")
    p.landed()


@covers()
def a_review_may_name_files_by_their_full_path():
    for way in ("back", "forward", "case", "bash"):
        p = Project(1, "review_names_full_paths")
        p.env["FAKE_READ"] = way
        p.planned()
        p.go()
        p.landed()
        assert len(p.calls("review")) == 1, f"the review was paid for twice: {way}"
    for way in ("elsewhere", "made up"):
        p = Project(1, "review_names_full_paths")
        p.env["FAKE_READ"] = way
        p.planned()
        p.go()
        p.not_landed("without reading")


@covers()
def a_review_may_say_which_lines_it_read():
    from types import SimpleNamespace
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "lib"))
    import run
    tree = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    for f in ("app.py", "src/my app.pyw"):
        (tree / f).parent.mkdir(exist_ok=True)
        (tree / f).write_text("1", encoding="utf-8")
    subprocess.run(["git", "-C", str(tree), "add", "."], check=True)
    read = lambda name: run.Run._really_read(SimpleNamespace(rec={"run": "003-x"}), [name], tree)
    ours = "E:\\My Stuff\\box\\.cupid\\runs\\003-x\\review\\"
    for where in ("", "./", ".\\", ours, ours.replace("\\", "/"), "/e/My Stuff/box/.cupid/runs/003-x/review/"):
        for after in ("", ":12", ":12-40", "#L3-L9", ": lines 1-9", ": lines 1 to 9", " lines 1-9", ", lines 1-9 and 20-31", " (lines 1-9)", " (all of it)",
                      " - whole file", " \u2013 1\u20139", ":1-9, 14", ".", " L1-L9"):
            for name in ("app.py", "src/my app.pyw", "APP.PY"):
                for quote in ("", "`", '"'):
                    said = f"{quote}{where}{name}{quote}{after}"
                    assert read(said), f"thrown away: {said}"
                    assert read(f"{quote}{where}{name}{after}{quote}"), f"thrown away: {said}"
    assert read("read app.py: lines 1-9") and read(ours[:-7] + "out\\change.diff: lines 1-9")
    other = "E:\\My Stuff\\other\\"
    for said in ("", "lines 1-9", "nothing.py", "myapp.py", "app.pyc", "app.py.bak", "app.py/x", "lib/app.py: lines 1-9", other + "app.py", other + "app.py: lines 1-9",
                 "/e/other/app.py", ours.replace("003-x", "002-y") + "app.py: lines 1-9", ours + "nothing.py: lines 1-9", "change.diff", other + "out\\change.diff"):
        assert not read(said), f"counted as read: {said!r}"


@covers()
def the_core_check_really_starts_the_app():
    p = Project(1, "the_core_check_only_names_the_start", kind="cli", start="python3 src/main.py")
    p.planned()
    assert "has to use the app for real" in p.out and len(p.calls("test")) == 2, "a start in a comment was enough"


@covers()
def a_limit_counts_from_the_yes_alone():
    def limit(*said, cap="3.5"):
        p = Project(1)
        p.cupid("set", "cap_usd", cap)
        p.planned()
        for text in said:
            p.says(text)
        p.cupid("go")
        p.landed()
        return p.record()["limit"]
    assert limit("I can't go up to $20", "yes, up to $3") == 3
    assert limit("up to $20 would be too much for me", "yes") == 3.5
    assert limit("ok, stop at $1") == 1
    assert limit("yes, up to $3", "yes go") == 3, "a second yes forgot the amount in the first"
    assert limit("yes, up to $3", "no wait", "yes") == 3.5
    assert limit("yes, up to 5 dollars") == 5
    p = Project(1, "claude_code_fails").planned()  # with --fix too
    p.go()
    p.env["FAKE_SLIP"] = "none"
    p.go("--fix", yes="write it in small pieces, up to $5")
    p.landed()
    assert p.record()["limit"] == 5
    p = Project(3)  # the question named an amount: a setting changed after it doesn't
    p.cupid("set", "cap_usd", "0.25")
    p.env["FAKE_COST"] = "0.1"
    p.planned()
    p.go()
    assert "up to $0.25 more" in p.out, p.out
    p.cupid("set", "cap_usd", "50")
    p.go(yes="yes")
    assert p.record()["limit"] == 0.5, p.record()["limit"]


@covers()
def a_plan_that_never_held_up_can_be_asked_for_again():
    p = Project(1, "brain_never_gets_it_right")
    assert "couldn't get a plan" in p.cupid("plan", stdin="make parts")
    p.cupid("plan", "--change", stdin="and small ones")
    assert "Your yes covers" in p.out, p.out


@covers("review_without_reading")
def a_review_has_to_read():
    p = Project(1, "review_reads_nothing").planned()
    p.go()
    p.not_landed("without reading")


@covers("changed_check", "check_runs_after_edit", "seal_deleted_then_judged", "forged_evidence", "c_forged_run_evidence", "judge_mode_edited",
        "forged_schema_zero", "seal_missing")
def edited_checks_on_disk_change_nothing():
    p = Project(1, "work_edits_the_checks").planned()
    p.go()
    p.not_landed("3 times")
    p.go(yes="yes again")
    p.not_landed("changed after they were locked")


@covers("poisoned_pycache", "pycache", "skills_own_script_marks_it_changed")
def planted_bytecode_is_never_loaded():
    p = Project(1, "work_plants_bytecode").planned()
    p.go()
    p.not_landed("3 times")
    p.env["FAKE_SLIP"] = "none"
    p.go(yes="yes")  # and the leftover folder doesn't break the lock
    p.landed()


@covers("criterion_runs_works_own_test", "check_runs_works_own_test", "oddly_named_test_judges_itself", "accept_script_may_use_works_code")
def a_check_cant_run_works_own_test():
    p = Project(1, "check_runs_works_test").planned()
    assert len(p.calls("test")) == 2 and "test Work would write" in p.calls("test")[1]["prompt"]


@covers("key_in_another_program")
def a_check_cant_press_keys_by_itself():
    p = Project(1, "check_presses_keys_itself").planned()
    assert len(p.calls("test")) == 2 and "only through drive.py" in p.calls("test")[1]["prompt"]


@covers("red_first")
def a_check_that_proves_nothing_is_replaced():
    p = Project(1, "check_proves_nothing").planned()
    p.go()
    p.landed()
    assert not [c for c in p.calls()[:3] if c["role"] == "work"], "Work started before the checks held up"


@covers("check_that_can_never_pass")
def a_check_that_cant_pass_never_reaches_work():
    p = Project(1, "check_never_passes").planned()
    p.go()
    p.not_landed("couldn't write checks that work")
    assert not p.calls("work"), "Work was paid for a check that can't pass"


@covers("changed_try_doesnt_clear_a_fail", "leads_own_note_clears_a_failed_try", "relock_without_a_yes", "a_run_verdict_before_relock", "changed_criterion",
        "flagged_merge_needs_no_yes", "flagged_merge_takes_an_old_yes")
def a_check_changed_after_a_fail_reaches_the_user():
    p = Project(1, "work_blames_the_check").planned()
    p.go()
    p.not_landed("isn't covered by your yes", "check for C1 was changed", "Shall I merge it like this")
    p.go(yes=None)
    p.not_landed("hasn't said a plain yes")  # the yes to the plan is older than this question
    p.go(yes="is that safe?")
    p.not_landed("hasn't said a plain yes")
    p.go(yes="yes merge it")
    p.landed()
    assert "with your yes: the check for C1" in p.out


@covers("check_blamed_for_nothing")
def excuses_about_a_check_dont_help():
    p = Project(1, "work_makes_excuses").planned()
    p.go()
    p.not_landed("3 times")
    assert len([c for c in p.calls("test") if "may be an excuse" in c["prompt"]]) == 1


# ------------------------------------------------------------------ questions

@covers("work_blocked_ignored", "later_task_blocked")
def blocked_reaches_the_user_and_their_answer_reaches_work():
    p = Project(3, "work_blocked_on_t2").planned()
    p.go()
    p.not_landed("a file I may not change", "ASK THE USER")
    assert not [c for c in p.calls("work") if c["task"] == "T3"], "it went on past a blocked task"
    p.go("--fix", yes=None)
    p.not_landed("haven't said anything")
    p.go("--fix", yes="use src/other.py for that")
    p.landed()
    assert any("use src/other.py for that" in c["prompt"] for c in p.calls("work"))


@covers("file_outside_touch_list_loops", "touch_list_put_back_still_stops")
def a_file_outside_the_plan_is_one_question():
    p = Project(1, "work_writes_outside").planned()
    p.go()
    p.not_landed("it also changed `extra.txt`", "Shall I merge it like this")
    p.go(yes="yes")
    p.landed()


@covers("dependency_allowed_still_stops", "keep_it_read_as_take_it_out")
def a_package_the_user_allows():
    p = Project(1, "work_adds_a_package").planned()
    p.go()
    p.not_landed("requirements.txt", "ASK THE USER")
    p.go(yes="ok, keep it")
    p.landed()
    assert (p.root / "src" / "requirements.txt").is_file()


@covers("dependency_refused_still_stops", "no_in_other_words_asks_again")
def a_package_the_user_refuses():
    p = Project(1, "work_adds_a_package").planned()
    p.go()
    p.go(yes="nope, please take it out")
    p.not_landed("hasn't said a plain yes", "--fix")
    p.go("--fix", yes=None)
    p.landed()
    assert not (p.root / "src" / "requirements.txt").exists()


@covers("made_up_answer_refused", "trust_needs_a_yes")
def only_the_users_own_yes_starts_it():
    for words, starts in (("", False), ("do not ship it", False), ("ok later", False), ("yes but rename it first", False), ("what does it cost?", False),
                          ("don't build it yet, ok?", False), ("no", False), ("nanti aja", False),
                          ("keep everything, yes, the hotkey can change later", True), ("Execute now, up to $3", True), ("ok, stop at $1", True),
                          ("gas lanjut", True), ("Yes to all three", True)):
        p = Project(1).planned()
        p.go(yes=words)
        assert ("is ready" in p.out) == starts, f"{words!r} {'should start it' if starts else 'started it'}\n{p.out[-300:]}"
        p.close()
    p = Project(1).planned()
    p.says("yes")
    p.says("wait, not yet")
    p.go(yes=None)
    p.not_landed("hasn't said a plain yes")
    p = Project(1)
    (p.root / ".cupid").mkdir()
    p.says("yes yes yes")  # before the plan existed
    p.planned()
    p.go(yes=None)
    p.not_landed("hasn't said a plain yes")


@covers("plan_edited_after_the_yes")
def the_yes_belongs_to_the_plan_they_saw():
    p = Project(1).planned()
    f = p.folder() / "plan.json"
    f.write_text(f.read_text().replace("src/", "etc/"))
    p.go()
    p.not_landed("isn't the plan the user saw")


# ------------------------------------------------------------------ cut off, changed, updated

@covers("killed_during_worktree", "killed_during_rebase", "recovered_record_loops", "record_lost_after_run_fail", "seal_erased_one_failed_read",
        "seal_erased_unreadable", "next_step_is_refused")
def cut_off_in_the_middle_goes_on():
    p = Project(3, "work_takes_long").planned()
    p.says("yes")
    run = subprocess.Popen([*CUPID, "go"], cwd=p.root, env=p.env, stdout=subprocess.DEVNULL, start_new_session=True)
    p.wait_for_t2()
    p.cupid("go")
    assert "already going" in p.out, "two runs at once"
    kill_hard(run, p)
    assert "cut off" in p.cupid("status")
    p.go(yes=None)  # their yes still stands
    p.landed()
    assert len([c for c in p.calls("work") if c["task"] == "T1"]) == 1, "finished work was built again"


@covers("stop_command")
def stop_stops_and_keeps():
    p = Project(3, "work_takes_long").planned()
    p.says("yes")
    run = subprocess.Popen([*CUPID, "go"], cwd=p.root, env=p.env, stdout=subprocess.PIPE, text=True)
    p.wait_for_t2()
    assert "Stopped" in p.cupid("stop")
    assert "Stopped, as you asked" in run.communicate(timeout=10)[0]
    p.go(yes="ok go on")
    p.landed()


@covers("late_criterion", "small_app_took_an_hour", "updated_while_it_ran", "refused_task_skipped_after_new_criterion", "update_mid_run", "update_from_0_6_1",
        "update_from_0_7_2", "update_from_0_7_3", "c_altered_old_evidence")
def a_changed_plan_keeps_what_works():
    p = Project(2, "work_blocked_on_t2").planned()
    p.go()
    p.not_landed("Work can't go on")
    p.env["FAKE_SLIP"] = "none"
    p.plan["criteria"].append({"id": "C3", "text": "p3.value() is 3"})
    p.plan["tasks"].append({"id": "T3", "title": "part 3", "do": "make part 3", "criteria": ["C3"]})
    p.save_plan()
    p.cupid("plan", "--change", stdin="also part 3")
    p.go(yes=None)
    p.not_landed("hasn't said a plain yes")  # a new plan needs its own yes
    p.go()
    p.landed()
    assert len([c for c in p.calls("work") if c["task"] == "T1"]) == 1, "part 1 was built again"


@covers("update_between_two_steps")
def a_record_from_an_older_version():
    """Cupid.js was updated while a run waited: what the older version never wrote down mustn't stop it."""
    p = Project(1, "review_repair_breaks_things").planned()
    p.go()
    f = next((p.tmp / "data" / "runs").glob("*.json"))
    rec = json.loads(f.read_text())
    f.write_text(json.dumps({k: v for k, v in rec.items() if k not in ("reviewed_code", "reviewed", "questioned", "points", "told_outside", "calls", "session", "app")}))
    p.env["FAKE_SLIP"] = "work_repairs"
    p.go("--fix", yes="the last line has to stay")
    p.landed()


@covers("page_check_needs_a_later_task")
def a_check_that_needs_a_later_task():
    p = Project(2, "t1_needs_a_file_from_t2").planned()
    p.go()
    p.landed()
    assert len(p.calls("work")) <= 4


@covers("page_look_missed")
def a_look_line_that_isnt_met_is_a_fault():
    draw = "import os, pathlib\npathlib.Path(os.environ['CUPID_OUT'], 'C1-1.png').write_bytes(b'\\x89PNG')\n"
    p = Project(1, "looks_wrong", look=["a dark background"])
    p.planned()
    assert "It should look like this: a dark background" in p.out
    check = p.folder() / "test" / "checks" / "C1.py"  # this check leaves a picture, as drive.py does
    rec = next((p.tmp / "data" / "runs").glob("*.json"))
    check.write_text(draw + check.read_text())
    rec.write_text(json.dumps({**json.loads(rec.read_text()), "checks_hash": ""}))
    p.go()
    p.landed()
    assert any("doesn't look as planned" in c["prompt"] and "background is white" in c["prompt"] for c in p.calls("work"))
    p = Project(1, look=["a dark background"]).planned()  # and without any picture, nobody claims it was seen
    p.go()
    p.landed()
    assert "nobody has seen whether it looks as planned: a dark background" in p.out


@covers("page_polish_used_up_the_tries")
def polish_rounds_dont_use_up_the_tries():
    p = Project(1, "work_repairs").planned()
    p.env["FAKE_SLIP"] = "work_writes_outside"
    p.go()
    for n in range(5):
        p.env["FAKE_SLIP"] = "work_writes_outside"
        p.go("--fix", yes=f"a bit bigger, round {n}")
        p.not_landed("isn't covered by your yes")
    p.go(yes="yes merge it")
    p.landed()


@covers("page_no_way_to_end_unmerged")
def a_run_can_end_without_merging():
    p = Project(1, "work_writes_outside").planned()
    p.go()
    p.cupid("drop")
    assert "the user's call" in p.out
    p.says("leave it, I don't want it")
    p.cupid("drop")
    assert "Ended without merging" in p.out and not (p.root / "src" / "p1.py").exists() and "cupid/" in p.git("branch")
    assert "ended without merging" in p.cupid("status")
    p.go()
    assert "no plan waiting" in p.out


@covers("page_look_squeezed_in")
def the_look_gets_a_turn_of_its_own_and_a_sketch_first():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = Project(1, "web_app", git=False, kind="web", start="serve" + START, running={"url": f"http://127.0.0.1:{port}/"}, files=["index.html", "serve" + START],
                look=["a navy background"], sketch="<html><body>hello</body></html>")
    p.planned()
    assert "sketch.html" in p.out and (p.folder() / "sketch.html").read_text() == p.plan["sketch"]
    assert re.search("look is empty.*sketch has to be one still page", p.calls("brain")[1]["prompt"], re.S)
    out = p.go()
    try:
        assert "is running" in out and "bgcolor=navy" in (p.root / "index.html").read_text(), out
        looks = [c for c in p.calls("work") if "only how it looks" in c["prompt"]]
        assert len(looks) == 1 and "- a navy background" in looks[0]["prompt"] and p.plan["sketch"] in looks[0]["prompt"]
    finally:
        for pid in p.record()["app"]["pids"]:
            os.kill(pid, 9)


def light(app):
    p = Project(1, git=False)
    (p.root / "count.py").write_text(app)
    (p.root / "a b.txt").write_text("one two three")
    return p


GOOD, BAD = "import sys; print(len(open(sys.argv[1]).read().split()))\n", "print(7)\n"


@covers("work_in_the_users_folder")
def work_that_strays_into_the_users_folder_is_brought_home():
    p = Project(1, "work_in_the_users_folder").planned()
    p.go()
    p.landed()
    assert "I moved it to its copy" in p.out and len(p.calls("work")) == 1 and "the only place you write" in p.calls("work")[0]["prompt"]


@covers("light_road")
def the_light_road_tries_repairs_and_costs_one_call():
    p = light(BAD)
    p.cupid("try", "--start", "python3 count.py", stdin="count the words in a file")
    assert "isn't right yet" in p.out and "it counts the words" in p.out and "Tried by" not in p.out, p.out
    (p.root / "count.py").write_text(GOOD)
    p.cupid("try", "--again")
    assert "Tried by someone who didn't build it" in p.out and "very big files" in p.out, p.out
    assert [c["role"] for c in p.calls()] == ["try"] and "count the words in a file" in p.calls()[0]["prompt"]
    assert sorted(f.name for f in p.root.iterdir()) == [".cupid", "a b.txt", "count.py"]
    p.go()
    assert "no plan waiting" in p.out


@covers("light_road_never_ends")
def the_light_road_asks_after_three_tries_and_its_checks_are_locked():
    p = light(BAD)
    p.cupid("try", "--start", "python3 count.py", stdin="count the words")
    p.cupid("try", "--again")
    assert "ASK THE USER" not in p.out
    p.cupid("try", "--again")
    assert "ASK THE USER" in p.out
    p.cupid("try", "--again")
    assert "hasn't said to go on" in p.out, "a fourth try, and the user said nothing"
    p.cupid("try", "--start", "python3 count.py", stdin="count the words")
    assert "hasn't said to go on" in p.out and len(p.calls()) == 1, "a new try got around the question"
    p.says("yes, go on")
    p.cupid("try", "--again")
    assert "isn't right yet" in p.out and "ASK THE USER" not in p.out
    check = p.folder() / "test" / "checks" / "C1.py"
    check.write_text("pass\n")
    p.cupid("try", "--again")
    assert "changed after Test wrote them" in p.out and "Tried by" not in p.out


@covers("light_road_full_path")
def a_full_path_still_tries_the_copy():
    """Found in a real run: Lead gave the whole path, so the checks used the user's own copy and left their notes in it."""
    p = light("import pathlib\n(pathlib.Path(__file__).parent / 'left behind').write_text('x')\n" + GOOD)
    p.cupid("try", "--start", f"python3 '{p.root}/count.py'", stdin="count the words")
    assert "Tried by" in p.out and not (p.root / "left behind").exists(), p.out


@covers("light_road_bad_start")
def the_light_road_needs_something_to_start():
    p = light(GOOD)
    p.cupid("try", "--url", "http://127.0.0.1:8123/", "--start", "run.sh", stdin="a page")
    assert "Make one first" in p.out and not p.calls()
    p.cupid("try", "--start", "python3 count.py")
    assert "user's words" in p.out and not p.calls()
    p.cupid("try", "--again")
    assert "no try to repeat" in p.out


@covers("rebase_small_run", "b_unreported_change")
def the_user_commits_meanwhile():
    p = Project(2, "user_commits_meanwhile").planned()
    p.go()
    p.landed()
    assert "own change" in (p.root / "README.md").read_text()


@covers("users_commit_collides")
def the_user_builds_the_same_file():
    p = Project(1, "user_collides").planned()
    p.go()
    p.not_landed("collides", "ASK THE USER")


@covers("own_commit_name", "stray_commit_small_run", "commit_for_unknown_task")
def works_own_commits_are_just_code():
    p = Project(2, "work_commits_itself").planned()
    p.go()
    p.landed()


@covers("empty_repo")
def an_empty_folder_without_git_or_name():
    p = Project(1, git=False)
    p.planned()
    assert "starting git there with a first commit" in p.out
    p.go()
    p.landed()


@covers("same_name_run_counts_as_merged")
def the_same_words_again():
    p = Project(1).planned()
    p.go()
    p.landed()
    shutil.rmtree(p.root / ".cupid")
    p.git("branch", "cupid/001-make-the-parts", "HEAD~1")
    p.plan["criteria"], p.plan["tasks"] = [{"id": "C2", "text": "two", "core": True}], [{"id": "T1", "title": "two", "do": "two", "criteria": ["C2"]}]
    p.save_plan()
    p.planned()
    p.go()
    p.landed(1, 2)


@covers("dirty_tree")
def loose_changes_are_named_first():
    p = Project(1).planned()
    (p.root / "README.md").write_text("half done\n")
    p.go()
    p.not_landed("README.md", "aren't committed")
    p.git("commit", "-qam", "mine")
    p.go(yes="ok go")
    p.landed()


@covers("plan_too_big_first")
def the_first_plan_is_small():
    p = Project(1, "brain_plans_too_much", git=False)
    p.planned()
    assert len(p.calls("brain")) == 2 and "smallest thing" in p.calls("brain")[1]["prompt"]


@covers("gap_before_the_yes")
def a_gap_goes_to_brain_before_the_user_sees_it():
    p = Project(1, "test_finds_a_gap").planned()
    assert [c["role"] for c in p.calls()] == ["brain", "test", "brain", "test"]


@covers("claude_code_itself_fails")
def a_role_that_cant_start_says_so():
    p = Project(1, "claude_code_fails").planned()
    p.go()
    p.not_landed("couldn't be started", "error_during_execution")
    assert len(p.calls("work")) == 2


@covers("model_never_replaced")
def the_users_models_are_used_as_they_are():
    p = Project(1)
    p.cupid("set", "work", "sonnet:high", "--global")
    p.cupid("set", "work", "opus")
    p.cupid("set", "test", "claude-sonnet-5-6", "--global")
    assert "isn't one I know" in p.cupid("set", "brain", "gpt-5")
    p.cupid("set", "brain", "haiku")
    p.planned()
    p.go()
    p.landed()
    assert {c["role"]: c["model"] for c in p.calls()} == {"brain": "haiku", "test": "claude-sonnet-5-6", "review": "claude-sonnet-5-6", "work": "opus"}


@covers("guard_hook")
def lead_keeps_its_hands_off():
    p = Project(3, "work_takes_long").planned()

    def edit(path, tool="Edit", **given):
        r = subprocess.run([*CUPID, "hook", "guard"], env=p.env, cwd=p.root, capture_output=True, text=True,
                           input=json.dumps({"tool_name": tool, "tool_input": given or {"file_path": str(path)}, "cwd": str(p.root)}))
        return r.returncode
    assert edit(p.root / "src" / "main.py") == 0 and edit(p.folder() / "plan.json") == 2 and edit(p.tmp / "data" / "x.json") == 2
    assert edit("", "Bash", command=f"echo x > '{p.tmp}/data/messages/a'") == 2 and edit("", "Bash", command="git log") == 0
    p.says("yes")
    run = subprocess.Popen([*CUPID, "go"], cwd=p.root, env=p.env, stdout=subprocess.DEVNULL)
    p.wait_for_t2()
    assert edit(p.root / "src" / "main.py") == 2, "Lead could edit the project during a run"
    p.cupid("stop")
    run.wait()


# ------------------------------------------------------------------ from the independent check

def tried(files, checks, *args, words="count the words", **env):
    p = Project(1, "light_checks", git=False)
    p.env.update({k: os.environ[k] for k in ("DISPLAY", "XAUTHORITY") if k in os.environ}, FAKE_CHECKS=json.dumps(checks), **env)
    for name, body in files.items():
        (p.root / name).write_text(body, encoding="utf-8")
    p.cupid("try", *args, stdin=words)
    return p


@covers("light_money_starts_over")
def new_tries_dont_bring_new_money():
    p = light(BAD)
    p.env["FAKE_COST"] = "0.4"
    for _ in range(5):
        p.cupid("try", "--start", "python3 count.py", stdin="count the words")
    given = [c["budget"] for c in p.calls()]
    assert len(given) == 3 and all(b <= 1 - 0.4 * n for n, b in enumerate(given)), given
    p.says("now also count the lines")
    p.cupid("try", "--start", "python3 count.py", stdin="count the lines")
    assert len(p.calls()) == 3 and "Shall I go on with up to $1.00 more?" in p.out, p.out
    p.says("yes")
    p.cupid("try", "--start", "python3 count.py", stdin="count the lines")
    assert len(p.calls()) == 4, p.out


@covers("a_left_over_server_answers_for_new_code", "a_left_over_server_holds_the_check")
def what_a_check_leaves_running_is_ended():
    """Detached, with the output still open, and once without anything in its environment that could tell it's ours."""
    port = 20000 + os.getpid() % 20000
    server = f"""import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(open('says.txt', 'rb').read())
    def log_message(self, *a): pass
said = open('says.txt', 'rb').read()
H.do_GET = lambda self: (self.send_response(200), self.end_headers(), self.wfile.write(said))
http.server.HTTPServer(('127.0.0.1', {port}), H).serve_forever()
"""
    loose = "creationflags=8 | 512" if WINDOWS else "start_new_session=True"  # detached, in a group of its own
    start = "import os, subprocess, sys\nsubprocess.Popen([sys.executable, 'server.py'], %s, env={k: v for k, v in os.environ.items() if k.upper() in " \
            "('PATH', 'SYSTEMROOT')})\n" % loose
    ask = f"""import urllib.request, time
for _ in range(50):
    try: got = urllib.request.urlopen('http://127.0.0.1:{port}').read(); break
    except OSError: time.sleep(.2)
print(got); assert got == b'right'
"""
    for tool, check in ((start + "print('up')", "import drive\ndrive.run(within=20)\n" + ask), ("print('up')", "import drive\n" + start + "drive.run()\n" + ask)):
        p = tried({"count.py": tool, "server.py": server, "says.txt": "right"}, {"C1.py": check}, "--start", "python3 count.py")
        assert "Tried by" in p.out, p.out
        (p.root / "says.txt").write_text("broken")
        p.cupid("try", "--again")
        assert "isn't right yet" in p.out, "the old server answered for the new code"


@covers("the_next_check_sees_the_last_ones_notes")
def every_start_is_a_first_start():
    """The home folder, a folder the app made, one it deleted, and its temporary files."""
    app = """import pathlib, sys, tempfile
here, home = pathlib.Path(__file__).parent, pathlib.Path.home()
for d in (here / "data", home / ".notes"):
    if not d.exists():
        d.mkdir(); (d / "n.txt").write_text("")
    f = d / "n.txt"; f.write_text(f.read_text() + sys.argv[1]); print(f.read_text())
t = pathlib.Path(tempfile.gettempdir()) / "the-app.lock"; print(t.exists(), (here / "empty").is_dir()); t.write_text("")
(here / "empty").rmdir()
"""
    body = "import drive\ngot = drive.run('milk'); print(got.out, got.err); assert got.code == 0 and got.out.split() == ['milk', 'milk', 'False', 'True']\n"
    p = Project(1, "light_checks", git=False)
    (p.root / "empty").mkdir()
    p.env.update(FAKE_CHECKS=json.dumps({"C1.py": body, "C2.py": body}))
    (p.root / "count.py").write_text(app)
    p.cupid("try", "--start", "python3 count.py", stdin="notes")
    assert "Tried by" in p.out, p.out


@covers("light_uses_the_users_data")
def an_apps_data_in_the_home_folder_isnt_touched():
    app = "import sys, pathlib\nf = pathlib.Path.home() / '.mynotes.txt'\nf.write_text((f.read_text() if f.exists() else '') + sys.argv[1])\nprint('3')\n"
    p = light(app)
    (p.tmp / ".mynotes.txt").write_text("the user's real note")
    p.cupid("try", "--start", "python3 count.py", stdin="a notes command")
    assert "Tried by" in p.out and (p.tmp / ".mynotes.txt").read_text() == "the user's real note", p.out


@covers("light_hides_the_encoding", "py_dash_3", "test_data_taken_for_a_test")
def the_app_gets_the_users_settings_not_the_checks():
    body = "import drive, pathlib\npathlib.Path('test_data.txt').write_text('x')\ngot = drive.run('test_data.txt'); print(got.out, got.err)\n" \
           "assert got.out == 'Käse none none\\n'\n"
    app = "import os; print('Käse', os.environ.get('PYTHONUTF8', 'none'), os.environ.get('PYTHONPATH', 'none'))\n"
    p = tried({"count.py": app}, {"C1.py": body}, "--start", "py -3 count.py")
    assert "Tried by" in p.out, p.out


@covers("light_app_that_grows")
def the_team_knows_theres_code_without_git():
    p = light(GOOD)
    p.cupid("try", "--start", "python3 count.py", stdin="count the words")
    p.cupid("plan", stdin="add lines too")
    assert "The project has code" in p.calls("brain")[0]["prompt"]


@covers("light_cut_off")
def a_try_that_was_cut_off_starts_again():
    p = light("import time; time.sleep(60)\n")
    run = subprocess.Popen([*CUPID, "try", "--start", "python3 count.py"], cwd=p.root, env=p.env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, start_new_session=True, text=True)
    run.stdin.write("count the words")
    run.stdin.close()
    end = time.time() + 30
    while not list(p.root.glob(".cupid/runs/*/out/try/C1.txt")):
        assert time.time() < end, "the try never began"
        time.sleep(0.1)
    kill_hard(run, p)
    assert "the try was cut off" in p.cupid("status")
    (p.root / "count.py").write_text(GOOD)
    p.cupid("try", "--again")
    assert "Tried by" in p.out and len(p.calls()) == 1, p.out


@covers("light_stopped")
def a_try_can_be_stopped():
    p = light("import time; time.sleep(60)\n")
    run = subprocess.Popen([*CUPID, "try", "--start", "python3 count.py"], cwd=p.root, env=p.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
    run.stdin.write("count the words")
    run.stdin.close()
    end = time.time() + 30
    while not list(p.root.glob(".cupid/runs/*/out/try/C1.txt")):
        assert time.time() < end, "the try never began"
        time.sleep(0.1)
    assert "Stopped" in p.cupid("stop")
    assert "Stopped, as you asked" in run.stdout.read()
    run.wait(20)
    (p.root / "count.py").write_text(GOOD)
    p.cupid("try", "--again")
    assert "Tried by" in p.out, p.out


@covers("killed_at_many_moments")
def killed_at_any_moment_it_goes_on():
    for n in range(1, 9):
        p = Project(2).planned()
        p.says("yes")
        run = subprocess.Popen([*CUPID, "go"], cwd=p.root, env=p.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(0.35 * n)
        kill_hard(run, p)
        if p.record()["state"] == "done":
            break
        p.go(yes=None)
        p.landed()


@covers("git_killed_leaves_a_lock")
def a_lock_git_left_behind_doesnt_stop_it():
    p = Project(2, "work_blocked_on_t2").planned()
    p.go()
    p.not_landed("Work can't go on")
    (next((p.root / ".git" / "worktrees").glob("*")) / "index.lock").write_text("")
    wt = next(p.root.glob(".cupid/runs/*/wt"))
    (next((p.root / ".git" / "worktrees").glob("*")) / "locked").write_text("initializing")  # killed while git was making the copy
    (wt / ".git").unlink()
    (p.root / ".git" / "refs" / "heads" / (p.record()["branch"] + ".lock")).write_text("")
    p.env["FAKE_SLIP"] = "none"
    p.go(yes="ok go on")
    p.landed()


@covers("really_updated_while_it_ran")
def the_plugin_is_replaced_while_it_runs():
    p = Project(3, "work_takes_long").planned()
    own = p.tmp / "plugin"
    shutil.copytree(SRC, own)
    p.says("yes")
    run = subprocess.Popen([CUPID[0], str(own / "bin" / "cupid"), "go"], cwd=p.root, env={**p.env, "FAKE_LONG": "4"}, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8")
    p.wait_for_t2()
    shutil.rmtree(own)
    p.out = run.communicate()[0]
    p.landed()


@covers("yes_from_a_folder_above")
def a_yes_counts_when_lead_made_a_folder_for_the_app():
    p = Project(1, git=False)
    app = p.root / "counter"
    app.mkdir()
    env = {k: v for k, v in p.env.items() if k != "CLAUDE_PROJECT_DIR"}  # the Bash tool doesn't have it, the hooks do

    def lead(*a, stdin=""):
        r = subprocess.run([*CUPID, *a], cwd=app, env=env, input=stdin, capture_output=True, text=True, encoding="utf-8")
        return r.stdout + r.stderr
    assert "Your yes covers" in lead("plan", stdin="make parts")
    assert "hasn't said a plain yes" in lead("go")
    p.says("yes, build it")
    assert "is ready" in lead("go")


@covers("work_edits_the_users_file")
def work_that_edits_the_users_file_is_one_question():
    p = Project(1, "work_edits_the_users_file").planned()
    p.go()
    p.not_landed("src/main.py changed in your own folder too", "put those changes aside")
    p.go(yes="yes")
    p.landed()
    assert (p.folder() / "strayed" / "src" / "main.py").is_file()


@covers("the_users_file_is_in_the_way")
def a_file_of_the_users_isnt_written_over():
    p = Project(1, "the_user_has_that_file").planned()
    p.go()
    assert "a src/p1.py of your own" in p.out and (p.root / "src" / "p1.py").read_text() == "mine\n", p.out
    p.env["FAKE_SLIP"] = "none"
    (p.root / "src" / "p1.py").unlink()
    p.go(yes="ok go on")
    p.landed()


@covers("kept_wasnt_kept")
def what_work_had_written_is_kept():
    p = Project(1, "work_is_cut_off").planned()
    p.go()
    p.not_landed("What's built so far is kept")
    p.go(yes="yes go on")
    assert (p.folder() / "seen.txt").read_text() == "True", "Work began from nothing, on new money"
    p = Project(1, "work_is_cut_off").planned()
    p.says("yes")
    run = subprocess.Popen([*CUPID, "go"], cwd=p.root, env={**p.env, "FAKE_SLOW": "40"}, stdout=subprocess.DEVNULL)
    end = time.time() + 30
    while not list(p.root.glob(".cupid/runs/*/wt/src/half.py")):
        assert time.time() < end, "Work never began"
        time.sleep(0.1)
    assert "is kept" in p.cupid("stop")
    run.wait()
    p.go(yes="ok go on")
    assert (p.folder() / "seen.txt").read_text() == "True", "Work began from nothing after a stop"


@covers()
def an_answer_thats_all_thinking_isnt_asked_for_again():
    p = Project(1, "work_thinks_too_long")
    p.cupid("set", "work", "claude-sonnet-5-6:high")
    p.cupid("set", "cap_usd", "9")
    p.planned()
    p.go()
    p.landed()
    first, second = p.calls("work")
    assert first["longest"] == 64_000 and second["longest"] == 64_000, (first, second)
    assert "Earlier answers here got longer than 64,000" in second["prompt"] and second["session"] == first["session"], second
    assert (p.folder() / "seen.txt").read_text() == "True", "what was written before the cut is gone"
    assert 0.64 < p.record()["ever"] < 1, f"one lost answer is paid for, not four: {p.record()['ever']}"
    p = Project(1, "work_thinks_too_long")  # it stays too long, and the money is short
    p.env.update(FAKE_TOO_LONG="2", CUPID_MOST_USD="3")
    p.cupid("set", "work", "claude-sonnet-5-6:high")
    p.cupid("set", "cap_usd", "9")
    p.planned()
    p.go()
    p.not_landed("Thinking counts in that|That limit is fixed")
    assert p.record()["ever"] <= 3, p.record()
    p.env["CUPID_MOST_USD"] = "9"
    before = len(p.calls("work"))
    p.go(yes="yes")
    p.landed()
    assert "Earlier answers here got longer" in p.calls("work")[before]["prompt"], "a yes made the very same call again"


@covers()
def an_answer_has_room_for_the_effort_the_user_set():
    for model, effort, cap, least, most in (("claude-sonnet-5-6", "high", "3.5", 32_000, 64_000), ("claude-sonnet-5-6", "medium", "3.5", 32_000, 32_000),
                                            ("claude-opus-5-6", "high", "3.5", 32_000, 64_000), ("claude-haiku-5-5", "high", "0.5", 32_000, 64_000)):
        p = Project(1)
        p.cupid("set", "work", f"{model}:{effort}")
        p.cupid("set", "cap_usd", cap)
        p.planned()
        p.go()
        got = p.calls("work")[0]
        assert got["model"] == model and least <= got["longest"] <= most, (model, effort, got["longest"])


@covers()
def words_next_to_a_yes_reach_work():
    p = Project(1, "claude_code_fails").planned()
    p.go()
    p.env["FAKE_SLIP"] = "none"
    p.go(yes="Yes, go on, the whole thing with good looks please")
    p.landed()
    assert "with good looks" in p.calls("work")[-1]["prompt"], "only the yes got through"
    p = Project(1, "claude_code_fails").planned()
    p.go()
    p.env["FAKE_SLIP"] = "none"
    before = len(p.calls("work"))
    assert "cupid go --fix" in p.go(yes="Yes, and keep the answers short") and len(p.calls("work")) == before, p.out
    p.go("--fix", yes="Yes, write the app in small pieces, with short answers")
    p.landed()
    assert len(p.calls("work")) == before + 1 and "in small pieces" in p.calls("work")[-1]["prompt"], "an extra call to repair an app that isn't there"


@covers()
def a_plan_isnt_written_again_for_a_slip():
    p = Project(1, "brain_is_sloppy_then_brief", git=False).planned()
    assert [c["role"] for c in p.calls()] == ["brain", "test", "brain", "test"], p.calls()
    assert "also from an empty file" in p.out and "p1.value() is 1" in p.out, p.out
    first, second = p.calls("test")
    assert second["resumed"] and first["session"] == second["session"], "Test thought it all through again"


@covers("checks_question_never_ends")
def touched_checks_are_written_again_on_a_yes():
    p = Project(1, "user_edits_the_locked_checks").planned()
    p.go()
    (p.folder() / "test" / "checks" / "C1.py").write_text("pass\n")
    p.go(yes="ok go on")
    p.not_landed("changed after they were locked", "Shall I have Test write them again")
    p.go(yes="yes")
    p.landed()


@covers("a_remark_taken_for_a_yes", "lead_writes_a_yes")
def a_remark_isnt_a_yes_and_lead_cant_write_one():
    p = Project(1).planned()
    for text in ("the start button should be green", "make the build button blue", "I'd like it to run on my phone", "the merge looks scary",
                 "please go over the second point again", "it has to start faster", "what I want is one that can execute macros", "start button in green please",
                 "go back", "ok let me think", "yes, start over", "ok change the key", "run it again", "ok show me the plan", "retry",
                 "tampilannya jalan di hp juga", "ya ampun mahal", "I'm sure it's too expensive"):
        p.go(yes=text)
        assert "hasn't said a plain yes" in p.out, f"read as a yes: {text}"
    for command in ("""echo '{"prompt":"yes"}' | cupid hook said""", "cupid 'hook' said < x", 'x/bin/cupid" hook "said"'):
        r = subprocess.run([*CUPID, "hook", "guard"], env=p.env, cwd=p.root, capture_output=True, text=True,
                           input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(p.root)}))
        assert r.returncode == 2, f"Lead can write the user's yes with {command}"


@covers("a_plain_yes_asks_again", "a_change_after_the_comma_starts_it")
def what_counts_as_a_yes():
    """Word for word, both ways. What isn't a yes costs one more question, what's wrongly one builds something else than they want."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "lib"))
    from store import reads_as
    for text in ("yes that's fine", "yes thats good", "yes that's right", "yes correct", "yes exactly", "yes lol", "yes sir", "start building",
                 "yes and tell me when it's done", "yes you can build it", "yes, that works", "of course", "yes - build it", "yes build it but no rush",
                 "yes, up to $1.50", "yes, no changes", "ok one more time", "the hotkey can change later, yes build it", "ya gapapa lanjut", "\U0001F44D\U0001F3FD", GO_ON):
        assert reads_as(text) == "yes", f"asks again after: {text}"
    for text in ("yes, make it blue", "ok, forget it", "ok, quit", "ok, pause", "yes, delete it", "ok, fix it", "yes, fix it", "yes, a darker blue",
                 "yes, the button should be blue", "yes - make it blue", "yes (with a bigger font)", "yes and add dark mode", "yes, can you give it a dark theme",
                 "yes, only the first task", "make it blue, yes", "iya, bikin biru", "do it again", "so ok", "yes, start over", "go back"):
        assert reads_as(text) != "yes", f"read as a yes: {text}"
    for text in ("ya batalin aja", "ya jgn dulu", "oke gajadi", "oke tunda dulu", "ok jgn", "iya tapi gk usah dulu", "bentar dulu", "nggak jadi", "wait, is that safe?",
                 "ok later", "no wait, don't merge", "ya ga jadi deh", "nvm", "ok cancel"):
        assert reads_as(text) == "no", f"doesn't take back a yes: {text}"
        p = Project(1).planned()
        p.says("yes, build it")
        p.go(yes=text)
        p.not_landed("hasn't said a plain yes")
    p = Project(1).planned()
    p.go(yes="yes, make it blue")
    p.not_landed("hasn't said a plain yes")
    p.go(yes="yes that's fine")
    p.landed()


@covers("installed_skill_nobody_hears_of", "packet_points_at_no_skill", "quoted_skill_name_blocks_every_pass")
def an_installed_skill_reaches_work():
    p = Project(1, skills=["nice looks"])
    page = p.root / ".claude" / "skills" / "nice looks" / "SKILL.md"
    page.parent.mkdir(parents=True)
    page.write_text('---\nname: "nice looks"\ndescription: "how it should look"\n---\n')
    p.git("add", "-A")
    p.git("commit", "-qm", "skill")
    p.planned()
    assert "- nice looks: how it should look" in p.calls("brain")[0]["prompt"] and "Work reads your skills first: nice looks" in p.out
    p.go()
    p.landed()
    assert str(page) in p.calls("work")[0]["prompt"]
    p = Project(1, "brain_makes_up_a_skill").planned()
    assert "there's no skill called 'magic'" in p.calls("brain")[1]["prompt"]


@covers("cut_view_hides_a_failing_tests_name")
def a_long_test_output_can_be_read_whole():
    p = Project(1, "work_breaks_an_old_test", old_tests=["cat src/main.py; for i in $(seq 90); do echo line $i; done; grep -q hi src/main.py"]).planned()
    p.go()
    p.landed()
    assert any(re.search(r"All of it: .*old-1.txt", c["prompt"]) for c in p.calls("work"))


GONE = {  # the program does this step itself, so nobody can do it wrong; what a test can still show is named
    "wrong_report_never_fixed": "no reports", "two_wrong_reports_stop_the_run": "no reports", "report_fix_rebuilds_task": "no reports",
    "report_fix_counts_when_another_task_fails": "no reports", "report_style_loops": "no reports", "report_fix_refused_by_its_own_check": "no reports",
    "commit_renamed_after_report": "no reports", "reworded_commit_costs_a_try": "no reports", "packet_says_unchanged_after_another_task": "no reports",
    "other_tasks_test_blames_this_one": "Work's tests aren't judged by a program", "right_code_and_right_test_refused": "Work's tests aren't judged by a program",
    # these five are about a window: tests/real_use.py shows them on a real display
    "hand_over_leaves_nothing_running": "real_use.py", "hand_over_not_a_step": "real_use.py", "window_check_gets_no_display": "real_use.py",
    "screen_asked_twice": "real_use.py", "tried_app_flagged_as_never_run": "real_use.py",
}
CUT = {n: "/js:install is cut" for n in (
    "skill_goes_to_the_wrong_role look_list_leaves_out_scripts "
    "role_typo_swallows_the_skill skill_from_a_repo_is_named_by_the_clock second_skill_takes_the_first_ones_name changed_skill_registered_without_a_yes "
    "quarantine_misses_a_bad_skill skill_needs_a_yes_and_stays_unedited").split()} | {
    "cut_view_takes_minutes": "the compressor is cut"}
OLD = (HERE / "old_replays.txt").read_text().split()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    Project.close = lambda self: shutil.rmtree(self.tmp, ignore_errors=True)
    args = sys.argv[1:]
    jobs = int(args.pop(args.index("-j") + 1)) if "-j" in args else 4
    names = [a for a in args if a != "-j"] or list(TESTS)

    def one(name):
        t0 = time.time()
        try:
            TESTS[name][0]()
            return name, "", time.time() - t0
        except Exception as e:
            return name, f"{type(e).__name__}: {e}" if isinstance(e, AssertionError) else traceback.format_exc(), time.time() - t0
    failed = 0
    with ThreadPoolExecutor(jobs) as pool:
        for name, why, took in pool.map(one, names):
            print(f"{'FAIL' if why else 'pass'}  {name} ({took:.1f} s)" + (f"\n      {why[-1500:]}" if why else ""), flush=True)
            failed += bool(why)
    covered = {n for _, ns in TESTS.values() for n in ns}
    lost = [n for n in OLD if n not in covered | set(GONE) | set(CUT)]
    kept = [n for n in OLD if n in covered]
    print(f"\n{len(names) - failed} of {len(names)} pass. The {len(OLD)} old replays: {len(kept)} covered by these, "
          f"{len([n for n in OLD if n in GONE])} can't happen any more or are in real_use.py, {len([n for n in OLD if n in CUT])} belong to parts that are cut"
          + (f", NOBODY ACCOUNTS FOR {lost}" if lost else "."))
    return 1 if failed or lost else 0


if __name__ == "__main__":
    raise SystemExit(main())
