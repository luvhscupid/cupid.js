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
import urllib.error
import urllib.request
from pathlib import Path

VERDICTS = {"PASS", "FAIL", "SPEC_GAP", "BLOCKED"}
RESULTS = {"met", "not_met", "not_checkable"}
ROLES = {"brain", "work", "test", "digger"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SPEC_FIRST_LINE = "Requires /js:exec"

# Commands that never exercise a change (spec section 6: "never counts as proof").
TRIVIAL_CHECK = re.compile(
    r"""^\s*(
        true | : | exit(\s+0)? | echo(\s.*)? | printf(\s.*)? |
        python3?\s+-c\s+(['"]?)\s*(pass)?\s*\5 |
        node\s+-e\s+(['"])\s*\7
    )\s*;?\s*$""",
    re.VERBOSE,
)

# File names that only Cupid's roles write; outside Cupid's folders they are strays.
CUPID_FILE_NAMES = {
    "brief.md", "think.md", "spec.md", "tasks.md", "touch.txt", "skills.txt",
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


def data_dir() -> Path:
    for var in ("CUPID_DATA_DIR", "CLAUDE_PLUGIN_DATA"):
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser().resolve()
    return (Path.home() / ".claude" / "plugins" / "data" / "js").resolve()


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
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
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


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def out(obj) -> None:
    print(json.dumps(obj, indent=2))


def die(msg: str, code: int = 1):
    print(f"cupid: {msg}", file=sys.stderr)
    sys.exit(code)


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


def run_meta(rd: Path) -> dict:
    return read_json(rd / "run.json", {}) or {}


def save_meta(rd: Path, meta: dict) -> None:
    write_json(rd / "run.json", meta)


def render_state_md(root: Path) -> None:
    rd = active_run(root)
    lines = ["# Cupid.js state", ""]
    if rd:
        m = run_meta(rd)
        lines += [
            f"Active run: {m.get('id')} ({m.get('mode')})",
            f"Step: {m.get('step', '')}",
            f"Brief: runs/{m.get('id')}/brief.md",
            "",
            "## Verdicts",
        ]
        for task, v in sorted(latest_verdicts(rd).items()):
            data = read_json(v, {}) or {}
            lines.append(f"- {task} try {data.get('try')}: {data.get('verdict')}")
        alerts = rd / "alerts.md"
        if alerts.exists():
            lines += ["", "## Alerts", alerts.read_text(encoding="utf-8").strip()]
    else:
        lines.append("No active run.")
    (cupid_dir(root) / "state.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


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


def task_ids(rd: Path) -> list[str]:
    tf = rd / "tasks.md"
    if not tf.exists():
        return []
    return re.findall(r"^#+\s*(T\d+)\b", tf.read_text(encoding="utf-8"), flags=re.M)


def tree_dir(rd: Path, root: Path) -> Path:
    wt = rd / "wt"
    return wt if wt.exists() else root


# ---------------------------------------------------------------- cupid state


def cmd_state(a) -> int:
    root = project_root()
    sub = a.sub or "show"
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
    elif sub == "preflight":
        return state_preflight(root, rd)
    elif sub == "worktree":
        return state_worktree(root, rd, meta)
    elif sub == "merge":
        return state_merge(root, rd, meta)
    render_state_md(root)
    return 0


def state_init(root: Path, a) -> int:
    cd = ensure_cupid_dir(root)
    runs = cd / "runs"
    runs.mkdir(exist_ok=True)
    cur = active_run(root)
    if cur and cur.name != a.resume:
        die(f"run {cur.name} is still active; end it first with: cupid state end --status <status>")
    if a.resume:
        rd = runs / a.resume
        if not rd.is_dir():
            die(f"no run named {a.resume}")
        meta = run_meta(rd)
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
        meta = {"id": rid, "mode": a.mode or "think", "status": "active", "started": now(), "step": "brief"}
    save_meta(rd, meta)
    write_json(state_file(root), {"active": meta["id"]})
    render_state_md(root)
    print(rd)
    return 0


def state_preflight(root: Path, rd: Path) -> int:
    checks = []

    def add(name, ok, detail="", fix=""):
        checks.append({"name": name, "ok": ok, "detail": detail, "fix": fix})

    v = verify_spec(rd)
    add("spec hash", v["ok"], v["detail"], "" if v["ok"] else "re-freeze with cupid lock spec after Brain re-checks")
    dirty = _git(["status", "--porcelain"], cwd=root, check=False)
    add("git clean", dirty == "", dirty[:400], "" if not dirty else "commit or stash your changes first")
    lock = read_json(rd / "spec.lock", {}) or {}
    head = _git(["rev-parse", "HEAD"], cwd=root, check=False)
    fresh = not lock.get("head") or lock.get("head") == head
    add("spec fresh", fresh, "" if fresh else f"code moved from {lock.get('head', '')[:8]} to {head[:8]}",
        "" if fresh else "Brain re-checks the spec before Work starts")
    needed = []
    if (rd / "skills.txt").exists():
        needed = [s.strip() for s in (rd / "skills.txt").read_text(encoding="utf-8").splitlines() if s.strip()]
    reg = read_json(data_dir() / "skills" / "registry.json", {}) or {}
    missing = [s for s in needed if s not in reg]
    add("skills", not missing, ", ".join(missing), "" if not missing else "ask the user once, then /js:install")
    for tool, fix in (("codanna", "install Codanna, then re-run preflight"),
                      ("headroom", "install Headroom, then re-run preflight")):
        found = shutil.which(tool)
        add(tool, bool(found), found or "not on PATH", "" if found else fix)
    if (root / ".codanna").is_dir():
        ignored = _git(["check-ignore", ".codanna"], cwd=root, check=False)
        add("codanna index ignored", bool(ignored), "", "" if ignored else "add .codanna/ to .gitignore")
    ok = all(c["ok"] for c in checks)
    out({"ok": ok, "checks": checks})
    return 0 if ok else 1


def state_worktree(root: Path, rd: Path, meta: dict) -> int:
    wt = rd / "wt"
    if wt.exists():
        print(wt)
        return 0
    branch = f"cupid/{meta['id']}"
    base = _git(["rev-parse", "HEAD"], cwd=root)
    _git(["worktree", "add", "-b", branch, str(wt), base], cwd=root)
    meta.update(worktree=str(wt), branch=branch, base=base)
    save_meta(rd, meta)
    print(wt)
    return 0


def state_merge(root: Path, rd: Path, meta: dict) -> int:
    tasks = task_ids(rd) or sorted(latest_verdicts(rd))
    if not tasks:
        die("no tasks and no verdicts: nothing to merge")
    lv = latest_verdicts(rd)
    problems = []
    for t in tasks:
        if t not in lv:
            problems.append(f"{t}: no verdict")
            continue
        r = check_verdict(lv[t], rd, root)
        if r["status"] != "valid" or r["verdict"] != "PASS":
            problems.append(f"{t}: {r['verdict']} ({r['status']}: {'; '.join(r['reasons'])})")
    if problems:
        out({"merged": False, "problems": problems})
        return 1
    _git(["merge", "--no-ff", meta["branch"], "-m", f"cupid: merge run {meta['id']}"], cwd=root)
    _git(["worktree", "remove", str(rd / "wt")], cwd=root, check=False)
    meta["merged"] = now()
    save_meta(rd, meta)
    out({"merged": True, "branch": meta["branch"]})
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
    return {"ok": True, "detail": cur}


def accept_entries(rd: Path) -> list[str]:
    acc = rd / "accept"
    files = sorted(p for p in acc.rglob("*") if p.is_file())
    return [f"{sha256_file(p)}  {p.relative_to(acc).as_posix()}" for p in files]


def cmd_lock(a) -> int:
    root = project_root()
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
        lock = {"sha256": sha256_file(spec), "head": _git(["rev-parse", "HEAD"], cwd=root, check=False), "at": now()}
        write_json(rd / "spec.lock", lock)
        out(lock)
        return 0
    if a.what == "checks":
        lockf = rd / "accept.lock"
        if lockf.exists() and not a.force:
            die("checks are already locked; re-locking needs --force and is noted in the run log")
        checks = read_json(rd / "accept" / "checks.json")
        if not isinstance(checks, list) or not checks:
            die("accept/checks.json must be a non-empty list of {id, run}")
        for c in checks:
            if not isinstance(c, dict) or not c.get("id") or not c.get("run"):
                die(f"bad check entry: {c}")
            if TRIVIAL_CHECK.match(c["run"]):
                die(f"check {c['id']} doesn't exercise the change: {c['run']!r}")
        lockf.write_text("\n".join(accept_entries(rd)) + "\n", encoding="utf-8")
        meta = run_meta(rd)
        if a.force:
            meta.setdefault("log", []).append({"at": now(), "step": "checks re-locked with --force"})
        meta["accept_lock"] = sha256_file(lockf)
        save_meta(rd, meta)
        out({"accept_lock": meta["accept_lock"], "checks": len(checks)})
        return 0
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
        elif rel == g or rel.startswith(g + "/") or fnmatch.fnmatch(rel, g):
            return True
    return False


def check_verdict(path: Path, rd: Path, root: Path) -> dict:
    reasons: list[str] = []
    data = read_json(path)
    if not isinstance(data, dict):
        return {"file": str(path), "verdict": None, "status": "invalid", "reasons": ["not a JSON object"]}
    verdict = data.get("verdict")
    for key, typ in (("task", str), ("try", int), ("verdict", str), ("tree_hash", str), ("accept_lock", str),
                     ("criteria", list), ("diff_inside_touch_list", bool), ("missed", list), ("left_to_do", list)):
        if not isinstance(data.get(key), typ) or isinstance(data.get(key), bool) and typ is int:
            reasons.append(f"field {key} missing or not {typ.__name__}")
    if verdict not in VERDICTS:
        reasons.append(f"verdict must be one of {sorted(VERDICTS)}")

    acc = verify_accept(rd)
    if not acc["ok"]:
        reasons.append(acc["detail"])
    elif data.get("accept_lock") != acc["accept_lock"]:
        reasons.append("accept_lock doesn't match the current accept.lock")

    if verdict == "PASS" and not reasons:
        locked = {c.get("id"): c.get("run") for c in (read_json(rd / "accept" / "checks.json", []) or [])}
        crit = data["criteria"]
        if not crit:
            reasons.append("PASS with no criteria (empty evidence)")
        met = 0
        for c in crit:
            cid, res = c.get("id"), c.get("result")
            if res not in RESULTS:
                reasons.append(f"{cid}: result must be one of {sorted(RESULTS)}")
            elif res == "not_met":
                reasons.append(f"{cid}: not met")
            elif res == "not_checkable":
                if not c.get("why"):
                    reasons.append(f"{cid}: not_checkable needs a why")
            else:
                met += 1
                cmd = c.get("check", "")
                if not cmd or TRIVIAL_CHECK.match(cmd):
                    reasons.append(f"{cid}: check doesn't exercise the change: {cmd!r}")
                elif locked.get(cid) != cmd:
                    reasons.append(f"{cid}: check isn't the locked check for this criterion")
                if c.get("exit") != 0:
                    reasons.append(f"{cid}: met needs exit 0, got {c.get('exit')!r}")
        if crit and met == 0:
            reasons.append("PASS needs at least one met criterion")
        if data["missed"]:
            reasons.append("PASS with items in missed")
        if not data["diff_inside_touch_list"]:
            reasons.append("diff goes outside the touch list")
        base = run_meta(rd).get("base")
        td = tree_dir(rd, root)
        if base:
            changed = _git(["diff", "--name-only", base, "HEAD"], cwd=td, check=False).splitlines()
            outside = [f for f in changed if f and not in_touch_list(f, touch_globs(rd))]
            if outside:
                reasons.append(f"files changed outside the touch list: {', '.join(outside[:5])}")

    status = "invalid" if reasons else "valid"
    if not reasons:  # staleness: the verdict must match the code as it is now
        td = tree_dir(rd, root)
        cur = _git(["rev-parse", "HEAD^{tree}"], cwd=td, check=False)
        # Tracked changes only: running checks leaves build output (caches, bytecode) behind.
        dirty = _git(["status", "--porcelain", "--untracked-files=no"], cwd=td, check=False)
        if cur != data["tree_hash"]:
            status, reasons = "stale", [f"code changed since the verdict (tree {cur[:12]} vs {data['tree_hash'][:12]})"]
        elif dirty:
            status, reasons = "stale", ["uncommitted changes in the tree"]
    return {"file": str(path), "verdict": verdict, "status": status, "reasons": reasons}


def cmd_verdict(a) -> int:
    root = project_root()
    rd = active_run(root)
    if a.file:
        p = Path(a.file).resolve()
        rd = rd or p.parent.parent
        files = [p]
    else:
        if not rd:
            die("no active run")
        files = list(latest_verdicts(rd).values())
        if not files:
            out({"ok": False, "results": [], "detail": "no verdict files: not verified"})
            return 1
    results = [check_verdict(f, rd, root) for f in files]
    ok = all(r["status"] == "valid" for r in results)
    out({"ok": ok, "results": results})
    return 0 if ok else 1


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
            dirnames[:] = [d for d in dirnames if d != "wt"]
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
    moved = []
    if a.apply and strays:  # duplicates are only flagged: run folders may legitimately repeat a file
        trash = data_dir() / "trash" / now().replace(":", "")
        trash.mkdir(parents=True, exist_ok=True)
        notes = []
        for p, why in [(s, "stray Cupid file outside Cupid's folders") for s in strays]:
            dest = trash / f"{len(moved):03d}-{p.name}"
            shutil.move(str(p), dest)
            moved.append(str(p))
            notes.append(f"{dest.name}: {p} ({why})")
        (trash / "notes.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    out({"strays": [str(s) for s in strays], "duplicates": [[str(d), str(o)] for d, o in dupes],
         "empty_folders": [str(e) for e in empty], "moved_to_trash": moved})
    return 0


# ---------------------------------------------------------------- cupid local

TINY_JOBS = {
    "summarise": "Summarise the text below in at most 5 lines. Plain words, no preamble.",
    "classify": "Classify the log text below as one of: error, warning, info. Answer with the one word, then one line why.",
    "sort": "Sort the findings below from major to minor. Keep each line exactly as written.",
    "check-folder": "The text below is a file listing and a set of folder rules. List every file that breaks a rule, one per line, or 'none'.",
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


def cmd_local(a) -> int:
    if a.job not in TINY_JOBS:
        die(f"tiny jobs only: {', '.join(TINY_JOBS)}", 2)
    text = Path(a.input).read_text(encoding="utf-8") if a.input != "-" else sys.stdin.read()
    key = sha256_bytes(f"{a.job}\n{text}".encode())
    cache = data_dir() / "cache" / "local" / f"{key}.txt"
    dest = Path(a.output) if a.output else cache
    if cache.exists():  # same job, same content hash: reuse, never stale
        if dest != cache:
            dest.write_text(cache.read_text(encoding="utf-8"), encoding="utf-8")
        print(dest)
        return 0
    cfg, answer, source = local_config(), None, None
    if cfg["enabled"]:
        try:
            req = urllib.request.Request(cfg["url"].rstrip("/") + "/tiny",
                                         data=json.dumps({"job": a.job, "text": text}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=cfg["timeout"]) as r:
                answer, source = json.loads(r.read().decode()).get("answer"), "local"
            if not answer:
                raise ValueError("empty answer")
        except (urllib.error.URLError, OSError, ValueError) as e:
            log_line("local.log", f"fallback to haiku: local service failed ({e.__class__.__name__}: {e})")
    else:
        log_line("local.log", "fallback to haiku: local model switched off")
    if answer is None:
        # Plain `claude -p`, not --bare: --bare doesn't use the OAuth sign-in (Stage 0 finding).
        claude = os.environ.get("CUPID_CLAUDE_BIN", "claude")
        r = subprocess.run([claude, "-p", "--model", "haiku", TINY_JOBS[a.job]],
                           input=text, capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            die(f"haiku fallback failed: {r.stderr.strip()[:300]}")
        answer, source = r.stdout.strip(), "haiku"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(answer + "\n", encoding="utf-8")
    if dest != cache:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(answer + "\n", encoding="utf-8")
    log_line("local.log", f"{a.job} answered by {source}")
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
    t = event.get("agent_type") or ""
    r = t.split(":")[-1]
    return r if r in ROLES else None


def block(msg: str) -> int:
    print(f"Cupid.js: {msg}", file=sys.stderr)
    return 2


def hook_main_edit(event: dict, root: Path) -> int:
    """I5: while a run is active, the main session (Lead) edits only inside .cupid/, never a run's worktree."""
    if event.get("agent_id") or event.get("tool_name") not in EDIT_TOOLS:
        return 0
    if not active_run(root):
        return 0
    target = hook_target(event)
    if target and in_cupid_folders(target, root):
        return 0
    return block(f"Lead can't edit project code during a run (I5). {target} is outside .cupid/. "
                 "Send the change to Work as a task instead.")


def hook_role_scope(event: dict, root: Path) -> int:
    """I4 and scope: Work edits only touch-list paths in its worktree; other roles write only in .cupid/."""
    role = role_of(event)
    if not role or event.get("tool_name") not in EDIT_TOOLS:
        return 0
    target = hook_target(event)
    if not target:
        return 0
    rd = active_run(root)
    if role != "work":
        if target and is_inside(target, cupid_dir(root)) and in_cupid_folders(target, root):
            if rd and role != "test" and is_inside(target, rd / "accept"):
                return block("only Test writes acceptance checks (I4).")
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


def hook_verdict_shape(event: dict, root: Path) -> int:
    """I3: when Test stops, check its verdict files; tell Lead through the run's alerts if any is invalid."""
    if role_of(event) != "test":
        return 0
    rd = active_run(root)
    if not rd:
        return 0
    bad = []
    for task, f in latest_verdicts(rd).items():
        r = check_verdict(f, rd, root)
        if r["status"] != "valid":
            bad.append(f"{f.name}: {r['status']}: {'; '.join(r['reasons'])}")
    if bad:
        with (rd / "alerts.md").open("a", encoding="utf-8") as fh:
            for b in bad:
                fh.write(f"- {now()} invalid verdict {b}\n")
        render_state_md(root)
        print(json.dumps({"systemMessage": "Cupid.js: Test left an invalid verdict. " + " | ".join(bad)}))
    return 0


HOOKS = {
    "main-edit": hook_main_edit,
    "role-scope": hook_role_scope,
    "folders": hook_folders,
    "verdict-shape": hook_verdict_shape,
}


def cmd_hook(a) -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0  # never break the session on a malformed event
    root = project_root(Path(event["cwd"]) if event.get("cwd") else None)
    # evo:begin (private build only; tools/release.py cuts this block)
    if a.name == "evo-record":
        import cupid_evo
        return cupid_evo.record(root, data_dir())
    # evo:end
    fn = HOOKS.get(a.name)
    return fn(event, root) if fn else 0


# ---------------------------------------------------------------- main


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cupid", description="Cupid.js helpers")
    sp = ap.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("state", help="run state: show, init, step, end, preflight, worktree, merge, paths, read")
    s.add_argument("sub", nargs="?", choices=["show", "init", "step", "end", "preflight", "worktree", "merge",
                                              "paths", "read"])
    s.add_argument("slug", nargs="?")
    s.add_argument("text", nargs="*")
    s.add_argument("--mode", choices=["think", "exec"])
    s.add_argument("--resume")
    s.add_argument("--status", default="stopped")
    s.set_defaults(fn=cmd_state)

    lk = sp.add_parser("lock", help="freeze the spec or lock the acceptance checks")
    lk.add_argument("what", choices=["spec", "checks", "verify"])
    lk.add_argument("--verify", action="store_true")
    lk.add_argument("--force", action="store_true")
    lk.set_defaults(fn=cmd_lock)

    vd = sp.add_parser("verdict", help="check a verdict file is valid and current")
    vd.add_argument("action", choices=["check"])
    vd.add_argument("file", nargs="?")
    vd.set_defaults(fn=cmd_verdict)

    td = sp.add_parser("tidy", help="flag stray files, duplicates and empty folders")
    td.add_argument("--apply", action="store_true", help="move stray Cupid files to Cupid's trash")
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
    if a.cmd == "state" and a.sub == "step":
        a.text = [x for x in [a.slug, *a.text] if x]
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
