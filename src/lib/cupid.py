"""The cupid helper: the few rules of Cupid.js that must hold whatever a model says.

It keeps each run's state, runs the locked checks itself, and refuses a PASS or a merge without proof.
Standard library only. Python 3.9+. Everything it writes is in <project>/.cupid or ~/.cupid.
"""
import sys

if sys.version_info < (3, 9):
    sys.exit("cupid: Python 3.9 or newer is needed, and the first one found is " + sys.version.split()[0])

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from squeeze import squeeze

FIRST_LINE = "Requires /js:exec"
SECTIONS = ["Why", "Approach", "Criteria", "Tasks", "Skills", "Risks", "Later"]
BUILDING = ("building", "locked", "passed")  # code may change only in these stages, and only by Work
TRIES = 3
SHORT = 25  # an answer of this many words is quoted whole
CHECK_TIMEOUT = int(os.environ.get("CUPID_CHECK_TIMEOUT", "300"))
SQUEEZE_TIMEOUT = 570  # just under the longest a Bash call may take
# How Claude Code opens a prompt that nobody typed: a helper's report, or another session's message
NOT_THE_USER = ("task-notification", "cross-session-message", "agent-message", "teammate-message", "system-reminder")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,48}")


class Refused(Exception):
    """A rule said no. The message tells the reader what to do instead."""


# ---------------------------------------------------------------- files

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig")


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def add_line(path, data):
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")


def read_lines(path):
    return [json.loads(line) for line in read_text(path).splitlines()] if path.is_file() else []


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def home():
    return Path(os.environ.get("CUPID_HOME") or Path.home() / ".cupid")


def slug(value, what="name"):
    if not SLUG.fullmatch(value):
        raise Refused(f"{what} must be small letters, digits and dashes, like `dark-mode`; got {value!r}")
    return value


# ---------------------------------------------------------------- git

def git(root, *args, ok=True):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if ok and p.returncode:
        raise Refused(f"git {args[0]} failed: {(p.stderr or p.stdout).strip()}")
    return p.stdout.strip() if ok else p


def head(root):
    return git(root, "rev-parse", "HEAD")


def branch(root):
    return git(root, "branch", "--show-current")


def dirty(root):
    out = git(root, "status", "--porcelain", ok=False).stdout  # not stripped: a line can begin with a space
    return [line[3:] for line in out.splitlines()]


def need_clean(root, who):
    files = dirty(root)
    if files:
        raise Refused(f"uncommitted files: {', '.join(files[:8])}. {who}")


def git_missing(root):
    """What git still needs before a run can be built here, or an empty string."""
    if git(root, "rev-parse", "--git-dir", ok=False).returncode:
        return "this folder isn't in git: run `git init`, then commit what is there"
    if git(root, "var", "GIT_AUTHOR_IDENT", ok=False).returncode:
        return ("git doesn't know who commits: ask the user for a name and email, then `git config user.name` and "
                "`git config user.email` in this project")
    if git(root, "rev-parse", "--verify", "HEAD", ok=False).returncode:
        return "nothing is committed yet: commit what is there (`git commit --allow-empty -m start` if nothing is)"
    return ""


def ignored_files(root):
    """What git ignores here, a whole ignored folder as one entry. Cupid's own folder and Python's caches don't count."""
    out = git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory")
    return [f for f in out.split("\0") if f and not f.startswith(".cupid/") and "__pycache__" not in f]


def project_root():
    start = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return Path(p.stdout.strip()).resolve() if p.returncode == 0 else start


# ---------------------------------------------------------------- a run

class Run:
    def __init__(self, root, run_id):
        self.root = Path(root)
        self.id = run_id
        self.dir = self.root / ".cupid" / "log" / run_id
        try:
            self.data = json.loads(read_text(self.dir / "run.json"))
        except FileNotFoundError:
            raise Refused(f"there is no run called {run_id}. `cupid runs` lists them")

    def __getitem__(self, key):
        return self.data[key]

    def save(self, event, **changes):
        self.data.update(changes)
        write_json(self.dir / "run.json", self.data)
        self.log(event)

    def log(self, event, **more):
        add_line(self.dir / "events.jsonl", {"at": now(), "event": event, "stage": self["stage"], **more})

    def events(self):
        return read_lines(self.dir / "events.jsonl")

    @property
    def rel(self):
        return self.dir.relative_to(self.root).as_posix()

    def fails(self):
        return sum(v["result"] == "fail" for v in self["verdicts"])

    def plan_unchanged(self):
        if sha(self.dir / "plan.md") != self["plan_sha"]:
            raise Refused("plan.md changed after the user said yes. Run `cupid plan`, show them the "
                          "change, and on their yes `cupid approve \"<their words>\"`")

    def lock_unchanged(self):
        if not self["lock"]:
            raise Refused("the checks aren't locked yet: Test writes them, then runs `cupid lock`")
        if check_files(self) != self["lock"]["files"]:
            raise Refused("the locked checks changed. Put them back, or `cupid ask` the user, say why they must "
                          "change, and on their yes `cupid approve \"<their words>\"`, then `cupid lock`")

    def on_branch(self):
        if branch(self.root) != self["branch"]:
            raise Refused(f"this run lives on the branch {self['branch']}: run `git checkout {self['branch']}`")


def active_id(root):
    try:
        return read_text(Path(root) / ".cupid" / "active").strip()
    except FileNotFoundError:
        return ""


def active(root):
    run_id = active_id(root)
    if not run_id:
        raise Refused("no run is active. `cupid runs` lists them, `cupid start <name>` opens one")
    return Run(root, run_id)


def set_active(root, run_id):
    write_text(Path(root) / ".cupid" / "active", run_id + "\n")


def need_stage(run, *stages):
    if run["stage"] not in stages:
        raise Refused(f"not possible while the run is '{run['stage']}'. {next_step(run)}")


def next_step(run):
    stage, folder = run["stage"], run.rel
    if stage == "reading":
        return f"next: Test writes {folder}/report.md, then Lead runs `cupid finish {run.id}`"
    if stage == "planning":
        return (f"next: Brain writes {folder}/plan.md and runs nothing else. Lead runs `cupid plan`, shows the user, "
                "and on their yes `cupid approve \"<their words>\"`")
    if stage == "approved":
        return "next: the plan is ready. Only /js:exec builds it: `cupid go`"
    if stage == "building":
        return f"next: Test writes one check per criterion, {folder}/checks/C1.sh and so on, then `cupid lock`"
    if stage == "locked":
        if run.fails() >= run["tries"]:
            return (f"next: {run.fails()} tries failed. `cupid ask` the user and give them options; on their yes "
                    "`cupid more \"<their words>\"`")
        verdicts = run["verdicts"]
        if verdicts and verdicts[-1]["result"] == "fail":
            return (f"next: the same Work session fixes what {folder}/{verdicts[-1]['review']} lists and commits, "
                    "then Test runs `cupid check`")
        return "next: Work builds the tasks and commits, then Test runs `cupid check`"
    if stage == "passed":
        return "next: Lead runs `cupid finish`"
    if stage == "stopped":
        return f"next: `cupid resume {run.id}` picks it up again"
    return "next: nothing, this run is done"


# ---------------------------------------------------------------- the plan

def parse_plan(text):
    """Return (criteria, tasks, skills, problems)."""
    problems = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != FIRST_LINE:
        problems.append(f"the first line must be exactly `{FIRST_LINE}`")
    body, section = {}, None
    for line in lines:
        m = re.match(r"## +(.+?)\s*$", line)
        if m:
            section = m[1]
            body[section] = []
        elif section and line.strip():
            body[section].append(line.strip())
    for name in SECTIONS:
        if not body.get(name):
            problems.append(f"`## {name}` is missing or empty (write `none` if there is nothing)")
    criteria, tasks = {}, {}
    for line in body.get("Criteria", []):
        m = re.fullmatch(r"- (C\d+) \[(new|keep|manual)\] (.+)", line)
        if not m:
            problems.append(f"criterion not readable: {line!r}. Write `- C1 [new] what is true when it works`")
        elif m[1] in criteria:
            problems.append(f"{m[1]} is there twice")
        else:
            criteria[m[1]] = {"kind": m[2], "text": m[3]}
    for line in body.get("Tasks", []):
        m = re.fullmatch(r"- (T\d+) \((C\d+(?:, ?C\d+)*)\) (.+)", line)
        if not m:
            problems.append(f"task not readable: {line!r}. Write `- T1 (C1, C2) what to build`")
        elif m[1] in tasks:
            problems.append(f"{m[1]} is there twice")
        else:
            tasks[m[1]] = {"criteria": re.findall(r"C\d+", m[2]), "text": m[3]}
    if criteria and all(c["kind"] == "manual" for c in criteria.values()):
        problems.append("every criterion is manual: at least one must be checked by a command")
    covered = {c for t in tasks.values() for c in t["criteria"]}
    for c in sorted(covered - set(criteria)):
        problems.append(f"a task names {c}, which isn't a criterion")
    for c, info in criteria.items():
        if info["kind"] == "new" and c not in covered:
            problems.append(f"no task delivers {c}")
    skills = [line[2:].strip() for line in body.get("Skills", []) if line.startswith("- ")]
    return criteria, tasks, skills, problems


def load_plan(run):
    try:
        text = read_text(run.dir / "plan.md")
    except FileNotFoundError:
        raise Refused(f"{run.rel}/plan.md doesn't exist yet: Brain writes it")
    criteria, tasks, skills, problems = parse_plan(text)
    if problems:
        raise Refused("the plan isn't ready:\n  - " + "\n  - ".join(problems))
    return criteria, tasks, skills


# ---------------------------------------------------------------- the checks

def check_files(run):
    folder = run.dir / "checks"
    return {p.relative_to(folder).as_posix(): sha(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts} if folder.is_dir() else {}


def find_bash():
    bash = os.environ.get("CUPID_BASH") or shutil.which("bash")
    if not bash:
        raise Refused("bash wasn't found; on Windows install Git for Windows")
    return bash


def stop_tree(proc):
    """End everything a check started, so a server left by one check can't answer the next."""
    if os.name == "nt":
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.wait()


def run_bash(args, cwd, out, timeout, env=None):
    """Run bash with its output going to a file, so a stray child can't hold it open. Return the exit code."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        proc = subprocess.Popen([find_bash(), *args], cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
        try:
            return proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return "timeout"
        finally:
            stop_tree(proc)


def view(path, root, limit=3500):
    return squeeze(Path(path).read_bytes().decode("utf-8", "replace"), path.relative_to(root).as_posix(), limit)


def run_check(run, name, out):
    """Run checks/<name>.sh from the project folder."""
    env = dict(os.environ, CUPID_CHECKS=(run.dir / "checks").as_posix(), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    began = time.monotonic()
    code = run_bash([f"{run.rel}/checks/{name}.sh"], run.root, out, CHECK_TIMEOUT, env)
    return {"exit": code, "seconds": round(time.monotonic() - began, 1), "output": out.relative_to(run.dir).as_posix(),
            "output_sha": sha(out)}


def run_checks(run, criteria, folder):
    results = {}
    for name, info in criteria.items():
        if info["kind"] != "manual":
            results[name] = run_check(run, name, run.dir / "evidence" / folder / f"{name}.txt")
            print(f"  {name} [{info['kind']}] exit {results[name]['exit']}  {run.rel}/{results[name]['output']}")
    return results


def lock_checks(run):
    need_stage(run, "building")
    run.plan_unchanged()
    run.on_branch()
    criteria, _, _ = load_plan(run)
    for name, info in criteria.items():
        script = run.dir / "checks" / f"{name}.sh"
        if info["kind"] == "manual":
            continue
        if not script.is_file():
            raise Refused(f"{run.rel}/checks/{name}.sh is missing: {info['text']}")
        syntax = subprocess.run([find_bash(), "-n", f"{run.rel}/checks/{name}.sh"], cwd=run.root, capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        if syntax.returncode:
            raise Refused(f"{name}.sh isn't valid bash: {syntax.stderr.strip()}")
    need_clean(run.root, "Commit or remove them first")
    files, base, ignored = check_files(run), run["base"], ignored_files(run.root)
    moved = head(run.root) != base
    print("running the checks on the code as it was before this run:")
    if moved:
        git(run.root, "checkout", "-q", "--detach", base)
    try:
        results = run_checks(run, criteria, "before")
        left = dirty(run.root)
    finally:
        if moved:  # the tree was clean, so -f can only drop what a check wrote
            git(run.root, "checkout", "-q", "-f", run["branch"])
    problems = [f"these files were changed or left behind by a check: {', '.join(left[:8])}"] if left else []
    if check_files(run) != files:
        problems.append("a check changed the check files")
    for name, result in results.items():
        if criteria[name]["kind"] == "new" and result["exit"] == "timeout":
            problems.append(f"{name} never finished, which doesn't show that the feature is missing")
        if criteria[name]["kind"] == "new" and result["exit"] == 0:
            problems.append(f"{name} already passes before any work, so it proves nothing")
        if criteria[name]["kind"] == "keep" and result["exit"] != 0:
            problems.append(f"{name} is [keep], but it already fails before any work")
    if problems:
        raise Refused("the checks can't be locked:\n  - " + "\n  - ".join(problems))
    run.save("checks locked", stage="locked", lock={"at": now(), "files": files, "ignored": ignored})
    print("locked. Read the outputs above once: each new check must fail because the feature is missing, "
          "not because the check is broken")


def check(run):
    need_stage(run, "locked", "passed")
    run.plan_unchanged()
    run.lock_unchanged()
    run.on_branch()
    if run.fails() >= run["tries"]:
        raise Refused(next_step(run))
    need_clean(run.root, "Work commits its changes before Test checks them")
    commit = head(run.root)
    if commit == run["base"]:
        raise Refused("nothing was committed since the run began")
    criteria, _, _ = load_plan(run)
    number = len(run["checks"]) + 1
    ignored = [f for f in ignored_files(run.root) if f not in run["lock"].get("ignored", [])]
    results = run_checks(run, criteria, f"check-{number}")
    left = dirty(run.root)
    problems = [f"{n} failed" for n, r in results.items() if r["exit"] != 0]
    if left:
        problems.append(f"files changed or left behind while checking: {', '.join(left[:8])}")
    if head(run.root) != commit:
        problems.append("the code was committed to while checking")
    run.lock_unchanged()
    before = [c["results"] for c in run["checks"] if c["commit"] == commit and c["lock"] == run["lock"]["at"]]
    unsteady = [n for n, r in results.items() if r["exit"] == 0 and any(b.get(n, r)["exit"] != 0 for b in before)]
    record = {"number": number, "at": now(), "commit": commit, "lock": run["lock"]["at"], "results": results,
              "problems": problems, "ignored": ignored, "unsteady": unsteady}
    run.save(f"check {number}: " + ("; ".join(problems) or "all passed"), stage="locked",
             checks=run["checks"] + [record])
    failed = [r for r in results.values() if r["exit"] != 0]
    for r in failed[:3]:
        print(f"--- {r['output']}\n{view(run.dir / r['output'], run.root, 900)}")
    print("; ".join(problems) if problems else "every check passed")
    if unsteady:
        print(f"unsteady: {', '.join(unsteady)} failed before on this same code. Find out why, and say it in the review")
    if ignored:
        print(f"new files git ignores, so they won't reach the user's branch: {', '.join(ignored[:8])}"
              + (f" and {len(ignored) - 8} more" if len(ignored) > 8 else "") + ". Say in the review if a check needs one")
    print(f"next: Test reviews the change (`git diff {run['base_branch']}...HEAD`), writes {run.rel}/reviews/"
          f"{len(run['verdicts']) + 1}.md naming every criterion, then `cupid verdict pass` or `cupid verdict fail`")


def verdict(run, result):
    need_stage(run, "locked")
    run.plan_unchanged()
    run.lock_unchanged()
    last = run["checks"][-1] if run["checks"] else None
    commit = head(run.root)
    if not last or last["commit"] != commit or last["lock"] != run["lock"]["at"] or dirty(run.root):
        raise Refused("this exact code hasn't been checked: run `cupid check` first")
    for name, r in last["results"].items():
        file = run.dir / r["output"]
        if not file.is_file() or sha(file) != r["output_sha"]:
            raise Refused(f"the recorded output of {name} was changed: run `cupid check` again")
    criteria, _, _ = load_plan(run)
    review = f"reviews/{len(run['verdicts']) + 1}.md"
    text = read_text(run.dir / review) if (run.dir / review).is_file() else ""
    missing = [c for c in criteria if not re.search(rf"\b{c}\b", text)]
    if missing:
        raise Refused(f"{run.rel}/{review} must say what you found for each criterion; missing: {', '.join(missing)}")
    if result == "pass":
        if last["problems"]:
            raise Refused("can't pass: " + "; ".join(last["problems"]))
        if any(v["result"] == "fail" and v["commit"] == commit and v["lock"] == last["lock"] for v in run["verdicts"]):
            raise Refused("this same code already failed. It passes only after Work changes it")
    record = {"result": result, "at": now(), "commit": commit, "lock": last["lock"], "check": last["number"],
              "review": review, "review_sha": sha(run.dir / review)}
    run.save(f"verdict {result}", stage="passed" if result == "pass" else "locked",
             verdicts=run["verdicts"] + [record])
    print(f"recorded: {result}\n{next_step(run)}")


# ---------------------------------------------------------------- the infrastructure

def squeeze_command(root, command):
    """Run a noisy command, keep all of its output in the run's folder, and print the short view."""
    log = Path(root) / ".cupid" / "log"
    folder = (log / active_id(root) if active_id(root) else log) / "output"
    keep_out_of_git(root)
    out = folder / f"{datetime.now().strftime('%H%M%S-%f')}.txt"
    code = run_bash(["-c", command[0] if len(command) == 1 else shlex.join(command)], root, out, SQUEEZE_TIMEOUT)
    print(view(out, root))
    print(f"exit {code}")
    sys.stdout.flush()
    sys.exit(124 if code == "timeout" else code if 0 <= code < 256 else 1)


def tools():
    """What Cupid stands on and isn't here: (name, what it's for, how to get it)."""
    missing = []
    if not shutil.which("codanna"):
        missing.append(("Codanna", "finds code without reading whole files",
                        "https://docs.codanna.sh/installation, then restart Claude Code"))
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    try:
        found = "context-mode@" in read_text(config / "plugins" / "installed_plugins.json")
    except OSError:
        found = False
    if not found:
        missing.append(("context-mode", "keeps big tool output out of the conversation",
                        "/plugin marketplace add mksglu/context-mode, then /plugin install context-mode@context-mode"))
    return missing


def show_tools():
    for name, why, how in tools():
        print(f"missing: {name} ({why}). To add it: {how}")
    if not tools():
        print("Codanna and context-mode are both here")


# ---------------------------------------------------------------- run commands

def keep_out_of_git(root):
    ignore = Path(root) / ".cupid" / ".gitignore"
    if not ignore.exists():
        write_text(ignore, "*\n")  # nothing of Cupid's ever reaches the user's repository


def start(root, name, mode):
    slug(name)
    if mode == "plan" and active_id(root):
        current = active(root)
        if current["stage"] in BUILDING:
            raise Refused(f"{current.id} is still being built. Finish it, or `cupid stop \"<why>\"`")
    while True:
        run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{name}"
        folder = Path(root) / ".cupid" / "log" / run_id
        try:
            folder.mkdir(parents=True)
            break
        except FileExistsError:  # the same name in the same second
            time.sleep(0.2)
    keep_out_of_git(root)
    write_json(folder / "run.json", {
        "id": run_id, "mode": mode, "stage": "planning" if mode == "plan" else "reading", "created": now(),
        "plan_sha": None, "approvals": [], "base": None, "base_branch": None, "branch": None, "lock": None,
        "checks": [], "verdicts": [], "tries": TRIES})
    write_text(folder / "brief.md", "# Brief\n\n## Their words\n\n## Why\n\n## Limits\n")
    run = Run(root, run_id)
    run.save("started")
    if mode == "plan":
        set_active(root, run_id)
    print(f"{run_id}\nfolder: {run.rel}\nLead fills brief.md first, with the user's own words\n{next_step(run)}")
    for name, why, how in tools():
        print(f"missing: {name} ({why}). Tell the user once, and offer to go on without it. To add it: {how}")
    if mode == "plan" and git_missing(root):
        print(f"before building, {git_missing(root)}. Settle this with the user when you show the plan")


def said_file(run):
    """What the user typed since Lead last asked them something. It exists only until their yes."""
    return run.dir / "said.jsonl"


def ask(run, question):
    """From here on, and only until the yes, what the user types is heard as an answer to this."""
    need_stage(run, "planning", "approved", *BUILDING)
    said_file(run).unlink(missing_ok=True)
    run.save("asked: " + question, asked=question)


def plain(text):
    """Only the words, so a changed quote mark or line break in a quote doesn't matter."""
    found = re.findall(r"[^\W_]+", text.casefold())
    return f" {' '.join(found) or text.strip()} "


def their_words(run, words):
    """The message these words quote, or None when that can't be known here. Refused when nobody typed them."""
    said, quote = read_lines(said_file(run)), plain(words)
    quoted = [entry["text"] for entry in said if "text" in entry and quote in plain(entry["text"])]
    for typed in quoted:
        whole = [typed] if len(plain(typed).split()) <= SHORT else re.split(r"[.!?\n\u3002\uff01\uff1f]+", typed)
        if any(plain(part) in quote for part in whole if part.strip()):
            return typed
    if quoted:
        raise Refused(f"that is only a piece of what they typed: {quoted[-1][:600]!r}. Read all of it. If it's a yes, quote the "
                      "whole message, or whole sentences from a long one")
    if any("from" in entry and entry["from"] not in NOT_THE_USER for entry in said):
        return None
    raise Refused(f"the user hasn't typed {words!r} since you asked. Ask in a normal message, end your turn, and quote what "
                  "they answer. An option picked on a question card doesn't count")


def yes(run, words):
    """What to save for this yes. It answers one question, so the next one has to be asked again."""
    if not run.data.get("asked"):
        raise Refused("nothing was asked, so this can't be the answer. Run `cupid ask \"<question>\"`, then ask the user")
    typed = their_words(run, words)
    said_file(run).unlink(missing_ok=True)
    return {"asked": None, "approvals": run["approvals"] + [
        {"at": now(), "asked": run["asked"], "words": words, "typed": typed, "heard": typed is not None}]}


def show_plan(run):
    criteria, tasks, skills = load_plan(run)
    shown = sha(run.dir / "plan.md")
    if run.data.get("shown") != shown or (run["stage"] == "planning" and not run.data.get("asked")):
        run.data["shown"] = shown
        ask(run, "whether to build this plan")
    print(f"the plan is complete: {len(criteria)} criteria, {len(tasks)} tasks")
    for name, info in criteria.items():
        print(f"  {name} [{info['kind']}] {info['text']}")
    known = {s["name"]: s for s in all_skills()}
    for name in skills:
        print(f"  skill {name}: " + (known[name]["path"] if name in known else
                                    "not in Cupid's library. Use it if Claude Code has it, or offer /js:install"))
        for word, names in (("wins over", known[name]["beats"]), ("gives way to", known[name]["yields_to"])) \
                if name in known else ():
            for other in set(names) & set(skills):
                print(f"  the user's choice: {name} {word} {other}")


def approve(run, words):
    need_stage(run, "planning", "approved", *BUILDING)
    load_plan(run)
    plan = sha(run.dir / "plan.md")
    if run.data.get("shown") != plan:
        raise Refused("the user hasn't seen this version of the plan. Run `cupid plan`, show it to them and ask")
    changes = {"plan_sha": plan, **yes(run, words)}
    if run["stage"] in BUILDING:  # a changed plan or check: everything is proven again
        changes.update(stage="building", lock=None, tries=run.fails() + TRIES)
    else:
        changes["stage"] = "approved"
    run.save("approved: " + words, **changes)
    print(next_step(run))


def go(run):
    need_stage(run, "approved")
    run.plan_unchanged()
    root = run.root
    if git_missing(root):
        raise Refused(f"{git_missing(root)}. Then `cupid go`")
    base_branch = branch(root)
    if not base_branch:
        raise Refused("git isn't on a branch: `git checkout <branch>` first")
    need_clean(root, "They belong to the user: ask them to commit or put them away first")
    base, name = head(root), f"cupid/{run.id}"
    git(root, "checkout", "-q", "-b", name)
    run.save("build started", stage="building", base=base, base_branch=base_branch, branch=name)
    print(f"on branch {name}; {base_branch} stays as it is until the work passes\n{next_step(run)}")


def finish(run):
    if run["mode"] == "read":
        need_stage(run, "reading")
        if not (run.dir / "report.md").is_file():
            raise Refused(f"{run.rel}/report.md doesn't exist yet")
        run.save("finished", stage="done")
        print(f"report: {run.rel}/report.md")
        return after_run(run)
    need_stage(run, "passed")
    run.plan_unchanged()
    run.lock_unchanged()
    run.on_branch()
    last, root, base = run["verdicts"][-1], run.root, run["base_branch"]
    if last["result"] != "pass" or last["commit"] != head(root) or dirty(root):
        raise Refused("the code changed after Test passed it: Test runs `cupid check` again")
    if git(root, "merge-base", "--is-ancestor", base, "HEAD", ok=False).returncode:
        raise Refused(f"{base} moved on during the run. Work runs `git merge {base}`, then Test checks again")
    git(root, "checkout", "-q", base)
    try:  # one merge commit, so one command undoes the run and nothing else
        git(root, "merge", "-q", "--no-ff", "-m", f"Merge {run['branch']}", run["branch"])
    except Refused:
        git(root, "merge", "--abort", ok=False)
        git(root, "checkout", "-q", run["branch"])
        raise
    git(root, "branch", "-q", "-d", run["branch"])
    run.save("finished", stage="done")
    set_active(root, "")
    print(f"done: every check passed and the work is on {base}. To undo: `git revert -m 1 {head(root)[:10]}`")
    criteria, _, _ = load_plan(run)
    for name in sorted({n for c in run["checks"] for n in c.get("unsteady", [])}):
        print(f"tell the user: {name} failed once and then passed on the same code, so it isn't steady")
    if not all(a.get("heard") for a in run["approvals"]):
        print("tell the user: Cupid couldn't check here that they typed the yes themselves")
    for name, info in criteria.items():
        if info["kind"] == "manual":
            print(f"needs the user's own eyes: {name} {info['text']}")
    after_run(run)


def stop(run, why):
    need_stage(run, "reading", "planning", "approved", *BUILDING)
    was = run["stage"]
    if was in BUILDING:
        need_clean(run.root, "Work commits them first (`git commit -m wip`), so nothing is lost")
        run.on_branch()
        git(run.root, "checkout", "-q", run["base_branch"])
    run.save("stopped: " + why, stage="stopped", stopped_from=was, asked=None)
    if active_id(run.root) == run.id:
        set_active(run.root, "")
    print("stopped." + (f" The work so far is kept on {run['branch']}" if run["branch"] else ""))
    print(next_step(run))
    after_run(run, look_back=was not in ("planning", "approved"))  # nothing ran yet: a plan saved for later


def resume(root, run_id):
    run, current = Run(root, run_id), active_id(root)
    if run["mode"] == "read" and run["stage"] == "stopped":
        run.save("resumed", stage="reading")
        return print(next_step(run))
    if current and current != run_id and Run(root, current)["stage"] in BUILDING:
        raise Refused(f"{current} is still being built. Finish or stop it first")
    if run["stage"] in ("done", "reading"):
        raise Refused(f"{run_id} is {run['stage']}, there is nothing to resume")
    if run["stage"] == "stopped":
        stage = run["stopped_from"]
        if stage in BUILDING:
            need_clean(root, "Commit or put them away first")
            git(root, "checkout", "-q", run["branch"])
        run.save("resumed", stage=stage, asked=None)
    elif current != run_id:  # what was asked before the switch is asked again
        said_file(run).unlink(missing_ok=True)
        run.save("resumed", asked=None)
    set_active(root, run_id)
    status(root)


def more(run, words):
    need_stage(run, "locked")
    if run.fails() < run["tries"]:
        raise Refused(f"{run['tries'] - run.fails()} tries are left")
    run.save("more tries: " + words, tries=run["tries"] + TRIES,
             **yes(run, words))
    print(next_step(run))


def status(root):
    if not active_id(root):
        print("no run is active")
        return
    run = active(root)
    print(f"{run.id}: {run['stage']}, {run.fails()} of {run['tries']} tries failed\nfolder: {run.rel}\n{next_step(run)}")
    work = [e["agent"] for e in run.events() if e.get("role") == "work" and "agent" in e]
    if work and run["stage"] in BUILDING:
        print(f"Work is {work[-1]}: continue it with SendMessage. If it can't be reached, start one new js:work and give it "
              "the run folder, the commits so far (`git log`) and the last review")


def runs(root):
    found = sorted((Path(root) / ".cupid" / "log").glob("*/run.json"), reverse=True)
    for path in found:
        run = Run(root, path.parent.name)
        print(f"{'*' if run.id == active_id(root) else ' '} {run['stage']:9} {run.id}")
    if not found:
        print("no runs yet")


# ---------------------------------------------------------------- skills library

def all_skills():
    out = []
    for path in sorted((home() / "skills").glob("*/*/skill.json")):
        info = json.loads(read_text(path))
        out.append(dict(info, kind=path.parent.parent.name, name=path.parent.name,
                        path=(path.parent / "SKILL.md").as_posix()))
    return out


def to_bin(folder):
    """Nothing is deleted: old copies wait in ~/.cupid/bin."""
    target = home() / "bin" / f"{folder.name}-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(folder), str(target))
    return target


def skills_add(args):
    source = Path(args.folder).resolve()
    name, kind = slug(args.name), slug(args.kind, "kind")
    if not (source / "SKILL.md").is_file():
        raise Refused(f"{source} has no SKILL.md")
    links = [p.name for p in source.rglob("*") if p.is_symlink()]
    if links:
        raise Refused(f"it holds links, which could point anywhere: {', '.join(links[:5])}. Replace them with real files")
    same = [s for s in all_skills() if s["name"] == name]
    if same and not args.replace:
        raise Refused(f"{name} is already there ({same[0]['kind']}). Ask the user, then add --replace")
    neighbours = {s["name"] for s in all_skills() if s["kind"] == kind and s["name"] != name}
    settled = set(args.fits) | set(args.beats) | set(args.yields_to)
    if settled - neighbours:
        raise Refused(f"not in the {kind} group: {', '.join(sorted(settled - neighbours))}")
    if neighbours - settled:
        raise Refused(f"compare it with {', '.join(sorted(neighbours - settled))} (same kind). No conflict: --fits NAME. "
                      "A conflict: ask the user which wins, then --beats NAME or --yields-to NAME")
    for old in same:
        to_bin(Path(old["path"]).parent)
    target = home() / "skills" / kind / name
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git"))
    write_json(target / "skill.json", {"use_when": args.use_when, "source": args.source, "added": now(),
                                       "beats": args.beats, "yields_to": args.yields_to})
    print(f"added: {(target / 'SKILL.md').as_posix()}")


def skills_list():
    found = all_skills()
    for s in found:
        print(f"{s['name']} (kind: {s['kind']}): {s['use_when']}\n  {s['path']}")
        for word, names in (("wins over", s["beats"]), ("gives way to", s["yields_to"])):
            if names:
                print(f"  {word} {', '.join(names)}")
    if not found:
        print("the library is empty. /js:install adds a skill")


def skills_remove(name):
    found = [s for s in all_skills() if s["name"] == name]
    if not found:
        raise Refused(f"there is no skill called {name}")
    print(f"moved to {to_bin(Path(found[0]['path']).parent)}")


# ---------------------------------------------------------------- evo (the owner's own copy only)

def evo_on():
    return (home() / "evo" / "on").is_file()


def evo_ideas():
    try:
        return json.loads(read_text(home() / "evo" / "ideas.json"))
    except FileNotFoundError:
        return []


def evo(args):
    if args.what == "on":
        write_text(home() / "evo" / "on", now() + "\n")
        print("evo is on: it looks back after every run")
        return
    if not evo_on():
        raise Refused("evo is off. It is for the owner of Cupid.js, who turns it on with `cupid evo on`")
    if args.what == "off":
        (home() / "evo" / "on").unlink()
        print("evo is off")
        return
    ideas = evo_ideas()
    if args.what == "add":
        if not (args.title and args.why and args.fix):
            raise Refused("an idea needs --title, --why (with the run and file that shows it) and --fix")
        ideas.append({"number": len(ideas) + 1, "status": "waiting", "at": now(), "title": args.title, "why": args.why,
                      "fix": args.fix})
        print(f"idea {len(ideas)} waits for the owner")
    elif args.what in ("yes", "no", "done"):
        idea = next((i for i in ideas if i["number"] == args.number), None)
        if not idea:
            raise Refused("which idea? `cupid evo list` shows the numbers")
        if args.what == "done" and idea["status"] != "yes":
            raise Refused("only an idea the owner said yes to can be done")
        idea.update(status=args.what)
        print(f"idea {idea['number']}: {args.what}")
    else:
        for i in ideas:
            if i["status"] in ("waiting", "yes"):
                print(f"{i['number']}. [{i['status']}] {i['title']}\n   why: {i['why']}\n   fix: {i['fix']}")
        if not any(i["status"] in ("waiting", "yes") for i in ideas):
            print("no ideas are waiting")
        return
    write_json(home() / "evo" / "ideas.json", ideas)


def after_run(run, look_back=True):
    said_file(run).unlink(missing_ok=True)
    notes = [e["event"] for e in run.events() if e["event"].startswith("note: ")]
    if notes:
        print("what went wrong along the way, for the user, each with what you suggest:")
    for note in notes:
        print(f"  {note[6:]}")
    if look_back and evo_on():
        print(f"evo: now load the js:evo skill for {run.rel}")


# ---------------------------------------------------------------- the hook

LEAD_ONLY = {"start", "ask", "approve", "go", "finish", "stop", "resume", "more", "note"}
TEST_ONLY = {"lock", "check", "verdict"}
# `cupid <word>` where a command starts, or after a program that runs it: not in a sentence, such as a commit message
PLACE = r"""(?:"[^"\n]*[/\\]|'[^'\n]*[/\\]|[^\s"']*[/\\]|["'])?"""
RUNNER = rf"""(?:{PLACE}(?:bash|sh|py|python3?|pwsh|powershell|cmd|env|exec|command|time|if|then|do)(?:\.exe)?["']?[ \t]+)"""
CUPID_CALL = re.compile(rf"""(?:^|[;&|({{`])[ \t]*(?:{RUNNER}|\w+=\S*[ \t]+|[-/]\w+[ \t]+)*"""
                        rf"""{PLACE}cupid(?:\.py|\.cmd)?["']?[ \t]+([a-z]+)(?:[ \t]+(\w+))?""", re.M)


def inside(path, folder):
    try:
        return Path(path).relative_to(folder)
    except ValueError:
        return None


def strings(value):
    """Every piece of text in a tool's input, however deep."""
    if isinstance(value, str):
        return [value]
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [text for item in inner for text in strings(item)]


def role_of(event):
    agent = event.get("agent_type", "") if event.get("agent_id") else ""
    return agent[3:] if agent.startswith("js:") else "other" if event.get("agent_id") else "lead"


def judge_call(event, root):
    """Return why this tool call is refused, or None."""
    tool, given, role = event.get("tool_name", ""), event.get("tool_input") or {}, role_of(event)
    if tool in ("Bash", "PowerShell") or "__ctx_" in tool:  # context-mode can run commands too
        said = "\n".join(strings(given))
        for word, what in CUPID_CALL.findall(said):
            if role != "lead" and (word in LEAD_ONLY or (word in ("evo", "skills") and what != "list")):
                return f"only Lead runs `cupid {word}`"
            if word in TEST_ONLY and role != "test":
                return f"only Test runs `cupid {word}`: nobody grades their own work. Start js:test"
        return None
    target = given.get("file_path") or given.get("notebook_path")
    if not target:
        return None
    path = Path(os.path.realpath(os.path.join(event.get("cwd") or str(root), target)))
    log = inside(path, root / ".cupid" / "log")
    parts = log.parts if log else ()
    if inside(path, root / ".cupid") is not None:
        if parts[1:2] in (("run.json",), ("events.jsonl",), ("said.jsonl",), ("evidence",)) or path == root / ".cupid" / "active":
            return "only the cupid helper writes this file"
        if role == "work":
            return "Work writes the project's code, never Cupid's files. Put notes in your reply"
        if parts[1:2] in (("checks",), ("reviews",)) and role != "test":
            return "only Test writes checks and reviews"
        if role == "test" and parts[1:2] not in (("checks",), ("reviews",), ("report.md",)):
            return "Test writes only checks/, reviews/ and report.md in the run folder"
        if role == "brain" and len(parts) < 2:
            return "Brain writes only in the run folder under .cupid/log/"
        return None
    if role == "test" and inside(path, root) is None and any(
            inside(path, os.path.realpath(d)) is not None for d in (tempfile.gettempdir(), event.get("scratchpad_dir")) if d):
        return None  # Test may use temporary files while it tries things
    if role in ("brain", "test"):
        return f"{role.capitalize()} never changes the project. Write in the run folder under .cupid/log/"
    if role != "work" and inside(path, root) is not None:
        run_id = active_id(root)
        if run_id and Run(root, run_id)["stage"] in BUILDING:
            return (f"the run {run_id} is being built, and only Work changes the code. Send it to Work, or end the run "
                    "with `cupid stop \"<why>\"`")
    return None


def hear(run, prompt):
    """Keep what the user typed while a question is open, so `cupid approve` can check Lead's quote."""
    if not run.data.get("asked"):
        return
    typed = re.sub(r"<pasted_content\b.*?</pasted_content[^>]*>", "", prompt, flags=re.S).strip()
    tag = re.match(r"<([a-z][\w-]*)[\s>]", typed)  # not typed, or typed text that can't be told apart from it
    if typed:
        add_line(said_file(run), {"at": now(), **({"from": tag[1]} if tag else {"text": typed})})


def hook():
    """One door for every event in hooks.json. It prints only to refuse a tool call."""
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        kind, root = event.get("hook_event_name", "PreToolUse"), project_root()
        why = judge_call(event, root) if kind == "PreToolUse" else None
    except (ValueError, OSError, Refused):
        return  # never block someone's editing because Cupid itself has a problem
    try:
        run = Run(root, active_id(root)) if active_id(root) else None
        if run and kind == "UserPromptSubmit":
            hear(run, event.get("prompt") or "")
        elif run and kind == "SubagentStart":
            run.log(f"{role_of(event)} started or continued", role=role_of(event), agent=event.get("agent_id"))
        elif run and why:
            run.log(f"refused {event.get('tool_name')}: {why}", role=role_of(event))
    except (ValueError, OSError, Refused):
        pass  # a lost line in the log must not undo the refusal
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": "Cupid: " + why}}))


# ---------------------------------------------------------------- command line

def words(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("quote the user's own words")
    return value.strip()


def parser():
    p = argparse.ArgumentParser(prog="cupid", description="Keeps the rules of a Cupid.js run.")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def add(name, text):
        return sub.add_parser(name, help=text, description=text)
    c = add("start", "open a run (Lead)")
    c.add_argument("name")
    c.add_argument("--mode", choices=["plan", "read"], default="plan")
    add("status", "where the run is, and the one next step")
    add("runs", "list this project's runs")
    add("plan", "check that plan.md is complete, and show it")
    add("ask", "open a question to the user, right before you ask it (Lead)").add_argument("words", type=words)
    add("approve", "freeze the plan on the user's yes (Lead)").add_argument("words", type=words)
    add("go", "start building an approved plan, on its own branch (Lead, in /js:exec)")
    add("lock", "prove the checks fail on the old code, then lock them (Test)")
    add("check", "run the locked checks on the committed code (Test)")
    add("verdict", "record the judgement (Test)").add_argument("result", choices=["pass", "fail"])
    add("more", f"allow {TRIES} more tries on the user's yes (Lead)").add_argument("words", type=words)
    add("finish", "bring passed work to the user's branch, or close a read (Lead)").add_argument("run", nargs="?")
    for name, text in (("stop", "stop a run and keep its work (Lead)"),
                       ("note", "write down what went wrong, for the end of the run (Lead)")):
        c = add(name, text)
        c.add_argument("words", type=words)
        c.add_argument("--run", help="a run that isn't the active one, such as a read")
    add("resume", "pick up a stopped or saved run (Lead)").add_argument("run")
    add("tools", "what Cupid stands on, and what is missing")
    add("codanna", "the code finder, started by Claude Code")
    add("squeeze", "run a command, keep all its output, print a short view").add_argument(
        "words", nargs=argparse.REMAINDER, metavar="command")
    s = add("skills", "Cupid's own skill library").add_subparsers(dest="what", required=True)
    s.add_parser("list")
    s.add_parser("remove").add_argument("name")
    a = s.add_parser("add")
    a.add_argument("folder")
    for flag in ("--name", "--kind", "--use-when", "--source"):
        a.add_argument(flag, required=True)
    for flag in ("--fits", "--beats", "--yields-to"):
        a.add_argument(flag, action="append", default=[], metavar="NAME")
    a.add_argument("--replace", action="store_true")
    e = add("evo", "the owner's improvement list")
    e.add_argument("what", choices=["on", "off", "add", "list", "yes", "no", "done"])
    e.add_argument("number", nargs="?", type=int)
    for flag in ("--title", "--why", "--fix"):
        e.add_argument(flag)
    add("hook", "called by Claude Code, for the events in hooks.json").add_argument(
        "needs", nargs="?", choices=["run"], help="the launcher answers by itself when no run is active")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # so a stopped check still cleans up after itself
    if args.command == "hook":
        return hook()
    if args.command == "evo":
        return evo(args)
    if args.command == "skills":
        return {"list": skills_list, "remove": lambda: skills_remove(args.name), "add": lambda: skills_add(args)}[args.what]()
    if args.command == "tools":
        return show_tools()
    root = project_root()
    if args.command == "codanna":
        import codanna
        return codanna.serve(root)
    if args.command == "squeeze":
        given = args.words[1:] if args.words[:1] == ["--"] else args.words
        if not given:
            raise Refused("say which command: `cupid squeeze npm test`")
        return squeeze_command(root, given)
    if args.command == "start":
        return start(root, args.name, args.mode)
    if args.command == "status":
        return status(root)
    if args.command == "runs":
        return runs(root)
    if args.command == "resume":
        return resume(root, args.run)
    run = Run(root, args.run) if getattr(args, "run", None) else active(root)
    try:
        return act(run, args)
    except Refused as no:
        run.log(f"refused {args.command}: {no}")
        raise


def act(run, args):
    if args.command == "ask":
        ask(run, args.words)
        return print("now ask the user this in a normal message, and end your turn")
    if args.command == "note":
        return run.log("note: " + args.words)
    if args.command in ("approve", "more", "stop"):
        return {"approve": approve, "more": more, "stop": stop}[args.command](run, args.words)
    if args.command == "verdict":
        return verdict(run, args.result)
    return {"plan": show_plan, "go": go, "lock": lock_checks, "check": check, "finish": finish}[args.command](run)


if __name__ == "__main__":
    try:
        main()
    except Refused as no:
        print(f"cupid: {no}", file=sys.stderr)
        sys.exit(1)
