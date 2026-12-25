"""Cupid.js helper: cupid lock (spec, checks, skills), the ficent code checks and cupid verdict (run, check,
reuse). Split out of cupid_cli.py, which re-exports every name here; the command is still `cupid`."""
from __future__ import annotations

from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import time

import cupid_cli as C
from cupid_cli import (  # defined before cupid_cli imports this module
    CHECK_KINDS,
    CODE_EXT,
    DEFAULT_TIMEOUT,
    LOCK_SPEC,
    MANIFESTS,
    RESULTS,
    ROLES,
    RUN_TASK,
    SPEC_FIRST_LINE,
    TEST_LINE,
    TRIVIAL_CHECK,
    VERDICTS,
    _git,
    log_line,
    active_run,
    add_log,
    check_env,
    data_dir,
    die,
    fail_locks,
    has_test_suite,
    is_ancestor,
    is_code_file,
    is_inside,
    is_test_code,
    is_test_file,
    latest_verdicts,
    log_step,
    now,
    out,
    overrides,
    project_root,
    read_json,
    read_pair,
    read_seal,
    registry,
    role_pick,
    run_cmd,
    run_meta,
    run_size,
    run_skills,
    seal_file,
    seal_path,
    seal_problems,
    seal_trouble,
    sha256_bytes,
    sha256_file,
    skill_hash,
    spec_gap_open,
    task_criteria,
    task_ids,
    task_side_effects,
    task_sizes,
    tree_dir,
    unfinished_lock,
    update_json,
    update_pair,
    write_json,
)


def verify_spec(rd: Path) -> dict:
    spec, lock = rd / "spec.md", read_json(rd / "spec.lock")
    if not spec.exists():
        return {"ok": False, "detail": "no spec.md"}
    if not lock:
        return {"ok": False, "detail": "spec not frozen (no spec.lock)"}
    cur = sha256_file(spec)
    if cur != lock.get("sha256"):
        return {"ok": False, "detail": "spec.md changed since it was frozen"}
    if lock.get("tasks_sha256") and (rd / "tasks.md").exists() and sha256_file(rd / "tasks.md") != lock["tasks_sha256"]:
        return {"ok": False, "detail": "tasks.md changed since the spec was frozen"}
    return {"ok": True, "detail": cur}


TAGS, CLASSES = {"core", "added", "optional"}, {"guarded", "build", "creative"}


def spec_item_problems(spec_text: str) -> list[str]:
    """The idea tags on `## What` items, checked at freeze time.
    Each item: `- [core|added|optional, guarded|build|creative] what it must achieve`."""
    m = re.search(r"^##\s*What\b[^\n]*\n(.*?)(?=^##\s|\Z)", spec_text, flags=re.M | re.S)
    if not m:
        return ["spec.md has no `## What` section"]
    items = [ln.strip() for ln in m.group(1).splitlines() if re.match(r"^\s*[-*]\s+", ln)]
    if not items:
        return ["`## What` lists no items"]
    problems, tagged = [], []
    for ln in items:
        tm = re.match(r"^[-*]\s+\[\s*(\w+)\s*,\s*(\w+)\s*\]", ln)
        if not tm or tm.group(1) not in TAGS or tm.group(2) not in CLASSES:
            problems.append(f"untagged item (needs [core|added|optional, guarded|build|creative]): {ln[:80]}")
            continue
        tagged.append((tm.group(1), tm.group(2), ln))
    added = [x for x in tagged if x[0] == "added"]
    if len(added) > 3:
        problems.append(f"{len(added)} added items; at most 3 of Brain's own ideas per spec")
    problems += [f"an added item can't be guarded (only the user raises a change to a protection): {x[2][:80]}"
                 for x in added if x[1] == "guarded"]
    if added and not any(x[0] == "core" and x[1] == "creative" for x in tagged):
        problems.append("a pure build or fix spec takes no added items; move Brain's ideas to optional")
    problems += [f"optional item still in the spec: the user approves it (make it core) or it goes: {x[2][:80]}"
                 for x in tagged if x[0] == "optional"]
    return problems


SPEC_SECTIONS = ("Why", "What", "Acceptance", "Touch list", "Out of scope", "Risks", "Setup")
SIZES = ("tiny", "medium", "large")


def spec_section(text: str, name: str) -> str | None:
    m = re.search(rf"^##\s*{re.escape(name)}\b[^\n]*\n(.*?)(?=^##\s|\Z)", text, flags=re.M | re.S)
    return m.group(1) if m else None


# ---------------------------------------------------------------- setup by hand (0.7.0)
# What the user would still have to do to get the result working once it's merged: accounts, keys, sign-ins, terms,
# app settings, the first real try. Brain writes it in `## Setup`, Lead shows it before the spec is frozen, and after
# the merge the setup stage hands it out one step at a time. `none` is a valid answer.
SETUP_STEP = re.compile(r"^[-*]\s*\[(claude|you)(\s*,\s*try)?\]\s*(.+)$", re.I)
SETUP_CHECK = re.compile(r"\(check:\s*(.+)\)\s*$")
SETUP_FILES = re.compile(r"\(files:\s*([^)]+)\)")
SECRET_LIKE = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_[A-Za-z0-9]{20,}|\bsk-[A-Za-z0-9_-]{20,}|"
                         r"\bAKIA[0-9A-Z]{16}\b|\bxox[abpr]-[A-Za-z0-9-]{10,}|\bAIza[0-9A-Za-z_-]{30,}|"
                         r"\b(password|passwd|secret|token)\s*[:=]\s*\S{6,})", re.I)


SETUP_MISSING = (": what the user still does by hand to get the result working once it's merged (accounts, keys, "
                 "sign-ins, terms, app settings, a first real try), one `- [claude]` or `- [you]` line per step, or "
                 "`none` when it works with nothing set up")


def setup_plan(text: str) -> dict:
    """`## Setup` read into {"present", "none", "steps": [{n, who, try, text, check, files}], "simpler", "bad"}."""
    sec = spec_section(text, "Setup")
    plan = {"present": sec is not None, "none": False, "steps": [], "simpler": None, "bad": []}
    lines = [ln.strip() for ln in (sec or "").splitlines() if ln.strip()]
    if len(lines) == 1 and lines[0].strip("`*_. ").lower() == "none":
        plan["none"] = True
        return plan
    for ln in lines:
        m = SETUP_STEP.match(ln)
        if m:
            body = m.group(3).strip()
            chk = SETUP_CHECK.search(body)
            files = SETUP_FILES.search(body)
            plan["steps"].append({"n": len(plan["steps"]) + 1, "who": m.group(1).lower(), "try": bool(m.group(2)),
                                  "text": body, "check": chk.group(1).strip() if chk else None,
                                  "files": [f.strip().strip("`") for f in files.group(1).split(",") if f.strip()]
                                  if files else []})
        elif re.match(r"^simpler\s*:", ln, re.I):
            plan["simpler"] = ln.split(":", 1)[1].strip()
        else:
            plan["bad"].append(ln)
    return plan


def setup_problems(text: str) -> list[str]:
    plan = setup_plan(text)
    if not plan["present"] or plan["none"]:
        return []  # a missing section is reported with the others
    fmt = ("one step per line: `- [claude] <what Claude does>` or `- [you] <what only the user can do: a sign-in, "
           "terms, an Allow button, a payment, an install, anything public>`, the real try last as `- [you, try] ...` "
           "or `- [claude, try] ... (check: <command that shows it works>)`, and an optional `Simpler: ...` line; "
           "or just `none`")
    probs = [f"`## Setup` has a line that isn't a step: {ln[:80]!r} ({fmt})" for ln in plan["bad"][:3]]
    steps = plan["steps"]
    if not steps:
        return probs + [f"`## Setup` is empty: {fmt}"]
    tries = [s for s in steps if s["try"]]
    if not tries:
        probs.append("`## Setup` has no real try: end with `- [you, try] <use it once for real>` or `- [claude, try] "
                     "... (check: <command>)`, so the run isn't called set up until it has worked once")
    elif len(tries) > 1 or not steps[-1]["try"]:
        probs.append("`## Setup` has one real try, and it's the last step")
    for st in steps:
        if st["who"] == "claude" and st["try"] and not st["check"]:
            probs.append(f"setup step {st['n']} is Claude's real try, so it needs `(check: <command>)`: a command that "
                         "fails unless it really works; or make it `[you, try]`")
        if st["files"] and st["who"] != "claude":
            probs.append(f"setup step {st['n']} names files, but only a `[claude]` step edits files")
        bad = [f for f in st["files"] if f.startswith(("/", "\\")) or ".." in f.replace("\\", "/").split("/")
               or re.match(r"^[A-Za-z]:", f)]
        if bad:
            probs.append(f"setup step {st['n']}: files must be relative paths inside the repo: {', '.join(bad)}")
        if SECRET_LIKE.search(st["text"]):
            probs.append(f"setup step {st['n']} looks like it holds a secret. The spec never holds one: say where it "
                         "goes (the user's own config folder), not what it is")
    return probs


def acceptance_ids(rd: Path) -> list[str]:
    sec = spec_section((rd / "spec.md").read_text(encoding="utf-8"), "Acceptance") if (rd / "spec.md").exists() else None
    return list(dict.fromkeys(re.findall(r"\bC\d+\b", sec or "")))


_PATHISH = re.compile(r"[\w.\-/\\]+\.(?:py|ps1|psm1|sh|bash|js|mjs|cjs|ts|tsx|jsx|go|rb|php|java|kt|cs|bat|cmd|exe|lua)\b",
                      re.I)


def _rel_paths(text: str) -> list[str]:
    out = []
    for m in _PATHISH.finditer(text or ""):
        rel = m.group(0).replace("\\", "/").strip("`'\"")
        rel = rel[2:] if rel.startswith("./") else rel
        if rel and rel not in out:
            out.append(rel)
    return out


def _at_base(repo: Path, base: str, rel: str) -> bool:
    return bool(base) and subprocess.run(["git", "cat-file", "-e", f"{base}:{rel}"], cwd=repo,
                                         capture_output=True).returncode == 0


def works_own_file_run(cmd: str, globs: list[str], repo: Path, base: str) -> list[str]:
    """0.9.0 (the first real win-picker run, the checker's rule): files a check for new behaviour runs that Work may
    write (on the touch list) and that weren't there at the base commit. Such a check lets Work decide its own
    verdict (I4), whatever the file is called (tests/test-x.ps1, verify.py, checks.ps1, app.py --selftest). A check
    that goes through Test's own script in accept/ is fine, also when that script loads or runs the built code, and so
    is a file the project already had (an old test protecting existing behaviour). Running a new built program
    directly is refused too: comparing its output is Test's script's job, so both cases go through accept/."""
    if re.search(r"(^|[\s\"'/])(\.\./)?accept/[^\s\"']+", (cmd or "").replace("\\", "/")):
        return []
    out = []
    for rel in _rel_paths(cmd):
        if rel.startswith(("/", "../")) or re.match(r"^[A-Za-z]:", rel) or ".cupid/" in rel:
            continue
        if in_touch_list(rel, globs) and not _at_base(repo, base, rel):
            out.append(rel)
    return out


MANUAL_MARK = re.compile(r"\(manual(?::\s*([^)]*))?\)", re.I)  # `(manual)` or, 0.9.0, `(manual: why)`
CORE_MARK = re.compile(r"\(core\)", re.I)
# 0.9.0: reasons that don't hold on a computer with a screen: Test can start the app, press the key and see the window
SCREEN_REASON = re.compile(r"\b(screen|window|display|desktop|gui|visual|look|see|key|keyboard|hotkey|press|click|"
                           r"mouse|tray|ui|interface|monitor|person|human|manual|by hand|live pc)\b", re.I)
REAL_USE_SECONDS = 3  # a visible reaction within this, unless `## Real use` says otherwise


def core_info(text: str) -> dict | None:
    """The one criterion the app exists for, marked `(core)` in `## Acceptance` (0.9.0): its id, whether it's
    manual, and the reason a machine can't try it. None when no line is marked."""
    for ln in (spec_section(text, "Acceptance") or "").splitlines():
        if CORE_MARK.search(ln):
            ids = re.findall(r"\bC\d+\b", ln)
            m = MANUAL_MARK.search(ln)
            return {"id": ids[0] if ids else "", "manual": bool(m), "reason": ((m.group(1) or "").strip() if m else "")}
    return None


def core_problems(text: str, repo: Path) -> list[str]:
    """0.9.0, after a PASS that said nothing about whether the app worked (win-picker: the core use was manual and
    the checks covered two helper functions with fake data). A new app names its core use, a machine tries it for
    real, and only a reason the user sees can leave it to them."""
    acc = spec_section(text, "Acceptance") or ""
    cores = [ln for ln in acc.splitlines() if CORE_MARK.search(ln)]
    probs = []
    if len(cores) > 1:
        probs.append("more than one criterion is marked (core): mark only the one thing the app exists for")
    core = core_info(text)
    if core is None:
        if new_app(repo):
            probs.append("this is a new app: mark the one criterion it exists for as (core), the thing the user will "
                         "do with it (press the key and see the list, send the request and get the answer). Test tries "
                         "it for real, by running the app the way the setup step tells the user to")
        return probs
    if core["manual"]:
        why = core["reason"]
        if not why:
            probs.append(f"{core['id']} (core) is manual with no reason: write `(manual: <why a machine can't try "
                         "it>)`, like a sign-in, a phone or paid hardware. The user sees that reason before they "
                         "approve the plan")
        elif SCREEN_REASON.search(why):
            probs.append(f"{core['id']} (core) is manual because \"{why[:80]}\", but this computer can start the app, "
                         "press keys and see windows: Test tries it for real. Leave it manual only for what a machine "
                         "here can't do (a sign-in, a phone, paid hardware)")
        return probs
    real = spec_section(text, "Real use")
    if real is None or not real.strip():
        probs.append(f"{core['id']} is the core use, so the spec needs a `## Real use` section: `kind:` window, cli, web "
                     "or library; `start:` how the user starts it (for a window or key app, the file they double-click; "
                     "for a command-line tool, the command; for a web app, the command that serves it); the real input "
                     f"and what must be visible, within {REAL_USE_SECONDS} seconds unless it says otherwise")
        return probs
    kind = real_use_kind(text)
    if kind not in REAL_USE_KINDS:
        probs.append("`## Real use` needs a `kind:` line: window (an app with a window or a hotkey), cli (a command-line "
                     "tool), web (a page in a browser) or library (code other code calls)")
        return probs
    start = real_use_start(text)
    if kind != "library" and not start:
        probs.append({"window": "`## Real use` needs a `start:` line: the file the user double-clicks to start the app "
                                "(a .cmd or shortcut on Windows, a .desktop file or script on Linux), built and tried "
                                "for real like the rest. A terminal command that has to stay open isn't a start",
                      "cli": "`## Real use` needs a `start:` line: the command the user types, with real arguments",
                      "web": "`## Real use` needs a `start:` line: the command that serves the app; Test then opens a "
                             "real page in a browser"}[kind])
    elif kind == "window" and (" " in start.strip() or not re.search(r"\.(cmd|bat|lnk|desktop|sh|exe|ps1|pyw|app)$",
                                                                      start.strip(), re.I)):
        probs.append(f"`start: {start}` isn't a file to double-click: an app with a window or a hotkey needs one (a "
                     ".cmd or shortcut on Windows, a .desktop file or script on Linux), not a terminal command")
    if kind == "window" and re.search(r"\b(background|tray|hotkey|hot key|keeps running|resident|daemon|listens)\b",
                                      real, re.I) and not re.search(r"^\s*[-*]?\s*running:\s*\S", real, re.I | re.M):
        probs.append("this app keeps running in the background, so `## Real use` needs a `running:` line: how it shows "
                     "it's running once it's ready (a tray icon, a short notice) and how it says why when it can't start")
    return probs


REAL_USE_KINDS = ("window", "cli", "web", "library")


def real_use_kind(text: str) -> str:
    m = re.search(r"^\s*[-*]?\s*kind:\s*`?(\w+)", spec_section(text, "Real use") or "", re.I | re.M)
    k = m.group(1).lower() if m else ""
    return {"desktop": "window", "gui": "window", "app": "window", "command": "cli", "lib": "library"}.get(k, k)


def real_use_start(text: str) -> str:
    """How the user starts the app, from `## Real use` (0.9.0): the file to double-click for a window app, the
    command for a CLI or a web app. '' when none is given."""
    m = re.search(r"^\s*[-*]?\s*start:\s*(.+?)\s*$", spec_section(text, "Real use") or "", re.I | re.M)
    return m.group(1).strip().strip("`").strip() if m else ""


def spec_shape_problems(rd: Path) -> list[str]:
    """Rigid shape for Brain's output, so a spec with mistakes is caught with exact errors before anyone builds
    on it (the checked-steps rule). Every rule is mechanical: nothing here needs judgment."""
    text = (rd / "spec.md").read_text(encoding="utf-8")
    probs = [f"spec.md has no `## {s}` section" + (SETUP_MISSING if s == "Setup" else "")
             for s in SPEC_SECTIONS if spec_section(text, s) is None]
    for s in ("Why", "Acceptance"):
        if spec_section(text, s) is not None and not spec_section(text, s).strip():
            probs.append(f"`## {s}` is empty")
    ids = acceptance_ids(rd)
    if spec_section(text, "Acceptance") is not None and not ids:
        probs.append("`## Acceptance` names no criteria (C1, C2, ...)")
    touch = touch_globs(rd)
    if not touch:
        probs.append("touch.txt lists nothing Work may change")
    acc = spec_section(text, "Acceptance") or ""
    repo = rd.parent.parent.parent
    head = _git(["rev-parse", "HEAD"], cwd=repo, check=False) if (repo / ".git").exists() else ""
    for ln in acc.splitlines():
        if re.search(r"\(keep\)", ln, re.I):
            continue  # protects behaviour that was there: an old project test is the right check (lock checks agrees)
        # a command in the criterion (in backticks) that runs a TEST file Work writes: Work would decide its own
        # verdict. Naming the app's own command is fine (a command-line tool's criterion should); lock checks
        # applies the full rule to the locked commands
        own = [f for cmd in re.findall(r"`([^`]+)`", ln) for f in works_own_file_run(cmd, touch, repo, head)
               if is_test_file(f) or re.match(r"(^|.*/)(test|check|verify)[-_.]", f, re.I)]
        if own:
            cid = (re.findall(r"\bC\d+\b", ln) or ["a criterion"])[0]
            probs.append(f"{cid}'s command runs {', '.join(own)}, a file Work writes (on the touch list, not there "
                         "yet), so Work would decide its own verdict (I4). Write the behaviour and the interface Test "
                         "needs (a function, a command, an output); Test writes the check in accept/")
    sec = spec_section(text, "Touch list")
    if sec is not None and touch:  # the one that's enforced is touch.txt; the spec's copy must say the same
        listed = {re.sub(r"\s+\([^)]*\)\s*$", "", re.sub(r"^[-*]\s*", "", ln.strip())).strip().strip("`").strip()
                  for ln in sec.splitlines()}
        listed = {x[2:] if x.startswith("./") else x for x in listed if x and x.lower() != "none"}
        norm = {g[2:] if g.startswith("./") else g for g in touch}
        widened = {m.group(1) for e in run_meta(rd).get("log", [])  # added later with the user's recorded words
                   if (m := re.match(r"decision: touch list \+ (\S+) \(user:", str(e.get("step", ""))))}
        if listed != norm - widened and listed != norm:
            probs.append("`## Touch list` in spec.md and touch.txt differ: they must list the same paths "
                         f"(spec: {', '.join(sorted(listed)) or 'nothing'}; touch.txt: {', '.join(sorted(norm))})")
    probs += [f"touch.txt entry must be a relative path inside the repo: {g}" for g in touch
              if g.startswith("/") or ".." in g.split("/") or re.match(r"^[A-Za-z]:", g)]
    repo = rd.parent.parent.parent
    suite = has_test_suite(repo) if touch and (repo / ".git").exists() else None
    if suite:  # Work must be able to add a test (ficent code), so the touch list has to reach one
        code_touch = [g for g in touch if not g.startswith("docs/") and
                      (g.endswith("/") or not Path(g).suffix or is_code_file(g))]  # folders and code, not config
        tracked = _git(["ls-files"], cwd=repo, check=False).splitlines()
        reaches = any(is_test_file(g) or g.rstrip("/").rsplit("/", 1)[-1] in ("tests", "test", "__tests__", "spec", "specs")
                      for g in touch) or any(is_test_file(f) and in_touch_list(f, touch) for f in tracked)
        if code_touch and not reaches:
            probs.append(f"the project has tests ({suite}) but touch.txt reaches none: add the test file or folder "
                         "Work will update, so it can add a test for the code it changes")
    for f in ("skills.txt", "deps.txt"):
        if not (rd / f).exists():
            probs.append(f"no {f} (write it empty if there's nothing to list)")
    tf = rd / "tasks.md"
    if not tf.exists():
        return probs + ["no tasks.md"]
    tasks = task_criteria(rd)
    if not tasks:
        probs.append("tasks.md has no `## T1 ...` task")
    acc = spec_section(text, "Acceptance") or ""
    manual = {c for ln in acc.splitlines() if MANUAL_MARK.search(ln) for c in re.findall(r"\bC\d+\b", ln)}
    body = tf.read_text(encoding="utf-8")
    for task in tasks:
        sec = re.search(rf"^#+\s*{task}\b(.*?)(?=^#+\s*T\d+\b|\Z)", body, flags=re.M | re.S).group(0)
        if not re.search(rf"\b({'|'.join(SIZES)})\b", sec, re.I):
            probs.append(f"{task} has no size (tiny, medium or large)")
        if not tasks[task]:
            probs.append(f"{task} has no `Criteria:` line")
        unknown = [c for c in tasks[task] if c not in ids]
        if unknown:
            probs.append(f"{task} names criteria that aren't in `## Acceptance`: {', '.join(unknown)}")
        elif tasks[task] and all(c in manual for c in tasks[task]):  # 0.6.1: such a task could never pass
            probs.append(f"{task} has only manual criteria ({', '.join(tasks[task])}): a task passes only on a "
                         "criterion a command proves, so give it one (a docs task can check its file says what it "
                         "should) or move its manual criteria into a task that has one")
    uncovered = [c for c in ids if not any(c in cs for cs in tasks.values())]
    if tasks and uncovered:
        probs.append(f"criteria no task covers: {', '.join(uncovered)}")
    if new_app(repo):  # 0.8.1: win-picker's first run planned 27 checks and never landed; a first run is a slice
        sizes = {t: s for t, s in task_sizes(rd).items()}
        too = []
        if len(ids) > FIRST_SLICE["criteria"]:
            too.append(f"{len(ids)} criteria (at most {FIRST_SLICE['criteria']})")
        if len(tasks) > FIRST_SLICE["tasks"]:
            too.append(f"{len(tasks)} tasks (at most {FIRST_SLICE['tasks']})")
        if "large" in sizes.values():
            too.append("a task sized large")
        if too:
            probs.append("this is a new app, and its first run is its smallest usable slice: the one thing the user "
                         "asked for working end to end. This plan has " + ", ".join(too) + ". Keep that one thing and "
                         "put the rest, one line each, under `## Later`; a later run builds it on top")
    return probs + core_problems(text, repo) + setup_problems(text) + machine_problems(text)


FIRST_SLICE = {"criteria": 6, "tasks": 3}  # PLACEHOLDERS: a new app's first run (0.8.1), to be measured on real runs


def new_app(repo: Path) -> bool:
    """A project with no code yet in git (only docs, config or nothing): its first run is a slice."""
    if not (repo / ".git").exists():
        return False
    files = _git(["ls-files"], cwd=repo, check=False).splitlines()
    return not any(is_code_file(f) and not f.startswith((".cupid/", "docs/")) for f in files)


MACHINE_LINE = re.compile(r"^[-*]\s*`?([A-Za-z0-9_.+-]+)`?(?:\s+(.*))?$")


def machine_tools(text: str) -> list[tuple[str, str]]:
    """`## Machine`: the programs the plan needs on this computer, one per line (`- python3`, `- node 18+ for the
    build`). Optional; `none` is fine."""
    sec = spec_section(text, "Machine") or ""
    out = []
    for ln in sec.splitlines():
        m = MACHINE_LINE.match(ln.strip())
        if m and m.group(1).lower() != "none":
            out.append((m.group(1), (m.group(2) or "").strip()))
    return out


MACHINE_OS = {"windows": "Windows", "win": "Windows", "linux": "Linux", "macos": "Darwin", "mac": "Darwin",
              "osx": "Darwin"}
MACHINE_ALIASES = {"python": ("python3", "python", "py"), "python3": ("python3", "python", "py"),
                   ".net": ("dotnet",), "dotnet": ("dotnet",), "net": ("dotnet",), "node": ("node",),
                   "nodejs": ("node",), "node.js": ("node",), "rust": ("cargo", "rustc"), "go": ("go",),
                   "golang": ("go",), "java": ("java",), "jdk": ("java", "javac")}


def machine_has(name: str) -> bool:
    """A `## Machine` line's first word: an operating system ("Windows 11") is compared with this one, a language
    ("Python 3.11", ".NET SDK") is looked for under the names its programs have, anything else as a program."""
    import platform
    key = name.lower().rstrip(":,")
    if key in MACHINE_OS:
        return platform.system() == MACHINE_OS[key]
    return any(shutil.which(c) for c in MACHINE_ALIASES.get(key, (name,)))


def machine_problems(text: str) -> list[str]:
    """0.8.1: the plan is tried against the real machine before the freeze, not discovered missing mid-build."""
    import platform
    lack = [t for t, _ in machine_tools(text) if not machine_has(t)]
    oses = [t for t in lack if t.lower().rstrip(":,") in MACHINE_OS]
    missing = [t for t in lack if t not in oses]
    out = [f"`## Machine` says {', '.join(oses)}, but this computer runs {platform.system()}: plan for this one, or "
           "run Cupid.js on that computer"] if oses else []
    if missing:
        out.append(f"`## Machine` needs {', '.join(missing)}, which this computer doesn't have on its PATH: the user "
                   "installs it first (Lead says how, in one line), or Brain plans with what is there")
    return out


def later_ideas(text: str) -> list[str]:
    """`## Later`: what the user asked for that this run leaves for a later one (0.8.1). Never judged."""
    sec = spec_section(text, "Later") or ""
    return [re.sub(r"^[-*]\s*", "", ln.strip()) for ln in sec.splitlines()
            if ln.strip() and ln.strip().lower() not in ("none", "- none")]


def keep_later(root: Path, rd: Path, text: str) -> None:
    """Add the spec's `## Later` lines to `.cupid/later.md` once each, so the next run starts from them."""
    ideas = later_ideas(text)
    if not ideas:
        return
    f = C.cupid_dir(root) / "later.md"
    old = f.read_text(encoding="utf-8") if f.is_file() else "# Later\nWhat earlier runs left for later, newest last. Brain starts a new plan from here.\n"
    add = [i for i in ideas if f"- {i} " not in old and not old.rstrip().endswith(f"- {i}")
           and f"- {i}\n" not in old]
    if add:
        C.write_text_atomic(f, old.rstrip("\n") + "\n" + "".join(f"- {i} (from run {rd.name})\n" for i in add))


def accept_entries(rd: Path) -> list[str]:
    """What accept.lock holds: every file in accept/ and its hash. `__pycache__` folders are left out: running a
    check by hand writes one, and checks never read them (run_cmd points Python's cache at an empty folder), so
    neither a leftover nor planted bytecode there can change what a check does."""
    acc = rd / "accept"
    files = sorted(p for p in acc.rglob("*") if p.is_file() and "__pycache__" not in p.relative_to(acc).parts)
    return [f"{sha256_file(p)}  {p.relative_to(acc).as_posix()}" for p in files]


def load_checks(rd: Path) -> dict:
    """accept/checks.json: {"setup": [cmd...], "timeout": s, "checks": [{id, run, kind} | {id, manual}]}.
    A bare list is read as checks of kind "change"."""
    raw = read_json(rd / "accept" / "checks.json")
    if isinstance(raw, list):
        raw = {"checks": raw}
    if not isinstance(raw, dict) or not isinstance(raw.get("checks"), list) or not raw["checks"]:
        raise ValueError("accept/checks.json must hold a non-empty list of checks")
    setup = raw.get("setup", [])
    if isinstance(setup, str):
        setup = [setup]
    checks, seen = [], set()
    for c in raw["checks"]:
        if not isinstance(c, dict) or not c.get("id"):
            raise ValueError(f"bad check entry: {c}")
        if c["id"] in seen:
            raise ValueError(f"check id {c['id']} appears twice")
        seen.add(c["id"])
        if c.get("manual"):
            checks.append({"id": c["id"], "manual": str(c["manual"])})
            continue
        if not c.get("run"):
            raise ValueError(f"check {c['id']} needs `run`, or `manual` with the reason it can't be a command")
        kind = c.get("kind", "change")
        if kind not in CHECK_KINDS:
            raise ValueError(f"check {c['id']}: kind must be one of {sorted(CHECK_KINDS)}")
        if TRIVIAL_CHECK.match(c["run"]):
            raise ValueError(f"check {c['id']} doesn't exercise the change: {c['run']!r}")
        checks.append({"id": c["id"], "run": c["run"], "kind": kind, **({"screen": True} if c.get("screen") else {}),
                       **({"core": True} if c.get("core") else {})})
    if not any("run" in c for c in checks):
        raise ValueError("every check is manual: at least one criterion has to be a command")
    return {"setup": [s for s in setup if s], "timeout": float(raw.get("timeout", DEFAULT_TIMEOUT)),
            "checks": checks}


def manifest_state(wt: Path) -> str:
    """Hash of the dependency manifests in the worktree, so setup re-runs only when they change."""
    files = _git(["ls-files"], cwd=wt, check=False).splitlines()
    parts = [f"{f}:{sha256_file(wt / f)}" for f in sorted(files) if Path(f).name in MANIFESTS and (wt / f).is_file()]
    return sha256_bytes("\n".join(parts).encode())


def run_setup(rd: Path, wt: Path, spec: dict, force=False) -> list[dict]:
    """Run the locked setup commands (install the project's own dependencies) when the manifests changed."""
    if not spec["setup"]:
        return []
    mark = rd / "evidence" / "setup.json"
    state = manifest_state(wt)
    prev = read_json(mark, {}) or {}
    if not force and prev.get("manifests") == state and prev.get("ok"):
        return prev.get("runs", [])
    runs = [run_cmd(cmd, wt, rd, spec["timeout"], rd / "evidence" / "setup" / f"setup-{i}.out")
            for i, cmd in enumerate(spec["setup"])]
    write_json(mark, {"manifests": state, "ok": all(r["exit"] == 0 for r in runs), "runs": runs, "at": now()})
    return runs


def lock_checks(root: Path, rd: Path, force: bool) -> int:
    if spec_gap_open(rd) is not None:
        die("Test's spec check found a SPEC_GAP (verdict/spec-check.json): Brain revises the spec and it's frozen "
            f"again ({LOCK_SPEC}) before any checks are locked")
    return _lock_checks(root, rd, force)


def relock_covered(rd: Path) -> str | None:
    """The user's words that froze the spec again after the checks were locked (0.7.2). Re-locking the checks for
    the spec the user has just approved needs no second yes for the same change; a re-lock with no new freeze still
    asks. Runs from before 0.7.2 compare the two locks' times."""
    lockf, specf = rd / "accept.lock", rd / "spec.lock"
    sl = read_json(specf, {}) or {}
    if not lockf.exists() or not specf.exists() or not str(sl.get("approved", "")).strip():
        return None
    if C.meta_tampered(rd) or seal_problems(rd, cited=set()):  # 0.8.1: an edited run.json never stands in for a yes
        return None
    meta = run_meta(rd)
    if "accept_freeze" in meta and "freeze" in sl:
        newer = meta["accept_freeze"] != sl["freeze"]
    elif meta.get("accept_spec_at"):  # 0.7.2 runs: the freeze's time, to the second
        newer = meta["accept_spec_at"] != sl.get("at")
    else:
        newer = specf.stat().st_mtime > lockf.stat().st_mtime
    return str(sl["approved"]) if newer else None


def _lock_checks(root: Path, rd: Path, force: bool) -> int:
    """Lock Test's checks, after proving them red-first on the base tree (spec 6)."""
    before = read_pair(rd)
    meta, sealed, why = before
    if why and (why.startswith("unreadable") or not force):
        die(seal_trouble(rd, why))
    # Locked before, even if accept.lock is gone. A first lock that stopped halfway isn't in run.json: it starts over.
    if (meta.get("accept_lock") or ((rd / "accept.lock").exists() and not (sealed or {}).get("accept.lock"))) and not force:
        die("checks are already locked; re-locking needs --force, keeps the old lock and is noted in the run log")
    vs = verify_spec(rd)  # 0.8.1: the checks serve the spec and tasks the user froze (tasks' sizes pick the mode)
    if not vs["ok"]:
        die(f"{vs['detail']}: the checks are locked for the frozen plan only. Change it with Brain and the user's yes "
            f"({LOCK_SPEC}), or put it back")
    try:
        spec = load_checks(rd)
    except ValueError as e:
        die(str(e))
    ids = {c["id"] for c in spec["checks"]}
    want = set(acceptance_ids(rd))
    if want and ids != want:
        missing, extra = sorted(want - ids), sorted(ids - want)
        die("checks.json must have exactly one check per criterion in the spec's Acceptance"
            + (f"; missing: {', '.join(missing)}" if missing else "") + (f"; not in the spec: {', '.join(extra)}" if extra else ""))
    # Only the spec the user approved decides what a person checks by eye; Test can't make a hard criterion manual.
    sec = spec_section((rd / "spec.md").read_text(encoding="utf-8"), "Acceptance") or "" if (rd / "spec.md").exists() else ""
    spec_manual = {c for ln in sec.splitlines() if MANUAL_MARK.search(ln) for c in re.findall(r"\bC\d+\b", ln)}
    check_manual = {c["id"] for c in spec["checks"] if "manual" in c}
    run_checks = [c for c in spec["checks"] if "run" in c]
    core = core_info((rd / "spec.md").read_text(encoding="utf-8")) if (rd / "spec.md").exists() else None
    if core and not core["manual"]:  # 0.9.0: the core use is proven by running the real app, by Test's own script
        cc = next((c for c in spec["checks"] if c["id"] == core["id"]), None)
        if not cc or "run" not in cc or not cc.get("core") or cc.get("kind") == "keep":
            die(f"{core['id']} is the core use: its check is Test's real-use script in accept/, locked with \"core\": true "
                "(and \"screen\": true for a desktop app). It starts the app as the setup step tells the user, sends "
                f"real input and needs a visible result within {REAL_USE_SECONDS} seconds (see skills/real-use/)")
        spec_text_ = (rd / "spec.md").read_text(encoding="utf-8")
        start = real_use_start(spec_text_) if real_use_kind(spec_text_) == "window" else ""
        named = " ".join([cc["run"]] + [f.read_text(encoding="utf-8", errors="replace")
                                        for f in (rd / "accept").glob("*") if f.is_file() and f.name in cc["run"]])
        if start and Path(start).name.lower() not in named.lower():  # the hand-over start is tried, not another way
            die(f"{core['id']}'s real-use check never starts the app with {start}, the start the user will "
                "double-click (`## Real use`). Start it that way, normal window, real input")
    for c in run_checks:  # 0.9.0: a check for new behaviour that runs a file Work writes lets Work judge itself (I4)
        if c.get("kind") == "keep":
            continue
        own = works_own_file_run(str(c["run"]), touch_globs(rd), root, meta.get("base", ""))
        if own:
            die(f"{c['id']}'s check runs {', '.join(own)}: a file on Work's touch list that wasn't there at the base "
                "commit, so Work would decide its own verdict (I4). Write the check as Test's own script in accept/ "
                "(it may load or run the built code and compare its output), then lock again")
    spec_keep = {c for ln in sec.splitlines() if re.search(r"\(keep\)", ln, re.I) for c in re.findall(r"\bC\d+\b", ln)}
    if run_checks and all(c["kind"] == "keep" for c in run_checks) and \
            not all(c["id"] in spec_keep for c in run_checks):
        die("every check is `keep`, so none has to fail before the change: a check that ignores the code would pass. "
            "Make the check for the new behaviour a `change` check (it must fail on the base tree), or, if the task "
            "really only protects behaviour, the spec must mark those criteria `(keep)`")
    unmarked = sorted(c["id"] for c in run_checks if c["kind"] == "keep" and c["id"] not in spec_keep)
    if want and unmarked:  # 0.4.19: a keep never has to fail first, so only the spec the user approved makes one
        die(f"{', '.join(unmarked)} {'is' if len(unmarked) == 1 else 'are'} kind keep in checks.json, but the spec doesn't "
            "mark that criterion `(keep)`. A keep check never has to fail before the change, so only the spec can ask "
            "for one. Make it a `change` check that fails on the base tree, or, if the criterion only protects "
            "behaviour that already works, Brain marks it `C2 (keep): ...` in the spec and the user approves the "
            "spec again")
    if want and check_manual != spec_manual:
        die("manual checks must match the criteria the spec marks manual"
            + (f"; marked manual in checks.json only: {', '.join(sorted(check_manual - spec_manual))}"
               if check_manual - spec_manual else "")
            + (f"; manual in the spec but given a command: {', '.join(sorted(spec_manual - check_manual))}"
               if spec_manual - check_manual else ""))
    mapping = task_criteria(rd)
    if len(mapping) > 1:
        unmapped_tasks = [t for t, cs in mapping.items() if not cs]
        if unmapped_tasks:
            die(f"tasks without a `Criteria:` line: {', '.join(unmapped_tasks)} (Brain maps each task to criteria)")
    if mapping:
        unknown = sorted({c for cs in mapping.values() for c in cs} - ids)
        if unknown:
            die(f"tasks.md names criteria with no check: {', '.join(unknown)}")
        orphan = sorted(ids - {c for cs in mapping.values() for c in cs})
        if orphan and len(mapping) > 1:
            die(f"criteria no task covers: {', '.join(orphan)}")
    wt = rd / "wt"
    if not wt.exists():
        die("no worktree yet: run `cupid state worktree` first, so the checks can be proven on the base tree")
    if not meta.get("base"):  # 0.8.2: a stop between `git worktree add` and its record
        die("the worktree's record wasn't saved (a stop in the middle): run `cupid state worktree` again, then this")
    tmp = None
    if _git(["rev-parse", "HEAD"], cwd=wt) != meta.get("base"):
        if not force and not meta.get("from"):  # a run started --from carries commits: prove on the base checkout
            die("the worktree already has commits: checks are proven on the untouched base tree, before Work starts")
        # Re-lock mid-run (after a SPEC_GAP): prove the new checks on a throwaway checkout of the base commit.
        # It sits beside wt/ so the checks' ../accept/ paths still resolve.
        tmp = rd / ".basewt"
        _git(["worktree", "remove", "--force", str(tmp)], cwd=root, check=False)
        _git(["worktree", "add", "--detach", str(tmp), meta["base"]], cwd=root)
        wt = tmp
    try:
        return _prove_and_lock(root, rd, spec, wt, before)
    finally:
        if tmp is not None:
            _git(["worktree", "remove", "--force", str(tmp)], cwd=root, check=False)


def unproven_widening(rd: Path, meta: dict, frozen_sha: str | None) -> str | None:
    """touch.txt without the paths `lock touch` added (its log names them), when what's left is exactly the frozen
    list. None when it isn't: then a difference is a hand edit and stays one."""
    tf = rd / "touch.txt"
    added = [mm.group(1) for e in meta.get("log") or [] if isinstance(e, dict)
             for mm in [re.match(r"decision: touch list \+ (\S+)", str(e.get("step", "")))] if mm]
    if not frozen_sha or not added or not tf.is_file():
        return None
    lines = tf.read_text(encoding="utf-8").rstrip("\n").split("\n")
    for path in reversed(added):  # each widening appended one line
        if not lines or lines[-1].strip() != path:
            return None
        lines.pop()
    body = "\n".join(lines)
    return next((t for t in (body + "\n", body, body + "\n\n") if sha256_bytes(t.encode()) == frozen_sha), None)


def _prove_and_lock(root: Path, rd: Path, spec: dict, wt: Path, before: tuple) -> int:
    """`before`: run.json and the seal as they were when this lock was asked for (read_pair)."""
    meta, frozen = before[0], sha256_file(rd / "spec.lock")
    setup = run_setup(rd, wt, spec, force=True)
    bad = [f"setup `{r['run']}` exited {r['exit']}" for r in setup if r["exit"] != 0]
    base_runs, wrong = {}, []
    if not bad:
        for c in spec["checks"]:
            if "run" not in c:
                continue
            r = run_cmd(c["run"], wt, rd, spec["timeout"], rd / "evidence" / "base" / f"{c['id']}.out")
            base_runs[c["id"]] = {**r, "kind": c["kind"]}
            if c["kind"] == "change" and (r["exit"] == 0 or r["exit"] == "timeout"):
                wrong.append(f"{c['id']} (change) {'passes' if r['exit'] == 0 else 'times out'} on the base tree, "
                             "so it can't tell the change apart; make it fail before the change, or mark it kind keep")
            if c["kind"] == "keep" and r["exit"] != 0:
                wrong.append(f"{c['id']} (keep) fails on the base tree (exit {r['exit']}); a keep check must hold "
                             "before and after")
    dirty = _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False)
    if dirty:
        _git(["checkout", "--", "."], cwd=wt, check=False)  # base tree, nothing of Work's yet: safe to restore
        wrong.append("the checks changed tracked files in the worktree (restored); checks must only read and run")
    if not bad and not wrong:
        wrong += empty_folder_problems(rd, spec)
    if not bad and not wrong:
        wrong += harmless_edit_problems(root, rd, meta, spec)
    if bad or wrong:
        out({"locked": False, "problems": bad + wrong})
        return 1
    base = json.dumps({"tree_hash": _git(["rev-parse", "HEAD^{tree}"], cwd=wt), "head": meta.get("base"),
                       "checks": base_runs, "at": now(), "untracked_after": untracked(wt)}, indent=2) + "\n"
    lockf, new_lock = rd / "accept.lock", "\n".join(accept_entries(rd)) + "\n"
    sl = read_json(rd / "spec.lock", {}) or {}
    lost = before[2] or ("" if before[1].get("spec.lock") else "damaged: it has no hash of the frozen spec")
    dropped = []

    def load(_):
        s, why = read_seal(rd)
        if s != before[1] or why != before[2] or sha256_file(rd / "spec.lock") != frozen:
            die("the run's record changed while the checks were being proven, so nothing was locked. Run the same "
                "command again")
        if not lost:
            return s
        # Re-made from nothing: no file in the run folder says what was locked or judged before (0.8.2). Only what
        # makes the run stricter comes along: FAIL locks (update_pair) and a verdict per task.
        if seal_path(rd).exists():
            shutil.copy2(seal_path(rd), seal_path(rd).with_suffix(f".damaged-{int(time.time())}"))
        return {"run": rd.name, "project": str(rd.resolve().parent.parent.parent), "spec.lock": frozen,
                "accept_history": [], "locked": {k: "FAIL" for k in fail_locks(s)},
                **({"prompts_seen": True} if C.prompts_path(root).exists() else {})}

    def lock(m, s):
        files = [(rd / "evidence" / "base.json", base), (lockf, new_lock)]
        for line in RELOCK_LOG:
            add_log(m, line)
        if lost:
            dropped.extend(k for k in ("extra_tries", "touch_sha256") if m.pop(k, None))  # each needs a new yes
            base_touch = unproven_widening(rd, m, sl.get("touch_sha256")) if "touch_sha256" in dropped else None
            if base_touch is not None:  # 0.9.1 (gap walk 9502): back to the frozen list, so a path still needed is
                files.append((rd / "touch.txt", base_touch))  # asked about again, not reported as a hand edit
                add_log(m, "touch list back to the frozen one: its widening was approved before the record was lost")
            add_log(m, f"the helper's record was {lost.split(':')[0]}; re-made after the checks were proven again")
        elif s.get("accept.lock") and not unfinished_lock(m, s):  # one that never finished was never the lock
            s.setdefault("accept_history", []).append(s["accept.lock"])
        m["accept_history"] = list(s.get("accept_history") or [])
        if lockf.exists():
            kept = list(rd.glob("accept.lock.v*"))
            if lockf.read_bytes() not in [k.read_bytes() for k in kept]:
                files.insert(0, (rd / f"accept.lock.v{len(kept) + 1}", lockf.read_text(encoding="utf-8")))
            add_log(m, "checks re-locked with --force (old lock kept)")
        if s.get("judge") not in ("once", "each"):  # fixed at the first lock; never switches mid-way
            judged = any(f.name != "spec-check.json" for f in (rd / "verdict").glob("*.json")) \
                if (rd / "verdict").is_dir() else False  # 0.8.1: the spec check's note isn't a verdict
            keep = m.get("judge") if not lost or m.get("judge") == "each" else None
            if lost and keep is None and C.verify_frozen_tasks(rd):  # 0.8.2: the frozen plan's sizes decide, as at
                keep = C.planned_judge(rd)  # the first lock; switching to task by task mid-run asked for built work again
            s["judge"] = keep if keep in ("once", "each") else "each" if judged else C.planned_judge(rd)
        m["judge"] = s["judge"]
        m["accept_lock"] = s["accept.lock"] = sha256_bytes(new_lock.encode())
        s.setdefault("evidence", {})["base.json"] = sha256_bytes(base.encode())
        m["accept_spec_at"] = sl.get("at")  # which freeze these checks serve
        if "freeze" in sl:
            m["accept_freeze"] = sl["freeze"]
        return files
    if lockf.exists() or lost:  # a forced re-lock re-proved every check, with the user's yes: run.json anew (0.8.1)
        C.RESEAL_META = True
    meta = update_pair(rd, lock, load)
    if unfinished_lock(*read_pair(rd)[:2]) or not verify_accept(rd)["ok"]:
        die("the new lock doesn't read back as it was written: run the same command again")
    out({"locked": True, "accept_lock": meta["accept_lock"], "checks": len(spec["checks"]),
         "red_first": {k: v["exit"] for k, v in base_runs.items()},
         **({"record_remade": lost, "needs_a_new_yes": dropped} if lost else {})})
    return 0


def empty_folder_problems(rd: Path, spec: dict) -> list[str]:
    """0.4.19: a keep check that also passes in an empty folder (no project files at all) doesn't read the code it
    is meant to protect: `true || false`, `python3 -c pass`, an accept script that imports nothing of the project.
    The folder sits beside wt/, so a check's ../accept/ paths still resolve."""
    keep = [c for c in spec["checks"] if "run" in c and c["kind"] == "keep"]
    if not keep:
        return []
    d = rd / ".emptywt"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    out_ = []
    try:
        for c in keep:
            r = run_cmd(c["run"], d, rd, spec["timeout"], rd / "evidence" / "probe" / f"{c['id']}-empty.out")
            if r["exit"] == 0:
                out_.append(f"{c['id']} (keep) also passes in an empty folder with none of the project's files, so it "
                            "doesn't read the code it should protect. Point it at the project's own tests or code, for "
                            "example `python3 -m pytest tests/test_x.py` or a ../accept/ script that imports the code")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out_


# A comment each kind of file takes at its end without changing what it does.
COMMENT_ENDS = {".py": "# {}", ".sh": "# {}", ".rb": "# {}", ".pl": "# {}", ".r": "# {}", ".yml": "# {}",
                ".yaml": "# {}", ".toml": "# {}", ".js": "// {}", ".jsx": "// {}", ".ts": "// {}", ".tsx": "// {}",
                ".mjs": "// {}", ".cjs": "// {}", ".go": "// {}", ".rs": "// {}", ".java": "// {}", ".kt": "// {}",
                ".c": "// {}", ".h": "// {}", ".cc": "// {}", ".cpp": "// {}", ".hpp": "// {}", ".cs": "// {}",
                ".swift": "// {}", ".php": "// {}", ".css": "/* {} */", ".scss": "// {}", ".md": "<!-- {} -->",
                ".html": "<!-- {} -->", ".txt": "{}"}
PROBE_NOTE = "cupid: a harmless probe edit, a comment only"


def harmless_edit_problems(root: Path, rd: Path, meta: dict, spec: dict) -> list[str]:
    """0.4.19 (an outside review's F02): a change check that only notices "something changed" (a new commit, a
    diff, a newer file) fails on the base tree and passes after any edit, so red-first alone lets it through. Run
    the change checks once more on a throwaway checkout of the base with only a comment added to a file the touch
    list covers, committed: they must still fail. Setup isn't run there (to keep it quick), so a check that needs installed
    packages simply fails there, which never refuses anything."""
    change = [c for c in spec["checks"] if "run" in c and c["kind"] == "change"]
    if not change or not meta.get("base"):
        return []
    pw = rd / ".probewt"
    _git(["worktree", "remove", "--force", str(pw)], cwd=root, check=False)
    shutil.rmtree(pw, ignore_errors=True)
    _git(["worktree", "add", "--detach", str(pw), meta["base"]], cwd=root, check=False)
    out_ = []
    try:
        if not (pw / ".git").exists():
            log_line("hooks.log", "harmless-edit probe skipped: git couldn't make the throwaway checkout")
            return []
        globs = touch_globs(rd)
        files = [f for f in _git(["ls-files"], cwd=pw, check=False).splitlines() if f]
        pick = next((f for ext in COMMENT_ENDS for f in files
                     if f.lower().endswith(ext) and in_touch_list(f, globs) and (pw / f).is_file()), None)
        if pick:
            body = (pw / pick).read_bytes()
            sep = b"" if body.endswith(b"\n") or not body else b"\n"
            (pw / pick).write_bytes(body + sep + COMMENT_ENDS[next(e for e in COMMENT_ENDS if pick.lower().endswith(e))]
                                    .format(PROBE_NOTE).encode() + b"\n")
            what = f"a comment added to {pick}"
        else:
            pick = ".cupid-probe"
            (pw / pick).write_text(PROBE_NOTE + "\n", encoding="utf-8")
            what = "a new file .cupid-probe"
        _git(["add", "--", pick], cwd=pw, check=False)
        _git(["-c", "user.name=cupid", "-c", "user.email=cupid@localhost", "-c", "commit.gpgsign=false",
              "commit", "-q", "--no-verify", "-m", "cupid probe"], cwd=pw, check=False)
        for c in change:
            r = run_cmd(c["run"], pw, rd, spec["timeout"], rd / "evidence" / "probe" / f"{c['id']}-harmless.out")
            if r["exit"] == 0:
                out_.append(f"{c['id']} (change) also passes on the old code with only a harmless edit ({what}), so it "
                            "notices that something changed, not the behaviour the criterion asks for. Make it check "
                            "the behaviour itself: call the code and compare the result")
    finally:
        _git(["worktree", "remove", "--force", str(pw)], cwd=root, check=False)
        shutil.rmtree(pw, ignore_errors=True)
        _git(["worktree", "prune"], cwd=root, check=False)
    return out_


def run_try(rd: Path, task: str) -> int:
    nums = [int(m.group(1)) for p in (rd / "evidence").glob(f"{task}-*.json")
            if (m := re.match(rf"^{re.escape(task)}-(\d+)\.json$", p.name))]
    return max(nums, default=0)


def left_by_checks(rd: Path, task: str | None = None) -> set[str]:
    """Files git doesn't track that the checks themselves left (build output with no .gitignore): on the base
    when they were locked, and after the last evidence run of this task (or any task)."""
    names = [f"{task}-{run_try(rd, task)}.json"] if task else \
        [f"{t}-{run_try(rd, t)}.json" for t in [*task_ids(rd), RUN_TASK] if run_try(rd, t)]
    out = set((read_json(rd / "evidence" / "base.json", {}) or {}).get("untracked_after") or [])
    for n in names:
        out |= set((read_json(rd / "evidence" / n, {}) or {}).get("untracked_after") or [])
    return out


def untracked(wt: Path) -> list[str]:
    """Files git doesn't track and doesn't ignore."""
    return [ln[3:] for ln in _git(["status", "--porcelain", "--untracked-files=all"], cwd=wt, check=False).splitlines()
            if ln.startswith("??")] if (wt / ".git").exists() or wt.exists() else []


def changed_files(wt: Path, base: str) -> list[str]:
    return [f for f in _git(["diff", "--name-only", base, "HEAD"], cwd=wt, check=False).splitlines() if f]


def work_report_commit(rd: Path, task: str) -> str | None:
    reports = sorted((rd / "work").glob(f"{task}-*.md"),
                     key=lambda p: int(re.sub(r"\D", "", p.stem.rsplit("-", 1)[-1]) or 0))
    if not reports:
        return None
    m = re.search(r"^commit:\s*`?([0-9a-f]{7,40})", read_work_report(reports[-1]), re.M)
    return m.group(1) if m else None


def last_judged_head(rd: Path, wt: Path, head: str) -> str | None:
    """The newest commit an earlier evidence run judged that's still in the history (the start of this try)."""
    best = None
    src = (run_meta(rd).get("from") or {}).get("run")  # 0.8.1: a run started --from counts the earlier run's too
    files = [*((rd.parent / src / "evidence").glob("*-*.json") if src else []), *(rd / "evidence").glob("*-*.json")]
    for f in sorted(files, key=lambda p: p.stat().st_mtime):
        h = (read_json(f, {}) or {}).get("head")
        if h and h != head and is_ancestor(h, head, wt):
            best = h
    return best


# ---------------------------------------------------------------- ficent code (0.4.6)
# Lean code, checked by the helper instead of only asked for in a prompt. All mechanical, standard library only.
DIFF_BUDGET = {"tiny": 60, "medium": 400, "large": 1500}  # PLACEHOLDERS: code lines added+removed per task; over = a flag
REPORT_MAX_LINES = 40  # Work's facts report (ficent cap), counting fact lines only (blank lines and prose don't count)
FACT_LINE = re.compile(r"^\s*(-\s|(commit|files changed|commands run|not done|skills read|evidence \S+|side effects|"
                       r"issue|ficent)\s*:)", re.I)
REPORT_PROBLEM = ("Work's report", "Work's facts report", "no Work report")
NOT_A_DEP = {"name", "version", "description", "main", "module", "types", "license", "private", "node", "npm",
             "python", "requires-python", "rust-version", "edition", "go", "type", "packagemanager"}


HANDOFF_FORMATS = ("auto", "english", "yaml", "json")  # role-to-role reports; Lead always talks to the user in English
HANDOFF_EXAMPLE = {
    "english": "commit: <sha> / files changed: a.py, b.py / not done: none (one `key: value` per line)",
    "yaml": "commit: <sha> / files_changed: [then one `- a.py` line per file] / not_done: none",
    "json": '{"commit": "<sha>", "files_changed": ["a.py"], "commands_run": ["pytest -> exit 0"], "not_done": "none"}',
}
REPORT_KEYS = {"commit", "files changed", "commands run", "not done", "skills read", "side effects", "issue", "issues",
               "ficent", "evidence"}
_REPORT_KEY = re.compile(r"^([A-Za-z][\w -]{0,40}?)\s*:\s*(.*)$")


# 0.9.0: a fact line written as a list item, in bold or as a heading (`- commit: ...`, `**commit:** ...`,
# `## files changed: ...`, `commit abc1234`) still reads as that fact. Only these keys: a "- ..." line under
# `commands run:` is a command and stays as written.
_FACT_KEYS = ("commit", "also", "files changed", "not done", "side effects", "skills read")
_DECORATED = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+)?(?:\*\*|__)?\s*(" + "|".join(_FACT_KEYS) +
                        r")\s*(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*?)\s*$", re.I)
_BARE_COMMIT = re.compile(r"^\s*(?:[-*+]\s+|#{1,6}\s+)?(?:\*\*|__)?(commit|also)(?:\*\*|__)?\s+`?([0-9a-f]{7,40})`?\s*$", re.I)


def _undecorate(ln: str) -> str:
    if not ln.strip() or re.match(r"^(%s)\s*:" % "|".join(_FACT_KEYS), ln, flags=re.I):
        return ln
    m = _DECORATED.match(ln) or _BARE_COMMIT.match(ln)
    if not m:
        return ln
    return f"{m.group(1).lower()}: {m.group(2).strip()}"


def _report_key(k: str) -> str:
    """files_changed, Files-Changed and "files changed" are one key. Only the first separator after "evidence" is
    loosened, so an evidence key like ui_shot keeps its own name."""
    k = k.strip().strip('"\'')
    m = re.match(r"(?i)evidence[\s_-]+(\S.*)$", k)
    if m:
        return "evidence " + m.group(1).strip()
    return re.sub(r"[\s_-]+", " ", k).lower()


def _report_value(v) -> str:
    if isinstance(v, list):
        return ", ".join(str(x).strip() for x in v) if v else "none"
    if isinstance(v, bool) or v is None:
        return {True: "done", False: "not-done", None: "none"}[v]
    return str(v).strip().strip('"\'').strip()


def canonical_report(text: str) -> str:
    """Work's report in any handoff format (English `key: value`, YAML, JSON, fenced or not) as the canonical
    `key: value` lines every check reads. Tolerant on purpose: a model's format slip is not a failed try.
    Anything it can't place stays as it was, so a BLOCKED report or prose still reads the same."""
    body = text.strip()
    fence = re.match(r"^```[\w-]*\s*\n(.*?)\n```\s*$", body, flags=re.S)
    if fence:
        body = fence.group(1).strip()
    data = None
    if body.startswith("{"):
        try:
            data = json.loads(body)
        except ValueError:
            data = None
    out: list[str] = []
    if isinstance(data, dict):
        for k, v in data.items():
            key = _report_key(str(k))
            if key not in REPORT_KEYS and not key.startswith("evidence "):
                key = str(k)
            if key == "evidence" and isinstance(v, dict):
                out += [f"evidence {ek}: {_report_value(ev)}" for ek, ev in v.items()]
            elif key in ("commands run", "issue", "issues", "ficent") and isinstance(v, list):
                if key == "commands run":
                    out.append("commands run:")
                    out += [f"- {_report_value(x)}" for x in v]
                else:
                    out += [f"{'issue' if key == 'issues' else key}: {_report_value(x)}" for x in v]
            else:
                out.append(f"{key}: {_report_value(v)}")
        return "\n".join(out) + "\n"
    lines, in_cmds = [], False
    for x in body.splitlines():
        if in_cmds and (x[:1] in (" ", "\t", "-", "*") and x.strip()):
            lines.append(x)  # a command under `commands run:` stays as written
            continue
        x = _undecorate(x)
        in_cmds = bool(re.match(r"^commands[ _-]run\s*:\s*$", x.strip(), flags=re.I))
        lines.append(x)
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = _REPORT_KEY.match(ln) if ln[:1].strip() else None
        if not m or ln.lstrip().startswith("-"):
            out.append(ln)
            i += 1
            continue
        key, val = _report_key(m.group(1)), m.group(2).strip()
        if key not in REPORT_KEYS and not key.startswith("evidence "):  # BLOCKED: ..., prose: left as written
            out.append(ln)
            i += 1
            continue
        if val.startswith("[") and val.endswith("]"):  # YAML flow list: [a.py, b.py]
            val = ", ".join(x.strip().strip('"\'') for x in val[1:-1].split(",") if x.strip()) or "none"
        j, items, pairs = i + 1, [], []
        if not val:  # a YAML block: indented "- item" lines, or indented "name: path" pairs under evidence
            while j < len(lines) and lines[j][:1] in (" ", "\t", "-") and lines[j].strip():
                sub = lines[j].strip()
                if sub.startswith("- "):
                    items.append(sub[2:].strip())
                elif key == "evidence" and _REPORT_KEY.match(sub):
                    pm = _REPORT_KEY.match(sub)
                    pairs.append(f"evidence {pm.group(1).strip()}: {_report_value(pm.group(2))}")
                else:
                    break
                j += 1
        if pairs:
            out += pairs
        elif key == "commands run":
            out.append("commands run:")
            out += [f"- {x}" for x in items]
        elif key in ("issue", "issues", "ficent") and items:
            out += [f"{'issue' if key == 'issues' else key}: {x}" for x in items]
        else:
            out.append(f"{key}: {_report_value(val) if val else (', '.join(items) if items else '')}".rstrip())
        i = j if (items or pairs) else i + 1
    return "\n".join(out) + "\n"


def report_format(meta: dict) -> str:
    """The packet line naming Work's report format. Auto names none: Work writes the format its role file shows."""
    fmt = meta.get("handoff_format") or "auto"
    return f"report format: {fmt}, e.g. {HANDOFF_EXAMPLE[fmt]}; " if fmt in HANDOFF_EXAMPLE else ""


def read_work_report(f: Path) -> str:
    return canonical_report(f.read_text(encoding="utf-8", errors="replace"))


def counted_fail(rd: Path, f: Path) -> bool:
    """A FAIL that counts toward the 3 tries (D5). One whose checks all passed and whose only evidence problems were
    Work's report format doesn't count: fixing a typo in the report must not cost correct code a try."""
    v = read_json(f, {}) or {}
    if v.get("verdict") != "FAIL":
        return False
    ev = read_json(rd / str(v.get("evidence", "")), {}) or {}
    probs = ev.get("problems") or []
    checks_ok = C.own_checks_pass(rd, ev, v.get("task"))  # 0.8.2: its own checks; unbuilt tasks' checks fail anyway
    # 0.8.2: nor one over a cause only the user can settle (an undeclared dependency, an edited touch list)
    return not (checks_ok and probs and all(re.sub(r"^T\d+: ", "", str(x)).startswith(REPORT_PROBLEM)
                                            or refusal_owner(f"evidence: {x}") == "user" for x in probs))


def counted_fails(rd: Path, task: str) -> int:
    floor = C.refreeze_floor(rd)  # 0.8.2: a plan the user changed mid-run starts its tries afresh
    heads = set()  # 0.8.2: the same commit judged again (a fresh Test after the user's answer) is one try, not two;
    for f in (rd / "verdict").glob(f"{task}-*.json"):  # Work's "my code is fine" with no commit counts in task_tries
        if f.stat().st_mtime > floor and counted_fail(rd, f):
            v = read_json(f, {}) or {}
            heads.add((read_json(rd / str(v.get("evidence", "")), {}) or {}).get("head") or f.name)
    return len(heads)


def kept_names(rd: Path) -> set[str]:
    """`ficent: keep <name>` lines in Work's reports: names Work says are used in ways the check can't see."""
    out = set()
    for f in (rd / "work").glob("*.md"):
        for m in re.finditer(r"^ficent:\s*keep\s+([A-Za-z_][\w.]*)", read_work_report(f), re.M):
            out.add(m.group(1).split(".")[-1])
    return out


def task_start(rd: Path, wt: Path, task: str, head: str) -> str:
    """Where this task's work began: the newest commit another task passed on that's still in the history,
    else the run's base. Retries of the same task are inside this range, so a test added on try 1 still counts."""
    base = run_meta(rd).get("base", "")
    best, best_n = base, -1
    for t, f in latest_verdicts(rd).items():
        if t in (task, RUN_TASK):
            continue
        v = read_json(f, {}) or {}
        if v.get("verdict") != "PASS":
            continue
        h = (read_json(rd / str(v.get("evidence", "")), {}) or {}).get("head")
        if h and h != head and is_ancestor(h, head, wt):
            # 0.9.0 (gap_walk 9004): another task judged again on a newer tree, one that already holds this task's
            # own commits, isn't where this task began: its code would count as "before the change"
            subjects = _git(["log", "--format=%s", f"{base}..{h}"], cwd=wt, check=False) if base else ""
            if any(re.match(rf"{re.escape(task)} try\b", x.strip()) for x in subjects.splitlines()):
                continue
            n = int(_git(["rev-list", "--count", h], cwd=wt, check=False) or 0)
            if n > best_n:
                best, best_n = h, n
    return best


def code_line_count(wt: Path, since: str) -> int:
    total = 0
    for ln in _git(["diff", "--numstat", since, "HEAD"], cwd=wt, check=False).splitlines():
        parts = ln.split("\t")
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and is_code_file(parts[2]):
            total += int(parts[0]) + int(parts[1])
    return total


STRAY_PROBLEM = "commits that no task's try claims and no Work report names"
REPORT_FILES: dict[str, list[str]] = {}  # the files each report was compared with, kept in the evidence


def report_problems(rd: Path, wt: Path, task: str, report: Path | None, meta: dict,
                    actual: set[str] | None) -> list[str]:
    """Work's report against the facts: a commit line, the files git says changed (`actual`; None skips that
    comparison), the skills it had to read, a skill's evidence files, and side effects. Never trust a self-report."""
    problems = []
    text = read_work_report(report) if report else ""
    if not report:
        problems.append(f"no Work report for {task} (work/{task}-<try>.md)")
    elif not re.search(r"^commit:\s*\S+", text, flags=re.M):
        problems.append(f"Work's report {report.name} has no `commit:` line")
    else:
        fm = re.search(r"^files changed:\s*(.*)$", text, flags=re.M | re.I)
        if actual is None:
            pass  # judged again with no new Work, or no commit to compare with
        elif not fm:
            problems.append(f"Work's report {report.name} has no `files changed:` line")
        else:
            said = set()
            for x in fm.group(1).split(","):
                x = x.strip().strip("`").strip().replace("\\", "/")
                if not x or x == "none":
                    continue
                parts = x.split()  # "a.py b.py" without commas: split, unless the whole name is a real file
                said.update([x] if x in actual or len(parts) == 1 or not all(q in actual for q in parts) else parts)
            if said != actual:
                problems.append("Work's report and git disagree on the files changed: report "
                                f"{sorted(said)[:6]}, git {sorted(actual)[:6]}")
    skipped, reg = overrides(meta), registry()
    work_skills = [s for s in run_skills(rd) if s not in skipped and "work" in reg.get(s, {}).get("roles", ["work"])]
    m = re.search(r"^skills read:\s*(.*)$", text, flags=re.M | re.I)
    read = {skill_ref(x) for x in (m.group(1).split(",") if m else []) if x.strip()}
    unread = [s for s in work_skills if s not in read]
    if unread:
        problems.append(f"Work's report doesn't confirm reading required skills: {', '.join(unread)}")
    for s in work_skills:
        for key in reg.get(s, {}).get("evidence_keys", []):
            km = re.search(rf"^evidence {re.escape(key)}:\s*(\S+)", text, flags=re.M)
            found = km and any((base_ / km.group(1)).resolve().exists() and is_inside((base_ / km.group(1)), base_)
                               for base_ in (wt, rd))
            if not found:
                problems.append(f"skill {s} needs evidence `{key}`: Work's report has no `evidence {key}: <path>` "
                                "to an existing file")
    if task in task_side_effects(rd) and not re.search(r"^side effects:\s*(done|not-done)\b", text, flags=re.M | re.I):
        problems.append(f"{task} has side effects ({task_side_effects(rd)[task]}): Work's report must say "
                        "`side effects: done` or `side effects: not-done`")
    return problems


REPORT_HASH = re.compile(r"^(?:commit|also):\s*`?([0-9a-f]{7,40})", re.M)


def reported_commits(rd: Path, task: str | None = None, latest_only: bool = False) -> set[str]:
    """The commits Work's reports name (`commit:` and `also:` lines), as given (7 to 40 hex digits)."""
    out: set[str] = set()
    for t in [task] if task else task_ids(rd):
        reps = C.work_reports(rd, t)
        for f in reps[-1:] if latest_only else reps:
            out |= set(REPORT_HASH.findall(read_work_report(f)))
    return out


def claimed_by(h: str, claimed: set[str]) -> bool:
    return any(h.startswith(c) or c.startswith(h) for c in claimed)


def try_files(wt: Path, base: str, task: str, n: str, named: set[str] | None = None) -> set[str] | None:
    """Files changed by the commits named "<task> try <n>", and by the commits its report names (0.8.1: a commit
    message in Work's own words is still Work's try); None when there is no such commit."""
    log = _git(["log", "--format=%H%x09%s", f"{base}..HEAD"], cwd=wt, check=False) if base else ""
    mine = [h for h, _, subj in (ln.partition("\t") for ln in log.splitlines())
            if re.match(rf"{re.escape(task)} try {re.escape(n)}\b", subj.strip()) or claimed_by(h, named or set())]
    if not mine:
        return None
    files: set[str] = set()
    for h in mine:
        files |= {f for f in _git(["show", "--name-only", "--format=", h], cwd=wt, check=False).splitlines() if f}
    return files


def unclaimed_commits(wt: Path, since: str, head: str, task: str, claimed: set[str] | None = None,
                      rd_ids: set[str] | None = None, heads: dict | None = None) -> list[str]:
    """Commits in since..head not named as another task's try ("T2 try 1: ...") and named in no Work report
    (`claimed`), as "<short hash> <subject>". With task "", any task's try counts as claimed."""
    log = _git(["log", "--format=%H%x09%s", f"{since}..{head}"], cwd=wt, check=False)
    out = []
    for ln in log.splitlines():
        h, _, subj = ln.partition("\t")
        if claimed_by(h, claimed or set()):
            continue
        full, h = h, h[:7]
        m = re.match(r"(T\d+) try\b", subj.strip())
        if m and rd_ids is not None and m.group(1) not in rd_ids:  # 0.8.1: a task the plan doesn't have
            out.append(f"{h} {subj.strip()[:60]} (no task {m.group(1)} in tasks.md)")
            continue
        if m and heads and heads.get(m.group(1)) and not is_ancestor(full, heads[m.group(1)], wt):
            out.append(f"{h} {subj.strip()[:60]} (made after {m.group(1)}'s report)")  # a try's name, reused late
            continue
        if not m or m.group(1) == task:
            out.append(f"{h} {subj.strip()[:60]}")
    return out


def judged_before(rd: Path, task: str, commit: str) -> bool:
    """Did an earlier evidence run of this task judge this commit (in this run, or the run it started from)?"""
    src = (run_meta(rd).get("from") or {}).get("run")
    folders = [rd / "evidence"] + ([rd.parent / src / "evidence"] if src else [])
    for f in (g for d in folders for g in d.glob(f"{task}-*.json")):
        h = str((read_json(f, {}) or {}).get("head") or "")
        if h and commit and (h.startswith(commit) or commit.startswith(h)):
            return True
    return False


def task_line_count(wt: Path, base: str, task: str) -> int | None:
    """Code lines this task's own commits changed (Work names them "<task> try <n>: ...", see commit_command).
    None when no commit carries the name, and the caller counts the range instead. 0.8.0: judging T2 again after
    T3 no longer counts T3's lines as T2's."""
    log = _git(["log", "--format=%H%x09%s", f"{base}..HEAD"], cwd=wt, check=False) if base else ""
    mine = [h for h, _, subj in (ln.partition("\t") for ln in log.splitlines())
            if re.match(rf"{re.escape(task)} try\b", subj.strip())]
    if not mine:
        return None
    total = 0
    for h in mine:
        for ln in _git(["show", "--numstat", "--format=", h], cwd=wt, check=False).splitlines():
            parts = ln.split("\t")
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and is_code_file(parts[2]):
                total += int(parts[0]) + int(parts[1])
    return total


def declared_deps(rd: Path) -> set[str]:
    f = rd / "deps.txt"
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    return {re.split(r"[\s,(=<>!~@\[;:]", ln.strip().strip("\"'"), 1)[0].lower() for ln in lines
            if ln.strip() and not ln.strip().startswith("#")}


def undeclared_deps(wt: Path, since: str, files: list[str], declared: set[str]) -> list[str]:
    """Package names a manifest diff adds that deps.txt doesn't declare. Lock files are skipped (they follow the
    manifest), and only lines that look like a dependency with a version count."""
    found = []
    for f in files:
        name = Path(f).name
        if name not in MANIFESTS or name.endswith((".lock", "-lock.json", "-lock.yaml", ".sum")) or "lock" in name:
            continue
        if name in ("package.json", "composer.json"):  # read as JSON: every new key in a dependency section counts
            def deps_of(rev: str) -> set[str]:
                try:
                    d = json.loads(_git(["show", f"{rev}:{f}"], cwd=wt, check=False) or "{}")
                except ValueError:
                    return set()
                return {k.lower() for sec in ("dependencies", "devDependencies", "peerDependencies",
                                              "optionalDependencies", "require", "require-dev")
                        for k in (d.get(sec) or {}) if isinstance(d.get(sec), dict)}
            for pkg in sorted(deps_of("HEAD") - deps_of(since)):
                if not ({pkg, pkg.rsplit("/", 1)[-1]} & declared):
                    found.append(f"{pkg} ({f})")
            continue
        diff = _git(["diff", "-U0", since, "HEAD", "--", f], cwd=wt, check=False)
        for ln in diff.splitlines():
            if not ln.startswith("+") or ln.startswith("+++"):
                continue
            t = ln[1:].strip().rstrip(",")
            if not t or t.startswith(("#", "//", "[", "{", "}")):
                continue
            m = (re.match(r"^([A-Za-z0-9_.\-]+)\s*(\[[^\]]*\])?\s*([<>=!~].*)?$", t) if name.endswith(".txt") else None) \
                or re.match(r'^"?([@A-Za-z0-9_./\-]+)"?\s*[:=]\s*["\']?[\^~>=<]*v?\d', t) \
                or re.match(r'^"([A-Za-z0-9_.\-]+)\s*(\[[^\]]*\])?\s*[<>=!~]', t) \
                or re.match(r"^(?:require\s+)?([a-z0-9.\-]+\.[a-z]+/\S+)\s+v\d", t)
            if not m:
                continue
            pkg = m.group(1).lower()
            norm = {pkg, pkg.replace("_", "-"), pkg.rsplit("/", 1)[-1]}
            if pkg in NOT_A_DEP or norm & declared:
                continue
            found.append(f"{pkg} ({f})")
    return found


GENERATED = re.compile(r"generated|do not edit", re.I)
PY_BUILTIN_DECOS = {"staticmethod", "classmethod", "property", "lru_cache", "cache", "wraps", "cached_property",
                    "abstractmethod", "overload", "override", "dataclass", "total_ordering"}


def _deco_name(d) -> str:
    import ast
    d = d.func if isinstance(d, ast.Call) else d
    return d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", "")


def dead_python_code(wt: Path, since: str, files: list[str], extra_texts: dict[str, str] | None = None,
                     keep: set[str] | None = None) -> tuple[list[str], list[str]]:
    """Functions, classes and imports a Python diff adds that nothing uses. Returns (dead, notes).
    A use is a real reference read with `ast` (a name or attribute load, or `from x import name`), outside the
    definition's own body; a mention in a comment or a string doesn't count. Imports count only in their own file.
    Config and entry-point files (toml, cfg, ini, json, yaml, sh) and the acceptance checks (`extra_texts`) count by
    word; documentation (.md, .txt, .rst) never counts, since naming a function there doesn't call it. Decorated
    functions are skipped only for framework decorators (they're often registered); dunders, re-exports in
    __init__.py, generated files and names Work kept with `ficent: keep <name>` are never flagged. In a test file only
    imports are checked (0.9.1): the test runner calls the rest by name or by class (TestAdd, setUp, a pytest hook).
    A method on a class with a base class may be called by that base (do_GET), so it's a note, never a refusal."""
    import ast
    dead, notes, inherited = [], [], []
    keep = keep or set()
    tracked = [f for f in _git(["ls-files"], cwd=wt, check=False).splitlines() if f]
    py_trees, words = {}, dict(extra_texts or {})
    for f in tracked:
        pth = wt / f
        try:
            if not pth.is_file() or pth.stat().st_size >= 1_000_000:
                continue
            text = pth.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if f.endswith(".py"):
            try:
                py_trees[f] = (ast.parse(text), text)
            except SyntaxError:
                if f in files:
                    notes.append(f"dead-code check couldn't parse {f} (syntax error), so it wasn't checked")
        elif Path(f).suffix.lower() in (".toml", ".cfg", ".ini", ".json", ".yaml", ".yml", ".sh", ".in"):
            words[f] = text  # entry points and config can name a function; prose (.md, .txt, .rst) never uses one
    for name, text in (extra_texts or {}).items():
        if name.endswith(".py"):
            try:
                py_trees["accept:" + name] = (ast.parse(text), text)
            except SyntaxError:
                pass

    def loads(node) -> list[str]:
        out = []
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                out.append(n.id)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                out.append(n.attr)
            elif isinstance(n, ast.ImportFrom):
                out += [a.name for a in n.names]
        return out

    all_loads = {f: loads(t) for f, (t, _) in py_trees.items()}

    def defs(tree, path: str) -> dict:
        out = {}
        test = is_test_file(path) or Path(path).name in ("test.py", "tests.py")  # tests.py: Django's name for them
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if test or node.name.startswith("__"):
                    continue
                if any(_deco_name(d) not in PY_BUILTIN_DECOS for d in node.decorator_list):
                    continue  # @app.route, @pytest.fixture, @click.command...: registered, not called by name
                out.setdefault(node.name, ("def", node))
            elif isinstance(node, (ast.Import, ast.ImportFrom)) and not path.endswith("__init__.py"):
                for a in node.names:
                    if a.name != "*":
                        out.setdefault(a.asname or a.name.split(".")[0], ("import", node))
        return out

    for f in files:
        if not f.endswith(".py"):
            if is_code_file(f) and not is_js_file(f):
                notes.append(f"dead-code check covers Python, JavaScript and TypeScript; not checked: {f}")
            continue
        if f not in py_trees:
            continue
        tree, text = py_trees[f]
        if GENERATED.search("\n".join(text.splitlines()[:5])) or f.endswith(("_pb2.py", "_pb2_grpc.py")):
            continue
        old_src = _git(["show", f"{since}:{f}"], cwd=wt, check=False) if since else ""
        try:
            old = defs(ast.parse(old_src), f) if old_src else {}
        except SyntaxError:
            old = {}
        based = {id(m) for c in ast.walk(tree) if isinstance(c, ast.ClassDef)
                 and any(getattr(b, "id", "") != "object" for b in c.bases) for m in c.body}
        for name, (kind, node) in defs(tree, f).items():
            if name in old or name in keep:
                continue
            if kind == "import":
                uses = all_loads[f].count(name)
            else:
                inside = loads(node)
                uses = sum(ls.count(name) for g, ls in all_loads.items()) - inside.count(name)
                if uses <= 0:
                    word = re.compile(rf"\b{re.escape(name)}\b")
                    uses = sum(len(word.findall(t)) for t in words.values())
            if uses <= 0:
                method = id(node) in based and not isinstance(node, ast.ClassDef)
                (inherited if method else dead).append(f"{f}:{node.lineno} {name}")
    if inherited:  # first: only the first few notes are shown
        notes.insert(0, "methods nothing here calls, on a class with a base class (fine if the base or its framework "
                        "calls them): " + ", ".join(inherited[:6]))
    return dead, notes


# ---------------------------------------------------------------- ficent code for JavaScript and TypeScript (0.6.0)
# The helper is standard library only, so there is no real parser. The rule is the other way round from Python:
# a name blocks a PASS only where it can't be used at all (module scope, not exported, written once in its whole
# file, comments and strings included, no eval). Everything less certain is a flag the user sees, never a block.
JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
JS_SKIP_DIRS = {"node_modules", "dist", "build", "out", "coverage", "vendor", ".next", ".nuxt", ".svelte-kit"}
JS_ID = r"[A-Za-z_$][\w$]*"
JS_FUNC = re.compile(rf"^[ \t]*(export[ \t]+(?:default[ \t]+)?)?(?:async[ \t]+)?function\b[ \t]*\*?[ \t]*({JS_ID})"
                     r"\s*[<(]", re.M)
JS_CLASS = re.compile(rf"^[ \t]*(export[ \t]+(?:default[ \t]+)?)?(?:abstract[ \t]+)?class[ \t]+({JS_ID})", re.M)
JS_VARFN = re.compile(rf"^[ \t]*(export[ \t]+)?(?:const|let|var)[ \t]+({JS_ID})[ \t]*(?::[^=\n]+)?=[ \t]*"
                      rf"(?:async[ \t]+)?(?:function\b|\([^)\n]*\)[ \t]*(?::[^=\n]+)?=>|{JS_ID}[ \t]*=>)", re.M)
JS_REQUIRE = re.compile(rf"^[ \t]*(?:const|let|var)[ \t]+({JS_ID}|\{{[^}}]*\}})[ \t]*=[ \t]*require\(", re.M)
JS_IMPORT = re.compile(r"^[ \t]*import[ \t]+(?:type[ \t]+)?([^;'\"`]*?)[ \t]*from[ \t]*['\"]", re.M)
JS_MODULE = re.compile(r"^[ \t]*(import\b[^(]|export\b)|\brequire\(|\bmodule\.exports\b|^[ \t]*exports\.", re.M)
JS_SPECIFIER = re.compile(r"""(\bfrom\s*|\brequire\(\s*|\bimport\(\s*|^[ \t]*import\s+)(['"])[^'"\n]*\2""", re.M)
JS_DYNAMIC = re.compile(r"\beval\(|\bnew[ \t]+Function\b|\bwith[ \t]*\(")
JS_PRAGMA = {"React", "h", "Fragment", "jsx"}  # used by JSX itself, without being written by name
JS_ENTRY_NAMES = {"getServerSideProps", "getStaticProps", "getStaticPaths", "generateMetadata",
                  "generateStaticParams", "metadata", "loader", "action", "meta", "links", "headers", "handler",
                  "middleware", "config", "revalidate", "dynamic", "runtime", "GET", "POST", "PUT", "PATCH",
                  "DELETE", "HEAD", "OPTIONS", "load", "prerender", "setup", "default"}
JS_ENTRY_PATH = re.compile(r"(^|/)(pages|app|routes|api)/|(^|/)index\.[cm]?[jt]sx?$|\.config\.[cm]?[jt]s$|"
                           r"(^|/)(main|server|cli|bin)\.[cm]?[jt]sx?$|\.stories\.[cm]?[jt]sx?$")
JS_DECLARE = re.compile(r"\bdeclare\s+(?:module|global|namespace)\b[^{;]*\{")


def is_js_file(rel: str) -> bool:
    return rel.lower().endswith(JS_EXT) and not rel.lower().endswith((".d.ts", ".d.mts", ".d.cts", ".min.js"))


def _js_count(name: str, text: str) -> int:
    return len(re.findall(rf"(?<![\w$]){re.escape(name)}(?![\w$])", text))


def js_strip(src: str) -> tuple[str, bool]:
    """The code with comments, strings and template text blanked (newlines kept), and whether it's trustworthy:
    False when the scan ends inside a string or comment (JSX text with an apostrophe does that). Only flags use it."""
    out, i, n = list(src), 0, len(src)
    stack: list[int] = []  # brace depth of each ${...} we're inside
    depth, state, prev = 0, "code", ""

    def blank(a: int, b: int) -> None:
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "
    while i < n:
        c = src[i]
        if state == "code":
            if src.startswith("//", i):
                j = src.find("\n", i)
                j = n if j < 0 else j
                blank(i, j)
                i = j
                continue
            if src.startswith("/*", i):
                j = src.find("*/", i + 2)
                if j < 0:
                    blank(i, n)
                    return "".join(out), False
                blank(i, j + 2)
                i = j + 2
                continue
            if c in "'\"":
                j = i + 1
                while j < n and src[j] != c and src[j] != "\n":
                    j += 2 if src[j] == "\\" else 1
                if j >= n or src[j] != c:
                    return "".join(out), False
                blank(i + 1, j)
                i, prev = j + 1, "a"
                continue
            if c == "`":
                state, i = "tpl", i + 1
                continue
            if c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^"):  # a regex literal
                j = i + 1
                cls = False
                while j < n and src[j] != "\n" and (cls or src[j] != "/"):
                    cls = (cls and src[j] != "]") or (not cls and src[j] == "[")
                    j += 2 if src[j] == "\\" else 1
                if j < n and src[j] == "/":
                    blank(i + 1, j)
                    i, prev = j + 1, "a"
                    continue
            if c == "{":
                depth += 1
            elif c == "}":
                if stack and depth == stack[-1]:
                    stack.pop()
                    state, i = "tpl", i + 1
                    continue
                depth -= 1
            if not c.isspace():
                prev = c if c in "(,=:[!&|?{};+-*%<>~^" else "a"
            i += 1
        else:  # template text
            if c == "\\":
                blank(i, min(i + 2, n))
                i += 2
            elif c == "`":
                state, i, prev = "code", i + 1, "a"
            elif src.startswith("${", i):
                stack.append(depth)
                state, i, prev = "code", i + 2, "{"
            else:
                blank(i, i + 1)
                i += 1
    return "".join(out), state == "code" and not stack


def js_definitions(src: str) -> list[tuple[str, int, str, bool]]:
    """(name, line, kind, written with `export`) for each function, class, function-valued variable and import
    binding in a JS/TS file. TypeScript `declare` lines and decorated classes are left out (registered, not called)."""
    found: list[tuple[str, int, str, bool]] = []
    lines = src.splitlines()
    ambient = []  # `declare module/global/namespace { ... }`: type declarations, nothing there runs
    for m in JS_DECLARE.finditer(src):
        depth, j = 0, m.end() - 1
        while j < len(src):
            depth += {"{": 1, "}": -1}.get(src[j], 0)
            if depth == 0:
                break
            j += 1
        ambient.append((m.start(), j))

    def line_of(pos: int) -> int:
        return src.count("\n", 0, pos) + 1

    def decorated(ln: int) -> bool:
        k = ln - 2
        while k >= 0 and not lines[k].strip():
            k -= 1
        return k >= 0 and lines[k].lstrip().startswith("@") or "@" in lines[ln - 1].split("class")[0]
    for rx, kind in ((JS_FUNC, "function"), (JS_CLASS, "class"), (JS_VARFN, "function")):
        for m in rx.finditer(src):
            ln = line_of(m.start())
            if lines[ln - 1].lstrip().startswith("declare") or (kind == "class" and decorated(ln)) or \
                    any(a <= m.start() <= b for a, b in ambient):
                continue
            found.append((m.group(2), ln, kind, bool(m.group(1))))
    for m in JS_REQUIRE.finditer(src):
        names = m.group(1)
        for nm in (re.findall(rf"(?:\b{JS_ID}\s*:\s*)?({JS_ID})", names.strip("{}")) if names.startswith("{")
                   else [names]):
            found.append((nm, line_of(m.start()), "import", False))
    for m in JS_IMPORT.finditer(src):
        clause, ln = m.group(1).strip(), line_of(m.start())
        brace = re.search(r"\{([^}]*)\}", clause, re.S)
        rest = clause[:brace.start()] + clause[brace.end():] if brace else clause
        for part in (brace.group(1).split(",") if brace else []):
            part = re.sub(r"^\s*type\s+", "", part.strip())
            if part:
                found.append((re.split(r"\s+as\s+", part)[-1].strip(), ln, "import", False))
        star = re.search(rf"\*\s*as\s+({JS_ID})", rest)
        if star:
            found.append((star.group(1), ln, "import", False))
        default = re.match(rf"\s*({JS_ID})\s*(,|$)", rest)
        if default and default.group(1) != "type":
            found.append((default.group(1), ln, "import", False))
    return [f for f in found if re.fullmatch(JS_ID, f[0])]


def js_entries(texts: dict[str, str]) -> set[str]:
    """Files a package.json names as its entry points (main, module, browser, bin, exports): their exports are
    the package's API, so an export nothing in the project uses isn't flagged there."""
    out: set[str] = set()

    def walk(v, base: str) -> None:
        if isinstance(v, str) and is_js_file(v):
            out.add(str(Path(base, v)).replace("\\", "/").lstrip("./") if base else v.lstrip("./"))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x, base)
        elif isinstance(v, list):
            for x in v:
                walk(x, base)
    for f, t in texts.items():
        if Path(f).name == "package.json":
            try:
                d = json.loads(t)
            except ValueError:
                continue
            for k in ("main", "module", "browser", "bin", "exports"):
                walk(d.get(k) if isinstance(d, dict) else None, str(Path(f).parent) if "/" in f else "")
    return out


def _js_exported(name: str, src: str) -> bool:
    return bool(re.search(rf"\bexport\s+default\s+{re.escape(name)}\b|\bmodule\.exports\b|\bexports\.{re.escape(name)}\b|"
                          rf"\bexport\s*\{{[^}}]*(?<![\w$]){re.escape(name)}(?![\w$])", src))


def dead_js_code(wt: Path, since: str, files: list[str], texts: dict[str, str],
                 keep: set[str] | None = None) -> tuple[list[str], list[str]]:
    """Functions, classes and imports a JS/TS diff adds that nothing can use (dead: blocks a PASS) and ones that
    look unused but might be reached in a way plain text can't show (flags). `texts` holds the project's other
    files and the acceptance checks. Only names new in this diff are looked at."""
    dead, flags = [], []
    keep = keep or set()
    entries = js_entries(texts)
    for f in files:
        if not is_js_file(f) or set(Path(f).parts) & JS_SKIP_DIRS:
            continue
        pth = wt / f
        try:
            src = pth.read_text(encoding="utf-8", errors="ignore") if pth.is_file() else ""
        except OSError:
            continue
        if not src or GENERATED.search("\n".join(src.splitlines()[:5])):
            continue
        old = _git(["show", f"{since}:{f}"], cwd=wt, check=False) if since else ""
        module = bool(JS_MODULE.search(src))
        src = JS_SPECIFIER.sub(lambda m: m.group(1) + "''", src)  # `import fs from 'fs'`: the path isn't a use
        dynamic = bool(JS_DYNAMIC.search(src))
        test = is_test_file(f)
        stripped, clean = js_strip(src)
        elsewhere = {g: t for g, t in texts.items() if g != f}
        seen = set()
        # Definitions are read from the stripped code, so a `function x()` inside a template string isn't one.
        # When the scan isn't trustworthy (JSX text with an apostrophe), they're read from the raw text and only
        # flagged: nothing in that file can block.
        for name, ln, kind, export_kw in js_definitions(stripped if clean else src):
            if name in seen or name in keep or (old and _js_count(name, old)):
                continue
            seen.add(name)
            here = _js_count(name, src)
            where = f"{f}:{ln} {name}"
            if export_kw or _js_exported(name, src):
                if kind == "import" or here > 1 or name in JS_ENTRY_NAMES or JS_ENTRY_PATH.search(f) or \
                        f in entries or \
                        re.search(rf"export\s+default\s+(?:async\s+)?(?:function|class)\s*\*?\s*{re.escape(name)}\b", src):
                    continue
                if not any(_js_count(name, t) for t in elsewhere.values()):
                    flags.append(f"exported but nothing in the project uses it (fine for a public API): {where}")
                continue
            if here == 1:
                if kind == "import" and name in JS_PRAGMA:
                    flags.append(f"imported, maybe for JSX only: {where}")
                elif module and not dynamic and not test and clean:
                    dead.append(where + (" (an import: drop the name, and keep a bare import or require if it's "
                                         "there for a side effect)" if kind == "import" else ""))
                else:
                    why = ("test file" if test else "eval in the file" if dynamic else
                           "not a module, so it may be global" if not module else "the file couldn't be read cleanly")
                    flags.append(f"never used in its file ({why}): {where}")
            elif clean and _js_count(name, stripped) == 1:
                flags.append(f"named only in a comment or string (dynamic use?): {where}")
    return dead, flags


def _js_bodies(src: str) -> list[tuple[str, int, str]]:
    """(name, line, whitespace-free body) of each function declaration, found on the stripped code so braces in
    strings don't count, and cut from the real text so two bodies that differ only in a string stay different."""
    stripped, clean = js_strip(src)
    if not clean:
        return []
    out = []
    for m in JS_FUNC.finditer(stripped):
        open_at = stripped.find("{", m.end())
        if open_at < 0:
            continue
        depth, j = 0, open_at
        while j < len(stripped):
            depth += {"{": 1, "}": -1}.get(stripped[j], 0)
            if depth == 0:
                break
            j += 1
        body = src[open_at + 1:j]
        if body.count("\n") >= 3:
            out.append((m.group(2), src.count("\n", 0, m.start()) + 1, re.sub(r"\s+", "", body)))
    return out


def copied_code(wt: Path, since: str, files: list[str], texts: dict[str, str]) -> list[str]:
    """Flags for a function a diff adds whose body is already a function elsewhere in the project (write-less step
    2: reuse what's there). Python compares the parsed body (docstring aside); JS/TS the text without whitespace.
    Bodies under 3 lines are left out. A flag, never a block: a copy can be on purpose."""
    import ast
    flags = []

    def py_bodies(text: str):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return []
        out = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body[1:] if (node.body and isinstance(node.body[0], ast.Expr) and
                                         isinstance(getattr(node.body[0], "value", None), ast.Constant)) else node.body
                if body and (body[-1].end_lineno or 0) - body[0].lineno >= 2:
                    out.append((node.name, node.lineno, ast.dump(ast.Module(body=body, type_ignores=[]))))
        return out
    index: dict[str, list[str]] = {}
    for g, t in texts.items():
        if g.startswith("accept:"):
            continue
        for name, ln, key in (py_bodies(t) if g.endswith(".py") else _js_bodies(t) if is_js_file(g) else []):
            index.setdefault(key, []).append(f"{g}:{ln} {name}")
    for f in files:
        if f not in texts or is_test_file(f) or not (f.endswith(".py") or is_js_file(f)):
            continue
        old = _git(["show", f"{since}:{f}"], cwd=wt, check=False) if since else ""
        for name, ln, key in (py_bodies(texts[f]) if f.endswith(".py") else _js_bodies(texts[f])):
            if old and re.search(rf"\b{re.escape(name)}\b", old):
                continue
            twins = [x for x in index.get(key, []) if x != f"{f}:{ln} {name}"]
            if twins:
                flags.append(f"{f}:{ln} {name} repeats the body of {twins[0]}: reuse it unless the copy is on purpose")
    return flags


def project_texts(wt: Path) -> dict[str, str]:
    """Every tracked file under 1 MB that code or config could name a function in (prose left out)."""
    out = {}
    for f in _git(["ls-files"], cwd=wt, check=False).splitlines():
        if not f or Path(f).suffix.lower() in (".md", ".txt", ".rst") or set(Path(f).parts) & JS_SKIP_DIRS:
            continue
        pth = wt / f
        try:
            if pth.is_file() and pth.stat().st_size < 1_000_000:
                out[f] = pth.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
    return out


WORK_TESTS: dict = {}  # what red_first_work_tests did this call; evidence_run records it, so a run shows it happened


def pytest_command(wt: Path) -> list[str] | None:
    """pytest for the project: this Python's, else the `pytest` on PATH (on Windows it often belongs to another
    Python than the one the launcher found)."""
    if subprocess.run([sys.executable, "-m", "pytest", "--version"], cwd=str(wt), capture_output=True).returncode == 0:
        return [sys.executable, "-m", "pytest"]
    exe = shutil.which("pytest")
    if exe and subprocess.run([exe, "--version"], cwd=str(wt), capture_output=True).returncode == 0:
        return [exe]
    return None


def red_first_work_tests(rd: Path, wt: Path, since: str, tests: list[str]) -> tuple[list[str], list[str]]:
    """Work's new or changed Python tests must fail on the code before the task and pass on Work's commit: the same
    red-first rule as the locked checks, so an empty test can't count. Needs pytest in the project; else a flag.
    What happened is kept in WORK_TESTS for the evidence: files, exit codes, counts, or why it was skipped."""
    WORK_TESTS.clear()
    WORK_TESTS.update({"files": tests, "since": since})
    py = [t for t in tests if t.endswith(".py")]
    js = [t for t in tests if t.lower().endswith(JS_TEST_EXT)]
    if not py and js:
        return red_first_js(rd, wt, since, js)
    if not py:
        WORK_TESTS["skipped"] = "not Python or JavaScript"
        return [], ["Work's tests aren't Python or JavaScript, so they weren't run on the old code: " + ", ".join(tests[:3])]
    cmd = pytest_command(wt)
    if not cmd:
        WORK_TESTS["skipped"] = "pytest not installed"
        return [], ["pytest isn't installed for the helper's Python or on PATH, so Work's tests weren't run on the "
                    "old code (pip install pytest)"]
    timeout = float(load_checks(rd).get("timeout", 300))
    env = {**check_env(), "CUPID_NESTED": "1", "PYTHONDONTWRITEBYTECODE": "1",  # the same allowlist as checks
           "PYTHONPYCACHEPREFIX": str(C.fresh_pycache())}

    def pytest(cwd: Path, key: str) -> int | str:
        try:
            r = subprocess.run([*cmd, "-q", "-p", "no:cacheprovider", *py], cwd=str(cwd), env=env,
                               capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            WORK_TESTS[key] = {"exit": "timeout"}
            return "timeout"
        text = r.stdout.decode("utf-8", errors="replace")
        summary = next((ln.strip(" =") for ln in reversed(text.splitlines()) if re.search(r"\d+ (passed|failed|error)", ln)), "")
        WORK_TESTS[key] = {"exit": r.returncode, "summary": summary[:200]}
        return r.returncode
    problems = []
    now_code = pytest(wt, "on_work_commit")
    if now_code != 0:
        problems.append(f"Work's tests fail on Work's own commit ({', '.join(py[:3])}, pytest exit {now_code})")
    # The old code in a fresh checkout of `since`. A checkout that didn't happen must never count as "red": the
    # tests would fail for the wrong reason (nothing to import), so it's a stop, not a pass (fails closed).
    tmp = rd / f".testbase-{os.getpid()}"
    _git(["worktree", "remove", "--force", str(tmp)], cwd=wt, check=False)
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)  # the helper's own leftover from a killed run, never project files
    _git(["worktree", "prune"], cwd=wt, check=False)
    added = subprocess.run(["git", "worktree", "add", "--detach", str(tmp), since], cwd=str(wt),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    at = _git(["rev-parse", "HEAD"], cwd=tmp, check=False) if tmp.is_dir() else ""
    want = _git(["rev-parse", since], cwd=wt, check=False)
    try:
        if added.returncode != 0 or not at or at != want:
            WORK_TESTS["red_first"] = "blocked"
            WORK_TESTS["baseline_error"] = (added.stderr.strip() or f"checkout is at {at[:8] or 'nothing'}, not "
                                            f"{want[:8]}")[:300]
            return [f"BLOCKED: the helper couldn't check out the code from before the task ({since[:8]}) to run "
                    "Work's tests on it, so red-first wasn't proven (not Work's fault; run `cupid verdict run` again, "
                    "or tell the user if it repeats)"], []
        # Work's test files, plus every changed test-support file (conftest.py, fixtures, helpers under tests/),
        # so the old code is tested the way Work's commit was.
        support = [f for f in changed_files(wt, since) if (wt / f).is_file() and
                   (f in py or Path(f).name == "conftest.py" or is_test_file(f))]
        WORK_TESTS["overlaid"] = sorted(set(support))
        for t in sorted(set(support)):
            (tmp / t).parent.mkdir(parents=True, exist_ok=True)
            (tmp / t).write_bytes((wt / t).read_bytes())
        before = pytest(tmp, "on_old_code")
    finally:
        _git(["worktree", "remove", "--force", str(tmp)], cwd=wt, check=False)
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    # pytest exits 1 when tests fail and 2 when collection fails (a test that imports what the change adds); 3-5 are
    # pytest's own trouble or no tests found, which prove nothing about the change.
    red = before in (1, 2)
    if not red:
        problems.append(f"Work's tests ({', '.join(py[:3])}) also pass on the code before the change, so they don't "
                        "test it: write a test that fails without the change" if before == 0 else
                        f"Work's tests couldn't run on the code before the change (pytest exit {before}), so red-first "
                        "wasn't proven: make them runnable on their own")
    WORK_TESTS["red_first"] = "ok" if red and now_code == 0 else "failed"
    return problems, ([f"Work's JavaScript tests weren't run on the old code, only its Python ones: {', '.join(js[:3])}"]
                      if js else [])


# ---------------------------------------------------------------- red-first for Work's JavaScript tests (0.4.20)
JS_TEST_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
# A module the run couldn't find. A bare name ("left-pad") is a package that isn't installed here: the environment,
# not the change, so never "red". A relative or absolute path is a project file the old code doesn't have yet: red,
# like pytest's collection error.
JS_MISSING = re.compile(r"Cannot find (?:module|package) ['\"]([^'\"]+)['\"]|Failed to (?:load url|resolve import) "
                        r"['\"]?([^\s'\"]+)")
JS_NO_TESTS = re.compile(r"No tests found|No test files found|# tests 0\b|0 passing", re.I)


def js_test_command(wt: Path, files: list[str]) -> tuple[list[str] | None, str]:
    """The project's own JS test runner, never installed by Cupid: vitest, jest or mocha from the worktree's
    node_modules when package.json names it, else Node's built-in `node --test` for plain JavaScript.
    (None, why) when there's nothing to run them with."""
    pkg = read_json(wt / "package.json", {}) or {}
    pkg = pkg if isinstance(pkg, dict) else {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    script = str((pkg.get("scripts") or {}).get("test", ""))
    bindir = wt / "node_modules" / ".bin"
    for name, args in (("vitest", ["run"]), ("jest", []), ("mocha", [])):
        if name in deps or re.search(rf"\b{name}\b", script):
            exe = next((str(bindir / n) for n in (name, name + ".cmd") if (bindir / n).is_file()), None)
            if not exe:
                return None, f"{name} isn't installed in the worktree (no node_modules/.bin/{name}; Cupid never installs it)"
            return [exe, *args], name
    if any(f.lower().endswith((".ts", ".tsx", ".jsx")) for f in files):
        return None, "TypeScript or JSX tests need vitest or jest in the project; node --test can't run them here"
    node = shutil.which("node")
    if not node:
        return None, "node isn't on PATH"
    return [node, "--test"], "node --test"


def _js_missing_package(text: str) -> str | None:
    for m in JS_MISSING.finditer(text):
        spec = m.group(1) or m.group(2) or ""
        if spec and not spec.startswith((".", "/", "\\", "file:")) and not re.match(r"^[A-Za-z]:[\\/]", spec):
            return spec
    return None


def _link_node_modules(src: Path, dest: Path) -> Path | None:
    """The old-code checkout has no node_modules (it isn't in git): borrow the worktree's, read only, by a link.
    Returns the link, to be removed before the checkout is (never a recursive delete through it)."""
    if not (src / "node_modules").is_dir() or (dest / "node_modules").exists():
        return None
    link = dest / "node_modules"
    try:
        os.symlink(src / "node_modules", link, target_is_directory=True)
        return link
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":  # no symlink right on Windows: a directory junction needs none
        try:
            import _winapi
            _winapi.CreateJunction(str(src / "node_modules"), str(link))
            return link
        except (OSError, ImportError, AttributeError):
            pass
    return None


def _unlink_dir_link(link: Path | None) -> None:
    if link is None:
        return
    try:
        if link.is_symlink():
            link.unlink()
        else:
            os.rmdir(link)  # a junction: rmdir removes the link, never what it points to
    except OSError:
        pass


def red_first_js(rd: Path, wt: Path, since: str, js: list[str]) -> tuple[list[str], list[str]]:
    """Work's new or changed JS tests, red-first: they must fail on the code before the task and pass on Work's
    commit, with the project's own runner. A missing runner or package is a flag, never a false red."""
    cmd, runner = js_test_command(wt, js)
    WORK_TESTS["runner"] = runner
    if not cmd:
        WORK_TESTS["skipped"] = runner
        WORK_TESTS["red_first"] = "skipped"
        return [], [f"Work's JavaScript tests weren't run on the old code: {runner}"]
    timeout = float(load_checks(rd).get("timeout", 300))
    env = {**check_env(), "CUPID_NESTED": "1", "CI": "1"}  # CI=1: runners don't wait for a key or start watching

    def run(cwd: Path, key: str) -> tuple[int | str, str]:
        try:
            r = subprocess.run([*cmd, *js], cwd=str(cwd), env=env, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            WORK_TESTS[key] = {"exit": "timeout"}
            return "timeout", ""
        except OSError as e:
            WORK_TESTS[key] = {"exit": "not run", "error": str(e)[:200]}
            return "not run", str(e)
        text = r.stdout.decode("utf-8", errors="replace") + "\n" + r.stderr.decode("utf-8", errors="replace")
        WORK_TESTS[key] = {"exit": r.returncode, "tail": text.strip()[-300:]}
        return r.returncode, text
    problems, flags = [], []
    now_code, now_text = run(wt, "on_work_commit")
    missing = _js_missing_package(now_text) if now_code != 0 else None
    if missing or now_code == "not run":
        WORK_TESTS["red_first"] = "skipped"
        return [], [f"Work's JavaScript tests couldn't run on Work's commit ({missing or now_text[:80]} isn't "
                    "available here, and Cupid never installs packages), so red-first wasn't proven"]
    if now_code != 0:
        problems.append(f"Work's tests fail on Work's own commit ({', '.join(js[:3])}, {runner} exit {now_code})")
    tmp = rd / f".testbase-{os.getpid()}"
    _git(["worktree", "remove", "--force", str(tmp)], cwd=wt, check=False)
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    _git(["worktree", "prune"], cwd=wt, check=False)
    added = subprocess.run(["git", "worktree", "add", "--detach", str(tmp), since], cwd=str(wt),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    at = _git(["rev-parse", "HEAD"], cwd=tmp, check=False) if tmp.is_dir() else ""
    want = _git(["rev-parse", since], cwd=wt, check=False)
    link = None
    try:
        if added.returncode != 0 or not at or at != want:
            WORK_TESTS["red_first"] = "blocked"
            WORK_TESTS["baseline_error"] = (added.stderr.strip() or f"checkout is at {at[:8] or 'nothing'}")[:300]
            return [f"BLOCKED: the helper couldn't check out the code from before the task ({since[:8]}) to run "
                    "Work's tests on it, so red-first wasn't proven (not Work's fault; run `cupid verdict run` again, "
                    "or tell the user if it repeats)"], []
        support = [f for f in changed_files(wt, since) if (wt / f).is_file() and (f in js or is_test_file(f))]
        WORK_TESTS["overlaid"] = sorted(set(support))
        for t in sorted(set(support)):
            (tmp / t).parent.mkdir(parents=True, exist_ok=True)
            (tmp / t).write_bytes((wt / t).read_bytes())
        link = _link_node_modules(wt, tmp)
        before, before_text = run(tmp, "on_old_code")
    finally:
        _unlink_dir_link(link)
        _git(["worktree", "remove", "--force", str(tmp)], cwd=wt, check=False)
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    missing = _js_missing_package(before_text) if before not in (0, "timeout") else None
    if missing or before == "not run":
        WORK_TESTS["red_first"] = "skipped"
        flags.append(f"Work's JavaScript tests couldn't run on the old code ({missing or 'not run'} isn't available "
                     "there), so red-first wasn't proven")
        return problems, flags
    if before == 0:
        problems.append(f"Work's tests ({', '.join(js[:3])}) also pass on the code before the change, so they don't "
                        "test it: write a test that fails without the change")
    elif before == "timeout" or JS_NO_TESTS.search(before_text):
        problems.append(f"Work's tests couldn't run on the code before the change ({runner}: "
                        f"{'timed out' if before == 'timeout' else 'no tests found'}), so red-first wasn't proven: make "
                        "them runnable on their own")
    red = before not in (0, "timeout") and not JS_NO_TESTS.search(before_text)
    WORK_TESTS["red_first"] = "ok" if red and now_code == 0 else "failed"
    return problems, flags


def later_try_commits(rd: Path, wt: Path, base: str, head: str, task: str) -> list[str]:
    """Commits named as this task's try that its latest verdict didn't judge (not in that verdict's history)."""
    v = read_json(latest_verdicts(rd)[task], {}) if task in latest_verdicts(rd) else {}
    judged = (read_json(rd / str((v or {}).get("evidence", "")), {}) or {}).get("head")
    out = []
    for ln in _git(["log", "--format=%H%x09%s", f"{base}..{head}"], cwd=wt, check=False).splitlines():
        h, _, subj = ln.partition("\t")
        if re.match(rf"{re.escape(task)} try\b", subj.strip()) and not (judged and is_ancestor(h, judged, wt)):
            out.append(h)
    return out


def own_task_files(wt: Path, since: str, task: str) -> set[str]:
    """Files touched by this task's own commits (`<task> try ...`) since `since`. Empty when none follow that form."""
    out: set[str] = set()
    for ln in _git(["log", "--format=%x00%s", "--name-only", f"{since}..HEAD"], cwd=wt, check=False).split("\x00"):
        subj, _, names = ln.partition("\n")
        if re.match(rf"{re.escape(task)} try\b", subj.strip()):
            out |= {x.strip() for x in names.splitlines() if x.strip()}
    return out


def ficent_code(rd: Path, wt: Path, task: str, head: str, report_text: str) -> tuple[list[str], list[str]]:
    """The ficent code checks for one task: (problems that block a PASS, flags for the user to see).
    Dead code is checked once, on the final tree, by the run verdict (a helper T1 adds may be used by T2)."""
    problems, flags = [], []
    since = task_start(rd, wt, task, head)
    files = changed_files(wt, since) if since else []
    facts = [ln for ln in report_text.splitlines() if FACT_LINE.match(ln)] if report_text else []
    if len(facts) > REPORT_MAX_LINES:
        problems.append(f"Work's facts report has {len(facts)} fact lines; the cap is {REPORT_MAX_LINES}: keep it to "
                        "facts, the details live in git")
    added_code = 0
    for ln in _git(["diff", "--numstat", since, "HEAD"], cwd=wt, check=False).splitlines() if since else []:
        parts = ln.split("\t")
        if len(parts) == 3 and parts[0].isdigit() and is_code_file(parts[2]):
            added_code += int(parts[0])
    code = [f for f in files if is_code_file(f)]
    suite = has_test_suite(wt, since) if since else None
    if task != RUN_TASK and since:  # 0.9.0: a task judged again on a newer tree runs its own tests, not another
        # task's (gap_walk 9004: T2's failing test sent T1 back, and T1 can't fix it)
        mine = own_task_files(wt, since, task)
        files = [f for f in files if f in mine or not is_test_code(f)] if mine else files
    tests = [f for f in files if is_test_code(f) and (wt / f).is_file() and
             TEST_LINE.search(_git(["diff", "-U0", since, "HEAD", "--", f], cwd=wt, check=False) or "")] \
        if since and code and added_code else []
    if suite and code and added_code and not tests:  # pure deletions and moves add no lines: they need no new test
        problems.append(f"{task} changed code ({', '.join(code[:3])}) but added no test: the project has tests "
                        f"({suite}), so add or update a test function for the behaviour you changed (docs, "
                        "config and pure deletions need none)")
    elif tests:  # Work's tests are run red-first whenever it wrote some, also in a project that had none before
        tp, tf = red_first_work_tests(rd, wt, since, tests)
        problems += tp
        flags += tf
    declared = declared_deps(rd)
    if declared:  # with deps.txt empty, any manifest change already fails above
        extra = undeclared_deps(wt, since, files, declared)
        if extra:
            problems.append("dependencies added that deps.txt doesn't declare: " + ", ".join(extra[:5]))
    size = task_sizes(rd).get(task)
    own = task_line_count(wt, run_meta(rd).get("base", ""), task)
    lines = own if own is not None else (code_line_count(wt, since) if since else 0)
    if size in DIFF_BUDGET and lines > DIFF_BUDGET[size]:
        flags.append(size_flag(task, size, lines))
    return problems, flags


def size_flag(task: str, size: str, lines: int) -> str:
    return (f"{task} is sized {size} but changed {lines} lines of code (budget {DIFF_BUDGET[size]}, a "
            "placeholder): ask the user whether that's expected before merging")


def task_size_flags(rd: Path, wt: Path, base: str) -> list[str]:
    """Judge once: each task's own commits against its size budget."""
    out = []
    for t, size in task_sizes(rd).items():
        lines = task_line_count(wt, base, t)
        if size in DIFF_BUDGET and lines is not None and lines > DIFF_BUDGET[size]:
            out.append(size_flag(t, size, lines))
    return out


def ficent_run(rd: Path, wt: Path, base: str) -> tuple[list[str], list[str]]:
    """The run verdict's ficent checks, on the final tree: dead code (with Work's `ficent: keep` names logged as
    flags), and the whole run's size against the sum of its task budgets."""
    problems, flags = [], []
    files = changed_files(wt, base) if base else []
    accept = {f.name: f.read_text(encoding="utf-8", errors="ignore") for f in (rd / "accept").glob("*")
              if f.is_file() and f.stat().st_size < 1_000_000}
    keep = kept_names(rd)
    dead, notes = dead_python_code(wt, base, files, accept, keep)
    texts = project_texts(wt)
    js_dead, js_flags = dead_js_code(wt, base, files, {**texts, **{"accept:" + k: v for k, v in accept.items()}}, keep)
    dead += js_dead
    if dead:
        problems.append("code added but never used (delete it, use it, or if it's used in a way the check can't see, "
                        "write `ficent: keep <name>` in Work's report): " + ", ".join(dead[:6]))
    if keep:
        flags.append("kept on Work's word, not checked as used: " + ", ".join(sorted(keep)[:6]))
    flags += notes[:3] + js_flags[:4] + copied_code(wt, base, files, texts)[:3]
    try:
        unread = unread_code(files, load_checks(rd)["checks"], rd / "accept")
    except (ValueError, OSError):
        unread = []
    if unread:  # 0.6.1: a Lua or shell file only ever read as text could still fail to load
        flags.append("changed code no check runs and Cupid doesn't parse, so nothing has loaded it yet (run it once "
                     "by hand, or add a check that loads it): " + ", ".join(unread[:6]))
    budget = sum(DIFF_BUDGET.get(sz, 0) for sz in task_sizes(rd).values())
    total = code_line_count(wt, base) if base else 0
    if budget and total > budget:
        flags.append(f"the whole run changed {total} lines of code, over the sum of its task budgets ({budget}, "
                     "placeholders): ask the user whether that's expected")
    return problems, flags




def extra_tries(meta: dict, sealed: dict | None, task: str) -> int:
    """Tries the user added: only what both records say, so a grant that stopped halfway gives nothing yet."""
    return min(int((rec.get("extra_tries") or {}).get(task, 0)) for rec in (meta, sealed or {}))


def grant_try(rd: Path, tasks: list[str], words: str) -> None:
    def more(m, s):
        for t in tasks:
            n = extra_tries(m, s, t) + 1  # after a grant that stopped halfway this lands on the same number
            m.setdefault("extra_tries", {})[t] = s.setdefault("extra_tries", {})[t] = n
            add_log(m, f"decision: extra try for {t} (user: {words})")
    update_pair(rd, more)


def evidence_run(root: Path, rd: Path, task: str) -> int:
    """`cupid verdict run <task>`: the helper, not a model, runs every locked check and records what happened."""
    meta = run_meta(rd)
    wt = rd / "wt"
    if not wt.exists():
        die("no worktree: nothing to judge")
    acc = verify_accept(rd)
    if not acc["ok"]:
        die(acc["detail"])
    vs = verify_spec(rd)  # 0.8.1: sizes and criteria are the frozen plan's; an edit after the lock can't hide a flag
    if not vs["ok"]:
        die(f"{vs['detail']}: nothing is judged against a plan the user didn't freeze. Put it back, or Brain revises it "
            f"and the user's yes freezes it again ({LOCK_SPEC})")
    meta, sealed, why = read_pair(rd)
    if why:  # stop before the checks run
        die(seal_trouble(rd, why))
    if unfinished_lock(meta, sealed):
        die("run.json and the helper's record name different locks of the checks (a lock that stopped halfway, or an "
            f"edit outside the helper), so there's nothing to judge under. On the user's yes: {C.FORCE_LOCK}")
    if task != RUN_TASK and task not in task_ids(rd) and task_ids(rd):
        die(f"{task} is not a task in tasks.md")
    if _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False):
        die("the worktree has uncommitted changes: Work commits before Test judges")
    allowed = left_by_checks(rd, task)
    new_untracked = [f for f in untracked(wt) if f not in allowed]
    if new_untracked:
        die("the worktree has files git doesn't track (" + ", ".join(new_untracked[:5]) + "). They'd change what the "
            "checks see without ever being merged: Work commits them, or deletes them, before Test judges")
    spec = load_checks(rd)
    head = _git(["rev-parse", "HEAD"], cwd=wt)
    tree = _git(["rev-parse", "HEAD^{tree}"], cwd=wt)
    base = meta.get("base", "")
    problems = []
    if base and not is_ancestor(base, head, wt):
        problems.append("the worktree no longer contains the base commit (history was rewritten)")
    for t, f in latest_verdicts(rd).items():
        if t == RUN_TASK:
            continue
        d = read_json(f, {}) or {}
        ev = read_json(rd / d.get("evidence", "-"), {}) or {}
        if ev.get("base") != base:
            continue  # made before `cupid state rebase` moved the run; the new run verdict replaces it
        if d.get("verdict") == "PASS" and ev.get("head") and not is_ancestor(ev["head"], head, wt):
            problems.append(f"{t}'s passed commit {ev['head'][:8]} is no longer in the history (reset or rebase?)")
    reported = work_report_commit(rd, task) if task != RUN_TASK else None
    at_report = bool(reported) and (head.startswith(reported) or reported.startswith(head[:len(reported)]))
    # Judging a task again with no new Work (after an update, a re-lock or a later task): its report was checked
    # when its commit was judged, and later commits belong to other tasks. 0.8.0: this no longer asks Work for a
    # report it has no reason to write.
    rejudge = bool(reported) and not at_report and judged_before(rd, task, reported) and is_ancestor(reported, head, wt)
    if reported and not at_report and not rejudge:
        later = unclaimed_commits(wt, reported, head, "", reported_commits(rd)) \
            if is_ancestor(reported, head, wt) else []
        mine = [x for x in later if re.match(rf"[0-9a-f]+ {re.escape(task)} try\b", x)]
        if is_ancestor(reported, head, wt) and later and len(mine) < len(later):  # 0.8.1: name them, with a way out
            problems.append(f"{STRAY_PROBLEM} (after {task}'s reported commit {reported[:8]}): "
                            + "; ".join(x for x in later if x not in mine)[:200])
        else:
            problems.append(f"Work's report names commit {reported[:8]} but the worktree is at {head[:8]}")
    if rejudge:  # only other tasks' tries may sit on top: a commit nobody reported must surface
        stray = unclaimed_commits(wt, reported, head, task, reported_commits(rd))
        if stray:
            problems.append(f"{STRAY_PROBLEM} (after {task}'s reported commit {reported[:8]}): " + "; ".join(stray[:3]))
    once = task == RUN_TASK and C.judge_mode(rd, meta) == "once"
    tries = {t: C.task_tries(rd, t) for t in task_ids(rd)} if once else {}
    over = [t for t, n in tries.items() if n > 3 + extra_tries(meta, sealed, t)]
    if over and not getattr(C._ARGS, "extra_try", False):  # judge once: each task still has its own 3 tries
        die(f"{', '.join(over)} used its 3 tries (D5). Ask the user; on their yes: cupid verdict run RUN --extra-try "
            '--approved "<their words>"')
    # 0.8.2: the yes is given at the three-try stop, before the fourth try exists, as in 0.8.0: the tasks at their
    # limit get one more (0.8.1 granted only past the limit, so the yes was taken and nothing changed)
    limit = [t for t, n in tries.items() if n >= 3 + extra_tries(meta, sealed, t)]
    if limit and getattr(C._ARGS, "extra_try", False):
        if not getattr(C._ARGS, "approved", None):
            die("--extra-try needs --approved \"<the user's words>\"", 2)
        grant_try(rd, limit, C._ARGS.approved)
    if task != RUN_TASK:
        fails = counted_fails(rd, task)
        allowed = 3 + extra_tries(meta, sealed, task)
        used = C.task_tries(rd, task)  # 0.8.2: refused PASSes use tries too, with no FAIL verdict to count
        if (fails >= allowed or used > allowed) and not getattr(C._ARGS, "extra_try", False):
            die(f"{task} has used its {allowed} tries (D5). Ask the user; on their yes: "
                f"cupid verdict run {task} --extra-try --approved \"<their words>\"")
        if fails >= allowed or (used >= allowed and getattr(C._ARGS, "extra_try", False)):
            if not getattr(C._ARGS, "approved", None):
                die("--extra-try needs --approved \"<the user's words>\"", 2)
            grant_try(rd, [task], C._ARGS.approved)
    lock = read_json(rd / "spec.lock", {}) or {}
    if lock.get("deps_sha256") and (rd / "deps.txt").exists() and sha256_file(rd / "deps.txt") != lock["deps_sha256"]:
        problems.append("deps.txt changed after the spec was frozen; new dependencies need the user's yes and a re-freeze")
    want_touch = current_touch_sha(rd)
    if want_touch and (rd / "touch.txt").exists() and sha256_file(rd / "touch.txt") != want_touch:
        problems.append("touch.txt was edited by hand; widen it only with cupid lock touch")
    changed = changed_files(wt, base) if base else []
    outside = [f for f in changed if not in_touch_list(f, touch_globs(rd))]
    for f in changed:  # a committed link that leaves the project would land in the user's repo with the merge
        lp = wt / f
        if lp.is_symlink() and not is_inside(lp.resolve(), wt):
            problems.append(f"{f} is a symbolic link that points outside the project; links must stay inside it")
    if outside:
        problems.append(f"files changed outside the touch list: {', '.join(outside[:5])}")
    manifests = [f for f in changed if Path(f).name in MANIFESTS]
    deps = (rd / "deps.txt").read_text(encoding="utf-8").strip() if (rd / "deps.txt").exists() else ""
    if manifests and not deps:
        problems.append(f"dependency manifests changed but the spec declares no dependencies: {', '.join(manifests)}")
    text, once_flags = "", []
    REPORT_FILES.clear()
    if task != RUN_TASK:
        report = C.work_reports(rd, task)
        text = read_work_report(report[-1]) if report else ""
        since = last_judged_head(rd, wt, head) or base
        actual = None if rejudge else (set(changed_files(wt, since)) if since else set())
        if actual is not None:  # 0.9.0: the report fix copies this list, so the fix and this check agree
            REPORT_FILES[task] = sorted(actual)
        problems += report_problems(rd, wt, task, report[-1] if report else None, meta, actual)
    elif C.judge_mode(rd, meta) == "once":
        # Judge once: no task was judged on the way, so the run verdict checks each task's report here, against the
        # commits that try made (Work names them "<task> try <n>: ...").
        for t in task_ids(rd):
            reps = C.work_reports(rd, t)
            if not reps:
                problems.append(f"{t}: no Work report for {t} (work/{t}-<try>.md): every task is built before the run "
                                "verdict")
                continue
            rc = work_report_commit(rd, t)
            if rc and not is_ancestor(rc, head, wt):
                problems.append(f"{t}: Work's report {reps[-1].name} names commit {rc[:8]}, which isn't in the run's "
                                "history")
            subj = _git(["log", "-1", "--format=%s", rc], cwd=wt, check=False) if rc else ""
            km = re.match(rf"{re.escape(t)} try (\d+)\b", subj.strip())  # the try the reported commit belongs to
            n_try = km.group(1) if km else (re.sub(r"\D", "", reps[-1].stem.rsplit("-", 1)[-1]) or "1")
            files = try_files(wt, base, t, n_try, reported_commits(rd, t, latest_only=True))
            if files is None:
                once_flags.append(f"{t}: no commit named \"{t} try {n_try}: ...\", so its report's files weren't "
                                  "compared with git")
            if files is not None:
                REPORT_FILES[t] = sorted(files)
            problems += [f"{t}: {x}" for x in report_problems(rd, wt, t, reps[-1], meta, files)]
        stray = unclaimed_commits(wt, base, head, "", reported_commits(rd), set(task_ids(rd)),
                                  {t: work_report_commit(rd, t) for t in task_ids(rd)}) if base else []  # 0.8.1
        if stray:
            problems.append(f"{STRAY_PROBLEM}: " + "; ".join(stray[:3]))
    flags = []
    if task != RUN_TASK:
        WORK_TESTS.clear()
        fp, flags = ficent_code(rd, wt, task, head, text)
        problems += fp
    elif base:
        fp, flags = ficent_run(rd, wt, base)
        problems += fp
        if C.judge_mode(rd, meta) == "once":  # what each task's verdict would have checked, once, on the whole run
            WORK_TESTS.clear()
            fp, ff = ficent_code(rd, wt, RUN_TASK, head, "")
            problems += fp
            flags += once_flags + ff + task_size_flags(rd, wt, base)
        else:  # 0.9.0: a task's try committed after its verdict, with no report yet (a repair after the run verdict
            # FAILed): nothing judged it, so the run verdict checks it like the task's own verdict would have. The
            # same for a task whose latest verdict no longer counts as valid (stale after a new plan, superseded or
            # refused): `next` leaves those to the run verdict, so the run verdict runs the task's own code checks
            lv = latest_verdicts(rd)
            for t in task_ids(rd):
                stale = t in lv and check_verdict(lv[t], rd, C.project_root())["status"] != "valid"
                if later_try_commits(rd, wt, base, head, t) or stale:
                    WORK_TESTS.clear()
                    reps = C.work_reports(rd, t)
                    fp, ff = ficent_code(rd, wt, t, head, read_work_report(reps[-1]) if reps else "")
                    problems += [f"{t}: {x}" for x in fp]
                    flags += ff
    n = run_try(rd, task) + 1
    setup = run_setup(rd, wt, spec)
    if any(r["exit"] != 0 for r in setup):
        problems.append("setup failed, so the checks below may fail for the wrong reason")
    results = {}
    screen = [c for c in spec["checks"] if c.get("screen")]
    frozen_core = (read_json(rd / "spec.lock", {}) or {}).get("core") or {}
    covered = bool(screen) and frozen_core.get("screen")  # 0.9.0: the plan's one question covered the screen
    if screen and task == RUN_TASK and not covered and \
            not (getattr(C._ARGS, "screen", False) and getattr(C._ARGS, "approved", None)):
        die(f"{len(screen)} check(s) need the user's screen ({', '.join(c['id'] for c in screen)}): a window opens or a "
            "key is pressed. " + ("The question is recorded now. " if getattr(C._ARGS, "screen", False) else
                                  "First run cupid verdict run RUN --screen, which records the question. ")
            + "Ask the user once whether Test may use their screen now, hands off for a minute; on their yes: cupid "
            'verdict run RUN --screen --approved "<their words>"', 2)
    for c in [c for c in spec["checks"] if not c.get("screen")] + screen:  # screen checks last (0.8.1)
        if "run" not in c:
            results[c["id"]] = {"manual": c["manual"]}
        elif c.get("screen") and task != RUN_TASK:
            results[c["id"]] = {"screen": "runs in the run verdict, on the user's screen", "kind": c["kind"]}
        else:
            out_f = rd / "evidence" / f"{task}-{n}" / f"{c['id']}.out"
            scr = bool(c.get("screen"))
            res = {**run_cmd(c["run"], wt, rd, spec["timeout"], out_f, screen=scr), "kind": c["kind"]}
            if c.get("screen") and res["exit"] != 0:  # a window that opened a moment late: measure once more
                first = {k: res[k] for k in ("exit", "seconds", "output_sha256", "tail")}
                os.replace(out_f, out_f.with_name(f"{c['id']}-first.out"))
                res = {**run_cmd(c["run"], wt, rd, spec["timeout"], out_f, screen=True), "kind": c["kind"], "screen": True,
                       "first_try": first}
            elif c.get("screen"):
                res["screen"] = True
            results[c["id"]] = res
    if _git(["rev-parse", "HEAD^{tree}"], cwd=wt) != tree or \
            _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False):
        problems.append("running the checks changed tracked files in the worktree")
    if not verify_accept(rd)["ok"]:
        problems.append("running the checks changed the locked checks")
    ev = {"task": task, "try": n, "head": head, "tree_hash": tree, "base": base, "accept_lock": acc["accept_lock"],
          **({"extra_try": True} if getattr(C._ARGS, "extra_try", False) else {}),  # 0.8.2: the grant, not a Test
          "cupid_version": __import__("cupid_doctor").plugin_version(), **({"judged_again": reported} if rejudge else {}),
          "changed": changed, "dependency_manifests": manifests, "setup": setup, "checks": results,
          "problems": problems, "flags": flags, "untracked_after": untracked(wt), "at": now(),
          **({"work_tests": dict(WORK_TESTS)} if WORK_TESTS else {}),
          **({"report_files": dict(REPORT_FILES)} if REPORT_FILES else {})}
    f = rd / "evidence" / f"{task}-{n}.json"
    write_json(f, ev)
    try:
        seal_file(rd, f)
    except BaseException:  # an unsealed record would only be refused later: take it back, the try can run again
        f.unlink(missing_ok=True)
        raise
    out({"evidence": f"evidence/{f.name}", "evidence_sha256": sha256_file(f), "try": n,
         "checks": {k: v.get("exit", "manual") for k, v in results.items()}, "problems": problems,
         **({"work_tests": {k: WORK_TESTS[k] for k in ("on_old_code", "on_work_commit", "red_first", "skipped", "runner")
                            if k in WORK_TESTS}} if WORK_TESTS else {}),
         **({"flags": flags} if flags else {})})
    return 0


def current_touch_sha(rd: Path) -> str | None:
    return run_meta(rd).get("touch_sha256") or (read_json(rd / "spec.lock", {}) or {}).get("touch_sha256")


def lock_touch(root: Path, rd: Path, a) -> int:
    """Widen the touch list mid-run, only with the user's words recorded (the checked-steps rule: no judgment call
    about whether a path "stays inside the spec"). Hand edits to touch.txt are flagged by the evidence."""
    path = (a.path or "").strip().replace("\\", "/")
    if not path or path.startswith("/") or ".." in path.split("/"):
        die("give a relative path inside the repo: cupid lock touch <path> --approved \"<the user's words>\"", 2)
    tf, spec_touch = rd / "touch.txt", (read_json(rd / "spec.lock", {}) or {}).get("touch_sha256")
    meta, sealed, why = read_pair(rd)
    if why and (rd / "spec.lock").exists():
        die(seal_trouble(rd, why))

    def align(m, s):  # an earlier `lock touch` stopped before run.json: its yes and its list are in the seal
        if s.get("touch"):
            m["touch_sha256"] = s["touch"]
        else:
            m.pop("touch_sha256", None)
        add_log(m, "finished a touch list change that had stopped halfway")
    if (meta.get("touch_sha256") or None) != ((sealed or {}).get("touch") or None) and \
            sha256_file(tf) == (sealed.get("touch") or spec_touch):
        update_pair(rd, align)
    if in_touch_list(path.rstrip("/") + ("/x" if path.endswith("/") else ""), touch_globs(rd)):
        out({"added": False, "detail": f"{path} is already in the touch list"})
        return 0
    if not a.approved:
        die(f"{path} is outside the touch list. Ask the user; on their yes run this again with "
            "--approved \"<their words>\"")

    def widen(m, s):
        want = m.get("touch_sha256") or spec_touch  # none before the freeze
        if want and sha256_file(tf) not in (want, s.get("touch")):
            die("touch.txt was edited by hand, so it isn't the list the user approved, and nothing was added. Put it "
                f"back, or have the user approve the whole list again ({LOCK_SPEC})")
        text = tf.read_text(encoding="utf-8").rstrip("\n") + f"\n{path}\n"
        m["touch_sha256"] = s["touch"] = sha256_bytes(text.encode())  # 0.4.19: run.json alone is the project's
        add_log(m, f"decision: touch list + {path} (user: {a.approved})")
        return [(tf, text)]
    update_pair(rd, widen)
    out({"added": path})
    return 0


SKILL_RISKS = re.compile(r"\b(curl|wget|Invoke-WebRequest|iwr|fetch\(|requests\.|httpx|urllib|http\.client|socket|"
                         r"subprocess|os\.system|child_process|exec\(|eval\(|rm\s+-rf|sudo|chmod)\b|https?://", re.I)
SCRIPT_EXT = {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".lua"}
PLAIN_NAMES = {"license", "licence", "copying", "notice", "authors", "readme", "changelog", ".gitignore",
               ".gitattributes"}
HIDDEN_CHARS = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\U000e0000-\U000e007f]")
LOOK_MAX = 60


def skill_name(folder: Path) -> str:
    """The name SKILL.md gives (0.9.1): YAML quotes aren't part of it; no name, the folder's."""
    text = (folder / "SKILL.md").read_text(encoding="utf-8", errors="replace") if (folder / "SKILL.md").is_file() else ""
    m = re.search(r"^name:\s*(.+?)\s*$", text, re.M)
    name = m.group(1).strip().strip("'\"").strip() if m else ""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name or folder.name).strip("-.") or "skill"


def skill_look(dest: Path) -> list[str]:
    """What a person should look at before saying yes to a skill (0.6.1, widened in 0.9.1): links, scripts (with
    or without an extension) and empty files first, then hidden text (HTML comments, invisible characters), links
    to files that aren't there, and lines that reach the network or run commands. Nothing is cut without saying so."""
    first, rest = [], []
    if not (dest / "SKILL.md").read_text(encoding="utf-8", errors="replace").strip():
        first.append("SKILL.md: empty, so nothing says what this skill does")
    for f in sorted(dest.rglob("*")):
        rel = f.relative_to(dest).as_posix()
        if f.is_symlink():
            first.append(f"{rel}: a link (to {os.readlink(f)}); adopting refuses links")
            continue
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8", errors="replace") if f.stat().st_size < 1_000_000 else ""
        if f.suffix.lower() in SCRIPT_EXT or text.startswith("#!"):
            first.append(f"{rel}: a script")
        elif not f.suffix and f.name.lower() not in PLAIN_NAMES:
            first.append(f"{rel}: no extension, so it could be a program; read it")
        if "<!--" in text:
            for n, ln in enumerate(text.splitlines(), 1):
                if "<!--" in ln:
                    rest.append(f"{rel}:{n}: hidden comment (not shown when the file is read as a page): "
                                f"{ln.strip()[:120]}")
        hid = HIDDEN_CHARS.findall(text)
        if hid:
            rest.append(f"{rel}: {len(hid)} invisible character(s) that can carry hidden text")
        if f.suffix.lower() == ".md":
            for target in re.findall(r"\]\(([^)\s#]+)(?:#[^)]*)?\)", text):
                if not re.match(r"^[a-z]+:", target, re.I) and not (f.parent / target).exists():
                    rest.append(f"{rel}: links to {target}, which isn't in the skill")
        for n, ln in enumerate(text.splitlines(), 1):
            if SKILL_RISKS.search(ln):
                rest.append(f"{rel}:{n}: {ln.strip()[:120]}")
    flags = first + rest
    if len(flags) > LOOK_MAX:
        flags = flags[:LOOK_MAX] + [f"... and {len(flags) - LOOK_MAX} more lines like these: read the files themselves"]
    return flags


def skill_fetch(a) -> int:
    """/js:install step 1, done by the helper (0.6.1): copy a skill into quarantine (`skills/_incoming/<name>/`) and
    list what it holds, so the user can inspect it. Lead can't write in the data folder during a run, and shouldn't
    have to: nothing in quarantine runs. A local folder is copied; a git URL (a GitHub `/tree/<ref>/<path>` link
    too) is cloned into the trash and copied from there without its `.git`."""
    src = (a.path or "").strip()
    if not src:
        die("give the skill source: cupid lock skill <folder or git URL> --fetch", 2)
    store = (data_dir() / "skills").resolve()
    stamp = now().replace(":", "")
    tree = re.match(r"^(https://github\.com/[^/]+/[^/]+?)(?:\.git)?/tree/([^/]+)/?(.*)$", src)
    if tree or re.match(r"^(https://|git@|ssh://|file://)", src):
        url, ref, sub = (tree.group(1), tree.group(2), tree.group(3)) if tree else (src, None, "")
        clone = data_dir() / "trash" / f"{stamp}-skill-clone"
        clone.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["git", "clone", "--depth", "1", *(["--branch", ref] if ref else []), url, str(clone)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            die(f"git clone failed: {(r.stderr or r.stdout).strip()[-400:]}")
        origin = (clone / sub).resolve() if sub else clone
        if not is_inside(origin, clone):
            die(f"the path in the link leaves the repository: {sub}")
    else:
        origin = Path(src).expanduser().resolve()
    if not origin.is_dir() or not (origin / "SKILL.md").is_file():
        die(f"no skill there (a folder with SKILL.md): {origin}")
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", a.name).strip("-.") if a.name else skill_name(origin)
    dest = store / "_incoming" / name
    if dest.exists():
        die(f"{dest} is already in quarantine: inspect it, adopt it or tidy it away first, or pick --name")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(origin, dest, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    files = [f"{f.relative_to(dest).as_posix()} ({f.stat().st_size} bytes)" for f in sorted(dest.rglob("*"))
             if f.is_file() and not f.is_symlink()]
    installed = C.registry().get(name)
    out({"quarantine": str(dest), "name": name, "files": files[:200]
         + ([f"... and {len(files) - 200} more files"] if len(files) > 200 else []), "look_at": skill_look(dest),
         **({"replaces": f"a skill called {name} is already installed (from {installed.get('path')}); adopting this "
                         "one replaces it, so tell the user"} if installed else {}),
         "next": "show the user these files and lines and ask for their yes; then write the adapter in .cupid/ and "
                 f"run cupid lock skill {name} --adopt <adapter.md> --domain <d> --roles work,test --approved "
                 '"<their reply>"'})
    return 0


def skill_adopt(a) -> int:
    """/js:install steps 5 and 6, done by the helper on the user's yes (0.6.1): move the quarantined skill into the
    store unedited, put Cupid's adapter beside it, and register it. The yes after inspection is what stands
    between quarantine and the store; the guard still refuses any direct write there."""
    store = (data_dir() / "skills").resolve()
    name = (a.path or "").strip()
    src = store / "_incoming" / name
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or not src.is_dir():
        die(f"nothing in quarantine called {name!r}: cupid lock skill <source> --fetch first")
    if not (a.approved or "").strip():
        die("adopting a skill needs the user's yes after they've seen what it holds: run this again with "
            '--approved "<their reply>"', 2)
    adapter = Path(a.adopt).expanduser().resolve()
    if not adapter.is_file() or adapter.stat().st_size > 64_000:
        die(f"the adapter must be a text file under 64 KB (write it in .cupid/): {adapter}")
    if (src / "adapter.md").exists():
        die("the skill ships its own adapter.md; Cupid's adapter would overwrite it. Rename it in the source first")
    links = [p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_symlink()]
    if links:
        die("the skill holds links, which could point outside its folder: " + ", ".join(links[:5]))
    roles = [r.strip() for r in (a.roles or "").split(",") if r.strip()]
    if not roles or not a.domain:
        die("give --domain and --roles too (classify it before it's adopted)", 2)
    bad = [r for r in roles if r not in ROLES | {"lead"}]
    if bad:  # 0.9.1: checked before anything moves, so a typo leaves the quarantine as it was
        die(f"--roles must name roles from {sorted(ROLES | {'lead'})}, not {', '.join(bad)}; nothing was moved", 2)
    dest = store / name
    if dest.exists():
        print(f"cupid: {name} was already installed; the reviewed old copy goes to the trash", file=sys.stderr)
    if dest.exists():  # an update: the reviewed old copy goes to the trash, never deleted
        old = data_dir() / "trash" / now().replace(":", "") / f"skill-{name}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest), str(old))
    shutil.move(str(src), str(dest))
    shutil.copyfile(adapter, dest / "adapter.md")
    a.path, a.adopt, a.adopted = str(dest), None, True  # now an ordinary registration of a store folder
    return lock_skill(a)


def skill_remove(a) -> int:
    """Take an installed skill out (0.9.1), on the user's yes: its folder goes to the trash, never deleted, and its
    registry entry goes, so no plan can name it any more."""
    store = (data_dir() / "skills").resolve()
    name = (a.path or "").strip()
    reg = C.registry()
    if name not in reg:
        die(f"no installed skill called {name!r}; cupid state skills lists them" if name else
            "give the skill's name: cupid lock skill <name> --remove --approved \"<their reply>\"", 2)
    if not (a.approved or "").strip():
        die(f"removing {name} needs the user's yes: ask them, then run this again with --approved \"<their reply>\"", 2)
    d = Path(reg[name].get("path") or "")
    moved = ""
    if d.is_dir() and is_inside(d.resolve(), store) and d.resolve() != store:
        old = data_dir() / "trash" / now().replace(":", "") / f"skill-{name}"
        old.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d), str(old))
        moved = str(old)
    update_json(store / "registry.json", lambda r: r.pop(name, None))
    out({"removed": name, "folder_in_trash": moved or None})
    return 0


def untested(rd: Path, root: Path) -> dict:
    """What a passed run still hasn't shown (0.6.1): the criteria locked as manual (a person checks them), and
    changed code that no check names and Cupid doesn't read itself (Python is parsed, JavaScript and TypeScript
    scanned; a Lua or shell file nobody runs could still fail to load)."""
    try:
        checks = load_checks(rd)["checks"]
    except (ValueError, OSError):
        checks = []
    manual = [{"id": c["id"], "why": c["manual"]} for c in checks if "manual" in c]
    meta = run_meta(rd)
    base, branch = meta.get("base"), meta.get("branch")
    files = _git(["diff", "--name-only", base, branch], cwd=root, check=False).splitlines() if base and branch \
        else (changed_files(tree_dir(rd, root), base) if base else [])
    return {"manual": manual, "unread": unread_code(files, checks, rd / "accept")}


UNREAD_SCRIPT_EXT = {".sh", ".bash", ".ps1"}  # scripts count too: a shell file nobody runs could still fail


def unread_code(files: list[str], checks: list[dict], accept: Path | None = None) -> list[str]:
    """Changed code in a language Cupid doesn't read (not Python, JavaScript or TypeScript) that no locked check
    names, so nothing has loaded it even once. 0.9.0: what a check's own script in accept/ names counts too (the
    core check starts the app with its start file)."""
    commands = " ".join(str(c.get("run", "")) for c in checks).replace("\\", "/")
    if accept and accept.is_dir():
        commands += " " + " ".join(f.read_text(encoding="utf-8", errors="replace") for f in accept.iterdir()
                                   if f.is_file() and f.name in commands and f.name != "checks.json")
    return [f for f in files if f and Path(f).suffix.lower() in CODE_EXT | UNREAD_SCRIPT_EXT and not f.endswith(".py")
            and not is_js_file(f) and Path(f).name not in commands]


def untested_text(gaps: dict) -> str:
    parts = []
    if gaps.get("manual"):
        parts.append("not tested for real (a person checks them): " + ", ".join(m["id"] for m in gaps["manual"]))
    if gaps.get("unread"):
        parts.append("code no check runs and nothing parsed: " + ", ".join(gaps["unread"][:6]))
    return ("; " + "; ".join(parts)) if parts else ""


def skill_ref(x: str) -> str:
    """The skill a report line names, however it's spelled (0.6.1): `frontend-design`, `skills/frontend-design`
    (as the packet writes it), a path to its folder or to its SKILL.md, in backticks or not. A wrong name still
    doesn't match."""
    x = x.strip().strip("`'\"").strip().replace("\\", "/").rstrip("/")
    if x.lower().endswith("/skill.md"):
        x = x[:-len("/skill.md")]
    return x.rsplit("/", 1)[-1] if "/" in x else x


def lock_skill(a) -> int:
    """Register a reviewed skill: hash its folder into the registry so a later change shows (/js:install step 6)."""
    if getattr(a, "fetch", False):
        return skill_fetch(a)
    if getattr(a, "adopt", None):
        return skill_adopt(a)
    if getattr(a, "remove", False):
        return skill_remove(a)
    if not a.path:
        die("give the skill folder: cupid lock skill <folder> --domain <d> --roles work,test", 2)
    d = Path(a.path).expanduser().resolve()
    store = (data_dir() / "skills").resolve()
    if not is_inside(d, store) or is_inside(d, store / "_incoming"):
        die(f"register a skill from Cupid's skill store ({store}), after quarantine and review, not from {d}")
    if not (d / "SKILL.md").is_file() or not (d / "adapter.md").is_file():
        die("a registered skill needs its SKILL.md (unedited) and Cupid's adapter.md beside it")
    roles = [r.strip() for r in (a.roles or "").split(",") if r.strip()]
    bad = [r for r in roles if r not in ROLES | {"lead"}]
    if not roles or bad:
        die(f"--roles must name roles from {sorted(ROLES | {'lead'})}")
    name = skill_name(d)
    before = C.registry().get(name)
    if before and Path(before.get("path", "")).resolve() != d:
        die(f"another skill is already installed as {name} ({before.get('path')}); remove it first "
            f"(cupid lock skill {name} --remove) or install this one through /js:install")
    if before and not getattr(a, "adopted", False) and skill_hash(d) != before.get("sha256") \
            and not (a.approved or "").strip():  # 0.9.1: a changed skill goes back past the user
        die(f"{name} changed since the user said yes to it, so it isn't registered again unasked: run /js:install "
            "for it (cupid lock skill <source> --fetch), or show the user the change and run this again with "
            '--approved "<their reply>"')
    ev = re.search(r"^evidence:\s*(.+)$", (d / "adapter.md").read_text(encoding="utf-8", errors="replace"), re.M)
    keys = [k.strip() for k in ev.group(1).split(",") if k.strip()] if ev else []
    entry = {"path": str(d), "sha256": skill_hash(d), "domain": a.domain or "general", "roles": roles,
             "evidence_keys": keys, "at": now()}
    update_json(store / "registry.json", lambda r: r.__setitem__(name, entry))
    out({"registered": name, **entry})
    return 0


def cmd_lock(a) -> int:
    root = project_root()
    if a.what == "skill":
        return lock_skill(a)
    rd = active_run(root)
    if not rd:
        die("no active run")
    if a.what == "spec":
        if a.verify:
            v = verify_spec(rd)
            out(v)
            return 0 if v["ok"] else 1
        spec = rd / "spec.md"
        if not spec.exists():
            die("no spec.md in the run folder")
        first = next((ln.strip() for ln in spec.read_text(encoding="utf-8").splitlines() if ln.strip()), "")
        if first != SPEC_FIRST_LINE:
            die(f"spec.md must open with the line: {SPEC_FIRST_LINE}")
        if not (rd / "touch.txt").exists():
            die("no touch.txt: Brain must list what Work may change")
        items = spec_shape_problems(rd) + spec_item_problems(spec.read_text(encoding="utf-8"))
        if items:
            die("the spec isn't ready to freeze:\n- " + "\n- ".join(items))
        core = core_info(spec.read_text(encoding="utf-8"))
        if not (a.approved or "").strip():  # the spec is the contract: the user's yes is recorded, like lock touch
            say = ""
            if core and core["manual"]:  # 0.9.0: the user sees, before their yes, that nobody will have tried it
                say = (f' Put this in the question, in plain words: "I can\'t try {core["id"]} myself because '
                       f'{core["reason"][:120]}; you\'d be the first to try it."')
            elif core and real_use_kind(spec.read_text(encoding="utf-8")) in ("window", "web"):
                # 0.9.0: one yes for the plan and for the few seconds of their screen the real try takes
                say = (f' Put this in the question: "When it\'s built, Test tries {core["id"]} for real: it starts the '
                       'app and uses your screen for a few seconds, with no second question. After the merge I start '
                       'it for you."')
            elif core:
                say = (f' Put this in the question: "When it\'s built, Test tries {core["id"]} for real by running '
                       f'{real_use_start(spec.read_text(encoding="utf-8")) or "it"}."')
            if not _git(["rev-parse", "--verify", "HEAD"], cwd=root, check=False):  # 0.9.0: one question, not two
                say += (" Add: \"It also makes this folder's first git commit, of what's in it now (nothing is "
                        "pushed).\"")
            # 0.9.0: a merge never happens without the user's yes; this question is that yes when nothing comes up
            say += (' Add, word for word: "Your yes also lets me merge it into your project when every check passes '
                    'and nothing is flagged; if anything is flagged, I ask you first."')
            die('freezing the spec needs the user\'s yes: cupid lock spec --approved "<their words>".' + say, code=2)
        if C.make_first_commit(root):  # the question said so: the user's yes covers it
            print("cupid: made the folder's first git commit (nothing is pushed)", file=sys.stderr)
        lock = {"sha256": sha256_file(spec), "head": _git(["rev-parse", "HEAD"], cwd=root, check=False), "at": now(),
                "touch_sha256": sha256_file(rd / "touch.txt"), "tasks_sha256": sha256_file(rd / "tasks.md"),
                "deps_sha256": sha256_file(rd / "deps.txt")}
        lock["approved"] = a.approved.strip()[:300]
        lock["merge_ok"] = True  # the question said so: the merge with nothing flagged is covered
        if core:  # 0.9.0: what the user's yes covered: the real try on their screen, or nobody trying it before them
            kind = real_use_kind(spec.read_text(encoding="utf-8"))
            lock["core"] = {**core, "kind": kind, "start": real_use_start(spec.read_text(encoding="utf-8")),
                            "screen": not core["manual"] and kind in ("window", "web")}

        def freeze(m, s):
            # Which freeze this is: a counter, since two freezes can fall in the same second (0.7.3)
            lock["freeze"] = int((read_json(rd / "spec.lock", {}) or {}).get("freeze", 0)) + 1
            text = json.dumps(lock, indent=2) + "\n"
            s["spec.lock"] = sha256_bytes(text.encode())
            for rec, key in ((s, "touch"), (m, "touch_sha256")):  # the touch list is what the spec now says
                rec.pop(key, None)
            add_log(m, f"decision: spec frozen (user: {lock['approved'][:120]})")
            return [(rd / "spec.lock", text)]
        update_pair(rd, freeze)
        keep_later(root, rd, spec.read_text(encoding="utf-8"))
        out(lock)
        return 0
    if a.what == "checks":
        covered = relock_covered(rd) if a.force else None
        if a.force and not (a.approved or "").strip() and not covered:  # replacing the oracle is the user's call
            die('re-locking the checks needs the user\'s yes: cupid lock checks --force --approved "<their words>" '
                "(no second yes is needed right after the user froze a revised spec)", code=2)
        if a.force:  # logged in the lock's own write, so a re-lock that's refused changes nothing (0.8.1)
            words = (a.approved or "").strip() or covered
            RELOCK_LOG[:] = [f"decision: checks re-locked (user: {words[:120]}"
                             + ("; the yes that froze the revised spec" if not (a.approved or "").strip() else "") + ")"]
        return lock_checks(root, rd, a.force)
    if a.what == "touch":
        return lock_touch(root, rd, a)
    # verify
    r = verify_accept(rd)
    out(r)
    return 0 if r["ok"] else 1


RELOCK_LOG: list[str] = []  # the user's yes to a forced re-lock, written with the lock itself


def earlier_locks(sealed: dict | None) -> set[str]:
    """Hashes of the locks the checks had before a re-lock, as the helper sealed them (0.8.0). Nothing in the run
    folder counts, the kept accept.lock.v<n> files and run.json included: a file's hash doesn't say who wrote it. A
    verdict made under a lock that isn't here is judged again (0.8.2)."""
    return {str(h) for h in (sealed or {}).get("accept_history") or [] if h}


def verify_accept(rd: Path) -> dict:
    lockf = rd / "accept.lock"
    if not lockf.exists():
        return {"ok": False, "detail": "checks not locked (no accept.lock)"}
    want = [ln for ln in lockf.read_text(encoding="utf-8").splitlines()  # a lock from before 0.8.0 may list
            if ln.strip() and "__pycache__" not in ln.split("  ", 1)[-1].split("/")]  # bytecode: never read now
    if want != accept_entries(rd):
        return {"ok": False, "detail": "accept/ changed since it was locked"}
    return {"ok": True, "accept_lock": sha256_file(lockf)}


# ---------------------------------------------------------------- cupid verdict check


def touch_globs(rd: Path) -> list[str]:
    tf = rd / "touch.txt"
    if not tf.exists():
        return []
    return [ln.strip() for ln in tf.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def in_touch_list(rel: str, globs: list[str]) -> bool:
    rel = rel.replace("\\", "/")
    for g in globs:
        g = g.replace("\\", "/")
        if g.startswith("./"):
            g = g[2:]
        if g.endswith("/"):
            if rel.startswith(g):
                return True
        elif rel == g or rel.startswith(g + "/") or _glob(rel, g):
            return True
    return False


def _glob(rel: str, g: str) -> bool:
    """Path-aware glob: `*` and `?` stay inside one folder; `**` crosses folders. So `*.py` is the repo root
    only, `src/*.py` is src's own files, and `src/**/*.py` is src at any depth (fnmatch's `*` crosses `/`)."""
    pat, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            pat, i = pat + "(?:.*/)?", i + 3
        elif g.startswith("**", i):
            pat, i = pat + ".*", i + 2
        elif g[i] == "*":
            pat, i = pat + "[^/]*", i + 1
        elif g[i] == "?":
            pat, i = pat + "[^/]", i + 1
        else:
            pat, i = pat + re.escape(g[i]), i + 1
    return re.fullmatch(pat, rel) is not None


def required_criteria(rd: Path, task: str, spec: dict) -> list[str]:
    """The run verdict covers every locked criterion; a task verdict covers the criteria tasks.md maps to it,
    except screen checks (0.8.1), which only the run verdict runs."""
    all_ids = [c["id"] for c in spec["checks"]]
    if task == RUN_TASK:
        return all_ids
    screen = screen_ids(spec)
    mapped = task_criteria(rd).get(task) or all_ids
    return [c for c in mapped if c not in screen]


def screen_ids(spec: dict) -> set[str]:
    """Checks that need the user's screen: a window must open, a key must be pressed (0.8.1)."""
    return {c["id"] for c in spec["checks"] if c.get("screen")}


# 0.8.2: every reason a verdict can be refused has an owner, and `cupid state next` sends it there. Before, a PASS
# refused for something only Work could fix (an unused import, a file outside the touch list) sent a fresh Test for
# ever. `user`: the run stops and Lead tells the user (tampering, a changed plan or checks, a broken environment);
# `work`: Work fixes the code or its report; `test`: a fresh Test judges again. Order matters: the first match wins.
# A reason with no owner fails the self-tests (RefusalOwnerTests), so a new refusal can't be added without one.
REFUSAL_OWNERS = [
    (r"evidence: (the worktree no longer contains the base|\S+'s passed commit .* is no longer in the history)", "user"),
    (r"evidence: (deps\.txt changed after the spec|touch\.txt was edited by hand|running the checks changed|"
     r"dependency manifests changed but the spec declares|setup failed)", "user"),
    (r"evidence: (T\d+: )?(no Work report|Work's report|Work's facts report|commits that no task's try claims)", "report"),
    (r"evidence: ", "work"),
    (r"(evidence_sha256 doesn't match|\S+: raw output .* (is missing|changed after)|the evidence was made under a lock|"
     r"accept/ changed|accept\.lock|spec\.lock|run\.json|the helper's|evidence/\S+ was|extra tries for|"
     r"FAIL locks removed|the touch list's hash|checks\.json|no accept|.*(changed|deleted) outside the helper)", "user"),
    (r"(\S+: not met|\S+: claimed met, but the evidence shows exit|\S+ \(keep\) broke|"
     r"\S+ try \S+ already has a FAIL verdict)", "work"),
    (r"(field \S+ missing|verdict must be one of|no evidence file|evidence must be evidence/|evidence is for|"
     r"\S+ doesn't match the evidence|\S+: missing from the verdict|\S+: result must be one of|\S+ is locked as manual|"
     r"\S+: only criteria locked as manual|PASS with no criteria|\S+: met needs|PASS needs|PASS with items in missed|"
     r"review cites|evidence/\S+ has no seal|made under an earlier lock)", "test"),
]


def refusal_owner(reason: str) -> str | None:
    """Who can fix a refused verdict's reason: user, work, report (Work, its report only, no try) or test."""
    for pat, owner in REFUSAL_OWNERS:
        if re.match(pat, reason):
            return owner
    return None


def check_verdict(path: Path, rd: Path, root: Path, pair: tuple | None = None) -> dict:
    """Is this verdict valid, and does it still describe the code? Test judges; the evidence comes from the helper.
    `pair`: run.json and the seal as the caller already read them together (read_pair)."""
    pair = pair or read_pair(rd)
    meta, sealed, _ = pair
    reasons: list[str] = []
    data = read_json(path)
    if not isinstance(data, dict):
        return {"file": str(path), "verdict": None, "status": "invalid", "reasons": ["not a JSON object"]}
    verdict, task = data.get("verdict"), data.get("task")
    for key, typ in (("task", str), ("try", int), ("verdict", str), ("criteria", list), ("missed", list),
                     ("left_to_do", list)):
        if not isinstance(data.get(key), typ) or isinstance(data.get(key), bool) and typ is int:
            reasons.append(f"field {key} missing or not {typ.__name__}")
    if verdict not in VERDICTS:
        reasons.append(f"verdict must be one of {sorted(VERDICTS)}")
    ev, evf, earlier = None, None, False
    if verdict in ("PASS", "FAIL") and not reasons:
        evf = (rd / str(data.get("evidence", ""))).resolve()
        want = (rd / "evidence" / f"{task}-{data.get('try')}.json").resolve()
        if not data.get("evidence") or not evf.is_file():
            reasons.append("no evidence file: run `cupid verdict run <task>` and cite it (I3)")
        elif evf != want:  # only the helper's own record for this task and try counts, never a file elsewhere
            reasons.append(f"evidence must be evidence/{task}-{data.get('try')}.json, written by `cupid verdict run`")
        elif sha256_file(evf) != data.get("evidence_sha256"):
            reasons.append("evidence_sha256 doesn't match the evidence file (edited after the run?)")
        else:
            ev = read_json(evf, {}) or {}
            if ev.get("task") != task or ev.get("try") != data.get("try"):
                reasons.append(f"evidence is for {ev.get('task')} try {ev.get('try')}, not {task} try {data.get('try')}")
            for k in ("tree_hash", "accept_lock"):
                if k in data and data[k] != ev.get(k):
                    reasons.append(f"{k} doesn't match the evidence")
            for cid, c in (ev.get("checks") or {}).items():  # each raw .out file must be the one the helper hashed
                if not isinstance(c, dict) or "output" not in c:
                    continue
                outf = (evf.with_suffix("") / str(c["output"])).resolve()
                if not is_inside(outf, evf.with_suffix("")) or not outf.is_file():
                    reasons.append(f"{cid}: raw output file {c['output']} is missing")
                elif c.get("output_sha256") and sha256_file(outf) != c["output_sha256"]:
                    reasons.append(f"{cid}: raw output {c['output']} changed after the helper recorded it")
        acc = verify_accept(rd)
        if not acc["ok"]:
            reasons.append(acc["detail"])
        elif ev and ev.get("accept_lock") != acc["accept_lock"]:
            if ev.get("accept_lock") in earlier_locks(sealed):
                earlier = True  # sound when it was made; a re-lock (new criterion, revised plan) came after it
            else:
                reasons.append("the evidence was made under a lock of the checks this run never had")

    if verdict in ("PASS", "FAIL"):
        reasons += seal_problems(rd, cited={f"{task}-{data.get('try')}.json"}, pair=pair)
    if verdict == "PASS" and f"{task}-{data.get('try')}" in fail_locks(meta) | fail_locks(sealed):
        # Locked outcome: asking Test again until it says PASS is not a new try, under this lock or an earlier one.
        reasons.append(f"{task} try {data.get('try')} already has a FAIL verdict; it's locked. Work needs a new try")
    if earlier and not reasons:  # 0.8.0: it no longer blocks anything; only the run verdict, made now, decides
        return {"file": str(path), "verdict": verdict, "status": "superseded",
                "reasons": ["made under an earlier lock of the checks (they were re-locked since); the run verdict, "
                            "judged under the current lock, decides"]}
    if verdict == "PASS" and ev is not None and not reasons:
        try:
            spec = load_checks(rd)
        except ValueError as e:
            spec = {"checks": []}
            reasons.append(str(e))
        manual_ids = {c["id"] for c in spec["checks"] if "manual" in c}
        given = {c.get("id"): c for c in data["criteria"] if isinstance(c, dict)}
        need = required_criteria(rd, task, spec)
        screen_only = task != RUN_TASK and not need and bool(set(task_criteria(rd).get(task) or []) & screen_ids(spec))
        if not need and not screen_only:  # a task proven only by screen checks waits for the run verdict
            reasons.append("PASS with no criteria (empty evidence)")
        for cid in need:
            c = given.get(cid)
            if not c:
                reasons.append(f"{cid}: missing from the verdict")
                continue
            res = c.get("result")
            if res not in RESULTS:
                reasons.append(f"{cid}: result must be one of {sorted(RESULTS)}")
            elif cid in manual_ids:
                if res != "manual":
                    reasons.append(f"{cid} is locked as manual: result must be manual, the user checks it")
            elif res == "manual":
                reasons.append(f"{cid}: only criteria locked as manual can be manual; this one has a check")
            elif res == "not_met":
                reasons.append(f"{cid}: not met")
            else:
                rec = ev.get("checks", {}).get(cid) or {}
                exit_code = rec.get("exit")
                if exit_code != 0:
                    reasons.append(f"{cid}: claimed met, but the evidence shows exit {exit_code!r}")
                elif rec.get("output") and evf is not None:
                    raw = evf.with_suffix("") / rec["output"]
                    text = raw.read_bytes().decode("utf-8", "replace") if raw.is_file() else ""
                    proof = str(c.get("proof", "")).strip()
                    if text.strip() and (len(proof) < 4 or proof not in text):
                        reasons.append(f"{cid}: met needs \"proof\": a line copied from its check's output "
                                       f"(evidence/{evf.stem}/{rec['output']}), so a skipped or empty run can't count")
        for cid, r in ev.get("checks", {}).items():  # a keep check that broke is a regression, whatever the task
            if r.get("kind") == "keep" and r.get("exit") != 0 and cid not in need:
                reasons.append(f"{cid} (keep) broke: exit {r.get('exit')!r}")
        if not [c for c in need if c not in manual_ids] and not screen_only:
            reasons.append("PASS needs at least one criterion proven by a check")
        reasons += [f"evidence: {p}" for p in ev.get("problems", [])]
        # 0.9.0 (the real win-picker run: Test deleted an honest note to get its PASS through): a missed item that only
        # names manual criteria says what the spec already says, so it's fine; anything else is still a reason
        other = [m for m in data["missed"] if not (re.findall(r"\bC\d+\b", str(m)) and
                                                   set(re.findall(r"\bC\d+\b", str(m))) <= set(manual_ids))]
        if other:
            reasons.append("PASS with items in missed (a note about a manual criterion is fine there; anything else "
                           "that wasn't checked makes it a FAIL or BLOCKED): " + "; ".join(str(x)[:80] for x in other[:3]))
        review = data.get("review")
        cite = lambda r: re.fullmatch(r"(.+):(\d+)(?:-\d+)?", str(r.get("at", "")).strip().replace("\\", "/"))  # noqa: E731
        if not isinstance(review, list) or not review or not all(isinstance(r, dict) and cite(r) for r in review):
            reasons.append("PASS needs a diff review: a list of {claim, at: file:line} (file:10-15 is fine)")
        else:
            wt = tree_dir(rd, root)
            for r in review:  # a cited line has to exist in the judged commit: catches a made-up citation
                m = cite(r)
                fpath, line = re.sub(r"^\./", "", m.group(1)), m.group(2)
                shown = subprocess.run(["git", "show", f"{ev.get('head')}:{fpath}"], cwd=str(wt), capture_output=True)
                if shown.returncode != 0:
                    reasons.append(f"review cites {r['at']}, but {fpath} isn't in the judged commit")
                elif int(line) < 1 or int(line) > len(shown.stdout.decode("utf-8", "replace").splitlines()):
                    reasons.append(f"review cites {r['at']}, but {fpath} has no line {line}")

    status = "invalid" if reasons else "valid"
    if not reasons and ev is not None:  # staleness: does the verdict still describe the code?
        wt = tree_dir(rd, root)
        head = _git(["rev-parse", "HEAD"], cwd=wt, check=False)
        dirty = _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False)
        if ev.get("head") != head:
            if task != RUN_TASK and ev.get("head") and is_ancestor(ev["head"], head, wt):
                status, reasons = "superseded", ["later commits build on it; the run verdict decides"]
            else:
                status, reasons = "stale", [f"code changed since the verdict ({str(ev.get('head'))[:8]} vs {head[:8]})"]
        elif dirty:
            status, reasons = "stale", ["uncommitted changes in the tree"]
    return {"file": str(path), "verdict": verdict, "status": status, "reasons": reasons}


def note_locked(rd: Path, results: list[dict]) -> None:
    """Remember every valid FAIL verdict, so the same try can't later be rewritten as PASS."""
    fails = set()
    for r in results:
        if r["verdict"] == "FAIL" and r["status"] in ("valid", "superseded", "stale"):
            d = read_json(Path(r["file"]), {}) or {}
            fails.add(f"{d.get('task')}-{d.get('try')}")
    meta, sealed, why = read_pair(rd)
    if why and not fails or fails <= fail_locks(meta) == fail_locks(sealed):
        return  # nothing new, and no FAIL that only one of the two records has

    def add(m, s):
        one_sided = sorted(fail_locks(m) ^ fail_locks(s))
        if one_sided:
            add_log(m, f"FAIL locks only one record had, now in both: {', '.join(one_sided)}")
        s.setdefault("locked", {}).update({k: "FAIL" for k in fails})  # update_pair copies them to run.json
    update_pair(rd, add)


def reuse_candidate(root: Path, rd: Path) -> Path | None:
    """A PASS task verdict the run verdict can reuse: its evidence judged exactly the current tree under the
    current lock of the checks, it is still valid, and it covers every locked criterion. Else None."""
    wt = rd / "wt"
    if not wt.exists() or _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False):
        return None
    acc = verify_accept(rd)
    if not acc["ok"]:
        return None
    tree = _git(["rev-parse", "HEAD^{tree}"], cwd=wt, check=False)
    try:
        all_ids = set(required_criteria(rd, RUN_TASK, load_checks(rd)))
    except ValueError:
        return None
    pair = read_pair(rd)
    for task, f in sorted(latest_verdicts(rd).items()):
        if task == RUN_TASK:
            continue
        v = read_json(f, {}) or {}
        ev = read_json(rd / str(v.get("evidence", "")), {}) or {}
        covered = {c.get("id") for c in v.get("criteria", []) if isinstance(c, dict)}
        if (v.get("verdict") == "PASS" and ev.get("tree_hash") == tree and ev.get("accept_lock") == acc["accept_lock"]
                and all_ids <= covered and check_verdict(f, rd, root, pair)["status"] in ("valid", "superseded")):
            return f
    return None


def verdict_reuse(root: Path, rd: Path) -> int:
    """`cupid verdict reuse`: the run verdict without a fresh Test, only when nothing can have changed. The helper
    still runs every locked check on the final tree; the verdict is copied from the PASS that judged this exact
    tree and must pass `cupid verdict check` like any other. Any difference: a fresh Test judges."""
    src = reuse_candidate(root, rd)
    if not src:
        out({"reused": False, "detail": "no PASS verdict judged this exact tree under the current checks with every "
             f"criterion: start a fresh Test ({role_pick(root, 'test', size=run_size(rd))}) for the run verdict (cupid verdict run RUN)"})
        return 1
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        code = evidence_run(root, rd, RUN_TASK)
    n = run_try(rd, RUN_TASK)
    evf = rd / "evidence" / f"{RUN_TASK}-{n}.json"
    if code != 0 or not evf.exists():
        out({"reused": False, "detail": f"the helper's run of the checks failed: start a fresh Test ({role_pick(root, 'test', size=run_size(rd))})"})
        return 1
    v = read_json(src, {}) or {}
    ev = read_json(evf, {}) or {}
    v.update({"task": RUN_TASK, "try": n, "evidence": f"evidence/{evf.name}", "evidence_sha256": sha256_file(evf),
              "reused_from": f"verdict/{src.name}", "reused_because": "same tree and same locked checks"})
    for k in ("tree_hash", "accept_lock", "head"):
        if k in v:
            v[k] = ev.get(k)
    tmp = rd / "verdict" / f".{RUN_TASK}-{n}.reuse.json"
    write_json(tmp, v)
    res = check_verdict(tmp, rd, root)
    if res["status"] != "valid":
        os.replace(tmp, rd / "verdict" / f".{RUN_TASK}-{n}.reuse-refused.json")  # kept for the record, never used
        out({"reused": False, "detail": "the copied verdict didn't hold against a fresh run of the checks: "
             f"start a fresh Test ({role_pick(root, 'test', size=run_size(rd))})", "reasons": res["reasons"]})
        return 1
    final = rd / "verdict" / f"{RUN_TASK}-{n}.json"
    os.replace(tmp, final)
    log_step(rd, f"run verdict reused from {src.name}: same tree and checks")
    out({"reused": True, "verdict": f"verdict/{final.name}", "from": f"verdict/{src.name}",
         "next": "cupid verdict check"})
    return 0


def verdict_fix(p: Path) -> int:
    """Repair only the types and spelling of a verdict a model wrote ("2" for 2, "pass" for PASS, a string
    where a list goes). It never changes what the verdict says, so it needs no one's yes; check it afterwards."""
    data = read_json(p)
    if not isinstance(data, dict):
        die(f"{p.name} isn't a JSON object; that needs rewriting, not a fix")
    fixed = []

    def note(k, old, new):
        if old != new:
            fixed.append(f"{k}: {json.dumps(old)} -> {json.dumps(new)}")
        return new
    if isinstance(data.get("try"), str) and data["try"].strip().isdigit():
        data["try"] = note("try", data["try"], int(data["try"].strip()))
    if isinstance(data.get("verdict"), str) and data["verdict"].strip().upper() in VERDICTS:
        data["verdict"] = note("verdict", data["verdict"], data["verdict"].strip().upper())
    if isinstance(data.get("task"), str):
        data["task"] = note("task", data["task"], data["task"].strip().upper())
    for k in ("criteria", "missed", "left_to_do", "review"):
        v = data.get(k)
        if v is None and k != "review":
            data[k] = note(k, v, [])
        elif isinstance(v, (str, dict)) and v != "":
            data[k] = note(k, v, [v])
        elif v == "":
            data[k] = note(k, v, [])
    for c in data.get("criteria") or []:
        if isinstance(c, dict) and isinstance(c.get("result"), str):
            r = c["result"].strip().lower().replace(" ", "_").replace("-", "_")
            if r in RESULTS:
                c["result"] = note(f"{c.get('id')} result", c["result"], r)
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            c["id"] = note("criterion id", c["id"], c["id"].strip().upper())
    if fixed:
        write_json(p, data)
    out({"fixed": fixed, "next": f"cupid verdict check {p}"})
    return 0


def cmd_verdict(a) -> int:
    root = project_root()
    rd = active_run(root)
    if a.action == "reuse":
        if not rd:
            die("no active run")
        return verdict_reuse(root, rd)
    if a.action == "fix":
        if not a.file:
            die("give the verdict file: cupid verdict fix verdict/T1-1.json", 2)
        return verdict_fix(Path(a.file).resolve())
    if a.action == "run":
        if not rd:
            die("no active run")
        if not a.file:
            die("give the task: cupid verdict run T1 (or RUN for the final run verdict)", 2)
        return evidence_run(root, rd, a.file)
    if a.file:
        p = Path(a.file).resolve()
        rd = rd or p.parent.parent
        results = [check_verdict(p, rd, root)]
        note_locked(rd, results)
        ok = results[0]["status"] in ("valid", "superseded")
        out({"ok": ok, "results": results})
        return 0 if ok else 1
    if not rd:
        die("no active run")
    lv = latest_verdicts(rd)
    results = [check_verdict(f, rd, root) for t, f in sorted(lv.items())]
    note_locked(rd, results)
    run = next((r for r in results if Path(r["file"]).name.startswith(f"{RUN_TASK}-")), None)
    verified = bool(run and run["status"] == "valid" and run["verdict"] == "PASS")
    gaps = untested(rd, root)
    detail = ("checks passed: the run verdict is a valid PASS for the current tree" + untested_text(gaps) if verified
              else "checks not passed: " + ("no run verdict yet" if not run else
                                            f"run verdict is {run['verdict']} ({run['status']})"))
    out({"ok": verified, "detail": detail, "untested": gaps, "results": results})
    return 0 if verified else 1
