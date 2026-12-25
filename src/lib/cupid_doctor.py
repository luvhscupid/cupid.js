"""Cupid.js /js:doctor: health check, settings, trusted folders, Auto-Adapt and the run recap (spec 4.6).

Standard library only. Called from `cupid state <doctor|settings|models|trust|adapt|recap>`, so doctor adds no
hook and no helper. Everything here is mechanical: no model judges anything.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cupid_cli as C

ROLES = ("brain", "work", "test", "digger")
AUTO_MODELS = {"brain": "opus:high", "work": "haiku:medium", "test": "haiku:medium", "digger": "haiku:low"}
# Auto's table (0.4.6, from the 0.4.5 PC runs); Brain keeps Opus for /js:think only. A model the user sets always wins.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODEL_RE = re.compile(r"^(haiku|sonnet|opus|fable|inherit|claude-[a-z0-9.-]+)$")
DEFAULTS = {"models": {r: "auto" for r in ROLES}, "auto_adapt": False, "compress": True, "workspace": None,
            "allow_agents": [], "check_env": [], "sandbox": False,
            "handoff_format": "auto", "write_less": True}
GLOBAL_ONLY = ("trusted", "home")
OFFER_AFTER, OFFER_EVERY, OFFER_GAP_HOURS, MAX_DECLINES = 3, 10, 12, 2
# A preference may shape how Lead talks and Brain plans. It may never touch a protection.
GUARDED = re.compile(
    r"\b(skip\w*|disabl\w*|bypass\w*|ignor\w*|loosen\w*|forc\w*|turn(ed|s|ing)? off|without (a |the )?(tests?|checks?|"
    r"verdicts?|review|approval|lock)|no (tests?|checks?|verdicts?|review|lock)|checks?|verdicts?|evidence|locks?|"
    r"red-first|touch[ -]?list|approv\w*|confirm\w*|invariants?|I[1-8]|merge without|amend|reset|rebase|"
    r"auto-?merge|self-?grad\w*|pass(es)? anyway)\b", re.I)
TOOLS = {
    "codanna": {"what": "code index every role reads through (required)", "bin": "codanna", "version": ["--version"],
                "install": {"brew": "brew install codanna",
                            "unix": "curl -fsSL --proto '=https' --tlsv1.2 https://install.codanna.sh | sh",
                            "windows": None},
                "guide": "on Windows: `cargo install codanna --locked` if Rust is installed, otherwise the PowerShell "
                         "installer in Codanna's installation guide (docs.codanna.sh)"},
    "context-mode": {"what": "keeps big tool output out of context (required)", "bin": "context-mode",
                     "version": ["--version"],
                     "install": {"any": "claude plugin marketplace add mksglu/context-mode && "
                                        "claude plugin install context-mode@context-mode"},
                     "guide": "needs Node.js 24.15 or newer; then /reload-plugins or a restart"},
    "ponytail": {"what": "skill that simplifies how Work writes code (optional)", "skill": "ponytail",
                 "install": {}, "guide": "add it with /js:install <its source>"},
}


# ---------------------------------------------------------------- settings

def home() -> Path:
    return C.data_dir()


def global_file() -> Path:
    return C.base_data_dir() / "settings.json"


def project_file(root: Path) -> Path:
    return C.cupid_dir(root) / "settings.json"


def load(path: Path) -> dict:
    return C.read_json(path, {}) or {}


def merged(root: Path) -> tuple[dict, dict]:
    """Effective settings and the source of each top-level value: default < global < project."""
    eff, src = json.loads(json.dumps(DEFAULTS)), {k: "default" for k in DEFAULTS}
    for name, data in (("global", load(global_file())), ("project", load(project_file(root)))):
        for k, v in data.items():
            if name == "project" and k in GLOBAL_ONLY:
                continue
            if k == "models" and isinstance(v, dict):
                for role, val in v.items():
                    if role in ROLES:
                        eff["models"][role] = val
                        src[f"models.{role}"] = name
            else:
                eff[k], src[k] = v, name
    eff.setdefault("trusted", [])
    eff["home"] = str(home())
    return eff, src


def parse_model(val: str, where: str = "") -> tuple[str, str | None]:
    """A model setting: `model[:effort]` or auto. `where` names the role and the file a hand-typed value came from,
    so a mistake in settings.json says where to fix it."""
    at = f" (models.{where})" if where else ""
    if val == "auto":
        return "auto", None
    model, _, effort = str(val).partition(":")
    if not MODEL_RE.match(model):
        C.die(f"unknown model {model!r}{at}: use haiku, sonnet, opus, fable, inherit, a full claude-... id, or auto")
    if effort and effort not in EFFORTS:
        C.die(f"unknown effort {effort!r}{at}: use one of {', '.join(EFFORTS)}")
    return model, effort or None


def set_value(root: Path, key: str, value: str, project: bool) -> dict:
    if key in GLOBAL_ONLY and project:
        C.die(f"{key} is a global setting; set it without --project")
    path = project_file(root) if project else global_file()
    if project:
        C.ensure_cupid_dir(root)
    if key.startswith("models."):
        role = key.split(".", 1)[1]
        if role not in ROLES:
            C.die(f"no role {role!r}: roles are {', '.join(ROLES)} (Lead uses the session's /model)")
        parse_model(value)
        C.update_json(path, lambda d: d.setdefault("models", {}).__setitem__(role, value))
    elif key == "auto_adapt":
        if value not in ("on", "off", "true", "false"):
            C.die("auto_adapt is on or off")
        C.update_json(path, lambda d: d.__setitem__("auto_adapt", value in ("on", "true")))
    elif key == "sandbox":  # opt-in: expect Claude Code's Bash sandbox around every shell command of the run
        if value not in ("on", "off", "true", "false"):
            C.die("sandbox is on or off")
        C.update_json(path, lambda d: d.__setitem__("sandbox", value in ("on", "true")))
    elif key == "handoff_format":  # how roles write reports to each other; Lead always talks to the user in English
        if value not in C.HANDOFF_FORMATS:
            C.die(f"handoff_format is one of: {', '.join(C.HANDOFF_FORMATS)}")
        C.update_json(path, lambda d: d.__setitem__("handoff_format", value))
    elif key == "write_less":  # the 4-step write-less checklist in Work's task packet (on until a PC A/B says otherwise)
        if value not in ("on", "off", "true", "false"):
            C.die("write_less is on or off")
        C.update_json(path, lambda d: d.__setitem__("write_less", value in ("on", "true")))
    elif key == "compress":  # on by default (spec 9.5): Work gets a cut view of failing output, full copy kept
        if value not in ("on", "off", "true", "false"):
            C.die("compress is on or off")
        C.update_json(path, lambda d: d.__setitem__("compress", value in ("on", "true")))
    elif key == "workspace":
        ws = Path(value).expanduser().resolve()
        C.update_json(path, lambda d: d.__setitem__("workspace", str(ws)))
    elif key == "home":
        return move_home(value)
    elif key == "allow_agents":  # other subagents allowed to write in the project during a run (default: none)
        names = [] if value.strip().lower() in ("none", "") else [x.strip() for x in value.split(",") if x.strip()]
        C.update_json(path, lambda d: d.__setitem__("allow_agents", names))
    elif key == "check_env":  # extra variables checks may see (NAME, PREFIX_*, or * for all); default: the allowlist
        names = [] if value.strip().lower() in ("none", "") else [x.strip() for x in value.split(",") if x.strip()]
        bad = [n for n in names if not re.fullmatch(r"\*|[A-Za-z_][A-Za-z0-9_()]*\*?", n)]
        if bad:
            C.die(f"not a variable name: {', '.join(bad)}")
        C.update_json(path, lambda d: d.__setitem__("check_env", names))
    else:
        C.die(f"unknown setting {key!r}: models.<role>, auto_adapt, compress, workspace, home, allow_agents, check_env, "
              "sandbox, handoff_format or write_less")
    return merged(root)[0]


def move_home(value: str) -> dict:
    """Point the home at a new folder, copying what's there. The old copy stays (trash, never delete)."""
    old, new = home(), Path(value).expanduser().resolve()
    if new == old:
        return {"home": str(new), "moved": False}
    if C.is_inside(new, old):
        C.die("the new home can't be inside the current one")
    new.mkdir(parents=True, exist_ok=True)
    if old.is_dir():
        for item in old.iterdir():
            if item.name in ("settings.json", "settings.json.lock"):  # lock files (`C.locked`) belong to their folder
                continue
            dest = new / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.json.lock", "*.jsonl.lock"))
            elif not dest.exists():
                shutil.copy2(item, dest)
    C.update_json(global_file(), lambda d: d.__setitem__("home", str(new)))
    return {"home": str(new), "moved": True, "old_copy_left_at": str(old)}


def models(root: Path) -> dict:
    eff, src = merged(root)
    rows = {}
    for role in ROLES:
        val = eff["models"].get(role, "auto")
        auto = val == "auto"
        source = src.get(f"models.{role}", "default")
        f = {"global": global_file(), "project": project_file(root)}.get(source)
        model, effort = parse_model(AUTO_MODELS[role] if auto else val, f"{role} in {f}" if f else role)
        rows[role] = {"model": model, "effort": effort, "auto": auto, "source": src.get(f"models.{role}", "default")}
        if role == "brain" and auto:  # what each command really starts Brain with
            rows[role]["by_command"] = {"/js:think": f"{model}:{effort}", "/js:exec micro-spec": ":".join(C.MICRO_BRAIN)}
    return {"lead": "the session's model (/model): your own agent, the one you talk to, watching the roles",
            "roles": rows,
            "note": "pass 'model' and 'effort' when starting the subagent (the Agent tool takes both per call). "
                    "With auto, /js:exec runs on Haiku: Brain's micro-spec, Work and Test, with Work and Test on "
                    "sonnet:medium when Brain sized a task large. /js:think's Brain keeps opus:high."}


# ---------------------------------------------------------------- trusted folders

def trusted() -> list[str]:
    return list(load(global_file()).get("trusted", []))


def is_trusted(root: Path) -> bool:
    return any(C.is_inside(root.resolve(), Path(t)) for t in trusted())


def trust(action: str, path: str | None, approved: str | None) -> dict:
    if action == "list":
        return {"trusted": trusted()}
    if not path:
        C.die(f"give a folder: cupid state trust {action} <folder>")
    p = str(Path(path).expanduser().resolve())
    if action == "add":
        if not approved:
            C.die('adding a trusted folder needs the user\'s yes: --approved "<their words>"')
        C.update_json(global_file(), lambda d: d.setdefault("trusted", []).append(p)
                      if p not in d.get("trusted", []) else None)
        C.update_json(global_file(), lambda d: d.setdefault("trust_log", []).append(
            {"at": C.now(), "add": p, "approved": approved}))
    elif action == "remove":
        C.update_json(global_file(), lambda d: d.__setitem__("trusted", [x for x in d.get("trusted", []) if x != p]))
    else:
        C.die("trust actions: list, add, remove")
    return {"trusted": trusted(), "note": "removing a folder never deletes its .cupid/ data" if action == "remove" else ""}


# ---------------------------------------------------------------- Auto-Adapt

def prefs_file(root: Path, project: bool) -> Path:
    return C.cupid_dir(root) / "prefs.md" if project else home() / "adapt" / "prefs.md"


def read_prefs(path: Path) -> list[dict]:
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"- \[(P\d+)\] (.*) \(source: (.*), (\S+)\)$", line)
            if m:
                rows.append({"id": m[1], "text": m[2], "source": m[3], "at": m[4]})
    return rows


PREF_CAP, PREF_CHARS = 10, 800  # what reaches Lead and Brain stays short: the newest ten, 800 characters at most
PREF_MAX = 200  # one preference: a sentence or two


def active_prefs(root: Path) -> list[str]:
    """The preferences Lead and Brain follow (0.7.3): with Auto-Adapt on, the project's then the global ones, newest
    first, each filtered again (a line edited by hand that names a protection is dropped), capped. Off: none."""
    if not merged(root)[0].get("auto_adapt"):
        return []
    out, size = [], 0
    for path in (prefs_file(root, True), prefs_file(root, False)):
        for r in reversed(read_prefs(path)):
            t = r["text"]
            if GUARDED.search(t) or t in out or len(t) > PREF_MAX:
                continue  # 0.8.0: one over-long line (edited by hand) is skipped, not every older one with it
            if len(out) >= PREF_CAP or size + len(t) > PREF_CHARS:
                return out
            out.append(t)
            size += len(t)
    return out


def prefs_snapshot(root: Path, rd: Path) -> list[str]:
    """Write the run's prefs.md for Brain (or remove it when Auto-Adapt is off), and return the list for Lead."""
    prefs, f = active_prefs(root), rd / "prefs.md"
    if prefs:
        C.write_text_atomic(f, "# The user's preferences (Auto-Adapt)\nHow they like things done. Follow them in "
                               "how you talk and plan. They never change a check, verdict, lock, approval or "
                               "step.\n\n" + "".join(f"- {t}\n" for t in prefs))
    elif f.exists():
        f.unlink()
    return prefs


def write_prefs(path: Path, rows: list[dict]) -> None:
    body = "".join(f"- [{r['id']}] {r['text']} (source: {r['source']}, {r['at']})\n" for r in rows)
    C.write_text_atomic(path, "# Cupid.js preferences (Auto-Adapt). Delete any line to drop it.\n\n" + body)


def offers_file() -> Path:
    return home() / "adapt" / "offers.json"


def adapt(root: Path, action: str, text: str, source: str | None, project: bool) -> dict:
    eff, _ = merged(root)
    path = prefs_file(root, project)
    if action in ("on", "off"):
        set_value(root, "auto_adapt", action, project)
        if action == "on":
            C.update_json(offers_file(), lambda d: d.__setitem__("accepted", C.now()))
        return {"auto_adapt": action == "on"}
    if action == "decline":
        d = C.update_json(offers_file(), lambda d: d.__setitem__("declines", d.get("declines", 0) + 1))
        return {"declines": d["declines"], "offers_stopped": d["declines"] >= MAX_DECLINES}
    if action == "list":
        return {"auto_adapt": eff["auto_adapt"], "global": read_prefs(prefs_file(root, False)),
                "project": read_prefs(prefs_file(root, True))}
    if action == "add":
        if not eff["auto_adapt"]:
            C.die("Auto-Adapt is off; turn it on first, on the user's word: cupid state adapt on")
        if not text.strip():
            C.die('give the preference: cupid state adapt add "<preference>" --reason "<where it came from>"')
        if len(text.strip()) > PREF_MAX:
            C.die(f"a preference is a sentence or two ({len(text.strip())} characters; at most {PREF_MAX}): split it, "
                  "or keep the part the user said")
        hit = GUARDED.search(text)
        if hit:
            C.die(f"refused: a preference can't touch a protection ({hit.group(0)!r}). Preferences shape how Lead "
                  "talks and Brain plans; checks, verdicts, locks, approvals and the invariants never change")
        rows = read_prefs(path)
        n = max([int(r["id"][1:]) for r in rows] + [0]) + 1
        rows.append({"id": f"P{n}", "text": " ".join(text.split()), "source": " ".join((source or "the user").split()),
                     "at": C.now()[:10]})
        path.parent.mkdir(parents=True, exist_ok=True)
        write_prefs(path, rows)
        return {"added": f"P{n}", "file": str(path), "announce": f"Noted for next time: {rows[-1]['text']}"}
    if action == "remove":
        rows = read_prefs(path)
        keep = [r for r in rows if r["id"] != text.strip()]
        if len(keep) == len(rows):
            C.die(f"no preference {text.strip()!r} in {path}")
        write_prefs(path, keep)
        return {"removed": text.strip(), "file": str(path)}
    C.die("adapt actions: on, off, list, add, remove, decline")


def offer_check(root: Path, finished: bool) -> bool:
    """Count a finished run and say whether Lead should offer Auto-Adapt now (spec 4.6, fixed rule)."""
    if not finished:
        return False
    eff, _ = merged(root)
    out = {"offer": False}

    def change(d):
        d["finished_runs"] = d.get("finished_runs", 0) + 1
        n, last = d["finished_runs"], d.get("last_offer_run")
        gap_ok = time.time() - d.get("last_offer_ts", 0) >= OFFER_GAP_HOURS * 3600
        if (not eff["auto_adapt"] and d.get("declines", 0) < MAX_DECLINES and n >= OFFER_AFTER
                and (last is None or n - last >= OFFER_EVERY) and gap_ok):
            d.update(last_offer_run=n, last_offer_ts=time.time(), offers=d.get("offers", 0) + 1)
            out["offer"] = True
    C.update_json(offers_file(), change)
    return out["offer"]


# ---------------------------------------------------------------- recap

def write_recap(root: Path, rd: Path, meta: dict) -> Path:
    spec = rd / "spec.md"
    title = ""
    if spec.exists():
        m = re.search(r"^# (.+)$", spec.read_text(encoding="utf-8"), re.M)
        title = m[1].strip() if m else ""
    title = title or meta.get("id", rd.name).split("-", 1)[-1].replace("-", " ")
    fails, passes = {}, set()
    for v in sorted((rd / "verdict").glob("*.json")) if (rd / "verdict").is_dir() else []:
        data = C.read_json(v, {}) or {}
        task, verdict = str(data.get("task", "")), data.get("verdict")
        if verdict == "FAIL" and task:
            fails[task] = fails.get(task, 0) + 1
        elif verdict == "PASS" and task:
            passes.add(task)
    status, mode = meta.get("status"), meta.get("mode")
    if mode == "think":
        lines = [f"We thought through {title}." + (" The spec is saved for later." if status == "saved" else "")]
    else:
        lines = [f"We {'built' if status == 'passed' else 'worked on'} {title}."]
        for task, n in sorted(fails.items()):
            fixed = " and Work fixed it" if task in passes else ", and it isn't fixed yet"
            lines.append(f"Test caught {n} failing {'try' if n == 1 else 'tries'} on {task}{fixed}.")
        if "RUN" in passes:
            lines.append("The locked checks passed" + (", and it's merged." if meta.get("merged") else "."))
            gaps = C.untested(rd, rd.parent.parent.parent)  # rd is <project>/.cupid/runs/<run>
            if gaps and gaps["manual"]:
                lines.append("Not tested for real yet (yours to check): " +
                             ", ".join(f"{m['id']} ({m['why']})" for m in gaps["manual"][:4]) + ".")
            if gaps and gaps["unread"]:
                lines.append("Never loaded by anything: " + ", ".join(gaps["unread"][:4]) + ".")
            setup = C.setup_line(rd, meta) if meta.get("merged") else None  # 0.7.0: built is not set up
            if setup:
                lines.append(setup)
        elif status in ("failed", "stopped", "abandoned"):
            lines.append(f"The run ended {status}; the lessons list says what to change next time.")
        import cupid_cache
        less = cupid_cache.saved_line(rd)
        if less:
            lines.append(less)
        skips = C.degraded(meta, rd)
        if skips:
            lines.append("Degraded guarantees: " + "; ".join(skips))
    path = rd / "recap.md"
    C.write_text_atomic(path, " ".join(lines) + "\n")
    C.update_json(C.cupid_dir(root) / "recap.json", lambda d: d.update(unseen=rd.name, at=C.now()))
    return path


def unseen_recap(root: Path) -> str | None:
    d = C.read_json(C.cupid_dir(root) / "recap.json", {}) or {}
    return d.get("unseen")


def recap(root: Path, seen: bool) -> dict:
    rid = unseen_recap(root)
    if seen:
        C.update_json(C.cupid_dir(root) / "recap.json", lambda d: d.update(unseen=None, seen_at=C.now()))
        return {"seen": rid}
    if not rid:
        return {"recap": None}
    p = C.cupid_dir(root) / "runs" / rid / "recap.md"
    return {"run": rid, "recap": p.read_text(encoding="utf-8").strip() if p.exists() else None}


# ---------------------------------------------------------------- doctor

def _line(name, status, detail="", fix="", value=None, step=None):
    """One health row. value: the short text the aligned row shows (detail when short); step: what to do first, for
    the Next line (the fix's first sentence when not given). detail and fix stay whole for --json and the pane."""
    return {"name": name, "status": status, "detail": detail, "fix": fix,
            "value": detail if value is None else value, "step": step if step is not None else _first(fix)}


def _first(text: str) -> str:
    m = re.match(r"(.+?[.;])(\s|$)", text or "")
    return (m[1] if m else (text or "")).rstrip(".;")


def _short(text, width: int = 44, middle: bool = True) -> str:
    """Fit text in width. A path is cut in the middle, so its start and its last folder stay readable; prose (middle
    False) is cut at a word."""
    text = " ".join(str(text).split())
    if len(text) <= width:
        return text
    if not middle:
        return text[: width - 3].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    keep = width - 3
    return text[: keep - keep // 2] + "..." + text[len(text) - keep // 2:]


def _version(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        return (r.stdout or r.stderr).strip().splitlines()[0][:80] if (r.stdout or r.stderr).strip() else ""
    except (OSError, subprocess.SubprocessError):
        return ""


MIN_CLAUDE_CODE = (2, 1, 296)  # the oldest with every field Cupid.js uses (autoCompactWindow in an agent file)


def _claude_settings(root: Path) -> list[dict]:
    """Claude Code's settings files that can hold sandbox settings: user, project, project local."""
    home_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    files = [home_dir / "settings.json", root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"]
    return [C.read_json(f, {}) or {} for f in files if f.is_file()]


def sandbox_row(root: Path) -> dict:
    """With the sandbox setting on: Claude Code's Bash sandbox (from its docs: macOS, Linux and WSL2 only; it covers
    every shell command of the session, subagents included) must be enabled, and Cupid's data folder must be in
    sandbox.filesystem.allowWrite, since the helper writes the seal and settings there. Doctor never edits them."""
    if not merged(root)[0].get("sandbox"):
        return _line("sandbox", "ok", "off (opt-in: cupid state settings set sandbox on --project); runs as before", "",
                     value="off")
    if os.name == "nt":
        return _line("sandbox", "broken", "Claude Code's Bash sandbox doesn't run on native Windows",
                     "run Claude Code in WSL2 to use it, or: cupid state settings set sandbox off --project",
                     value="on, but not on native Windows")
    sb = {}
    for cfg in _claude_settings(root):
        part = cfg.get("sandbox")
        if isinstance(part, dict):
            sb = {**sb, **part, "filesystem": {**sb.get("filesystem", {}), **(part.get("filesystem") or {})}}
    data = str(C.data_dir())
    want = {"sandbox": {"enabled": True, "filesystem": {"allowWrite": [data]}}}
    if not sb.get("enabled"):
        return _line("sandbox", "missing", "Claude Code's Bash sandbox isn't enabled", value="on, but not enabled",
                     fix="run /sandbox in Claude Code, or add to ~/.claude/settings.json: " + json.dumps(want))
    allowed = [str(Path(str(x)).expanduser()) for x in (sb.get("filesystem") or {}).get("allowWrite", [])]
    if not any(Path(data) == Path(a) or str(Path(data)).startswith(str(Path(a)) + os.sep) for a in allowed):
        return _line("sandbox", "missing", "the sandbox is on but can't write Cupid's data folder (the seal lives there)",
                     value="on, can't write the data folder",
                     fix=f"add it to sandbox.filesystem.allowWrite in ~/.claude/settings.json: {json.dumps(want)}")
    return _line("sandbox", "ok", f"Claude Code's Bash sandbox is on; Cupid's data folder is writable ({data})", "",
                 value="on")


def claude_version_row() -> dict:
    exe = shutil.which("claude")
    if not exe:
        return _line("claude code", "ok", "version not checked (claude isn't on PATH here)", "", value="not checked")
    cmd = ["cmd", "/c", exe, "--version"] if exe.lower().endswith((".cmd", ".bat")) else [exe, "--version"]
    text = _version(cmd)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not m:
        return _line("claude code", "ok", f"version not read ({text or 'no output'})", "", value="version not read")
    have = tuple(int(x) for x in m.groups())
    want = ".".join(map(str, MIN_CLAUDE_CODE))
    if have < MIN_CLAUDE_CODE:
        return _line("claude code", "broken", f"{m.group(0)}, older than {want}", value=f"{m.group(0)} (needs {want})",
                     fix="update Claude Code (claude update); older versions miss settings Cupid.js's agents use")
    return _line("claude code", "ok", f"{m.group(0)} (needs {want} or newer)", "", value=m.group(0))


def is_windows() -> bool:
    return os.name == "nt" or sys.platform.startswith(("win", "cygwin", "msys"))


def plugin_version() -> str:
    p = Path(__file__).resolve().parent.parent / ".claude-plugin" / "plugin.json"
    return str((C.read_json(p, {}) or {}).get("version", "unknown"))


def health(root: Path) -> list[dict]:
    rows = [_line("cupid.js", "ok", f"version {plugin_version()} ({Path(__file__).resolve().parent.parent})", "",
                  value=plugin_version())]
    v = sys.version_info
    rows.append(_line("python", "ok" if v >= (3, 9) else "broken", f"{v.major}.{v.minor}.{v.micro}",
                      "" if v >= (3, 9) else "install Python 3.9 or newer"))
    git = shutil.which("git")
    gv = _version(["git", "--version"]) if git else ""
    rows.append(_line("git", "ok" if git else "missing", gv, "" if git else "install git",
                      value=gv.replace("git version ", "") if git else "not found"))
    if is_windows():
        bash = C.check_shell()  # never System32's bash.exe (WSL), which checks must not run in
        rows.append(_line("git bash", "ok" if bash else "missing", bash or "",
                          "" if bash else "install Git for Windows; Claude Code runs hooks and Cupid.js runs checks "
                                          "through Git Bash", value=bash or "not found"))
    rows.append(claude_version_row())
    seen = C.read_json(home() / "hooks-seen.json", {}) or {}
    if not seen:  # hooks also leave tokens in a run: proof they fire even if their timestamp went elsewhere
        runs = sorted((C.cupid_dir(root) / "runs").glob("*/tokens.json")) if C.cupid_dir(root).is_dir() else []
        if runs:
            seen = {"subagent-stop": f"(tokens recorded in run {runs[-1].parent.name})"}
    rows.append(hooks_row(seen))
    h = home()
    try:
        h.mkdir(parents=True, exist_ok=True)
        probe = h / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        rows.append(_line("home", "ok", str(h) + ("" if h == C.base_data_dir() else f" (data folder {C.base_data_dir()})"),
                          value=str(h)))
    except OSError as e:
        rows.append(_line("home", "broken", f"{h}: {e}", "pick a writable home: cupid state settings set home <folder>",
                          value=f"not writable: {h}"))
    for t in ("codanna", "context-mode"):
        found = C.find_tool(TOOLS[t]["bin"])
        rows.append(_line(t, "ok" if found else "missing", found or "not on PATH or installed as a plugin",
                          "" if found else tool_fix(t), value="found" if found else "not found",
                          step="" if found else f"install {t}"))
        if t == "codanna" and found:  # 0.6.1: an index from a parent folder reads other (maybe deleted) files
            st, what, fix = C.codanna_index(root)
            rows.append(_line("codanna index", st, what + ("" if st == "ok" else
                              "; two chats serving one index can also fail to connect"),
                              fix, value="this project" if st == "ok" else st))
    rows.append(commit_permission_row(root))
    rows.append(trusted_row(root))
    allow = merged(root)[0].get("allow_agents") or []
    rows.append(sandbox_row(root))
    fmt = merged(root)[0].get("handoff_format") or "auto"
    rows.append(_line("handoff format", "ok", f"{fmt}: how Work reports to the helper and Test"
                      + (" (auto: the role file's key: value lines)" if fmt == "auto" else "")
                      + "; Lead always talks to you in English", "", value=fmt))
    env = merged(root)[0].get("check_env") or []
    rows.append(_line("check env", "ok", ("checks also see: " + ", ".join(env)) if env else
                      "checks see a short allowlist of variables, not your whole environment "
                      "(cupid state settings set check_env NAME,PREFIX_*)", "",
                      value=", ".join(env) if env else "short allowlist"))
    rows.append(_line("other agents", "ok", ("allowed to write during a run: " + ", ".join(allow)) if allow else
                      "none may write in the project during a run (cupid state settings set allow_agents <type>)", "",
                      value=", ".join(allow) if allow else "none may write during a run"))
    return rows


def hooks_row(seen: dict) -> dict:
    """Every hook Cupid.js has, seen or not, so a hook that never fired shows instead of going missing."""
    names = list(C.HOOKS)
    unseen = [k for k in names if k not in seen]
    detail = ", ".join(f"{k} {seen[k]}" if k in seen else f"{k} not seen yet" for k in names)
    if "user-prompt" in unseen:
        detail += "; user-prompt runs only in a project Cupid.js works in (one with .cupid/)"
    if not seen:
        return _line("hooks", "not seen yet", detail + "; they fire on the first edit or subagent",
                     "after one edit, run doctor again; /hooks shows whether Cupid.js's hooks are loaded",
                     value="none seen yet")
    value = f"{len(names) - len(unseen)} of {len(names)} seen" + (f", {unseen[0]} not seen yet" if len(unseen) == 1
                                                                 else "")
    return _line("hooks", "ok", detail, "", value=value)


def _in_git_repo(p: Path) -> bool:
    return any((q / ".git").exists() for q in (p, *p.parents))


def _projects_inside(root: Path, limit: int = 300) -> list[Path]:
    """Folders right inside root that look like projects: trusted ones first, then git repos."""
    found = []
    try:
        for i, c in enumerate(sorted(root.iterdir())):
            if i >= limit:
                break
            if c.is_dir() and not c.name.startswith(".") and (is_trusted(c) or (c / ".git").exists()):
                found.append(c)
    except OSError:
        return []
    return sorted(found, key=lambda c: not is_trusted(c))


def trusted_row(root: Path) -> dict:
    """A folder of projects (not a git repo, projects inside it) is never offered for trust: trusting it would trust
    everything under it. Doctor points to the project inside instead."""
    if is_trusted(root):
        return _line("trusted folder", "ok", str(root), "")
    if not _in_git_repo(root):
        inside = _projects_inside(root)
        if inside:
            first = inside[0]
            others = [c.name for c in inside[1:4]]
            how = "is trusted" if is_trusted(first) else "is a project"
            return _line("trusted folder", "missing",
                         f"{root} doesn't look like a project (not a git repo); {first.name} inside it {how}",
                         f"open Claude Code in {first} and run /js:doctor there"
                         + (f" (other projects here: {', '.join(others)})" if others else "")
                         + ". Trusting this folder would trust every project under it.",
                         value=f"not a project: {root}", step=f"open Claude Code in {first.name}")
        return _line("trusted folder", "missing", f"{root} doesn't look like a project (not a git repo)",
                     "open Claude Code in your project folder. If this folder is the project, run git init here first, "
                     f'then run cupid state trust add "{root}" (that records the question), ask the user once, and on '
                     'their yes run it again with --approved "<their words>". '
                     + C.trust_hint(root), value=f"not a project: {root}", step="open Claude Code in your project")
    return _line("trusted folder", "missing", str(root),
                 f'run cupid state trust add "{root}" (that records the question), ask the user once, then on their '
                 'yes run it again with --approved "<their words>". ' + C.trust_hint(root),
                 value=f"not trusted: {root}", step="trust this folder")


COMMIT_RULES = ["Bash(git add *)", "Bash(git commit *)",
                f"Bash(git -c user.name={C.WORK_IDENTITY[0]} -c user.email={C.WORK_IDENTITY[1]} commit *)"]
BROAD_RULES = {"Bash", "Bash(*)", "Bash(git *)", "Bash(git:*)"}


def commit_permission_row(root: Path) -> dict:
    """Work commits in its worktree with plain git commands. Claude Code's permissions decide whether that runs
    without a prompt; Cupid.js only reads the settings and names the rule, it never edits them."""
    files = [C.claude_plugins_dir().parent / "settings.json", root / ".claude" / "settings.json",
             root / ".claude" / "settings.local.json"]
    allow = set()
    for f in files:
        allow |= set(((C.read_json(f, {}) or {}).get("permissions") or {}).get("allow") or [])
    norm = {r.replace(":*", " *") for r in allow}
    needed = COMMIT_RULES if C.identity_args(root, C.WORK_IDENTITY) else COMMIT_RULES[:2]  # -c rule only without an identity
    missing = [r for r in needed if r not in norm] if not (norm & BROAD_RULES) else []
    fix = ""
    if missing:
        fix = ("Work can't commit without these allow rules (auto mode and claude -p deny it otherwise). Add them "
               "yourself to .claude/settings.json in this project, under permissions.allow: " + json.dumps(missing)
               + ". For one claude -p run: --allowedTools " + " ".join(f'"{r}"' for r in missing))
    return _line("git commit permission", "missing" if missing else "ok",
                 "allowed" if not missing else "not in your settings", fix,
                 step="add the git commit allow rules to .claude/settings.json" if missing else "")


def skill_rows() -> list[dict]:
    rows = []
    for name, info in sorted(C.registry().items()):
        path = Path(info.get("path", ""))
        desc = ""
        if (path / "SKILL.md").exists():
            m = re.search(r"^description:\s*(.+)$", (path / "SKILL.md").read_text(encoding="utf-8", errors="ignore"),
                          re.M)
            desc = m[1].strip().split(". ")[0][:100] if m else ""
        state = "gone" if not path.is_dir() else ("changed since approved"
                                                  if C.skill_hash(path) != info.get("sha256") else "ok")
        rows.append({"name": name, "what": desc or info.get("domain", ""), "roles": info.get("roles", []),
                     "status": state})
    return rows


def skill_requires() -> dict[str, list[str]]:
    need: dict[str, list[str]] = {}
    for name, info in C.registry().items():
        ad = Path(info.get("path", "")) / "adapter.md"
        if ad.exists():
            m = re.search(r"^requires:\s*(.+)$", ad.read_text(encoding="utf-8", errors="ignore"), re.M)
            for tool in (x.strip() for x in (m[1].split(",") if m else []) if x.strip()):
                need.setdefault(tool, []).append(name)
    return need


def tool_fix(name: str) -> str:
    cmd = install_command(name)
    t = TOOLS.get(name, {})
    if cmd:
        return f"on the user's yes: cupid state doctor install {name} --approved \"<their words>\" runs: {cmd}"
    return t.get("guide", "install it by hand")


def install_command(name: str) -> str | None:
    inst = TOOLS.get(name, {}).get("install", {})
    if "any" in inst:
        return inst["any"]
    if is_windows():
        return inst.get("windows")
    if "brew" in inst and shutil.which("brew"):
        return inst["brew"]
    return inst.get("unix")


def tool_rows() -> list[dict]:
    rows = []
    reg = C.registry()
    for name, t in TOOLS.items():
        if "skill" in t:
            found = next((k for k in reg if t["skill"] in k.lower()), None)
            plug = None if found else C.installed_plugin(t["skill"])  # 0.6.1: a Claude Code plugin counts too
            rows.append({"name": name, "what": t["what"], "status": "installed" if found or plug else "missing",
                         "version": "Claude Code plugin" if plug else "", "install": None,
                         "guide": ("a Claude Code plugin: Claude Code offers its skills in every session, Work's "
                                   "included; Cupid doesn't put it in Work's packet. To have it in the packet, add it "
                                   "with /js:install too") if plug else t["guide"]})
            continue
        found = C.find_tool(t["bin"])
        on_path = shutil.which(t["bin"])
        ver = _version([t["bin"], *t["version"]]) if on_path else (found.split(" (")[0] if found else "")
        rows.append({"name": name, "what": t["what"], "status": "installed" if found else "missing",
                     "version": ver or ("version not checked" if found else ""),
                     "install": None if found else install_command(name), "guide": t["guide"]})
    for tool, skills in sorted(skill_requires().items()):
        if tool in TOOLS:
            continue
        found = shutil.which(tool)
        rows.append({"name": tool, "what": "needed by " + ", ".join(skills), "status": "installed" if found
                     else "missing", "version": "", "install": None, "guide": "install it the way its skill says"})
    return rows


def install(name: str, approved: str | None) -> dict:
    cmd = install_command(name)
    if not cmd:
        C.die(f"no install command for {name} here: {TOOLS.get(name, {}).get('guide', 'install it by hand')}")
    if not approved:
        return {"item": name, "command": cmd, "ran": False,
                "note": 'shows the command only; run it with --approved "<the user\'s words>"'}
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    C.update_json(global_file(), lambda d: d.setdefault("install_log", []).append(
        {"at": C.now(), "item": name, "command": cmd, "approved": approved, "exit": r.returncode}))
    tail = (r.stdout + r.stderr).strip().splitlines()[-8:]
    return {"item": name, "command": cmd, "ran": True, "exit": r.returncode, "tail": tail}


def doctor(root: Path) -> dict:
    eff, src = merged(root)
    rows = health(root)
    return {"version": plugin_version(), "health": rows, "next": next_fix(rows), "models": models(root),
            "skills": skill_rows(), "tools": tool_rows(),
            "auto_adapt": {"on": eff["auto_adapt"], "source": src.get("auto_adapt", "default"),
                           "preferences": len(read_prefs(prefs_file(root, False))) +
                           len(read_prefs(prefs_file(root, True)))},
            "trusted": trusted(), "home": str(home()), "workspace": eff.get("workspace"), "project": str(root),
            "settings": settings_rows(eff, src) + [auto_update_row(root)]}


# The settings the doctor pane changes in place: name, the `cupid state settings set` key, its choices, one line on
# what it does. None of them is an approval, so none needs the user's typed yes (trust, home and installs do).
SETTINGS = [
    ("auto-adapt", "auto_adapt", ["off", "on"], "learns how you like to work"),
    ("compress", "compress", ["on", "off"], "cuts long failing output for Work"),
    ("sandbox", "sandbox", ["off", "on"], "expects Claude Code's Bash sandbox"),
    ("handoff format", "handoff_format", list(C.HANDOFF_FORMATS), "how roles write reports to each other"),
    ("write less", "write_less", ["on", "off"], "4 questions in Work's packet before it adds code"),
    ("check env", "check_env", None, "extra variables checks may see"),
    ("other agents", "allow_agents", None, "other subagents that may write during a run"),
]


def settings_rows(eff: dict, src: dict) -> list[dict]:
    out = []
    for name, key, choices, what in SETTINGS:
        v = eff.get(key)
        shown = ("on" if v else "off") if isinstance(v, bool) else (", ".join(v) if isinstance(v, list) else str(v))
        out.append({"name": name, "key": key, "value": shown or "none", "choices": choices,
                    "source": src.get(key, "default"), "what": what})
    return out


def priority(r: dict) -> int:
    """Health rows in the order to look at them: broken, then the trusted folder (nothing runs without it), then
    missing, then hooks not seen yet, then the OK rows."""
    st = r["status"]
    if st in GOOD:
        return 4
    if st == "broken":
        return 0
    if r["name"] == "trusted folder":
        return 1
    return 3 if st == "not seen yet" else 2


UPDATE_OFF_ENV = ("DISABLE_UPDATES", "DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC")


def auto_update_row(root: Path) -> dict:
    """Whether Claude Code updates Cupid.js by itself, read from Claude Code's own records the way its docs say it
    decides: the marketplace's extraKnownMarketplaces entry in a settings file first, then its known_marketplaces.json
    entry, else off (the default for a marketplace like ours). Doctor only reads them; the user turns it on."""
    row = {"name": "auto-update", "key": None, "choices": None, "source": "claude code",
           "what": "new versions arrive by themselves", "fix": ""}
    lay = C._installed_layout()
    if not lay:
        return {**row, "value": "n/a", "source": "",
                "what": "a local copy (--plugin-dir) loads your folder as it is"}
    name, market = lay[1].split("@", 1)
    plugin_id = f"{name}@{market}"
    manual = (f"Update by hand any time: claude plugin update {plugin_id}, then /reload-plugins in Claude Code (or "
              "start it again).")
    off_env = [k for k in UPDATE_OFF_ENV if os.environ.get(k)]
    if off_env and not os.environ.get("FORCE_AUTOUPDATE_PLUGINS"):
        return {**row, "value": "off", "source": "env",
                "fix": f"{off_env[0]} is set, and it turns off every plugin update. Unset it, or set FORCE_AUTOUPDATE_PLUGINS=1 to "
                       "update plugins anyway. " + manual}
    cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    on, where = None, "default"
    for label, f in (("local", root / ".claude" / "settings.local.json"),  # settings.local.json beats settings.json
                     ("project", root / ".claude" / "settings.json"), ("user", cfg / "settings.json")):
        e = ((C.read_json(f, {}) or {}).get("extraKnownMarketplaces") or {}).get(market)
        if isinstance(e, dict) and "autoUpdate" in e:
            on, where = bool(e["autoUpdate"]), label
            break
    if on is None:
        e = (C.read_json(C.claude_plugins_dir() / "known_marketplaces.json", {}) or {}).get(market)
        if isinstance(e, dict) and "autoUpdate" in e:
            on, where = bool(e["autoUpdate"]), "/plugin"
    if on:
        return {**row, "value": "on", "source": where}
    return {**row, "value": "off", "source": where,
            "fix": f"Turn it on once: in Claude Code run /plugin, open Marketplaces, pick {market} and turn on "
                   "auto-update. New versions then arrive a few minutes after you start a session and load at the "
                   "next start or /reload-plugins. " + manual}


def next_fix(rows: list[dict]) -> str:
    """One thing to do first, for a new user: the first row that needs a fix, else how to start."""
    for r in sorted(rows, key=priority):
        if r["status"] not in ("ok", "installed", "not seen yet") and r["fix"]:
            return f"{r['name']}: {r['fix']}"
    return "ready: /js:think to plan something, or /js:exec for a quick fix"


MARK = {"ok": "OK", "installed": "OK", "missing": "MISSING", "broken": "BROKEN", "not seen yet": "NOT SEEN",
        "gone": "GONE", "changed since approved": "CHANGED"}
GOOD = ("ok", "installed")


def doctor_text(d: dict) -> str:
    """The plain-text doctor, for every terminal (and claude -p): problems first, one short aligned row per item,
    the long fixes numbered in one place at the end. Plain ASCII, under 90 columns before the fixes."""
    import textwrap
    fixes: list[str] = []

    def ref(name: str, text: str) -> str:
        if not text:
            return ""
        item = f"{name}: {text}"
        if item not in fixes:  # a tool missing from Health and Tools gets one fix, named by both rows
            fixes.append(item)
        return f"fix {fixes.index(item) + 1}"

    def row(a: str, b: str, c: str = "", r: str = "") -> str:
        line = f"  {a:<9} {b:<22} {_short(c)}".rstrip()
        return f"{line:<79} {r}" if r else line

    health = sorted(d["health"], key=priority)  # stable: problems first, in their order
    body = ["Health"]
    first = None
    for h in health:
        body.append(row(MARK.get(h["status"], h["status"].upper()), h["name"], h.get("value", h["detail"]),
                        ref(h["name"], h["fix"])))
        if first is None and h["status"] not in GOOD and h["fix"] and h["status"] != "not seen yet":
            first = (fixes.index(f"{h['name']}: {h['fix']}") + 1, h)
    m = d["models"]
    body += ["", "Models", row("lead", "the session's model", "/model: the one you trust; it watches the roles")]
    for role, x in m["roles"].items():
        name = f"{x['model']}:{x['effort']}" if x["effort"] else x["model"]
        extra = "; ".join(f"{k} {v}" for k, v in x.get("by_command", {}).items() if k != "/js:think")
        if extra:
            name += " (/js:think)"
        body.append(row(role, name, ("auto" if x["auto"] else x["source"]) + (f", {extra}" if extra else "")))
    body += ["", "Tools"]
    for t in d["tools"]:
        what = _short(re.sub(r"\s*\((required|optional)\)", "", t["what"]), 44, middle=False)
        body.append(row(MARK.get(t["status"], t["status"].upper()), t["name"],
                        t["version"] if t["status"] == "installed" and t["version"] else what,
                        ref(t["name"], tool_fix(t["name"]) if t["name"] in TOOLS else t["guide"])
                        if t["status"] == "missing" else ""))
    for s in d["skills"]:
        body.append(row(MARK.get(s["status"], s["status"].upper()), s["name"], "skill for " + ", ".join(s["roles"])))
    if not d["skills"]:
        body.append(row("", "skills", "none installed (/js:install <source>)"))
    body += ["", "Folders", f"  {'project':<9} {_short(d.get('project', ''), 70)}"]
    body.append(f"  {'home':<9} {_short(d['home'], 70)}")
    body.append(f"  {'workspace':<9} {_short(d['workspace'] or 'not set', 70)}")
    for t in d["trusted"] or ["none yet"]:
        body.append(f"  {'trusted':<9} {_short(t, 70)}")
    body += ["", "Settings"]
    for s in d.get("settings", []):
        line = f"  {s['name']:<15} {_short(s['value'], 12):<12} {_short(s['source'], 8):<8} "
        r = ref(s["name"], s.get("fix", ""))
        body.append(f"{line}{_short(s['what'], 88 - len(line) - (1 if r else 0), middle=False)}" + (f" {r}" if r else ""))
    a = d["auto_adapt"]
    body.append(f"  {'preferences':<15} {a['preferences']:<12} {'':<8} learned by auto-adapt (cupid state adapt list)")
    if first:
        nxt = f"Next: {_short(first[1]['step'] or first[1]['name'], 70)} (fix {first[0]})"
    else:
        nxt = "Next: " + _short(d.get("next", ""), 82)
    out = [f"Cupid.js {d.get('version', '')} doctor", nxt, ""] + body
    if fixes:
        out += ["", "Fixes"]
        for i, f in enumerate(fixes, 1):
            lines = textwrap.wrap(f, 86, break_long_words=False, break_on_hyphens=False)
            out += [f"  {i}. {lines[0]}"] + [f"     {x}" for x in lines[1:]]
    return "\n".join(out)


def cmd(root: Path, a) -> int:
    sub, arg, rest = a.sub, a.slug, list(a.text or [])
    if sub == "doctor":
        if arg == "install":
            C.out(install(rest[0] if rest else "", a.approved))
            return 0
        d = doctor(root)
        if a.json:
            C.out(d)
        else:
            print(doctor_text(d))
        return 0
    if sub == "settings":
        if arg in (None, "show"):
            eff, src = merged(root)
            C.out({"settings": eff, "source": src, "global_file": str(global_file()),
                   "project_file": str(project_file(root))})
        elif arg == "set":
            if len(rest) != 2:
                C.die("cupid state settings set <key> <value> [--project]")
            if rest[0] == "home" and not a.project and not (a.approved or "").strip() \
                    and Path(rest[1]).expanduser().resolve() != home():
                C.die("moving Cupid's home moves the seal and the record of the user's messages with it, so it needs "
                      f'their yes: cupid state settings set home "{rest[1]}" --approved "<their words>"', 2)
            C.out(set_value(root, rest[0], rest[1], a.project))
        else:
            C.die("settings actions: show, set")
        return 0
    if sub == "models":
        C.out(models(root))
        return 0
    if sub == "trust":
        C.out(trust(arg or "list", rest[0] if rest else None, a.approved))
        return 0
    if sub == "adapt":
        C.out(adapt(root, arg or "list", " ".join(rest), a.reason, a.project))
        rd = C.active_run(root)
        if rd and (arg or "list") != "list":  # the running Brain's copy follows the change at once
            prefs_snapshot(root, rd)
        return 0
    if sub == "recap":
        C.out(recap(root, a.seen))
        return 0
    return 1
