"""The plan: the form Brain fills in, what the program checks before the user sees it, and how the user sees it."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import screen
import tools
from store import WINDOWS, cap, claude_home, git, head, held_back, load_record, longest_answer, model_for, one_answer, sha

TEXT = {"type": "string"}
LIST = {"type": "array", "items": TEXT}


def form(props: dict, optional: tuple = ()) -> dict:
    return {"type": "object", "properties": props, "required": [k for k in props if k not in optional],
            "additionalProperties": False}


SCHEMA = form({
    "name": TEXT, "summary": TEXT,
    "kind": {"enum": ["window", "web", "cli", "library", "change"]},
    "start": TEXT,
    "running": form({"window": TEXT, "url": TEXT, "file": TEXT, "text": TEXT}, ("window", "url", "file", "text")),
    "shortcut": TEXT, "opens": LIST, "how_to_use": TEXT,
    "criteria": {"type": "array", "items": form({
        "id": TEXT, "text": TEXT, "core": {"type": "boolean"}, "manual": TEXT}, ("core", "manual"))},
    "tasks": {"type": "array", "items": form({"id": TEXT, "title": TEXT, "do": TEXT, "criteria": LIST})},
    "contract": LIST, "look": LIST, "sketch": TEXT, "files": LIST, "old_tests": LIST,
    "programs": {**LIST, "description": "command names only, like python3 or node; nothing else in the text"}, "installs": LIST, "prepare": LIST,
    "skills": LIST, "you_do": LIST, "not_now": LIST, "risks": LIST,
})

# Reasons to call something manual that don't hold: drive.py can start the app, press keys and see windows.
CAN_TRY = re.compile(r"\b(screen|window|display|gui|visual|look|see|key|keyboard|shortcut|hotkey|press|click|person|human|"
                     r"manual|by hand)\b", re.I)
START_FILE = (".cmd", ".bat", ".exe", ".lnk") if WINDOWS else (".sh", ".desktop")


def tracked_files(root: Path) -> list[str]:
    if head(root):
        return git(root, "ls-files", check=False).splitlines()
    found = []  # no git yet, like after the light road
    for folder, names, files in os.walk(root):
        names[:] = [n for n in names if n not in (".git", ".cupid", "node_modules", ".venv", "__pycache__")]
        found += [(Path(folder) / f).relative_to(root).as_posix() for f in files]
        if len(found) > 5000:
            break
    return found


CODE = {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".c", ".cpp", ".h", ".rb", ".php",
        ".ps1", ".sh", ".lua", ".swift"}


def has_code(root: Path) -> bool:
    return any(Path(f).suffix.lower() in CODE for f in tracked_files(root))


def skills_here(root: Path) -> dict[str, tuple[Path, str]]:
    """The Claude Code skills in this project and in the user's own folder: {name: (its page, what it's for)}. The project's win."""
    found = {}
    for home in (claude_home() / "skills", root / ".claude" / "skills"):
        for page in sorted(home.glob("*/SKILL.md")):
            said = re.search(r"^description:\s*(.+)$", page.read_text(encoding="utf-8", errors="replace"), re.M)
            found[page.parent.name] = page, said.group(1).strip("\"' ")[:160] if said else ""
    return found


PART = {**SCHEMA, "required": []}  # a correction: only the parts of the plan that change


def tidy(plan: dict) -> dict:
    """Slips in the bookkeeping that have one right answer, so no model is paid to write the plan again for them."""
    fine = all(re.fullmatch(r"C\d+", c["id"]) for c in plan["criteria"])
    ids = {c["id"]: c["id"] if fine else f"C{n}" for n, c in enumerate(plan["criteria"], 1)}
    if len(ids) == len(plan["criteria"]):  # with a repeat nobody can say which one was meant
        for c in plan["criteria"]:
            c["id"] = ids[c["id"]]
        for n, t in enumerate(plan["tasks"], 1):
            t.update(id=f"T{n}", criteria=[ids[i] for i in t["criteria"] if i in ids])
        if len(plan["tasks"]) == 1:  # one task makes all of it true
            plan["tasks"][0]["criteria"] = list(ids.values())
    if len(plan["criteria"]) == 1:
        plan["criteria"][0]["core"] = True
    # "python3 (3.8 or newer)": the command is the first word, the rest is a remark
    plan["programs"] = list(dict.fromkeys(re.split(r"[\s(,;:]", p.strip())[0].lower() if re.match(r"\w[\w.+-]*[\s(,;:]", p.strip()) else p for p in plan["programs"]))
    return plan


def problems(plan: dict, root: Path) -> list[str]:
    """What Brain has to fix before anybody else looks at the plan. Only things a program can be sure of."""
    bad, new, kind = [], not has_code(root), plan["kind"]
    ids = [c["id"] for c in plan["criteria"]]
    auto = {c["id"] for c in plan["criteria"] if not c.get("manual")}
    if not ids or len(set(ids)) != len(ids) or any(not re.fullmatch(r"C\d+", i) for i in ids):
        bad.append("criteria need ids C1, C2, ... with no repeats")
    if not plan["tasks"] or [t["id"] for t in plan["tasks"]] != [f"T{n + 1}" for n in range(len(plan["tasks"]))]:
        bad.append("tasks need ids T1, T2, ... in the order they're built")
    for t in plan["tasks"]:
        if not set(t["criteria"]) <= set(ids):
            bad.append(f"{t['id']} names a criterion that isn't in the list")
        elif not set(t["criteria"]) & auto:
            bad.append(f"{t['id']} has no criterion a check can prove: join it with another task or give it one")
    unused = set(ids) - {i for t in plan["tasks"] for i in t["criteria"]}
    if unused:
        bad.append(f"no task makes {', '.join(sorted(unused))} true")
    if new and (len(plan["tasks"]) > 3 or len(ids) > 6):
        bad.append("this is a new app: plan only the smallest thing the user can use (at most 3 tasks and 6 criteria) and put "
                   "the rest in not_now")

    cores = [c for c in plan["criteria"] if c.get("core")]
    if len(cores) != 1:
        bad.append("mark exactly one criterion as core: the one thing the user will do with this")
    elif cores[0].get("manual") and CAN_TRY.search(cores[0]["manual"]):
        bad.append(f"{cores[0]['id']} is the core use and is marked manual, but a check here can start the app, press keys and "
                   "see windows. Manual is only for what no program can do (a sign-in, a phone, paid hardware)")

    start, sign = plan["start"].strip(), {k: v for k, v in plan["running"].items() if v}
    if kind in ("window", "web"):
        if not start.lower().endswith(START_FILE) or " " in start or Path(start).is_absolute() or ".." in start:
            bad.append(f"start must be one file in the project that the user double-clicks ({' or '.join(START_FILE)}), "
                       "built like the rest, never a command to type")
        if kind == "window" and not sign.get("window") and not (sign.get("file") and sign.get("text")):
            bad.append("running needs the window title that shows the app is ready (an app that waits in the background shows a "
                       "short notice window), or a file and the text it writes there")
        if kind == "web" and not re.match(r"http://(localhost|127\.0\.0\.1):\d+", sign.get("url", "")):
            bad.append("running needs the page's address, like http://127.0.0.1:8123/")
        if kind == "window" and screen.trouble():
            bad.append(f"a window app can't be tried on this computer: {screen.trouble()}. Say so in risks and plan another kind, "
                       "or name what the user has to install in you_do")
    if kind in ("window", "web") and new and not plan.get("look"):
        bad.append("look is empty: people will see this. Say what a picture of it has to show")
    if re.search(r"<script|\bon\w+\s*=|https?://|url\(|@import|<iframe|<object|<embed", plan.get("sketch", ""), re.I):
        bad.append("sketch has to be one still page: no scripts and nothing loaded from anywhere")
    if kind == "cli" and not start:
        bad.append("start must be the command the user types, without its arguments")
    if plan["shortcut"]:
        try:
            app = load_record(root).get("app") or {}  # the copy of this very app that's running for the user may hold it
            ours = any(screen.born(p) == b for p, b in zip(app.get("pids", []), app.get("born", [])))
            if not ours and screen.shortcut_taken(plan["shortcut"]):
                bad.append(f"{plan['shortcut']} is already used by another program on this computer: pick another shortcut")
        except ValueError as e:
            bad.append(str(e))

    skills = skills_here(root)
    bad += [f"there's no skill called {s!r} here. There is: {', '.join(skills) or 'none'}" for s in plan["skills"] if s not in skills]
    if not plan["files"]:
        bad.append("files must list what Work may create or change")
    for f in plan["files"]:
        if f.startswith(("/", "~")) or ".." in f or re.match(r"[A-Za-z]:", f) or f.strip("./*") in ("", ".git", ".cupid"):
            bad.append(f"files: {f!r} has to be a file or folder inside the project, not the whole project")
    covered = " ".join(plan["installs"] + plan["you_do"]).lower()
    for p in plan["programs"]:
        if not re.fullmatch(r"[\w.+-]+", p):
            bad.append(f"programs holds only command names, like python3: {p[:60]!r} isn't one. Put remarks in risks")
        elif not shutil.which(p) and p.lower() not in covered:
            bad.append(f"the plan needs {p}, which isn't on this computer: use something that is, or list it in you_do")
    if plan["prepare"] and not plan["installs"]:
        bad.append("prepare installs things, so installs has to name them for the user")
    for test in plan["old_tests"]:
        if new:
            bad.append(f"old_tests: there's no code yet, so {test!r} can't be an existing test. Leave it empty")
    return bad


def machine() -> str:
    """What's on this computer, looked up now, so Brain plans for the real one instead of guessing."""
    def says(*cmd: str) -> str:
        try:
            r = subprocess.run([shutil.which(cmd[0]) or cmd[0], *cmd[1:]], capture_output=True, text=True, errors="replace", timeout=20)
            return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else ""
        except (OSError, IndexError, subprocess.TimeoutExpired):
            return ""
    names = ["python", "py", "powershell", "node", "dotnet", "go", "cargo"] if WINDOWS else ["python3", "bash", "node", "go", "cargo"]
    here = [f"{n} ({says(n, '--version') or 'version unknown'})" if n != "powershell" else n for n in names if shutil.which(n)]
    python = next((n for n in ("python3", "python", "py") if says(n, "--version")), "")
    if python:
        here.append(f"{python} can open windows with tkinter: {'yes' if says(python, '-c', 'import tkinter; print(1)') else 'NO'}")
    screens = screen.trouble()
    return f"On this computer: {'; '.join(here)}. Missing: {', '.join(n for n in names if not shutil.which(n)) or 'none of the usual'}. " \
           f"Trying window apps here: {'no, ' + screens if screens else 'yes'}."


def allowed(path: str, plan: dict) -> bool:
    """Whether a changed file is one the plan names (a file, a folder, or a pattern)."""
    from fnmatch import fnmatch
    for f in plan["files"]:
        f = f.replace("\\", "/")
        f = f[2:] if f.startswith("./") else f
        if path == f or path.startswith(f.rstrip("/") + "/") or fnmatch(path, f.replace("**/", "*")):
            return True
    return False


def plan_hash(plan: dict) -> str:
    return sha(repr(sorted(plan.items())))[:16]


def over(root: Path) -> str:
    most = 0
    for role in ("brain", "work", "test"):
        model, effort = model_for(root, role)
        longest = longest_answer(role, model, effort, cap(root))
        most = max(most, one_answer(model, longest) - held_back(model, longest, cap(root)))
    return f". One last long answer could still pass that by up to ${most:.2f}" if most > 0.005 else ""


def show(plan: dict, root: Path, gaps: list[str], sketch: str = "") -> str:
    """The one screen the user says yes to. The program writes it, so it always names everything the yes covers."""
    out = [f"**{plan['name']}**: {plan['summary']}", "", "It counts as working when:"]
    for c in plan["criteria"]:
        note = f" (nobody tries this for you: {c['manual']})" if c.get("manual") else \
            " (tried for real, the way you'll use it)" if c.get("core") else ""
        out.append(f"- {c['text']}{note}")
    if plan.get("look"):
        out += ["", "It should look like this: " + "; ".join(plan["look"])]
    if plan.get("sketch"):
        out.append(f"A sketch of it: {sketch}" if sketch else "A sketch of it is in the plan's folder.")
    if plan["not_now"]:
        out += ["", "Not in this one: " + "; ".join(plan["not_now"])]
    if plan["you_do"]:
        out += ["", "You'd still have to do yourself:", *[f"- {s}" for s in plan["you_do"]]]
    if plan["risks"] or gaps:
        out += ["", "Could go wrong: " + "; ".join(plan["risks"] + gaps)]
    if plan["skills"]:
        out += ["", "Work reads your skills first: " + ", ".join(plan["skills"])]
    out += ["", "Your yes covers all of this:"]
    where = f"- work in `{root}`"
    if not head(root):
        where += ", starting git there with a first commit" + (" of the files that are in it now" if any(
            p.name not in (".cupid", ".git") for p in root.iterdir()) else "")
    out.append(where + ", and merging the result into your branch once it passes")
    out.append("- changing only: " + ", ".join(f"`{f}`" for f in plan["files"]))
    missing = [t for t in tools.wanted(root, has_code(root)) if not tools.found(t) and tools.command(t)]
    installs = plan["installs"] + [f"{t} ({tools.WHAT[t]}), with `{tools.command(t)}`" for t in missing]
    out.append("- installing: " + ("; ".join(installs) if installs else "nothing"))
    who = ", ".join(f"{role.capitalize()} on {' '.join(x for x in model_for(root, role) if x)}" for role in ("work", "test"))
    out.append(f"- {who} run commands on this computer without asking you each time. Claude Code's auto mode screens "
               "them; it isn't a wall")
    out.append(f"- at most ${cap(root):.2f} for everyone but me, at list price, for the whole run (on a plan it comes out of your limits)" + over(root))
    if plan["kind"] == "window":
        out.append("- your screen and keyboard twice, for up to a minute: early on to try the checks, and near the end to try "
                   "the app. Please don't type then")
    if plan["kind"] in ("window", "web"):
        out.append("- starting it for you when it's done")
    return "\n".join(out)
