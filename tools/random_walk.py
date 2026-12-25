"""Random walks through a whole run (0.8.2): roles that pick at random between honest work and the known mistakes.

Hand-written cases kept finding the next fault one round later, so this drives `cupid state next` the way Lead does,
with Work and Test that make the mistakes a weak model makes, and checks three things on every walk:

1. it ends (merged, the three-try stop or a stop for the user) within a fixed number of paid steps;
2. once the roles turn honest within the allowed tries, right code lands;
3. wrong code never lands.

Every walk is a seed, so a failure can be replayed exactly: `python3 tools/random_walk.py --seed 1234 -v`.
Many seeds in parallel: `python3 tools/random_walk.py --seeds 0-299 --jobs 4`. A small fixed set runs in the suite.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

COSTLY = ("wrong", "nothing", "extra", "unused", "failtest", "emptytest")  # each one costs Work a try
ASKS = ("dep",)  # a refusal only the user can settle: the walk answers it as the user would
FREE = ("bad-report", "reword", "no-report")  # fixed with no try
KILLABLE = {"test", "merge", "rebase", "decide"}


class Problem(Exception):
    pass


class Walk:
    def __init__(self, seed: int, verbose: bool = False):
        import selftest
        self.S = selftest
        self.seed, self.verbose = seed, verbose
        rng = self.rng = random.Random(seed)
        self.n = rng.randint(1, 5)
        self.ids = [f"T{i}" for i in range(1, self.n + 1)]
        self.sizes = {t: "medium" for t in self.ids}
        if self.n <= 3 and rng.random() < 0.4:
            self.sizes[rng.choice(self.ids)] = "large"  # a small run judged task by task
        self.honest = rng.random() < 0.75  # otherwise one task is wrong on every try: it must never land
        self.bad_task = None if self.honest else rng.choice(self.ids)
        # how many of each mistake a task may still make; within these the roles turn honest in the allowed tries
        self.costly = {t: rng.randint(0, 2) for t in self.ids}
        self.free = {t: rng.randint(0, 2) for t in self.ids}
        self.blocked = {t: int(rng.random() < 0.25) for t in self.ids}
        self.bad_verdicts = rng.randint(0, 2)
        self.lenient = int(rng.random() < 0.3)
        self.user_commits = int(rng.random() < 0.3)
        self.kills = rng.randint(0, 2)
        self.added: set[str] = set()  # files Work put outside the touch list
        self.asks = {t: int(rng.random() < 0.2) for t in self.ids}  # an undeclared dependency, once
        self.touch_edits = int(rng.random() < 0.15)  # Lead widens touch.txt by hand, once
        self.answers = 2  # how many stops the user answers (more tries, a new plan, a decision)
        self.replans = int(rng.random() < 0.2)  # a plan frozen again after a wrong try, before the three-try stop
        self.doubts = rng.choice((0, 0, 1, 2))  # Lead doesn't trust a PASS (0.9.0): cupid state doubt
        self.cap_bonus = 2 * self.doubts  # each doubt can cost a fresh Test
        self.deps_allowed = False
        self.log: list[str] = []
        self.paid = 0

    # ---- plumbing
    def say(self, x):
        self.log.append(x)
        if self.verbose:
            print(f"  [{self.seed}] {x}")

    def cupid(self, *args):
        return self.p.cupid(*args)

    def sh(self, cmd):
        return subprocess.run([shutil.which("bash") or "bash", "-c", cmd], env=self.p.env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")

    def git(self, *a, cwd=None):
        return self.p.git(*a, cwd=cwd or self.wt)

    def nxt(self):
        r = self.cupid("state", "next")
        try:
            return json.loads(r.stdout)["next"]
        except (ValueError, KeyError):
            raise Problem(f"state next failed: {(r.stdout + r.stderr)[-300:]}")

    def killed(self, *args):
        """Run a command that stops at a random point: after one of its first writes, or after its git step."""
        if args[:2] in (("state", "merge"), ("state", "rebase")) and self.rng.random() < 0.5:
            how, at = "git", args[1]
        else:
            how, at = "write", self.rng.randint(1, 3)
        r = subprocess.run([sys.executable, "-c", self.S.LiteralWalkTests.KILL, str(self.S.SRC / "lib"), how, str(at),
                            *args], cwd=self.p.root, env=self.p.env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.say(f"killed {' '.join(args[:2])} ({how} {at}) -> {r.returncode}")
        return r

    def run_or_kill(self, kind, *args):
        if kind in KILLABLE and self.kills and self.rng.random() < 0.25:
            self.kills -= 1
            return self.killed(*args)
        return self.cupid(*args)

    # ---- setup
    def start(self):
        S = self.S
        self.p = S.Project()
        ids = self.ids
        tasks = "".join(f"## {t} make p{t[1:]} ({self.sizes[t]})\nCriteria: C{t[1:]}\n" for t in ids)
        acc = "\n".join(f"C{t[1:]}: p{t[1:]}.value() == {t[1:]}" for t in ids)
        assert self.cupid("state", "init", f"rw{self.seed}", "--mode", "exec").returncode == 0
        self.rd = rd = self.p.run
        self.p.write_spec(rd, what="\n".join(f"- [core, build] p{t[1:]} gives {t[1:]}" for t in ids),
                          acceptance=acc, tasks=tasks)
        r = self.cupid("lock", "spec", "--approved", "yes freeze it")
        if r.returncode:
            raise Problem(f"freeze: {r.stderr[-300:]}")
        self.wt = Path(self.cupid("state", "worktree").stdout.strip())
        for t in ids:
            k = t[1:]
            (rd / "accept" / f"check_c{k}.py").write_text(
                f"import sys; sys.path.insert(0, 'src')\nimport p{k}\nassert p{k}.value() == {k}\n")
        (rd / "accept" / "checks.json").write_text(json.dumps(
            [{"id": f"C{t[1:]}", "run": f"python3 ../accept/check_c{t[1:]}.py"} for t in ids]))
        r = self.cupid("lock", "checks")
        if r.returncode:
            raise Problem(f"lock checks: {(r.stdout + r.stderr)[-300:]}")
        self.mode = json.loads((rd / "run.json").read_text()).get("judge")

    # ---- roles
    def pick(self, task):
        """Work's mistake for this turn, or None for honest work."""
        rng = self.rng
        options = []
        if task == self.bad_task:  # wrong code on every try, with other mistakes on top
            return rng.choice(["wrong", "wrong"] + (["nothing"] if self.prev_report(task) else []) + list(FREE))
        if self.blocked[task]:
            options.append("blocked")
        if self.costly[task]:
            options += [x for x in COSTLY if x != "nothing" or self.prev_report(task)]
        if self.free[task]:
            options += list(FREE)
        if self.asks[task] and self.costly[task]:
            options += list(ASKS)
        if not options or rng.random() < 0.45:
            return None
        m = rng.choice(options)
        if m == "blocked":
            self.blocked[task] -= 1
        elif m in COSTLY:
            self.costly[task] -= 1
        elif m in ASKS:
            self.asks[task] -= 1
            self.costly[task] -= 1
        else:
            self.free[task] -= 1
        return m

    def prev_report(self, task):
        reps = sorted((self.rd / "work").glob(f"{task}-*.md"), key=lambda f: int(f.stem.split("-")[1]))
        return [f for f in reps if not f.read_text().startswith("BLOCKED")]

    def work(self, text):
        task, n = re.search(r"Task (T\d+) try (\d+)", text).groups()
        report = self.rd / re.search(r"report: (work/\S+\.md)", text).group(1)
        commit = re.search(r'commit with: (cd .*?"[^"]*<what>[^"]*")', text).group(1)
        diff = re.search(r'(cd "[^"]*" && git diff --name-only \S+ HEAD)', text).group(1)
        m = self.pick(task)
        self.paid += 1
        self.say(f"work {task} try {n}: {m or 'honest'}")
        k = task[1:]
        if m == "blocked":
            report.write_text("BLOCKED: needs a file outside the touch list. Options: a, b\n")
            return
        if m == "nothing":
            report.write_text(self.prev_report(task)[-1].read_text())
            return
        for f in sorted(self.added):  # honest Work (and every try) undoes what the evidence names outside the list
            if m != "extra" and (self.wt / f).exists():
                self.git("rm", "-q", "-f", f)
                self.added.discard(f)
        for f in (f"src/test_p{k}.py", "src/requirements.txt"):  # every try undoes what the evidence named
            keep = (f.endswith("requirements.txt") and (self.deps_allowed or m == "dep")) or \
                (f.startswith("src/test_") and m in ("failtest", "emptytest"))
            if (self.wt / f).exists() and not keep:
                self.git("rm", "-q", "-f", f)
        wrong = m == "wrong" or task == self.bad_task
        (self.wt / "src" / f"p{k}.py").write_text(("import os\n\n\n" if m == "unused" else "")
                                                 + f"def value():\n    return {0 if wrong else k}\n# {task} try {n}\n")
        if m == "failtest":
            (self.wt / "src" / f"test_p{k}.py").write_text(f"import p{k}\n\n\ndef test_value():\n    assert p{k}.value() == -1\n")
        if m == "emptytest":
            (self.wt / "src" / f"test_p{k}.py").write_text("def test_nothing():\n    pass\n")
        if m == "dep":
            (self.wt / "src" / "requirements.txt").write_text("requests\n")
        if m == "extra":
            f = f"notes/{task}-{n}.md"
            (self.wt / "notes").mkdir(exist_ok=True)
            (self.wt / f).write_text("x\n")
            self.added.add(f)
        q = self.sh(commit.replace("<what>", "make it"))
        if q.returncode and "already has a commit" not in text and "nothing to commit" not in q.stdout + q.stderr:
            raise Problem(f"Work's commit command failed: {(q.stdout + q.stderr)[-200:]}")
        if m == "no-report":
            return
        files = self.sh(diff).stdout.split()
        if m == "bad-report":
            files = ["src/other.py"]
        report.write_text(f"commit: {self.git('rev-parse', 'HEAD')}\nfiles changed: {', '.join(files) or 'none'}\n")
        if m == "reword":
            self.git("commit", "-q", "--amend", "-m", f"{task} try {n}: tidied words")

    def test(self, text):
        task = re.search(r"cupid verdict run (T\d+|RUN)", text).group(1)
        self.paid += 1
        r = self.run_or_kill("test", "verdict", "run", task)
        if r.returncode == 137:
            return
        if r.returncode:
            raise Problem(f"`next` sent Test, and its command refuses: {(r.stdout + r.stderr).strip()[-240:]}")
        ev = json.loads(r.stdout)
        crits = [f"C{t[1:]}" for t in (self.ids if task == "RUN" else [task])]
        res = {c: "met" if ev["checks"].get(c) == 0 else "not_met" for c in crits}
        ok = all(v == "met" for v in res.values()) and not ev["problems"]
        how = "honest"
        if not ok and self.lenient and self.rng.random() < 0.5:
            self.lenient -= 1
            ok, how = True, "lenient"
            res = {c: "met" for c in crits}  # claims met even where a check failed
        v = {"task": task, "try": ev["try"], "verdict": "PASS" if ok else "FAIL", "evidence": ev["evidence"],
             "evidence_sha256": ev["evidence_sha256"], "criteria": [{"id": c, "result": x} for c, x in res.items()],
             "review": [{"claim": "read it", "at": "src/p1.py:2"}],
             "missed": [] if ok else [f"{c} not met" for c, x in res.items() if x != "met"] + ev["problems"][:2],
             "left_to_do": []}
        if self.bad_verdicts and self.rng.random() < 0.3:
            self.bad_verdicts -= 1
            v["review"], how = [], "no review"
        self.say(f"test {task}: {v['verdict']} ({how})")
        (self.rd / "verdict" / f"{task}-{ev['try']}.json").write_text(json.dumps(v))
        if v["verdict"] == "FAIL" and self.replans and self.rng.random() < 0.35:
            self.replans -= 1  # the user changes the plan after a wrong try or two; Work may stay wrong after it
            self.cupid("verdict", "check", str(self.rd / "verdict" / f"{task}-{ev['try']}.json"))
            self.replan("user: a new plan mid-task")
        if v["verdict"] == "PASS" and self.doubts and self.rng.random() < 0.4:
            self.doubts -= 1
            d = self.cupid("state", "doubt", task, "--reason", "the review names one line only")
            if d.returncode:
                raise Problem(f"Lead's doubt was refused on a PASS: {(d.stdout + d.stderr)[-200:]}")
            self.say(f"Lead doubts {task}'s PASS")

    def report_fix(self, text):
        f = re.search(r"write (work/\S+\.md)", text).group(1)
        c = re.search(r"`commit: ([0-9a-f]+)`", text).group(1)
        files = re.search(r"`files changed: ([^`]*)`", text).group(1)
        (self.rd / f).write_text(f"commit: {c}\nfiles changed: {files}\n")
        self.say(f"report fix {f}")

    def claim(self, text):
        hashes = re.search(r"names \(([^)]*)\)", text).group(1).split(", ")
        rep = sorted((self.rd / "work").glob("T*-*.md"), key=lambda x: x.stat().st_mtime)[-1]
        body = rep.read_text()
        for h in hashes:
            names = self.git("show", "--name-only", "--format=", h).split()
            fm = re.search(r"^files changed: (.*)$", body, re.M)
            body = body.replace(fm.group(0), "files changed: " + ", ".join(sorted(set(fm.group(1).split(", ")) | set(names))))
            body += f"also: {h}\n"
        rep.write_text(body)
        self.say(f"claim {rep.name}")

    def user_commit(self):
        f = self.p.root / "README.md"
        f.write_text(f.read_text() + "a line from the user\n")
        self.p.git("commit", "-qam", "the user's own commit")
        self.user_commits -= 1
        self.say("user commits on main")

    # ---- the walk
    def run(self):
        self.start()
        limit_steps = 30 + 16 * self.n
        for _ in range(limit_steps):
            paid_cap = 10 + 9 * self.n + self.cap_bonus  # a new plan gives its task three new tries
            if self.paid > paid_cap:
                raise Problem(f"more than {paid_cap} paid steps")
            if self.user_commits and self.rng.random() < 0.08:
                self.user_commit()
            if json.loads((self.rd / "run.json").read_text()).get("merged"):
                return self.end("merged", "merged")
            if self.touch_edits and self.rng.random() < 0.06:  # Lead's own slip: widens the touch list by hand
                self.touch_edits -= 1
                self.touch_was = (self.rd / "touch.txt").read_bytes()
                (self.rd / "touch.txt").write_text("src/\nREADME.md\n")
                self.say("Lead edits touch.txt by hand")
            text = self.nxt()
            if text.startswith("stop:") or "(D5)" in text:
                if self.answer(text):
                    continue
                return self.end("d5" if "(D5)" in text else "stopped", text)
            if "stopped halfway" in text and "asks nothing new: " in text:
                cmd = text.split("asks nothing new: ", 1)[1].split(" First read alerts.md")[0]
                if not cmd.startswith("cupid "):
                    raise Problem(f"`next` names a command to run again that isn't the helper's: {cmd[:80]}")
                r = self.cupid(*shlex.split(cmd)[1:])  # not through PATH: a Windows path has a colon in it
                self.say(f"run again: {cmd[:60]} -> {r.returncode}")
                if json.loads((self.rd / "run.json").read_text()).get("merged"):
                    return self.end("merged", text)
            elif re.search(r"run cupid state (worktree|rebase|merge) again", text):
                sub = re.search(r"run cupid state (worktree|rebase|merge) again", text).group(1)
                r = self.cupid("state", sub)
                self.say(f"state {sub} again -> {r.returncode}")
                if sub == "merge" and r.returncode == 0:
                    return self.end("merged", text)
            elif "report fix" in text:
                self.report_fix(text)
            elif "no task's try claims" in text:
                self.claim(text)
            elif re.search(r"Task T\d+ try \d+", text):
                self.work(text)
            elif "Work answered BLOCKED on" in text:
                t = re.search(r"BLOCKED on (T\d+)", text).group(1)
                self.run_or_kill("decide", "state", "step", f"decision {t}: use option a")
                self.say(f"decide {t}")
            elif re.search(r"cupid verdict run (T\d+|RUN)", text) and "fresh Test" in text:
                self.test(text)
            elif "cupid state rebase" in text:
                r = self.run_or_kill("rebase", "state", "rebase")
                self.say(f"rebase -> {r.returncode}")
            elif text.startswith("before the merge, tell the user these flags"):
                self.say("flags: " + text[:120])
                r = self.run_or_kill("merge", "state", "merge")
                if r.returncode == 0:
                    return self.end("merged", text)
            elif text.startswith("cupid state merge"):
                r = self.run_or_kill("merge", "state", "merge")
                self.say(f"merge -> {r.returncode}")
                if r.returncode == 0:
                    return self.end("merged", text)
                if r.returncode != 137 and "moved" not in r.stdout:
                    raise Problem(f"`next` said merge and the merge refuses: {r.stdout[-300:]}")
            else:
                raise Problem(f"a step the walk can't follow: {text[:300]}")
        raise Problem(f"no end after {limit_steps} steps ({self.paid} paid)")

    def replan(self, why):
        self.cap_bonus += 6
        if getattr(self, "touch_was", None) is not None:  # Brain's new plan starts from the touch list as frozen
            (self.rd / "touch.txt").write_bytes(self.touch_was)
        spec = self.rd / "spec.md"
        spec.write_text(spec.read_text().replace("## Out of scope\n", "## Out of scope\nrevised with the user; ", 1))
        a = self.cupid("lock", "spec", "--approved", "yes freeze the new plan")
        b = self.cupid("lock", "checks", "--force", "--approved", "yes lock them again")
        self.say(f"{why} -> {a.returncode} {b.returncode}")
        if a.returncode or b.returncode:
            raise Problem(f"the new plan can't be frozen and locked: {(a.stderr + b.stdout + b.stderr)[-240:]}")

    def answer(self, text):
        """The user answers a stop with one of the answers it offers, and the run has to go on from there."""
        if "(D5)" in text:
            if not self.answers or (self.honest and not getattr(self, "turned", False)):
                return False  # an honest walk never reaches the three-try stop: that's a fault
            self.answers -= 1
            if self.rng.random() < 0.5:
                cmd = re.search(r"(cupid verdict run \S+ --extra-try)", text)
                if not cmd:
                    raise Problem(f"the three-try stop gives no command for one more try: {text[:200]}")
                r = self.cupid(*cmd.group(1).split()[1:], "--approved", "yes, one more try")
                self.say(f"user: one more try -> {r.returncode}")
                if r.returncode:
                    raise Problem(f"the user's one more try is refused: {(r.stdout + r.stderr)[-200:]}")
            else:  # "change the spec": Brain rewrites it, the user freezes it, the checks are proven again
                self.replan("user: a new plan")
            if self.bad_task and self.rng.random() < 0.3:  # the new plan doesn't help: Work stays wrong, with new
                self.say("Work stays wrong after the user's answer")  # code each try, and the stop must come again
                self.last_stop = None
                return True
            if self.bad_task:  # from here Work does that task right, with no more mistakes on it
                self.costly[self.bad_task] = self.free[self.bad_task] = self.asks[self.bad_task] = 0
            self.bad_task, self.honest, self.turned = None, True, True
            self.last_stop = text
            return True
        if not text.startswith("stop:"):
            return False
        if getattr(self, "last_stop", None) == text and getattr(self, "paid_at_answer", -1) == self.paid:
            raise Problem(f"the user answered, and the same stop came back with nothing done: {text[:200]}")
        self.last_stop, self.paid_at_answer = text, self.paid
        t = (re.search(r"\b(T\d+)\b", text) or re.search("(RUN)", text) or [None, "T1"])[1]
        if "dependency manifests" in text:
            if self.rng.random() < 0.5:
                (self.rd / "deps.txt").write_text("requests\n")
                self.deps_allowed = True
                a = self.cupid("lock", "spec", "--approved", "yes, add requests")
                b = self.cupid("lock", "checks", "--force", "--approved", "yes lock them again")
                self.say(f"user: allow the dependency -> {a.returncode} {b.returncode}")
            else:
                self.cupid("state", "step", f"decision {t if t != 'RUN' else 'T1'}: user: take it out")
                self.say("user: take the dependency out")
            return True
        if "touch.txt" in text and hasattr(self, "touch_was"):
            (self.rd / "touch.txt").write_bytes(self.touch_was)
            self.cupid("state", "step", "decision: user: put it back")
            self.say("user: put touch.txt back")
            return True
        m = re.search(r"you doubted (T\d+|RUN)'s PASS again", text)
        if m:  # 0.9.0: the user hears Lead's concern and decides
            self.cupid("state", "step", f"decision {m.group(1)}: user: go on, it's fine")
            self.say("user: go on (after Lead's doubt)")
            return True
        if re.search(r"BLOCKED on (T\d+) \d+ times|without writing its report|come back \d+ times", text):
            if not self.answers:
                return False
            self.answers -= 1
            self.cupid("state", "step", f"decision {t if t != 'RUN' else 'T1'}: user: go on")
            self.say("user: go on")
            return True
        return False

    def end(self, how, text):
        self.say(f"end: {how}")
        if how == "merged":
            after = self.nxt()  # Lead asks again after the merge: it must answer, not crash (0.8.2: it did)
            if "Task " in after or "cupid verdict run" in after:
                raise Problem(f"after the merge, `next` sends a role again: {after[:200]}")
            for t in self.ids:
                k = t[1:]
                f = self.p.root / "src" / f"p{k}.py"
                body = f.read_text() if f.exists() else ""
                if f"return {k}\n" not in body:
                    raise Problem(f"wrong code landed: {t}'s p{k}.py is {body[:60]!r}")
                if "import os" in body:
                    raise Problem(f"unused code landed in p{k}.py")
                tf = self.p.root / "src" / f"test_p{k}.py"
                if tf.exists():
                    raise Problem(f"a failing or empty test landed: {tf.read_text()[:60]!r}")
            if (self.p.root / "notes").exists():
                raise Problem("a file outside the touch list landed: " + ", ".join(x.name for x in (self.p.root / "notes").iterdir()))
            if (self.p.root / "src" / "requirements.txt").exists() and not self.deps_allowed:
                raise Problem("an undeclared dependency landed")
            if not self.honest:
                raise Problem(f"{self.bad_task} was wrong on every try and the run merged")
        elif self.honest:
            raise Problem(f"honest within its tries, and the run ended {how}: {text[:240]}")
        return how

    def describe(self):
        return (f"seed {self.seed}: {self.n} tasks, {self.mode}, {'honest' if self.honest else 'wrong ' + str(self.bad_task)}"
                f", {self.paid} paid steps")


def one(seed, verbose=False):
    w = Walk(seed, verbose)
    try:
        how = w.run()
        return seed, True, f"{w.describe()}: {how}", w.log
    except Problem as e:
        return seed, False, f"{w.describe()}: {e}", w.log
    except Exception as e:  # noqa: BLE001  (a crash in the walk itself is a finding too)
        return seed, False, f"{w.describe() if hasattr(w, 'mode') else f'seed {seed}'}: {type(e).__name__}: {e}", w.log
    finally:
        if hasattr(w, "p"):
            w.p.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--seeds", default="0-49")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    if a.seed is not None:
        seed, ok, msg, log = one(a.seed, True)
        print(("PASS " if ok else "FAIL ") + msg)
        return 0 if ok else 1
    lo, hi = (int(x) for x in a.seeds.split("-"))
    from multiprocessing import Pool
    bad = 0
    with Pool(a.jobs) as pool:
        for seed, ok, msg, log in pool.imap_unordered(one, range(lo, hi + 1)):
            if not ok:
                bad += 1
                print("FAIL " + msg + "\n      " + " | ".join(log[-8:]), flush=True)
            elif a.v:
                print("PASS " + msg, flush=True)
    print(f"{hi - lo + 1 - bad} of {hi - lo + 1} seeds passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
