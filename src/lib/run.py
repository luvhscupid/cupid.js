"""The conductor: from the user's words to a plan, and from their yes to a running app.

One process does everything between the yes and the result, and it is the one that proves and merges. So nothing on disk
is ever read back as proof: a task is done when its checks pass on the tree right now. Resuming after a crash, a changed
plan, and a second try are all the same road: run the checks, build what still fails."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path

import screen
import tools
from checks import Checks, run_command
from plan import PART, SCHEMA, allowed, has_code, machine, plan_hash, problems, show, skills_here, tidy, tracked_files
from roles import CHECKS_ANSWER, REPAIR_ANSWER, REVIEW_ANSWER, WORK_ANSWER, Team
from store import (PLUGIN, YES, WINDOWS, Stop, cap, cupid_dir, git, git_ok, head, identity, load_record, reads_as, remove_tree, save_record,
                   limit_in, said_since, settings, their_yes, user_said_yes, write_json, write_text)

TRIES = 3   # per task, and rounds for the whole run
CMD_START = ("The start file is a .cmd: begin with `@echo off` and `cd /d \"%~dp0\"`. Start a window app with `start \"\" pythonw app.py` (or "
             "the like), so no black window stays. What goes wrong then has to show in a message box.\n")
BIG = 600   # changed lines above which every task gets its own review
# Never committed, also when the project has no .gitignore yet
NOT_CODE = [f":(exclude,glob)**/{d}/**" for d in ("__pycache__", "node_modules", ".venv", ".pytest_cache", ".codanna")]
MANIFESTS = {"package.json", "requirements.txt", "pyproject.toml", "Pipfile", "setup.py", "Cargo.toml", "go.mod", "Gemfile",
             "composer.json", "pom.xml", "build.gradle"}


def listed(items: list[str]) -> str:
    return "; ".join(i.strip().rstrip(".") for i in items) + "."


class Run:
    def __init__(self, root: Path, rec: dict):
        self.root, self.rec = root, rec
        self.folder = cupid_dir(root) / "runs" / rec["run"]
        self.wt = self.folder / "wt"
        self.now = cupid_dir(root) / "now.txt"
        self.stop_file = cupid_dir(root) / "stop"
        self.team = Team(root, self.folder, rec, rec["limit"], self.tick, self.say, self.save)
        plan = self.folder / "plan.json"
        self.plan = json.loads(plan.read_text(encoding="utf-8")) if plan.is_file() else {}
        self.checks: Checks | None = None

    @property
    def brief(self) -> str:
        """The plan as the roles read it. The sketch is long and has its own file."""
        return json.dumps({k: v for k, v in self.plan.items() if k != "sketch"}, indent=1)

    # ------------------------------------------------------------ small things

    def say(self, line: str) -> None:
        """One line of progress: on the screen of the background task, in .cupid/now.txt and in the run's log."""
        stamped = f"{datetime.now():%H:%M:%S}  {line}"
        print(stamped, flush=True)
        write_text(self.now, stamped + "\n")
        with open(self.folder / "log.txt", "a", encoding="utf-8") as f:
            f.write(stamped + "\n")

    def heartbeat(self) -> None:
        """A run is alive while now.txt is fresh, also during a long install."""
        while True:
            time.sleep(3)
            try:
                os.utime(self.now)
            except OSError:  # not there yet, or Windows is replacing it right now
                pass

    def tick(self) -> None:
        if self.stop_file.exists():
            self.stop_file.unlink()
            raise Stop("Stopped, as you asked. What's built so far is kept.", kind="user")

    def save(self, **changes) -> None:
        self.rec.update(changes)
        save_record(self.root, self.rec)

    def tree(self, commit: str, name: str) -> Path:
        """A fresh checkout of one commit. Nobody has worked in it, so what works here works from the commit alone."""
        path = self.folder / name
        self.drop(path)
        git(self.root, "worktree", "add", "--detach", "--force", str(path), commit)
        return path

    def drop(self, path: Path) -> None:
        remove_tree(path)
        git(self.root, "worktree", "prune", check=False)

    def prepare(self, tree: Path) -> list[str]:
        for n, cmd in enumerate(self.plan["prepare"]):
            got = run_command(cmd, tree, self.folder / "out" / f"prepare-{n + 1}.txt", self.tick)
            if not got["ok"]:
                return [f"the install step `{cmd}` failed:\n{got['tail']}"]
        return []

    # ------------------------------------------------------------ planning

    def make_plan(self, words: str, change: bool) -> str:
        test = self.folder / "test"
        (test / "checks").mkdir(parents=True, exist_ok=True)
        (test / "standin").mkdir(exist_ok=True)
        self.save(state="planning", plan_hash="", locked="", questioned=[], changed_checks=[], reviews={}, accepted=None, told_outside=False, looked=False, ready=False,
                  fixing="", reply="")
        facts = (f"Computer: {'Windows' if WINDOWS else 'Linux'}. Project folder: {self.root}\n{machine()}\n"
                 f"{'The project has code. Read what the change touches before you plan.' if has_code(self.root) else 'The folder has no code yet: this is a new app.'}\n")
        skills = [f"- {name}: {what}" for name, (_, what) in skills_here(self.root).items()][:40]
        facts += "The user's Claude Code skills:\n" + "\n".join(skills) + "\n" if skills else ""
        ask = f"{facts}\nWhat the user wants, from Lead:\n{words}\n"
        if change:
            ask = f"{facts}\nThe current plan:\n{json.dumps(self.plan, indent=1)}\n\nWhat has to change, from Lead:\n{words}\n" \
                  "Give only the parts of the form that change, each one whole. What you leave out stays as it is."
        if change and not self.plan:  # the first one never held up, so there's nothing to change
            ask = f"{facts}\nWhat the user wants, from Lead:\n{self.rec.get('words', '')}\nAnd since then:\n{words}\n"
        session, tested, gaps = "", "", []
        for again in range(2):
            session = self._brain(ask, session, bool(self.plan) and (change or again > 0))
            gaps, tested = self._write_checks(change or again > 0, tested)
            if not gaps:
                break
            ask = "Test read the plan and can't check it as written. Fix that: give only the parts of the form that change, each one whole.\n- " + "\n- ".join(gaps)
        write_json(self.folder / "plan.json", self.plan)
        page, picture = self.folder / "sketch.html", self.folder / "sketch.png"
        for old in (page, picture):
            old.unlink() if old.exists() else None
        if self.plan.get("sketch"):
            write_text(page, self.plan["sketch"])
            screen.page_picture(page.as_uri(), picture)
        text = show(self.plan, self.root, gaps, f"{page}" + (f" (as a picture: {picture})" if picture.is_file() else ""))
        write_text(self.folder / "plan.md", text + "\n")
        self.save(state="planned", plan_hash=plan_hash(self.plan), checks_hash=self.checks.hash(), asked_at=time.time())
        return text

    def _brain(self, ask: str, session: str, part: bool) -> str:
        """`part`: there is a plan, and Brain gives only what changes in it. Writing it all again is what costs."""
        self.say("Brain is planning")
        for n in range(TRIES):
            answer, session = self.team.ask("brain", "brain", ask, self.root, PART if part or n else SCHEMA, "Read,Glob,Grep", session=session)
            self.plan = tidy({**self.plan, **answer} if part or n else answer)
            bad = problems(self.plan, self.root)
            if not bad:
                return session
            self.say(f"the plan goes back to Brain: {bad[0][:140]}")
            ask = "The plan can't be used yet. Fix these: give only the parts of the form that change, each one whole.\n- " + "\n- ".join(bad)
        raise Stop("I couldn't get a plan that holds up. What's still wrong: " + "; ".join(bad), kind="plan")

    def _write_checks(self, changed: bool, session: str = "") -> tuple[list[str], str]:
        """Test turns the plan into checks. Nothing it writes runs before the user's yes. Returns what can't be checked, and Test's
        chat: it goes on there when the plan is fixed, so it doesn't think it all through again."""
        self.say("Test is writing the checks")
        test = self.folder / "test"
        ask = (f"The plan:\n{self.brief}\n\nThe project (read only): {self.root}\n"
               f"{'The plan changed: bring the checks and the stand-in that are here in line with it.' if changed else ''}\n"
               f"drive.py, which you import:\n{(PLUGIN / 'lib' / 'drive.py').read_text(encoding='utf-8').split('import atexit')[0]}")
        for n in range(TRIES):
            answer, session = self.team.ask("test", "test", ask, test, CHECKS_ANSWER, "Read,Glob,Grep,Write,Edit", writes=True,
                                            session=session)
            self.checks = Checks(test / "checks")
            if answer["status"] == "gap" and answer["gaps"]:
                return answer["gaps"], session
            bad = self._check_problems()
            if not bad:
                return [], session
            self.say(f"the checks go back to Test: {bad[0][:140]}")
            ask = "These have to be fixed:\n- " + "\n- ".join(bad)
        raise Stop("I couldn't get checks that hold up for this plan. What's still wrong: " + "; ".join(bad), kind="plan")

    def _check_problems(self) -> list[str]:
        bad = self.checks.problems(self.plan, tracked_files(self.root))
        if not has_code(self.root) and self.plan["kind"] != "library" and not any((self.folder / "test" / "standin").iterdir()):
            bad.append("standin/ is empty: make the smallest fake of the app that passes the checks, so we know they can pass")
        return bad

    def new_checks(self) -> str:
        """The locked checks were touched. The plan is still the one with the user's yes, so Test writes its checks again."""
        for name in ("checks", "standin"):
            remove_tree(self.folder / "test" / name)
            (self.folder / "test" / name).mkdir()
        gaps, _ = self._write_checks(False)
        if gaps:
            raise Stop("Test can't check this plan any more: " + listed(gaps), "Shall I plan it differently?", "checks")
        self.save(locked="", checks_hash=self.checks.hash())
        return self.build()

    # ------------------------------------------------------------ building

    def build(self, fix: str = "") -> str:
        """From the user's yes to the result. `fix`: the user's words about what has to be different."""
        self.save(state="building", question="")
        started = time.time()
        self._get_ready()
        self._lock()
        if fix and f"Cupid-Task: {self.plan['tasks'][-1]['id']}" not in git(self.wt, "log", "--format=%B", f"{head(self.root)}..HEAD"):
            fix = ""  # nothing to repair yet: Work reads their words with its task
        if fix:
            self._work(f"The user says:\n{fix}\nChange the app so that's right, inside the plan.", "What the user asked for")
        for task in self.plan["tasks"]:
            self._task(task, last=task is self.plan["tasks"][-1])
        self._look()
        commit, review = self._finish()
        self._ask_about(commit, review)
        self._merge(commit)
        text = self._result(self._hand_over(), review, round((time.time() - started) / 60))
        self.save(state="done", ended=time.time())
        return text

    def _get_ready(self) -> None:
        missing = [t for t in tools.wanted(self.root, has_code(self.root)) if not tools.found(t)]
        self.rec["without"] = [t for t in missing if not (self.say(f"installing {t}") or tools.install(t))]
        if not (self.root / ".git").exists():
            git(self.root, "init", "-q")
        if not head(self.root):
            git(self.root, "add", "-A", "--", ".", *NOT_CODE)
            git(self.root, *identity(self.root), "commit", "-q", "--allow-empty", "-m", "Start")
        self._ask_about_strayed()
        status = git(self.root, "status", "--porcelain", "-uall", check=False).splitlines()
        # git() strips the first line's leading space, so split instead of slicing; new files matter only where the plan writes
        loose = [ln.split(maxsplit=1)[1] for ln in status if not ln.startswith("??") or allowed(ln[3:], self.plan)]
        if loose:
            raise Stop(f"You have changes that aren't committed yet: {', '.join(loose[:6])}. I'd build without them, and the merge "
                       "could collide with them.", "Shall I wait while you commit or put them aside, and then go on?", "dirty")
        branch = f"cupid/{self.rec['run']}"
        self._clear_locks(branch)
        git(self.root, "worktree", "prune")
        if not (self.wt / ".git").exists() or not self.rec.get("ready"):  # not there, or cut off before it was whole
            self.drop(self.wt)
            known = git(self.root, "rev-parse", "--verify", "-q", branch, check=False)
            if known and not self.rec.get("branch"):  # an old branch with this name, from a run that's gone
                git(self.root, "branch", "-m", branch, f"{branch}-old-{int(time.time())}")
                known = ""
            git(self.root, "worktree", "add", "--force", *([] if known else ["-b", branch]), str(self.wt), branch if known else "HEAD")
            self.save(branch=branch, onto=git(self.root, "rev-parse", "--abbrev-ref", "HEAD"))
            bad = self.prepare(self.wt)
            if bad and known:
                raise Stop(bad[0], "Shall I try again?")
            self.save(ready=True)

    def _clear_locks(self, branch: str) -> None:
        """git, killed in the middle, leaves a lock that stops it for ever. Only those of this run's own copies: no other run is going."""
        common = Path(self.root, git(self.root, "rev-parse", "--git-common-dir"))
        ours = [a for a in (common / "worktrees").glob("*") if (a / "gitdir").is_file()
                and self.folder.resolve() in Path((a / "gitdir").read_text(encoding="utf-8").strip()).resolve().parents]
        for lock in [*(x for a in ours for x in a.glob("*lock*")), common / "refs" / "heads" / f"{branch}.lock"]:
            lock.unlink() if lock.is_file() else None

    def _lock(self) -> None:
        """Prove the checks before Work may start: they fail on today's code and pass on Test's stand-in."""
        self.checks = Checks(self.folder / "test" / "checks")
        if self.rec.get("locked"):
            if self.checks.hash() != self.rec["locked"]:
                raise Stop("The checks were changed after they were locked, and not by Test. I won't judge the app with them.",
                           "Shall I have Test write them again?", "tampered")
            return
        if self.rec["checks_hash"] and self.checks.hash() != self.rec["checks_hash"]:
            raise Stop("The checks aren't the ones that belong to the plan you saw.", "Shall I have Test write them again?", "tampered")
        for n in range(TRIES + 1):
            bad = self._check_problems() or self._prove()
            if not bad:
                self.save(locked=self.checks.hash())
                self.say(f"{len(self.checks.ids)} checks locked: they fail without the app and pass on a stand-in")
                return
            if n < TRIES:
                self._fix_checks(bad, goes_on=True)
        raise Stop("Test couldn't write checks that work, so I can't promise anything about the app. The last problem: " + bad[0][:600],
                   "Shall I plan it differently?", "checks")

    def _prove(self) -> list[str]:
        self.say("trying the checks on today's code and on a stand-in")
        bad, base = [], self.tree(head(self.root), "base")
        self.prepare(base) if has_code(self.root) else None
        self._stop_our_app() if self.checks.on_screen(self.plan) else None
        for c, got in self.checks.run(self.checks.ids, base, self.plan, self.folder / "out" / "base", self.tick).items():
            if got["ok"]:
                bad.append(f"{c}.py already passes without the change, so it proves nothing. It printed:\n{got['tail']}")
        standin = self.folder / "test" / "standin"
        if any(standin.iterdir()):
            shutil.copytree(standin, base, dirs_exist_ok=True)
            self._executable(base)
            for c, got in self.checks.run(self.checks.ids, base, self.plan, self.folder / "out" / "standin", self.tick).items():
                if not got["ok"]:
                    bad.append(f"{c}.py fails on your own stand-in. Either the check is wrong or the stand-in is. It printed:\n{got['tail']}")
        self.drop(base)
        return bad

    def _fix_checks(self, bad: list[str], extra: str = "", goes_on: bool = False) -> dict:
        """`goes_on`: the same Test as the round before, which still knows its checks. A disputed check gets a fresh one."""
        self.say(f"back to Test: {bad[0].splitlines()[0][:140]}")
        self.save(checks_hash="")  # Test is changing them now; if we're cut off here, they're simply proven again
        answer, session = self.team.ask("test", "test", f"The plan:\n{self.brief}\n\ndrive.py is at "
                                  f"{PLUGIN / 'lib' / 'drive.py'}: read its first lines.\nYour checks are in checks/, the stand-in in "
                                  f"standin/. Fix this, and change nothing else:\n- " + "\n- ".join(bad) + extra, self.folder / "test",
                                  CHECKS_ANSWER, "Read,Glob,Grep,Write,Edit", writes=True, session=self.rec.get("fixing", "") if goes_on else "")
        self.save(fixing=session if goes_on else "")
        self.checks = Checks(self.folder / "test" / "checks")
        self.save(checks_hash=self.checks.hash())
        return answer

    # ------------------------------------------------------------ Work

    def _off_screen(self, ids: list[str]) -> list[str]:
        shown = self.checks.on_screen(self.plan)
        return [c for c in self.checks.ids if c in ids and c not in shown]

    def _failing(self, ids: list[str], tree: Path, name: str) -> list[str]:
        got = self.checks.run(ids, tree, self.plan, self.folder / "out" / name, self.tick)
        text = {c["id"]: c["text"] for c in self.plan["criteria"]}
        return [f"{c} ({text[c]}) isn't met. The check printed:\n{r['tail']}\nAll of it: {r['log']}" for c, r in got.items() if not r["ok"]]

    def _task(self, task: dict, last: bool) -> None:
        ids = self._off_screen(task["criteria"])
        built = f"Cupid-Task: {task['id']}" in git(self.wt, "log", "--format=%B", f"{head(self.root)}..HEAD")
        failing = self._failing(ids, self.wt, task["id"]) if ids else []
        self._clean()
        if (ids and not failing) or (not ids and built):
            self.say(f"{task['id']} {task['title']}: already there")
            return
        note = ""
        for n in range(1, TRIES + 1):
            self.say(f"Work builds {task['id']} {task['title']}" + (f", try {n}" if n > 1 else ""))
            changed = self._work(f"Your task now, {task['id']} {task['title']}: {task['do']}\nIt makes these true: "
                                 f"{', '.join(task['criteria'])}{note}", task["title"], task["id"])
            failing = self._failing(self._off_screen(task["criteria"]), self.wt, task["id"])
            self._clean()
            if not failing and (changed or ids):
                return
            if not last and (n == TRIES or n > 1 and not changed):  # its check may need what a later task makes: the whole app decides
                self.say(f"{task['id']} isn't right by itself yet; going on, the whole app is tried at the end")
                return
            note = "\n\nIt isn't right yet:\n- " + "\n- ".join(failing or ["you changed nothing"])
            if not last:
                note += "\n\nIf this can only pass once a later task is built, change nothing and say so."
        raise Stop(f"Work tried \"{task['title']}\" {TRIES} times and it still isn't right. {(failing or ['Nothing was changed'])[0][:700]}",
                   "Shall I try again, or do you want to change the plan?", "tries")

    def _look(self) -> None:
        """How it looks gets a turn of its own, once, when everything works. Squeezed in with the rest it comes out plain."""
        if self.plan["kind"] not in ("window", "web") or not self.plan.get("look") or self.rec.get("looked"):
            return
        self.say("Work gives it its look")
        self._work("Everything is built. Now only how it looks: go through these one by one and make each of them plainly true, then the "
                   "spacing, the type and the empty state. What it does stays exactly as it is.\n- " + "\n- ".join(self.plan["look"])
                   + (f"\nThe user said yes to this sketch, match it:\n{self.plan['sketch']}" if self.plan.get("sketch") else ""), "How it looks")
        self.save(looked=True)

    def _work(self, what: str, title: str, task: str = "") -> bool:
        """One turn of Work, committed by the program. Returns whether anything changed."""
        criteria = "\n".join(f"- {c['id']}: {c['text']}" for c in self.plan["criteria"])
        here = skills_here(self.root)
        skills = [str(here[s][0]) for s in self.plan["skills"] if s in here]
        prompt = (f"Your folder, and the only place you write: {self.wt}. It's a copy; the user's own project around it isn't yours.\n"
                  f"{self.plan['name']}: {self.plan['summary']}\nHow it's started: {self.plan['start'] or 'it is not started by itself'}\n"
                  f"{CMD_START if WINDOWS and self.plan['kind'] in ('window', 'web') else ''}"
                  f"Its running sign: {json.dumps(self.plan['running'])}\nShortcut: {self.plan['shortcut'] or 'none'}\n"
                  f"Everything it has to do:\n{criteria}\nNames and shapes others count on, exactly as written:\n- "
                  + "\n- ".join(self.plan["contract"] or ["none"]) + f"\nYou may create or change only: {', '.join(self.plan['files'])}\n"
                  f"Not in this version: {'; '.join(self.plan['not_now']) or 'nothing'}\n"
                  + (f"Read first: {', '.join(skills)}\n" if skills else "") + f"\n{what}"
                  + (f"\n\nWhat the user wrote with their last answer. Do it where it's about how you work or what you build, inside the plan:\n{said}"
                     if (said := self.rec.get("reply")) else ""))
        loose = self._loose() | self._touched()
        if self.rec.pop("unfinished", None):
            prompt += "\n\nYou were cut off in the middle of this. What you had written is in your folder: go on from there."
        try:
            answer, session = self.team.ask("work", "work", prompt, self.wt, WORK_ANSWER, "Read,Glob,Grep,Write,Edit,Bash", writes=True,
                                            commands=True, session=self.rec.get("session", ""))
        except Stop:  # the money ended, or the user said stop: what's there is paid for
            self._bring_home(loose)
            self.save(unfinished=self._commit(f"Unfinished: {title}"))
            raise
        self.save(session=session)
        self._bring_home(loose)
        changed = self._commit(title, task)
        if answer["status"] == "blocked":
            raise Stop(f"Work can't go on: {answer.get('why') or answer['what']}", "What should happen here?", "blocked")
        if answer["status"] == "check_wrong":
            self._question_check(answer)
        return changed

    def _loose(self) -> set[str]:
        """New files in the user's own project that the plan would let Work make."""
        return {f for f in git(self.root, "ls-files", "-o", "--exclude-standard", check=False).splitlines() if allowed(f, self.plan)}

    def _bring_home(self, before: set[str]) -> None:
        """Work built in the user's own folder instead of its copy. Take those files out again, and don't lose the work."""
        for f in sorted(self._loose() - before):
            kept = self.folder / "strayed" / f
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(self.root / f, kept)
            if not (self.wt / f).exists():
                (self.wt / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(kept, self.wt / f)
            self.say(f"Work wrote {f} in your own folder; I moved it to its copy")
        touched = self._touched() - before
        if touched:  # theirs to decide: it could be the user's own edit from this very moment
            self.save(strayed=sorted(touched | set(self.rec.get("strayed", []))))

    def _touched(self) -> set[str]:
        """Files the project already has, with changes nobody committed."""
        return set(git(self.root, "diff", "--name-only", "HEAD", check=False).splitlines())

    def _ask_about_strayed(self) -> None:
        still = sorted(self._touched() & set(self.rec.get("strayed", [])))
        if still:
            raise Stop(f"While Work was building, {', '.join(still)} changed in your own folder too. Work was meant to change only its copy, so "
                       "that's most likely its doing, unless you edited it just now. It's in the way of the merge.",
                       f"Shall I put those changes aside (kept in {self.folder / 'strayed'}) and go on?", "strayed")

    def put_aside(self) -> None:
        for f in sorted(self._touched() & set(self.rec.get("strayed", []))):
            kept = self.folder / "strayed" / f
            kept.parent.mkdir(parents=True, exist_ok=True)
            if (self.root / f).exists():
                shutil.copy2(self.root / f, kept)
            git(self.root, "checkout", "HEAD", "--", f)
        self.save(strayed=[])

    def _executable(self, tree: Path) -> None:
        start = tree / self.plan["start"]
        if self.plan["kind"] in ("window", "web") and start.is_file() and not WINDOWS:
            start.chmod(0o755)

    def _commit(self, title: str, task: str = "") -> bool:
        self._executable(self.wt)
        before = self.rec.get("commit")
        git(self.wt, "add", "-A", "--", ".", *NOT_CODE)
        if not git_ok(self.wt, "diff", "--cached", "--quiet")[0]:
            git(self.wt, *identity(self.wt), "commit", "-q", "--no-verify", "-m", title + (f"\n\nCupid-Task: {task}" if task else ""))
        self.save(commit=head(self.wt))
        return head(self.wt) != before

    def _clean(self) -> None:
        """Checks may leave files behind. Work's tree goes back to its commit; ignored files (installed packages) stay."""
        git(self.wt, "checkout", "-q", "--", ".", check=False)
        git(self.wt, "clean", "-fdq", "-e", "node_modules", "-e", ".venv", check=False)

    def _question_check(self, answer: dict) -> None:
        """Work says a check is wrong. A fresh Test decides, once per check. Whatever it changes is proven again, and the
        user hears about it before the merge: a check that changed after the app failed it can hide the very fault."""
        c, why = answer.get("check", ""), answer.get("why", "")
        if c not in self.checks.ids or c in self.rec.setdefault("questioned", []):
            return
        self.rec["questioned"].append(c)
        old = self.checks
        try:
            self._fix_checks([f"{c}: the one who builds the app says this check is wrong: {why}\nThat may be an excuse. Decide from the "
                              "plan alone. If the check asks for exactly what the plan says, leave it as it is and answer with changed empty."])
            bad = self._check_problems() or self._prove() if self.checks.hash() != old.hash() else []
        except BaseException:
            old.write_back(self.folder / "test" / "checks")
            raise
        if self.checks.hash() == old.hash():
            return
        if bad:
            old.write_back(self.folder / "test" / "checks")
            raise Stop(f"Test changed the check for {c} and it no longer holds up: {bad[0][:500]}", "Shall I plan it differently?", "checks")
        self.rec.setdefault("changed_checks", []).append(f"the check for {c} was changed after the app was built, because: {why[:300]}")
        self.save(locked=self.checks.hash())

    # ------------------------------------------------------------ the gate

    def _finish(self) -> tuple[str, dict]:
        """Rounds for the whole run. Returns the commit that passed everything, in this process, a moment ago."""
        passed: tuple[str, dict] | None = None  # the newest version that passed every check, whatever Test said about it
        for n in range(1, TRIES + 1):
            self._take_in_users_commits()
            commit = head(self.wt)
            wrong = self._gate(commit)
            outside = self._outside(commit)
            if outside and not self.rec.get("told_outside"):
                self.save(told_outside=True)
                wrong.append(f"files outside the plan were changed: {', '.join(outside)}. Undo that, unless the app can't work without it")
            review: dict = {}
            if not wrong:
                review = self._review(commit)
                if (self.rec.get("accepted") or [""])[0] == commit or (n == TRIES and review["faults"]):
                    return commit, review  # what Test still finds is the user's to accept or send back
                passed = commit, review
                wrong = [f"{f['what']} ({f['at']}). To see it: {f['how_to_see_it']}" for f in review["faults"]]
            if not wrong:
                return commit, review
            if n == TRIES:
                break
            self.say(f"not right yet, back to Work: {wrong[0].splitlines()[0][:160]}")
            self._work("The whole app was tried, and this isn't right:\n- " + "\n- ".join(wrong), "Fix what the tries showed")
        if passed:  # the repair broke more than it fixed: go back to the version that worked, and say what's wrong with it
            self.say("the last repair broke something, so I'm going back to the version that passed")
            git(self.wt, "reset", "-q", "--hard", passed[0])
            self.save(commit=passed[0])
            return passed
        raise Stop(f"After {TRIES} rounds it still isn't right, so I haven't merged it. {wrong[0][:800]}",
                   "Shall I try again, or do you want to change the plan?", "tries")

    def _take_in_users_commits(self) -> None:
        theirs = head(self.root)
        if git(self.root, "rev-parse", "--abbrev-ref", "HEAD") != self.rec["onto"]:
            raise Stop(f"Your project is on another branch now; this run started on `{self.rec['onto']}`.",
                       f"Can you switch back to `{self.rec['onto']}` so I can go on?", "branch")
        if not git_ok(self.wt, "merge-base", "--is-ancestor", theirs, "HEAD")[0]:
            self.say("taking in what you committed meanwhile")
            ok, text = git_ok(self.wt, *identity(self.wt), "merge", "--no-edit", theirs)
            if not ok:
                git(self.wt, "merge", "--abort", check=False)
                raise Stop(f"What you committed meanwhile collides with what was built: {text[:400]}", "Shall I build it again on top of your version?",
                           "collision")

    def _gate(self, commit: str) -> list[str]:
        """Everything a program can prove, on a fresh checkout of this commit: install, old tests, checks, real use."""
        self.say("trying the whole app from a fresh copy")
        tree = self.tree(commit, "gate")
        wrong = self.prepare(tree)
        for n, cmd in enumerate(self.plan["old_tests"]):
            got = run_command(cmd, tree, self.folder / "out" / "gate" / f"old-{n + 1}.txt", self.tick)
            wrong += [] if got["ok"] else [f"a test the project already had fails now, `{cmd}`:\n{got['tail']}\nAll of it: {got['log']}"]
        shown = self.checks.on_screen(self.plan)
        wrong += self._failing([c for c in self.checks.ids if c not in shown], tree, "gate")
        if shown and not wrong:
            self.say("using your screen and keyboard now, please don't type")
            self._stop_our_app()
            wrong = self._failing(shown, tree, "gate")
            if wrong:  # once more: a notification or a busy moment isn't the app's fault
                wrong = self._failing(shown, tree, "gate-again")
            self.say("your screen is free again")
        self.drop(tree)
        return wrong

    def _base(self, commit: str) -> str:
        return git(self.wt, "merge-base", head(self.root), commit)

    def _outside(self, commit: str) -> list[str]:
        changed = git(self.wt, "diff", "--name-only", self._base(commit), commit).splitlines()
        return [f for f in changed if f != ".gitignore" and not allowed(f, self.plan)]

    def _really_read(self, said: list[str], tree: Path) -> bool:
        """Whether Test names a file that's really there: by its path in the project or a full one, as this system or Git Bash
        writes it (E:\\x\\a.py, /e/x/a.py), and whatever it says next to it ("a.py: lines 1-9"). A full path has to lie in this run's folder."""
        run = f"/.cupid/runs/{self.rec['run']}/".lower()
        files = "|".join(re.escape(f.lower()) for f in [*tracked_files(tree), "out/change.diff"])
        for name in said:
            name = name.replace("\\", "/").lower()
            for hit in re.finditer(rf"(?<![\w.-])(?:{files})(?![\w/]|[.-]\w)", name):
                before = name[:hit.start()].removesuffix("./")
                if run in before or hit[0] != "out/change.diff" and not before.endswith("/"):
                    return True
        return False

    def _review(self, commit: str) -> dict:
        """A fresh Test looks for what the checks can't see, in a copy nothing is merged from."""
        code = git(self.wt, "rev-parse", f"{commit}^{{tree}}")  # the code itself: a reworded commit isn't new code
        known = self.rec.get("reviews", {}).get(code)
        if known:
            return known  # the same code gets the same answer: asking until it says yes isn't a review
        base = self._base(commit)
        tasks = [(t["id"], t["title"]) for t in self.plan["tasks"]]
        lines = sum(int(x) for ln in git(self.wt, "diff", "--numstat", base, commit).splitlines() for x in ln.split("\t")[:2] if x.isdigit())
        earlier = list({f["what"]: f for r in self.rec.get("reviews", {}).values() for f in r["faults"]}.values())
        since = self.rec.get("reviewed", "")
        parts = [f"the part \"{title}\" ({i})" for i, title in tasks] if lines > BIG and len(tasks) > 1 and not earlier else ["the whole change"]
        diff = self.folder / "out" / "change.diff"
        write_text(diff, git(self.wt, "diff", base, commit) + "\n")
        pictures = [p for p in sorted((self.folder / "out" / "gate").glob("*.png")) if p.read_bytes()[:4] == b"\x89PNG"][-6:]
        looks: list[dict] = []
        tree, found = self.tree(commit, "review"), {"faults": [], "extra_code": [], "not_tested": [], "read": []}
        for part in parts:
            self.say("Test reviews " + part)
            ask = (f"The plan:\n{self.brief}\n\nLook at {part}. The change is in {diff} ({lines} lines), the app in this "
                   "folder. Every check passed on it just now." + (f" Pictures of the app from those tries, look at them: "
                                                                   f"{', '.join(map(str, pictures))}" if pictures else ""))
            if earlier:
                ask += ("\nThis is a second look, only at the repair. Try each of these again, and say by number which are still there:\n"
                        + "\n".join(f"{n}. {f['what']} ({f['at']}). To see it: {f['how_to_see_it']}" for n, f in enumerate(earlier, 1))
                        + f"\nThen look at what the repair changed (git diff {since} {commit}): did it break something that worked before?\n"
                          "also_noticed is for the person and doesn't hold up the app: at most five short points, the worst first. Take over from the "
                          "first look only what's still true now:\n- " + "\n- ".join(self._last_review()["not_tested"] or ["nothing"]))
            for again in range(2):
                got, _ = self.team.ask("test", "review", ask, tree, REPAIR_ANSWER if earlier else REVIEW_ANSWER, "Read,Glob,Grep,Bash", commands=True)
                if self._really_read(got["read"], tree):
                    break
                ask += "\nName the files you really read, by their path."
            else:
                raise Stop("Test gave a review without reading the code, twice.", "Shall I try again?", "role")
            if earlier:
                again_there = [{**earlier[f["number"] - 1], "how_to_see_it": f["how_to_see_it"]} for f in got["still_there"]
                               if 0 < f["number"] <= len(earlier)]
                broke = [{**f, "seen": f["worked_before"]} for f in got["broken_by_the_repair"]]
                got = {"faults": again_there + broke, "look": got["look"], "not_tested": got["also_noticed"], "extra_code": self._last_review()["extra_code"], "read": got["read"]}
            for key in found:
                found[key] += got[key]
            looks += got["look"]
        self.drop(tree)
        self._judge_looks(looks, bool(pictures), found)
        # What Test only suspects doesn't stop the app; the user hears it as not tested.
        found["not_tested"] += [f["what"] for f in found["faults"] if not f["seen"]]
        found["faults"] = [f for f in found["faults"] if f["seen"]]
        self.rec.setdefault("reviews", {})[code] = found
        self.save(reviewed=commit, reviewed_code=code)
        return found

    def _last_review(self) -> dict:
        return self.rec.get("reviews", {}).get(self.rec.get("reviewed_code"), {"not_tested": [], "extra_code": []})

    def _judge_looks(self, looks: list[dict], pictures: bool, found: dict) -> None:
        """Every look line gets an answer from a picture: wrong is a fault, not a small note, and unseen is said as unseen."""
        for n, line in enumerate(self.plan.get("look", []), 1):
            said = [a for a in looks if a["number"] == n] if pictures else []
            wrong = next((a for a in said if a["ok"] == "no"), None)
            if wrong:
                found["faults"].append({"at": "the picture", "what": f"it doesn't look as planned (\"{line}\"): {wrong['what']}",
                                        "how_to_see_it": "look at it", "seen": True})
            elif not any(a["ok"] == "yes" for a in said):
                found["not_tested"].append(f"nobody has seen whether it looks as planned: {line}")

    def _ask_about(self, commit: str, review: dict) -> None:
        """What the yes to the plan didn't cover. One question for all of it, tied to these points on this commit."""
        points = [f"it also changed `{f}`, which the plan didn't name" for f in self._outside(commit)]
        changed = git(self.wt, "diff", "--name-only", self._base(commit), commit).splitlines()
        if not self.plan["installs"]:
            points += [f"`{f}` changed, so it may need packages the plan didn't name" for f in changed if Path(f).name in MANIFESTS]
        points += self.rec.get("changed_checks", [])
        points += [f"Test still finds this wrong: {f['what']} To see it: {f['how_to_see_it']}" for f in review["faults"]]
        if points and self.rec.get("accepted") != [commit, points]:
            self.save(points=[commit, points])
            raise Stop("It passes every check, but this isn't covered by your yes:\n- " + "\n- ".join(points), "Shall I merge it like this?", "merge")

    def _merge(self, commit: str) -> None:
        self._ask_about_strayed()
        added = git(self.wt, "diff", "--name-only", "--diff-filter=A", self._base(commit), commit).splitlines()
        theirs = [f for f in added if (self.root / f).exists()]  # git would write over it without a word when it's an ignored file
        if theirs:
            raise Stop(f"It passes, but you have a {theirs[0]} of your own, which isn't in git, exactly where a new file has to go. I won't write over it.",
                       "Can you move or rename it, and then say go on?", "retry")
        ok, text = git_ok(self.root, "merge", "--ff-only", commit)
        if not ok:
            raise Stop(f"It passes, but git couldn't merge it into `{self.rec['onto']}`: {text[:400]}", "Shall I try again?", "retry")
        self.say(f"merged into {self.rec['onto']}")
        self.drop(self.wt)
        git(self.root, "branch", "-D", self.rec["branch"], check=False)

    # ------------------------------------------------------------ handing over

    def _stop_our_app(self) -> None:
        """The copy an earlier run started for the user would hold the shortcut or the port."""
        old = self.rec.get("app") or {}
        if old.get("id"):
            still = {screen.ours(p) for p, born in zip(old["pids"], old["born"]) if screen.born(p) == born}  # not another program with its number
            running = screen.processes_of(old["id"], still)
            self.say("closing your running copy of the app: it would answer in place of the new one") if running else None
            screen.kill(running)

    def _hand_over(self) -> dict:
        """Start the app for the user from their own folder, and see its running sign. {"running": what was seen or ""}."""
        if self.plan["kind"] not in ("window", "web"):
            return {}
        self._stop_our_app()
        file, app_id, log = self.root / self.plan["start"], uuid.uuid4().hex, cupid_dir(self.root) / "app.log"
        if self.plan["running"].get("file"):
            sign = self.root / self.plan["running"]["file"]
            sign.unlink() if sign.is_file() else None
        title, before = self.plan["running"].get("window", "").lower(), set(screen.windows()) if self.plan["running"].get("window") else set()
        # a folder or a browser tab can have the app's name in its title too, so only the exact title means it's there already
        already = next((f'the window "{t}"' for _, t in screen.windows().values() if t.lower() == title), "") if title \
            else screen.ready(self.plan["running"], self.root)
        if already:
            return {"running": "", "why": f"{already} was there before I started it, so an older copy may still be running"}
        try:
            if WINDOWS:  # Explorer starts it, so it doesn't end with this chat
                import subprocess
                subprocess.run(["explorer.exe", str(file)])
                pid = 0
            else:
                pid = screen.start(file, app_id, log)
        except OSError as e:
            return {"running": "", "why": str(e)}
        end, seen, pids = time.time() + 20, "", {pid} - {0}
        while not seen and time.time() < end:
            seen = screen.ready(self.plan["running"], self.root, before=before)
            time.sleep(0.1)
        if seen and title:
            pids |= {screen.ours(p) for w, (p, t) in screen.windows().items() if w not in before and title in t.lower()}
        if seen and self.plan["running"].get("url"):
            pids |= screen.serving(self.plan["running"]["url"])
        pids = sorted(screen.processes_of(app_id, pids))
        self.save(app={"id": app_id, "pids": pids, "born": [screen.born(p) for p in pids]})
        said = "" if seen else screen.last_words(file) or (log.read_text(errors="replace").strip()[-400:] if log.is_file() else "")
        return {"running": seen, "why": "" if seen else "it didn't show its running sign within 20 s" + (f". It said: {said}" if said else "")}

    def _result(self, hand: dict, review: dict, minutes: int) -> str:
        """What Lead tells the user. Every line comes from something this process did or saw."""
        p, out = self.plan, []
        core = next(c for c in p["criteria"] if c.get("core"))
        if hand.get("running"):
            out.append(f"{p['name']} is running: I started `{p['start']}` and saw {hand['running']}.")
        elif hand:
            out.append(f"{p['name']} is built and passes its checks, but it is NOT running now: {hand['why']}. Start it with `{p['start']}`.")
        else:
            out.append(f"{p['name']} is ready" + (f": `{p['start']}`." if p["start"] else "."))
        out.append(f"How to use it: {p['how_to_use']}")
        tried = [c for c in p["criteria"] if c["id"] in self.checks.ids]
        out.append("Proven by checks on the merged code: " + listed([c["text"] for c in tried]))
        if core["id"] in self.checks.ids and p["kind"] == "window":
            out.append(f"Tried for real, with real key presses on this screen: {listed([core['text']])}")
        untested = [f"{c['text']} ({c['manual']})" for c in p["criteria"] if c.get("manual")] + review.get("not_tested", [])
        if p["kind"] == "web" and not list((self.folder / "out" / "gate").glob("*.png")):
            untested.append("how the page looks in a browser")
        if p["kind"] == "window" and not WINDOWS and settings(self.root).get("also_windows"):
            untested.append("Windows")
        out.append("NOT tested, or not handled: " + (listed(untested) if untested else "nothing I know of."))
        for label, items in (("Still for you to do", p["you_do"]), ("Different from the plan, with your yes", (self.rec.get("accepted") or [0, []])[1]),
                             ("Worth cleaning up some day", [f"{e['what']} ({e['at']})" for e in review.get("extra_code", [])]),
                             ("Went without", self.rec.get("without") or [])):
            if items:
                out.append(f"{label}: " + listed(items))
        pictures = [str(p) for c in self.checks.ids for p in sorted((self.folder / "out" / "gate").glob(f"{c}-*.png"))[-1:]]
        if pictures:
            out.append("Only Test has looked at it so far. Look at these pictures yourself, as the user would, before you say it looks right: " + ", ".join(pictures))
        out.append(f"The roles used ${self.rec.get('spent', 0):.2f} at list price in {self.rec.get('calls', 0)} calls; building took {minutes} minutes. "
                   "That leaves out this chat itself.")
        text = "\n".join(out)
        write_text(self.folder / "result.md", text + "\n")
        self.say("done")
        return text


# ---------------------------------------------------------------- the commands

def alive(root: Path) -> bool:
    beat = root / ".cupid" / "now.txt"
    return load_record(root).get("state") in ("planning", "building", "trying") and beat.is_file() and time.time() - beat.stat().st_mtime < 15


def new_run(root: Path, words: str) -> dict:
    runs = cupid_dir(root) / "runs"
    runs.mkdir(exist_ok=True)
    number = max([int(p.name[:3]) for p in runs.iterdir() if p.name[:3].isdigit()], default=0) + 1
    slug = "-".join(re.findall(r"[a-z0-9]+", words.lower())[:4]) or "run"
    (runs / f"{number:03d}-{slug}").mkdir()
    old = load_record(root)
    rec = {"run": f"{number:03d}-{slug}", "root": str(root), "words": words, "limit": cap(root), "offer": old.get("offer", 0), "spent": 0,
           "app": old.get("app"), "ever": old.get("ever", 0),
           "open": old.get("open")}
    if old.get("run") and not (old.get("state") in ("done", "dropped") or old.get("state") == "tried" and old.get("passed")):
        # what's unfinished goes on under the same limit, also as a new plan or a new try
        rec.update(spent=old.get("spent", 0), sessions=old.get("sessions", {}), more=old.get("more", 0), out_of_money=old.get("out_of_money", 0))
        rec["limit"] = round(cap(root) + rec["more"], 2)
        more_money(root, rec)
    return rec


def more_money(root: Path, rec: dict) -> None:
    """Only the user's yes to that question raises the limit, once per question."""
    if rec.get("out_of_money") and user_said_yes(root, rec["out_of_money"]):
        offer = rec.get("offer") or cap(root)  # what the question named, whatever was set since
        rec.update(more=round(rec.get("more", 0) + offer, 2), limit=round(rec["limit"] + offer, 2), out_of_money=0)


def their_limit(root: Path, rec: dict, text: str) -> None:
    """A limit in the user's own words counts, up or down. A setting alone never changes what they said yes to."""
    if named := limit_in(text):
        limit = round(named[0] + (rec.get("spent", 0) if named[1] else 0), 2)
        rec.update(more=round(limit - cap(root), 2), limit=limit, out_of_money=0)


def guarded(run: Run, work) -> str:
    """Run it, and turn every way it can end into words for the user and a state the next command understands."""
    run.stop_file.unlink() if run.stop_file.exists() else None
    threading.Thread(target=run.heartbeat, daemon=True).start()
    try:
        return work()
    except Stop as s:
        run.save(state="planned" if s.kind == "dirty" and not run.rec.get("locked") else "asking", kind=s.kind, question=s.ask, asked_at=time.time(), said=s.say,
                 **({"out_of_money": time.time(), "offer": cap(run.root)} if s.kind == "money" and s.ask else {}))
        run.say(f"stopped: {s.say.splitlines()[0][:160]}")
        return s.say + (f"\nASK THE USER: {s.ask}" if s.ask else "")
    except Exception as e:  # a fault in Cupid.js itself: say so plainly, keep the details, leave the run where it can go on
        write_text(run.folder / "crash.txt", traceback.format_exc())
        run.save(state="asking", kind="crash", question="Shall I try once more?", asked_at=time.time())
        run.say("stopped: Cupid.js itself failed")
        return (f"Cupid.js itself failed ({type(e).__name__}: {str(e)[:300]}). That isn't the app's fault, and nothing was merged by it. The details "
                f"are in {run.folder / 'crash.txt'}\nASK THE USER: Shall I try once more?")


def cmd_plan(root: Path, words: str, change: bool) -> str:
    if alive(root):
        raise Stop("A run is already going in this project. `cupid status` shows where it is, `cupid stop` ends it.")
    rec = load_record(root)
    if not words.strip():
        raise Stop("Give me the user's words on stdin.")
    if change and not (rec.get("run") and rec["state"] in ("planned", "asking")):
        raise Stop("There's no open plan to change. Start a new one without --change.")
    if not change:
        if rec.get("state") == "asking" and rec.get("branch") and git(root, "rev-parse", "--verify", "-q", rec["branch"], check=False):
            print(f"(the unfinished run {rec['run']} is left alone; its code stays on the branch {rec['branch']})", flush=True)
        rec = new_run(root, words)
    else:
        rec["limit"] = round(cap(root) + rec.get("more", 0), 2)  # the new plan names it, and waits for a yes of its own
        more_money(root, rec)
    run = Run(root, rec)
    text = guarded(run, lambda: run.make_plan(words, change))
    return text if run.rec["state"] != "planned" else (
        f"{text}\n\n---\nFOR LEAD: show the user this plan in your own voice, keeping every line of what the yes covers. "
        "Say it if something in it looks wrong to you. Then ask: Shall I build it? Their yes has to come after this. Then run: cupid go\n"
        "If they want it different: cupid plan --change, with their words on stdin.")


def cmd_go(root: Path, fix: bool) -> str:
    if alive(root):
        raise Stop("It's already going. `cupid status` shows where it is.")
    rec = load_record(root)
    state = rec.get("state")
    if state not in ("planned", "asking", "building"):
        raise Stop("There's no plan waiting. Make one with `cupid plan`.")
    run = Run(root, rec)
    if state == "asking" and (rec["kind"] == "plan" or not rec.get("plan_hash")):
        raise Stop("There's no plan to build yet. Make one with `cupid plan`.")
    if plan_hash(run.plan) != rec.get("plan_hash"):
        raise Stop("The plan file isn't the plan the user saw. Make it again with `cupid plan --change`.")
    if fix:
        words = said_since(root, rec["asked_at"])
        if state != "asking" or not words:
            raise Stop("--fix sends the user's own answer to Work, and they haven't said anything since the question. Ask them first.")
        run.save(reply="\n".join(words))
        # their yes to more work means new tries; the money cap stays, unless they name another
        their_limit(root, rec, next((w for w in reversed(words) if limit_in(w) and reads_as(w) != "no"), ""))
        run.team.limit = rec["limit"]
        return guarded(run, lambda: run.build(fix="\n".join(words)))
    if state in ("planned", "asking") and not user_said_yes(root, rec["asked_at"]):
        said = said_since(root, rec["asked_at"])
        if state == "asking" and said and reads_as(said[-1]) != "no" and set(re.findall(r"\w+", said[-1].lower())[:1]) & YES:
            raise Stop("They began with a yes and said something more. If they want to go on that way, don't ask again: `cupid go --fix` hands "
                       "all of it to Work. If it changes the plan itself: cupid plan --change.")
        raise Stop("The user hasn't said a plain yes since the question"
                   + (f" \"{rec['question']}\"" if rec.get("question") else " about the plan") + ". Ask them, then run this again. "
                   "If they want something changed: cupid plan --change" + (" or cupid go --fix." if state == "asking" else "."))
    if state == "asking" and rec["kind"] == "money":
        more_money(root, rec)
    if state != "building":  # what stands next to a yes reaches Work too; a bare yes says nothing more
        rec["reply"] = "\n".join(w for w in said_since(root, rec["asked_at"]) if len(w.split()) > 3)
        their_limit(root, rec, their_yes(root, rec["asked_at"]))
    run.team.limit = rec["limit"]
    if state == "asking" and rec["kind"] == "merge":
        rec["accepted"] = rec["points"]
    if state == "asking" and rec["kind"] == "strayed":
        run.put_aside()
    if state == "asking" and rec["kind"] == "tampered":
        return guarded(run, run.new_checks)
    return guarded(run, run.build)


def cmd_read(root: Path, what: str) -> str:
    """/js:read: a fresh Test reviews code that's there. It changes nothing and runs nothing."""
    if os.environ.get("CUPID_MOST_USD"):
        raise Stop("There's a fixed limit on this project, and a separate read isn't counted in it.")
    folder = cupid_dir(root) / "reads" / f"{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    rec = {"spent": 0}
    got, _ = Team(root, folder, rec, cap(root), lambda: None, print).ask(
        "test", "review", f"There's no plan and no change: review the code as it is. What to look at: {what or 'the whole project'}. "
        "Run nothing.", root, REVIEW_ANSWER, "Read,Glob,Grep")
    lines = [f"- {f['at']}: {f['what']} To see it: {f['how_to_see_it']}" for f in got["faults"]]
    lines += [f"- {e['at']}: {e['kind']} code: {e['what']}" for e in got["extra_code"]]
    text = "\n".join([f"{len(got['faults'])} faults found.", *lines, f"Read: {', '.join(got['read'])}", f"${rec['spent']:.2f} at list price"])
    write_text(folder / "report.md", text + "\n")
    return text


def cmd_drop(root: Path) -> str:
    """The proper way to end a run without merging. The user's own project was never touched; the work stays on its branch."""
    rec = load_record(root)
    if alive(root):
        raise Stop("It's still going. `cupid stop` first.")
    if rec.get("state") not in ("planned", "asking", "building"):
        raise Stop("There's no open run to end.")
    if not said_since(root, rec["asked_at"]):
        raise Stop("Ending a run without merging is the user's call, and they haven't said anything since the last question.")
    run = Run(root, rec)
    run.drop(run.wt)
    run.save(state="dropped", ended=time.time())
    return "Ended without merging. Your project is as it was." + (f" What was built is on the branch {rec['branch']}." if rec.get("branch") else "")


def cmd_status(root: Path) -> str:
    rec = load_record(root)
    if not rec:
        return "Nothing has been built with Cupid.js here yet."
    state = {"planning": "planning", "planned": "the plan waits for the user's yes", "building": "building", "asking": "waiting for the user",
             "done": "done", "dropped": "ended without merging",
             "trying": "trying the app", "tried": "tried, on the light road"}[rec["state"]]
    if rec["state"] in ("planning", "building", "trying") and not alive(root):
        state = {"building": "it was cut off. `cupid go` carries on where it was", "planning": "planning was cut off. Start it again",
                 "trying": "the try was cut off. " + ("`cupid try --again` starts it again" if rec.get("locked") else "Start it again")}[rec["state"]]
    now = root / ".cupid" / "now.txt"
    return f"{rec['run']}: {state}. ${rec.get('spent', 0):.2f} of ${rec['limit']:.2f} used.\n" + (now.read_text(encoding="utf-8") if now.is_file() else "") \
        + (f"{rec.get('said', '')}\nQuestion: {rec['question']}" if rec["state"] == "asking" and rec.get("question") else "")


def cmd_stop(root: Path) -> str:
    if not alive(root):
        return "Nothing is running here."
    write_text(cupid_dir(root) / "stop", "")
    for _ in range(100):
        time.sleep(0.2)
        if load_record(root).get("state") not in ("planning", "building", "trying"):
            return "Stopped. What's built so far is kept."
    return "I asked it to stop; it hasn't answered yet."
