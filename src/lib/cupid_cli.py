"""Cupid.js helper: `cupid lock`, `cupid verdict check`, `cupid state`, `cupid tidy`, `cupid local`.

Standard library only, so it runs anywhere Claude Code runs Python. The hooks in
src/hooks/hooks.json also call into this file through `cupid hook <name>`.

Exit codes: 0 ok, 1 check failed, 2 blocked (hooks only) or bad usage.
"""
from __future__ import annotations

import argparse
import atexit
import datetime as _dt
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import sys
import time
from contextlib import contextmanager
import urllib.error
import urllib.request
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

if __name__ == "__main__":  # run as a script: cupid_verdict, cupid_hooks and cupid_doctor import this very module
    sys.modules.setdefault("cupid_cli", sys.modules[__name__])

VERDICTS = {"PASS", "FAIL", "SPEC_GAP", "BLOCKED"}
RESULTS = {"met", "not_met", "manual"}
CHECK_KINDS = {"change", "keep"}  # change: fails on the base tree, passes after. keep: passes on both.
RUN_TASK = "RUN"  # the run verdict: every locked check against the final tree; the only gate to merge
DEFAULT_TIMEOUT = 600
DEFAULT_STALE_HOURS = 12
TAIL_LINES = 15
# Dependency manifests: a change to one needs a declared dependency in deps.txt (spec 4.2).
MANIFESTS = {
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "requirements.txt", "pyproject.toml",
    "poetry.lock", "uv.lock", "Pipfile", "Pipfile.lock", "setup.py", "setup.cfg", "Cargo.toml", "Cargo.lock",
    "go.mod", "go.sum", "Gemfile", "Gemfile.lock", "composer.json", "composer.lock", "pom.xml", "build.gradle",
}
ROLES = {"brain", "work", "test", "digger"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SPEC_FIRST_LINE = "Requires /js:exec"

# Commands that never exercise a change (spec section 6: "never counts as proof").
TRIVIAL_CHECK = re.compile(
    r"""^\s*(
        true | : | exit(\s+0)? | echo(\s.*)? | printf(\s.*)? |
        (py|python3?)(\s+-3)?\s+-c\s+(?P<q1>['"]?)(\s*(pass|import\s+(sys|os|re|json|math)(\s*,\s*(sys|os|re|json|math))*)?\s*;?)*\s*(?P=q1) |
        node\s+-e\s+(?P<q2>['"])[\s;]*(?P=q2)
    )\s*;?\s*$""",
    re.VERBOSE,
)  # a blocklist always has holes; red-first (a change check must fail on the base tree) is the real catch

# File names that only Cupid's roles write; outside Cupid's folders they are strays.
CUPID_FILE_NAMES = {
    "lessons.md", "brief.md", "notes.md", "think.md", "spec.md", "tasks.md", "touch.txt", "skills.txt", "deps.txt",
    "ledger.md", "summary.md", "incident.md", "report.md", "accept.lock", "spec.lock",
}
LOG_PATTERNS = ["*.log", "verdict*.json", "cupid-*"]
# Names only Cupid ever writes; tidy moves these to the trash when found outside Cupid's folders, unless git tracks
# them. Cupid writes no `cupid-*` file into a project, so one of those is only listed (0.9.1).
STRAY_NAMES = {"accept.lock", "spec.lock"}


# ---------------------------------------------------------------- paths


def project_root(start: Path | None = None) -> Path:
    for var in ("CUPID_PROJECT_DIR", "CLAUDE_PROJECT_DIR"):
        if os.environ.get(var):
            return Path(os.environ[var]).resolve()
    here = (start or Path.cwd()).resolve()
    for p in [here, *here.parents]:
        if (p / ".cupid").is_dir():
            return p
    top = _git(["rev-parse", "--show-toplevel"], cwd=here, check=False)
    return Path(top).resolve() if top else here


def _installed_layout() -> tuple[Path, str] | None:
    """(plugins folder, plugin id) when this file runs from an installed copy:
    <plugins>/cache/<marketplace>/<name>/<version>/lib/cupid_cli.py. None for a --plugin-dir or dev copy.
    The `cache` folder is looked for among the parents rather than at a fixed depth, and the plugins folder must
    look like Claude Code's (installed_plugins.json or known_marketplaces.json), so a folder that only happens to be
    called cache doesn't count."""
    here = Path(__file__).resolve().parent.parent  # the plugin's own folder (the version folder when installed)
    parts = [here, *here.parents]
    for i, p in enumerate(parts):
        if p.name == "cache" and i >= 2:
            plugins = p.parent
            if any((plugins / n).exists() for n in ("installed_plugins.json", "known_marketplaces.json")) or i == 3:
                name, market = parts[i - 2].name, parts[i - 1].name
                return plugins, f"{name}@{market}"
    return None


DEV_POINTERS = ".dev-data-dirs.json"  # in the default data folder: plugin folder -> the data folder its hooks got


def _dev_pointer(plugin_root: Path, record: Path | None = None) -> Path | None:
    """A --plugin-dir copy: hooks get CLAUDE_PLUGIN_DATA and the Bash tool doesn't, so the hooks leave a note of
    that folder and the helper run from Bash reads it, and both use one folder."""
    f = Path.home() / ".claude" / "plugins" / "data" / "js" / DEV_POINTERS
    known = read_json(f, {}) or {}
    if record is not None:
        if known.get(str(plugin_root)) != str(record):
            known[str(plugin_root)] = str(record)
            try:
                write_json(f, known)
            except OSError:
                pass
        return record
    v = known.get(str(plugin_root))
    return Path(v) if v else None


def base_data_dir() -> Path:
    """Where Cupid's global settings.json lives: the plugin's data folder (or CUPID_DATA_DIR).
    Hooks get CLAUDE_PLUGIN_DATA, but the Bash tool doesn't (docs), so both derive the same folder from where the
    installed plugin lives: ~/.claude/plugins/data/<id>, id = name@marketplace with other characters as '-'."""
    if os.environ.get("CUPID_DATA_DIR"):
        return Path(os.environ["CUPID_DATA_DIR"]).expanduser().resolve()
    lay = _installed_layout()
    if lay:
        new = (lay[0] / "data" / re.sub(r"[^A-Za-z0-9_-]", "-", lay[1])).resolve()
        _adopt_old_data(new, (lay[0] / "data" / "js").resolve())
        return new
    plugin_root = Path(__file__).resolve().parent.parent
    if os.environ.get("CLAUDE_PLUGIN_DATA"):  # a --plugin-dir copy run from a hook
        return _dev_pointer(plugin_root, Path(os.environ["CLAUDE_PLUGIN_DATA"]).expanduser().resolve())
    return _dev_pointer(plugin_root) or (Path.home() / ".claude" / "plugins" / "data" / "js").resolve()


def _adopt_old_data(new: Path, old: Path) -> None:
    """Up to 0.4.1 the helper run from Bash kept settings in data/js while hooks used data/<id>. Copy the old
    folder's files across once, never overwriting, and leave the old copy in place."""
    marker = new / ".adopted-from-js"
    if marker.exists() or old == new or not old.is_dir():
        return
    try:
        for f in old.rglob("*"):
            dest = new / f.relative_to(old)
            if f.is_file() and not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
        new.mkdir(parents=True, exist_ok=True)
        marker.write_text(f"copied from {old}\n", encoding="utf-8")
    except OSError:
        pass  # a failed copy must never stop the helper


def data_dir() -> Path:
    """Cupid's home: the data folder, unless the user moved it with /js:doctor (a `home` key in settings.json)."""
    base = base_data_dir()
    try:
        moved = json.loads((base / "settings.json").read_text(encoding="utf-8")).get("home")
    except (OSError, ValueError, AttributeError):
        moved = None
    return Path(moved).expanduser().resolve() if moved else base


def data_id() -> str:
    """A random name for this data folder, made once and moved with it, which each run records (0.4.19). A run seen
    through another folder (CUPID_DATA_DIR, CLAUDE_PLUGIN_DATA or HOME set to a fake one, with a fake seal and no
    record of the user's messages) doesn't match, and the helper refuses."""
    f = data_dir() / "data-id"
    try:
        v = f.read_text(encoding="utf-8").strip()
        if v:
            return v
    except OSError:
        pass
    v = sha256_bytes(os.urandom(32))[:24]
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "x", encoding="utf-8") as fh:
            fh.write(v + "\n")
    except FileExistsError:
        return f.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return v


def data_folder_problem(root: Path) -> str | None:
    rd = active_run(root)
    want = (read_json(rd / "run.json", {}) or {}).get("data_id") if rd else None
    if not want or want == data_id():
        return None
    return (f"run {rd.name} was started with another Cupid data folder than the one the helper sees now ({data_dir()}). "
            "Something changed CUPID_DATA_DIR, CLAUDE_PLUGIN_DATA or HOME, which would hide the run's seal and the "
            "record of the user's messages. Run `cupid` without changing them.")


def cupid_dir(root: Path) -> Path:
    return root / ".cupid"


def is_inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def in_cupid_folders(path: Path, root: Path) -> bool:
    """Cupid's own folders: .cupid/ (minus run worktrees, which are project code) and the data folder."""
    if is_inside(path, data_dir()):
        return True
    cd = cupid_dir(root)
    if not is_inside(path, cd):
        return False
    rel = path.resolve().relative_to(cd.resolve()).parts
    return not (len(rel) >= 3 and rel[0] == "runs" and rel[2] == "wt")


# ---------------------------------------------------------------- small utils


def _git(args, cwd: Path, check=True) -> str:
    # core.quotepath=off: git prints non-ASCII paths as they are (UTF-8) instead of octal escapes
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=str(cwd), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(p.read_bytes())


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def close_window(meta: dict) -> None:
    """End the run's current stretch (0.6.1): Lead's tokens after it belong to whatever the chat does next."""
    w = meta.get("windows")
    if w and w[-1] and len(w[-1]) > 1 and w[-1][1] is None:
        w[-1][1] = meta.get("ended") or now()


READ_TRIES = 20  # 20 x 50 ms: an antivirus scan or an indexer can hold a file for a moment (a Windows sharing violation)


class Unreadable(OSError):
    """A file that exists but can't be read: nothing is written over it (writing defaults there erased seals)."""


def read_text_retrying(p: Path) -> str:
    """Read a file, trying again for a second when something holds it. A missing file fails at once."""
    for n in range(READ_TRIES):
        try:
            return p.read_text(encoding="utf-8")
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            raise
        except OSError:
            if n == READ_TRIES - 1:
                raise
            time.sleep(0.05)
    raise OSError(f"can't read {p}")


def read_json(p: Path, default=None):
    try:
        return json.loads(read_text_retrying(p))
    except (OSError, ValueError):
        return default


def write_text_atomic(p: Path, text: str) -> None:
    """Write via a temp file and rename, so a crash never leaves half a file. LF on every OS (hashes stay the
    same on Windows); a rename blocked for a moment (antivirus, an indexer) is retried; no temp file is left."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp, p)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1 * (attempt + 1))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


RESEAL_META = False  # set only by a forced re-lock, which runs every check again with the user's yes
TAMPERED_META = ("run.json in {run} was changed outside the helper, so nothing more is written to it. Tell the user; "
                 'on their yes: cupid lock checks --force --approved "<their words>" (run it once without --approved '
                 "first, so the question is recorded) runs every check on the base again and records it anew")


def is_run_meta(p: Path) -> bool:
    return p.name == "run.json" and p.parent.parent.name == "runs"


def meta_text(obj) -> str:
    return json.dumps(obj, indent=2) + "\n"


def meta_tampered(rd: Path, sealed: dict | None = None) -> bool:
    """run.json matches neither hash the seal holds for it (0.8.1). Every field a gate, verdict, lock or approval
    reads is in run.json, so the whole file is sealed and a field added later is covered. The seal is written first
    and run.json last (0.8.2's order), so after a crash in between run.json still matches the hash before
    (`run_json_prev`): that state is consistent, and the same command again finishes the write."""
    s = read_seal(rd)[0] if sealed is None else sealed
    f = rd / "run.json"
    if not isinstance(s, dict) or not s.get("run_json") or not f.is_file():
        return False
    return sha256_file(f) not in (s.get("run_json"), s.get("run_json_prev"))


def stamp_meta(rd: Path, sealed: dict, text: str) -> None:
    """Record in the seal the run.json about to be written, keeping the one there now as the fallback."""
    f = rd / "run.json"
    if not RESEAL_META and meta_tampered(rd, sealed):
        die(TAMPERED_META.format(run=rd.name))
    sealed["run_json_prev"] = sha256_file(f) if f.is_file() else None
    sealed["run_json"] = sha256_bytes(text.encode())
    sealed["pending"] = CURRENT_CMD[:400]  # 0.8.2: what to run again if this write stops before run.json


CURRENT_CMD = ""


def stopped_halfway(rd: Path) -> str:
    """The command whose write stopped between the seal and run.json (0.8.2): run.json is still the one before, the
    seal already has the next. The same command again finishes it, so no user is needed."""
    s = read_seal(rd)[0]
    f = rd / "run.json"
    if not isinstance(s, dict) or not s.get("pending") or not f.is_file() or not s.get("run_json"):
        return ""
    h = sha256_file(f)
    return str(s["pending"]) if h == s.get("run_json_prev") and h != s["run_json"] else ""


def write_json(p: Path, obj) -> None:
    """For run.json (its lock held by update_json, or a run being created): the seal first, then the file."""
    if is_run_meta(p):
        text = meta_text(obj)
        why = read_seal(p.parent)[1]
        if why.startswith("unreadable"):  # never written past: the record would disagree once it reads again
            raise Unreadable(seal_trouble(p.parent, why))
        if why and (why != "missing" or (p.parent / "spec.lock").exists()):
            pass  # lost or damaged: nothing to stamp; only a forced re-lock re-makes it, starting from this run.json
        else:
            seal(p.parent, lambda s: stamp_meta(p.parent, s, text))
        write_text_atomic(p, text)
        return
    write_text_atomic(p, json.dumps(obj, indent=2) + "\n")


class LockTimeout(Exception):
    pass


LOCK_WAIT = 10.0  # seconds a waiter tries before it gives up; a lock only covers one read-modify-write
_GATES: dict[str, list] = {}  # lock file -> [threading.Lock, holders and waiters]: the OS lock is per process on some
_GATES_GUARD = threading.Lock()  # systems, so threads take turns here first
_LOCK_FDS: set[int] = set()  # open lock files, so a forked child can close its copies


def _after_fork_in_child() -> None:
    """A forked child holds none of its parent's locks. It closes its copies of the lock files without unlocking
    them (an unlock would release the parent's lock too) and starts with an empty registry."""
    for fd in _LOCK_FDS:
        try:
            os.close(fd)
        except OSError:
            pass  # already closed in the parent when it forked
    _LOCK_FDS.clear()
    _GATES.clear()
    _GATES_GUARD.release()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(before=_GATES_GUARD.acquire, after_in_parent=_GATES_GUARD.release,
                        after_in_child=_after_fork_in_child)


def _take_byte(fd: int) -> bool:
    """Try once to lock byte 0 of an open file. False: someone else has it."""
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except (BlockingIOError, PermissionError):  # POSIX, Windows
        return False
    return True


def _close_lock(fd: int, unlock: bool) -> None:
    try:
        if unlock:
            os.lseek(fd, 0, os.SEEK_SET)
            if fcntl:
                fcntl.flock(fd, fcntl.LOCK_UN)
            else:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        with _GATES_GUARD:
            _LOCK_FDS.discard(fd)
            os.close(fd)


def _lock_file(lock: Path, deadline: float) -> int:
    """Open the lock file and hold its first byte. The file stays for good: holding the byte is the lock, never the
    file's existence or age, and the system lets go of it when the process ends, however it ends."""
    while True:
        why = "is held by another process"
        try:
            with _GATES_GUARD:
                fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o666)
                _LOCK_FDS.add(fd)
        except PermissionError as e:  # Windows: also while another process creates or deletes it
            why = f"can't be opened ({e.strerror})"
        else:
            got = False
            try:
                got = _take_byte(fd)
                if got and os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
            except BaseException:
                _close_lock(fd, got)
                raise
            if got:
                return fd
            _close_lock(fd, False)
        if time.monotonic() > deadline:
            raise LockTimeout(f"{lock} {why}; waited {LOCK_WAIT:g} seconds, nothing was changed")
        time.sleep(0.02)


@contextmanager
def locked(p: Path):
    """Exclusive lock for one read-modify-write of `p`, between threads and between processes. Parallel hooks (a
    swarm of diggers stopping at once) otherwise overwrite each other's updates. Not reentrant. A live holder is never
    preempted: a waiter gives up after LOCK_WAIT. Order, for whoever takes both: run.json, then the seal."""
    lock = p.with_name(p.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    key, pid, deadline = os.path.normcase(lock.resolve()), os.getpid(), time.monotonic() + LOCK_WAIT
    with _GATES_GUARD:
        gate = _GATES.setdefault(key, [threading.Lock(), 0])
        gate[1] += 1
    try:
        if not gate[0].acquire(timeout=max(0.0, LOCK_WAIT)):
            raise LockTimeout(f"{lock} is held by another thread; waited {LOCK_WAIT:g} seconds, nothing was changed")
        try:
            fd = _lock_file(lock, deadline)
            try:
                yield
            except BaseException:
                if os.getpid() == pid:  # not in a child forked while this was held: the lock is its parent's
                    try:
                        _close_lock(fd, True)
                    except OSError as e:  # the first error is the one to raise
                        print(f"cupid: {lock} wasn't released cleanly: {e}", file=sys.stderr)
                raise
            if os.getpid() == pid:
                _close_lock(fd, True)
        finally:
            gate[0].release()
    finally:
        with _GATES_GUARD:
            gate[1] -= 1
            if gate[1] == 0 and _GATES.get(key) is gate:
                del _GATES[key]


def _read_for_update(p: Path, default=None):
    """What's in `p` now, for its lock's holder to change and write back."""
    if not p.exists():
        return default if default is not None else {}
    try:  # never start from a default over a file that's there: that erased the seal (0.8.0)
        return json.loads(read_text_retrying(p))
    except (OSError, ValueError) as e:
        raise Unreadable(f"{p} is there but can't be read ({type(e).__name__}: {e}). Nothing was written, so "
                         "it's kept as it was: close whatever holds it (an antivirus scan, an editor) and run "
                         "the same command again") from e


def update_json(p: Path, change, default=None):
    """Locked read-modify-write: `change(data)` mutates the loaded object, which is then written atomically."""
    with locked(p):
        data = _read_for_update(p, default)
        change(data)
        write_json(p, data)
        return data


def out(obj) -> None:
    # on one line for a role, which pays for every space on every later turn; spread out for a person in a terminal
    print(json.dumps(obj, indent=2 if sys.stdout.isatty() else None))


def log_step(rd: Path, step: str) -> None:
    """One line in the run's log, the place decisions with the user's words live."""
    update_json(rd / "run.json", lambda m: add_log(m, step))


def add_log(meta: dict, step: str) -> None:
    meta.setdefault("log", []).append({"at": now(), "step": step})


def die(msg: str, code: int = 1):
    print(f"cupid: {msg}", file=sys.stderr)
    sys.exit(code)


def config() -> dict:
    return read_json(data_dir() / "config.json", {}) or {}


def check_shell() -> str | None:
    """On Windows, Git Bash for running checks (None elsewhere: /bin/sh). Claude Code's own setting first, then the
    bash beside git. Never the WSL bash in System32, which runs in another filesystem."""
    if os.name != "nt":
        return None
    cand = [os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", "")]
    git = shutil.which("git")
    if git:
        g = Path(git).resolve()
        cand += [str(g.parent.parent / "bin" / "bash.exe"), str(g.parent / "bash.exe")]
    cand.append(shutil.which("bash") or "")
    for c in cand:
        if c and Path(c).is_file() and "system32" not in c.lower():
            return c
    return None


# Checks get only these variables (plus LC_* and XDG_*), so a check can't read the session's tokens and keys by
# accident. Toolchains find themselves through these; anything else goes in the `check_env` setting
# (`cupid state settings set check_env NAME,OTHER_*`, or `*` for the whole environment as before 0.4.8).
CHECK_ENV = {
    "PATH", "PATHEXT", "HOME", "USER", "USERNAME", "LOGNAME", "SHELL", "TERM", "LANG", "LANGUAGE", "TZ", "PWD",
    "TMP", "TEMP", "TMPDIR", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "USERPROFILE", "APPDATA",
    "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "COMMONPROGRAMFILES",
    "HOMEDRIVE", "HOMEPATH", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "MSYSTEM", "CI",
    "VIRTUAL_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "PYTHONPATH", "PYTHONHOME", "PYTHONIOENCODING", "PYTHONUTF8",
    "NODE_PATH", "NVM_DIR", "NVM_BIN", "PNPM_HOME", "GOPATH", "GOROOT", "GOCACHE", "GOMODCACHE", "GOFLAGS",
    "CARGO_HOME", "RUSTUP_HOME", "JAVA_HOME", "GRADLE_USER_HOME", "MAVEN_HOME", "M2_HOME", "DOTNET_ROOT",
    "RBENV_ROOT", "GEM_HOME", "GEM_PATH", "BUNDLE_PATH", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "NODE_EXTRA_CA_CERTS", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
}
CHECK_ENV_PREFIXES = ("LC_", "XDG_")


def check_env(root: Path | None = None) -> dict[str, str]:
    """The environment a check runs with: the allowlist above plus the user's `check_env` names."""
    try:
        import cupid_doctor
        extra = cupid_doctor.merged(root or project_root())[0].get("check_env") or []
    except Exception:  # settings unreadable: the safe default, never the whole environment
        extra = []
    extra = [str(x) for x in extra] if isinstance(extra, list) else []
    if "*" in extra:
        return dict(os.environ)
    exact = CHECK_ENV | {x for x in extra if not x.endswith("*")}
    prefixes = CHECK_ENV_PREFIXES + tuple(x[:-1] for x in extra if x.endswith("*") and len(x) > 1)
    upper = {x.upper() for x in exact}  # Windows variable names aren't case sensitive
    return {k: v for k, v in os.environ.items()
            if k in exact or (os.name == "nt" and k.upper() in upper) or k.startswith(prefixes)}


def fresh_pycache() -> Path:
    """An empty folder for Python's bytecode cache, one per process, in the helper's own trash (tidy empties it)."""
    global _PYCACHE
    if _PYCACHE is None or not _PYCACHE.is_dir():
        base = data_dir() / "trash"
        base.mkdir(parents=True, exist_ok=True)
        _PYCACHE = Path(tempfile.mkdtemp(prefix="pycache-", dir=str(base)))
        atexit.register(shutil.rmtree, str(_PYCACHE), True)
    return _PYCACHE


_PYCACHE: Path | None = None


SCREEN_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR")  # 0.9.0: a screen check sees the screen


def _job_for(proc) -> object:
    """Windows (0.9.1): a job object holding the command and everything it starts, so all of it can be stopped.
    None elsewhere, or when Windows won't give one (then _stop_group falls back to taskkill /T)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        handle = k32.OpenProcess(0x0001 | 0x0100, False, proc.pid)  # PROCESS_TERMINATE | PROCESS_SET_QUOTA
        ok = bool(handle) and k32.AssignProcessToJobObject(job, handle)
        if handle:
            k32.CloseHandle(handle)
        if not ok:
            k32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _stop_group(proc, job) -> None:
    """Stop the command and whatever it left running (0.9.1): its process group, or on Windows its job object.
    Never the app the hand-over started for the user: that one isn't run through here."""
    if os.name == "nt":
        stopped = False
        if job:
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                stopped = bool(k32.TerminateJobObject(job, 1))
                k32.CloseHandle(job)
            except Exception:
                stopped = False
        if not stopped:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        import signal
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                break
            deadline = time.time() + 1.0
            while time.time() < deadline:
                try:
                    os.killpg(proc.pid, 0)
                except OSError:
                    break
                time.sleep(0.05)
            else:
                continue
            break
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def run_cmd(cmd: str, cwd: Path, rd: Path, timeout: float, out_file: Path, screen: bool = False) -> dict:
    """Run one command for evidence. Raw output goes to out_file untouched; the record keeps exit, hash and tail."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    # PYTHONDONTWRITEBYTECODE: a .pyc left by an earlier run can shadow a same-size edit made in the same second.
    # PYTHONPYCACHEPREFIX (0.8.0): Python reads and writes bytecode only in this empty folder, never in a
    # `__pycache__` next to the source, so bytecode planted in accept/__pycache__ is never loaded (-B alone still
    # reads it) and the lock can leave those folders out.
    env = {**check_env(), "CUPID_RUN_DIR": str(rd), "CUPID_ACCEPT_DIR": str(rd / "accept"), "CUPID_NESTED": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": str(fresh_pycache())}
    if screen:  # a screen check (the user said yes to it) gets the display, so a window app can show on Linux
        env.update({k: os.environ[k] for k in SCREEN_ENV if os.environ.get(k)})
    start = _dt.datetime.now()
    bash = check_shell()
    # 0.9.1 (the full review, 6): output goes to files, not pipes, so a server the command left behind can't hold
    # the pipe open and turn a passed check into a timeout; and everything the command started is stopped when its
    # shell ends, so a server from one try can't answer the next try's check for code it never ran
    # each call gets files of its own: two commands at once (two tries, two sessions) never share or delete them
    fd_o, o_name = tempfile.mkstemp(prefix=out_file.name + ".", suffix=".stdout", dir=str(out_file.parent))
    fd_e, e_name = tempfile.mkstemp(prefix=out_file.name + ".", suffix=".stderr", dir=str(out_file.parent))
    o_path, e_path = Path(o_name), Path(e_name)
    with os.fdopen(fd_o, "wb") as fo, os.fdopen(fd_e, "wb") as fe:
        args = [bash, "-c", cmd] if bash else cmd  # Windows: Git Bash, the shell Test writes checks for
        kw = dict(cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, shell=not bash)
        if os.name == "nt":
            proc = subprocess.Popen(args, creationflags=0x00000200, **kw)  # CREATE_NEW_PROCESS_GROUP
        else:
            proc = subprocess.Popen(args, start_new_session=True, **kw)  # its own process group
        job = _job_for(proc)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = "timeout"
        _stop_group(proc, job)
    raw_o, raw_e = o_path.read_bytes(), e_path.read_bytes()
    for f in (o_path, e_path):
        try:
            f.unlink()
        except OSError:  # Windows: something that outlived the stop still holds it; tidy takes it later
            pass
    raw = raw_o + (b"\n--- stderr ---\n" + raw_e if raw_e else b"")
    if code == "timeout":
        raw += b"\n--- timed out ---\n"
    out_file.write_bytes(raw)
    tail = raw.decode("utf-8", errors="replace").splitlines()[-TAIL_LINES:]
    return {"run": cmd, "exit": code, "shell": bash or "sh", "seconds": round((_dt.datetime.now() - start).total_seconds(), 2),
            "output": out_file.name, "output_sha256": sha256_bytes(raw), "tail": tail}


def claude_plugins_dir() -> Path:
    """Claude Code's plugins folder (holds installed_plugins.json)."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser() / "plugins"
    lay = _installed_layout()
    if lay:
        return lay[0]
    if os.environ.get("CLAUDE_PLUGIN_DATA"):
        return Path(os.environ["CLAUDE_PLUGIN_DATA"]).expanduser().resolve().parent.parent
    return Path.home() / ".claude" / "plugins"


def installed_plugin(name: str) -> str | None:
    """The install path of a Claude Code plugin named `name` (any marketplace), or None."""
    data = read_json(claude_plugins_dir() / "installed_plugins.json", {}) or {}
    for key, entries in (data.get("plugins") or {}).items():
        if key.split("@")[0] == name:
            for e in entries if isinstance(entries, list) else [entries]:
                if isinstance(e, dict):
                    return e.get("installPath") or key
    return None


def find_tool(name: str) -> str | None:
    """A required tool: a command on PATH, or (context-mode) a Claude Code plugin install."""
    found = shutil.which(name)
    if found:
        return found
    if name == "context-mode":
        plug = installed_plugin(name)
        if plug:
            return f"Claude Code plugin ({plug})"
    return None


def stale_hours() -> float:
    return float(config().get("stale_hours", DEFAULT_STALE_HOURS))


def idle_hours(rd: Path) -> float:
    """Hours since anything in the run folder (outside the worktree) last changed."""
    latest = rd.stat().st_mtime
    for dirpath, dirnames, filenames in os.walk(rd):
        dirnames[:] = [d for d in dirnames if d != "wt"]
        for f in filenames:
            try:
                latest = max(latest, Path(dirpath, f).stat().st_mtime)
            except OSError:
                pass
    return (_dt.datetime.now().timestamp() - latest) / 3600


# ---------------------------------------------------------------- run state


def state_file(root: Path) -> Path:
    return cupid_dir(root) / "state.json"


def active_run(root: Path) -> Path | None:
    st = read_json(state_file(root), {}) or {}
    rid = st.get("active")
    if not rid:
        return None
    rd = cupid_dir(root) / "runs" / rid
    return rd if rd.is_dir() else None


SCHEMA_VERSION = 1  # run.json's layout; a run without the field is 0 (made before 0.4.8)


def version_note(rd: Path | None) -> str:
    """A run that crosses an update carries on: its files, seal and data folder don't depend on the plugin's version
    (the data folder is named from the plugin id, not the version folder). Lead tells the user once."""
    if not rd:
        return ""
    import cupid_doctor
    started = (read_json(rd / "run.json", {}) or {}).get("cupid_version") or "an earlier version"
    now_v = cupid_doctor.plugin_version()
    if started == now_v:
        return ""
    return (f"This run started on Cupid.js {started}; Cupid.js {now_v} carries it on (same run format, nothing to "
            "redo). Tell the user once.")


def run_meta(rd: Path) -> dict:
    meta = read_json(rd / "run.json", {}) or {}
    if int(meta.get("schema_version", 0) or 0) > SCHEMA_VERSION:
        die(f"{rd.name} was made by a newer Cupid.js (run.json schema {meta['schema_version']}, this helper knows "
            f"{SCHEMA_VERSION}). A newer version is installed but this session still runs the old one: run "
            "/reload-plugins in Claude Code (or start it again), or update with: claude plugin update js@cupid")
    return meta


MIGRATIONS = {0: lambda m: None}  # 0 -> 1 only adds the version field; later layouts add a step here


def token_report(rd: Path) -> dict:
    """Tokens per role and Lead's tokens per stage, from tokens.json: what a PC run measures before deciding on a
    fresh Lead per step, and what an A/B of handoff formats compares."""
    tok = read_json(rd / "tokens.json", {}) or {}
    roles: dict = {}
    for key, e in tok.items():
        if not isinstance(e, dict):
            continue
        r_ = roles.setdefault(e.get("role", "?"), {"calls": 0, "total": 0, "output": 0, "cache_read": 0})
        r_["calls"] += 1
        for k in ("total", "output", "cache_read"):
            r_[k] += int(e.get(k) or 0)
    stages, prev = [], 0
    for p in (read_json(rd / "lead-timeline.json", {}) or {}).get("points", []):
        stages.append({"until": p.get("after"), "step": p.get("step"), "lead_tokens": max(0, int(p.get("lead_total", 0)) - prev)})
        prev = max(prev, int(p.get("lead_total", 0)))
    lead_total = roles.get("lead", {}).get("total", 0)
    if stages and lead_total > prev:
        stages.append({"until": "end", "step": run_meta(rd).get("step", ""), "lead_tokens": lead_total - prev})
    meta = run_meta(rd)
    import cupid_cache
    return {"run": rd.name, "cut_views": cupid_cache.saved(rd), "handoff_format": meta.get("handoff_format", "auto"),
            "write_less": meta.get("write_less", True) is not False, "roles": roles,
            "lead_stages": stages, "total": sum(v["total"] for v in roles.values())}


def run_compare(root: Path, rd: Path) -> dict:
    """One run's side of an A/B (write less on or off, or a handoff format): the setting it ran with, whether it
    passed, tries per task, lines of code its branch changed, and tokens per role. Facts from the run's files."""
    meta = run_meta(rd)
    lv = latest_verdicts(rd)
    run_v = (read_json(lv[RUN_TASK], {}) or {}).get("verdict") if RUN_TASK in lv else None
    added = removed = 0
    if meta.get("base") and meta.get("branch"):
        for ln in _git(["diff", "--numstat", meta["base"], meta["branch"]], cwd=root, check=False).splitlines():
            parts = ln.split("\t")
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and is_code_file(parts[2]):
                added, removed = added + int(parts[0]), removed + int(parts[1])
    tok = token_report(rd)
    return {"run": rd.name, "write_less": meta.get("write_less", True) is not False,
            "handoff_format": meta.get("handoff_format", "auto"), "status": meta.get("status"),
            "run_verdict": run_v, "tries": {t: run_try(rd, t) for t in task_ids(rd)},
            "code_lines": {"added": added, "removed": removed},
            "tokens": {"total": tok["total"], **{r: v["total"] for r, v in tok["roles"].items()}}}


def state_migrate(root: Path) -> int:
    """Bring every run's run.json up to this helper's schema, one step at a time, and log each step."""
    done = []
    runs = cupid_dir(root) / "runs"
    for rd in (sorted(p for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []):
        def up(m):
            v = int(m.get("schema_version", 0) or 0)
            while v < SCHEMA_VERSION:
                MIGRATIONS[v](m)
                v += 1
                m["schema_version"] = v
                m.setdefault("log", []).append({"at": now(), "step": f"migrated run.json to schema {v}"})
                done.append(f"{rd.name}: schema {v}")
        if (rd / "run.json").exists() and int((read_json(rd / "run.json", {}) or {}).get("schema_version", 0) or 0) < SCHEMA_VERSION:
            update_json(rd / "run.json", up)
    out({"schema_version": SCHEMA_VERSION, "migrated": done})
    return 0


def save_meta(rd: Path, meta: dict) -> None:
    """Only for a run that's being created. After that, a write of the whole object could undo what another process
    just recorded (a FAIL lock): change the fields you own with update_json."""
    write_json(rd / "run.json", meta)


STATE_CAP = 2048  # bytes: a fresh Lead resumes from this alone
NEXT_CAP = 1024


def _brief_words(rd: Path) -> str:
    """The user's verbatim words from brief.md, flattened to one line."""
    text = (rd / "brief.md").read_text(encoding="utf-8", errors="replace") if (rd / "brief.md").exists() else ""
    m = re.search(r"## Your words \(verbatim\)\s*(.*?)(?:\n## |\Z)", text, re.S)
    words = " ".join((m.group(1) if m else text).split())
    return words or "(brief.md has no words yet)"


BRIEF_SECTIONS = ("Your words (verbatim)", "Why", "Limits")


def brief_problems(rd: Path) -> list[str]:
    """Empty brief sections. Brain is never started on an empty brief: it would plan from nothing."""
    text = (rd / "brief.md").read_text(encoding="utf-8", errors="replace") if (rd / "brief.md").exists() else ""
    empty = []
    for name in BRIEF_SECTIONS:
        m = re.search(r"^## " + re.escape(name) + r"[ \t]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
        if not m or not m.group(1).strip():
            empty.append(name)
    return empty


def brief_fix(rd: Path, empty: list[str]) -> str:
    return (f"fill runs/{rd.name}/brief.md first: the section(s) {', '.join(empty)} are empty. Under 'Your words "
            "(verbatim)' paste the user's request exactly as they wrote it; under Why and Limits write what they said, "
            "or 'not given'. Brain starts only after that")


WORK_IDENTITY = ("cupid-work", "work@cupid.invalid")
MERGE_IDENTITY = ("cupid-merge", "merge@cupid.invalid")  # only for `cupid state merge` in a repo with no identity
NEW_GUARD_MINUTES = 10  # --new won't abandon a run touched this recently without --force (another window?)
LOCK_SPEC = 'cupid lock spec --approved "<their words>"'  # every freeze records the user's yes
MICRO_BRAIN = ("haiku", "medium")  # Brain for /js:exec's micro-spec with models.brain on auto; /js:think keeps Opus
LARGE_PICK = ("sonnet", "medium")  # Work and Test on auto for a task Brain sized large (9.1); everything else Haiku

# Work adds real tests (0.4.6): when the project has a test suite and a task changes code, a test file changes too.
TEST_FILE = re.compile(r"(^|/)(tests?|Tests|__tests__|specs?)/|(^|/)test_[^/]+\.py$|_test\.(py|go|rb)$|"
                       r"\.(test|spec)\.[cm]?[jt]sx?$|(Test|Tests)\.(java|kt|cs|php)$|_spec\.rb$|(^|/)conftest\.py$")
TEST_LINE = re.compile(r"^\+(?!\+\+).*(\bdef test|\btest\s*\(|\bit\s*\(|\bdescribe\s*\(|\bassert|\bexpect\s*\(|"
                       r"\bfunc Test|#\[test\]|@Test\b|\bshould\b|\bt\.(Error|Fatal)|\bt\.Run\()", re.M)
JS_RUNNERS = r"\b(jest|vitest|mocha|ava|tap|playwright|cypress|karma|jasmine|uvu)\b|node\s+--test"
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs",
            ".c", ".cc", ".cpp", ".h", ".hpp", ".swift", ".scala", ".vue", ".svelte", ".dart", ".lua", ".ex", ".exs"}
TEST_CONFIGS = ("pytest.ini", "conftest.py", "tox.ini", "jest.config.js", "jest.config.ts", "vitest.config.ts",
                "vitest.config.js")  # go.mod and Cargo.toml are manifests, not tests: Go and Rust count real test files


def is_test_file(rel: str) -> bool:
    return bool(TEST_FILE.search(rel.replace("\\", "/")))


def is_test_code(rel: str) -> bool:
    """A test that can run: a test path with a code extension (not tests/notes.txt)."""
    return is_test_file(rel) and Path(rel).suffix.lower() in CODE_EXT


def is_code_file(rel: str) -> bool:
    """Source code whose behaviour a test can pin down. Docs, config and data don't count, so docs-only work is
    exempt from the test rule without any judgment call."""
    return Path(rel).suffix.lower() in CODE_EXT and not is_test_file(rel)


def has_test_suite(repo: Path, rev: str = "HEAD") -> str | None:
    """The first sign that the project already has tests (a test file, or a test runner's config), or None."""
    files = _git(["ls-tree", "-r", "--name-only", rev], cwd=repo, check=False).splitlines()
    hit = next((f for f in files if is_test_file(f)), None)
    if hit:
        return hit
    for f in files:
        name = f.rsplit("/", 1)[-1]
        if name in TEST_CONFIGS:
            return f
        if name == "pyproject.toml" and "[tool.pytest" in _git(["show", f"{rev}:{f}"], cwd=repo, check=False):
            return f
        if name == "package.json":
            try:
                script = str((json.loads(_git(["show", f"{rev}:{f}"], cwd=repo, check=False) or "{}")
                              .get("scripts") or {}).get("test", ""))
            except (ValueError, AttributeError):
                script = ""
            if re.search(JS_RUNNERS, script):  # a known runner, not `echo`, `exit 0` or a linter
                return f
    rust = _git(["grep", "-l", "#\\[test\\]", rev, "--", "*.rs"], cwd=repo, check=False).splitlines()
    return rust[0].split(":", 1)[-1] if rust else None


def identity_args(cwd: Path, who: tuple[str, str]) -> list[str]:
    """`-c user.name=.. -c user.email=..` when the repo has no git identity, else nothing. Never writes config."""
    if _git(["config", "user.email"], cwd=cwd, check=False) and _git(["config", "user.name"], cwd=cwd, check=False):
        return []
    return ["-c", f"user.name={who[0]}", "-c", f"user.email={who[1]}"]


def spec_gap_open(rd: Path) -> str | None:
    """Test's pass-1 SPEC_GAP (verdict/spec-check.json), unless Brain re-froze the spec after it."""
    f = rd / "verdict" / "spec-check.json"
    v = read_json(f, {}) or {}
    if not f.exists() or str(v.get("verdict", "")).upper() != "SPEC_GAP":
        return None
    lock = rd / "spec.lock"
    if lock.exists() and lock.stat().st_mtime > f.stat().st_mtime:
        return None
    missed = v.get("missed") or v.get("missing") or v.get("reasons") or []
    return "; ".join(str(m) for m in missed)[:200] if isinstance(missed, list) else str(missed)[:200]


def frozen_core(rd: Path) -> dict:
    """The core criterion the user's freeze covered (0.9.0), {} when the plan has none."""
    return (read_json(rd / "spec.lock", {}) or {}).get("core") or {}


def core_untried(rd: Path) -> str:
    """0.9.0: the core use nobody here could try (a manual core criterion), so the run can't land as proven: the user
    tries it first. Returns the criterion id, or ''."""
    c = frozen_core(rd)
    return c.get("id", "") if c.get("manual") else ""


def live_tries(rd: Path) -> list[dict]:
    """The live tries recorded in run.json (0.9.0); their output is in evidence/tries/, which only the helper writes."""
    return [t for t in run_meta(rd).get("live_tries") or [] if isinstance(t, dict)]


TRY_TIMEOUT = 120
TRY_CMD: list[str] = []  # the command after `--` in `cupid state try ... -- <command>`


def state_try(root: Path, rd: Path, a) -> int:
    """`cupid state try --why "<what it shows>" -- <command>` (0.9.0): one live try of the app by Lead or Test,
    run in the run's worktree and recorded whatever it shows: the command, its exit, its output and the hash of
    every script it names. A failed try blocks the merge until Work's next commit passes the same try, or the user
    decides. Never edit a try and run it again to replace a fail: that's a new try, and the fail still counts."""
    cmd = " ".join(x for x in (TRY_CMD or [a.slug, *(a.text or [])]) if x).strip()
    if not cmd:
        die('give the command: cupid state try --why "<what it shows>" -- <command>', 2)
    meta = run_meta(rd)
    wt = rd / "wt" if (rd / "wt").is_dir() else (root if meta.get("merged") else None)  # after the merge: the hand-over
    if wt is None:
        die("no worktree yet: live tries run on the run's own copy of the code (cupid state worktree)")
    n = len(meta.get("live_tries") or []) + 1
    out_file = rd / "evidence" / "tries" / f"try-{n}.out"
    res = run_cmd(cmd, wt, rd, TRY_TIMEOUT, out_file)
    scripts = {}
    for tok in re.findall(r"[\w.\-/\\:]+\.(?:py|ps1|psm1|sh|bash|js|mjs|cjs|ts|bat|cmd|lua)\b", cmd, flags=re.I):
        for base in (wt, rd):
            f = (base / tok) if not Path(tok).is_absolute() else Path(tok)
            if f.is_file():
                scripts[tok] = sha256_file(f)
                break
    rec = {"id": f"try-{n}", "at": now(), "cmd": cmd, "why": (a.reason or "")[:200], "role": a.role or "lead",
           "exit": res["exit"], "seconds": res["seconds"], "output": f"evidence/tries/{out_file.name}",
           "output_sha256": res["output_sha256"], "scripts": scripts,
           "head": _git(["rev-parse", "HEAD"], cwd=wt, check=False)}

    def add(m):
        m.setdefault("live_tries", []).append(rec)
        add_log(m, f"live try {n}: exit {res['exit']} ({cmd[:80]})")
    update_json(rd / "run.json", add)
    out({**rec, "tail": res["tail"][-12:],
         "note": "recorded. A failed try blocks the merge until Work fixes the code and the same try passes on the "
                 "new commit, or the user decides" if res["exit"] != 0 else "recorded"})
    return 0 if res["exit"] == 0 else 1


def failed_tries(rd: Path, wt: Path, count_answers: bool = True) -> list[dict]:
    """0.9.0: live tries of the app (cupid state try) that failed and still count. A fail is cleared only by a later
    passing try with the same scripts after a newer Work commit, or by the user's answer after it. A try that passes
    only after its script changed is a new try, never a replacement: the fail stands."""
    tries = live_tries(rd)
    out = []
    for i, t in enumerate(tries):
        if t.get("exit") == 0:
            continue
        later = tries[i + 1:]
        fixed = any(x.get("exit") == 0 and x.get("scripts") == t.get("scripts") and x.get("head") != t.get("head")
                    and t.get("head") and is_ancestor(t["head"], x.get("head", ""), wt) for x in later)
        # only the user's own yes to THIS try clears it: `decision try-N: user: <their reply>`, a reply sent after
        # the try and read as a yes (recorded by the helper, never by Lead). A no goes to Work as their failure
        answered = count_answers and (run_meta(rd).get("try_answers") or {}).get(str(t.get("id"))) == "yes"
        if not (fixed or answered):
            out.append(t)
    return out


def run_flags(rd: Path) -> list[str]:
    """Flags (not failures) shown to the user before the merge: each task's and the run verdict's latest evidence
    flags (a diff over its budget, code a check couldn't read, names kept on Work's word) and any `left_to_do` a
    PASS verdict still lists."""
    out = []
    for t in list(task_ids(rd)) + [RUN_TASK]:
        n = run_try(rd, t)
        out += (read_json(rd / "evidence" / f"{t}-{n}.json", {}) or {}).get("flags", []) if n else []
    for t, f in latest_verdicts(rd).items():
        v = read_json(f, {}) or {}
        if v.get("verdict") == "PASS" and v.get("left_to_do"):
            out.append(f"{t} passed but Test left this to do: " + "; ".join(str(x) for x in v["left_to_do"][:3]))
    seen, uniq = set(), []
    for f in out:
        if f not in seen:
            seen.add(f)
            uniq.append(f)
    return uniq


def run_size(rd: Path) -> str:
    """'large' if Brain sized any task large. One Work session serves the whole run, so the run's largest task
    picks the auto model for Work and Test (9.1); risk already pushed sizes up, never down."""
    return "large" if "large" in task_sizes(rd).values() else "small"


def role_pick(root: Path, role: str, micro: bool = False, size: str | None = None) -> str:
    """'model X, effort Y' for a spawn step, so Lead needn't spend a turn on `cupid state models`. Every step that
    starts or resumes a role names the model the settings resolve to; the only built-in choice is Brain on auto
    writing /js:exec's micro-spec (MICRO_BRAIN). A user's own setting always wins."""
    import cupid_doctor
    m = cupid_doctor.models(root)["roles"][role]
    if micro and role == "brain" and m.get("auto"):
        return f"model {MICRO_BRAIN[0]}, effort {MICRO_BRAIN[1]} (auto: a micro-spec is small; the lock checks it the same)"
    if size == "large" and role in ("work", "test") and m.get("auto"):
        return f"model {LARGE_PICK[0]}, effort {LARGE_PICK[1]} (auto: Brain sized this task large)"
    return f"model {m['model']}" + (f", effort {m['effort']}" if m.get("effort") else "")


def commit_command(wt: Path, task: str, n: int) -> str:
    """The exact commit Work runs. Run from inside the worktree so plain `git add`/`git commit` permission rules
    match; a generic identity is passed only when the repo has none, and nothing is written to git config."""
    has_id = _git(["config", "user.email"], cwd=wt, check=False) and _git(["config", "user.name"], cwd=wt, check=False)
    git = "git" if has_id else f"git -c user.name={WORK_IDENTITY[0]} -c user.email={WORK_IDENTITY[1]}"
    return f'cd "{wt.as_posix()}" && git add -A && {git} commit -m "{task} try {n}: <what>"'


def _verdict_label(task: str) -> str:
    return "run verdict" if task == RUN_TASK else task


def next_action(root: Path, rd: Path | None) -> tuple[str, list[str]]:
    """The one next step and the paths it needs, derived from the files on disk.
    Pointers only, never file contents. The files decide; this is a reading of them, never a gate."""
    import cupid_doctor
    seen = cupid_doctor.unseen_recap(root)
    if seen and (not rd or rd.name != seen):
        return (f"first show the user the recap of run {seen} (runs/{seen}/recap.md) in a few lines, then run: "
                "cupid state recap --seen", [f"runs/{seen}/recap.md"])
    if not rd:
        return "none: no active run. Start one with /js:think or /js:exec", []
    meta = run_meta(rd)
    r = lambda *names: [f"runs/{rd.name}/{n}" for n in names if (rd / n.rstrip("/")).exists()]  # noqa: E731
    alerts = " First read alerts.md: a hook flagged something." if (rd / "alerts.md").exists() else ""

    def test_who() -> str:  # 0.9.1: a skill installed for Test reaches Test, named by where it is
        paths = skill_read_paths(rd, "test", meta)
        return role_pick(root, 'test', size=run_size(rd)) + (f"; skills to read: {', '.join(paths)}" if paths else "")
    half = stopped_halfway(rd)
    if half:
        return (f"a helper command stopped halfway, between its two writes. Run it again exactly as before; it "
                f"finishes the job and asks nothing new: {half}" + alerts, [])
    if meta.get("branch") and not meta.get("merged") and merged_in_git(root, meta):
        return ("the merge is in git but wasn't recorded (a stop in the middle): run cupid state merge again; it "
                "records it and merges nothing twice" + alerts, [])
    plan_from = ([f"runs/{meta['from']['run']}/spec.md"] if meta.get("from") else []) + \
        (["later.md"] if (cupid_dir(root) / "later.md").is_file() else [])  # 0.8.1: where a new plan starts
    empty = brief_problems(rd)
    if empty and not (rd / "spec.md").exists():
        return brief_fix(rd, empty) + alerts, r("brief.md")
    if meta.get("mode") == "think":
        if not (rd / "spec.md").exists():
            return (f"keep thinking with the user; pass each point to the same Brain (SendMessage; if none is running, "
                    f"start Brain ({role_pick(root, 'brain')})); Brain appends to "
                    "notes.md. If a plan is wanted, ask Brain for spec.md, tasks.md, touch.txt, skills.txt, deps.txt"
                    + installed_skills_text() + alerts, r("brief.md", "notes.md", "prefs.md") + plan_from)
        if not (rd / "spec.lock").exists():
            return ("show the user the criteria, touch list, new dependencies and the setup they'd still do by hand "
                    "(`## Setup`: how many steps, which are Claude's and which are theirs, and a simpler option if it "
                    "names one), then ask: save for later, or execute now? Either way, with their words: "
                    f"{LOCK_SPEC}" + alerts, r("spec.md", "tasks.md", "touch.txt", "deps.txt"))
        return ("the spec is frozen: save (cupid state end --status saved) or, on the user's yes to execute, "
                "continue in /js:exec with this run" + alerts, r("spec.md"))
    if not (rd / "spec.lock").exists():
        return (f"freeze the spec: start Brain ({role_pick(root, 'brain', micro=True)}); it writes the spec (a 3-line micro-spec needs one yes from "
                "the user; show them its criteria and its `## Setup` steps, if any, with the question), then "
                f"{LOCK_SPEC} with that yes" + installed_skills_text() + alerts,
                r("brief.md", "prefs.md", "spec.md", "touch.txt") + plan_from)
    if meta.get("merged") and not meta.get("finalized"):
        sizes = task_sizes(rd)
        if sizes and all(v == "tiny" for v in sizes.values()):  # a review would cost more than the change
            return ("finalize: every task was tiny, so skip the architecture review: cupid state finalize --skip"
                    + alerts, [])
        if committed_since_merge(root, meta):  # 0.9.1: a review would be refused for ever
            return ("finalize: the code changed since the merge (a later commit), so a review can't be a record of "
                    "what was merged. Leave the commit alone, unless you made it: then tell the user. Go on with: "
                    "cupid state finalize --skip (it records that the code moved)" + alerts, [])
        return FINALIZE_STEPS + alerts, r("verdict/")
    if meta.get("merged"):
        st = setup_status(rd, meta)
        steps = st["total"]
        mine = len([x for x in st["steps"] if x["who"] == "claude"])
        if st["kind"] == "not asked":
            return (f"the code is merged, and setting it up is left: {steps} steps from `## Setup`, {mine} Claude's and "
                    f"{steps - mine} the user's. Show the user the list in a few lines and ask once: set it up now? On "
                    'their yes: cupid state setup start --approved "<their reply>" (run it once without --approved '
                    "first, so the question is recorded). If they say later: cupid state setup later" + alerts,
                    r("spec.md"))
        if st["kind"] == "asked":
            return ("you asked the user whether to set it up now: wait for their answer. Yes: cupid state setup start "
                    '--approved "<their reply>". Later: cupid state setup later. If you have to stop before they '
                    "answer, write summary.md with the line from `cupid state setup` and end the run: it says built, "
                    "not set up yet" + alerts, r("spec.md"))
        if st["kind"] == "on" and st["next"]:
            return setup_step_text(rd, st) + alerts, r("spec.md")
        need = handover_needed(rd, meta)
        if need:  # 0.9.0: done means the user has it running: start it for them before the summary
            return need + alerts, []
        line = setup_line(rd, meta)
        used = meta.get("used_for_real", "")
        return ("write summary.md (run verdict quoted, manual criteria, decisions, degraded guarantees, tokens"
                + (f", and this setup line word for word: {line}" if line else "")
                + (", and that the code changed after the merge, so Test didn't judge what's there now"
                   if (meta.get("finalized") or {}).get("code_moved") else "") + "), tell "
                "the user" + (f", opening with this line word for word: \"{used}\"" if used else "") + ", then "
                "cupid state end --status passed and cupid tidy" + alerts, r("summary.md", "arch-review.md"))
    wt = rd / "wt"
    if not wt.exists():
        return ("cupid state preflight && cupid state worktree (one Bash call; if preflight flags something, fix it "
                "first: D12 pauses)" + alerts, [])
    if not meta.get("branch") or not meta.get("base"):  # 0.8.2: stopped between `git worktree add` and the record
        return ("the worktree was made but its record wasn't saved (a stop in the middle): run cupid state worktree "
                "again; it repairs the record from git" + alerts, [])
    gap = spec_gap_open(rd)
    if gap is not None:
        return ("Test's spec check found a SPEC_GAP (verdict/spec-check.json): " + (gap or "see the file") + ". "
                f"Brain ({role_pick(root, 'brain', micro=meta.get('mode') == 'exec')}) revises the spec, you show the user what changed and get a yes, "
                f"then {LOCK_SPEC}, then a fresh Test ({test_who()}) (a re-lock of the checks after that freeze needs no second yes)" + alerts, r("verdict/spec-check.json", "spec.md"))
    if not (rd / "accept.lock").exists():
        return (f"start a Test ({test_who()}): pass 1 (spec check), then pass 2 (write accept/checks.json and run cupid lock checks; "
                "it proves the checks red-first)" + alerts, r("spec.md", "tasks.md", "accept/"))
    vs = verify_spec(rd)
    if not vs["ok"]:  # 0.8.1: the plan was edited after the freeze; judging stops until it's frozen again or put back
        return (f"{vs['detail']}: nothing is judged against a plan the user didn't freeze. Show the user what changed. "
                f"Put it back, or Brain revises it and their yes freezes it again ({LOCK_SPEC})" + alerts,
                r("spec.md", "tasks.md"))
    pair = read_pair(rd)
    if pair[2]:
        return "tell the user: " + seal_trouble(rd, pair[2]) + alerts, []
    sealp = seal_problems(rd, cited=set(), pair=pair)
    if sealp:
        return ("the helper's own record says files were changed outside it (" + "; ".join(sealp)[:300] + "). Tell "
                "the user; nothing is judged until that's settled. On their yes: cupid lock checks --force --approved "
                '"<their words>" (run it once without --approved first, so the question is recorded). It runs every '
                "check on the base again and records the locks anew; checks that pass on the base are refused there"
                + alerts, r("accept/checks.json"))
    lv = latest_verdicts(rd)
    left = left_by_checks(rd)  # 0.8.1: build output the checks left isn't Work's unfinished edit
    dirty = [ln.split(maxsplit=1)[-1] for ln in _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt,
                                                       check=False).splitlines()] + \
        [f for f in untracked(wt) if f not in left]
    if dirty:  # Work stopped mid-edit: never reset on its own
        files = ", ".join(dirty[:5])
        return ("Work left uncommitted edits in the worktree (" + files + "). If that Work still answers, ask it to "
                f"finish and commit. If it's gone, start a fresh Work ({role_pick(root, 'work', size=run_size(rd))}) with the same task packet plus: partial edits "
                "in those files, keep or redo them. Nothing is reset automatically" + alerts, r("ledger.md"))
    head = _git(["rev-parse", "HEAD"], cwd=wt, check=False)
    # 0.8.2: a rebase stopped between git's step and the helper's (the reports and the base not yet moved): the run
    # branch already sits on a newer commit of your branch than run.json's base. Running it again finishes it.
    root_head = _git(["rev-parse", "HEAD"], cwd=root, check=False)
    if meta.get("base") and root_head and root_head != meta["base"] and is_ancestor(meta["base"], root_head, root) \
            and is_ancestor(root_head, head, wt):
        return ("a rebase was stopped halfway (the run branch is on your branch's new commit, the helper's notes "
                "aren't yet): run cupid state rebase again; it finishes the job" + alerts, [])
    judged = {(read_json(rd / "evidence" / f"{t}-{run_try(rd, t)}.json", {}) or {}).get("head")
              for t in list(task_ids(rd)) + [RUN_TASK] if run_try(rd, t)}
    work_since = head != meta.get("base") and head not in judged  # a commit nobody has judged yet
    try:
        scr = sorted(screen_ids(load_checks(rd)))
    except (ValueError, OSError):
        scr = []
    # 0.8.1: only the run verdict's steps carry this (a Work packet held a second command), and it says how the
    # question gets recorded, or the yes was refused and the question asked twice
    screen = (f". {len(scr)} check(s) need the user's screen ({', '.join(scr)}): first run cupid verdict run RUN --screen "
              "(it records the question and stops), ask the user once whether Test may use the screen now, hands off "
              'for a minute, then give Test their yes: cupid verdict run RUN --screen --approved "<their words>".'
              if scr else "")
    if scr and frozen_core(rd).get("screen"):  # 0.9.0: the plan's question already covered the few seconds of screen
        screen = (f". {len(scr)} check(s) use the user's screen ({', '.join(scr)}); their yes to the plan covered it, "
                  "so cupid verdict run RUN runs them with no second question (tell the user in a line: hands off for "
                  "a minute).")

    def work_packet(task: str, fails: int, evidence: str, n: int, carry: bool = False) -> tuple[str, list[str]]:
        # 0.8.2: a new try is always one above the task's highest report, so Work never writes over a report a count
        # rests on (after a new plan the count starts again, and Work was sent back for ever). Only `carry`, finishing
        # a try whose commit never got its report, keeps that try's number.
        if not carry:
            n = max([n] + [int(re.sub(r"\D", "", f.stem.rsplit("-", 1)[-1]) or 0) + 1 for f in work_reports(rd, task)])
        sends = count_work_send(rd, wt, task, n)
        if sends > WORK_SEND_LIMIT:  # 0.9.0: one limit on paid Work with nothing judged, whatever changed between
            return (f"stop: Work has been sent to {task} {sends - 1} times since its last judged try, PASS or answer "
                    "from the user, and nothing it did could be judged. Tell the user what keeps happening (read "
                    f"work/ and the commits since then), and ask how to go on: one more round, a new plan, or stop. Log "
                    f'their answer with cupid state step "decision {task}: user: <their words>" and ask for the next '
                    "step again" + alerts, r("ledger.md", "work/"))
        lone = unreported_try_commits(rd, wt, task)
        if len(lone) >= STEP_LIMIT:  # 0.8.2: a new commit each time looked like progress and used no try
            return (f"stop: Work committed {len(lone)} times for {task} without writing its report "
                    f"(work/{task}-<try>.md), so nothing was judged. Tell the user, and ask how to go on; log their "
                    f'answer with cupid state step "decision {task}: user: <their words>" and ask for the next step '
                    "again" + alerts, r("ledger.md"))
        se = task_side_effects(rd).get(task)
        if se and fails:
            ans = side_effect_answer(meta, task, fails)
            if ans is None:
                return (f"{task} has side effects ({se[:80]}): before try {fails + 1}, ask the user what actually happened "
                        f"in try {fails}, then cupid state step \"side effects {task} try {fails}: done|not-done|unknown\""
                        + alerts, r("verdict/"))
            if ans == "unknown":
                return (f"{task}'s side effects in try {fails} are unknown: stop and give the user options; a retry "
                        "could repeat a deploy, migration or message" + alerts, r("verdict/"))
        import cupid_cache
        view = cupid_cache.work_view(root, rd, evidence, task) if fails else None  # 9.5: evidence stays raw
        cut = f"cut view: {view}; " if view else ""  # the view itself says how to use it: this text has a size cap
        since = head if head in judged else (last_judged_head(rd, wt, head) or meta.get("base", "HEAD"))
        if judge_mode(rd) == "once":  # 0.8.1: nothing is judged between tasks, so the diff starts where this try starts
            since = try_start(wt, head, task, n)  # past any commit this try already made (a Work that stopped)
        resumed = "" if since == head else \
            ("this try already has a commit from a Work that stopped: keep it, finish the task, and commit only if "
             "something is left; ")
        skills = ", ".join(skill_read_paths(rd, "work", meta)) or "none"
        side = task_side_effects(rd).get(task) or "none"
        kept = "" if n == 1 or not own_last_commit(rd, head, task) else \
            "code unchanged since your last commit; "
        unread = unreadable_reports(rd, task)
        if unread:  # 0.9.0: say what's wrong with the report, not only that an earlier Work stopped
            resumed += (f"a report is there but Cupid can't read it ({'; '.join(unread)}): write work/{task}-{n}.md "
                        "with one `commit: <sha>` line and one `files changed: <files>` line, plain, no list marks; ")
        return (f"send Work ({role_pick(root, 'work', size=run_size(rd))}) the task packet: Task {task} try {n}; re-read spec.md "
                f"and ledger.md; {cut}{kept}FAIL evidence: {evidence}; skills to read: {skills}; side effects: {side[:80]}; "
                f"{write_less(meta)}{resumed}commit with: {commit_command(wt, task, n)}; {report_format(meta)}report: work/{task}-{n}.md; "
                f'files changed for the report: cd "{wt.as_posix()}" && git diff --name-only {since[:12]} HEAD' + alerts,
                r("spec.md", "ledger.md", "tasks.md"))

    def unjudged(task: str) -> bool:
        """0.8.2: the checks ran (evidence) but no verdict came for that try: a Test stopped in between."""
        n = run_try(rd, task)
        evf = rd / "evidence" / f"{task}-{n}.json"
        if not n or not evf.is_file():
            return False
        if task not in lv:
            return True
        v = read_json(lv[task], {}) or {}
        if int(v.get("try") or 0) >= n:
            return False
        # checks run again by the `--extra-try` grant on code a verdict already covered aren't a stopped Test
        new = read_json(evf, {}) or {}
        judged_head = (read_json(rd / str(v.get("evidence", "")), {}) or {}).get("head")
        return not (new.get("extra_try") and new.get("head") == judged_head)

    def _extra(task: str) -> int:
        """0.9.0: tries the user added, read as `verdict run` reads them (both records), so `next` never names a
        verdict step the helper then refuses (gap_walk 9094: after a lost record the grant is in run.json only)."""
        return extra_tries(meta, read_pair(rd)[1], task)

    def judge_again(task: str) -> tuple[str, list[str]]:
        return (f"{task}'s checks ran but no verdict came for them (a Test that stopped): start a fresh Test "
                f"({test_who()}): cupid verdict run {task}, then "
                f"verdict/{task}-<try>.json" + (screen if task == RUN_TASK else "") + alerts, r("accept/checks.json"))

    def user_fail(task: str) -> tuple[str, list[str]] | None:
        """0.8.2: a FAIL whose evidence holds a cause only the user can settle (an undeclared dependency, an edited
        touch list) goes to the user like a refused PASS, not to Work, whose tries it would use up for nothing."""
        if task not in lv:
            return None
        v = read_json(lv[task], {}) or {}
        if v.get("verdict") != "FAIL":
            return None
        ev = read_json(rd / str(v.get("evidence", "")), {}) or {}
        ups = [f"evidence: {x}" for x in ev.get("problems") or [] if refusal_owner(f"evidence: {x}") == "user"]
        return refused(task, lv[task], ups) if ups else None

    def more_try(task: str) -> str:  # 0.8.2: the command comes with the question, not after the yes
        return (f'On their yes to one more try: cupid verdict run {task if judge_mode(rd) != "once" else RUN_TASK} '
                '--extra-try --approved "<their words>"')

    def refused(task: str, vpath: Path, reasons: list[str]) -> tuple[str, list[str]]:
        """0.8.2: a verdict the helper refused goes to whoever can fix the reason, never to a fresh Test by habit."""
        evf = rd / "evidence" / f"{task}-{run_try(rd, task)}.json"
        ev_head = (read_json(evf, {}) or {}).get("head")
        if ev_head and ev_head != head and not work_since:
            # 0.8.2: the refusal judged an older tree, and the newer one was judged since (a task tried again): the
            # verdict is judged again on the tree as it is now, not acted on
            return (f"{task}'s refused verdict judged an earlier tree: start a fresh Test "
                    f"({test_who()}): cupid verdict run {task}, then "
                    f"verdict/{task}-<try>.json" + (screen if task == RUN_TASK else "") + alerts, r("accept/checks.json"))
        owners = {refusal_owner(x) or "user" for x in reasons}  # no owner known: the user decides, never a loop
        take_out = f'cupid state step "decision {task}: take out: <their words>"'
        why = "; ".join(reasons)[:240]
        if "user" in owners:
            acted = user_acted_since(rd, evf)
            if acted == "take out":  # 0.8.2: the user said take it out: Work removes it, with the reason as evidence
                t = task if task != RUN_TASK else task_for_reasons(rd, wt, reasons, read_json(vpath, {}) or {})
                return work_packet(t, task_tries(rd, t), f"evidence/{evf.name}", len(work_reports(rd, t)) + 1)
            if acted:  # 0.8.2: they answered (a new freeze, a re-lock, a list put back, a decision): judge what's there
                # now; the old evidence no longer decides. If the cause is still there, the new evidence says so again.
                return (f"the user answered {task}'s stop ({acted}): start a fresh Test "
                        f"({test_who()}) to judge it as it is now: cupid verdict run "
                        f"{task}, then verdict/{task}-<try>.json" + (screen if task == RUN_TASK else "") + alerts,
                        r("accept/checks.json"))
        if "user" in owners and all(re.search(r"touch\.txt|deps\.txt", x) for x in reasons
                                    if (refusal_owner(x) or "user") == "user"):
            # 0.8.2: proving the checks again can't settle an edited touch list or dependency list
            return (f"stop: {task}'s verdict is refused because touch.txt or deps.txt was changed by hand ({why}). "
                    "Tell the user what changed. Put it back, or, on their yes, widen the touch list with cupid lock "
                    "touch <path> --approved \"<their words>\"; a new dependency goes back to Brain and a new freeze "
                    f"of the spec with their yes ({LOCK_SPEC}). If they'd rather Work takes it out: {take_out}"
                    + alerts, r(f"verdict/{vpath.name}"))
        if "user" in owners:
            allow = (f"to allow a new dependency, add it to deps.txt and freeze the spec again with their yes ({LOCK_SPEC}); "
                     if re.search(r"dependency manifests", why) else "")
            return (f"stop: {task}'s verdict is refused for a reason only the user can settle ({why}). Tell the user "
                    f"what it says in plain words; nothing more is judged until it's settled. Their answer: {allow}"
                    f"to have Work take it out: {take_out}; to go on with the checks proven again: {FORCE_LOCK} (run it "
                    "once without --approved first, so the question is recorded)" + alerts, r(f"verdict/{vpath.name}"))
        if "report" in owners:
            fix = evidence_fix(rd, wt, evf, None if task == RUN_TASK else task)
            if fix:
                return fix_step(root, rd, fix) + alerts, r(f"evidence/{evf.name}")
            if owners == {"report"} and evf.is_file() and any(
                    f.stat().st_mtime > evf.stat().st_mtime for f in (rd / "work").glob("*.md")):
                # 0.8.2: the report was fixed after this evidence: only Test is needed, Work has no code to change
                return (f"{task}'s report was fixed: start a fresh Test ({test_who()}) "
                        f"to judge it again: cupid verdict run {task}, then verdict/{task}-<try>.json"
                        + (screen if task == RUN_TASK else "") + alerts, r("accept/checks.json"))
            owners.add("work")
        if "work" in owners:
            work_reasons = [x for x in reasons if refusal_owner(x) in ("work", "report")]
            other = named_task(rd, wt, work_reasons) if task != RUN_TASK else ""
            # 0.8.2: a file another task's try added shows in this task's range too (T5's stray in T1's evidence):
            # the task that added it fixes it, or Work on this task was sent back for ever
            t = (other or task) if task != RUN_TASK else task_for_reasons(rd, wt, reasons, read_json(vpath, {}) or {})
            tries = task_tries(rd, t)
            if tries >= 3 + _extra(t):
                return (f"{t} used {tries} tries (D5) and its verdict is still refused ({why}): stop and give the user "
                        f"options (more tries, change the spec, stop the run). {more_try(t)}" + alerts,
                        r(f"verdict/{vpath.name}"))
            return work_packet(t, tries, f"evidence/{evf.name}", len(work_reports(rd, t)) + 1)
        return (f"{task}'s verdict was refused for how it was written, not for the code ({why}): start a fresh Test "
                f"({test_who()}) to judge it again and avoid that: cupid verdict run "
                f"{task}, then verdict/{task}-<try>.json" + (screen if task == RUN_TASK else "") + alerts,
                r("accept/checks.json"))

    for t in task_ids(rd) or ["T1"]:  # Work's BLOCKED isn't built, in either mode (0.8.1)
        reps = work_reports(rd, t)
        if reps and work_blocked(rd, reps[-1]) and blocked_since_user(rd, t) >= STEP_LIMIT:
            # 0.8.2: Lead's own decision each time reset everything, so BLOCKED could repeat for ever
            return (f"stop: Work answered BLOCKED on {t} {blocked_since_user(rd, t)} times, each after a decision. "
                    "Tell the user what it keeps asking for and the options, and ask how to go on; log their answer "
                    f'with cupid state step "decision {t}: user: <their words>" (or, if they left such choices to you: '
                    f'"decision {t}: lead\'s pick: <your choice> (user said: <their words>)") and ask for the next step again'
                    + alerts, r(f"work/{reps[-1].name}", "spec.md"))
        if reps and work_blocked(rd, reps[-1]):  # 0.8.1: in a small run earlier tasks' commits are unjudged
            return (f"Work answered BLOCKED on {t} (work/{reps[-1].name}): read its reason and options. A wider touch "
                    f"list needs the user's yes (cupid lock touch); a change to what gets built goes back to Brain "
                    f"and the user; otherwise decide, record it with cupid state step \"decision {t}: <what and why>\" "
                    "and ask again for the packet, then give Work your decision with it" + alerts,
                    r(f"work/{reps[-1].name}", "spec.md"))
    doubt = lead_doubt(rd, lv)
    if doubt:
        t, why, same = doubt
        if same >= 2:  # 0.9.0: a fresh Test already passed this code once after a doubt: the user decides
            return (f"stop: you doubted {t}'s PASS again on the same code ({why}), and the fresh Test passed it. Tell "
                    "the user your concern in plain words and the options: go on with this PASS, or revise the spec "
                    f'with them (a new freeze). Log their answer with cupid state step "decision {t}: user: <their '
                    'words>" and ask for the next step again' + alerts, r(f"verdict/{lv[t].name}"))
        return (f"you doubted {t}'s PASS ({why}): start a fresh Test ({test_who()}) "
                f"and give it your concern to look at closely: cupid verdict run {t}, then verdict/{t}-<try>.json"
                + (screen if t == RUN_TASK else "") + alerts, r("accept/checks.json"))
    if judge_mode(rd) == "once":
        # 0.8.0, judge once: a small run (the helper decides from tasks.md's sizes) is built task by task and judged
        # one time, by one fresh Test, on the whole tree. The run verdict was always the proof; for a small run the
        # per-task verdicts on the way cost a Test session each and proved nothing it doesn't.
        built = {t: [f for f in work_reports(rd, t) if not read_work_report(f).lstrip().startswith("BLOCKED")]
                 for t in task_ids(rd) or ["T1"]}  # a BLOCKED answer built nothing
        rv = read_json(lv[RUN_TASK], {}) if RUN_TASK in lv else None
        rv_ok = rv and rv.get("verdict") == "PASS" and check_verdict(lv[RUN_TASK], rd, root)["status"] == "valid"
        todo = [t for t, reps in built.items() if not reps]
        if not todo and not work_since and unjudged(RUN_TASK):
            return judge_again(RUN_TASK)
        for t in built:  # a task judged on its own anyway: its FAIL (or a broken PASS) must be dealt with
            if t not in lv:
                continue
            tv = read_json(lv[t], {}) or {}
            chk = check_verdict(lv[t], rd, root)
            if chk["status"] != "invalid" and tv.get("verdict") == "PASS":
                continue
            fix = evidence_fix(rd, wt, rd / "evidence" / f"{t}-{run_try(rd, t)}.json", t) if not work_since else None
            if fix:
                return fix_step(root, rd, fix) + alerts, r(f"evidence/{t}-{run_try(rd, t)}.json")
            if work_since:
                return (f"{t}'s latest verdict is {tv.get('verdict')} and its code changed since: start a fresh Test "
                        f"({test_who()}) to judge it again: cupid verdict run {t}, "
                        f"then verdict/{t}-<try>.json" + alerts, r("tasks.md", "accept/checks.json"))
            if chk["status"] == "invalid":
                return refused(t, lv[t], chk["reasons"])
            if tv.get("verdict") == "FAIL":
                return work_packet(t, counted_fails(rd, t), f"evidence/{t}-{run_try(rd, t)}.json",
                                   task_tries(rd, t) + 1)
        if not rv_ok:
            if todo:
                return work_packet(todo[0], 0, "none", len(work_reports(rd, todo[0])) + 1)
            run_ev = rd / "evidence" / f"{RUN_TASK}-{run_try(rd, RUN_TASK)}.json"
            newer_report = run_ev.is_file() and any(reps and reps[-1].stat().st_mtime > run_ev.stat().st_mtime
                                                    for reps in built.values())
            if work_since or not rv or newer_report:
                return (f"every task is built: start a fresh Test ({test_who()}) for the "
                        "one verdict this run gets (judge once: small run): cupid verdict run RUN, then verdict/RUN-<try>.json "
                        "covering every criterion" + screen + alerts, r("spec.md", "tasks.md", "accept/checks.json"))
            fix = evidence_fix(rd, wt, run_ev, None)  # a report or a stray commit: only Work can fix it, no try
            if fix:
                return fix_step(root, rd, fix) + alerts, r(f"evidence/{run_ev.name}")
            if rv.get("verdict") in ("SPEC_GAP", "BLOCKED"):
                return (f"the run verdict is {rv['verdict']}: Brain revises the spec (SPEC_GAP) or you decide (BLOCKED); "
                        "changes to what gets built need the user's yes. If Test was only missing something it has now, a "
                        f"fresh Test ({test_who()}) can judge it again: cupid verdict run RUN"
                        + screen + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
            if rv.get("verdict") == "FAIL":
                uf = user_fail(RUN_TASK)
                if uf:
                    return uf
                task = failing_task(rd, rv)
                tries = task_tries(rd, task)
                if tries >= 3 + _extra(task):
                    return (f"{task} failed {tries} tries (D5): stop and give the user options (more tries, change the "
                            f"spec, stop the run). {more_try(RUN_TASK)}" + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
                return work_packet(task, tries, f"evidence/{run_ev.name}", tries + 1)
            return refused(RUN_TASK, lv[RUN_TASK], check_verdict(lv[RUN_TASK], rd, root)["reasons"])
    for task in task_ids(rd) or ["T1"] if judge_mode(rd) != "once" else []:
        if not work_since and unjudged(task):
            return judge_again(task)
        v = read_json(lv[task], {}) if task in lv else None
        if v and v.get("verdict") == "FAIL" and not work_since and not report_since(rd, task, lv[task]):
            uf = user_fail(task)
            if uf:
                return uf
        if v and v.get("verdict") == "FAIL" and counted_fail(rd, lv[task]) and not work_since:
            used = max(counted_fails(rd, task), task_tries(rd, task))
            if used >= 3 + _extra(task):  # 0.8.2: before a claim or report fix,
                return (f"{task} used {used} tries (D5): stop and give the user options (more tries, change the "  # which
                        f"spec, stop the run). {more_try(task)}" + alerts, r(f"verdict/{lv[task].name}"))  # can't help
        if v and v.get("verdict") == "PASS" and report_since(rd, task, lv[task]) and not unjudged(task):
            # 0.8.2: Work tried this task again (after a failed run verdict): its own tests and report are checked only
            # in a task's evidence, so the task is judged on its own before the run verdict, or a failing test lands
            return (f"{task} has a new try since its PASS: start a fresh Test ({test_who()}): "
                    f"cupid verdict run {task}, then verdict/{task}-<try>.json citing that evidence" + alerts,
                    r("tasks.md", "accept/checks.json"))
        if v and v.get("verdict") == "PASS":
            chk = check_verdict(lv[task], rd, root)
            if chk["status"] != "invalid":
                continue  # valid, or superseded/stale: sound when made; the run verdict decides
            # 0.8.0: a PASS that stopped counting (an older version's evidence, a broken seal) is never "done".
            # Its code didn't change, so only Test runs again; Work isn't asked for anything.
            if work_since:  # Work changed it since: Test judges the new commit
                return (f"start a fresh Test ({test_who()}): cupid verdict run {task}, "
                        f"then verdict/{task}-<try>.json citing that evidence" + alerts,
                        r("tasks.md", "accept/checks.json"))
            return refused(task, lv[task], chk["reasons"])
        fails = counted_fails(rd, task)
        built = [f for f in work_reports(rd, task) if not read_work_report(f).lstrip().startswith("BLOCKED")]
        mine = re.match(rf"{re.escape(task)} try\b", _git(["log", "-1", "--format=%s"], cwd=wt, check=False))
        claimed = claimed_by(head, reported_commits(rd, task))
        if work_since and mine and not claimed and not report_since(rd, task, lv.get(task)):
            # 0.8.2: Work committed and stopped before its report: Work finishes it (same try), Test isn't sent to
            # judge a commit with no report (its FAIL cost nothing and the next packet was a new try)
            n = int(re.search(r"try (\d+)", _git(["log", "-1", "--format=%s"], cwd=wt, check=False)).group(1))
            return work_packet(task, fails, f"evidence/{task}-{run_try(rd, task)}.json" if fails else "none", n,
                               carry=True)
        if (work_since and (built or mine)) or (v and report_since(rd, task, lv[task])) or (not v and built):
            # 0.8.2: a new commit that isn't this task's (an earlier task's, moved by a rebase) doesn't make an
            # unbuilt task judgeable: Test would spend a try on nothing
            return (f"start a fresh Test ({test_who()}): cupid verdict run {task}, then "
                    f"verdict/{task}-<try>.json citing that "
                    "evidence" + alerts, r("tasks.md", "accept/checks.json"))
        if v and v.get("verdict") in ("SPEC_GAP", "BLOCKED"):
            return (f"{task} is {v['verdict']}: Brain ({role_pick(root, 'brain', micro=meta.get('mode') == 'exec')}) revises the spec (SPEC_GAP) or you decide (BLOCKED); "
                    "changes to what gets built need the user's yes. If Test was only missing something it has now, a "
                    f"fresh Test ({test_who()}) can judge it again: cupid verdict run {task}"
                    + alerts, r(f"verdict/{lv[task].name}"))
        fix = evidence_fix(rd, wt, rd / "evidence" / f"{task}-{run_try(rd, task)}.json", task) if v else None
        if fix:  # a FAIL caused only by the report or a stray commit is fixed by a report, not a new try
            return fix_step(root, rd, fix) + alerts, r(f"evidence/{task}-{run_try(rd, task)}.json")
        used = max(fails, task_tries(rd, task))  # 0.8.2: the same count `cupid verdict run` uses
        if used >= 3 + _extra(task):
            return (f"{task} used {used} tries (D5): stop and give the user options (more tries, change the spec, "
                    f"stop the run). {more_try(task)}" + alerts, r(f"verdict/{lv[task].name}"))
        evidence = f"evidence/{task}-{run_try(rd, task)}.json" if fails else "none"
        return work_packet(task, fails, evidence, run_try(rd, task) + 1)
    if RUN_TASK not in lv or (read_json(lv[RUN_TASK], {}) or {}).get("verdict") != "PASS":
        if not work_since and unjudged(RUN_TASK):
            return judge_again(RUN_TASK)
        if RUN_TASK in lv and (read_json(lv[RUN_TASK], {}) or {}).get("verdict") == "FAIL" and not work_since:
            # 0.8.2: like a small run's, the FAIL goes to the task that owns it (a criterion, or a problem in its
            # code the task verdict didn't see), within that task's tries; it stopped for the user every time
            rv = read_json(lv[RUN_TASK], {}) or {}
            rhead = (read_json(rd / str(rv.get("evidence", "")), {}) or {}).get("head")
            if rhead != head or check_verdict(lv[RUN_TASK], rd, root)["status"] != "valid":
                # 0.8.2: that FAIL judged an older tree (a task was tried again since) or no longer counts (a record
                # re-made): a fresh run verdict, not Work on a task that's already fixed
                return (f"the run verdict failed on an earlier tree: start a fresh Test ({test_who()}) "
                        "for the run verdict: cupid verdict run RUN, then verdict/RUN-<try>.json covering every criterion"
                        + screen + alerts, r("accept/checks.json"))
            uf = user_fail(RUN_TASK)
            if uf:
                return uf
            task = failing_task(rd, rv)
            tries = task_tries(rd, task)
            if tries >= 3 + _extra(task):
                return (f"the run verdict failed and {task} used {tries} tries (D5): stop and give the user options "
                        f"(more tries, change the spec, stop the run). {more_try(task)}" + alerts,
                        r(f"verdict/{lv[RUN_TASK].name}"))
            return work_packet(task, tries, f"evidence/{RUN_TASK}-{run_try(rd, RUN_TASK)}.json", tries + 1)
        if RUN_TASK not in lv and reuse_candidate(root, rd):  # nothing can have changed since Test passed it
            return ("every task passed and the final tree is the one Test already passed, under the same checks: "
                    f"cupid verdict reuse && cupid verdict check (if reuse refuses, start a fresh Test ({test_who()}) for the run "
                    "verdict: cupid verdict run RUN)" + screen + alerts, [])
        return (f"every task passed: start a fresh Test ({test_who()}) for the run verdict: cupid verdict run RUN, then "
                "verdict/RUN-<try>.json covering every criterion" + screen + alerts, r("accept/checks.json"))
    uf = meta.get("user_fail") or {}
    if uf and uf.get("head") == head:  # 0.9.0: the user tried it and it didn't work; nothing changed since
        cid = frozen_core(rd).get("id", "")
        task = next((t for t, cs in task_criteria(rd).items() if cid in cs), (task_ids(rd) or ["T1"])[0])
        try:
            write_text_atomic(rd / "user-fail.md", f"# What the user saw\n\n{uf.get('words', '')}\n")
        except OSError:
            pass
        return work_packet(task, counted_fails(rd, task), "user-fail.md (the user tried the app and this is what "
                           "they saw: first reproduce it, then fix the code; don't change a check)", run_try(rd, task) + 1)
    rchk = check_verdict(lv[RUN_TASK], rd, root)
    if rchk["status"] == "invalid" and not work_since:  # 0.8.2: a refused run PASS goes to whoever can fix it
        return refused(RUN_TASK, lv[RUN_TASK], rchk["reasons"])
    if work_since or rchk["status"] in ("stale", "superseded"):  # Work fixed what the run verdict was refused for,
        # or the tree moved since (a rebase): a fresh Test judges the tree as it is now, once
        return (f"the code changed since the run verdict: start a fresh Test ({test_who()}) "
                "for the run verdict: cupid verdict run RUN, then verdict/RUN-<try>.json covering every criterion"
                + screen + alerts, r("accept/checks.json"))
    problems = merge_problems(root, rd)
    if problems:
        return f"merge is waiting: {problems[0]}" + alerts, r(f"verdict/{lv[RUN_TASK].name}")
    flags, untried = run_flags(rd), core_untried(rd)
    if untried:  # 0.9.0: nobody here could try the core use, so the user does, before anything lands as proven
        return ("before the merge, run cupid state merge once (it records the question and refuses), then: "
                + merge_question(rd, meta, flags, untried) + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
    if flags:
        return ("before the merge, run cupid state merge once (it records the question and refuses), tell the user "
                "these flags and merge only on their yes: " + "; ".join(flags[:4]) + '. On their yes: cupid state merge --approved '
                '"<their words>"' + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
    if not merge_covered(rd):  # a plan frozen before its question covered the merge
        return ("before the merge, run cupid state merge once (it records the question and refuses), then: "
                + merge_question(rd, meta, flags, untried) + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
    return ("cupid state merge (no new question: the user's yes to the plan covered a merge with every check passed "
            "and nothing flagged, and that's where it stands)" + alerts, r(f"verdict/{lv[RUN_TASK].name}"))


# Write less (0.6.0): Cupid's own checklist, asked in an order any model can follow. It shapes how code is
# written, never what the spec asks for. Steps 1, 2 and 4 are partly checked by the helper (dead code blocks,
# a copied function and an over-budget diff are flagged); step 3 by the deps.txt check; the rest is advice.
WRITE_LESS = ("write less, in order: 1 does a criterion need it? no: leave it out; 2 already in this project "
              "(Codanna)? reuse it; 3 does the standard library or a deps.txt package do it? use that; 4 smallest "
              "change that passes, keeping the input checks, error handling and security the criteria need; ")


def write_less(meta: dict) -> str:
    """The packet's write-less line, or nothing when the run was started with write_less off (the A/B's other arm)."""
    return WRITE_LESS if meta.get("write_less", True) is not False else ""


def collect_lessons(rd: Path) -> list[dict]:
    """What went wrong in a run and why: role issues, failed tries, BLOCKED
    and SPEC_GAP, evidence problems, hook alerts, the user's corrections, Lead's decisions, an abandoned end.
    Read from the files; feeds the Lead's end-of-run "fix it?" list and the incident note."""
    out = []
    for f in sorted((rd / "verdict").glob("*.json")):
        v = read_json(f, {}) or {}
        src = f"verdict/{f.name}"
        for i in v.get("issues") or []:
            if isinstance(i, dict) and i.get("what"):
                out.append({"role": "test", "what": i["what"], "why": i.get("why", ""), "instead": i.get("instead", ""),
                            "source": src})
        if v.get("verdict") in ("FAIL", "SPEC_GAP", "BLOCKED"):
            missed = "; ".join(str(m) for m in (v.get("missed") or [])[:3])
            out.append({"role": "test", "what": f"{v.get('task')} try {v.get('try')} ended {v.get('verdict')}",
                        "why": missed or "see the verdict", "source": src})
    for f in sorted((rd / "evidence").glob("*.json")):
        for prob in (read_json(f, {}) or {}).get("problems") or []:
            out.append({"role": "helper", "what": prob, "why": "found by cupid verdict run", "source": f"evidence/{f.name}"})
    for f in sorted((rd / "work").glob("*.md")):
        text = read_work_report(f)
        if text.lstrip().startswith("BLOCKED"):
            out.append({"role": "work", "what": "BLOCKED", "why": " ".join(text.split())[8:200], "source": f"work/{f.name}"})
        for line in re.findall(r"^issue:\s*(.+)$", text, flags=re.M):
            parts = [x.strip() for x in line.split("|")]
            out.append({"role": "work", "what": parts[0], "why": parts[1] if len(parts) > 1 else "",
                        "instead": parts[2] if len(parts) > 2 else "", "source": f"work/{f.name}"})
    if (rd / "alerts.md").exists():
        for line in (rd / "alerts.md").read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append({"role": "hook", "what": line.lstrip("- ")[:200], "why": "a guardrail hook flagged it",
                            "source": "alerts.md"})
    meta = run_meta(rd)
    for e in meta.get("log", []):
        step = str(e.get("step", ""))
        if step.lower().startswith(("correction", "decision")):
            out.append({"role": "lead", "what": step[:200], "why": "logged by Lead", "source": "run.json"})
    if meta.get("status") == "abandoned":
        out.append({"role": "lead", "what": "the run was abandoned", "why": "left active by a closed session",
                    "source": "run.json"})
    return out


def write_lessons(root: Path, rd: Path) -> dict:
    items = collect_lessons(rd)
    meta = run_meta(rd)
    head = f"## {rd.name} ({meta.get('status', 'active')})"
    lines = [head, ""] + ([f"- [{i['role']}] {i['what']}. Why: {i['why']}" + (f". Instead: {i['instead']}"
                                                                         if i.get("instead") else "")
                          for i in items] or ["- nothing went wrong"])
    text = "\n".join(lines) + "\n"
    write_text_atomic(rd / "lessons.md", "# Lessons\n\n" + text)
    log = cupid_dir(root) / "lessons.md"

    def add_once():  # once per run, however often it's asked
        old = log.read_text(encoding="utf-8") if log.is_file() else "# Cupid.js lessons\n"
        if f"## {rd.name} " not in old:
            write_text_atomic(log, old.rstrip("\n") + "\n\n" + text)
    with locked(log):
        add_once()
    return {"lessons": len(items), "file": str(rd / "lessons.md"), "log": str(log)}


def render_state_md(root: Path) -> None:
    """state.md, at most STATE_CAP bytes for any run size: the user's words, where the run is, the next step."""
    rd = active_run(root)
    nxt, paths = next_action(root, rd)
    if not rd:
        write_text_atomic(cupid_dir(root) / "state.md", f"# Cupid.js state\n\nNo active run.\n\n## Next\n{nxt}\n")
        return
    m = run_meta(rd)
    verdicts = [f"- {_verdict_label(t)} try {(read_json(v, {}) or {}).get('try')}: "
                f"{(read_json(v, {}) or {}).get('verdict')}" for t, v in sorted(latest_verdicts(rd).items())]
    tokens = read_json(rd / "tokens.json", {}) or {}
    per_role: dict[str, int] = {}
    for rec in tokens.values():
        per_role[rec.get("role", "?")] = per_role.get(rec.get("role", "?"), 0) + int(rec.get("total", 0))
    alerts = (rd / "alerts.md").read_text(encoding="utf-8").strip().splitlines()[-3:] if (rd / "alerts.md").exists() else []

    def body(words: str, vs: list[str], al: list[str]) -> str:
        out = ["# Cupid.js state", ""] + (["## Degraded guarantees", *[f"- {g[:200]}" for g in degraded(m)], ""]
                                          if degraded(m) else []) + [f"Run: {m.get('id')} ({m.get('mode')}, {m.get('status')})",
               f"Step: {str(m.get('step', ''))[:200]}", "", "## The user's words", words, "", "## Verdicts", *(vs or ["- none yet"])]
        if per_role:
            out += ["", "## Tokens", ", ".join(f"{r} {n:,}" for r, n in sorted(per_role.items()))]
        if al:
            out += ["", "## Alerts", *[a[:200] for a in al]]
        out += ["", "## Next", nxt, "", "## Paths", *[f"- {p}" for p in paths]]
        return "\n".join(out) + "\n"

    words = _brief_words(rd)
    text = body(words[:600], verdicts, alerts)
    big = lambda s: len(s.encode("utf-8")) > STATE_CAP  # noqa: E731
    while big(text) and alerts:
        alerts = alerts[1:]
        text = body(words[:600], verdicts, alerts)
    if big(text) and len(verdicts) > 3:
        verdicts = verdicts[:1] + [f"- ... {len(verdicts) - 3} more in verdict/"] + verdicts[-2:]
        text = body(words[:300], verdicts, alerts)
    if big(text):
        text = body(words[:120], verdicts[-3:], [])
    write_text_atomic(cupid_dir(root) / "state.md", text.encode("utf-8")[:STATE_CAP].decode("utf-8", "ignore"))


def ensure_cupid_dir(root: Path) -> Path:
    cd = cupid_dir(root)
    cd.mkdir(exist_ok=True)
    gi = cd / ".gitignore"
    if not gi.exists():  # D2: gitignored by default, without touching the project's own .gitignore
        gi.write_text("*\n", encoding="utf-8")
    return cd


def next_number(folder: Path) -> int:
    nums = [int(p.name.split("-")[0]) for p in folder.glob("*") if p.name.split("-")[0].isdigit()]
    return max(nums, default=0) + 1


def latest_verdicts(rd: Path) -> dict[str, Path]:
    best: dict[str, tuple[int, Path]] = {}
    for p in (rd / "verdict").glob("*.json"):
        m = re.match(r"^(.+)-(\d+)\.json$", p.name)
        if not m:
            continue
        task, tr = m.group(1), int(m.group(2))
        if task not in best or tr > best[task][0]:
            best[task] = (tr, p)
    return {k: v[1] for k, v in best.items()}


def task_sizes(rd: Path) -> dict[str, str]:
    """Each task's size, read the way `cupid lock spec` checks it: the size word anywhere in the task's section."""
    tf = rd / "tasks.md"
    body = tf.read_text(encoding="utf-8") if tf.exists() else ""
    sizes = {}
    for m in re.finditer(r"^#+\s*(T\d+)\b(.*?)(?=^#+\s*T\d+\b|\Z)", body, flags=re.M | re.S):
        sz = re.search(r"\b(tiny|medium|large)\b", m.group(2), flags=re.I)
        sizes[m.group(1)] = sz.group(1).lower() if sz else ""
    return sizes


def task_ids(rd: Path) -> list[str]:
    tf = rd / "tasks.md"
    if not tf.exists():
        return []
    return re.findall(r"^#+\s*(T\d+)\b", tf.read_text(encoding="utf-8"), flags=re.M)


SKIPPABLE_TOOLS = {"codanna": "Work and Test read code without Codanna's index (more tokens, no impact analysis)",
                   "context-mode": "big tool output reaches the context in full (more tokens, faster compaction)"}


CODE_EXTS = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".c", ".h",
             ".cpp", ".hpp", ".rb", ".php", ".swift", ".scala", ".lua", ".sh", ".ps1"}
NOT_CODE = {"docs", "doc", "public", "dist", "build", "out", "vendor", "third_party", "node_modules", "archive",
            "examples", "assets", "static", "coverage", "site", "bin"}


def code_folders(root: Path) -> list[str]:
    """The folders Codanna should index (0.9.0): top-level folders git tracks code in, minus docs, built copies,
    vendored code and archives, so one index doesn't hold the same code twice. Code at the top level, or nothing
    found, means the whole project (".")."""
    files = (_git(["ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, check=False) or "").splitlines()
    # 0.9.1: files not committed yet count too, so a new repo with its code in src/ isn't told to index "."
    tops, loose = set(), False
    for f in files:
        parts = f.split("/")
        if Path(f).suffix.lower() not in CODE_EXTS:
            continue
        if len(parts) == 1:
            loose = True
        elif parts[0].lower() not in NOT_CODE and not parts[0].startswith("."):
            tops.add(parts[0])
    return ["."] if loose or not tops else sorted(tops)


def codanna_index(root: Path) -> tuple[str, str, str]:
    """Whose Codanna index this project gets (0.6.1). Codanna looks for `.codanna` in the folder and then up through
    its parents, so a project without its own index silently reads a parent folder's, which may point at other or
    deleted files. Returns (ok | broken | missing, what was found, the fix)."""
    fix = f'in {root}: codanna init, then codanna index {" ".join(code_folders(root))}'
    if (root / ".codanna").is_dir():
        return "ok", "this project's own index (.codanna)", ""
    home = Path.home().resolve()
    for p in root.parents:
        # 0.9.0 (a self-test on the user's PC): ~/.codanna is Codanna's own settings folder, not a project's index,
        # so a project under the home folder with no index of its own is "missing", not "broken"
        if p.resolve() == home:
            continue
        if (p / ".codanna").is_dir():
            return "broken", (f"no index here, so Codanna uses the one in {p}, built for other files"), fix
    return "missing", "no index in this project yet", fix


def run_skills(rd: Path) -> list[str]:
    f = rd / "skills.txt"
    return [s.strip() for s in f.read_text(encoding="utf-8").splitlines() if s.strip()] if f.exists() else []


def registry() -> dict:
    return read_json(data_dir() / "skills" / "registry.json", {}) or {}


SKILL_RUNTIME_LEFTOVERS = {"__pycache__", ".pytest_cache", "node_modules", ".DS_Store"}


def skill_hash(d: Path) -> str:
    """One hash over every file of a skill folder (path and content), so any change shows. 0.9.1: what running the
    skill's own scripts leaves behind (__pycache__ and the like) isn't a change to the skill."""
    parts = [f"{p.relative_to(d).as_posix()}:{sha256_file(p)}" for p in sorted(d.rglob("*")) if p.is_file()
             and not SKILL_RUNTIME_LEFTOVERS & set(p.relative_to(d).parts) and p.suffix != ".pyc"]
    return sha256_bytes("\n".join(parts).encode())


def skill_roles(name: str, reg: dict | None = None) -> list[str]:
    """The roles a skill was installed for (0.9.1). A skill nobody registered goes to Work, as before."""
    return (reg if reg is not None else registry()).get(name, {}).get("roles") or ["work"]


def role_skills(rd: Path, role: str, meta: dict | None = None) -> list[str]:
    """The skills this run hands to `role` (0.9.1): in skills.txt, not skipped, installed for that role."""
    skipped, reg = overrides(meta if meta is not None else run_meta(rd)), registry()
    return [s for s in run_skills(rd) if s not in skipped and role in skill_roles(s, reg)]


def skill_read_paths(rd: Path, role: str, meta: dict | None = None) -> list[str]:
    """Where each of the role's skills is (0.9.1): the SKILL.md in Cupid's skill store, so the packet names a file
    that exists. Not installed: its name only (preflight already stops the run for it)."""
    reg = registry()
    return [(Path(reg[s]["path"]) / "SKILL.md").as_posix() if reg.get(s, {}).get("path") else s
            for s in role_skills(rd, role, meta)]


def installed_skills_text() -> str:
    """For the step where Brain plans (0.9.1): the installed skills, so skills.txt can name them at all."""
    reg = registry()
    names = [f"{n} ({', '.join(skill_roles(n, reg))})" for n in sorted(reg) if not n.startswith("_")]
    return ("; installed skills (skills.txt lists the ones this plan needs; cupid state skills shows them): "
            + ", ".join(names[:20])) if names else ""


def overrides(meta: dict) -> dict:
    return {o["item"]: o for o in meta.get("overrides", [])}


def degraded(meta: dict, rd: Path | None = None) -> list[str]:
    """What the run lost by each item the user chose to skip ("Degraded guarantees")."""
    out = []
    for item, o in overrides(meta).items():
        lost = SKIPPABLE_TOOLS.get(item) or f"skill {item} was not delivered, so its method and evidence weren't required"
        out.append(f"{item} skipped ({o.get('reason', 'no reason given')}): {lost}")
    return out


def task_side_effects(rd: Path) -> dict[str, str]:
    """Tasks with effects outside the repo (deploy, migration, external call, email): `Side effects: ...` in tasks.md."""
    tf = rd / "tasks.md"
    if not tf.exists():
        return {}
    out, cur = {}, None
    for line in tf.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^#+\s*(T\d+)\b", line)
        if m:
            cur = m.group(1)
            continue
        m = re.match(r"^\s*[-*]?\s*Side effects?\s*:\s*(.+)$", line, flags=re.I)
        if m and cur and m.group(1).strip().lower() not in ("none", "no", "-"):
            out[cur] = m.group(1).strip()
    return out


def side_effect_answer(meta: dict, task: str, n: int) -> str | None:
    """What the user said happened to a side-effect task's try, from Lead's log: done, not-done or unknown."""
    ans = None
    for e in meta.get("log", []):
        m = re.match(rf"^side effects {re.escape(task)} try {n}\s*:\s*(done|not-done|unknown)\b",
                     str(e.get("step", "")), flags=re.I)
        if m:
            ans = m.group(1).lower()
    return ans


ONCE_MAX_TASKS = 3  # PLACEHOLDER: judge once up to this many tasks, none sized large (to be measured on real runs)


def planned_judge(rd: Path) -> str:
    """How this run gets judged, decided by the helper from tasks.md, never by a model: 'once' (one run verdict on
    the whole tree) for a small run, 'each' (a verdict per task, then the run verdict) otherwise."""
    ids, sizes = task_ids(rd), task_sizes(rd)
    return "once" if len(ids) <= ONCE_MAX_TASKS and "large" not in sizes.values() else "each"


def judge_mode(rd: Path, meta: dict | None = None, sealed: dict | None = None) -> str:
    """Fixed when the checks are first locked, so a run never switches mid-way. A run locked before 0.8.0 keeps
    the per-task path it started on."""
    meta = run_meta(rd) if meta is None else meta
    sealed = read_seal(rd)[0] if sealed is None else sealed
    if (sealed or {}).get("judge") in ("once", "each"):  # 0.8.1: the seal decides; run.json is only a copy
        return sealed["judge"]
    if meta.get("judge") == "each":
        return "each"
    if meta.get("judge") == "once":  # locked by 0.8.0, before the seal held it: only if the plan still says so
        return "once" if planned_judge(rd) == "once" and verify_frozen_tasks(rd) else "each"
    return "each" if (rd / "accept.lock").exists() else planned_judge(rd)


def verify_frozen_tasks(rd: Path) -> bool:
    """tasks.md is the one frozen with the spec (its sizes decide the judging mode)."""
    lock = read_json(rd / "spec.lock", {}) or {}
    return not lock.get("tasks_sha256") or not (rd / "tasks.md").exists() or \
        sha256_file(rd / "tasks.md") == lock["tasks_sha256"]


def unreadable_reports(rd: Path, task: str) -> list[str]:
    """Reports Work wrote that no check can read (0.9.0): a file in work/ not named <task>-<try>.md, or this task's
    newest report with no `commit:` line. One line each, for the packet."""
    w = rd / "work"
    if not w.is_dir():
        return []
    import cupid_verdict
    ids = set(task_ids(rd))
    out = []
    for f in sorted(w.glob("*.md")):
        m = re.match(r"^(.+)-(\d+)$", f.stem)
        if not (m and m.group(1) in ids):
            out.append(f"work/{f.name} isn't read: reports are work/<task>-<try>.md")
    reps = work_reports(rd, task)
    if reps and not re.search(r"^commit:\s*\S+", cupid_verdict.read_work_report(reps[-1]), flags=re.M):
        out.append(f"work/{reps[-1].name} has no `commit:` line it can read")
    return out[:4]


def work_reports(rd: Path, task: str) -> list[Path]:
    return sorted((rd / "work").glob(f"{task}-*.md"), key=lambda p: int(re.sub(r"\D", "", p.stem.rsplit("-", 1)[-1]) or 0))


def own_last_commit(rd: Path, head: str, task: str) -> bool:
    """Is the worktree's commit the one Work's newest report on this task names? Then no one changed the
    code since, another task's Work included."""
    reports = work_reports(rd, task)
    m = re.search(r"\bcommit\W{1,6}([0-9a-f]{7,40})\b", reports[-1].read_text(encoding="utf-8", errors="replace")) \
        if reports else None
    return bool(m and head.startswith(m.group(1)))


STEP_LIMIT = 3  # the same step for the same reason, with the code, plan and locks unchanged, this many times: stop


def _fp(parts: list[str]) -> str:
    return sha256_bytes("\n".join(parts).encode())


def repeated_step(rd: Path, step: str) -> str:
    """'' normally; 'repeat' when `state next` gives the same step as last time and nothing that matters changed;
    'limit' when it has given the same step for the same reason STEP_LIMIT times with the code, the plan and the
    locks unchanged, whatever else changed (0.8.2). What matters: the worktree's commit, the plan and the locks, Work's
    reports, the decisions logged, and the step's own words (which carry its reasons). Not the evidence and verdict
    files a repeated Test step writes itself, which made every repeat look like a change."""
    if re.search(r"^stop:|\(D5\)|\b(give|tell|ask) the user\b", step, re.I):
        return ""  # a step that already waits on the user costs nothing and can't loop: asking again is fine
    wt = rd / "wt"
    code = [_git(["rev-parse", "HEAD"], cwd=wt, check=False) if wt.exists() else ""]
    for name in ("spec.md", "spec.lock", "accept.lock", "tasks.md", "touch.txt", "deps.txt"):
        f = rd / name
        code.append(f"{name}:{sha256_file(f)}" if f.is_file() else name)
    decisions = [e.get("at", "") for e in run_meta(rd).get("log") or []
                 if isinstance(e, dict) and str(e.get("step", "")).startswith("decision")]
    code.append(f"decisions:{len(decisions)}")
    # tries used: each is capped by the three-try stop (D5), so counting them as progress can't make a loop endless,
    # and the Test that judges each new try isn't a repeat
    code.append("tries:" + ",".join(str(task_tries(rd, t)) for t in task_ids(rd)))
    reports = [f"{f.name}:{sha256_file(f)}" for f in sorted((rd / "work").glob("*.md"))] if (rd / "work").is_dir() else []
    key = re.sub(r"\b[0-9a-f]{7,40}\b|(?<!T)\d+", "#", step)[:300]
    # what a step writes itself (evidence, verdicts) is activity, not progress: it tells a step done to no effect
    # (counted) from the same step only read again (not counted; Lead may ask `next` as often as it likes)
    activity = [f.name for d in ("evidence", "verdict") for f in sorted((rd / d).glob("*.json"))] \
        if (rd / "evidence").is_dir() or (rd / "verdict").is_dir() else []
    # the content of Work's reports is progress (a report fix ends a refusal); a report written again unchanged isn't
    contents = sorted({r.split(":", 1)[1] for r in reports})
    now_fp, code_fp = _fp(code + reports + activity + [key]), _fp(code + contents)
    mark = rd / ".next-steps.json"
    st = read_json(mark, {}) or {}
    same = st.get("last") == now_fp
    seen = st.setdefault("counts", {}).get(key) or {}
    n = seen.get("n", 0) if same else seen.get("n", 0) + 1 if seen.get("code") == code_fp else 1
    st["counts"][key] = {"n": max(n, 1), "code": code_fp}
    st["last"] = now_fp
    try:
        write_json(mark, st)
    except OSError:
        pass
    return "limit" if n > STEP_LIMIT else "repeat" if same else ""  # three tries at a step, then the user


def counted_step(rd: Path, nxt: str) -> dict:
    """What a step that comes back too often turns into. Every way Lead gets the step after a verdict goes through
    here, so a loop is counted whichever way Lead asks."""
    given, nxt = nxt, d5_guard(rd, nxt)
    rep = repeated_step(rd, nxt)
    if rep == "limit":  # 0.8.2: never a paid step for ever, whatever changed in between
        return {"next": f"stop: this step has come back {STEP_LIMIT} times for the same reason while the code, the plan "
                        "and the locks stayed the same, so doing it again won't help. Tell the user what keeps "
                        "happening, in a few lines, and ask how to go on; once they answer, log it with cupid state "
                        f'step "decision: <their words>" and ask for the next step again. The step was: {nxt[:300]}',
                "paths": []}
    if rep == "repeat":  # 0.8.1: a loop nobody foresaw shows itself the second time round
        return {"next": nxt, "repeat": "this is the step you were given last time, and nothing in the run changed since. If you "
                          "did it and it didn't take, don't do it again: tell the user what happened and stop"}
    return {"next": nxt} if nxt != given else {}


def d5_guard(rd: Path, step: str) -> str:
    """0.9.0: `next` never names a task's verdict step that `verdict run` would refuse for its three tries (gap_walk
    9094: after a lost record the user's extra try lived in run.json only). Same test as `verdict run`."""
    m = re.search(r"cupid verdict run (T\d+)\b(?! --extra-try)", step)
    if not m or step.startswith("stop"):
        return step
    task = m.group(1)
    meta, sealed, _ = read_pair(rd)
    allowed = 3 + extra_tries(meta, sealed, task)
    used, fails = task_tries(rd, task), counted_fails(rd, task)
    if fails >= allowed or used > allowed:
        return (f"stop: {task} has used its {allowed} tries (D5). Give the user options (one more try, change the "
                f"spec, stop the run); on their yes to one more: cupid verdict run {task} --extra-try --approved "
                '"<their words>"')
    return step


DECISION_HIT: list[str] = []
TRY_ANSWER: dict = {}  # 0.9.0: the user's checked answer to a failed live try, set by decision_words_problem
DECISION_WORDS = re.compile(r"^decision(?:\s+(?:T\d+|RUN|try-\d+))?:\s*(?:user|take out):\s*(?:(?:it )?(?:doesn't|does not|"
                            r"didn't|did not) work:\s*)?(.+)$", re.I | re.S)


# 0.9.0: a choice the user left to Lead ("always choose for me"): Lead's pick, backed by those words, said any time
DECISION_PICK = re.compile(r"^decision(?:\s+(?:T\d+|RUN))?:\s*lead's pick:.*\(user said:\s*(.+?)\)\s*$", re.I | re.S)


def decision_words_problem(root: Path, rd: Path, step: str) -> tuple[str | None, bool]:
    """0.9.0: a `decision ...: user: <their words>` line Lead types is checked like an approval: the words must be in
    a message the user sent since the run's last decision, so Lead can't put words in their mouth. With no record of
    their messages (no hook) it's allowed and marked as Lead's word. Returns (problem, unchecked)."""
    pick = DECISION_PICK.match(step.strip())
    m = pick or DECISION_WORDS.match(step.strip())
    if not m:
        return None, False
    want = _norm(m.group(1))
    entries, ok = read_prompts(root)
    if pick and entries and ok:  # a standing word, said any time in this project; it backs any number of picks
        if any(want and want in _norm(str(e.get("text", ""))) for e in entries):
            return None, False
        return (f"\"{m.group(1)[:80]}\" isn't in any message the user sent: Lead's pick needs their own words "
                "leaving the choice to Lead, quoted exactly; otherwise ask them", False)
    sl = (read_json(seal_path(rd), {}) or {})
    if not entries:
        if sl.get("prompts_seen"):
            return ("the record of the user's messages for this run is missing, so their words can't be checked; ask "
                    "them again", False)
        return None, True
    if not ok:
        return ("the record of the user's messages was changed outside Cupid, so no words in it count; ask the user "
                "again", False)
    since = max([str(e.get("at", "")) for e in run_meta(rd).get("log") or []
                 if isinstance(e, dict) and str(e.get("step", "")).startswith("decision")] or [""])
    used = set(run_meta(rd).get("decision_msgs") or [])
    msgs = [e for e in entries if "h" in e and str(e.get("at", "")) >= since and e["h"] not in used]
    # one reply answers every question asked together ("Yes to all three"): the user's newest message may back more
    # decisions, until they write again. An older one, once used, can't
    newest = next((e for e in reversed(entries) if "h" in e), None)
    if newest and newest["h"] in used and newest not in msgs:
        msgs.append(newest)
    hit = next((e for e in reversed(msgs) if want and want in _norm(str(e.get("text", "")))), None)
    tm = re.match(r"^decision (try-\d+):", step.strip(), re.I)
    if hit and tm:  # 0.9.0: the user's answer to a failed live try: their own reply, after the try
        t = next((x for x in live_tries(rd) if x.get("id") == tm.group(1).lower()), None)
        if not t:
            return f"there's no live try called {tm.group(1)}", False
        if str(hit.get("at", "")) < str(t.get("at", "")):
            return (f"\"{m.group(1)[:80]}\" was said before {t['id']} ran, so it can't answer it: tell the user what "
                    "the try showed and ask them", False)
        TRY_ANSWER.update(id=t["id"], words=str(hit.get("text", ""))[:600])
    if hit:
        DECISION_HIT.append(hit["h"])  # spent once the step is logged: one reply backs one decision
        return None, False
    return (f"\"{m.group(1)[:80]}\" isn't in any message the user sent since the run's last decision: write their "
            "reply exactly (their words, not a summary), or ask them first", False)


def state_doubt(root: Path, rd: Path | None, a) -> int:
    """`cupid state doubt <task|RUN> --reason "<why>"`: Lead, watching for the user, doesn't trust a PASS (a thin
    review, a criterion that reads too easy). The PASS still counts as proof; the doubt only buys one fresh Test with
    the concern, and a second doubt on the same code goes to the user, so a Lead can't object for ever."""
    if not rd:
        die("no active run", 2)
    task = (a.slug or "").upper()
    why = (a.reason or " ".join(a.text or [])).strip()
    if not why:
        die(f'say what worries you: cupid state doubt {task or "<task|RUN>"} --reason "<why, in a line>"', 2)
    lv = latest_verdicts(rd)
    v = read_json(lv[task], {}) if task in lv else {}
    if (v or {}).get("verdict") != "PASS":
        die(f"{task or 'that task'} has no PASS to doubt. If something else looks off, tell the user in a line, "
            "with options", 2)
    head = (read_json(rd / str(v.get("evidence", "")), {}) or {}).get("head", "")
    entry = {"at": now(), "step": f"doubt {task}: {why[:200]}", "doubt": {"task": task, "verdict": lv[task].name,
                                                                        "head": head}}
    update_json(rd / "run.json", lambda m: m.setdefault("log", []).append(entry))
    nxt, _ = next_action(root, rd)
    out({"doubted": task, "verdict": lv[task].name, "next": nxt})
    print(f"cupid next: {nxt}")
    return 0


def lead_doubt(rd: Path, lv: dict) -> tuple[str, str, int] | None:
    """A doubt of Lead's still waiting on its fresh Test: (task, reason, doubts on that code). None when every doubt
    was answered by a newer verdict or by the user's own decision after it."""
    log = [e for e in run_meta(rd).get("log") or [] if isinstance(e, dict)]
    for e in reversed(log):
        d = e.get("doubt")
        if not isinstance(d, dict) or d.get("task") not in lv or lv[d["task"]].name != d.get("verdict"):
            continue
        t = d["task"]
        if any(re.match(rf"decision( {re.escape(t)})?:\s*(user|lead's pick):", str(x.get("step", "")), re.I) and
               str(x.get("at", "")) >= str(e.get("at", "")) for x in log):
            continue
        same = sum(1 for x in log if isinstance(x.get("doubt"), dict) and x["doubt"].get("task") == t
                   and x["doubt"].get("head") == d.get("head"))
        return t, str(e.get("step", "")).split(":", 1)[-1].strip(), same
    return None


def user_acted_since(rd: Path, evf: Path) -> str:
    """What the user did after this evidence was recorded, that a refusal only they could settle might hang on:
    "take out" when Lead recorded their no with the command the stop prints (cupid state step "decision T1: take out:
    <their words>"), a new freeze, a re-lock, touch.txt or deps.txt changed back. Whichever came last wins, so a new
    freeze after a no allows it. Their words are never guessed at (0.9.0: "don't remove it, keep it" read as a no).
    '' when nothing."""
    if not evf.is_file():
        return ""
    t0 = evf.stat().st_mtime
    stamp = _dt.datetime.fromtimestamp(int(t0), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    outs = [str(e.get("at", "")) for e in run_meta(rd).get("log") or [] if isinstance(e, dict)
            and str(e.get("at", "")) >= stamp and re.match(
                r"decision( T\d+| RUN)?:\s*(take out:|user:\s*(take (it|them) out|remove (it|them))\b)",
                str(e.get("step", "")), re.I)]
    changed = []
    for name, what in (("spec.lock", "a new freeze"), ("accept.lock", "the checks locked again"),
                       ("touch.txt", "touch.txt changed"), ("deps.txt", "deps.txt changed")):
        f = rd / name
        if f.is_file() and f.stat().st_mtime > t0:
            changed.append((_dt.datetime.fromtimestamp(f.stat().st_mtime, _dt.timezone.utc)
                            .strftime("%Y-%m-%dT%H:%M:%SZ"), what))
    if outs and not any(at > max(outs) for at, _ in changed if _ in ("a new freeze", "the checks locked again")):
        return "take out"
    return changed[0][1] if changed else ""


def blocked_since_user(rd: Path, task: str) -> int:
    """Work's BLOCKED answers on a task since the last decision that carries the user's words (`decision T1: user:
    ...`): Lead's own decisions don't reset it (0.8.2)."""
    marks = [str(e.get("at", "")) for e in run_meta(rd).get("log") or [] if isinstance(e, dict)
             and re.match(rf"decision( {re.escape(task)})?:\s*(user|lead's pick):", str(e.get("step", "")), re.I)
             and "[Lead's word" not in str(e.get("step", ""))]
    last = max(marks) if marks else ""
    n = 0
    for f in work_reports(rd, task):
        stamp = _dt.datetime.fromtimestamp(int(f.stat().st_mtime), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if read_work_report(f).lstrip().startswith("BLOCKED") and stamp >= last:
            n += 1
    return n


def unreported_try_commits(rd: Path, wt: Path, task: str) -> list[str]:
    """Commits in the run branch named as this task's try that no Work report names (Work stopped before its report,
    or never writes it)."""
    base = run_meta(rd).get("base", "")
    if not base or not wt.exists():
        return []
    claimed = reported_commits(rd)
    marks = [str(e.get("at", "")) for e in run_meta(rd).get("log") or [] if isinstance(e, dict)
             and re.match(rf"decision( {re.escape(task)})?:\s*(user|lead's pick):", str(e.get("step", "")), re.I)
             and "[Lead's word" not in str(e.get("step", ""))]
    since = max(marks) if marks else ""  # 0.8.2: the user's answer to the cap starts the count again
    out = []
    for ln in _git(["log", "--format=%H%x09%cI%x09%s", f"{base}..HEAD"], cwd=wt, check=False).splitlines():
        h, at, subj = (ln.split("\t", 2) + ["", ""])[:3]
        # Python 3.10's fromisoformat doesn't read a trailing Z
        when = _dt.datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else ""
        if re.match(rf"{re.escape(task)} try\b", subj.strip()) and not claimed_by(h, claimed) and when >= since:
            out.append(h)
    return out


def work_blocked(rd: Path, report: Path) -> bool:
    """Work's latest report for a task says BLOCKED and nothing answered it since: no verdict, no new touch list or
    freeze, and no decision logged with cupid state step "decision <task>: ..."."""
    if not read_work_report(report).lstrip().startswith("BLOCKED"):
        return False
    t0 = report.stat().st_mtime
    if any(f.stat().st_mtime > t0 for f in (rd / "verdict").glob("*.json")):
        return False
    if any((rd / n).is_file() and (rd / n).stat().st_mtime > t0 for n in ("touch.txt", "spec.lock")):
        return False
    task = report.stem.rsplit("-", 1)[0]
    stamp = _dt.datetime.fromtimestamp(int(t0), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return not any(str(e.get("step", "")).startswith(f"decision {task}") and str(e.get("at", "")) >= stamp
                   for e in run_meta(rd).get("log") or [] if isinstance(e, dict))


def try_start(wt: Path, head: str, task: str, n: int) -> str:
    """The commit this try starts from: head, or, when Work already committed for this try and stopped before its
    report, the commit before those."""
    log = _git(["log", "--format=%H%x09%s", "-50", head], cwd=wt, check=False).splitlines()
    start = head
    for i, ln in enumerate(log):
        h, _, subj = ln.partition("\t")
        if not re.match(rf"{re.escape(task)} try {n}\b", subj.strip()):
            return h
        start = log[i + 1].split("\t")[0] if i + 1 < len(log) else start
    return start


WORK_SEND_LIMIT = 5  # 0.9.0: paid Work sends at one task between two judged tries, PASSes or user answers


def count_work_send(rd: Path, wt: Path, task: str, n: int) -> int:
    """How many times Work has been sent to `task` since its last counted try, valid verdict or answer from the
    user, this send included (0.9.0). Asking `next` again with nothing changed is the same send, not a new one; any
    change at all (a new commit, an amend, a report rewritten) makes the next packet a new send. Spotting "nothing
    changed" can't catch a Work that changes something useless each time; this count can."""
    decisions = sum(1 for e in run_meta(rd).get("log") or []
                    if isinstance(e, dict) and str(e.get("step", "")).startswith("decision"))
    verdicts = sorted(f"{f.name}:{sha256_file(f)}" for f in (rd / "verdict").glob(f"{task}-*.json")) \
        if (rd / "verdict").is_dir() else []
    reset = _fp([str(task_tries(rd, task)), str(decisions)] + verdicts)
    reports = sorted(f"{f.name}:{sha256_file(f)}" for f in (rd / "work").iterdir() if f.is_file()) \
        if (rd / "work").is_dir() else []  # any file there: a report under a wrong name is still Work's doing
    head = _git(["rev-parse", "HEAD"], cwd=wt, check=False) if wt.exists() else ""
    send = _fp([head, str(n)] + reports)
    mark = rd / ".work-sends.json"
    st = read_json(mark, {}) or {}
    cur = st.get(task) or {}
    if cur.get("reset") != reset:
        cur = {"reset": reset, "sends": []}
    if not cur["sends"] or cur["sends"][-1] != send:
        cur["sends"].append(send)
    st[task] = cur
    try:
        write_json(mark, st)
    except OSError:
        pass
    return len(cur["sends"])


def task_tries(rd: Path, task: str) -> int:
    """How many tries Work has made at a task: distinct commits its reports name (a report fixed for the same
    commit is no new try), and, 0.8.2, a report that names the same commit again after a FAIL that counts: Work
    answering "my code is fine" is a try, or it was sent back for ever with nothing used up."""
    commits: set[str] = set()
    n, last = 0, 0.0
    floor = refreeze_floor(rd)
    carried = set((run_meta(rd).get("from") or {}).get("reports") or [])  # 0.8.1: an earlier run's tries don't count
    fails = [f.stat().st_mtime for name in (task, RUN_TASK) for f in (rd / "verdict").glob(f"{name}-*.json")
             if counted_fail(rd, f)] if (rd / "verdict").is_dir() else []
    evs = sorted(((f.stat().st_mtime, f) for name in (task, RUN_TASK) for f in (rd / "evidence").glob(f"{name}-*.json")),
                 key=lambda x: x[0]) if (rd / "evidence").is_dir() else []
    for f in work_reports(rd, task):
        if f.name in carried:
            continue
        m = re.search(r"^commit:\s*`?([0-9a-f]{7,40})", read_work_report(f), re.M)
        if not m:  # a report with no commit (BLOCKED) built nothing, so it's no try
            continue
        c, t = m.group(1)[:7], f.stat().st_mtime
        if t < floor:  # 0.8.2: before the plan the user changed at the three-try stop
            commits.add(c)
            last = t
            continue
        answered = [e for at, e in evs if last < at < t]
        fix = last and answered and report_only_evidence(rd, read_json(answered[-1], {}) or {}, task)
        if not fix and (c not in commits or any(last < x < t for x in fails)):
            n += 1  # 0.8.2: a report fix is no try, even when it names a commit Work reworded
        commits.add(c)
        last = t
    return n


def own_checks_pass(rd: Path | None, ev: dict, task: str | None) -> bool:
    """The checks that judge this task passed: its own criteria (in a run judged task by task the other tasks' checks
    fail until they're built, and in a small run another task's FAIL isn't this one's), every check when no task."""
    checks = ev.get("checks") or {}
    if not checks:
        return False
    mine = set(task_criteria(rd).get(task) or []) if rd and task and task != RUN_TASK else set()
    # a task's own criteria, also in the run's evidence: another task's failing check is that task's business
    return all((c.get("exit", 0) if isinstance(c, dict) else c) == 0 for cid, c in checks.items()
               if not mine or cid in mine)


def report_only_evidence(rd: Path, ev: dict, task: str) -> bool:
    """Evidence whose checks all passed and whose only problems are Work's report or an unclaimed commit for this
    task: what answers it is a report fix, not a try."""
    probs = [str(x) for x in ev.get("problems") or []]
    if not (own_checks_pass(rd, ev, task) and probs):
        return False
    mine = 0
    for x in probs:
        m = TASK_PREFIX.match(x)
        if m and m.group(1) != task:
            continue
        if not m and (rd / "wt").is_dir() and re.search(r"[\w./-]+\.\w+", x) \
                and task_for_reasons(rd, rd / "wt", [x], {}) != task:
            continue  # 0.8.2: it names a file another task's try changed (unused code in T2's file): not this task's
        body = x[len(m.group(0)):] if m else x
        if not (body.startswith(REPORT_PROBLEM) or body.startswith(STRAY_PROBLEM)):
            return False
        mine += 1
    return mine > 0  # 0.8.2: only other tasks' problems is no report fix for this one (a stray of T5's in T1's range
    # made each new T1 try a "report fix", so tries never ran out)


def refreeze_floor(rd: Path) -> float:
    """When the spec was last frozen, if that was after Work had started (the user changed the plan mid-run, as the
    three-try stop offers): tries and FAILs before it don't count against the new plan. 0 otherwise. Each freeze takes
    the user's own yes."""
    lock = rd / "spec.lock"
    reps = sorted(f.stat().st_mtime for f in (rd / "work").glob("*.md")) if (rd / "work").is_dir() else []
    if not lock.is_file() or not reps:
        return 0.0
    try:  # the time the lock records, not the file's: a copy or a restore of the run folder moves every file's time
        at = _dt.datetime.fromisoformat(str((read_json(lock, {}) or {}).get("at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        at = lock.stat().st_mtime
    mt = lock.stat().st_mtime
    at = mt if at <= mt < at + 1 else at  # the file's own time is finer, when it's the freeze's
    return at if reps[0] < at else 0.0


def report_since(rd: Path, task: str, vpath: Path | None) -> bool:
    """Work wrote a report for the task after its latest verdict (a report fix, or "my code is fine" with no new
    commit): a fresh Test judges that, rather than Work being sent the same packet again."""
    reps = [f for f in work_reports(rd, task) if not read_work_report(f).lstrip().startswith("BLOCKED")]
    return bool(reps and vpath and vpath.is_file() and reps[-1].stat().st_mtime > vpath.stat().st_mtime)


TASK_PREFIX = re.compile(r"^(T\d+): ")


def evidence_fix(rd: Path, wt: Path, evf: Path, task: str | None) -> dict | None:
    """What only Work can fix, from an evidence record, when no Work report came after it (0.8.1): a report that
    doesn't match git ("T2: Work's report ..."), or commits that no task's try claims. Both cost no try, and the
    step names the exact text to write, so following it always ends the refusal."""
    ev = read_json(evf, {}) or {}
    if not ev or not evf.is_file():
        return None
    t0 = evf.stat().st_mtime
    if any(f.stat().st_mtime > t0 for f in (rd / "work").glob("*.md")) if (rd / "work").is_dir() else False:
        return None
    for prob in ev.get("problems") or []:
        prob = str(prob)
        m = TASK_PREFIX.match(prob)
        t, body = (m.group(1), prob[len(m.group(0)):]) if m else (task, prob)
        if body.startswith(STRAY_PROBLEM):
            return {"kind": "stray", "why": body, "commits": re.findall(r"\b([0-9a-f]{7})\b", body.split(":", 1)[-1])}
        checks_ok = own_checks_pass(rd, ev, t)
        # 0.8.2: a report fix only when the code passed; with a failing check Work's next try fixes both, or the same
        # code was judged (and its FAIL counted) twice
        if t and t != RUN_TASK and body.startswith(REPORT_PROBLEM) and work_reports(rd, t) and checks_ok:
            c = work_report_commit(rd, t) or ""
            if "but the worktree is at" in body and ev.get("head"):  # Work committed more without reporting it
                c = str(ev["head"])
            head = _git(["rev-parse", "HEAD"], cwd=wt, check=False)
            if c and not is_ancestor(c, head, wt):  # 0.8.2: the commit was rewritten after the report (an amend):
                # name the one in the history now, or the fix would write the vanished id again, for ever
                log = _git(["log", "--format=%H%x09%s", f"{run_meta(rd).get('base', '')}..HEAD"], cwd=wt, check=False)
                now = [h for h, _, subj in (ln.partition("\t") for ln in log.splitlines())
                       if re.match(rf"{re.escape(t)} try\b", subj.strip())]
                c = now[0] if now else ""
            subj = _git(["log", "-1", "--format=%s", c], cwd=wt, check=False) if c else ""
            km = re.match(rf"{re.escape(t)} try (\d+)\b", subj.strip())
            n = km.group(1) if km else re.sub(r"\D", "", work_reports(rd, t)[-1].stem.rsplit("-", 1)[-1]) or "1"
            recorded = (ev.get("report_files") or {}).get(t)  # 0.9.0: the very list the check compared with
            files = set(recorded) if recorded is not None else \
                try_files(wt, run_meta(rd).get("base", ""), t, n, reported_commits(rd, t, latest_only=True))
            if files is None and c:
                files = {f for f in _git(["show", "--name-only", "--format=", c], cwd=wt, check=False).splitlines() if f}
            if not c or files is None:
                continue
            named = sorted(h for h in reported_commits(rd, t, latest_only=True) | {c}
                           if is_ancestor(h, head, wt))  # the commits the files come from
            return {"kind": "report", "task": t, "why": body, "commit": c, "files": sorted(files),
                    "show": None if recorded is not None else f'cd "{wt.as_posix()}" && git show --name-only --format= '
                            + " ".join(x[:12] for x in named) + " | sort -u"}
    return None


def fix_step(root: Path, rd: Path, fix: dict) -> str:
    who = f"Work ({role_pick(root, 'work', size=run_size(rd))})"
    if fix["kind"] == "report":
        t = fix["task"]
        n = max([int(re.sub(r"\D", "", f.stem.rsplit("-", 1)[-1]) or 0) for f in work_reports(rd, t)] + [0]) + 1
        lines = f"`commit: {fix['commit'][:12]}` and `files changed: {', '.join(fix['files']) or 'none'}`"
        if not fix.get("show"):  # 0.9.0: the list git gave the check, so the fix and the check use one list
            return (f"{t}'s Work report doesn't match git ({fix['why'][:140]}); only Work can fix that, and it costs no "
                    f"try: send {who} Task {t} report fix (no code change): write work/{t}-{n}.md with exactly these "
                    f"two lines: {lines} (the files are the list git gave the check). Then a fresh Test judges again")
        return (f"{t}'s Work report doesn't match git ({fix['why'][:140]}); only Work can fix that, and it costs no try: "
                f"send {who} Task {t} report fix (no code change): write work/{t}-{n}.md with {lines}, those two lines, "
                f"the files exactly as {fix['show']} prints them. Then a fresh Test judges again")
    cs = ", ".join(fix["commits"]) or "see the evidence"
    return (f"the worktree has commits that no task's try claims and no Work report names ({cs}). Ask {who} which task "
            "each belongs to, and have it add a line `also: <hash>` to that task's latest Work report and its files "
            "to that report's `files changed:` (no code change, no try). A commit that belongs to no task: Work "
            f"reverts it (cd \"{(rd / 'wt').as_posix()}\" && git revert --no-edit <hash>) and names the revert in the "
            "same way. Then a fresh Test judges again")


def task_for_reasons(rd: Path, wt: Path, reasons: list[str], rv: dict) -> str:
    """The task a refused run verdict's Work-owned reason belongs to: one it names ("T2: ..."), else the task whose
    try last changed a file it names, else the task that owns a failed criterion, else the first."""
    ids = task_ids(rd) or ["T1"]
    return named_task(rd, wt, reasons) or (failing_task(rd, rv) if rv else ids[0])


def named_task(rd: Path, wt: Path, reasons: list[str]) -> str:
    """The task the reasons name ("T2: ...", notes/T5-8.md), else the task whose try last changed a file they name;
    '' when neither."""
    ids = task_ids(rd) or ["T1"]
    for x in reasons:
        m = re.search(r"\b(T\d+)\b", x)
        if m and m.group(1) in ids:
            return m.group(1)
    base = run_meta(rd).get("base", "")
    for x in reasons if wt.is_dir() else []:  # 0.8.2: after the merge the worktree is gone; `next` asked then crashed
        for path in re.findall(r"([\w./-]+\.\w+)", x):
            subj = _git(["log", "-1", "--format=%s", f"{base}..HEAD", "--", path.split(":")[0]], cwd=wt, check=False)
            m = re.match(r"(T\d+) try\b", subj.strip())
            if m and m.group(1) in ids:
                return m.group(1)
    return ""


def failing_task(rd: Path, rv: dict) -> str:
    """The task at fault: one the evidence names in a problem ("T2: ..."), else the first task (in tasks.md's order)
    owning a criterion the failed run verdict says is not met or whose check exited non-zero; else the first task."""
    ev = read_json(rd / str(rv.get("evidence", "")), {}) or {}
    for p in ev.get("problems") or []:
        m = TASK_PREFIX.match(str(p))
        if m and m.group(1) in task_ids(rd):
            return m.group(1)
    bad = {c.get("id") for c in rv.get("criteria") or [] if isinstance(c, dict) and c.get("result") == "not_met"}
    bad |= {cid for cid, c in (ev.get("checks") or {}).items() if isinstance(c, dict) and c.get("exit") not in (0, None)}
    mapping = task_criteria(rd)
    for t in task_ids(rd):
        if bad & set(mapping.get(t, [])):
            return t
    # 0.8.2: every criterion met, the FAIL is over a problem in the code (unused code in src/p2.py): the task whose
    # try last changed that file, not the first task
    probs = [str(x) for x in ev.get("problems") or []] + [str(x) for x in rv.get("missed") or []]
    return task_for_reasons(rd, rd / "wt", probs, {}) if probs else (task_ids(rd) or ["T1"])[0]


def task_criteria(rd: Path) -> dict[str, list[str]]:
    """Map each task to its criteria from a `Criteria: C1, C2` line in its tasks.md section."""
    tf = rd / "tasks.md"
    if not tf.exists():
        return {}
    out, cur = {}, None
    for line in tf.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^#+\s*(T\d+)\b", line)
        if m:
            cur = m.group(1)
            out.setdefault(cur, [])
            continue
        m = re.match(r"^\s*[-*]?\s*Criteria\s*:\s*(.+)$", line, flags=re.I)
        if m and cur:
            out[cur] += re.findall(r"\bC\d+\b", m.group(1))
    return out


def tree_dir(rd: Path, root: Path) -> Path:
    wt = rd / "wt"
    return wt if wt.exists() else root


_ANCESTOR: dict[tuple[str, str, str], bool] = {}  # one helper call asks the same pairs many times


def is_ancestor(a: str, b: str, cwd: Path) -> bool:
    """Commit hashes don't change meaning, so a full-hash answer is cached for the rest of this call."""
    key = (a, b, str(cwd))
    if key not in _ANCESTOR:
        ok = subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=str(cwd),
                            capture_output=True).returncode == 0
        if len(a) == 40 and len(b) == 40:
            _ANCESTOR[key] = ok
        return ok
    return _ANCESTOR[key]


# ---------------------------------------------------------------- cupid state


DOCTOR_SUBS = ("doctor", "settings", "models", "trust", "adapt", "recap")
CACHE_SUBS = ("cache", "compress", "nudge")  # read cache and compressor (spec 9.5)


def cmd_state(a) -> int:
    root = project_root()
    sub = a.sub or "show"
    if sub in DOCTOR_SUBS:  # /js:doctor (spec 4.6): settings and health, with or without a run
        import cupid_doctor
        return cupid_doctor.cmd(root, a)
    if sub in CACHE_SUBS:
        import cupid_cache
        return cupid_cache.cmd(root, a)
    if sub == "paths":
        out({"project": str(root), "cupid": str(cupid_dir(root)), "data": str(data_dir())})
        return 0
    if sub == "init":
        return state_init(root, a)
    if sub == "read":
        cd = ensure_cupid_dir(root)
        reads = cd / "reads"
        reads.mkdir(exist_ok=True)
        rd = reads / f"{next_number(reads):03d}"
        rd.mkdir()
        print(rd)
        return 0
    rd = active_run(root)
    if sub == "next":
        nxt, paths = next_action(root, rd)
        res = {"run": rd.name if rd else None, "next": nxt, "paths": paths}
        import cupid_doctor
        # 0.7.3: a fresh session's Lead starts here, so the user's preferences come with the first step. 0.8.0: the
        # run's prefs.md (Brain's copy) is rewritten on every step, so turning Auto-Adapt off or changing a
        # preference mid-run reaches Brain too, not only Lead.
        prefs = cupid_doctor.prefs_snapshot(root, rd) if rd else cupid_doctor.active_prefs(root)
        if prefs:
            res["preferences"] = prefs
        note = version_note(rd)
        # evo:begin (private build only; tools/release.py cuts this block)
        import cupid_evo
        due = cupid_evo.due_line(data_dir())
        if due:
            note = f"{note} {due}" if note else due
        # evo:end
        if note:
            res["note"] = note
        if rd:
            res.update(counted_step(rd, nxt))
        size = lambda: len(json.dumps(res).encode("utf-8"))  # noqa: E731
        while size() > NEXT_CAP and res.get("preferences"):  # the step's files matter more: drop the oldest first
            res["preferences"].pop()
            if not res["preferences"]:
                del res["preferences"]
                if rd and (rd / "prefs.md").exists():
                    res["preferences_file"] = f"runs/{rd.name}/prefs.md"
        while size() > NEXT_CAP and res["paths"]:
            res["paths"].pop()
        out(res)
        return 0
    if sub == "doubt":  # 0.9.0: Lead questions a PASS; next sends a fresh Test once, then the user decides
        return state_doubt(root, rd, a)
    if sub == "handover":  # 0.9.0: start the app for the user after the merge, detached, and say it runs
        if not rd:
            die("no active run")
        return state_handover(root, rd, a)
    if sub == "try":  # 0.9.0: a live try of the app, recorded whatever it shows
        if not rd:
            die("no active run")
        return state_try(root, rd, a)
    if sub == "later":  # 0.8.1: an idea for a later run, kept where the next plan starts (cupid state later add ...)
        f = cupid_dir(root) / "later.md"
        if a.slug == "add":
            idea = " ".join(a.text or []).strip()
            if not idea:
                die('give the idea: cupid state later add "<the user\'s idea, in their words>"', 2)
            ensure_cupid_dir(root)
            old = f.read_text(encoding="utf-8") if f.is_file() else ("# Later\nWhat earlier runs left for later, newest "
                                                                     "last. Brain starts a new plan from here.\n")
            write_text_atomic(f, old.rstrip("\n") + f"\n- {idea[:300]} (said during {rd.name if rd else 'no run'})\n")
        elif a.slug not in (None, "list"):
            die("cupid state later [list | add \"<idea>\"]", 2)
        lines = [ln[2:] for ln in (f.read_text(encoding="utf-8").splitlines() if f.is_file() else []) if ln.startswith("- ")]
        out({"later": lines, "file": str(f)})
        return 0
    if sub == "tokens":  # the active run, or a named one: cupid state tokens [run]
        st = read_json(state_file(root), {}) or {}
        name = a.slug or st.get("active") or st.get("last")
        if not name or not re.fullmatch(r"[\w.-]+", name) or not (cupid_dir(root) / "runs" / name).is_dir():
            die("no run to report on: cupid state tokens <run>")
        out(token_report(cupid_dir(root) / "runs" / name))
        return 0
    if sub == "compare":  # an A/B: cupid state compare <run> <run>, side by side (docs/ab-write-less.md)
        names = [a.slug] + list(a.text or [])
        rds = [cupid_dir(root) / "runs" / n for n in names if n and re.fullmatch(r"[\w.-]+", n)]
        if len(rds) != 2 or not all(r.is_dir() for r in rds):
            die("give two runs: cupid state compare <run> <run>")
        out({"runs": [run_compare(root, r) for r in rds]})
        return 0
    if sub == "rollback":  # after the run ended: takes the run name, defaults to the last one
        return state_rollback(root, a)
    if sub == "migrate":
        return state_migrate(root)
    if sub == "confirm":  # works with or without a run: diggers can serve /js:read and /js:think too
        return state_confirm(root, a)
    # evo:begin (private build only; tools/release.py cuts this block)
    if sub == "evo":
        import cupid_evo
        return cupid_evo.cmd(a)
    # evo:end
    if sub == "show":
        if cupid_dir(root).is_dir():
            render_state_md(root)
            print((cupid_dir(root) / "state.md").read_text(encoding="utf-8"), end="")
        else:
            print("No .cupid/ folder in this project yet.")
        return 0
    if not rd:
        die("no active run (start one with: cupid state init <slug> --mode think|exec)")
    meta = run_meta(rd)
    if sub == "step":
        why_not, unchecked = decision_words_problem(root, rd, " ".join(a.text))
        if why_not:
            die(why_not, 2)
        if unchecked:
            a.text = [*a.text, "[Lead's word: no record of the user's messages to check it against]"]
        said = re.match(r"decision RUN: user: (?:it )?(?:doesn't|does not|didn't|did not) work:?\s*(.*?)"
                        r"(?: \[Lead's word: [^\]]*\])?$", " ".join(a.text), flags=re.I | re.S)

        def stepped(m):
            m["step"] = " ".join(a.text)
            add_log(m, m["step"])
            if DECISION_HIT:
                m["decision_msgs"] = (m.get("decision_msgs") or []) + DECISION_HIT[-1:]
            if TRY_ANSWER.get("id") and (rd / "wt").is_dir():  # their answer to a failed try goes to Work; a yes
                # to merging it anyway is the merge question's (cupid state merge --approved), never this line
                m["user_fail"] = {"at": now(), "words": TRY_ANSWER["words"], "try": TRY_ANSWER["id"],
                                  "head": _git(["rev-parse", "HEAD"], cwd=rd / "wt", check=False)}
            if said and m.get("merged"):  # after the merge there's no run copy: it's a failed hand-over, with ways on
                m["handover"] = {"at": now(), "status": "failed",
                                 "why": "the user says: " + said.group(1).strip()[:300], "output": ""}
            elif said:  # 0.9.0: what the user saw goes to Work as the failure to reproduce, with no new plan
                m["user_fail"] = {"at": now(), "words": said.group(1).strip()[:600],
                                  "head": _git(["rev-parse", "HEAD"], cwd=rd / "wt", check=False)}
        update_json(rd / "run.json", stepped)
    elif sub == "end":
        if a.status == "passed" and meta.get("mode") == "exec" and not meta.get("merged"):
            die("nothing was merged, so the run can't end as passed: follow cupid state next to the merge, or end it "
                "as --status failed or abandoned and tell the user why", 2)
        if a.status == "passed" and handover_needed(rd, run_meta(rd)):
            die("the app was never started for the user, so the run can't end as passed: " +
                handover_needed(rd, run_meta(rd)), 2)

        def ended(m):
            m.update(status=a.status, ended=now())
            close_window(m)
        meta = update_json(rd / "run.json", ended)
        write_json(state_file(root), {"active": None, "last": meta["id"]})
        if meta.get("mode") == "exec" or a.status in ("failed", "stopped", "abandoned"):
            write_lessons(root, rd)
        import cupid_doctor
        recap = cupid_doctor.write_recap(root, rd, meta)
        offer = cupid_doctor.offer_check(root, meta.get("mode") == "exec" and a.status in ("passed", "failed"))
        render_state_md(root)
        out({"ended": meta["id"], "status": a.status, "recap": str(recap), "offer_auto_adapt": offer})
        return 0
    elif sub == "lessons":
        out(write_lessons(root, rd))
        return 0
    elif sub == "skip":
        return state_skip(root, rd, a)
    elif sub == "skills":
        return state_skills(rd)
    elif sub == "setup":
        return state_setup(root, rd, a)
    elif sub == "finalize":
        return state_finalize(root, rd, a)
    elif sub == "preflight":
        return state_preflight(root, rd)
    elif sub == "worktree":
        return state_worktree(root, rd, meta)
    elif sub == "merge":
        return state_merge(root, rd, meta)
    elif sub == "rebase":
        return state_rebase(root, rd, meta)
    render_state_md(root)
    return 0


def trust_hint(root: Path) -> str:
    """For sessions nobody can answer (claude -p). Since 0.9.0 a yes typed in a terminal doesn't count either: the
    user trusts the folder in a Claude Code session there, where Cupid sees their reply."""
    return (f'If nobody can answer here (claude -p), stop and tell the user to open Claude Code in {root.as_posix()} '
            'and say yes to trusting it there; a yes in a terminal doesn\'t count.')


def state_init(root: Path, a) -> int:
    import cupid_doctor
    if not cupid_doctor.is_trusted(root):
        die(f"{root} isn't a trusted folder yet, so Cupid.js won't start a run here. "
            f'Run cupid state trust add "{root}" (that records the question), ask the user once, then on their '
            'yes run it again with --approved "<their words>". ' + trust_hint(root), 3)
    cd = ensure_cupid_dir(root)
    runs = cd / "runs"
    runs.mkdir(exist_ok=True)
    cur = active_run(root)
    src = carried_run(root, a) if getattr(a, "from_run", None) else None
    if src and cur and cur.name == src.name:  # replacing the active run with one built on its work
        a.new = True
    if cur and getattr(a, "new", False) and not a.resume and idle_hours(cur) * 60 < NEW_GUARD_MINUTES \
            and not getattr(a, "force", False):
        again = f"--from {a.from_run} --force" if getattr(a, "from_run", None) else "--new --force"
        die(f"run {cur.name} changed {idle_hours(cur) * 60:.0f} minutes ago, so it may still be running in another "
            f"window. Ask the user. If it's theirs and stopped: cupid state init <slug> --mode exec {again}", 4)
    if cur and getattr(a, "new", False) and not a.resume:  # a new request: the old run is kept, marked abandoned
        def abandoned(m):
            m.update(status="abandoned", ended=now(), reason="a new /js:exec request replaced it")
            close_window(m)
        m = update_json(cur / "run.json", abandoned)
        write_json(state_file(root), {"active": None, "last": m["id"]})
        cur = None
    if cur and cur.name != a.resume:
        idle = idle_hours(cur)
        hint = (f" It has been idle for {idle:.0f} hours, so it was probably left behind by a closed session."
                if idle >= stale_hours() else "")
        die(f"run {cur.name} is still active.{hint} Ask the user: resume it (cupid state init --resume {cur.name} "
            f'--mode exec --approved "<their words>") or start new (cupid state init <slug> --mode exec --new: the old '
            "run is kept and marked abandoned). A new request from the user means --new.", 4)
    if a.resume:
        rd = runs / a.resume
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", a.resume) or not is_inside(rd, runs) or rd == runs.resolve():
            die(f"--resume takes a run name from .cupid/runs/ (like 001-fix-add), not a path: {a.resume!r}", 2)
        if not rd.is_dir():
            die(f"no run named {a.resume}")
        meta = run_meta(rd)
        frozen_think = meta.get("mode") == "think" and (rd / "spec.lock").exists()
        if meta.get("status") != "saved" and not frozen_think and not a.approved:
            die(f"run {a.resume} was left unfinished ({meta.get('status')}, last step: {meta.get('step', '?')}). Never "
                "resume it silently: ask the user to resume it or start a new run. Resume: cupid state init --resume "
                f'{a.resume} --mode exec --approved "<their words>". New: cupid state init <slug> --mode exec --new. '
                "If nobody can answer (claude -p), print both commands and stop.", 4)

        def resumed(m):
            if a.approved:
                add_log(m, f"resumed on the user's word: {a.approved}")
            m.update(mode=a.mode or "exec", status="active", resumed=now())
            m.setdefault("windows", [[m.get("started"), m.get("ended")]] if m.get("started") else [])
            m["windows"].append([m["resumed"], None])
        meta = update_json(rd / "run.json", resumed)
    else:
        if not a.slug:
            die("give a slug: cupid state init <slug> --mode think|exec", 2)
        slug = re.sub(r"[^a-z0-9]+", "-", a.slug.lower()).strip("-")[:40] or "run"
        rid = f"{next_number(runs):03d}-{slug}"
        rd = runs / rid
        for sub in ("accept", "work", "verdict"):
            (rd / sub).mkdir(parents=True)
        (rd / "brief.md").write_text("# Brief\n\n## Your words (verbatim)\n\n## Why\n\n## Limits\n", encoding="utf-8")
        (rd / "ledger.md").write_text("", encoding="utf-8")  # Work re-reads it first and appends one line per task
        meta = {"id": rid, "mode": a.mode or "think", "status": "active", "started": now(), "step": "brief",
                "schema_version": SCHEMA_VERSION, "data_id": data_id(), "cupid_version": cupid_doctor.plugin_version(),
                "handoff_format": cupid_doctor.merged(root)[0].get("handoff_format") or "auto",
                "write_less": cupid_doctor.merged(root)[0].get("write_less", True) is not False}
        meta["windows"] = [[meta["started"], None]]  # Lead's tokens count from here (0.6.1)
        if src:  # 0.8.1: a replacement run starts from the earlier run's work instead of from nothing
            old = run_meta(src)
            meta["from"] = {"run": src.name, "branch": old["branch"], "base": old["base"],
                            "head": _git(["rev-parse", old["branch"]], cwd=root)}
            for f in (src / "work").glob("*.md"):  # Work's reports: facts about commits the new run carries
                shutil.copy2(f, rd / "work" / f.name)
            meta["from"]["reports"] = sorted(f.name for f in (src / "work").glob("*.md"))  # not this run's tries
            dirty = _git(["status", "--porcelain"], cwd=src / "wt", check=False) if (src / "wt").exists() else ""
            if dirty:  # 0.8.1: win-picker 002's state; uncommitted work isn't carried, so say so
                print(f"cupid: run {src.name} has uncommitted changes in its worktree ({len(dirty.splitlines())} "
                      "files). Only its commits come along; those changes stay in the old run's worktree", file=sys.stderr)
            meta.setdefault("log", []).append({"at": now(), "step": f"started from run {src.name}'s work "
                                                                    f"({meta['from']['head'][:8]}); Test judges it here"})
        save_meta(rd, meta)
    write_json(state_file(root), {"active": meta["id"]})
    if prompts_path(root).exists():  # the user's messages are being kept here: from now on a missing record is refused
        seal(rd, lambda s: s.__setitem__("prompts_seen", True))
    if cupid_doctor.unseen_recap(root):  # the user has moved on to a new run: an old recap would only be noise
        cupid_doctor.recap(root, seen=True)
    prefs = cupid_doctor.prefs_snapshot(root, rd)  # 0.7.3: Auto-Adapt's preferences reach Lead and Brain
    render_state_md(root)
    print(rd)
    if prefs:
        print(PREFS_NOTE + " | ".join(prefs), file=sys.stderr)
    return 0


def carried_run(root: Path, a) -> Path:
    """The run whose work a new run starts from (`--from`): it must have a branch with commits and not be merged."""
    name = a.from_run
    runs = cupid_dir(root) / "runs"
    src = runs / str(name)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", str(name)) or not src.is_dir():
        die(f"--from takes a run name from .cupid/runs/ (like 002-win-picker): {name!r}", 2)
    m = run_meta(src)
    if m.get("merged"):
        die(f"run {name} is already merged: its work is in your branch, so a new run starts from there without --from")
    if not m.get("branch") or not m.get("base") or not _git(["rev-parse", "--verify", "-q", m["branch"]], cwd=root,
                                                             check=False):
        die(f"run {name} has no worktree branch, so there is no work to carry over: start a new run without --from")
    return src


def make_first_commit(root: Path) -> bool:
    """0.9.0: the plan's yes covers the folder's first commit (its question says so), so a brand-new repo gets it at
    the freeze instead of a question of its own. Commits what's in the folder now (nothing is pushed); `.cupid/`
    is never in it. Returns whether it committed."""
    if _git(["rev-parse", "--verify", "HEAD"], cwd=root, check=False):
        return False
    if not _git(["rev-parse", "--git-dir"], cwd=root, check=False):  # an empty folder: no repository at all yet
        _git(["init", "-q", "-b", "main"], cwd=root, check=False)
    has_id = _git(["config", "user.email"], cwd=root, check=False) and _git(["config", "user.name"], cwd=root, check=False)
    ident = [] if has_id else ["-c", f"user.name={WORK_IDENTITY[0]}", "-c", f"user.email={WORK_IDENTITY[1]}"]
    _git(["add", "-A", "--", ".", ":(exclude).cupid"], cwd=root, check=False)
    _git([*ident, "commit", "-q", "--allow-empty", "-m", "first commit"], cwd=root, check=False)
    return bool(_git(["rev-parse", "--verify", "HEAD"], cwd=root, check=False))


def first_commit_fix(root: Path) -> str:
    """The one command that gives a brand-new repo its first commit (with a stand-in identity when git has none)."""
    has_id = _git(["config", "user.email"], cwd=root, check=False) and _git(["config", "user.name"], cwd=root, check=False)
    git = "git" if has_id else f"git -c user.name={WORK_IDENTITY[0]} -c user.email={WORK_IDENTITY[1]}"
    init = "" if _git(["rev-parse", "--git-dir"], cwd=root, check=False) else "git init -b main && "
    return (f'ask the user once, then: cd "{root.as_posix()}" && {init}git add -A && {git} commit --allow-empty -m '
            '"first commit" (it commits what is in the folder now; nothing is pushed), then preflight again')


def state_preflight(root: Path, rd: Path) -> int:
    checks = []

    def add(name, ok, detail="", fix=""):
        checks.append({"name": name, "ok": ok, "detail": detail, "fix": fix})

    v = verify_spec(rd)
    add("spec hash", v["ok"], v["detail"], "" if v["ok"] else f"re-freeze with {LOCK_SPEC} after Brain re-checks")
    if not _git(["rev-parse", "--verify", "-q", "HEAD"], cwd=root, check=False):  # clip-drop: a brand-new repo
        add("first commit", False, "the repository has no commit yet, and a run branches from one",
            first_commit_fix(root))
    dirty = _git(["status", "--porcelain"], cwd=root, check=False)
    add("git clean", dirty == "", dirty[:400], "" if not dirty else "commit or stash your changes first")
    lock = read_json(rd / "spec.lock", {}) or {}
    head = _git(["rev-parse", "HEAD"], cwd=root, check=False)
    fresh = not lock.get("head") or lock.get("head") == head
    add("spec fresh", fresh, "" if fresh else f"code moved from {lock.get('head', '')[:8]} to {head[:8]}",
        "" if fresh else "Brain re-checks the spec before Work starts")
    meta = run_meta(rd)
    skipped = overrides(meta)
    reg = registry()
    needed = [s for s in run_skills(rd) if s not in skipped]
    missing = [s for s in needed if s not in reg]
    add("skills", not missing, ", ".join(missing), "" if not missing else "ask the user once, then /js:install")
    changed = [s for s in needed if s in reg and Path(reg[s].get("path", "")).is_dir()
               and skill_hash(Path(reg[s]["path"])) != reg[s].get("sha256")]
    gone = [s for s in needed if s in reg and not Path(reg[s].get("path", "")).is_dir()]
    add("skills unchanged", not changed and not gone, ", ".join(changed + gone),
        "" if not (changed or gone) else "a registered skill changed or vanished since /js:install reviewed it: "
                                         "re-run /js:install for it")
    # D12: Codanna and context-mode are required.
    for tool, fix in (("codanna", "install Codanna, then re-run preflight"),
                      ("context-mode", "install context-mode as a Claude Code plugin (it needs Node.js 24.15 or newer), "
                                       "then re-run preflight")):
        found = find_tool(tool)
        if not found and tool in skipped:
            add(tool, True, f"skipped by the user: {skipped[tool].get('reason', '')}", "")
            continue
        add(tool, bool(found), found or "not on PATH or installed as a Claude Code plugin",
            "" if found else fix + f"; or, on the user's word, cupid state skip {tool} --reason \"...\"")
    if find_tool("codanna") and "codanna" not in skipped:
        st, what, fix = codanna_index(root)
        add("codanna index", st == "ok", what, "" if st == "ok" else
            fix + "; or, on the user's word, cupid state skip codanna --reason \"...\"")
    if (root / ".codanna").is_dir():
        ignored = _git(["check-ignore", ".codanna"], cwd=root, check=False)
        add("codanna index ignored", bool(ignored), "", "" if ignored else "add .codanna/ to .gitignore")
    import cupid_doctor
    sb = cupid_doctor.sandbox_row(root)
    if sb["status"] != "ok":  # the user asked for the sandbox: a run without it would be less protected than they think
        add("sandbox", False, sb["detail"], sb["fix"])
    ok = all(c["ok"] for c in checks)
    out({"ok": ok, "checks": checks})
    return 0 if ok else 1


def state_skip(root: Path, rd: Path, a) -> int:
    """Record the user's choice to go on without a missing tool or skill (skip with override).
    Only tools and skills can be skipped; specs, locks, checks and verdicts never can."""
    item = a.slug
    if not item or not a.reason:
        die("give the item and the user's reason: cupid state skip <codanna|context-mode|skill> --reason \"...\"", 2)
    if item not in SKIPPABLE_TOOLS and item not in run_skills(rd):
        die(f"{item} can't be skipped: only {', '.join(sorted(SKIPPABLE_TOOLS))} or a skill this run lists. "
            "The spec, the locked checks and the verdicts are never skippable")
    if not (a.approved or "").strip():  # 0.4.19: a skip is the user's call, checked like every other approval
        die(f'skipping {item} needs the user\'s yes: cupid state skip {item} --reason "..." --approved "<their words>"', 2)

    def add(meta):
        meta.setdefault("overrides", []).append({"item": item, "reason": a.reason, "at": now()})
        meta.setdefault("log", []).append({"at": now(), "step": f"decision: skipped {item} on the user's word ({a.reason}; "
                                                         f"user: {a.approved.strip()[:120]})"})
    update_json(rd / "run.json", add)
    render_state_md(root)
    out({"skipped": item, "degraded": degraded(run_meta(rd))})
    return 0


CONFIRM_MIN_QUOTE = 4  # characters; a 1-character quote is found almost anywhere


def state_confirm(root: Path, a) -> int:
    """Check digger findings mechanically: each `file:line | "quote" | ...` line is confirmed only if the quote is
    really in that file within 3 lines of the cited one. The root gets a checked list instead of re-reading
    (the dig ability's "the root confirms every finding", made small)."""
    src = Path(a.slug or "")
    if not src.is_file():
        die("give the findings file: cupid state confirm <file>", 2)
    base = Path(a.root).resolve() if getattr(a, "root", None) else root
    lines_out, ok, bad = [], 0, 0
    for ln in src.read_text(encoding="utf-8").splitlines():
        m = re.match(r'^\s*([^|:\s][^|:]*):(\d+)\s*\|\s*"(.*?)"\s*\|?(.*)$', ln)
        if not m:
            lines_out.append(ln)
            continue
        f, n, quote = (base / m.group(1).strip()).resolve(), int(m.group(2)), " ".join(m.group(3).split())
        hit = False
        if f.is_file() and is_inside(f, base) and len(quote) >= CONFIRM_MIN_QUOTE:
            text = f.read_text(encoding="utf-8", errors="replace").splitlines()
            window = " ".join(" ".join(text[max(0, n - 4):n + 3]).split())
            hit = quote in window
        ok, bad = ok + hit, bad + (not hit)
        lines_out.append(("[confirmed] " if hit else "[unconfirmed (haiku only)] ") + ln.strip())
    dest = src.with_name(src.stem + ".confirmed" + src.suffix)
    write_text_atomic(dest, "\n".join(lines_out) + "\n")
    out({"confirmed": ok, "unconfirmed": bad, "file": str(dest)})
    return 0


def state_skills(rd: Path) -> int:
    """What to hand each role: every skill this run needs, its files and its evidence keys."""
    reg, skipped = registry(), overrides(run_meta(rd))
    res = []
    for s in run_skills(rd):
        e = reg.get(s, {})
        res.append({"skill": s, "skipped": s in skipped, "registered": bool(e), "roles": e.get("roles", []),
                    "files": [f for f in (str(Path(e["path"]) / "SKILL.md"), str(Path(e["path"]) / "adapter.md"))
                              if Path(f).exists()] if e.get("path") else [],
                    "evidence_keys": e.get("evidence_keys", [])})
    out({"skills": res})
    return 0


FINALIZE_STEPS = ("finalize (report only, never edit code): re-index (codanna index), have Brain run the architecture "
                  "review read-only into a file, then cupid state finalize --review <file> [--backlog <file>] "
                  "--reindexed done|unavailable; or cupid state finalize --skip")


# ---------------------------------------------------------------- the setup stage (0.7.0)
# After the merge, what `## Setup` lists is done one step at a time: Claude's steps by Lead, the user's steps by the
# user (their word that it's done is recorded like any yes), and the real try last. Until the try has worked the run
# is "built, not set up yet", whatever else happened: the user said later, never answered, or stopped half way.
SETUP_DONE_WORDS = {"done", "worked", "works", "working", "finished", "selesai", "beres", "udah", "sudah", "berhasil",
                    "bisa", "kelar"}  # only an answer to a setup step's question


def setup_status(rd: Path, meta: dict | None = None) -> dict:
    meta = meta if meta is not None else run_meta(rd)
    spec = rd / "spec.md"
    plan = setup_plan(spec.read_text(encoding="utf-8")) if spec.exists() else {"present": False, "none": False,
                                                                                 "steps": []}
    rec = meta.get("setup") or {}
    done = rec.get("steps") or {}
    steps = plan["steps"]
    nxt = next((st for st in steps if str(st["n"]) not in done), None)
    if not plan["present"]:
        kind = "unstated"  # a spec frozen before 0.7.0
    elif plan["none"] or not steps:
        kind = "none"
    elif rec.get("worked"):
        kind = "done"
    else:
        kind = rec.get("state") or "not asked"
    return {"kind": kind, "total": len(steps), "done": len([st for st in steps if str(st["n"]) in done]),
            "next": nxt, "steps": steps, "simpler": plan.get("simpler"), "worked": rec.get("worked"),
            "changed": sorted({f for st in steps if str(st["n"]) in done for f in st.get("files", [])})}


def setup_line(rd: Path, meta: dict | None = None) -> str | None:
    """One honest sentence for the summary and the recap; None when there was nothing to set up."""
    st = setup_status(rd, meta)
    k, n, d = st["kind"], st["total"], st["done"]
    if k in ("none", "unstated"):
        return None
    if k == "done":
        w = st["worked"] or {}
        how = f"you said: \"{w.get('words')}\"" if w.get("words") else "its check passed"
        line = f"Set up, and it worked for real ({how})."
    elif k == "on":
        line = f"Built, not set up yet: {d} of {n} setup steps done, and the real try hasn't happened."
    elif k == "later":
        line = (f"Built, not set up yet: you chose to set it up later ({n - d} of {n} steps left). "
                f"/js:exec can resume run {rd.name} for it.")
    elif k == "asked":
        line = f"Built, not set up yet: you were asked whether to set it up ({n} steps) and haven't answered."
    else:
        line = f"Built, not set up yet: it has {n} setup steps, and nobody has asked you about them yet."
    if st["changed"]:
        line += " Setup changed " + ", ".join(st["changed"][:5]) + " (not judged by Test)."
    return line


def setup_step_text(rd: Path, st: dict) -> str:
    step, n = st["next"], st["total"]
    head = f"setup step {step['n']} of {n} ({'Claude' if step['who'] == 'claude' else 'the user'}'s): {step['text']}. "
    secrets = ("Keys, tokens and passwords go only into the user's own config folders, never into the repo, the run "
               "folder, a note or a report. ")
    if step["who"] == "claude":
        if step["try"]:
            return (head + f"This is the real try: run cupid state setup done {step['n']}. The helper runs its check "
                    f"(`{step['check']}`); only a pass marks the run set up. If it fails, tell the user what it said.")
        files = (f"For it you may edit {', '.join(step['files'])} in the project, nothing else. "
                 if step["files"] else "It changes no file in the project. ")
        return (head + "Do just this step now. " + files + secrets +
                f'Then: cupid state setup done {step["n"]} --note "<what you did, no secret in it>"')
    ask = ("ask them to use it once for real and tell you whether it worked" if step["try"] else
           "tell them just this step in plain words, exactly where to click or what to type, and wait for them to say "
           "it's done")
    return (head + f"It's the user's: {ask}. Then run cupid state setup done {step['n']} (it records the question) "
            'and again with --approved "<their reply, exactly>". Never do a sign-in, terms, an Allow button or a '
            "payment for them.")


def setup_edit_allowed(rd: Path, root: Path, target: Path) -> bool:
    """During the setup stage, the files Claude's current step names (and only those) may be edited by Lead."""
    meta = run_meta(rd)
    st = setup_status(rd, meta)
    step = st["next"]
    if not meta.get("merged") or st["kind"] != "on" or not step or step["who"] != "claude" or not step["files"]:
        return False
    try:
        rel = Path(os.path.abspath(target)).relative_to(Path(os.path.abspath(root))).as_posix()
    except ValueError:
        return False
    return any(rel == f.strip("/") or fnmatch.fnmatch(rel, f) for f in step["files"])


def state_setup(root: Path, rd: Path, a) -> int:
    meta = run_meta(rd)
    st = setup_status(rd, meta)
    action = a.slug or "show"
    if action == "show":
        out({"setup": st["kind"], "steps": st["steps"], "done": st["done"], "simpler": st["simpler"],
             "line": setup_line(rd, meta), "next": setup_step_text(rd, st) if st["kind"] == "on" and st["next"]
             else None})
        return 0
    if st["kind"] in ("none", "unstated"):
        die("this run has nothing to set up by hand (`## Setup` says none, or the spec is from before 0.7.0)")
    if not meta.get("merged"):
        die("setup comes after the merge: what isn't built yet can't be set up")
    if st["kind"] == "done":
        die("already set up: the real try worked")

    def save(log: str = "", steps: dict | None = None, **fields):
        def ch(m):
            rec = m.setdefault("setup", {})
            rec.update(fields)
            if steps:
                rec.setdefault("steps", {}).update(steps)
            if log:
                add_log(m, log)
        return update_json(rd / "run.json", ch)
    if action == "start":
        if not (a.approved or "").strip():
            save(state="asked", asked=(meta.get("setup") or {}).get("asked") or now())
            die("setting it up needs the user's yes: show them the steps, ask once, then run this again with "
                '--approved "<their reply>"', 2)
        meta = save(f"setup started (user: {a.approved.strip()})", state="on", started=now(), approved=a.approved.strip())
    elif action == "later":
        meta = save("setup left for later" + (f" (user: {a.reason})" if a.reason else ""), state="later", later=now())
    elif action == "done":
        if st["kind"] != "on":
            die("setup hasn't started: ask the user first, then cupid state setup start --approved \"<their reply>\"")
        step = st["next"]
        want = (a.text or [None])[0]
        if not step or want != str(step["n"]):
            die(f"setup steps go in order: the next one is {step['n'] if step else 'none'}")
        entry = {"at": now(), "by": step["who"]}
        if step["who"] == "you":
            if not (a.approved or "").strip():
                die(f"step {step['n']} is the user's: run this again with --approved \"<their reply, exactly>\"", 2)
            entry["words"] = a.approved.strip()
        elif step["try"]:
            res = run_cmd(step["check"], root, rd, 120, rd / "setup" / f"try-{step['n']}.out")
            entry["check"] = {k: res[k] for k in ("run", "exit", "output", "output_sha256")}
            if res["exit"] != 0:
                save(f"setup try {step['n']} failed (exit {res['exit']})")
                die(f"the real try failed (exit {res['exit']}): " + " | ".join(res["tail"][-4:]) +
                    ". Tell the user what it said; fix what setup can, or leave it for later")
        else:
            note = (getattr(a, "note", None) or "").strip()
            if not note:
                die(f'say what you did: cupid state setup done {step["n"]} --note "<what you did, no secret in it>"', 2)
            if SECRET_LIKE.search(note):
                die("that note looks like it holds a secret. Say what you did and where it went, never the value")
            entry["note"] = note[:300]
        worked = {"worked": {"at": now(), **({"words": entry["words"]} if "words" in entry else {"check": True})}} \
            if step["try"] else {}
        meta = save(steps={str(step["n"]): entry}, **worked)
    else:
        die("cupid state setup [show|start|later|done <n>]", 2)
    st = setup_status(rd, meta)
    out({"setup": st["kind"], "done": st["done"], "total": st["total"], "line": setup_line(rd, meta),
         "next": setup_step_text(rd, st) if st["kind"] == "on" and st["next"] else None})
    return 0


def committed_since_merge(root: Path, meta: dict) -> bool:
    """0.9.1: a commit after the merge changed the code, so a review can't be a record of what was merged any more."""
    landed = meta.get("landed_tree")
    return bool(landed) and _git(["rev-parse", "HEAD^{tree}"], cwd=root, check=False) != landed


def state_finalize(root: Path, rd: Path, a) -> int:
    """After the merge: keep the re-index and the architecture review as records, and prove no code changed.
    Proposals go to the backlog, never into the code. `--skip` keeps no review, so there's nothing to prove: it goes
    through when the code moved (the user's own commit, say) and records that it did (0.9.1)."""
    meta = run_meta(rd)
    if not meta.get("merged"):
        die("finalize comes after the merge: nothing verified to review yet")
    if meta.get("finalized"):
        die("already finalized")
    dirty = _git(["status", "--porcelain", "--untracked-files=no"], cwd=root, check=False)
    moved = committed_since_merge(root, meta) or bool(meta.get("landed_tree") and dirty)
    if moved and not a.skip:
        die("the code changed since the merge, so this isn't report-only any more. If you or Brain made the edit, "
            "undo it; a proposal the user wants becomes a new run with its own checks. If the change is the user's "
            "own, leave it alone: cupid state finalize --skip goes on without the review and records that the code moved")
    rec = {"at": now()}
    if a.skip:
        rec["skipped"] = True
        if moved:
            rec["code_moved"] = True
    else:
        if not a.review or not Path(a.review).is_file():
            die("give the review file: --review <file> (or --skip)", 2)
        if a.reindexed not in ("done", "unavailable"):
            die("say whether the index was refreshed: --reindexed done|unavailable", 2)
        write_text_atomic(rd / "arch-review.md", Path(a.review).read_text(encoding="utf-8"))
        rec.update(review="arch-review.md", reindexed=a.reindexed)
        if a.backlog and Path(a.backlog).is_file():
            items = [ln.strip() for ln in Path(a.backlog).read_text(encoding="utf-8").splitlines() if ln.strip()]
            log = cupid_dir(root) / "backlog.md"
            with locked(log):
                old = log.read_text(encoding="utf-8") if log.is_file() else "# Cupid.js backlog (proposals only)\n"
                if f"## {rd.name}" not in old:
                    write_text_atomic(log, old.rstrip("\n") + f"\n\n## {rd.name}\n" +
                                      "\n".join(i if i.startswith("-") else f"- {i}" for i in items) + "\n")
            rec["backlog_items"] = len(items)

    def setf(m):
        m["finalized"] = rec
        if moved:
            add_log(m, f"finalize skipped: the code changed after the merge {str(m.get('merge_commit'))[:8]} "
                       f"({'uncommitted edits' if dirty else 'later commits'}), so Test didn't judge what's there now")
    update_json(rd / "run.json", setf)
    render_state_md(root)
    out({"finalized": rec})
    return 0


def state_worktree(root: Path, rd: Path, meta: dict) -> int:
    wt = rd / "wt"
    if wt.exists():
        if not meta.get("branch") or not meta.get("base"):  # a crash between `worktree add` and saving: repair from git
            br = _git(["branch", "--show-current"], cwd=wt, check=False) or f"cupid/{meta['id']}"
            base = meta.get("base") or _git(["merge-base", "HEAD", br], cwd=root, check=False) or \
                _git(["rev-parse", "HEAD"], cwd=root, check=False)
            base_branch = meta.get("base_branch") or _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
            update_json(rd / "run.json", lambda m: m.update(worktree=str(wt), branch=br, base=base,
                                                            base_branch=base_branch))
            print(f"repaired the run's worktree record (branch {br})", file=sys.stderr)
        print(wt)
        return 0
    branch = f"cupid/{meta['id']}"
    base = _git(["rev-parse", "--verify", "-q", "HEAD"], cwd=root, check=False)
    if not base:
        die("the repository has no commit yet, and a run branches from one: " + first_commit_fix(root))
    base_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
    start = base
    if meta.get("from"):  # 0.8.1: the earlier run's commits come along; checks are still proven on its base
        start, base = meta["from"]["head"], meta["from"]["base"]
    if meta.get("branch") == branch and meta.get("base") and \
            _git(["rev-parse", "--verify", "-q", f"refs/heads/{branch}"], cwd=root, check=False):
        # 0.8.2: this run's own worktree folder was deleted: put it back on the run's branch, commits and all
        _git(["worktree", "prune"], cwd=root, check=False)
        _git(["worktree", "add", str(wt), branch], cwd=root)
        print(f"the run's worktree folder was missing; it's back on {branch}", file=sys.stderr)
        print(wt)
        return 0
    if _git(["rev-parse", "--verify", "-q", f"refs/heads/{branch}"], cwd=root, check=False):
        # 0.8.2: a branch left by an earlier run of the same name (or a worktree folder deleted by hand) gave a
        # Python error. Nothing is deleted on its own: the user decides about the old branch's commits
        die(f"the branch {branch} already exists (left by an earlier run, or its worktree folder was deleted). Run "
            f"`git worktree prune`; if the branch holds nothing you want, `git branch -D {branch}`, then run this "
            "again. Ask the user before deleting a branch with commits")
    _git(["worktree", "add", "-b", branch, str(wt), start], cwd=root)
    update_json(rd / "run.json", lambda m: m.update(worktree=str(wt), branch=branch, base=base, base_branch=base_branch))
    print(wt)
    return 0


# ---------------------------------------------------------------- the seal: helper state kept outside the repo
# The gate files live in the run folder, where any role with Bash could rewrite them. The helper keeps a second copy
# of their hashes in its own data folder, outside the project, and refuses when the two disagree. This detects a
# rewrite; it can't prevent one by a role that also finds and rewrites the data folder (spec section 7).


def seal_path(rd: Path) -> Path:
    return data_dir() / "seals" / (sha256_bytes(str(rd.resolve()).encode())[:16] + ".json")


FORCE_LOCK = 'cupid lock checks --force --approved "<their words>"'


def read_seal(rd: Path) -> tuple[dict | None, str]:
    """The helper's own record of a run, and what's wrong with it: "" (fine), "missing", "damaged: ..." (it was read,
    and it isn't a record) or "unreadable: ..." (it couldn't be read now, so nothing is known about it). Only the
    first two of those may ever be replaced. A record that reads fine but disagrees with the run is none of these."""
    try:
        s = json.loads(read_text_retrying(seal_path(rd)))
    except (FileNotFoundError, NotADirectoryError):
        return None, "missing"
    except OSError as e:
        return None, f"unreadable: {type(e).__name__}: {e.strerror or e}"
    except ValueError as e:
        return None, f"damaged: {type(e).__name__}: {e}"
    kinds = {"evidence": dict, "locked": dict, "extra_tries": dict, "accept_history": list}
    bad = [k for k, kind in kinds.items() if not isinstance(s.get(k, kind()), kind)] if isinstance(s, dict) else ["it"]
    return (None, f"damaged: {', '.join(bad)} has the wrong type") if bad else (s, "")


def seal_trouble(rd: Path, why: str) -> str:
    """What to tell the user when the helper's own record can't be used."""
    if why.startswith("unreadable"):
        return (f"the helper's own record of this run ({seal_path(rd)}) is there but can't be read right now ({why}). "
                "Nothing was changed, and it's never replaced while it can't be read: close whatever holds it (an "
                "antivirus scan, an editor) and run the same command again")
    return (f"the helper's own record of this run ({seal_path(rd)}, outside the project) is {why}, so its locks and "
            f"evidence can't be trusted. Nothing was changed. To go on, tell the user, and on their yes: {FORCE_LOCK} "
            "(run it once without --approved first, so the question is recorded). It runs every check on the base "
            "again and records the locks anew; checks that pass on the base are refused there, and every verdict from "
            "before has to be judged again")


def _seal_for_update(rd: Path) -> dict:
    """The seal, for the holder of its lock to change. A record that went missing from a frozen run, or can't be
    read, is never quietly re-made (0.8.1): only `cupid lock checks --force` does that, after its proof."""
    s, why = read_seal(rd)
    if why == "missing" and not (rd / "spec.lock").exists():
        s, why = {}, ""
    if why:
        raise Unreadable(seal_trouble(rd, why))
    s.setdefault("run", rd.name)
    s.setdefault("project", str(rd.resolve().parent.parent.parent))
    return s


def seal(rd: Path, change) -> None:
    """Change only the helper's own record of a run. What run.json holds too goes through update_pair."""
    with locked(seal_path(rd)):
        s = _seal_for_update(rd)
        change(s)
        write_json(seal_path(rd), s)


def seal_file(rd: Path, p: Path) -> None:
    """Record the hash of an evidence record, which only the helper writes."""
    h = sha256_file(p)
    seal(rd, lambda s: s.setdefault("evidence", {}).__setitem__(p.name, h))


def fail_locks(record: dict | None) -> set[str]:
    return {k for k, v in ((record or {}).get("locked") or {}).items() if v == "FAIL"}


def read_pair(rd: Path) -> tuple[dict, dict | None, str]:
    """run.json, the seal and what's wrong with the seal, read under both locks, so a decision never mixes one
    file from before an update with the other from after it."""
    with locked(rd / "run.json"), locked(seal_path(rd)):
        return (run_meta(rd), *read_seal(rd))


def update_pair(rd: Path, change, load_seal=_seal_for_update) -> dict:
    """Change run.json and the seal together. `change(meta, sealed)` changes both and may return the files that go
    with them, [(path, text)]. Written in this order: the seal, those files, run.json. Two files can't be replaced at
    once, so a crash in between leaves them disagreeing, which counts as "not done" everywhere, and running the same
    command again finishes it. A FAIL on either side always ends up on both."""
    with locked(rd / "run.json"), locked(seal_path(rd)):
        meta, sealed = _read_for_update(rd / "run.json"), load_seal(rd)
        files = change(meta, sealed) or []
        fails = {k: "FAIL" for k in sorted(fail_locks(meta) | fail_locks(sealed))}
        if fails:
            meta["locked"], sealed["locked"] = {**(meta.get("locked") or {}), **fails}, {**(sealed.get("locked") or {}), **fails}
        text = meta_text(meta)
        stamp_meta(rd, sealed, text)  # 0.8.1: the whole run.json is sealed, in this same write of the seal
        write_json(seal_path(rd), sealed)
        for p, ftext in files:
            write_text_atomic(p, ftext)
        write_text_atomic(rd / "run.json", text)
        return meta


def unfinished_lock(meta: dict, sealed: dict) -> bool:
    """The checks' lock counts once run.json has the hash the seal has. One that stopped in between never counted.
    A lock made by a version before 0.4.8 was never sealed: its run.json alone names it (an update mid-run, the
    fault that broke win-picker, must not turn that into a refusal)."""
    if not sealed.get("accept.lock") and not sealed.get("judge"):
        return False
    return (sealed.get("accept.lock") or None) != (meta.get("accept_lock") or None)


def seal_problems(rd: Path, cited: set[str] | None = None, pair: tuple | None = None) -> list[str]:
    """What the helper's own record says was changed outside it. A sealed file that changed or went missing counts
    everywhere. An evidence record with no seal only counts for the verdict that cites it (`cited`): one left by an
    older version (before it sealed evidence) or by hand can't make a verdict, so it no longer blocks every other one."""
    # 0.8.0: run.json no longer decides whether seals apply (setting schema_version to 0 skipped them all). A run
    # started before 0.4.8 has no seal and can't be finished by this version: start a new run.
    meta, s, why = pair or read_pair(rd)
    if s is None:
        return [seal_trouble(rd, why)] if why != "missing" or (rd / "spec.lock").exists() else []
    problems = []
    if meta_tampered(rd, s):
        problems.append("run.json was changed outside the helper (every field a gate reads is sealed with it)")
    for kind in ("spec.lock", "accept.lock"):
        if s.get(kind):
            p = rd / kind
            if not p.is_file():
                problems.append(f"{kind} was deleted outside the helper")
            elif sha256_file(p) != s[kind]:
                problems.append(f"{kind} was changed outside the helper")
        elif (rd / kind).is_file() and (kind == "spec.lock" or s.get("judge")):  # 0.8.1: a dropped hash shows
            # (a lock from before 0.4.8 was never sealed, and the seal has no judging mode then either)
            problems.append(f"the helper's record has no hash of {kind} (removed outside the helper): "
                            "cupid lock checks --force records the locks anew")
    if unfinished_lock(meta, s):
        problems.append("run.json and the helper's record name different locks of the checks (a lock that stopped "
                        "halfway, or an edit outside the helper), so neither counts: cupid lock checks --force proves "
                        "the checks on the base again")
    if s.get("judge") and meta.get("judge") and s["judge"] != meta["judge"]:
        problems.append(f"run.json's judging mode says {meta['judge']}, the helper's record says {s['judge']} "
                        "(changed outside the helper)")
    sealed_ev = s.get("evidence") or {}
    for name, h in sealed_ev.items():
        p = rd / "evidence" / name
        if not p.is_file():
            problems.append(f"evidence/{name} was deleted outside the helper")
        elif sha256_file(p) != h:
            problems.append(f"evidence/{name} was changed outside the helper")
    for p in (rd / "evidence").glob("*.json") if (rd / "evidence").is_dir() else []:
        if p.name not in sealed_ev and (cited is None or p.name in cited):
            problems.append(f"evidence/{p.name} has no seal from this helper (written by hand, or by a version "
                            f"before 0.4.8): judge it again with `cupid verdict run {p.stem.rsplit('-', 1)[0]}`")
    if (s.get("touch") or None) != (meta.get("touch_sha256") or None):
        problems.append("the touch list's hash in run.json was changed outside the helper (a wider touch list needs "
                        "`cupid lock touch <path>` and the user's yes)")
    gone = fail_locks(s) - fail_locks(meta)  # the other way round is only stricter: it blocks, and it isn't tampering
    if gone:
        problems.append(f"FAIL locks removed from run.json outside the helper: {', '.join(sorted(gone))} (only the "
                        "helper's record has them; they still hold)")
    for task, n in (meta.get("extra_tries") or {}).items():
        if int(n) > int((s.get("extra_tries") or {}).get(task, 0)):
            problems.append(f"extra tries for {task} were added outside the helper (they need the user's yes)")
    return problems


def user_blocks(rd: Path) -> list[str]:
    """0.9.0: what only the user's yes to the merge question can set aside: each failed live try nothing has cleared
    ("try-1"), whatever they said about it since. A no went to Work; a yes is `cupid state merge --approved`."""
    return [str(t.get("id")) for t in failed_tries(rd, rd / "wt")]


def merge_problems(root: Path, rd: Path, user_side: bool = True) -> list[str]:
    """Why the run can't land yet. The run verdict is the proof (0.8.0): a fresh Test ran every locked check on the
    final tree, under the current lock, and judged every criterion. Task verdicts are the path to it, so an old one
    (an earlier lock, an older version, later commits) no longer blocks a run the run verdict proves. A task whose
    latest verdict is a FAIL still does: Test said no to it. A run judged task by task needs a verdict for every
    task (judge once is only for small runs). So does a task verdict the helper finds
    invalid (hand-written, edited, or citing evidence without a seal): it's a sign of tampering, and `cupid state
    next` sends a fresh Test to judge that task again, so a sound run is never stuck on it. A try locked as FAIL blocks
    until a later try has a verdict, even when the FAIL's own verdict file is gone."""
    pair = read_pair(rd)
    meta, sealed, _ = pair
    lv = latest_verdicts(rd)
    cited = {f"{RUN_TASK}-{(read_json(lv[RUN_TASK], {}) or {}).get('try')}.json"} if RUN_TASK in lv else set()
    problems = seal_problems(rd, cited=cited, pair=pair)
    for key in sorted(fail_locks(meta) | fail_locks(sealed)):
        t, _, n = key.rpartition("-")
        last = (read_json(lv[t], {}) or {}).get("try") if t in lv else 0
        if t in [*(task_ids(rd) or [t]), RUN_TASK] and n.isdigit() and not (isinstance(last, int) and last > int(n)):
            where = [name for name, rec in (("run.json", meta), ("the helper's record", sealed)) if key in fail_locks(rec)]
            problems.append(f"{t} try {n} is locked as FAIL (in {' and '.join(where)}) and no later try was judged")
    once = judge_mode(rd, meta, sealed) == "once"
    for t in task_ids(rd):
        if t not in lv:
            if not once:  # a run judged task by task (large, or more than three tasks): each one is judged alone
                problems.append(f"{t}: no verdict (this run is judged task by task)")
            continue
        r = check_verdict(lv[t], rd, root, pair)
        if r["status"] == "invalid":  # hand-written or broken: a sign of tampering, and `next` says how to fix it
            problems.append(f"{t}: latest verdict is not a valid PASS (invalid: {'; '.join(r['reasons'])[:200]}): "
                            f"Test judges {t} again (cupid verdict run {t})")
        elif r["verdict"] != "PASS":  # Test said no to this task; a later run PASS can't outvote it
            problems.append(f"{t}'s latest verdict is {r['verdict']}: Work needs another try, then Test judges {t} again")
    if not verify_frozen_tasks(rd):  # 0.8.2: `state merge` run directly refused this only through `next`
        problems.append("tasks.md changed after the spec was frozen: its sizes decide how much is judged; put it "
                        "back, or freeze the spec again with the user's yes")
    if RUN_TASK not in lv:
        problems.append("no run verdict: Test must judge the final tree (cupid verdict run RUN)")
    else:
        r = check_verdict(lv[RUN_TASK], rd, root, pair)
        if r["status"] != "valid" or r["verdict"] != "PASS":
            problems.append(f"run verdict: {r['verdict']} ({r['status']}: {'; '.join(r['reasons'])})")
    for t in failed_tries(rd, rd / "wt") if user_side else []:  # 0.9.0: a failed live try counts until cleared
        problems.append(f"a live try of the app failed ({t.get('id')}: `{str(t.get('cmd'))[:80]}`, exit {t.get('exit')}) "
                        "and nothing has cleared it: Work fixes the code and the same try passes on the new commit, or "
                        "the user says yes to merging it anyway. For that, run cupid state merge once (it records the "
                        f"question), tell them what failed and ask in these words: \"Merge it although {t.get('id')} "
                        "failed?\" Only a yes to that, through cupid state merge --approved \"<their words>\", merges "
                        f"it. Any other answer (\"fix it\", a no): cupid state step \"decision {t.get('id')}: user: "
                        "<their words>\", and Work fixes it")
    uf = meta.get("user_fail") or {}
    if uf and uf.get("try") and not user_side:
        uf = {}  # a no to a failed try: the merge question can still take the user's later yes
    if uf and uf.get("head") == _git(["rev-parse", "HEAD"], cwd=rd / "wt", check=False):
        problems.append(f"the user tried the app and it didn't work (\"{str(uf.get('words'))[:120]}\"); nothing changed "
                        "since, so Work reproduces it first and fixes it")
    if not meta.get("branch"):
        problems.append("no worktree branch to merge")
        return problems
    if _git(["status", "--porcelain", "--untracked-files=no"], cwd=root, check=False):
        problems.append(
            "a merge is half done in your working tree. If it's this run's (a stop partway), git merge --abort undoes "
            "it, then cupid state merge again; if it's the user's own, they finish or abort it first"
            if _git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=root, check=False) else
            "your working tree has uncommitted changes; commit or stash them first")
    head = _git(["rev-parse", "HEAD"], cwd=root, check=False)
    if head != meta.get("base"):
        problems.append(f"your branch moved since the run started ({meta.get('base', '')[:8]} -> {head[:8]}): "
                        "run `cupid state rebase`, then a new run verdict, so what lands is what was verified")
    cur_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
    if meta.get("base_branch") and cur_branch != meta["base_branch"]:
        problems.append(f"you are on {cur_branch}, the run started from {meta['base_branch']}")
    return problems


def merged_in_git(root: Path, meta: dict) -> str:
    """The merge commit `cupid state merge` made for this run, if git has it on the current branch."""
    mc = _git(["log", "-1", "--merges", "--format=%H", "--fixed-strings", f"--grep=cupid: merge run {meta.get('id')}"],
              cwd=root, check=False)
    tip = _git(["rev-parse", "--verify", "-q", str(meta.get("branch"))], cwd=root, check=False)
    second = _git(["rev-parse", "--verify", "-q", f"{mc}^2"], cwd=root, check=False) if mc else ""
    # 0.8.2: a new run with an old run's name starts at that run's merge, so its tip "is in" the merge: it counts only
    # when the merge brought in this branch's own commit
    return mc if mc and tip and tip == second and tip != meta.get("base") else ""


def git_merge(root: Path, before: str, branch: str, message: str) -> None:
    """Merge the run branch, or leave the user's branch as it was (0.9.1). The project's own hooks run here, and one
    that refuses (or a commit git can't sign) stops git with the merge half done."""
    r = subprocess.run(["git", *identity_args(root, MERGE_IDENTITY), "merge", "--no-ff", branch, "-m", message],
                       cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0:
        return
    if _git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=root, check=False):
        # git won't abort over a merged file a hook (a formatter) changed again: stage those first, and only those,
        # so an edit the user makes to any other file meanwhile is kept
        names = lambda *args: {f for f in _git(["diff", "--name-only", "-z", *args], cwd=root,  # noqa: E731
                                               check=False).split("\0") if f}
        again = sorted(names() & names(before, branch))
        if again:
            _git(["--literal-pathspecs", "add", "-A", "--", *again], cwd=root, check=False)
        _git(["merge", "--abort"], cwd=root, check=False)
    said = "\n".join((r.stdout + "\n" + r.stderr).strip().splitlines()[-15:])[-1500:]
    if _git(["rev-parse", "-q", "--verify", "MERGE_HEAD"], cwd=root, check=False):
        state = "and the merge couldn't be undone: look at git status with the user, then git merge --abort"
    else:
        state = "so nothing was merged and the branch is as it was"
    die(f"git refused the merge, {state}. What git and the project's hooks said:\n{said}\nTell the user in plain "
        "words. If a hook or git's setup needs fixing, that's theirs to do or to ask for; then cupid state merge "
        "again. Never switch a hook off. If it's about the new code: cupid state step \"decision RUN: user: doesn't "
        "work: <their words>\", and Work fixes it")


def state_merge(root: Path, rd: Path, meta: dict) -> int:
    ev = read_json(rd / "evidence" / f"{RUN_TASK}-{run_try(rd, RUN_TASK)}.json", {}) or {}
    # 0.8.2: a merge stopped after git's merge, before its record: git already has it, so running it again records it
    done_mc = "" if meta.get("merged") or not meta.get("branch") else merged_in_git(root, meta)
    if done_mc:
        before = _git(["rev-parse", f"{done_mc}^1"], cwd=root)
        landed = _git(["rev-parse", f"{done_mc}^{{tree}}"], cwd=root)
        print("the merge was already in git (a stop before its record); recording it now", file=sys.stderr)
    else:
        problems = merge_problems(root, rd, user_side=False)
        if problems:
            out({"merged": False, "problems": problems})
            return 1
        flags, untried, blocks = run_flags(rd), core_untried(rd), user_blocks(rd)
        covered = merge_covered(rd)
        if (flags or untried or blocks or not covered) and not (getattr(_ARGS, "approved", None) or "").strip():
            die(merge_question(rd, meta, flags, untried, blocks), 2)  # 0.9.0: asked and enforced, never without a yes
        if blocks:  # the user said yes to merging although these tries failed (the helper checked it was asked)
            def accepted(m):
                m.setdefault("try_answers", {}).update({b: "yes" for b in blocks})
                if (m.get("user_fail") or {}).get("try"):
                    m.pop("user_fail", None)
            update_json(rd / "run.json", accepted)
        before = _git(["rev-parse", "HEAD"], cwd=root)
        git_merge(root, before, meta["branch"], f"cupid: merge run {meta['id']}")
        done_mc = _git(["rev-parse", "HEAD"], cwd=root)
        landed = _git(["rev-parse", "HEAD^{tree}"], cwd=root)
    matches = landed == ev.get("tree_hash")
    # 0.9.1: the tries merged on the user's yes and never fixed since (a hook may have refused that merge, and a later
    # try passed), so the report's first line never says the app worked when it didn't, nor that it failed when it
    # was fixed
    answers = run_meta(rd).get("try_answers") or {}
    failed = [str(t.get("id")) for t in failed_tries(rd, rd / "wt", count_answers=False)
              if answers.get(str(t.get("id"))) == "yes"]
    used = used_for_real(rd, ev, failed)
    done = {"merged": now(), "merge_commit": done_mc,  # what `cupid state rollback` reverts
            "merged_onto": before, "landed_tree": landed, "landed_tree_matches_verdict": matches,
            "used_for_real": used}  # 0.9.0: the summary step quotes it
    sizes = task_sizes(rd)
    if sizes and all(v == "tiny" for v in sizes.values()):  # a review would cost more than the change
        done["finalized"] = {"at": now(), "skipped": True, "why": "every task was tiny"}
    update_json(rd / "run.json", lambda m: m.update(done))
    _git(["worktree", "remove", str(rd / "wt")], cwd=root, check=False)
    res = {"merged": True, "branch": meta["branch"], "landed_tree_matches_verdict": matches,
           "first_line_of_your_report": used}
    if handover_needed(rd, run_meta(rd)):  # 0.9.0: done means the user has it running; its own step does it
        res["hand_over"] = "next: cupid state handover starts it for the user, detached, and says whether it runs"
    out(res)
    return 0 if matches else 1


def used_for_real(rd: Path, ev: dict, failed_tries: list[str] | None = None) -> str:
    """0.9.0: the report's first line says whether the app was really used, never only that checks passed. 0.9.1: a
    try that failed and was merged anyway on the user's yes comes first, so the line never says it worked."""
    core = frozen_core(rd)
    if failed_tries:
        return (f"Used for real: it failed. {' and '.join(failed_tries)} failed when the app was tried, and it was merged "
                "anyway on your yes; what the try showed is in evidence/tries/.")
    if not core:
        return "No core use to try (a fix or a library): the checks passed."
    if core.get("manual"):
        return (f"Not used for real by Cupid: you tried {core['id']} yourself and said it works "
                f"({core.get('reason', '')[:80]} kept a machine from trying it).")
    r = (ev.get("checks") or {}).get(core["id"]) or {}
    start = core.get("start", "")
    how = {"window": f" Start it any time with {start} (double-click it).", "web": f" Start it with: {start}",
           "cli": f" Run it with: {start}"}.get(core.get("kind", ""), "") if start else ""
    if r.get("exit") == 0:
        where = " on your screen" if core.get("screen") else ""
        return f"Used for real: yes. Test ran the app and {core['id']}, the core use, worked{where}.{how}"
    return f"Not used for real: {core['id']}'s real try didn't pass, so this merge rests on the other checks only.{how}"


HANDOVER_WAIT = 10  # seconds to wait for the app's running sign
HANDOVER_SIGN = re.compile(r"\b(running|ready|started|listening)\b", re.I)
HANDOVER_ERROR = re.compile(r"\b(error|exception|traceback|fatal|failed|could ?n[o']t|can ?n?[o']t|cannot|unable|"
                            r"not found|missing|denied)\b", re.I)
HANDOVER_NOT = re.compile(r"\b(not|n't|never|no longer|isn't|wasn't)\s+(yet\s+|been\s+)?(running|ready|started|listening)\b",
                          re.I)


def handover_sign(line: str) -> bool:
    """A line that says the app runs (0.9.0): the sign, on a line that isn't an error ("could not get ready") and
    doesn't deny it ("box is not running", 0.9.1)."""
    return bool(HANDOVER_SIGN.search(line)) and not HANDOVER_ERROR.search(line) and not HANDOVER_NOT.search(line)


def handover_needed(rd: Path, meta: dict) -> str:
    """0.9.0: the step that starts a merged window or web app for the user, or '' when it's done, skipped or not one."""
    core = frozen_core(rd)
    if not meta.get("merged") or core.get("manual") or core.get("kind") not in ("window", "web") or not core.get("start"):
        return ""
    ho = meta.get("handover") or {}
    if ho.get("status") in ("ok", "unconfirmed", "skipped"):
        return ""
    if ho.get("status") == "failed":  # 0.9.0: never the same start again for ever: the ways on
        log = f" Its output is in .cupid/runs/{rd.name}/{ho['output']}." if ho.get("output") else ""
        return (f"the app didn't stay running in the user's folder ({str(ho.get('why', ''))[:200]}).{log} Tell the "
                "user in plain words what failed and what the output says, then go on as they choose: fix it in a "
                "new run on the merged code (cupid state end --status failed, then cupid state init <slug> --mode "
                "exec with what failed as the brief), start it once more after something outside the code changed "
                "(cupid state handover), or stop here (cupid state end --status failed). It can't end as passed")
    return (f"start the app for the user, the way they will: cupid state handover. It starts {core['start']} detached, "
            f"waits up to {HANDOVER_WAIT} s for its running sign and records it; then tell them its one line. If they "
            'don\'t want it started now, ask once and: cupid state handover --skip --approved "<their words>"')


def _start_command(root: Path, start: str) -> tuple[list[str] | str, bool]:
    """How to start the app the way the user will: (command, shell). A start file is found where it is, never by name
    on the PATH, on Windows (cmd, PowerShell, Git Bash) as on Linux."""
    f = (root / start) if not Path(start).is_absolute() else Path(start)
    if not f.is_file():
        return start, True  # a command (a web app's server), run as written
    ext = f.suffix.lower()
    if os.name == "nt":
        if ext in (".cmd", ".bat"):
            return ["cmd", "/c", str(f)], False
        if ext == ".ps1":
            return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)], False
        if ext == ".lnk":
            return ["cmd", "/c", "start", "", str(f)], False
        return [str(f)], False
    if ext == ".desktop":
        m = re.search(r"^Exec=(.*)$", f.read_text(encoding="utf-8", errors="replace"), re.M)
        return (re.sub(r"%[fFuUick]", "", m.group(1)).strip() if m else str(f)), True
    if ext == ".sh" or not os.access(f, os.X_OK):
        return ["sh", str(f)], False
    return [str(f)], False


def state_handover(root: Path, rd: Path, a) -> int:
    """`cupid state handover` (0.9.0): after the merge, start the app the way the user will, fully detached so it
    outlives this command and Claude Code's own time limit, wait for its running sign, and record what happened."""
    meta = run_meta(rd)
    core = frozen_core(rd)
    if getattr(a, "skip", False):
        if not (getattr(a, "approved", None) or "").strip():  # 0.9.0: not starting it is the user's call
            die("not starting the app needs the user's yes: ask them once whether to leave it for now, then: cupid "
                'state handover --skip --approved "<their words>"', 2)
        update_json(rd / "run.json", lambda m: m.update(handover={"at": now(), "status": "skipped",
                                                                   "user": (a.approved or "")[:200]}))
        out({"handover": "skipped", "tell_user": "Not started now, as you asked. Start it any time with "
             f"{core.get('start', 'its start file')}."})
        return 0
    if not meta.get("merged"):
        die("the hand-over comes after the merge")
    if core.get("kind") not in ("window", "web") or not core.get("start"):
        die("nothing to hand over: only a window or web app with a `start:` is started for the user")
    cmd, shell = _start_command(root, core["start"])
    log = rd / "evidence" / "tries" / "handover.out"
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = 0
    if os.name == "nt":  # its own process group, no console, out of any job: it outlives this command
        flags = 0x00000008 | 0x00000200 | 0x01000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
    kw = dict(cwd=str(root), stdin=subprocess.DEVNULL, shell=shell)
    with open(log, "wb") as fh:
        try:
            if os.name == "nt":
                try:
                    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, creationflags=flags, **kw)
                except OSError:  # a job that forbids breaking away
                    proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, creationflags=flags & ~0x01000000, **kw)
            else:
                proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True, **kw)
        except OSError as e:
            proc, err = None, str(e)
    status, why = "failed", ""
    if proc is None:
        why = f"it couldn't be started: {err}"
    else:
        deadline = time.time() + HANDOVER_WAIT
        while time.time() < deadline:
            time.sleep(0.25)
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            code = proc.poll()
            # 0.9.0: the running sign counts on a line that isn't itself an error ("could not get ready" isn't one);
            # a warning before it ("settings missing, using defaults") doesn't make a running app dead
            if any(handover_sign(ln) for ln in lines):
                status = "ok"
                break
            if code not in (None, 0):
                why = f"it stopped right after starting (exit {code})"
                break
            bad = next((ln for ln in lines if HANDOVER_ERROR.search(ln)), "")
            if bad and code == 0:  # 0.9.1: the start file is done with an error and no sign; the app it started in
                status = "unconfirmed"  # the background may or may not run, so say which error, never "running"
                why = f"its start file ended without a running sign, and its output shows an error: {bad.strip()[:200]}"
                break
        if status == "ok":  # said it runs; still there a moment later?
            time.sleep(1.5)
            code = proc.poll()
            lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            first = next(i for i, ln in enumerate(lines) if handover_sign(ln))
            later = next((ln for ln in lines[first + 1:] if HANDOVER_ERROR.search(ln)), "")
            if code not in (None, 0):
                status, why = "failed", f"it said it was running, then stopped (exit {code})"
            elif later:  # 0.9.1: a start file that put the app in the background said "started", then it crashed
                status, why = "unconfirmed", f"it said it started, then its output shows an error: {later.strip()[:200]}"
        elif not why:  # 0.9.1: still alive when the wait ends is unconfirmed, never failed, whatever it printed
            code = proc.poll()
            bad = next((ln for ln in log.read_text(encoding="utf-8", errors="replace").splitlines()
                        if HANDOVER_ERROR.search(ln)), "")
            status = "unconfirmed" if code in (None, 0) else "failed"
            why = (f"it stopped (exit {code})" if status == "failed" else
                   f"it started, but it didn't say it's running within {HANDOVER_WAIT} s"
                   + (f"; its output shows: {bad.strip()[:200]}" if bad else ""))
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]
    rec = {"at": now(), "cmd": cmd if isinstance(cmd, str) else " ".join(cmd), "status": status, "why": why,
           "pid": proc.pid if proc else None, "output": "evidence/tries/handover.out"}
    update_json(rd / "run.json", lambda m: (m.update(handover=rec), add_log(m, f"hand-over: {status} {why}".strip())))
    m = re.search(r"^# (.+)$", (rd / "spec.md").read_text(encoding="utf-8"), re.M) if (rd / "spec.md").exists() else None
    name = m.group(1).strip() if m else root.name  # the app's name as the plan has it, not the folder's
    tell = {"ok": f"{name} is running. {core.get('use', '')}".strip() if core.get("use") else f"{name} is running.",
            "unconfirmed": (f"{name} was started, but {why}; it may not be running. If it "
                            "isn't, tell me (read its output first: " + rec["output"] + ")." if "error" in why
                            or "shows:" in why else
                            f"{name} is started, but it hasn't said it's running yet; if nothing happens, tell me "
                            "(read its output first: " + rec["output"] + ")."),
            "failed": f"{name} didn't stay running: {why}. I'll look into it before calling this done."}[status]
    out({"handover": status, "why": why, "tail": tail, "tell_user": tell})
    return 0 if status in ("ok", "unconfirmed") else 1


def merge_covered(rd: Path) -> bool:
    """0.9.0: the plan's freeze question said its yes also covers a merge with nothing flagged (`merge_ok` in the
    lock). A plan frozen before that said nothing about merging, so its merge is a question of its own."""
    return bool((read_json(rd / "spec.lock", {}) or {}).get("merge_ok"))


def merge_question(rd: Path, meta: dict, flags: list[str], untried: str, blocks: list[str] | None = None) -> str:
    """The one question before a merge that needs the user (0.9.0), with what they need to answer it."""
    parts = []
    if blocks:
        parts.append(f"a live try failed ({', '.join(blocks)}): tell them what it showed and ask in these words: "
                     f"\"Merge it although {' and '.join(blocks)} failed?\" Any answer but a yes to that (\"fix it\", "
                     f"a no): cupid state step \"decision {blocks[0]}: user: <their words>\", and Work fixes it")
    if not flags and not untried and not blocks:
        parts.append("the plan was frozen before its question covered the merge, so ask: every check passed and "
                     "nothing is flagged; merge it into their project?")
    if untried:
        core = frozen_core(rd)
        wt = (rd / "wt").as_posix()
        parts.append(f"not proven yet: Cupid couldn't try {untried} itself ({core.get('reason', '')[:100]}), so the "
                     f"user is the first to try it. Ask them to try it from the run's copy ({wt}, branch "
                     f"{meta.get('branch', '')}), started the way the setup step says. If it works, they say so. If it "
                     f"doesn't: cupid state step \"decision RUN: user: doesn't work: <exactly what they saw>\", and Work "
                     "starts by reproducing that")
    if flags:
        parts.append("tell the user these flags in a few lines: " + "; ".join(flags[:4]))
    return ("the merge waits for the user's yes (the question is recorded now). " + " ".join(parts)
            + '. On their yes: cupid state merge --approved "<their words>"')


def rollback_name(root: Path, a) -> str:
    """The run a rollback means: the one named, else the last one. The approval's question uses it too (0.9.1):
    without a name no question was recorded, so any quoted words went through unchecked."""
    return a.slug or (read_json(state_file(root), {}) or {}).get("last") or ""


def state_rollback(root: Path, a) -> int:
    """Undo a merged run with `git revert` of its merge commit: a new commit on top, history untouched (never a
    reset). The user's yes is recorded, like every other step that changes their branch."""
    name = rollback_name(root, a)
    if not name or not re.fullmatch(r"[\w.-]+", name):
        die("give the run to roll back: cupid state rollback <run> --approved \"<their words>\"", 2)
    rd = cupid_dir(root) / "runs" / name
    meta = run_meta(rd) if rd.is_dir() else {}
    mc = meta.get("merge_commit")
    if not mc:
        die(f"{name} has no recorded merge commit (not merged, or merged before 0.4.8); revert it by hand with "
            "git revert -m 1 <merge commit>")
    if meta.get("rolled_back"):
        die(f"{name} was already rolled back by {meta['rolled_back'].get('commit', '?')[:8]}")
    if not is_ancestor(mc, _git(["rev-parse", "HEAD"], cwd=root), root):
        die(f"the merge commit {mc[:8]} isn't in this branch's history; switch to the branch it was merged into")
    if _git(["status", "--porcelain", "--untracked-files=no"], cwd=root, check=False):
        die("your working tree has uncommitted changes; commit or stash them first, so the revert is the only change")
    if not (a.approved or "").strip():
        die(f'rolling back {name} reverts merge {mc[:8]} on your branch: cupid state rollback {name} '
            '--approved "<their words>"', 2)
    r = subprocess.run(["git", *identity_args(root, MERGE_IDENTITY), "revert", "-m", "1", "--no-edit", mc],
                       cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        subprocess.run(["git", "revert", "--abort"], cwd=str(root), capture_output=True)
        die(f"git revert stopped (conflict with later commits?), nothing changed: {r.stderr.strip()[:300]}")
    commit = _git(["rev-parse", "HEAD"], cwd=root)

    def mark(m):
        m["rolled_back"] = {"at": now(), "commit": commit, "user": a.approved.strip()[:300]}
        m.setdefault("log", []).append({"at": now(), "step": f"decision: rolled back (user: {a.approved.strip()[:120]})"})
    update_json(rd / "run.json", mark)
    out({"rolled_back": name, "reverted": mc, "revert_commit": commit})
    return 0


def state_rebase(root: Path, rd: Path, meta: dict) -> int:
    """Move the run branch onto your branch's new HEAD. Every verdict before this is stale afterwards."""
    wt = rd / "wt"
    if not wt.exists():
        die("no worktree to rebase")
    head = _git(["rev-parse", "HEAD"], cwd=root)
    span = lambda: [ln.split("\t") for ln in _git(  # noqa: E731
        ["log", "--format=%H%x09%at%x09%s", f"{head}..HEAD"], cwd=wt, check=False).splitlines() if ln]
    old_span = [x for x in (ln.split("\t") for ln in _git(
        ["log", "--format=%H%x09%at%x09%s", f"{meta.get('base', head)}..HEAD"], cwd=wt, check=False).splitlines()) if len(x) == 3]
    r = subprocess.run(["git", *identity_args(wt, WORK_IDENTITY), "rebase", head], cwd=str(wt), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        subprocess.run(["git", "rebase", "--abort"], cwd=str(wt), capture_output=True)
        out({"rebased": False, "detail": "conflict: the run branch and your changes touch the same lines",
             "options": ["resolve by sending Work a task to redo the change on the new base",
                         "undo your new commits, then merge", "stop the run"]})
        return 1
    # 0.8.1: the rebase gives every run commit a new hash. Work's reports name the old ones, so the helper names
    # the new ones for them (same subject and author time), or a small run asked for a report fix for ever.
    new_by = {(t, subj): h for h, t, subj in (x for x in span() if len(x) == 3)}
    moved_to = {h: new_by[(t, subj)] for h, t, subj in old_span if (t, subj) in new_by and new_by[(t, subj)] != h}
    # 0.8.2: also from what the reports name, so running it again after a stop between git's rebase and the report
    # update (old_span is already the new commits then) still finds the new hashes
    wt_head = _git(["rev-parse", "HEAD"], cwd=wt, check=False)
    for c in reported_commits(rd):
        if c and not any(o.startswith(c) for o in moved_to) and not is_ancestor(c, wt_head, wt):
            ident = _git(["log", "-1", "--format=%at%x09%s", c], cwd=wt, check=False).split("\t")
            if len(ident) == 2 and tuple(ident) in new_by:
                moved_to[c] = new_by[tuple(ident)]
    for f in sorted((rd / "work").glob("*.md")) if (rd / "work").is_dir() else []:
        text = f.read_text(encoding="utf-8", errors="replace")
        new_text = re.sub(r"^(\s*\W*(?:commit|also)\W*:\s*`?)([0-9a-f]{7,40})",
                          lambda m: m.group(1) + next((n[:len(m.group(2))] for o, n in moved_to.items()
                                                       if o.startswith(m.group(2))), m.group(2)), text,
                          flags=re.M | re.I)
        if new_text != text:
            st = f.stat()
            f.write_text(new_text.rstrip("\n") + f"\nrebased by the helper onto {head[:8]}: commit hashes updated\n",
                         encoding="utf-8")
            os.utime(f, (st.st_atime, st.st_mtime))  # 0.8.2: the helper's edit isn't a new try by Work
    base_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)

    def moved(m):
        add_log(m, f"rebased from {m.get('base', '')[:8]} onto {head[:8]}")
        m.update(base=head, base_branch=base_branch)
    update_json(rd / "run.json", moved)
    out({"rebased": True, "base": head, "next": "run a new run verdict: cupid verdict run RUN"})
    return 0


# ---------------------------------------------------------------- cupid tidy


def cmd_tidy(a) -> int:
    root = project_root()
    skip = {".git", ".cupid", ".codanna", "node_modules", ".venv", "venv", "__pycache__"}
    strays, left = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for f in filenames:
            if f in STRAY_NAMES or f.startswith("cupid-"):
                # 0.9.1: a file git tracks is the project's own, whatever its name; asked from its own folder, so a
                # repository inside this one answers for its files
                if _git(["--literal-pathspecs", "ls-files", "--", f], cwd=Path(dirpath), check=False):
                    continue
                (strays if f in STRAY_NAMES else left).append(Path(dirpath, f))
    empty, dupes, seen = [], [], {}
    cd = cupid_dir(root)
    if cd.is_dir():
        for dirpath, dirnames, filenames in os.walk(cd):
            # evidence/ legitimately repeats output across tries; wt/ is project code
            dirnames[:] = [d for d in dirnames if d not in ("wt", ".basewt", "evidence")]
            if not dirnames and not filenames:
                empty.append(Path(dirpath))
            for f in filenames:
                p = Path(dirpath, f)
                if p.stat().st_size <= 1 or f in ("run.json", ".gitignore"):  # 1 byte: a lock file (`locked`)
                    continue
                h = sha256_file(p)
                if h in seen:
                    dupes.append((p, seen[h]))
                else:
                    seen[h] = p
    leftovers, removed = [], []
    runs = cd / "runs"
    active = (read_json(state_file(root), {}) or {}).get("active")
    wt_notes = {}
    if a.apply:
        _git(["worktree", "prune"], cwd=root, check=False)  # forget worktrees whose folder is already gone
    known = {str(Path(ln[9:]).resolve()) for ln in _git(["worktree", "list", "--porcelain"], cwd=root,
                                                         check=False).splitlines() if ln.startswith("worktree ")}
    for rd in (sorted(p for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []):
        wt = rd / "wt"
        if rd.name == active or not wt.exists():
            continue
        leftovers.append(str(wt))
        if str(wt.resolve()) not in known:  # a folder git no longer tracks: nothing in it is a commit
            wt_notes[str(wt)] = "git no longer knows this worktree; --apply moves the folder to the trash"
            if a.apply:
                moved_wt = data_dir() / "trash" / now().replace(":", "") / f"{rd.name}-wt"
                moved_wt.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(wt), moved_wt)
                removed.append(str(wt))
            continue
        if _git(["status", "--porcelain"], cwd=wt, check=False):
            wt_notes[str(wt)] = "has uncommitted or untracked files, so it's kept; look inside, then remove it by hand"
            continue
        wt_notes[str(wt)] = "clean; --apply removes it (the run branch keeps the commits)"
        if a.apply:
            r = subprocess.run(["git", "worktree", "remove", str(wt)], cwd=str(root), capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            if r.returncode == 0:
                removed.append(str(wt))
            else:
                wt_notes[str(wt)] = f"git refused to remove it: {r.stderr.strip()[:200]}"
    # Temp files a killed process left (write_text_atomic's `.<name>.<pid>.tmp`), older than an hour.
    temps = [p for base in (cd, data_dir()) if base.is_dir() for p in base.rglob(".*.tmp")
             if re.fullmatch(r"\..+\.\d+\.tmp", p.name) and time.time() - p.stat().st_mtime > 3600
             and "wt" not in p.relative_to(base).parts]
    old_runs = []
    if a.older_than is not None:  # retention is opt-in: nothing old is touched unless asked
        cutoff = time.time() - a.older_than * 86400
        for rd in (sorted(p for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []):
            m = read_json(rd / "run.json", {}) or {}
            if rd.name == active or not m.get("ended") or (rd / "wt").exists():
                continue  # active, unfinished, or still holding a worktree: never
            if max((p.stat().st_mtime for p in rd.rglob("*")), default=rd.stat().st_mtime) < cutoff:
                old_runs.append(rd)
    moved = []
    if a.apply and (temps or old_runs):
        trash = data_dir() / "trash" / now().replace(":", "")
        trash.mkdir(parents=True, exist_ok=True)
        notes = []
        for p in temps + old_runs:
            dest = trash / f"{len(moved):03d}-{p.name}"
            shutil.move(str(p), dest)
            moved.append(str(p))
            notes.append(f"{dest.name}: {p} ({'finished run older than the limit' if p in old_runs else 'temp file a killed process left'})")
        with (trash / "notes.txt").open("a", encoding="utf-8") as fh:
            fh.write("\n".join(notes) + "\n")
    if a.apply and strays:  # duplicates are only flagged: run folders may legitimately repeat a file
        trash = data_dir() / "trash" / now().replace(":", "")
        trash.mkdir(parents=True, exist_ok=True)
        notes = []
        for p, why in [(s, "stray Cupid file outside Cupid's folders") for s in strays]:
            dest = trash / f"{len(moved):03d}-{p.name}"
            shutil.move(str(p), dest)
            moved.append(str(p))
            notes.append(f"{dest.name}: {p} ({why})")
        with (trash / "notes.txt").open("a", encoding="utf-8") as fh:
            fh.write("\n".join(notes) + "\n")
    out({"strays": [str(s) for s in strays],
         "left_in_place": [str(s) for s in left],  # named like Cupid's, but not a file Cupid writes: never moved
         "stale_temp_files": [str(p) for p in temps],
         "old_runs": [str(p) for p in old_runs], "duplicates": [[str(d), str(o)] for d, o in dupes],
         "empty_folders": [str(e) for e in empty], "moved_to_trash": moved,
         "leftover_worktrees": leftovers, "worktree_notes": wt_notes, "removed_worktrees": removed})
    return 0


# ---------------------------------------------------------------- cupid local

TINY_JOBS = {
    "summarise": "Summarise the text below in at most 5 lines. Plain words, no preamble.",
    "classify": "Classify the log text below as one of: error, warning, info. Answer with the one word, then one line why.",
    "sort": "Sort the findings below from major to minor. Keep each line exactly as written.",
    "check-folder": "The text below is a file listing and a set of folder rules. List every file that breaks a rule, one per line, or 'none'.",
    "pick": "Below are numbered lines of command output and how many to keep. Pick the lines that best explain what "
            "went wrong. Answer with only a JSON array of the line numbers, like [3, 17, 18]. Never write any other text.",
}


def local_config() -> dict:
    cfg = read_json(data_dir() / "config.json", {}) or {}
    loc = cfg.get("local", {})
    return {"enabled": bool(loc.get("enabled", False)),  # D10: off until Stage 0 shows it matches Haiku
            "url": loc.get("url", "http://127.0.0.1:8765"),
            "timeout": float(loc.get("timeout", 20))}


def log_line(name: str, text: str) -> None:
    p = data_dir() / "logs" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{now()} {text}\n")


def tiny_answer(job: str, text: str, local_only: bool = False) -> str:
    """One tiny job: the local model if it's on, else Haiku (never with local_only). Cached by job, prompt and hash."""
    # The key includes the prompt, so changing a job's wording never serves an answer to the old wording.
    key = sha256_bytes(f"v2\n{job}\n{TINY_JOBS[job]}\n{text}".encode())
    cache = data_dir() / "cache" / "local" / f"{key}.txt"
    if cache.exists():  # same job, same content hash: reuse, never stale
        return cache.read_text(encoding="utf-8").rstrip("\n")
    cfg, answer, source = local_config(), None, None
    if cfg["enabled"]:
        try:
            req = urllib.request.Request(cfg["url"].rstrip("/") + "/tiny",
                                         data=json.dumps({"job": job, "text": text}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=cfg["timeout"]) as r:
                answer, source = json.loads(r.read().decode()).get("answer"), "local"
            if not answer:
                raise ValueError("empty answer")
        except (urllib.error.URLError, OSError, ValueError) as e:
            answer = None
            log_line("local.log", f"fallback to haiku: local service failed ({e.__class__.__name__}: {e})")
    else:
        log_line("local.log", "fallback to haiku: local model switched off")
    if answer is None and local_only:
        die("the local model gave no answer")
    if answer is None:
        # Plain `claude -p`, not --bare: --bare doesn't use the OAuth sign-in (Stage 0 finding).
        claude = os.environ.get("CUPID_CLAUDE_BIN") or shutil.which("claude") or "claude"  # claude.cmd on Windows
        try:
            r = subprocess.run([claude, "-p", "--model", "haiku", TINY_JOBS[job]], input=text, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=180,
                               env={**os.environ, "CUPID_NESTED": "1"})
        except (OSError, subprocess.TimeoutExpired) as e:
            die(f"haiku fallback failed: {e}")
        if r.returncode != 0:
            die(f"haiku fallback failed: {r.stderr.strip()[:300]}")
        answer, source = r.stdout.strip(), "haiku"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(answer + "\n", encoding="utf-8")
    log_line("local.log", f"{job} answered by {source}")
    return answer


def cmd_local(a) -> int:
    if a.job not in TINY_JOBS:
        die(f"tiny jobs only: {', '.join(TINY_JOBS)}", 2)
    text = Path(a.input).read_text(encoding="utf-8") if a.input != "-" else sys.stdin.read()
    answer = tiny_answer(a.job, text)
    key = sha256_bytes(f"v2\n{a.job}\n{TINY_JOBS[a.job]}\n{text}".encode())
    dest = Path(a.output) if a.output else data_dir() / "cache" / "local" / f"{key}.txt"
    if dest != data_dir() / "cache" / "local" / f"{key}.txt":
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(answer + "\n", encoding="utf-8")
    print(dest)
    return 0


# ---------------------------------------------------------------- the split-out parts
# cupid lock and verdict live in cupid_verdict.py, the hook handlers in cupid_hooks.py. They import what they need
# from above, so they are imported here, after it, and every name stays reachable as cupid_cli.<name>.
from cupid_verdict import (  # noqa: E402,F401
    extra_tries,
    verify_spec,
    TAGS,
    CLASSES,
    spec_item_problems,
    SPEC_SECTIONS,
    SIZES,
    spec_section,
    relock_covered,
    setup_plan,
    setup_problems,
    SECRET_LIKE,
    acceptance_ids,
    core_info,
    real_use_kind,
    real_use_start,
    spec_shape_problems,
    accept_entries,
    load_checks,
    screen_ids,
    machine_tools,
    later_ideas,
    new_app,
    manifest_state,
    run_setup,
    lock_checks,
    _lock_checks,
    _prove_and_lock,
    run_try,
    untracked,
    left_by_checks,
    try_files,
    reported_commits,
    claimed_by,
    STRAY_PROBLEM,
    refusal_owner,
    changed_files,
    work_report_commit,
    last_judged_head,
    DIFF_BUDGET,
    REPORT_MAX_LINES,
    FACT_LINE,
    REPORT_PROBLEM,
    NOT_A_DEP,
    HANDOFF_FORMATS,
    HANDOFF_EXAMPLE,
    REPORT_KEYS,
    _REPORT_KEY,
    _report_key,
    _report_value,
    canonical_report,
    report_format,
    read_work_report,
    counted_fail,
    counted_fails,
    kept_names,
    task_start,
    code_line_count,
    declared_deps,
    undeclared_deps,
    GENERATED,
    PY_BUILTIN_DECOS,
    _deco_name,
    dead_python_code,
    JS_EXT,
    is_js_file,
    js_strip,
    js_definitions,
    dead_js_code,
    js_entries,
    copied_code,
    project_texts,
    WORK_TESTS,
    pytest_command,
    red_first_work_tests,
    red_first_js,
    js_test_command,
    empty_folder_problems,
    harmless_edit_problems,
    ficent_code,
    ficent_run,
    evidence_run,
    current_touch_sha,
    lock_touch,
    lock_skill,
    skill_ref,
    untested,
    untested_text,
    unread_code,
    skill_fetch,
    skill_adopt,
    cmd_lock,
    verify_accept,
    touch_globs,
    in_touch_list,
    _glob,
    required_criteria,
    check_verdict,
    note_locked,
    reuse_candidate,
    verdict_reuse,
    verdict_fix,
    cmd_verdict,
)
from cupid_hooks import (  # noqa: E402,F401
    hook_target,
    role_of,
    ROLE_FILES,
    HELPER_FILES,
    run_write_allowed,
    allowed_agents,
    block,
    SPAWN_TOOLS,
    hook_main_edit,
    BASH_WRITES,
    GUARDED_RUN_PARTS,
    bash_guard,
    real_redirects,
    redirect_targets,
    data_paths,
    helper_only_paths,
    helper_launcher,
    env_problem,
    hook_role_scope,
    hook_folders,
    transcript_usage,
    record_tokens,
    hook_subagent_stop,
    hook_session_end,
)


# ---------------------------------------------------------------- approvals the user really gave
# --approved "<their words>" used to be taken on trust, then (0.4.12) checked as a substring of anything the user
# said in a day, so "do not ship it" approved "ship it" and one "yes" worked any number of times. Since 0.4.17 an
# approval is a question and its answer: the helper records the question (the action, its target, the run) when a
# command that needs a yes runs without one, and only a message the user sent after that, which as a whole reads as
# a yes, can answer it, once. The user-prompt hook keeps the user's messages in the data folder (never the project),
# each line chained to the one before by a hash, and the newest hash goes into the run's seal, so a hand edit shows.
# Trust add is the exception: it is often run in a terminal before the project has a .cupid/ folder.
PROMPT_KEEP, PROMPT_HOURS, ANSWER_WORDS = 100, 24, 25

# Whole words, after _norm (lower case, no quote marks or apostrophes). English and Indonesian.
YES_WORDS = {"yes", "y", "yep", "yeah", "yup", "ya", "yea", "ok", "okay", "oke", "okey", "okie", "k", "kk", "sure",
             "approve", "approved", "lgtm", "confirm", "confirmed", "proceed", "agree", "agreed", "fine", "correct",
             "go", "do", "ship", "merge", "freeze", "build", "start", "continue", "resume", "install", "trust",
             "rollback", "retry", "execute", "exec", "iya", "iyaa", "iyap", "yoi", "boleh", "setuju", "lanjut",
             "lanjutkan", "gas", "gass", "sip", "siap", "betul", "benar", "bener", "mantap", "acc", "jalan",
             "jalankan", "eksekusi", "👍", "✅", "👌"}
NO_WORDS = {"no", "nope", "nah", "not", "never", "stop", "wait", "cancel", "hold", "but", "except", "instead",
            "unless", "without", "dont", "doesnt", "didnt", "isnt", "wont", "cant", "cannot", "shouldnt", "wouldnt",
            "arent", "aint", "tidak", "tdk", "nggak", "ngga", "gak", "ga", "enggak", "engga", "jangan", "belum",
            "batal", "tunggu", "tapi", "kecuali", "bukan", "stop", "👎", "❌", "✋"}
# A deferral is not a yes ("ok later", "ok nanti"), with one exception: /js:think ends on "Save for later, or
# execute now?" and both answers freeze the spec, so for the spec freeze alone that option's own wording is a yes.
LATER_WORDS = {"later", "tomorrow", "tonight", "soon", "nanti", "besok", "lusa", "ntar", "entar", "nantinya"}
SAVE_FOR_LATER = re.compile(r"\b(save|simpan)( it| aja| saja| dulu)? (for|untuk|buat) (later|nanti)\b")
SPEC_YES_WORDS = {"save", "simpan"}  # only an answer to the spec question
SOFT_JOINS = {"but", "tapi"}  # 0.7.2: not a no by itself; what follows must be a side remark
CONDITION_WORDS = {"except", "unless", "instead", "without", "kecuali"}  # a yes with these approves something else
FIX_WORDS = {"fix", "fixed", "fixing", "repair", "redo", "rework", "retry", "perbaiki", "perbaikin", "benerin",
             "betulin", "betulkan", "ulang", "ulangi"}  # 0.9.1: "yes, fix it" to "Merge it although try-1 failed?"
# 0.9.1 (the full review, 7): a verb is a yes only alone or in a set phrase ("go", "go ahead", "do it", "merge it");
# "go back", "start over please", "build it again" and "ok let me think" ask for something else
VERB_YES = {"go", "do", "ship", "merge", "freeze", "build", "start", "continue", "resume", "install", "trust",
            "rollback", "retry", "execute", "exec", "lanjut", "lanjutkan", "gas", "gass", "jalan", "jalankan",
            "eksekusi"}
VERB_FORMS = VERB_YES | {v + "ing" for v in VERB_YES} | {v[:-1] + "ing" for v in VERB_YES if v.endswith("e")} | \
    {v + v[-1] + "ing" for v in VERB_YES} | {v + "s" for v in VERB_YES}  # "start building", "go merging"
SET_PHRASE = {"it", "ahead", "now", "please", "pls", "then", "on", "for", "this", "that", "right", "away", "and",
              "sekarang", "aja", "saja", "dulu", "ya", "yah", "deh", "dong", "yuk", "ayo"}
NOT_YES = {"back", "over", "nothing", "think", "again", "balik", "mikir", "pikir", "kembali"}
FILLER_WORDS = {"it", "aja", "saja", "dulu", "ya", "yah", "deh", "dong", "just", "maybe", "the", "a", "an", "can",
                "be", "is", "will", "bisa"}


def prompts_path(root: Path) -> Path:
    return data_dir() / "prompts" / (sha256_bytes(str(root.resolve()).encode())[:16] + ".jsonl")


def asks_path(root: Path) -> Path:
    """The questions waiting for an answer and the answers already used, beside the record of messages."""
    return prompts_path(root).with_suffix(".asks.json")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\"'`“”‘’]", "", s)).strip().strip(".,!;:").lower()


def _words(text: str) -> list[str]:
    return re.findall(r"\w+|[^\w\s.,!;:()\-]", text)


def answer_problem(text: str, action: str | None = None) -> str | None:
    """None when a whole message reads as a yes to `action`: a yes word, no no-word, no condition, no deferral of
    the yes itself, no question, not an essay. Since 0.7.2 a side remark counts ("yes, the hotkey can change later",
    "yes but the colour can change later"): a later-word in a clause of its own that has no yes word and says
    something. A yes that is itself deferred ("ok later", "yes, tomorrow"), anything after "but" that isn't such a
    remark ("yes but rename it first"), a condition ("except", "unless") and every no-word ("no", "wait", "don't")
    are still refused, and Lead asks again in one line."""
    spec = action == "lock spec"
    step = bool(action and action.startswith("state setup done "))
    body = re.sub(r"[\"'`“”‘’]", "", text.lower())  # "don't" reads as "dont", a no-word
    body = SAVE_FOR_LATER.sub("save", body) if spec else body
    w = _words(body)

    def yes(word):
        return word in YES_WORDS or (spec and word in SPEC_YES_WORDS) or (step and word in SETUP_DONE_WORDS)
    if "?" in text:
        return "it's a question, not an answer"
    if len(w) > ANSWER_WORDS:
        return f"it's longer than {ANSWER_WORDS} words, so it isn't a plain yes"
    no = [x for x in w if x in NO_WORDS and x not in SOFT_JOINS and x not in CONDITION_WORDS]
    if no:
        return f"it says \"{no[0]}\""
    cond = [x for x in w if x in CONDITION_WORDS]
    if cond:
        return f"it adds a condition (\"{cond[0]}\")"
    fix = [x for x in w if x in FIX_WORDS]
    if fix and action and action.startswith("state merge") and "although" in action:
        return f"it asks for a fix (\"{fix[0]}\"), not for the merge"
    if not any(yes(x) for x in w):
        return "it has no yes in it"
    off = [x for x in w if x in NOT_YES]
    if off:
        return f"it asks for something else (\"{off[0]}\")"
    if not any(yes(x) and x not in VERB_YES for x in w):  # only verbs: each alone or in a set phrase in its clause
        for _, clause in _clauses(body):
            cw = _words(clause)
            extra = [x for x in cw if x not in VERB_FORMS and x not in SET_PHRASE and x not in FILLER_WORDS]
            if extra and any(x in VERB_YES for x in cw):
                return f"a bare \"{next(x for x in cw if x in VERB_YES)}\" is a yes only alone or as in \"go " \
                       f"ahead\", \"do it\" (it also says \"{extra[0]}\")"
    for after_but, clause in _clauses(body):
        cw = _words(clause)
        later = [x for x in cw if x in LATER_WORDS]
        if later:
            content = [x for x in cw if x not in LATER_WORDS and x not in FILLER_WORDS and not yes(x)]
            if any(yes(x) for x in cw) or len(content) < 2:
                return f"it says \"{later[0]}\""  # the yes itself is put off
        elif after_but and cw:
            return f"it adds something after \"but\": \"{clause.strip()[:40]}\""
    return None


def _clauses(text: str) -> list[tuple[bool, str]]:
    """(comes after but/tapi, clause) for each part of a message, split at punctuation and joining words."""
    parts, after = [], False
    for piece in re.split(r"([,;.!\n]|\b(?:but|tapi|and|then|lalu|terus|trus)\b)", text):
        if piece is None:
            continue
        joiner = piece.strip().lower()
        if joiner in SOFT_JOINS:
            after = True
        elif joiner in ("and", "then", "lalu", "terus", "trus") or re.fullmatch(r"[,;.!\n]?", piece.strip()):
            after = after and joiner in ("", ",")  # "but x, y" keeps y with x; a full stop ends it
        elif piece.strip():
            parts.append((after, piece))
    return parts


def _entry_hash(prev: str, at: str, text: str) -> str:
    return sha256_bytes(f"{prev}\n{at}\n{text}".encode())[:32]


def read_prompts(root: Path) -> tuple[list[dict], bool]:
    """The record's lines and whether its hash chain holds. Lines from before 0.4.17 (no hash) are kept out of
    approvals: they can't be tracked as used."""
    p = prompts_path(root)
    entries, ok, prev = [], True, None
    for ln in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        try:
            e = json.loads(ln)
        except ValueError:
            ok = False
            continue
        if not isinstance(e, dict):
            ok = False
            continue
        if "h" in e:
            if (prev is not None and e.get("p") != prev) or e["h"] != _entry_hash(str(e.get("p", "")), str(e.get("at")),
                                                                                str(e.get("text", ""))):
                ok = False
            prev = e["h"]
        elif prev is not None:  # an unhashed line after the chain started was added by hand
            ok = False
        entries.append(e)
    return entries, ok


def trust_marker() -> Path:
    """The folders with a trust question waiting, one per line. The launcher looks only at whether this file is
    there before it starts Python for a message in a folder with no .cupid/ (hooks get CLAUDE_PLUGIN_DATA, which is
    this same folder)."""
    return base_data_dir() / "trust-asked"


def _mark_trust(root: Path, on: bool) -> None:
    m = trust_marker()
    try:
        rows = [x for x in (m.read_text(encoding="utf-8").splitlines() if m.exists() else []) if x and x != str(root)]
        rows += [str(root)] if on else []
        if rows:
            write_text_atomic(m, "\n".join(rows) + "\n")
        elif m.exists():
            m.unlink()
    except OSError:
        pass


def _trust_asked(root: Path) -> bool:
    """A trust question waits for this folder (0.9.0): keep the user's messages from now on, though it has no
    .cupid/ yet, so their yes can be checked like any other."""
    try:
        asks = read_json(asks_path(root), {}) or {}
    except Exception:
        return False
    cutoff = time.time() - PROMPT_HOURS * 3600
    return any(str(x.get("action", "")).startswith("state trust add") and _ts(x.get("at")) >= cutoff
               for x in asks.get("asks", []))


def hook_user_prompt(event: dict, root: Path) -> int:
    """UserPromptSubmit: keep the user's message, so an approval can be checked against what they said."""
    text = str(event.get("prompt") or "")
    if not text.strip() or not (cupid_dir(root).is_dir() or _trust_asked(root)):
        return 0
    p = prompts_path(root)
    try:
        with locked(p):
            entries, ok = read_prompts(root)
            if not ok:  # changed outside Cupid: start over, so the user's next yes counts and nothing old does
                log_line("hooks.log", "the record of the user's messages was changed outside Cupid; started a new one")
                entries = []
            hashed = [e for e in entries if "h" in e]
            prev = hashed[-1]["h"] if hashed else ""
            at, t = now(), _norm(text)[:4000]
            entries.append({"at": at, "text": t, "p": prev, "h": _entry_hash(prev, at, t)})
            head = entries[-1]["h"]
            write_text_atomic(p, "\n".join(json.dumps(e) for e in entries[-PROMPT_KEEP:]) + "\n")
        rd = active_run(root)
        if rd:
            seal(rd, lambda s: s.update({"prompts_seen": True, "prompts_head": head}))
    except (OSError, LockTimeout) as e:
        log_line("hooks.log", f"user prompt not recorded: {e}")
    return 0


def approval_action(a) -> str | None:
    """The question a command asks the user, or None when it needs no yes."""
    cmd, sub = a.cmd, getattr(a, "sub", None) or getattr(a, "what", None) or getattr(a, "action", None)
    if cmd == "state" and sub == "handover" and getattr(a, "skip", False):
        return "state handover --skip"
    if cmd == "state" and sub == "merge":
        # 0.9.0 (the real win-picker run: Lead ran next and merge in one command and merged past "only on their
        # yes"): with flags, the merge is a question and the user's later yes. The flags are part of the question,
        # so a flag that appears or changes after the yes needs a new one. No flags: no question.
        try:
            rd = active_run(project_root())
            flags = run_flags(rd) if rd else []
            untried = core_untried(rd) if rd else ""
        except Exception:
            flags, untried = [], ""
        try:
            covered = merge_covered(rd) if rd else True
            blocks = user_blocks(rd) if rd else []
        except Exception:
            covered, blocks = True, []
        parts = ([f"{untried} untried, the user tries it"] if untried else []) + \
            ([f"flags {_fp(flags)[:8]}"] if flags else []) + \
            ([f"although {' and '.join(blocks)} failed"] if blocks else []) + \
            ([] if covered or flags or untried or blocks else ["not in the plan's yes"])
        return f"state merge ({', '.join(parts)})" if parts else None
    if cmd == "state" and sub == "trust" and getattr(a, "slug", None) == "add" and a.text:
        # 0.9.0: trusting a folder is a question and the user's later yes, like every other approval
        return "state trust add " + str(Path(a.text[0]).expanduser().resolve()).replace("\\", "/")
    if cmd == "lock" and sub == "spec" and not getattr(a, "verify", False):
        return "lock spec"
    if cmd == "lock" and sub == "checks" and getattr(a, "force", False):
        try:  # 0.7.2: right after the user froze a revised spec, their yes covers re-locking its checks
            rd = active_run(project_root())
            if rd and relock_covered(rd) and not (getattr(a, "approved", None) or "").strip():
                return None
        except Exception:
            pass
        return "lock checks --force"
    if cmd == "lock" and sub == "skill" and getattr(a, "adopt", None) and a.path:
        return "lock skill --adopt " + a.path.strip()
    if cmd == "lock" and sub == "skill" and getattr(a, "remove", False) and a.path:
        return "lock skill --remove " + a.path.strip()  # 0.9.1
    if cmd == "lock" and sub == "skill" and a.path and (getattr(a, "approved", None) or "").strip() \
            and not getattr(a, "fetch", False):
        return "lock skill " + a.path.strip().replace("\\", "/")  # 0.9.1: a changed skill registered again
    if cmd == "lock" and sub == "touch" and a.path:
        return "lock touch " + a.path.strip().replace("\\", "/")
    if cmd == "verdict" and sub == "run" and getattr(a, "extra_try", False):
        return f"verdict run {a.file} --extra-try"
    if cmd == "verdict" and sub == "run" and getattr(a, "screen", False):
        return "verdict run RUN --screen"  # 0.8.1: Test takes over the user's screen for a minute
    if cmd == "state" and sub == "init" and a.resume:
        return f"state init --resume {a.resume}"
    if cmd == "state" and sub == "settings" and a.slug == "set" and len(a.text) == 2 and a.text[0] == "home" \
            and not getattr(a, "project", False):
        return "state settings set home " + a.text[1].replace("\\", "/")
    if cmd == "state" and sub == "setup" and a.slug == "start":
        return "state setup start"
    if cmd == "state" and sub == "setup" and a.slug == "done" and a.text:
        try:
            rd = active_run(project_root())
            step = next((x for x in setup_status(rd)["steps"] if str(x["n"]) == a.text[0]), None) if rd else None
        except Exception:
            step = None
        if step and step["who"] == "you":
            return f"state setup done {a.text[0]}"
    if cmd == "state" and sub == "skip" and a.slug:
        return f"state skip {a.slug}"
    if cmd == "state" and sub == "rollback":
        name = rollback_name(project_root(), a)
        return f"state rollback {name}" if name else None  # no run at all: the command itself refuses
    if cmd == "state" and sub == "doctor" and a.slug == "install" and a.text:
        return f"state doctor install {a.text[0]}"
    return None


def _ts(at) -> float:
    try:
        return _dt.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _run_name(root: Path) -> str:
    rd = active_run(root)
    return rd.name if rd else ""


def record_ask(root: Path, action: str) -> bool:
    """Remember that this question is being put to the user now. A question already waiting keeps its time, so
    running the command again without a yes doesn't push the user's answer to before the question."""
    p, run, cutoff = asks_path(root), _run_name(root), time.time() - PROMPT_HOURS * 3600
    new = [False]

    def ch(d):
        asks = [x for x in d.get("asks", []) if _ts(x.get("at")) >= cutoff]
        if not any(x.get("action") == action and x.get("run") == run for x in asks):
            # "after": the user's newest message when the question is put; only messages after it can answer.
            # Order in the record, not clock time, which is only to the second.
            hashed = [e for e in read_prompts(root)[0] if "h" in e]
            asks.append({"action": action, "run": run, "at": now(), "after": hashed[-1]["h"] if hashed else ""})
            new[0] = True
        d["asks"] = asks
    try:
        update_json(p, ch)
    except (OSError, LockTimeout) as e:
        log_line("hooks.log", f"question not recorded: {e}")
    if action.startswith("state trust add"):
        _mark_trust(root, True)
    return new[0]


def drop_ask(root: Path, action: str) -> None:
    run = _run_name(root)
    try:
        update_json(asks_path(root), lambda d: d.__setitem__(
            "asks", [x for x in d.get("asks", []) if not (x.get("action") == action and x.get("run") == run)]))
    except (OSError, LockTimeout):
        pass


def approval_problem(root: Path, words: str, action: str | None = None) -> tuple[str | None, str | None]:
    """(problem, answer hash). Problem None and a hash: the words are part of a message the user sent after this
    question was recorded, the message as a whole reads as a yes, and it hasn't answered anything yet; the caller
    marks it used once the command succeeds. With no record at all (the hook never ran here: an older Claude Code,
    a terminal) it can't check, so it allows and logs that, unless this run was already seeing the user's messages:
    then a missing record is refused."""
    want = _norm(words)
    entries, chain_ok = read_prompts(root)
    rd = active_run(root)
    sl = (read_json(seal_path(rd), {}) or {}) if rd else {}
    if not entries:
        if action and action.startswith("state trust add"):
            record_ask(root, action)  # from now on the hook keeps this folder's messages, so the next yes can count
            # 0.9.0: trust is never allowed unchecked. A bare shell (a setup before the plugin is loaded) keeps no
            # record of the user's messages, so trust waits for the first Claude Code session after the reload.
            return ("Cupid can't see the user's messages here yet, so it can't check their yes to trusting this "
                    "folder. The question is recorded: once Cupid.js is loaded (/reload-plugins or a restart), ask "
                    "the user in that session and run this again with their reply quoted exactly.", None)
        if sl.get("prompts_seen"):
            return ("the record of the user's messages for this run is missing, so this approval can't be checked; "
                    "ask the user again", None)
        log_line("hooks.log", f"approval not checked (no record of the user's messages yet): {words[:80]}")
        return None, None
    hashed = [e for e in entries if "h" in e]
    if not chain_ok or (sl.get("prompts_head") and hashed and sl["prompts_head"] != hashed[-1]["h"]):
        return ("the record of the user's messages was changed outside Cupid, so no approval in it counts. Ask the "
                "user again; their next message starts a new record.", None)
    if len(want) < 1:
        return "--approved needs the user's own words, quoted exactly", None
    if action is None:  # only a command that asks something takes --approved
        return None, None
    asks = read_json(asks_path(root), {}) or {}
    run, cutoff = _run_name(root), time.time() - PROMPT_HOURS * 3600
    ask = next((x for x in asks.get("asks", []) if x.get("action") == action and x.get("run") == run
                and _ts(x.get("at")) >= cutoff), None)
    if not ask:
        record_ask(root, action)
        return (f"Cupid hadn't asked the user about \"{action}\" yet, so earlier words can't answer it. The question is "
                "recorded now: ask the user in one line, then run this again with their reply quoted exactly.", None)
    used = set(asks.get("used", []))
    pat = re.compile(r"(?<!\w)" + re.escape(want) + r"(?!\w)")
    hs = [e["h"] for e in hashed]
    since = hashed[hs.index(ask["after"]) + 1:] if ask.get("after") in hs else hashed  # gone: the record is newer
    found = [e for e in since if pat.search(str(e.get("text", "")))]
    if not found:
        before = any(pat.search(str(e.get("text", ""))) for e in hashed)
        return ((f"\"{words[:80]}\" came before Cupid asked about \"{action}\". Ask the user in one line, then run "
                 "this again with their reply." if before else
                 f"\"{words[:80]}\" isn't in any message the user sent since Cupid asked about \"{action}\". Quote "
                 "their reply exactly, as whole words (or ask them first)."), None)
    # 0.7.2: one reply can answer every question that was put to the user together (no message of theirs between
    # them, so they saw them all at once); never the same question twice, nor a question asked after it.
    spent = asks.get("spent", [])
    fresh = [e for e in found if e["h"] not in used and not any(
        x.get("h") == e["h"] and (x.get("action") == action or x.get("after") != ask.get("after")) for x in spent)]
    if not fresh:
        return (f"that reply already answered an earlier question; each yes counts once. Ask the user about "
                f"\"{action}\" in one line.", None)
    e = fresh[-1]
    why = answer_problem(str(e.get("text", "")), action)
    if why:
        return (f"the user's message \"{str(e.get('text', ''))[:80]}\" doesn't read as a yes to \"{action}\" ({why}). "
                "Ask them for a plain yes or no.", None)
    return None, e["h"]


def use_answer(root: Path, action: str, h: str) -> None:
    """The command went through: the answer is spent and the question closed."""
    run = _run_name(root)

    def ch(d):
        ask = next((x for x in d.get("asks", []) if x.get("action") == action and x.get("run") == run), {})
        d["spent"] = (d.get("spent", []) + [{"h": h, "action": action, "after": ask.get("after", "")}])[-PROMPT_KEEP * 2:]
        d["asks"] = [x for x in d.get("asks", []) if not (x.get("action") == action and x.get("run") == run)]
    try:
        update_json(asks_path(root), ch)
    except (OSError, LockTimeout) as e:
        log_line("hooks.log", f"approval not marked used: {e}")
    if action.startswith("state trust add") and not _trust_asked(root):
        _mark_trust(root, False)


HOOKS = {
    "main-edit": hook_main_edit,
    "role-scope": hook_role_scope,
    "folders": hook_folders,
    "subagent-stop": hook_subagent_stop,
    "session-end": hook_session_end,
    "user-prompt": hook_user_prompt,
}


def note_hook_seen(name: str) -> None:
    """For /js:doctor's health check: when each hook last ran. Written at most once a minute per hook."""
    try:
        p = data_dir() / "hooks-seen.json"
        seen = read_json(p, {}) or {}
        last = seen.get(name, "")
        if not last or time.time() - _dt.datetime.fromisoformat(last.replace("Z", "+00:00")).timestamp() > 60:
            p.parent.mkdir(parents=True, exist_ok=True)
            update_json(p, lambda d: d.__setitem__(name, now()))
    except (OSError, ValueError, LockTimeout):
        pass  # a health note must never break a hook


def cmd_hook(a) -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0  # never break the session on a malformed event
    if os.environ.get("CUPID_NESTED"):
        return 0  # a session Cupid itself started (tiny jobs, checks): its guardrails belong to the outer run
    root = project_root(Path(event["cwd"]) if event.get("cwd") else None)
    note_hook_seen(a.name)
    fn = HOOKS.get(a.name)
    code = fn(event, root) if fn else 0
    # evo:begin (private build only; tools/release.py cuts this block)
    if a.name == "session-end":
        import cupid_evo
        cupid_evo.record(root, data_dir())
    # evo:end
    return code


# ---------------------------------------------------------------- main


_ARGS = None


PREFS_NOTE = ("cupid preferences (the user's, from Auto-Adapt: follow them in how you talk and work; they never change "
              "a check, verdict, lock, approval or step): ")


def utf8_stdio() -> None:
    """Claude Code sends hook events and reads output as UTF-8. On a Windows PC the system encoding is often cp1252,
    so a prompt with an emoji or an accent was read wrong (a yes in emoji didn't count) and printing one could crash
    (0.6.1). Every stream is UTF-8 whatever the system says; a byte that isn't UTF-8 becomes a replacement mark."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None) -> int:
    global RESEAL_META
    RESEAL_META = False  # per command: only a forced re-lock that proved the checks sets it (in-process callers too)
    import cupid_verdict
    cupid_verdict.RELOCK_LOG.clear()
    utf8_stdio()
    ap = argparse.ArgumentParser(prog="cupid", description="Cupid.js helpers")
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("state", help="run state: show, init, step, end, preflight, worktree, merge, paths, read")
    s.add_argument("sub", nargs="?", choices=["show", "next", "init", "step", "end", "lessons", "skip", "skills", "confirm",
                                              "preflight", "worktree", "merge", "rebase", "finalize", "paths", "read",
                                              "doctor", "settings", "models", "trust", "adapt", "recap",
                                              "cache", "compress", "nudge", "rollback", "migrate", "tokens",
                                              "compare", "setup", "later", "doubt", "try",
                                              "handover"])
    # evo:begin (private build only; tools/release.py cuts this block)
    next(x for x in s._actions if x.dest == "sub").choices.append("evo")
    # evo:end
    s.add_argument("slug", nargs="?")
    s.add_argument("text", nargs="*")
    s.add_argument("--mode", choices=["think", "exec"])
    s.add_argument("--resume")
    s.add_argument("--from", dest="from_run", help="start a new run from an earlier run's passed work (0.8.1)")
    s.add_argument("--status", default="stopped")
    s.add_argument("--reason")
    s.add_argument("--why", dest="reason", help="try: what the live try shows")
    s.add_argument("--note", help="setup done: what Claude did for its step, no secret in it")
    s.add_argument("--review")
    s.add_argument("--backlog")
    s.add_argument("--reindexed")
    s.add_argument("--skip", action="store_true")
    s.add_argument("--root")
    s.add_argument("--approved")
    s.add_argument("--project", action="store_true")
    s.add_argument("--json", action="store_true")
    s.add_argument("--seen", action="store_true")
    s.add_argument("--new", action="store_true", help="init: start a new run; an unfinished active run is kept as abandoned")
    s.add_argument("--force", action="store_true", help="init --new: also over a run touched in the last minutes")
    s.add_argument("--role")
    s.add_argument("--for", dest="receiver", choices=["work", "test", "lead"])
    s.set_defaults(fn=cmd_state)

    lk = sp.add_parser("lock", help="freeze the spec or lock the acceptance checks")
    lk.add_argument("what", choices=["spec", "checks", "verify", "skill", "touch"])
    lk.add_argument("--approved")
    lk.add_argument("path", nargs="?")
    lk.add_argument("--domain")
    lk.add_argument("--roles")
    lk.add_argument("--verify", action="store_true")
    lk.add_argument("--force", action="store_true")
    lk.add_argument("--fetch", action="store_true", help="skill: copy a source into quarantine and list it")
    lk.add_argument("--adopt", help="skill: on the user's yes, move it from quarantine with this adapter file")
    lk.add_argument("--name", help="skill: the name to quarantine it under")
    lk.add_argument("--remove", action="store_true", help="skill: on the user's yes, take an installed skill out")
    lk.set_defaults(fn=cmd_lock)

    vd = sp.add_parser("verdict", help="check a verdict file is valid and current")
    vd.add_argument("action", choices=["check", "run", "reuse", "fix"])
    vd.add_argument("file", nargs="?")
    vd.add_argument("--extra-try", action="store_true")
    vd.add_argument("--screen", action="store_true", help="run the checks that need the user's screen (their yes)")
    vd.add_argument("--approved")
    vd.set_defaults(fn=cmd_verdict)

    td = sp.add_parser("tidy", help="flag stray files, duplicates and empty folders")
    td.add_argument("--apply", action="store_true", help="move stray Cupid files to Cupid's trash")
    td.add_argument("--older-than", type=float, metavar="DAYS",
                    help="also list finished runs older than DAYS (moved to the trash with --apply); off by default")
    td.set_defaults(fn=cmd_tidy)

    lc = sp.add_parser("local", help="run a tiny job on the local model, falling back to Haiku")
    lc.add_argument("job")
    lc.add_argument("--in", dest="input", required=True)
    lc.add_argument("--out", dest="output")
    lc.set_defaults(fn=cmd_local)

    hk = sp.add_parser("hook", help=argparse.SUPPRESS)
    hk.add_argument("name")
    hk.set_defaults(fn=cmd_hook)

    argv = list(sys.argv[1:] if argv is None else argv)
    TRY_CMD.clear()
    if argv[:2] == ["state", "try"] and "--" in argv:  # Python 3.10's argparse refuses `--` after optional positionals
        i = argv.index("--")
        TRY_CMD.extend(argv[i + 1:])
        argv = argv[:i]
    a = ap.parse_args(argv)
    global CURRENT_CMD
    CURRENT_CMD = "cupid " + " ".join(shlex.quote(x) for x in (sys.argv[1:] if argv is None else argv))
    global _ARGS
    _ARGS = a
    if a.cmd == "state" and a.sub == "step":
        a.text = [x for x in [a.slug, *a.text] if x]
    if not (a.cmd == "state" and a.sub in ("doctor", "settings", "paths", "trust", "models")) and a.cmd != "hook":
        why = data_folder_problem(project_root())
        if why:
            die(why, 2)
    action, answer, asked = approval_action(a), None, False
    if (getattr(a, "approved", None) or "").strip():
        why, answer = approval_problem(project_root(), a.approved, action)
        if why:
            die(why, 2)
    elif action:  # a command that needs a yes, run without one: this is the moment the question is put
        record_ask(project_root(), action)
        asked = True
    try:
        code = a.fn(a)
    except (Unreadable, LockTimeout) as e:
        die(str(e))
    except SystemExit as e:
        if asked and action == "lock spec" and e.code not in (0, None, 2):
            drop_ask(project_root(), action)  # 0.9.0: a spec that isn't ready asks nothing; Brain fixes it first
            raise
        if asked and e.code not in (0, None):
            print(f'cupid: Cupid recorded the question "{action}". Ask the user in one line; when they answer, run '
                  'this again with --approved "<their reply, exactly>". Only a reply sent after now counts.',
                  file=sys.stderr)
        raise
    if answer and code == 0:
        use_answer(project_root(), action, answer)
    elif asked and code == 0 and not action.startswith("state doctor install"):
        drop_ask(project_root(), action)  # it went through without a yes (nothing needed one): no open question
    if a.cmd == "verdict" and a.action == "check" and not a.file:  # Lead's check (Test names a file): the step after
        _print_next(counted=True)                                  # it, so Lead spends no turn on `cupid state next`
    elif code == 0 and _leads_next(a):
        _print_next()
    return code


# Lead's helpers print the next step themselves, so Lead needs no extra `cupid state next` turn after each one.
# Every Lead turn re-reads its whole context, so a turn saved is the biggest saving there is.
LEAD_NEXT = {("lock", "verify"), ("verdict", "reuse"), ("state", "init"), ("state", "worktree"), ("state", "preflight"), ("state", "step"),
             ("state", "finalize"), ("state", "merge"), ("state", "rebase"), ("state", "skip"),
             ("state", "trust"), ("lock", "spec"), ("lock", "touch"), ("state", "setup")}


def _leads_next(a) -> bool:
    return (a.cmd, getattr(a, "sub", None) or getattr(a, "what", None) or getattr(a, "action", None)) in LEAD_NEXT


def _print_next(counted: bool = False) -> None:
    try:
        root = project_root()
        rd = active_run(root)
        nxt, paths = next_action(root, rd)
        if counted and rd:
            step = counted_step(rd, nxt)
            nxt = step.get("next", nxt) + (f" ({step['repeat']})" if step.get("repeat") else "")
            paths = step.get("paths", paths)
            nxt += f" [paths for the role: {', '.join(paths)}]" if paths else ""
        elif rd:
            nxt = d5_guard(rd, nxt)
        print(f"cupid next: {nxt}", file=sys.stderr)
    except Exception:  # a hint must never turn a finished command into a failure
        pass


if __name__ == "__main__":
    sys.exit(main())
