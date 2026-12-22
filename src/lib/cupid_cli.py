"""Cupid.js helper: `cupid lock`, `cupid verdict check`, `cupid state`, `cupid tidy`, `cupid local`.

Standard library only, so it runs anywhere Claude Code runs Python. The hooks in
src/hooks/hooks.json also call into this file through `cupid hook <name>`.

Exit codes: 0 ok, 1 check failed, 2 blocked (hooks only) or bad usage.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
import urllib.error
import urllib.request
from pathlib import Path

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
# Names only Cupid ever writes; tidy moves these to the trash when found outside Cupid's folders.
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


def read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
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


def write_json(p: Path, obj) -> None:
    write_text_atomic(p, json.dumps(obj, indent=2) + "\n")


class LockTimeout(Exception):
    pass


LOCK_WAIT, LOCK_STALE, LOCK_STALE_ALIVE = 10.0, 30.0, 300.0  # seconds; a lock only covers one read-modify-write


def _holder_alive(lock: Path) -> bool:
    """POSIX only: is the process that took the lock still running? On Windows os.kill would end the process, so
    there the age alone decides."""
    if os.name == "nt":
        return False
    try:
        pid = int(json.loads(lock.read_text(encoding="utf-8")).get("pid"))
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, TypeError, AttributeError):
        return False


@contextmanager
def locked(p: Path):
    """Exclusive lock for one read-modify-write of `p` (short-lived).
    Parallel hooks (a swarm of diggers stopping at once) otherwise overwrite each other's updates. A lock older than
    LOCK_STALE whose process is gone (POSIX) died mid-update and is cleared; a live holder keeps it up to
    LOCK_STALE_ALIVE. Windows has no safe process probe, so there the age alone decides."""
    lock = p.with_name(p.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
                if age > LOCK_STALE_ALIVE or (age > LOCK_STALE and not _holder_alive(lock)):
                    lock.unlink(missing_ok=True)  # its process died mid-update (a slow live one keeps it longer)
                    continue
            except OSError:
                continue
            if time.monotonic() > deadline:
                raise LockTimeout(f"{lock} is held by another process")
            time.sleep(0.02)
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "at": now()}).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


def update_json(p: Path, change, default=None):
    """Locked read-modify-write: `change(data)` mutates the loaded object, which is then written atomically."""
    with locked(p):
        data = read_json(p, default if default is not None else {})
        if data is None:
            data = default if default is not None else {}
        change(data)
        write_json(p, data)
        return data


def out(obj) -> None:
    print(json.dumps(obj, indent=2))


def log_step(rd: Path, step: str) -> None:
    """One line in the run's log, the place decisions with the user's words live."""
    meta = run_meta(rd)
    meta.setdefault("log", []).append({"at": now(), "step": step})
    save_meta(rd, meta)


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


def run_cmd(cmd: str, cwd: Path, rd: Path, timeout: float, out_file: Path) -> dict:
    """Run one command for evidence. Raw output goes to out_file untouched; the record keeps exit, hash and tail."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    # PYTHONDONTWRITEBYTECODE: a .pyc left by an earlier run can shadow a same-size edit made in the same second.
    env = {**check_env(), "CUPID_RUN_DIR": str(rd), "CUPID_ACCEPT_DIR": str(rd / "accept"), "CUPID_NESTED": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    start = _dt.datetime.now()
    bash = check_shell()
    try:
        if bash:  # Windows: run checks in Git Bash, the shell Test writes them for (cmd.exe reads them differently)
            r = subprocess.run([bash, "-c", cmd], cwd=str(cwd), env=env, capture_output=True, timeout=timeout)
        else:
            r = subprocess.run(cmd, shell=True, cwd=str(cwd), env=env, capture_output=True, timeout=timeout)
        raw, code = r.stdout + (b"\n--- stderr ---\n" + r.stderr if r.stderr else b""), r.returncode
    except subprocess.TimeoutExpired as e:
        raw, code = (e.stdout or b"") + b"\n--- timed out ---\n", "timeout"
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


def run_meta(rd: Path) -> dict:
    meta = read_json(rd / "run.json", {}) or {}
    if int(meta.get("schema_version", 0) or 0) > SCHEMA_VERSION:
        die(f"{rd.name} was made by a newer Cupid.js (run.json schema {meta['schema_version']}, this helper knows "
            f"{SCHEMA_VERSION}); update the plugin before you go on")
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
    return {"run": rd.name, "handoff_format": meta.get("handoff_format", "auto"), "roles": roles,
            "lead_stages": stages, "total": sum(v["total"] for v in roles.values())}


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
    empty = brief_problems(rd)
    if empty and not (rd / "spec.md").exists():
        return brief_fix(rd, empty) + alerts, r("brief.md")
    if meta.get("mode") == "think":
        if not (rd / "spec.md").exists():
            return (f"keep thinking with the user; pass each point to the same Brain (SendMessage; if none is running, "
                    f"start Brain ({role_pick(root, 'brain')})); Brain appends to "
                    "notes.md. If a plan is wanted, ask Brain for spec.md, tasks.md, touch.txt, skills.txt, deps.txt"
                    + alerts, r("brief.md", "notes.md"))
        if not (rd / "spec.lock").exists():
            return ("show the user the criteria, touch list and new dependencies, then ask: save for later, or execute "
                    f"now? Either way, with their words: {LOCK_SPEC}" + alerts, r("spec.md", "tasks.md", "touch.txt", "deps.txt"))
        return ("the spec is frozen: save (cupid state end --status saved) or, on the user's yes to execute, "
                "continue in /js:exec with this run" + alerts, r("spec.md"))
    if not (rd / "spec.lock").exists():
        return (f"freeze the spec: start Brain ({role_pick(root, 'brain', micro=True)}); it writes the spec (a 3-line micro-spec needs one yes from "
                f"the user), then {LOCK_SPEC} with that yes" + alerts, r("spec.md", "touch.txt"))
    if meta.get("merged") and not meta.get("finalized"):
        sizes = task_sizes(rd)
        if sizes and all(v == "tiny" for v in sizes.values()):  # a review would cost more than the change
            return ("finalize: every task was tiny, so skip the architecture review: cupid state finalize --skip"
                    + alerts, [])
        return FINALIZE_STEPS + alerts, r(f"verdict/")
    if meta.get("merged"):
        return ("write summary.md (run verdict quoted, manual criteria, decisions, degraded guarantees, tokens), tell "
                "the user, then cupid state end --status passed and cupid tidy" + alerts, r("summary.md", "arch-review.md"))
    wt = rd / "wt"
    if not wt.exists():
        return ("cupid state preflight && cupid state worktree (one Bash call; if preflight flags something, fix it "
                "first: D12 pauses)" + alerts, [])
    gap = spec_gap_open(rd)
    if gap is not None:
        return ("Test's spec check found a SPEC_GAP (verdict/spec-check.json): " + (gap or "see the file") + ". "
                f"Brain ({role_pick(root, 'brain', micro=meta.get('mode') == 'exec')}) revises the spec, you show the user what changed and get a yes, "
                f"then {LOCK_SPEC}, then a fresh Test ({role_pick(root, 'test', size=run_size(rd))})" + alerts, r("verdict/spec-check.json", "spec.md"))
    if not (rd / "accept.lock").exists():
        return (f"start a Test ({role_pick(root, 'test', size=run_size(rd))}): pass 1 (spec check), then pass 2 (write accept/checks.json and run cupid lock checks; "
                "it proves the checks red-first)" + alerts, r("spec.md", "tasks.md", "accept/"))
    lv = latest_verdicts(rd)
    dirty = _git(["status", "--porcelain"], cwd=wt, check=False)
    if dirty:  # Work stopped mid-edit: never reset on its own
        files = ", ".join(ln.split(maxsplit=1)[-1] for ln in dirty.splitlines()[:5])  # _git strips the first line
        return ("Work left uncommitted edits in the worktree (" + files + "). If that Work still answers, ask it to "
                f"finish and commit. If it's gone, start a fresh Work ({role_pick(root, 'work', size=run_size(rd))}) with the same task packet plus: partial edits "
                "in those files, keep or redo them. Nothing is reset automatically" + alerts, r("ledger.md"))
    head = _git(["rev-parse", "HEAD"], cwd=wt, check=False)
    judged = {(read_json(rd / "evidence" / f"{t}-{run_try(rd, t)}.json", {}) or {}).get("head")
              for t in list(task_ids(rd)) + [RUN_TASK] if run_try(rd, t)}
    work_since = head != meta.get("base") and head not in judged  # a commit nobody has judged yet
    for task in task_ids(rd) or ["T1"]:
        v = read_json(lv[task], {}) if task in lv else None
        if v and v.get("verdict") == "PASS":
            continue
        fails = counted_fails(rd, task)
        if work_since:
            return (f"start a fresh Test ({role_pick(root, 'test', size=run_size(rd))}): cupid verdict run {task}, then "
                    f"verdict/{task}-<try>.json citing that "
                    "evidence" + alerts, r("tasks.md", "accept/checks.json"))
        if v and v.get("verdict") in ("SPEC_GAP", "BLOCKED"):
            return (f"{task} is {v['verdict']}: Brain ({role_pick(root, 'brain', micro=meta.get('mode') == 'exec')}) revises the spec (SPEC_GAP) or you decide (BLOCKED); "
                    "changes to what gets built need the user's yes" + alerts, r(f"verdict/{lv[task].name}"))
        se = task_side_effects(rd).get(task)
        if se and fails:
            ans = side_effect_answer(meta, task, fails)
            if ans is None:
                return (f"{task} has side effects ({se[:80]}): before try {fails + 1}, ask the user what actually happened "
                        f"in try {fails}, then cupid state step \"side effects {task} try {fails}: done|not-done|unknown\""
                        + alerts, r(f"verdict/{lv[task].name}"))
            if ans == "unknown":
                return (f"{task}'s side effects in try {fails} are unknown: stop and give the user options; a retry "
                        "could repeat a deploy, migration or message" + alerts, r(f"verdict/{lv[task].name}"))
        if fails >= 3 + int(meta.get("extra_tries", {}).get(task, 0)):
            return (f"{task} failed {fails} tries (D5): stop and give the user options (more tries, change the spec, "
                    "stop the run)" + alerts, r(f"verdict/{lv[task].name}"))
        evidence = f"evidence/{task}-{run_try(rd, task)}.json" if fails else "none"
        import cupid_cache
        cut = ""
        if fails and cupid_cache.compress_on(root):  # opt-in (9.5): Work reads the cut view; evidence stays raw
            cut = (f"first run cupid state compress {evidence} --for work, then put the view it prints in the "
                   "packet as \"cut view\" (the full output path is on its last line); ")
        nudge = cupid_cache.nudge_due(root, rd)
        offer = (f" Then, once this run: {nudge}. Offer the compressor in one line (Work gets a cut view of "
                 "failing output, the full copy stays in cache/). On yes: cupid state settings set compress on. "
                 "Either way: cupid state nudge done") if nudge else ""
        n = run_try(rd, task) + 1  # the same number `cupid verdict run` will give this try's evidence
        since = head if head in judged else (last_judged_head(rd, wt, head) or meta.get("base", "HEAD"))
        skills = ", ".join(f"skills/{s}" for s in run_skills(rd) if s not in overrides(meta)) or "none"
        side = task_side_effects(rd).get(task) or "none"
        return (f"{cut}send Work ({role_pick(root, 'work', size=run_size(rd))}) the task packet: Task {task} try {n}; re-read spec.md "
                f"and ledger.md; FAIL evidence: {evidence}; skills to read: {skills}; side effects: {side[:80]}; "
                f"commit with: {commit_command(wt, task, n)}; {report_format(meta)}files changed for the report: "
                f'cd "{wt.as_posix()}" && git diff --name-only {since[:12]} HEAD' + offer + alerts,
                r("spec.md", "ledger.md", "tasks.md"))
    if RUN_TASK not in lv or (read_json(lv[RUN_TASK], {}) or {}).get("verdict") != "PASS":
        if RUN_TASK in lv and (read_json(lv[RUN_TASK], {}) or {}).get("verdict") == "FAIL" and not work_since:
            return ("the run verdict failed: give the user the failing criteria and options (a new task for Work, "
                    "or stop)" + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
        if RUN_TASK not in lv and reuse_candidate(root, rd):  # nothing can have changed since Test passed it
            return ("every task passed and the final tree is the one Test already passed, under the same checks: "
                    f"cupid verdict reuse && cupid verdict check (if reuse refuses, start a fresh Test ({role_pick(root, 'test', size=run_size(rd))}) for the run "
                    "verdict: cupid verdict run RUN)" + alerts, [])
        return (f"every task passed: start a fresh Test ({role_pick(root, 'test', size=run_size(rd))}) for the run verdict: cupid verdict run RUN, then "
                "verdict/RUN-<try>.json covering every criterion" + alerts, r("accept/checks.json"))
    problems = merge_problems(root, rd, meta)
    if problems:
        return f"merge is waiting: {problems[0]}" + alerts, r(f"verdict/{lv[RUN_TASK].name}")
    flags = run_flags(rd)
    if flags:
        return ("before the merge, tell the user these flags and merge only on their yes: " + "; ".join(flags[:4])
                + ". Then cupid state merge" + alerts, r(f"verdict/{lv[RUN_TASK].name}"))
    return "cupid state merge" + alerts, r(f"verdict/{lv[RUN_TASK].name}")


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


def run_skills(rd: Path) -> list[str]:
    f = rd / "skills.txt"
    return [s.strip() for s in f.read_text(encoding="utf-8").splitlines() if s.strip()] if f.exists() else []


def registry() -> dict:
    return read_json(data_dir() / "skills" / "registry.json", {}) or {}


def skill_hash(d: Path) -> str:
    """One hash over every file of a skill folder (path and content), so any change shows."""
    parts = [f"{p.relative_to(d).as_posix()}:{sha256_file(p)}" for p in sorted(d.rglob("*")) if p.is_file()]
    return sha256_bytes("\n".join(parts).encode())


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
        while len(json.dumps(res).encode("utf-8")) > NEXT_CAP and res["paths"]:
            res["paths"].pop()
        out(res)
        return 0
    if sub == "tokens":  # the active run, or a named one: cupid state tokens [run]
        st = read_json(state_file(root), {}) or {}
        name = a.slug or st.get("active") or st.get("last")
        if not name or not re.fullmatch(r"[\w.-]+", name) or not (cupid_dir(root) / "runs" / name).is_dir():
            die("no run to report on: cupid state tokens <run>")
        out(token_report(cupid_dir(root) / "runs" / name))
        return 0
    if sub == "rollback":  # after the run ended: takes the run name, defaults to the last one
        return state_rollback(root, a)
    if sub == "migrate":
        return state_migrate(root)
    if sub == "confirm":  # works with or without a run: diggers can serve /js:read and /js:think too
        return state_confirm(root, a)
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
        meta["step"] = " ".join(a.text)
        meta.setdefault("log", []).append({"at": now(), "step": meta["step"]})
        save_meta(rd, meta)
    elif sub == "end":
        meta.update(status=a.status, ended=now())
        save_meta(rd, meta)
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
    """For sessions nobody can answer (claude -p): the exact command the user runs themselves."""
    helper = (Path(__file__).resolve().parent.parent / "bin" / "cupid").as_posix()
    return (f'If nobody can answer here (claude -p), stop and tell the user to run this once in a terminal '
            f'(Git Bash on Windows): "{helper}" state trust add "{root.as_posix()}" --approved "I trust this folder"')


def state_init(root: Path, a) -> int:
    import cupid_doctor
    if not cupid_doctor.is_trusted(root):
        die(f"{root} isn't a trusted folder yet, so Cupid.js won't start a run here. Ask the user once; on their "
            f'yes: cupid state trust add "{root}" --approved "<their words>". ' + trust_hint(root), 3)
    cd = ensure_cupid_dir(root)
    runs = cd / "runs"
    runs.mkdir(exist_ok=True)
    cur = active_run(root)
    if cur and getattr(a, "new", False) and not a.resume and idle_hours(cur) * 60 < NEW_GUARD_MINUTES \
            and not getattr(a, "force", False):
        die(f"run {cur.name} changed {idle_hours(cur) * 60:.0f} minutes ago, so it may still be running in another "
            "window. Ask the user. If it's theirs and stopped: cupid state init <slug> --mode exec --new --force", 4)
    if cur and getattr(a, "new", False) and not a.resume:  # a new request: the old run is kept, marked abandoned
        m = run_meta(cur)
        m.update(status="abandoned", ended=now(), reason="a new /js:exec request replaced it")
        save_meta(cur, m)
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
        if a.approved:
            meta.setdefault("log", []).append({"at": now(), "step": f"resumed on the user's word: {a.approved}"})
        meta.update(mode=a.mode or "exec", status="active", resumed=now())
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
                "schema_version": SCHEMA_VERSION,
                "handoff_format": cupid_doctor.merged(root)[0].get("handoff_format") or "auto"}
    save_meta(rd, meta)
    write_json(state_file(root), {"active": meta["id"]})
    if prompts_path(root).exists():  # the user's messages are being kept here: from now on a missing record is refused
        seal(rd, lambda s: s.__setitem__("prompts_seen", True))
    if cupid_doctor.unseen_recap(root):  # the user has moved on to a new run: an old recap would only be noise
        cupid_doctor.recap(root, seen=True)
    render_state_md(root)
    print(rd)
    return 0


def state_preflight(root: Path, rd: Path) -> int:
    checks = []

    def add(name, ok, detail="", fix=""):
        checks.append({"name": name, "ok": ok, "detail": detail, "fix": fix})

    v = verify_spec(rd)
    add("spec hash", v["ok"], v["detail"], "" if v["ok"] else f"re-freeze with {LOCK_SPEC} after Brain re-checks")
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
                      ("context-mode", "install context-mode (npm i -g context-mode, then its Claude Code setup), "
                                       "then re-run preflight")):
        found = find_tool(tool)
        if not found and tool in skipped:
            add(tool, True, f"skipped by the user: {skipped[tool].get('reason', '')}", "")
            continue
        add(tool, bool(found), found or "not on PATH or installed as a Claude Code plugin",
            "" if found else fix + f"; or, on the user's word, cupid state skip {tool} --reason \"...\"")
    if (root / ".codanna").is_dir():
        ignored = _git(["check-ignore", ".codanna"], cwd=root, check=False)
        add("codanna index ignored", bool(ignored), "", "" if ignored else "add .codanna/ to .gitignore")
    import cupid_doctor
    sb = cupid_doctor.sandbox_row(root)
    if sb["status"] != "ok":  # the user asked for the sandbox: a run without it would be weaker than they think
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

    def add(meta):
        meta.setdefault("overrides", []).append({"item": item, "reason": a.reason, "at": now()})
        meta.setdefault("log", []).append({"at": now(), "step": f"decision: skipped {item} on the user's word ({a.reason})"})
    update_json(rd / "run.json", add)
    render_state_md(root)
    out({"skipped": item, "degraded": degraded(run_meta(rd))})
    return 0


CONFIRM_MIN_QUOTE = 4  # characters; a 1-character quote is found almost anywhere


def state_confirm(root: Path, a) -> int:
    """Check digger findings mechanically: each `file:line | "quote" | ...` line is confirmed only if the quote is
    really in that file within 3 lines of the cited one. A weak root model gets a checked list instead of re-reading
    (the dig ability's "the root confirms every finding", made cheap)."""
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


def state_finalize(root: Path, rd: Path, a) -> int:
    """After the merge: keep the re-index and the architecture review as records, and prove no code changed.
    Proposals go to the backlog, never into the code."""
    meta = run_meta(rd)
    if not meta.get("merged"):
        die("finalize comes after the merge: nothing verified to review yet")
    if meta.get("finalized"):
        die("already finalized")
    landed = meta.get("landed_tree")
    now_tree = _git(["rev-parse", "HEAD^{tree}"], cwd=root, check=False)
    dirty = _git(["status", "--porcelain", "--untracked-files=no"], cwd=root, check=False)
    if landed and (now_tree != landed or dirty):
        die("the code changed since the merge, so this isn't report-only any more. Undo the edit; a proposal "
            "the user wants becomes a new run with its own checks")
    rec = {"at": now()}
    if a.skip:
        rec["skipped"] = True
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
            meta.update(worktree=str(wt), branch=br, base=base,
                        base_branch=meta.get("base_branch") or _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False))
            save_meta(rd, meta)
            print(f"repaired the run's worktree record (branch {br})", file=sys.stderr)
        print(wt)
        return 0
    branch = f"cupid/{meta['id']}"
    base = _git(["rev-parse", "HEAD"], cwd=root)
    base_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
    _git(["worktree", "add", "-b", branch, str(wt), base], cwd=root)
    meta.update(worktree=str(wt), branch=branch, base=base, base_branch=base_branch)
    save_meta(rd, meta)
    print(wt)
    return 0


# ---------------------------------------------------------------- the seal: helper state kept outside the repo
# The gate files live in the run folder, where any role with Bash could rewrite them. The helper keeps a second copy
# of their hashes in its own data folder, outside the project, and refuses when the two disagree. This detects a
# rewrite; it can't prevent one by a role that also finds and rewrites the data folder (spec section 7).


def seal_path(rd: Path) -> Path:
    return data_dir() / "seals" / (sha256_bytes(str(rd.resolve()).encode())[:16] + ".json")


def seal(rd: Path, change) -> None:
    def ch(s):
        s.setdefault("run", rd.name)
        s.setdefault("project", str(rd.resolve().parent.parent.parent))
        change(s)
    update_json(seal_path(rd), ch)


def seal_file(rd: Path, kind: str, p: Path) -> None:
    """Record the hash of a file only the helper writes: spec.lock, accept.lock, an evidence record."""
    h = sha256_file(p)
    if kind == "evidence":
        seal(rd, lambda s: s.setdefault("evidence", {}).__setitem__(p.name, h))
    else:
        seal(rd, lambda s: s.__setitem__(kind, h))


def seal_problems(rd: Path, meta: dict | None = None) -> list[str]:
    meta = run_meta(rd) if meta is None else meta
    if int(meta.get("schema_version", 0) or 0) < 1:
        return []  # a run from before 0.4.8 has no seal
    s = read_json(seal_path(rd), None)
    if not isinstance(s, dict):
        return ["the helper's own record of this run (outside the project) is missing, so its locks and evidence "
                "can't be trusted"] if (rd / "spec.lock").exists() else []
    problems = []
    for kind in ("spec.lock", "accept.lock"):
        if s.get(kind):
            p = rd / kind
            if not p.is_file():
                problems.append(f"{kind} was deleted outside the helper")
            elif sha256_file(p) != s[kind]:
                problems.append(f"{kind} was changed outside the helper")
    sealed_ev = s.get("evidence") or {}
    for name, h in sealed_ev.items():
        p = rd / "evidence" / name
        if not p.is_file():
            problems.append(f"evidence/{name} was deleted outside the helper")
        elif sha256_file(p) != h:
            problems.append(f"evidence/{name} was changed outside the helper")
    for p in (rd / "evidence").glob("*.json") if (rd / "evidence").is_dir() else []:
        if p.name not in sealed_ev:
            problems.append(f"evidence/{p.name} wasn't written by the helper")
    gone = [k for k in (s.get("locked") or {}) if (meta.get("locked") or {}).get(k) != "FAIL"]
    if gone:
        problems.append(f"FAIL locks removed from run.json outside the helper: {', '.join(sorted(gone))}")
    for task, n in (meta.get("extra_tries") or {}).items():
        if int(n) > int((s.get("extra_tries") or {}).get(task, 0)):
            problems.append(f"extra tries for {task} were added outside the helper (they need the user's yes)")
    return problems


def merge_problems(root: Path, rd: Path, meta: dict) -> list[str]:
    """Why the run can't land yet. The run verdict is the proof; task verdicts are the path to it."""
    problems = seal_problems(rd, meta)
    lv = latest_verdicts(rd)
    for t in task_ids(rd):
        if t not in lv:
            problems.append(f"{t}: no verdict")
        else:
            r = check_verdict(lv[t], rd, root)  # a hand-written PASS never counts: the helper checks every task's verdict
            # superseded and stale mean it was a sound PASS that later commits (or a rebase) moved past; only the run
            # verdict has to match the final tree. A hand-written or broken PASS is "invalid" and blocks the merge.
            if r["status"] == "invalid" or r["verdict"] != "PASS":
                problems.append(f"{t}: latest verdict is not a valid PASS ({r['status']}: {'; '.join(r['reasons'])[:200]})")
    if RUN_TASK not in lv:
        problems.append("no run verdict: Test must judge the final tree (cupid verdict run RUN)")
    else:
        r = check_verdict(lv[RUN_TASK], rd, root)
        if r["status"] != "valid" or r["verdict"] != "PASS":
            problems.append(f"run verdict: {r['verdict']} ({r['status']}: {'; '.join(r['reasons'])})")
    if not meta.get("branch"):
        problems.append("no worktree branch to merge")
        return problems
    if _git(["status", "--porcelain", "--untracked-files=no"], cwd=root, check=False):
        problems.append("your working tree has uncommitted changes; commit or stash them first")
    head = _git(["rev-parse", "HEAD"], cwd=root, check=False)
    if head != meta.get("base"):
        problems.append(f"your branch moved since the run started ({meta.get('base', '')[:8]} -> {head[:8]}): "
                        "run `cupid state rebase`, then a new run verdict, so what lands is what was verified")
    cur_branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False)
    if meta.get("base_branch") and cur_branch != meta["base_branch"]:
        problems.append(f"you are on {cur_branch}, the run started from {meta['base_branch']}")
    return problems


def state_merge(root: Path, rd: Path, meta: dict) -> int:
    problems = merge_problems(root, rd, meta)
    if problems:
        out({"merged": False, "problems": problems})
        return 1
    ev = read_json(rd / "evidence" / f"{RUN_TASK}-{run_try(rd, RUN_TASK)}.json", {}) or {}
    before = _git(["rev-parse", "HEAD"], cwd=root)
    _git([*identity_args(root, MERGE_IDENTITY), "merge", "--no-ff", meta["branch"], "-m",
          f"cupid: merge run {meta['id']}"], cwd=root)
    landed = _git(["rev-parse", "HEAD^{tree}"], cwd=root)
    meta["merged"] = now()
    meta["merge_commit"] = _git(["rev-parse", "HEAD"], cwd=root)  # what `cupid state rollback` reverts
    meta["merged_onto"] = before
    sizes = task_sizes(rd)
    if sizes and all(v == "tiny" for v in sizes.values()):  # a review would cost more than the change
        meta["finalized"] = {"at": now(), "skipped": True, "why": "every task was tiny"}
    meta["landed_tree"] = landed
    meta["landed_tree_matches_verdict"] = landed == ev.get("tree_hash")
    save_meta(rd, meta)
    _git(["worktree", "remove", str(rd / "wt")], cwd=root, check=False)
    out({"merged": True, "branch": meta["branch"], "landed_tree_matches_verdict": meta["landed_tree_matches_verdict"]})
    return 0 if meta["landed_tree_matches_verdict"] else 1


def state_rollback(root: Path, a) -> int:
    """Undo a merged run with `git revert` of its merge commit: a new commit on top, history untouched (never a
    reset). The user's yes is recorded, like every other step that changes their branch."""
    st = read_json(state_file(root), {}) or {}
    name = a.slug or st.get("last")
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
                       cwd=str(root), capture_output=True, text=True)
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
    r = subprocess.run(["git", *identity_args(wt, WORK_IDENTITY), "rebase", head], cwd=str(wt), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        subprocess.run(["git", "rebase", "--abort"], cwd=str(wt), capture_output=True)
        out({"rebased": False, "detail": "conflict: the run branch and your changes touch the same lines",
             "options": ["resolve by sending Work a task to redo the change on the new base",
                         "undo your new commits, then merge", "stop the run"]})
        return 1
    meta.setdefault("log", []).append({"at": now(), "step": f"rebased from {meta.get('base', '')[:8]} onto {head[:8]}"})
    meta.update(base=head, base_branch=_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=root, check=False))
    save_meta(rd, meta)
    out({"rebased": True, "base": head, "next": "run a new run verdict: cupid verdict run RUN"})
    return 0


# ---------------------------------------------------------------- cupid lock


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


SPEC_SECTIONS = ("Why", "What", "Acceptance", "Touch list", "Out of scope", "Risks")
SIZES = ("tiny", "medium", "large")


def spec_section(text: str, name: str) -> str | None:
    m = re.search(rf"^##\s*{re.escape(name)}\b[^\n]*\n(.*?)(?=^##\s|\Z)", text, flags=re.M | re.S)
    return m.group(1) if m else None


def acceptance_ids(rd: Path) -> list[str]:
    sec = spec_section((rd / "spec.md").read_text(encoding="utf-8"), "Acceptance") if (rd / "spec.md").exists() else None
    return list(dict.fromkeys(re.findall(r"\bC\d+\b", sec or "")))


def spec_shape_problems(rd: Path) -> list[str]:
    """Rigid shape for Brain's output, so a weak model's spec is caught with exact errors before anyone builds
    on it (the cheap-model rule). Every rule is mechanical: nothing here needs judgment."""
    text = (rd / "spec.md").read_text(encoding="utf-8")
    probs = [f"spec.md has no `## {s}` section" for s in SPEC_SECTIONS if spec_section(text, s) is None]
    for s in ("Why", "Acceptance"):
        if spec_section(text, s) is not None and not spec_section(text, s).strip():
            probs.append(f"`## {s}` is empty")
    ids = acceptance_ids(rd)
    if spec_section(text, "Acceptance") is not None and not ids:
        probs.append("`## Acceptance` names no criteria (C1, C2, ...)")
    touch = touch_globs(rd)
    if not touch:
        probs.append("touch.txt lists nothing Work may change")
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
    uncovered = [c for c in ids if not any(c in cs for cs in tasks.values())]
    if tasks and uncovered:
        probs.append(f"criteria no task covers: {', '.join(uncovered)}")
    return probs


def accept_entries(rd: Path) -> list[str]:
    acc = rd / "accept"
    files = sorted(p for p in acc.rglob("*") if p.is_file())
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
        checks.append({"id": c["id"], "run": c["run"], "kind": kind})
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


def _lock_checks(root: Path, rd: Path, force: bool) -> int:
    """Lock Test's checks, after proving them red-first on the base tree (spec 6)."""
    lockf = rd / "accept.lock"
    if lockf.exists() and not force:
        die("checks are already locked; re-locking needs --force, keeps the old lock and is noted in the run log")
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
    spec_manual = {c for ln in sec.splitlines() if re.search(r"\(manual\)", ln, re.I) for c in re.findall(r"\bC\d+\b", ln)}
    check_manual = {c["id"] for c in spec["checks"] if "manual" in c}
    run_checks = [c for c in spec["checks"] if "run" in c]
    spec_keep = {c for ln in sec.splitlines() if re.search(r"\(keep\)", ln, re.I) for c in re.findall(r"\bC\d+\b", ln)}
    if run_checks and all(c["kind"] == "keep" for c in run_checks) and \
            not all(c["id"] in spec_keep for c in run_checks):
        die("every check is `keep`, so none has to fail before the change: a check that ignores the code would pass. "
            "Make the check for the new behaviour a `change` check (it must fail on the base tree), or, if the task "
            "really only protects behaviour, the spec must mark those criteria `(keep)`")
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
    meta = run_meta(rd)
    wt = rd / "wt"
    if not wt.exists():
        die("no worktree yet: run `cupid state worktree` first, so the checks can be proven on the base tree")
    tmp = None
    if _git(["rev-parse", "HEAD"], cwd=wt) != meta.get("base"):
        if not force:
            die("the worktree already has commits: checks are proven on the untouched base tree, before Work starts")
        # Re-lock mid-run (after a SPEC_GAP): prove the new checks on a throwaway checkout of the base commit.
        # It sits beside wt/ so the checks' ../accept/ paths still resolve.
        tmp = rd / ".basewt"
        _git(["worktree", "remove", "--force", str(tmp)], cwd=root, check=False)
        _git(["worktree", "add", "--detach", str(tmp), meta["base"]], cwd=root)
        wt = tmp
    try:
        return _prove_and_lock(root, rd, meta, spec, wt, lockf)
    finally:
        if tmp is not None:
            _git(["worktree", "remove", "--force", str(tmp)], cwd=root, check=False)


def _prove_and_lock(root: Path, rd: Path, meta: dict, spec: dict, wt: Path, lockf: Path) -> int:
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
    if bad or wrong:
        out({"locked": False, "problems": bad + wrong})
        return 1
    if lockf.exists():
        n = len(list(rd.glob("accept.lock.v*"))) + 1
        shutil.move(str(lockf), rd / f"accept.lock.v{n}")
        meta.setdefault("log", []).append({"at": now(), "step": f"checks re-locked with --force (old lock kept as v{n})"})
    write_json(rd / "evidence" / "base.json", {"tree_hash": _git(["rev-parse", "HEAD^{tree}"], cwd=wt),
                                               "head": meta.get("base"), "checks": base_runs, "at": now()})
    lockf.write_text("\n".join(accept_entries(rd)) + "\n", encoding="utf-8")
    meta["accept_lock"] = sha256_file(lockf)
    save_meta(rd, meta)
    seal_file(rd, "accept.lock", lockf)
    seal_file(rd, "evidence", rd / "evidence" / "base.json")
    out({"locked": True, "accept_lock": meta["accept_lock"], "checks": len(spec["checks"]),
         "red_first": {k: v["exit"] for k, v in base_runs.items()}})
    return 0


def run_try(rd: Path, task: str) -> int:
    nums = [int(m.group(1)) for p in (rd / "evidence").glob(f"{task}-*.json")
            if (m := re.match(rf"^{re.escape(task)}-(\d+)\.json$", p.name))]
    return max(nums, default=0)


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
    for f in sorted((rd / "evidence").glob("*-*.json"), key=lambda p: p.stat().st_mtime):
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
    `key: value` lines every check reads. Tolerant on purpose: a weak model's format slip is not a failed try.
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
    lines = body.splitlines()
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


def counted_fails(rd: Path, task: str) -> int:
    """FAILs that count toward the 3 tries (D5). One whose checks all passed and whose only evidence problems were
    Work's report format doesn't count: fixing a typo in the report must not cost correct code a try."""
    n = 0
    for f in (rd / "verdict").glob(f"{task}-*.json"):
        v = read_json(f, {}) or {}
        if v.get("verdict") != "FAIL":
            continue
        ev = read_json(rd / str(v.get("evidence", "")), {}) or {}
        probs = ev.get("problems") or []
        checks_ok = bool(ev.get("checks")) and all(c.get("exit", 0) == 0 for c in ev["checks"].values())
        if checks_ok and probs and all(str(x).startswith(REPORT_PROBLEM) for x in probs):
            continue
        n += 1
    return n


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
    functions are skipped only for framework decorators (they're often registered); dunders, pytest's test_*,
    re-exports in __init__.py, generated files and names Work kept with `ficent: keep <name>` are never flagged."""
    import ast
    dead, notes = [], []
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
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith("__") or (node.name.startswith("test") and is_test_file(path)):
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
            if is_code_file(f):
                notes.append(f"dead-code check covers Python only; not checked: {f}")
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
                dead.append(f"{f}:{node.lineno} {name}")
    return dead, notes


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
    if not py:
        WORK_TESTS["skipped"] = "not Python"
        return [], ["Work's tests aren't Python, so they weren't run on the old code: " + ", ".join(tests[:3])]
    cmd = pytest_command(wt)
    if not cmd:
        WORK_TESTS["skipped"] = "pytest not installed"
        return [], ["pytest isn't installed for the helper's Python or on PATH, so Work's tests weren't run on the "
                    "old code (pip install pytest)"]
    timeout = float(load_checks(rd).get("timeout", 300))
    env = {**check_env(), "CUPID_NESTED": "1", "PYTHONDONTWRITEBYTECODE": "1"}  # the same allowlist as checks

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
                           capture_output=True, text=True)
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
    return problems, []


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
    lines = code_line_count(wt, since) if since else 0
    if size in DIFF_BUDGET and lines > DIFF_BUDGET[size]:
        flags.append(f"{task} is sized {size} but changed {lines} lines of code (budget {DIFF_BUDGET[size]}, a "
                     "placeholder): ask the user whether that's expected before merging")
    return problems, flags


def ficent_run(rd: Path, wt: Path, base: str) -> tuple[list[str], list[str]]:
    """The run verdict's ficent checks, on the final tree: dead code (with Work's `ficent: keep` names logged as
    flags), and the whole run's size against the sum of its task budgets."""
    problems, flags = [], []
    files = changed_files(wt, base) if base else []
    accept = {f.name: f.read_text(encoding="utf-8", errors="ignore") for f in (rd / "accept").glob("*")
              if f.is_file() and f.stat().st_size < 1_000_000}
    keep = kept_names(rd)
    dead, notes = dead_python_code(wt, base, files, accept, keep)
    if dead:
        problems.append("code added but never used (delete it, use it, or if it's used in a way the check can't see, "
                        "write `ficent: keep <name>` in Work's report): " + ", ".join(dead[:6]))
    if keep:
        flags.append("kept on Work's word, not checked as used: " + ", ".join(sorted(keep)[:6]))
    flags += notes[:3]
    budget = sum(DIFF_BUDGET.get(sz, 0) for sz in task_sizes(rd).values())
    total = code_line_count(wt, base) if base else 0
    if budget and total > budget:
        flags.append(f"the whole run changed {total} lines of code, over the sum of its task budgets ({budget}, "
                     "placeholders): ask the user whether that's expected")
    return problems, flags




def evidence_run(root: Path, rd: Path, task: str) -> int:
    """`cupid verdict run <task>`: the helper, not a model, runs every locked check and records what happened."""
    meta = run_meta(rd)
    wt = rd / "wt"
    if not wt.exists():
        die("no worktree: nothing to judge")
    acc = verify_accept(rd)
    if not acc["ok"]:
        die(acc["detail"])
    if task != RUN_TASK and task not in task_ids(rd) and task_ids(rd):
        die(f"{task} is not a task in tasks.md")
    if _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False):
        die("the worktree has uncommitted changes: Work commits before Test judges")
    allowed = set((read_json(rd / "evidence" / f"{task}-{run_try(rd, task)}.json", {}) or {}).get("untracked_after", []))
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
    if reported and not head.startswith(reported) and not reported.startswith(head[:len(reported)]):
        problems.append(f"Work reported commit {reported[:8]} but the worktree is at {head[:8]}")
    if task != RUN_TASK:
        fails = counted_fails(rd, task)
        allowed = 3 + int(meta.get("extra_tries", {}).get(task, 0))
        if fails >= allowed and not getattr(_ARGS, "extra_try", False):
            die(f"{task} has used its {allowed} tries (D5). Ask the user; on their yes: "
                f"cupid verdict run {task} --extra-try --approved \"<their words>\"")
        if fails >= allowed:
            if not getattr(_ARGS, "approved", None):
                die("--extra-try needs --approved \"<the user's words>\"", 2)

            def more(m):
                m.setdefault("extra_tries", {})[task] = int(m.get("extra_tries", {}).get(task, 0)) + 1
                m.setdefault("log", []).append({"at": now(), "step": f"decision: extra try for {task} (user: {_ARGS.approved})"})
            update_json(rd / "run.json", more)
            seal(rd, lambda s: s.setdefault("extra_tries", {}).__setitem__(
                task, int((s.get("extra_tries") or {}).get(task, 0)) + 1))
            meta = run_meta(rd)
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
    if task != RUN_TASK:
        report = sorted((rd / "work").glob(f"{task}-*.md"),
                        key=lambda p: int(re.sub(r"\D", "", p.stem.rsplit("-", 1)[-1]) or 0))
        text = read_work_report(report[-1]) if report else ""
        if not report:
            problems.append(f"no Work report for {task} (work/{task}-<try>.md)")
        elif not re.search(r"^commit:\s*\S+", text, flags=re.M):
            problems.append(f"Work's report {report[-1].name} has no `commit:` line")
        else:
            # Never trust a self-report: the files Work says it changed must be what git says changed.
            fm = re.search(r"^files changed:\s*(.*)$", text, flags=re.M | re.I)
            if not fm:
                problems.append(f"Work's report {report[-1].name} has no `files changed:` line")
            else:
                since = last_judged_head(rd, wt, head) or base
                actual = set(changed_files(wt, since)) if since else set()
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
        read = {x.strip() for x in (m.group(1).split(",") if m else []) if x.strip()}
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
        if task in task_side_effects(rd) and not re.search(r"^side effects:\s*(done|not-done)\b", text,
                                                            flags=re.M | re.I):
            problems.append(f"{task} has side effects ({task_side_effects(rd)[task]}): Work's report must say "
                            "`side effects: done` or `side effects: not-done`")
    flags = []
    if task != RUN_TASK:
        WORK_TESTS.clear()
        fp, flags = ficent_code(rd, wt, task, head, text if report else "")
        problems += fp
    elif base:
        fp, flags = ficent_run(rd, wt, base)
        problems += fp
    n = run_try(rd, task) + 1
    setup = run_setup(rd, wt, spec)
    if any(r["exit"] != 0 for r in setup):
        problems.append("setup failed, so the checks below may fail for the wrong reason")
    results = {}
    for c in spec["checks"]:
        if "run" in c:
            results[c["id"]] = {**run_cmd(c["run"], wt, rd, spec["timeout"], rd / "evidence" / f"{task}-{n}" /
                                          f"{c['id']}.out"), "kind": c["kind"]}
        else:
            results[c["id"]] = {"manual": c["manual"]}
    if _git(["rev-parse", "HEAD^{tree}"], cwd=wt) != tree or \
            _git(["status", "--porcelain", "--untracked-files=no"], cwd=wt, check=False):
        problems.append("running the checks changed tracked files in the worktree")
    if not verify_accept(rd)["ok"]:
        problems.append("running the checks changed the locked checks")
    ev = {"task": task, "try": n, "head": head, "tree_hash": tree, "base": base, "accept_lock": acc["accept_lock"],
          "changed": changed, "dependency_manifests": manifests, "setup": setup, "checks": results,
          "problems": problems, "flags": flags, "untracked_after": untracked(wt), "at": now(),
          **({"work_tests": dict(WORK_TESTS)} if WORK_TESTS else {})}
    f = rd / "evidence" / f"{task}-{n}.json"
    write_json(f, ev)
    seal_file(rd, "evidence", f)
    out({"evidence": f"evidence/{f.name}", "evidence_sha256": sha256_file(f), "try": n,
         "checks": {k: v.get("exit", "manual") for k, v in results.items()}, "problems": problems,
         **({"work_tests": {k: WORK_TESTS[k] for k in ("on_old_code", "on_work_commit", "red_first", "skipped")
                            if k in WORK_TESTS}} if WORK_TESTS else {}),
         **({"flags": flags} if flags else {})})
    return 0


def current_touch_sha(rd: Path) -> str | None:
    return run_meta(rd).get("touch_sha256") or (read_json(rd / "spec.lock", {}) or {}).get("touch_sha256")


def lock_touch(root: Path, rd: Path, a) -> int:
    """Widen the touch list mid-run, only with the user's words recorded (the cheap-model rule: no judgment call
    about whether a path "stays inside the spec"). Hand edits to touch.txt are flagged by the evidence."""
    path = (a.path or "").strip().replace("\\", "/")
    if not path or path.startswith("/") or ".." in path.split("/"):
        die("give a relative path inside the repo: cupid lock touch <path> --approved \"<the user's words>\"", 2)
    if in_touch_list(path.rstrip("/") + ("/x" if path.endswith("/") else ""), touch_globs(rd)):
        out({"added": False, "detail": f"{path} is already in the touch list"})
        return 0
    if not a.approved:
        die(f"{path} is outside the touch list. Ask the user; on their yes run this again with "
            "--approved \"<their words>\"")
    tf = rd / "touch.txt"
    write_text_atomic(tf, tf.read_text(encoding="utf-8").rstrip("\n") + f"\n{path}\n")

    def rec(meta):
        meta["touch_sha256"] = sha256_file(tf)
        meta.setdefault("log", []).append({"at": now(), "step": f"decision: touch list + {path} (user: {a.approved})"})
    update_json(rd / "run.json", rec)
    out({"added": path})
    return 0


def lock_skill(a) -> int:
    """Register a reviewed skill: hash its folder into the registry so a later change shows (/js:install step 6)."""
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
    m = re.search(r"^name:\s*(\S+)", (d / "SKILL.md").read_text(encoding="utf-8", errors="replace"), re.M)
    name = m.group(1) if m else d.name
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
        if not (a.approved or "").strip():  # the spec is the contract: the user's yes is recorded, like lock touch
            die('freezing the spec needs the user\'s yes: cupid lock spec --approved "<their words>"', code=2)
        lock = {"sha256": sha256_file(spec), "head": _git(["rev-parse", "HEAD"], cwd=root, check=False), "at": now(),
                "touch_sha256": sha256_file(rd / "touch.txt"), "tasks_sha256": sha256_file(rd / "tasks.md"),
                "deps_sha256": sha256_file(rd / "deps.txt")}
        meta = run_meta(rd)
        if meta.pop("touch_sha256", None):  # a re-freeze resets the touch list to what the spec now says
            save_meta(rd, meta)
        lock["approved"] = a.approved.strip()[:300]
        write_json(rd / "spec.lock", lock)
        seal_file(rd, "spec.lock", rd / "spec.lock")
        log_step(rd, f"decision: spec frozen (user: {lock['approved'][:120]})")
        out(lock)
        return 0
    if a.what == "checks":
        if a.force and not (a.approved or "").strip():  # replacing the oracle after Work started is the user's call
            die('re-locking the checks needs the user\'s yes: cupid lock checks --force --approved "<their words>"',
                code=2)
        if a.force:
            log_step(rd, f"decision: checks re-locked (user: {a.approved.strip()[:120]})")
        return lock_checks(root, rd, a.force)
    if a.what == "touch":
        return lock_touch(root, rd, a)
    # verify
    r = verify_accept(rd)
    out(r)
    return 0 if r["ok"] else 1


def verify_accept(rd: Path) -> dict:
    lockf = rd / "accept.lock"
    if not lockf.exists():
        return {"ok": False, "detail": "checks not locked (no accept.lock)"}
    want = [ln for ln in lockf.read_text(encoding="utf-8").splitlines() if ln.strip()]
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
    """The run verdict covers every locked criterion; a task verdict covers the criteria tasks.md maps to it."""
    all_ids = [c["id"] for c in spec["checks"]]
    if task == RUN_TASK:
        return all_ids
    mapped = task_criteria(rd).get(task)
    return mapped if mapped else all_ids


def check_verdict(path: Path, rd: Path, root: Path) -> dict:
    """Is this verdict valid, and does it still describe the code? Test judges; the evidence comes from the helper."""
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
    ev, evf = None, None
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
            reasons.append("the evidence was made under a different lock of the checks")

    if verdict in ("PASS", "FAIL"):
        reasons += seal_problems(rd)
    sealed_locks = (read_json(seal_path(rd), {}) or {}).get("locked") or {}
    if verdict == "PASS" and not reasons and "FAIL" in (run_meta(rd).get("locked", {}).get(f"{task}-{data.get('try')}"),
                                                        sealed_locks.get(f"{task}-{data.get('try')}")):
        # Locked outcome: asking Test again until it says PASS is not a new try.
        reasons.append(f"{task} try {data.get('try')} already has a FAIL verdict; it's locked. Work needs a new try")
    if verdict == "PASS" and ev is not None and not reasons:
        try:
            spec = load_checks(rd)
        except ValueError as e:
            spec = {"checks": []}
            reasons.append(str(e))
        manual_ids = {c["id"] for c in spec["checks"] if "manual" in c}
        given = {c.get("id"): c for c in data["criteria"] if isinstance(c, dict)}
        need = required_criteria(rd, task, spec)
        if not need:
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
        if not [c for c in need if c not in manual_ids]:
            reasons.append("PASS needs at least one criterion proven by a check")
        reasons += [f"evidence: {p}" for p in ev.get("problems", [])]
        if data["missed"]:
            reasons.append("PASS with items in missed")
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
    fails = []
    for r in results:
        if r["verdict"] == "FAIL" and r["status"] in ("valid", "superseded", "stale"):
            d = read_json(Path(r["file"]), {}) or {}
            fails.append(f"{d.get('task')}-{d.get('try')}")
    if fails:
        def add(meta):
            meta.setdefault("locked", {}).update({k: "FAIL" for k in fails})
        update_json(rd / "run.json", add)
        seal(rd, lambda s: s.setdefault("locked", {}).update({k: "FAIL" for k in fails}))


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
    for task, f in sorted(latest_verdicts(rd).items()):
        if task == RUN_TASK:
            continue
        v = read_json(f, {}) or {}
        ev = read_json(rd / str(v.get("evidence", "")), {}) or {}
        covered = {c.get("id") for c in v.get("criteria", []) if isinstance(c, dict)}
        if (v.get("verdict") == "PASS" and ev.get("tree_hash") == tree and ev.get("accept_lock") == acc["accept_lock"]
                and all_ids <= covered and check_verdict(f, rd, root)["status"] in ("valid", "superseded")):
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
    meta = run_meta(rd)
    meta.setdefault("log", []).append({"at": now(), "step": f"run verdict reused from {src.name}: same tree and checks"})
    save_meta(rd, meta)
    out({"reused": True, "verdict": f"verdict/{final.name}", "from": f"verdict/{src.name}",
         "next": "cupid verdict check"})
    return 0


def verdict_fix(p: Path) -> int:
    """Repair only the types and spelling of a verdict a weak model wrote ("2" for 2, "pass" for PASS, a string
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
    detail = ("verified: the run verdict is a valid PASS for the current tree" if verified else
              "not verified: " + ("no run verdict yet" if not run else f"run verdict is {run['verdict']} ({run['status']})"))
    out({"ok": verified, "detail": detail, "results": results})
    return 0 if verified else 1


# ---------------------------------------------------------------- cupid tidy


def cmd_tidy(a) -> int:
    root = project_root()
    skip = {".git", ".cupid", ".codanna", "node_modules", ".venv", "venv", "__pycache__"}
    strays = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for f in filenames:
            if f in STRAY_NAMES or f.startswith("cupid-"):
                strays.append(Path(dirpath, f))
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
                if p.stat().st_size == 0 or f in ("run.json", ".gitignore"):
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
            r = subprocess.run(["git", "worktree", "remove", str(wt)], cwd=str(root), capture_output=True, text=True)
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
    out({"strays": [str(s) for s in strays], "stale_temp_files": [str(p) for p in temps],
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


def tiny_answer(job: str, text: str) -> str:
    """One tiny job: the local model if it's on, else Haiku. Cached by job, prompt and content hash."""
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


# ---------------------------------------------------------------- hooks


def hook_target(event: dict) -> Path | None:
    ti = event.get("tool_input") or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = Path(event.get("cwd") or Path.cwd()) / p
    return p.resolve()


def role_of(event: dict) -> str | None:
    """Cupid's roles are this plugin's agents only (js:brain, js:work, ...); a user's own agent named "test" isn't."""
    t = str(event.get("agent_type") or "")
    if not t.startswith("js:"):
        return None
    r = t.split(":", 1)[1]
    return r if r in ROLES else None


ROLE_FILES = {  # what each role may write inside the active run folder; helper-owned files are nobody's
    "brain": {"notes.md", "spec.md", "tasks.md", "touch.txt", "skills.txt", "deps.txt", "review.md", "backlog.md"},
    "test": set(), "digger": set(), "work": set(),
}
HELPER_FILES = {"run.json", "spec.lock", "accept.lock", "state.json", "tokens.json", "untracked.json",
                "lead-timeline.json"}


def run_write_allowed(role: str, target: Path, rd: Path) -> str | None:
    """None if `role` may write `target` (inside the run folder), else why not."""
    rel = target.resolve().relative_to(rd.resolve()).as_posix()
    if target.name in HELPER_FILES or rel.startswith(("evidence/", "cache/")):
        return f"{rel} is the helper's record; only `cupid` writes it"
    if role == "test":
        if rel.startswith(("accept/", "verdict/")):
            return None
        return f"Test writes only accept/ and verdict/ in the run folder, not {rel}"
    if role == "brain":
        if rel in ROLE_FILES["brain"] or (rel.count("/") == 0 and rel.endswith(".md") and rel.startswith(("review", "backlog"))):
            return None
        return f"Brain writes only {', '.join(sorted(ROLE_FILES['brain']))} in the run folder, not {rel}"
    return f"{role} doesn't write {rel}"


def allowed_agents(root: Path) -> list[str]:
    import cupid_doctor
    v = cupid_doctor.merged(root)[0].get("allow_agents") or []
    return [str(x) for x in v] if isinstance(v, list) else []


def block(msg: str) -> int:
    print(f"Cupid.js: {msg}", file=sys.stderr)
    return 2


SPAWN_TOOLS = {"Agent", "Task"}  # Task was renamed Agent in Claude Code 2.1.63; both names still match


def hook_main_edit(event: dict, root: Path) -> int:
    """I5: while a run is active, the main session (Lead) edits only inside .cupid/, never a run's worktree.
    Also: Lead never starts Brain on an empty brief."""
    if event.get("agent_id"):
        return 0
    if event.get("tool_name") in SPAWN_TOOLS:
        kind = str((event.get("tool_input") or {}).get("subagent_type") or "").lower()
        rd = active_run(root)
        if rd and kind.split(":")[-1] == "brain":
            empty = brief_problems(rd)
            if empty and not (rd / "spec.md").exists():
                return block(brief_fix(rd, empty) + ".")
        return 0
    if event.get("tool_name") not in EDIT_TOOLS:
        return 0
    target = hook_target(event)
    if target and (is_inside(target, data_dir() / "seals") or is_inside(target, data_dir() / "prompts")):
        return block("the seal and the record of the user's messages are written only by the helper (I3).")
    rd = active_run(root)
    if not rd:
        return 0
    if target and is_inside(target, data_dir()):  # seals, settings, trusted folders: written only by the helper
        return block(f"{target.name} is in Cupid's data folder, which only the helper writes (the seal of the run's "
                     "locks and evidence lives there). Use the cupid command for it instead (I3).")
    if target and is_inside(target, rd / "evidence"):
        return block("evidence is written only by `cupid verdict run` and `cupid lock checks`, never by hand (I3).")
    if target and is_inside(target, rd) and (is_inside(target, rd / "accept") or is_inside(target, rd / "verdict")
                                             or target.name in HELPER_FILES):
        return block(f"{target.name}: the checks are Test's, verdicts are Test's and {', '.join(sorted(HELPER_FILES))} "
                     "are the helper's. Lead never edits them by hand (I5).")
    if target and in_cupid_folders(target, root):
        return 0
    if idle_hours(rd) >= stale_hours():  # a run left behind by a closed session must not lock the project forever
        print(json.dumps({"systemMessage": f"Cupid.js: run {rd.name} looks abandoned (idle {idle_hours(rd):.0f}h), so "
                          "this edit is allowed. End it with: cupid state end --status abandoned"}))
        return 0
    return block(f"Lead can't edit project code during a run (I5). {target} is outside .cupid/. "
                 f"Send the change to Work as a task instead, or end run {rd.name} with: cupid state end")


# A Bash command that writes (redirect, tee, cp/mv/rm, sed -i, an interpreter...) and names a file only the helper
# writes. Best effort: shell can't be parsed reliably, so this catches mistakes and plain attempts, not every trick;
# the seal and the hashes still catch a rewrite afterwards (spec section 7).
BASH_WRITES = re.compile(r"(\btee\b|\bcp\b|\bmv\b|\brm\b|\bsed\s+(-\w*\s+)*-i|\btruncate\b|\bdd\b|\bln\b|\bchmod\b|"
                         r"\binstall\b|Set-Content|Out-File|Add-Content|Remove-Item|Move-Item|Copy-Item|"
                         # an interpreter only when it writes: reading evidence with python -c stays allowed
                         r"\b(python3?|py|node|perl|ruby)\b.*\b(write|dump|unlink|rename|replace|remove|truncate|"
                         r"writeFile|appendFile|rmSync|copyfile|move)\w*)")
GUARDED_RUN_PARTS = ("run.json", "spec.lock", "accept.lock", "state.json", "tokens.json", "untracked.json",
                     "lead-timeline.json",
                     "/evidence", "/verdict/", "/accept/", "\\evidence", "\\verdict\\", "\\accept\\")


def bash_guard(event: dict, root: Path) -> int:
    """During a run, no role and not Lead writes the helper's files from Bash; the helper's own command is fine."""
    cmd = str((event.get("tool_input") or {}).get("command") or "")
    rd = active_run(root)
    if not rd or not cmd.strip():
        return 0
    if re.match(r"^\s*(\S*/)?cupid(\.cmd)?\s", cmd) and not re.search(r"[;&|`$]|>", cmd):
        return 0  # one plain helper call
    data = str(data_dir())
    names_data = (data in cmd or data.replace("\\", "/") in cmd or "/seals/" in cmd or "\\seals\\" in cmd
                  or "/prompts/" in cmd or "\\prompts\\" in cmd)
    names_run = (".cupid" in cmd or str(rd) in cmd) and any(p in cmd for p in GUARDED_RUN_PARTS)
    # a redirect counts when it points at a guarded place (2>/dev/null while reading evidence is fine)
    targets = re.findall(r">>?\s*['\"]?([^\s'\";|&]+)", cmd)
    redirect = any((".cupid" in tgt and any(p in tgt for p in GUARDED_RUN_PARTS)) or "seals" in tgt or data in tgt
                   or "prompts" in tgt
                   or ((names_run or names_data or ".cupid" in cmd) and
                       (Path(tgt).name in HELPER_FILES or re.match(r"(\./)?(evidence|verdict|accept)[/\\]", tgt)))
                   for tgt in targets)
    if redirect or ((names_data or names_run) and BASH_WRITES.search(cmd)):
        return block("this Bash command would write a file only the helper writes (locks, evidence, verdicts, the "
                     "run's state or the seal in Cupid's data folder). Use the cupid command for it; Test writes "
                     "verdicts with the Write tool (I3).")
    return 0


def hook_role_scope(event: dict, root: Path) -> int:
    """I4 and scope: Work edits only touch-list paths in its worktree; other roles write only their own files in
    .cupid/. During a run, any other subagent is denied writes to the project unless the user allowlisted it.
    Bash: the guard above."""
    if event.get("tool_name") == "Bash":
        return bash_guard(event, root)
    if event.get("tool_name") not in EDIT_TOOLS:
        return 0
    role = role_of(event)
    target = hook_target(event)
    if not target:
        return 0
    rd = active_run(root)
    if not role:
        if event.get("agent_id") and rd and is_inside(target, root) and \
                str(event.get("agent_type") or "") not in allowed_agents(root):
            return block(f"a Cupid.js run is active, so other agents ({event.get('agent_type') or 'unknown'}) don't write "
                         "in this project. Allow one with: cupid state settings set allow_agents <type> --project")
        return 0
    if is_inside(target, data_dir() / "seals") or is_inside(target, data_dir() / "prompts"):  # even if moved inside
        return block("the seal of the run's locks and evidence is written only by the helper (I3).")
    if rd and is_inside(target, rd / "evidence"):
        return block("evidence is written only by `cupid verdict run` and `cupid lock checks`, never by hand (I3).")
    if rd and is_inside(target, rd / "verdict") and run_meta(rd).get("locked", {}).get(target.stem) == "FAIL":
        return block(f"{target.name} is a FAIL verdict and is locked; a new try needs new evidence (cupid verdict run).")
    if role != "work":
        if target and is_inside(target, cupid_dir(root)) and in_cupid_folders(target, root):
            if rd and is_inside(target, rd):
                why = run_write_allowed(role, target, rd)
                if why:
                    return block(why + ".")
            return 0
        return block(f"{role} writes only inside .cupid/ (I2: it never edits code). Blocked: {target}")
    if not rd:
        return block("Work only runs inside an active /js:exec run.")
    if target == (rd / "ledger.md").resolve() or is_inside(target, rd / "work"):
        return 0
    if is_inside(target, rd / "accept") or target.name == "accept.lock":
        return block("Work can't edit the locked checks (I4).")
    wt = rd / "wt"
    if not is_inside(target, wt):
        return block(f"Work writes code only inside the run's worktree ({wt}). Blocked: {target}")
    rel = target.relative_to(wt.resolve()).as_posix()
    if not in_touch_list(rel, touch_globs(rd)):
        return block(f"{rel} is outside the touch list. Return BLOCKED with options instead.")
    return 0


def hook_folders(event: dict, root: Path) -> int:
    """I7: Cupid's roles (and Lead during a run) never leave logs or reports outside Cupid's folders."""
    if event.get("tool_name") not in EDIT_TOOLS:
        return 0
    if not role_of(event) and not (not event.get("agent_id") and active_run(root)):
        return 0
    target = hook_target(event)
    if not target or in_cupid_folders(target, root):
        return 0
    name = target.name
    if name in CUPID_FILE_NAMES or any(fnmatch.fnmatch(name, pat) for pat in LOG_PATTERNS):
        return block(f"logs and reports live in .cupid/ or Cupid's data folder (I7). Blocked: {target}")
    return 0


def transcript_usage(path: str | None, cache_dir: Path | None = None) -> dict | None:
    """Sum token usage from a Claude Code transcript (JSONL), counting each API message once.
    With cache_dir, the sums and the byte offset read so far are kept there, so the next call reads only what the
    transcript gained since (Lead's transcript grows all run; re-reading it whole on every hook was slow)."""
    if not path or not Path(path).is_file():
        return None
    empty = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    state = {"offset": 0, "tot": dict(empty), "models": [], "context": 0, "recent": []}
    cf = cache_dir / (sha256_bytes(str(Path(path).resolve()).encode())[:16] + ".json") if cache_dir else None
    if cf:
        old = read_json(cf, None)
        if isinstance(old, dict) and old.get("path") == str(path) and 0 <= int(old.get("offset", 0)) <= Path(path).stat().st_size:
            state.update({k: old[k] for k in state if k in old})
    tot, models, context = {**empty, **state["tot"]}, set(state["models"]), int(state["context"])
    recent = list(state["recent"])  # ids repeat on the lines of one streamed message, so the last few are enough
    seen = set(recent)
    with open(path, "rb") as fh:
        fh.seek(int(state["offset"]))
        data = fh.read()
    end = data.rfind(b"\n") + 1  # stop at the last complete line; a half-written one is read next time
    if end < len(data):  # a last line with no newline counts if it's whole JSON (the transcript just ended there)
        try:
            json.loads(data[end:].decode("utf-8", errors="replace"))
            end = len(data)
        except ValueError:
            pass
    for raw in data[:end].splitlines():
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        msg = obj.get("message") if isinstance(obj, dict) else None
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        key = msg.get("id") or obj.get("requestId") or obj.get("uuid")
        if key in seen:
            continue
        seen.add(key)
        recent.append(key)
        u = msg["usage"]
        tot["input"] += int(u.get("input_tokens") or 0)
        tot["output"] += int(u.get("output_tokens") or 0)
        tot["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
        tot["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        # The biggest prompt one call sent: what the context window held at its fullest.
        context = max(context, int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
                      + int(u.get("cache_read_input_tokens") or 0))
        if msg.get("model"):
            models.add(msg["model"])
    if cf:
        try:
            write_json(cf, {"path": str(path), "offset": int(state["offset"]) + end, "tot": tot,
                            "models": sorted(models), "context": context, "recent": recent[-200:]})
        except OSError:
            pass
    res = dict(tot)
    res["total"] = sum(tot.values())
    res["models"] = sorted(models)
    res["context"] = context  # not part of total: a peak, not a sum
    return res


def record_tokens(rd: Path, key: str, role: str, usage: dict | None) -> None:
    """tokens.json in the run folder, keyed per session or subagent, so a repeated hook overwrites, never doubles."""
    if usage is None:
        return
    entry = {"role": role, **usage, "at": now()}
    try:
        update_json(rd / "tokens.json", lambda d: d.__setitem__(key, entry))
    except LockTimeout as e:
        log_line("hooks.log", f"tokens for {key} not recorded: {e}")




def hook_subagent_stop(event: dict, root: Path) -> int:
    """SubagentStop: record the subagent's tokens; send an invalid verdict back to Test once (I3)."""
    rd = active_run(root)
    if not rd:
        return 0
    role = role_of(event) or (event.get("agent_type") or "subagent")
    record_tokens(rd, f"{role}:{event.get('agent_id', '?')}", role,
                  transcript_usage(event.get("agent_transcript_path")))
    # Lead's own tokens too: SessionEnd hooks share a 1.5-second budget and can be cancelled on exit, so the
    # last subagent stop is the reliable moment. SessionEnd still overwrites the same key with the final count.
    if role_of(event) and event.get("session_id") and event.get("transcript_path"):  # a Cupid role: Lead's session
        key = f"lead:{event['session_id']}"
        usage = transcript_usage(event.get("transcript_path"), rd / ".tokens-cache")
        record_tokens(rd, key, "lead", usage)
        if usage:  # a point on Lead's timeline: what Lead had spent when this role finished, at which step
            point = {"at": now(), "after": role_of(event), "step": run_meta(rd).get("step", ""),
                     "lead_total": usage.get("total", 0)}
            try:
                update_json(rd / "lead-timeline.json", lambda d: d.setdefault("points", []).append(point))
            except LockTimeout as e:
                log_line("hooks.log", f"lead timeline not recorded: {e}")
    if role_of(event) != "test":
        return 0
    marker = rd / ".verdicts-checked"
    since = marker.stat().st_mtime if marker.exists() else 0
    bad, seen = [], []
    for task, f in latest_verdicts(rd).items():
        if f.stat().st_mtime < since:
            continue
        r = check_verdict(f, rd, root)
        seen.append(r)
        if r["status"] == "invalid":
            bad.append(f"{f.name}: {'; '.join(r['reasons'])}")
    try:
        note_locked(rd, seen)
    except LockTimeout as e:
        log_line("hooks.log", f"locked outcomes not recorded: {e}")
    if bad and not event.get("stop_hook_active"):
        print("Cupid.js: your verdict isn't valid yet. Fix it (or change the verdict), then run "
              "`cupid verdict check <file>`: " + " | ".join(bad), file=sys.stderr)
        return 2  # Test keeps going and fixes it; Lead never has to relay
    marker.write_text(now(), encoding="utf-8")
    if bad:
        with (rd / "alerts.md").open("a", encoding="utf-8") as fh:
            for b in bad:
                fh.write(f"- {now()} invalid verdict {b}\n")
        render_state_md(root)
        print(json.dumps({"systemMessage": "Cupid.js: Test left an invalid verdict. " + " | ".join(bad)}))
    return 0


def hook_session_end(event: dict, root: Path) -> int:
    """SessionEnd: record Lead's own tokens against the active (or last) run."""
    st = read_json(state_file(root), {}) or {}
    rid = st.get("active") or st.get("last")
    rd = cupid_dir(root) / "runs" / rid if rid else None
    key = f"lead:{event.get('session_id', '?')}"
    # Only a session that ran Cupid's roles in this run counts as its Lead (SubagentStop wrote its key first);
    # a doctor or unrelated session ending in the same project leaves the run's tokens alone.
    if rd and rd.is_dir() and key in (read_json(rd / "tokens.json", {}) or {}):
        record_tokens(rd, key, "lead", transcript_usage(event.get("transcript_path"), rd / ".tokens-cache"))
    return 0


# ---------------------------------------------------------------- approvals the user really gave
# --approved "<their words>" used to be taken on trust. The user-prompt hook keeps the user's recent messages in
# the data folder (never the project), and the words must appear in one of them. Trust add is the exception: it is
# often run in a terminal before the project has a .cupid/ folder.
PROMPT_KEEP, PROMPT_HOURS = 100, 24


def prompts_path(root: Path) -> Path:
    return data_dir() / "prompts" / (sha256_bytes(str(root.resolve()).encode())[:16] + ".jsonl")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\"'`“”‘’]", "", s)).strip().strip(".,!;:").lower()


def hook_user_prompt(event: dict, root: Path) -> int:
    """UserPromptSubmit: keep the user's message, so an --approved quote can be checked against what they said."""
    text = str(event.get("prompt") or "")
    if not text.strip() or not cupid_dir(root).is_dir():
        return 0
    p = prompts_path(root)
    try:
        with locked(p):
            lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
            lines.append(json.dumps({"at": now(), "text": _norm(text)[:4000]}))
            write_text_atomic(p, "\n".join(lines[-PROMPT_KEEP:]) + "\n")
        rd = active_run(root)
        if rd:
            seal(rd, lambda s: s.__setitem__("prompts_seen", True))
    except (OSError, LockTimeout) as e:
        log_line("hooks.log", f"user prompt not recorded: {e}")
    return 0


def approval_problem(root: Path, words: str) -> str | None:
    """None when the words are in a message the user sent in the last day; else why not. With no record at all
    (the hook never ran here: an older Claude Code, a terminal) it can't check, so it allows and logs that, unless
    this run was already seeing the user's messages: then a missing record is refused."""
    want = _norm(words)
    p = prompts_path(root)
    entries = []
    for ln in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        try:
            entries.append(json.loads(ln))
        except ValueError:
            continue
    rd = active_run(root)
    sealed = bool(rd and (read_json(seal_path(rd), {}) or {}).get("prompts_seen"))
    if not entries:
        if sealed:
            return ("the record of the user's messages for this run is missing, so this approval can't be checked; "
                    "ask the user again")
        log_line("hooks.log", f"approval not checked (no record of the user's messages yet): {words[:80]}")
        return None
    if len(want) < 2:
        return "--approved needs the user's own words, quoted exactly"
    cutoff = time.time() - PROMPT_HOURS * 3600
    for e in reversed(entries):
        try:
            at = _dt.datetime.fromisoformat(str(e.get("at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if at >= cutoff and want in str(e.get("text", "")):
            return None
    return (f"--approved \"{words[:80]}\" isn't in any message the user sent in the last {PROMPT_HOURS} hours. "
            "Quote their words exactly as they wrote them (or ask them first).")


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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cupid", description="Cupid.js helpers")
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("state", help="run state: show, init, step, end, preflight, worktree, merge, paths, read")
    s.add_argument("sub", nargs="?", choices=["show", "next", "init", "step", "end", "lessons", "skip", "skills", "confirm",
                                              "preflight", "worktree", "merge", "rebase", "finalize", "paths", "read",
                                              "doctor", "settings", "models", "trust", "adapt", "recap",
                                              "cache", "compress", "nudge", "rollback", "migrate", "tokens"])
    s.add_argument("slug", nargs="?")
    s.add_argument("text", nargs="*")
    s.add_argument("--mode", choices=["think", "exec"])
    s.add_argument("--resume")
    s.add_argument("--status", default="stopped")
    s.add_argument("--reason")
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
    lk.set_defaults(fn=cmd_lock)

    vd = sp.add_parser("verdict", help="check a verdict file is valid and current")
    vd.add_argument("action", choices=["check", "run", "reuse", "fix"])
    vd.add_argument("file", nargs="?")
    vd.add_argument("--extra-try", action="store_true")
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

    a = ap.parse_args(argv)
    global _ARGS
    _ARGS = a
    if a.cmd == "state" and a.sub == "step":
        a.text = [x for x in [a.slug, *a.text] if x]
    if (getattr(a, "approved", None) or "").strip() and not (a.cmd == "state" and a.sub == "trust"):
        why = approval_problem(project_root(), a.approved)
        if why:
            die(why, 2)
    code = a.fn(a)
    if code == 0 and _leads_next(a):
        _print_next()
    return code


# Lead's helpers print the next step themselves, so Lead needs no extra `cupid state next` turn after each one.
# Every Lead turn re-reads its whole context, so a turn saved is the biggest saving there is.
LEAD_NEXT = {("lock", "verify"), ("verdict", "reuse"), ("state", "init"), ("state", "worktree"), ("state", "preflight"), ("state", "step"),
             ("state", "finalize"), ("state", "merge"), ("state", "rebase"), ("state", "skip"),
             ("state", "trust"), ("lock", "spec"), ("lock", "touch")}


def _leads_next(a) -> bool:
    return (a.cmd, getattr(a, "sub", None) or getattr(a, "what", None) or getattr(a, "action", None)) in LEAD_NEXT


def _print_next() -> None:
    try:
        root = project_root()
        nxt, _ = next_action(root, active_run(root))
        print(f"cupid next: {nxt}", file=sys.stderr)
    except Exception:  # a hint must never turn a finished command into a failure
        pass


if __name__ == "__main__":
    sys.exit(main())
