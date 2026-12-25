"""Cupid.js helper: the hook handlers (main-edit, role-scope, folders, subagent-stop, session-end). Split out of
cupid_cli.py, which re-exports every name here and keeps the HOOKS table."""
from __future__ import annotations

from pathlib import Path
import fnmatch
import json
import re
import sys

from cupid_cli import (  # defined before cupid_cli imports this module
    CUPID_FILE_NAMES,
    setup_edit_allowed,
    EDIT_TOOLS,
    LOG_PATTERNS,
    LockTimeout,
    ROLES,
    active_run,
    base_data_dir,
    brief_fix,
    brief_problems,
    cupid_dir,
    data_dir,
    idle_hours,
    in_cupid_folders,
    is_inside,
    latest_verdicts,
    log_line,
    now,
    read_json,
    render_state_md,
    run_meta,
    sha256_bytes,
    stale_hours,
    state_file,
    update_json,
    write_json,
)
from cupid_verdict import check_verdict, in_touch_list, note_locked, touch_globs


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
                "lead-timeline.json", "tools.json"}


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
    if target and any(is_inside(target, p) for p in helper_only_paths()):
        return block(f"{target.name}: the seal, the record of the user's messages and Cupid's global settings are "
                     "written only by the helper. Use /js:doctor or `cupid state settings set ...` (I3).")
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
    if target and setup_edit_allowed(rd, root, target):  # 0.7.0: the file the current setup step names, after the merge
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
                         # in-place editors (0.4.19): perl -i / -pi, awk and gawk -i inplace
                         r"\bperl\b[^|;&\n]*\s-\w*i|\bg?awk\b[^|;&\n]*-i\s*inplace|"
                         # an interpreter only when it writes: reading evidence with python -c stays allowed
                         r"\b(python3?|py|node|perl|ruby)\b.*\b(write|dump|unlink|rename|replace|remove|truncate|"
                         r"writeFile|appendFile|rmSync|copyfile|move)\w*)", re.I)
GUARDED_RUN_PARTS = ("run.json", "spec.lock", "accept.lock", "state.json", "tokens.json", "untracked.json",
                     "lead-timeline.json", "tools.json",
                     "/evidence", "/verdict/", "/accept/", "\\evidence", "\\verdict\\", "\\accept\\")
# Setting one of these points the helper at another data folder: a fake seal and a fake record of messages (round 4).
HELPER_ENV = re.compile(r"(?<![\w$])(CUPID_[A-Z0-9_]+|CLAUDE_PLUGIN_DATA|CLAUDE_PLUGIN_ROOT)\s*=", re.I)
# ...and so does moving the home folder or PATH, but only matters when the command also runs the helper.
HOME_ENV = re.compile(r"(?<![\w$])(HOME|USERPROFILE|PATH|APPDATA|LOCALAPPDATA|XDG_[A-Z_]+)\s*=", re.I)
# A program at command position: the start, after ; & | ( ` $( or a new line, past env, exec, bash and assignments.
CMD_START = r"(?:^|[;&|(`\n\r]|\$\()\s*(?:(?:env|exec|command|bash|sh|time|nohup|-\S+)\s+|[A-Za-z_]\w*=\S*\s+)*"
CUPID_CALL = re.compile(CMD_START + r"['\"]?((?:[^\s;&|()`'\"]*[/\\])?cupid(?:\.cmd)?)['\"]?(?=\s|$|[;&|)])", re.I)


def helper_launcher() -> Path:
    return (Path(__file__).resolve().parent.parent / "bin" / "cupid").resolve()


def helper_only_paths() -> list[Path]:
    """What only the helper writes, at any time: the seal, the record of the user's messages, and the global
    settings, config and skills registry (settings can move the data folder, and with it the seal)."""
    d = data_dir()
    return [d / "seals", d / "prompts", base_data_dir() / "settings.json", d / "settings.json", d / "config.json",
            d / "skills" / "registry.json", d / "data-id"]


def data_paths(p, home: str | None = None) -> list[str]:
    """The ways a command can spell a path in Cupid's data folder, lower case: as is, with either slash, from ~,
    $HOME, %USERPROFILE% or $USERPROFILE, and Git Bash's /c/... for C:/... Full paths only, so a project's own
    prompts/ or seals/ folder is never mistaken for Cupid's."""
    s_ = str(p)
    h = str(Path.home()) if home is None else home
    forms = {s_}
    if h and s_.lower().startswith(h.lower()):
        rest = s_[len(h):]
        for pre in ("~", "$HOME", "${HOME}", "%USERPROFILE%", "$USERPROFILE", "${USERPROFILE}"):
            forms.add(pre + rest)
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", s_)
    if m:
        forms.add(f"/{m.group(1)}/{m.group(2)}")
        forms.add(f"/mnt/{m.group(1)}/{m.group(2)}")
    out = set()
    for f in forms:
        out |= {f.lower(), f.lower().replace("\\", "/"), f.lower().replace("/", "\\")}
    return sorted(out)


def redirect_targets(cmd: str) -> list[str]:
    """Where a command's > and >> point, quoted paths with spaces included."""
    return [a or b or c for a, b, c in re.findall(r">>?\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s'\";|&]+))", cmd)]


def real_redirects(cmd: str) -> list[str]:
    """Where a command's > and >> point, leaving out /dev/null and 2>&1: those read, they don't write a file."""
    return [t for t in redirect_targets(cmd) if t.lower() not in ("/dev/null", "nul")]


def env_problem(cmd: str, root: Path) -> str | None:
    """Round 4: a command that points the helper at another data folder or runs another program named cupid."""
    calls = [m.group(1) for m in CUPID_CALL.finditer(cmd)]
    if HELPER_ENV.search(cmd):
        return ("this Bash command sets one of Cupid's own environment variables (CUPID_DATA_DIR, CLAUDE_PLUGIN_DATA), "
                "which would point the helper at another data folder. Run `cupid` without them (I3).")
    if calls and HOME_ENV.search(cmd):
        return ("this Bash command runs the helper with HOME, PATH or the profile folder changed, which would point it "
                "at another data folder or another program. Run `cupid` without changing them (I3).")
    helper = helper_launcher()
    for c in calls:
        if "/" in c or "\\" in c:
            p = Path(c)
            if not p.is_absolute():
                p = root / p
            try:
                same = p.resolve() == helper
            except OSError:
                same = False
            if not same:
                return (f"`{c}` isn't Cupid's helper. Run it as `cupid` (it's on the Bash PATH) or by its installed path, "
                        f"{helper.as_posix()} (I3).")
    return None


def bash_guard(event: dict, root: Path) -> int:
    """No role and not Lead writes the helper's files from Bash: during a run the run's state, locks, evidence and
    the data folder; at any time the seal, the record of messages and the global settings. The helper's own plain
    call is fine; a fake helper, or the helper pointed at another data folder, isn't."""
    cmd = str((event.get("tool_input") or {}).get("command") or "")
    rd = active_run(root)
    if not cmd.strip():
        return 0
    why = env_problem(cmd, root)
    if why:
        return block(why)
    calls = list(CUPID_CALL.finditer(cmd))
    if len(calls) == 1 and calls[0].start(1) == len(cmd) - len(cmd.lstrip()) and not re.search(r"[;&|`$<>\n\r]", cmd):
        return 0  # one plain helper call, one line
    low = cmd.lower()
    tgts = [t.lower() for t in real_redirects(cmd)]
    sealed = [f for p in helper_only_paths() for f in data_paths(p)]  # full paths only
    names = any(p_ in low for p_ in sealed)
    into = any(t.startswith(tuple(sealed)) for t in tgts)
    # naming the folder and redirecting anywhere covers `cd <folder> && echo >> x` and `P=<folder>; ... >> $P/x`
    if into or (names and (tgts or BASH_WRITES.search(cmd))):
        return block("this Bash command would write the seal, the record of the user's messages or Cupid's global "
                     "settings in its data folder, which only the helper writes. Use the cupid command for it "
                     "(`cupid state settings set ...`) (I3).")
    if not rd:
        return 0
    dpaths = data_paths(data_dir())
    names_data = any(p_ in low for p_ in dpaths)
    names_run = (".cupid" in low or str(rd).lower() in low) and any(p in low for p in GUARDED_RUN_PARTS)
    # a redirect counts when it points at a guarded place (2>/dev/null while reading evidence is fine)
    redirect = (names_data and bool(tgts)) or any((".cupid" in tgt and any(p in tgt for p in GUARDED_RUN_PARTS))
                                                  or tgt.startswith(tuple(dpaths))
                                                  or ((names_run or names_data or ".cupid" in low) and
                                                      (Path(tgt).name in HELPER_FILES or
                                                       re.match(r"(\./)?(evidence|verdict|accept)[/\\]", tgt)))
                                                  for tgt in tgts)
    if redirect or ((names_data or names_run) and BASH_WRITES.search(cmd)):
        return block("this Bash command would write a file only the helper writes (locks, evidence, verdicts, the "
                     "run's state or the seal in Cupid's data folder). Use the cupid command for it; Test writes "
                     "verdicts and the checks in accept/ with the Write tool, not with Bash (I3).")
    return 0


def hook_role_scope(event: dict, root: Path) -> int:
    """I4 and scope: Work edits only touch-list paths in its worktree; other roles write only their own files in
    .cupid/. During a run, any other subagent is denied writes to the project unless the user allowlisted it.
    Bash: the guard above."""
    role = role_of(event)
    if event.get("tool_name") in ("Bash", "Glob", "Read"):
        if event["tool_name"] == "Bash" and bash_guard(event, root):
            return 2
        import cupid_big  # a big run: Codanna's map for a long file, Everything for a search over whole folders
        rd = active_run(root) if role else None
        instead = cupid_big.answer(event, root, rd) if rd else None
        if instead:
            import cupid_find
            print(cupid_find.in_place(instead))
        return 0
    if event.get("tool_name") not in EDIT_TOOLS:
        return 0
    target = hook_target(event)
    if not target:
        return 0
    rd = active_run(root)
    # Every subagent, a Cupid role or not (F04): the seal and the record of the user's messages are the helper's at
    # all times, and during a run so is the whole data folder (settings, trusted folders), as it is for Lead.
    if event.get("agent_id") or role:
        if any(is_inside(target, p) for p in helper_only_paths()):
            return block(f"{target.name}: the seal, the record of the user's messages and Cupid's global settings are "
                         "written only by the helper (I3).")
        if (rd or role) and is_inside(target, data_dir()):
            return block(f"{target.name} is in Cupid's data folder, which only the helper writes (the seal and your "
                         "settings live there). Use the cupid command for it instead (I3).")
    if not role:
        if event.get("agent_id") and rd and is_inside(target, root) and \
                str(event.get("agent_type") or "") not in allowed_agents(root):
            return block(f"a Cupid.js run is active, so other agents ({event.get('agent_type') or 'unknown'}) don't write "
                         "in this project. Allow one with: cupid state settings set allow_agents <type> --project")
        return 0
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
            if role == "test" and is_inside(target, cupid_dir(root) / "reads"):
                return 0  # /js:read reports
            return block(f"{role} writes only its own files in the run folder (or a /js:read report), not "
                         f"{target.name}: the project's settings, state and other runs are the helper's and Lead's (I3).")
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


def _epoch(at) -> float | None:
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def run_windows(meta: dict) -> list[tuple[float, float | None]]:
    """When a run was going: [start, end) for each stretch, end None while it still is. Lead's tokens are counted
    only inside these, because one chat can hold several runs and plain talk in between (0.6.1). Runs from before
    0.6.1 have no `windows`: their start, and their end once they ended."""
    out = []
    for w in meta.get("windows") or []:
        s = _epoch(w[0]) if w else None
        if s is not None:
            out.append((s, _epoch(w[1]) if len(w) > 1 and w[1] else None))
    if out or not meta.get("started"):
        return out
    s = _epoch(meta["started"])
    e = _epoch(meta.get("ended")) if meta.get("status") != "active" and meta.get("ended") else None
    return [(s, e)] if s is not None else []


def transcript_usage(path: str | None, cache_dir: Path | None = None,
                     windows: list[tuple[float, float | None]] | None = None) -> dict | None:
    """Sum token usage from a Claude Code transcript (JSONL), counting each API message once.
    With cache_dir, the sums and the byte offset read so far are kept there, so the next call reads only what the
    transcript gained since (Lead's transcript grows all run; re-reading it whole on every hook was slow).
    With windows, a message counts only when its timestamp falls inside one (a message with no timestamp counts)."""
    if not path or not Path(path).is_file():
        return None
    empty = {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0}
    state = {"offset": 0, "tot": dict(empty), "models": [], "context": 0, "recent": []}
    cf = cache_dir / (sha256_bytes(str(Path(path).resolve()).encode())[:16] + ".json") if cache_dir else None
    if cf:
        old = read_json(cf, None)
        if isinstance(old, dict) and old.get("path") == str(path) and old.get("v") == 2 and \
                0 <= int(old.get("offset", 0)) <= Path(path).stat().st_size:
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
        if windows is not None:
            at = _epoch(obj.get("timestamp")) if obj.get("timestamp") else None
            if at is not None and not any(s <= at and (e is None or at <= e) for s, e in windows):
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
            write_json(cf, {"v": 2, "path": str(path), "offset": int(state["offset"]) + end, "tot": tot,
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
        usage = transcript_usage(event.get("transcript_path"), rd / ".tokens-cache", run_windows(run_meta(rd)))
        record_tokens(rd, key, "lead", usage)
        if usage:  # a point on Lead's timeline: what Lead had spent when this role finished, at which step
            point = {"at": now(), "after": role_of(event), "step": run_meta(rd).get("step", ""),
                     "lead_total": usage.get("total", 0)}
            try:
                update_json(rd / "lead-timeline.json", lambda d: d.setdefault("points", []).append(point))
                import cupid_big
                cupid_big.mark(root, rd)  # a run that goes on for long becomes a big one
            except LockTimeout as e:
                log_line("hooks.log", f"lead timeline not recorded: {e}")
    if role_of(event) != "test":
        return 0
    marker = rd / ".verdicts-checked"
    since = marker.stat().st_mtime if marker.exists() else 0
    bad, seen = [], []
    try:
        for task, f in latest_verdicts(rd).items():
            if f.stat().st_mtime < since:
                continue
            r = check_verdict(f, rd, root)
            seen.append(r)
            if r["status"] == "invalid":
                bad.append(f"{f.name}: {'; '.join(r['reasons'])}")
        note_locked(rd, seen)
    except (OSError, LockTimeout) as e:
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
        record_tokens(rd, key, "lead", transcript_usage(event.get("transcript_path"), rd / ".tokens-cache",
                                                         run_windows(run_meta(rd))))
    return 0
