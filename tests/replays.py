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
    p.not_landed(r"used the \$0.25", "Shall I go on with up to")
    assert [c["budget"] for c in p.calls()] == [0.25, 0.15, 0.05], "each call has to get only what's left"
    p.go(yes="yes go on")
    p.landed() if "is ready" in p.out else p.not_landed("used the")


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
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(run.pid)], capture_output=True)
    else:
        os.killpg(run.pid, 9)
        subprocess.run(["pkill", "-f", str(p.tmp)], capture_output=True)
    run.wait()
    now = p.root / ".cupid" / "now.txt"
    os.utime(now, (time.time() - 60,) * 2)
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
    draw = "import os, pathlib\npathlib.Path(os.environ['CUPID_OUT'], 'C1-1.png').write_bytes(b'x')\n"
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
    "installed_skill_nobody_hears_of packet_points_at_no_skill skill_goes_to_the_wrong_role quoted_skill_name_blocks_every_pass look_list_leaves_out_scripts "
    "role_typo_swallows_the_skill skill_from_a_repo_is_named_by_the_clock second_skill_takes_the_first_ones_name changed_skill_registered_without_a_yes "
    "quarantine_misses_a_bad_skill skill_needs_a_yes_and_stays_unedited").split()} | {
    "cut_view_hides_a_failing_tests_name": "the compressor is cut", "cut_view_takes_minutes": "the compressor is cut"}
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
