"""The locked checks: written by Test, held in memory by the program, run by the program, never by a role."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import screen
from roles import wait_for
from store import PLUGIN, Stop, remove_tree, retry, sha

# Read once at the start: an update of the plugin while a run is going changes nothing for that run.
OWN = {n: (PLUGIN / "lib" / n).read_bytes() for n in ("drive.py", "screen.py")}
SECONDS = 180  # one check
# What a check gets from the environment: enough to find programs and the screen, not the session's keys and tokens.
PASS_ON = re.compile(r"PATH|PATHEXT|HOME|USER(NAME|PROFILE|DOMAIN)?|LOGNAME|SHELL|TERM|LANG(UAGE)?|LC_\w+|XDG_\w+|TZ|TE?MP(DIR)?|"
                     r"SYSTEM(ROOT|DRIVE)|WINDIR|COMSPEC|(LOCAL)?APPDATA|PROGRAM\w+|PROGRAMFILES.*|COMMONPROGRAMFILES|HOME(DRIVE|PATH)|"
                     r"NUMBER_OF_PROCESSORS|PROCESSOR_ARCHITECTURE|OS|VIRTUAL_ENV|CONDA_\w+|NVM_\w+|PNPM_HOME|GO(PATH|ROOT|CACHE|MODCACHE)|"
                     r"CARGO_HOME|RUSTUP_HOME|JAVA_HOME|DOTNET_ROOT|GEM_\w+|DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|DBUS_SESSION_BUS_ADDRESS|"
                     r"SSL_CERT_\w+|HTTPS?_PROXY|NO_PROXY", re.I)
# Starting programs or pressing keys any other way than through drive.py could reach another program.
BYPASS = re.compile(r"xdotool|ydotool|wtype|xdg-open|gtk-launch|gio open|SendKeys|SendInput|keybd_event|mouse_event|pyautogui|"
                    r"pynput|startfile|ShellExecute|Start-Process|webbrowser|explorer(\.exe)?\b|osascript|^\s*(import|from) screen\b|"
                    r"os\.system|os\.popen", re.I | re.M)
WORK_TEST = re.compile(r"(^|[\"'/\\ ])(tests?[/\\][\w./\\-]+|test_\w+\.(?:py|m?js|tsx?|go|rb|rs|sh|ps1|lua|php)\b|[\w-]+[._-](test|spec)s?\.\w+)")


def own_home(home: Path) -> dict:
    """An empty home, and an empty place for temporary files, for the app while it's tried, so it can't write into the user's own notes or settings. What's installed there is
    still found. (An app that asks Windows for %APPDATA% still gets the real one: programs and the Start menu live there.)"""
    for place in ("Desktop", "Documents", "Downloads", "AppData/Local/Temp", "AppData/Roaming") if os.name == "nt" else (".",):
        (home / place).mkdir(parents=True, exist_ok=True)  # Notepad crashes in a home without them
    (home / "tmp").mkdir()
    real, env = Path.home(), {"HOME": str(home), "USERPROFILE": str(home), **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(home / "tmp"))}
    for name, place in (("XAUTHORITY", ".Xauthority"), ("PYTHONUSERBASE", ".local"), ("CARGO_HOME", ".cargo"), ("RUSTUP_HOME", ".rustup")):
        if name not in os.environ and (real / place).exists() and (name != "PYTHONUSERBASE" or os.name != "nt"):
            env[name] = str(real / place)
    return env


class Fresh:
    """Puts a folder back as it was between two tries, so notes one check typed aren't there for the next."""
    LEAVE = {".git", "node_modules", ".venv"}  # big, and not where an app keeps its data

    def __init__(self, tree: Path, keep: Path):
        self.tree, self.keep = tree, keep
        for f in self._files():
            (keep / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tree / f, keep / f)
        self.files, self.folders = self._files(), self._folders()

    def _folders(self) -> set[Path]:
        found = set()
        for folder, names, _ in os.walk(self.tree):
            names[:] = [n for n in names if n not in self.LEAVE]
            found |= {(Path(folder) / n).relative_to(self.tree) for n in names}
        return found

    def _files(self) -> dict[Path, tuple]:
        found = {}
        for folder, names, files in os.walk(self.tree):
            names[:] = [n for n in names if n not in self.LEAVE]
            for f in (Path(folder) / n for n in files if n not in self.LEAVE):
                found[f.relative_to(self.tree)] = (f.stat().st_mtime_ns, f.stat().st_size) if f.is_file() else ()
        return found

    def again(self) -> None:
        now = self._files()
        for f in now.keys() - self.files.keys():
            retry(lambda: (self.tree / f).unlink())
        for d in sorted(self._folders() - self.folders, reverse=True):  # an app may take its folder for a sign that its file is there too
            retry(lambda: (self.tree / d).unlink() if (self.tree / d).is_symlink() else remove_tree(self.tree / d))
        for d in sorted(self.folders):
            (self.tree / d).mkdir(parents=True, exist_ok=True)
        for f, was in self.files.items():
            if was and now.get(f) != was:
                (self.tree / f).parent.mkdir(parents=True, exist_ok=True)
                retry(lambda: shutil.copy2(self.keep / f, self.tree / f))


class Checks:
    def __init__(self, folder: Path):
        """Read once. From here on only this copy counts, whatever happens to the folder."""
        self.files = {f.relative_to(folder).as_posix(): f.read_bytes() for f in sorted(folder.rglob("*"))
                      if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc"}
        self.ids = sorted((n[:-3] for n in self.files if re.fullmatch(r"C\d+\.py", n)), key=lambda c: int(c[1:]))

    def write_back(self, folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)
        for name, body in self.files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(body)

    def hash(self) -> str:
        return sha(b"".join(n.encode() + b"\0" + b for n, b in sorted(self.files.items())))[:16]

    def problems(self, plan: dict, existing: list[str]) -> list[str]:
        """What a check may not be, found by reading it, before any of it runs."""
        bad = []
        auto = [c["id"] for c in plan["criteria"] if not c.get("manual")]
        core = next((c["id"] for c in plan["criteria"] if c.get("core") and not c.get("manual")), None)
        for c in auto:
            if c not in self.ids:
                bad.append(f"{c}.py is missing: every criterion that isn't manual needs its own check file")
        bad += [f"{c}.py checks a criterion the plan doesn't have (or calls manual)" for c in self.ids if c not in auto]
        for name, body in self.files.items():
            text = body.decode("utf-8", "replace")
            if name in OWN:
                bad.append(f"{name} is the program's own file: remove it from the checks folder")
                continue
            hit = BYPASS.search(text)
            if hit:
                bad.append(f"{name} uses {hit.group(0).strip()!r}: start the app and press keys only through drive.py")
            for m in WORK_TEST.finditer(text):
                if m.group(2).replace("\\", "/") not in existing:
                    bad.append(f"{name} mentions {m.group(2)}, which looks like a test Work would write: check the app itself")
            try:
                compile(text, name, "exec") if name.endswith(".py") else None
            except SyntaxError as e:
                bad.append(f"{name} isn't valid Python: {e}")
        if core in self.ids and plan["kind"] != "library" and plan["start"] and not starts_the_app(
                self.files[f"{core}.py"].decode("utf-8", "replace")):
            bad.append(f"{core} is the core use, so {core}.py has to use the app for real: drive.start() or drive.run()")
        return bad

    def on_screen(self, plan: dict) -> list[str]:
        return [c for c in self.ids if plan["kind"] == "window" and b"drive.start" in self.files[f"{c}.py"]]

    def run(self, ids: list[str], tree: Path, plan: dict, out: Path, tick) -> dict[str, dict]:
        """Run these checks in this tree from a fresh copy. {id: {"ok", "tail", "log"}}, from the exit code only."""
        results = {}
        shutil.rmtree(out, ignore_errors=True)  # only this run's output and pictures
        out.mkdir(parents=True, exist_ok=True)
        tmp, keep = tempfile.mkdtemp(prefix="cupid-checks-"), tempfile.mkdtemp(prefix="cupid-keep-")
        try:
            for name, body in self.files.items():
                (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / name).write_bytes(body)
            for own in OWN:
                (Path(tmp) / own).write_bytes(OWN[own])
            env = {k: v for k, v in os.environ.items() if PASS_ON.fullmatch(k)}
            env.update(CUPID_PLAN=json.dumps(plan), CUPID_OUT=str(out), PYTHONPATH=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                       PYTHONUNBUFFERED="1")
            # A window app is also started minimized on Windows: that's how a shortcut or the taskbar may start it,
            # and it's how the first real app broke.
            screen_ids, starts = self.on_screen(plan), ["normal", "minimized"] if os.name == "nt" else ["normal"]
            (Path(keep) / "files").mkdir()
            fresh = Fresh(tree, Path(keep) / "files")
            for c in ids:
                for how in starts if c in screen_ids else ["normal"]:
                    home = own_home(Path(tempfile.mkdtemp(dir=keep)) / "home")  # a new one for every start
                    results[c] = self._one(c, how, Path(tmp), tree, {**env, **home}, out, tick)
                    fresh.again()
                    if not results[c]["ok"]:
                        break
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(keep, ignore_errors=True)
        return results

    def _one(self, c: str, how: str, tmp: Path, tree: Path, env: dict, out: Path, tick) -> dict:
        log, app = out / f"{c}{'' if how == 'normal' else '-' + how}.txt", uuid.uuid4().hex
        fence = screen.Fence()
        with open(log, "wb") as f:
            p = subprocess.Popen([sys.executable, "-B", str(tmp / f"{c}.py")], cwd=tree, env={**env, "CUPID_START": how, "CUPID_APP": app},
                                 stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
            fence.around(p)
            try:
                in_time = wait_for(p, SECONDS, tick)
            finally:  # a check that's cut off can't close the app it started
                left = out / f"{app}.pids"  # only on Windows
                for one in left.read_text().split() if left.is_file() else ():
                    pid, born = map(int, one.split(":"))
                    screen.BORN[pid] = born
                    screen.kill({pid})
                screen.kill(screen.processes_of(app, set())) if os.name != "nt" else None
                fence.clear()
        text = log.read_text(encoding="utf-8", errors="replace") + ("" if in_time else f"\nstopped after {SECONDS} s")
        return {"ok": in_time and p.returncode == 0, "log": str(log),
                "tail": (f"(started {how}) " if how != "normal" else "") + "\n".join(text.strip().splitlines()[-60:])}


def starts_the_app(code: str) -> bool:
    """It really calls drive.start() or drive.run(). The words in a comment or a text start nothing."""
    try:
        calls = [n.func for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Call)]
    except (SyntaxError, ValueError):
        return False
    return any(isinstance(f, ast.Attribute) and f.attr in ("start", "run") and isinstance(f.value, ast.Name) and f.value.id == "drive" for f in calls)


def run_command(cmd: str, cwd: Path, log: Path, tick) -> dict:
    """A command from the plan the user agreed to (an existing test, an install step), in the shell its author expects."""
    log.parent.mkdir(parents=True, exist_ok=True)
    argv: list[str] | str = cmd
    if os.name == "nt":
        git = shutil.which("git")
        # git is in cmd, bin or mingw64/bin, depending on who asks; bash is in Git's own bin. Never System32's, that's WSL's
        beside = [p / "bin" / "bash.exe" for p in list(Path(git).resolve().parents)[:4]] if git else []
        bash = next((str(b) for b in [Path(os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", "-")), *beside] if b.is_file()), None)
        if not bash:
            raise Stop("I can't find Git Bash on this computer, and the plan's commands are run with it.")
        argv = [bash, "-c", cmd]
    fence = screen.Fence()
    with open(log, "wb") as f:
        p = subprocess.Popen(argv, shell=isinstance(argv, str), cwd=cwd, stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
        fence.around(p)
        try:
            in_time = wait_for(p, 900, tick)
        finally:
            fence.clear()
    return {"ok": in_time and p.returncode == 0, "log": str(log),
            "tail": "\n".join(log.read_text(errors="replace").strip().splitlines()[-60:])}
