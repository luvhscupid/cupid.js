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
# Haiku is the recommended /js:exec setup (0.4.6, from the 0.4.5 PC runs); Brain keeps Opus for /js:think only.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODEL_RE = re.compile(r"^(haiku|sonnet|opus|inherit|claude-[a-z0-9.-]+)$")
DEFAULTS = {"models": {r: "auto" for r in ROLES}, "auto_adapt": False, "compress": False, "workspace": None,
            "allow_agents": [], "check_env": [], "sandbox": False,
            "handoff_format": "auto"}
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
                     "version": ["--version"], "install": {"any": "npm i -g context-mode"},
                     "guide": "then run its Claude Code setup"},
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


def parse_model(val: str) -> tuple[str, str | None]:
    if val == "auto":
        return "auto", None
    model, _, effort = val.partition(":")
    if not MODEL_RE.match(model):
        C.die(f"unknown model {model!r}: use haiku, sonnet, opus, inherit, a full claude-... id, or auto")
    if effort and effort not in EFFORTS:
        C.die(f"unknown effort {effort!r}: use one of {', '.join(EFFORTS)}")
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
    elif key == "compress":  # opt-in (spec 9.5): Work gets a cut view of failing output, full copy kept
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
              "sandbox or handoff_format")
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
            if item.name in ("settings.json", "settings.json.lock"):
                continue
            dest = new / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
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
        model, effort = parse_model(AUTO_MODELS[role] if auto else val)
        rows[role] = {"model": model, "effort": effort, "auto": auto, "source": src.get(f"models.{role}", "default")}
        if role == "brain" and auto:  # what each command really starts Brain with
            rows[role]["by_command"] = {"/js:think": f"{model}:{effort}", "/js:exec micro-spec": ":".join(C.MICRO_BRAIN)}
    return {"lead": "the session's model (/model). Recommended for /js:exec: start Claude Code with "
                    "`claude --model haiku`", "roles": rows,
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
            lines.append("The run verdict says verified" + (", and it's merged." if meta.get("merged") else "."))
        elif status in ("failed", "stopped", "abandoned"):
            lines.append(f"The run ended {status}; the lessons list says what to change next time.")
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

def _line(name, status, detail="", fix=""):
    return {"name": name, "status": status, "detail": detail, "fix": fix}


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
        return _line("sandbox", "ok", "off (opt-in: cupid state settings set sandbox on --project); runs as before", "")
    if os.name == "nt":
        return _line("sandbox", "broken", "Claude Code's Bash sandbox doesn't run on native Windows",
                     "run Claude Code in WSL2 to use it, or: cupid state settings set sandbox off --project")
    sb = {}
    for cfg in _claude_settings(root):
        part = cfg.get("sandbox")
        if isinstance(part, dict):
            sb = {**sb, **part, "filesystem": {**sb.get("filesystem", {}), **(part.get("filesystem") or {})}}
    data = str(C.data_dir())
    want = {"sandbox": {"enabled": True, "filesystem": {"allowWrite": [data]}}}
    if not sb.get("enabled"):
        return _line("sandbox", "missing", "Claude Code's Bash sandbox isn't enabled",
                     "run /sandbox in Claude Code, or add to ~/.claude/settings.json: " + json.dumps(want))
    allowed = [str(Path(str(x)).expanduser()) for x in (sb.get("filesystem") or {}).get("allowWrite", [])]
    if not any(Path(data) == Path(a) or str(Path(data)).startswith(str(Path(a)) + os.sep) for a in allowed):
        return _line("sandbox", "missing", "the sandbox is on but can't write Cupid's data folder (the seal lives there)",
                     f"add it to sandbox.filesystem.allowWrite in ~/.claude/settings.json: {json.dumps(want)}")
    return _line("sandbox", "ok", f"Claude Code's Bash sandbox is on; Cupid's data folder is writable ({data})", "")


def claude_version_row() -> dict:
    exe = shutil.which("claude")
    if not exe:
        return _line("claude code", "ok", "version not checked (claude isn't on PATH here)", "")
    cmd = ["cmd", "/c", exe, "--version"] if exe.lower().endswith((".cmd", ".bat")) else [exe, "--version"]
    text = _version(cmd)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not m:
        return _line("claude code", "ok", f"version not read ({text or 'no output'})", "")
    have = tuple(int(x) for x in m.groups())
    want = ".".join(map(str, MIN_CLAUDE_CODE))
    if have < MIN_CLAUDE_CODE:
        return _line("claude code", "broken", f"{m.group(0)}, older than {want}",
                     "update Claude Code (claude update); older versions miss settings Cupid.js's agents use")
    return _line("claude code", "ok", f"{m.group(0)} (needs {want} or newer)", "")


def is_windows() -> bool:
    return os.name == "nt" or sys.platform.startswith(("win", "cygwin", "msys"))


def plugin_version() -> str:
    p = Path(__file__).resolve().parent.parent / ".claude-plugin" / "plugin.json"
    return str((C.read_json(p, {}) or {}).get("version", "unknown"))


def health(root: Path) -> list[dict]:
    rows = [_line("cupid.js", "ok", f"version {plugin_version()} ({Path(__file__).resolve().parent.parent})", "")]
    v = sys.version_info
    rows.append(_line("python", "ok" if v >= (3, 9) else "broken", f"{v.major}.{v.minor}.{v.micro}",
                      "" if v >= (3, 9) else "install Python 3.9 or newer"))
    git = shutil.which("git")
    rows.append(_line("git", "ok" if git else "missing", _version(["git", "--version"]) if git else "",
                      "" if git else "install git"))
    if is_windows():
        bash = C.check_shell()  # never System32's bash.exe (WSL), which checks must not run in
        rows.append(_line("git bash", "ok" if bash else "missing", bash or "",
                          "" if bash else "install Git for Windows; Claude Code runs hooks and Cupid.js runs checks "
                                          "through Git Bash"))
    rows.append(claude_version_row())
    seen = C.read_json(home() / "hooks-seen.json", {}) or {}
    if not seen:  # hooks also leave tokens in a run: proof they fire even if their timestamp went elsewhere
        runs = sorted((C.cupid_dir(root) / "runs").glob("*/tokens.json")) if C.cupid_dir(root).is_dir() else []
        if runs:
            seen = {"subagent-stop": f"(tokens recorded in run {runs[-1].parent.name})"}
    rows.append(_line("hooks", "ok" if seen else "not seen yet",
                      ", ".join(f"{k} {seen[k]}" for k in sorted(seen)) if seen else
                      "they fire on the first edit or subagent; nothing has triggered one yet",
                      "" if seen else "after one edit, run doctor again; /hooks shows whether Cupid.js's hooks are loaded"))
    h = home()
    try:
        h.mkdir(parents=True, exist_ok=True)
        probe = h / ".doctor-probe"
        probe.write_text("ok")
        probe.unlink()
        rows.append(_line("home", "ok", str(h) + ("" if h == C.base_data_dir() else f" (data folder {C.base_data_dir()})")))
    except OSError as e:
        rows.append(_line("home", "broken", f"{h}: {e}", "pick a writable home: cupid state settings set home <folder>"))
    for t in ("codanna", "context-mode"):
        found = C.find_tool(TOOLS[t]["bin"])
        rows.append(_line(t, "ok" if found else "missing", found or "not on PATH or installed as a plugin",
                          "" if found else f"see recommended tools: cupid state doctor install {t}"))
    rows.append(commit_permission_row(root))
    rows.append(_line("trusted folder", "ok" if is_trusted(root) else "missing", str(root),
                      "" if is_trusted(root) else f'on the user\'s yes: cupid state trust add "{root}" --approved '
                                                  '"<their words>". ' + C.trust_hint(root)))
    allow = merged(root)[0].get("allow_agents") or []
    rows.append(sandbox_row(root))
    fmt = merged(root)[0].get("handoff_format") or "auto"
    rows.append(_line("handoff format", "ok", f"{fmt}: how Work reports to the helper and Test"
                      + (" (auto: the role file's key: value lines)" if fmt == "auto" else "")
                      + "; Lead always talks to you in English", ""))
    env = merged(root)[0].get("check_env") or []
    rows.append(_line("check env", "ok", ("checks also see: " + ", ".join(env)) if env else
                      "checks see a short allowlist of variables, not your whole environment "
                      "(cupid state settings set check_env NAME,PREFIX_*)", ""))
    rows.append(_line("other agents", "ok", ("allowed to write during a run: " + ", ".join(allow)) if allow else
                      "none may write in the project during a run (cupid state settings set allow_agents <type>)", ""))
    return rows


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
                 "allowed" if not missing else "not in your settings", fix)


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
            rows.append({"name": name, "what": t["what"], "status": "installed" if found else "missing",
                         "version": "", "install": None, "guide": t["guide"]})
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
    return {"health": rows, "next": next_fix(rows), "models": models(root), "skills": skill_rows(), "tools": tool_rows(),
            "auto_adapt": {"on": eff["auto_adapt"], "source": src.get("auto_adapt", "default"),
                           "preferences": len(read_prefs(prefs_file(root, False))) +
                           len(read_prefs(prefs_file(root, True)))},
            "trusted": trusted(), "home": str(home()), "workspace": eff.get("workspace")}


def next_fix(rows: list[dict]) -> str:
    """One thing to do first, for a new user: the first row that needs a fix, else how to start."""
    for r in rows:
        if r["status"] not in ("ok", "installed", "not seen yet") and r["fix"]:
            return f"{r['name']}: {r['fix']}"
    return "ready: /js:think to plan something, or /js:exec for a quick fix"


def doctor_text(d: dict) -> str:
    mark = {"ok": "OK", "missing": "MISSING", "broken": "BROKEN", "installed": "OK", "not seen yet": "NOT SEEN YET"}
    out = ["0. Health"]
    for r in d["health"]:
        out.append(f"   {mark.get(r['status'], r['status'])}  {r['name']}: {r['detail']}" + (f"  -> {r['fix']}"
                                                                                           if r["fix"] else ""))
    out.append("   Next: " + d.get("next", ""))
    out.append("1. Models (role: model:effort, source)  Lead: " + d["models"]["lead"])
    for role, m in d["models"]["roles"].items():
        eff = f":{m['effort']}" if m["effort"] else ""
        note = " (auto)" if m["auto"] else ""
        if m.get("by_command"):
            out.append(f"   {role}: " + ", ".join(f"{v} in {k}" for k, v in m["by_command"].items()) + f"{note}  [{m['source']}]")
        else:
            out.append(f"   {role}: {m['model']}{eff}{note}  [{m['source']}]")
    out.append("2. Installed skills" + ("" if d["skills"] else ": none"))
    for s in d["skills"]:
        out.append(f"   {s['name']} ({', '.join(s['roles'])}): {s['what']}" + ("" if s["status"] == "ok"
                                                                               else f"  [{s['status']}]"))
    out.append("3. Recommended tools")
    for t in d["tools"]:
        extra = f" {t['version']}" if t["version"] else ""
        how = f"  -> {t['install']}" if t["install"] else (f"  -> {t['guide']}" if t["status"] == "missing" else "")
        out.append(f"   {mark.get(t['status'], t['status'].upper())}  {t['name']}: {t['what']}{extra}{how}")
    a = d["auto_adapt"]
    out.append(f"4. Auto-Adapt: {'on' if a['on'] else 'off'} [{a['source']}], {a['preferences']} preferences")
    out.append("5. Trusted folders" + ("" if d["trusted"] else ": none yet"))
    out += [f"   {t}" for t in d["trusted"]]
    out.append(f"6. Home: {d['home']}   Workspace: {d['workspace'] or 'not set'}")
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
        return 0
    if sub == "recap":
        C.out(recap(root, a.seen))
        return 0
    return 1
