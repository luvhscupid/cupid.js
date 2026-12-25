"""Big and long runs: Codanna, context-mode and Everything (Windows) have to work there, and the program uses them itself.

Told in words, a role can skip a tool, and an installed tool can be dead without anyone noticing (a real run: every check
said Codanna was there, and no role could reach it). So for a run that counts as big, preflight asks each tool a real
question, Codanna gets an index of the run's own worktree, and the role-scope hook steps in at two costly calls: a whole read
of a long code file (Codanna's map of it instead) and a search over folders outside the project (the same through
Everything). A small run gets none of this."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import cupid_cli as C
import cupid_find as F

BIG_FILES = 200  # PLACEHOLDERS, to be measured on real runs: code files in the project,
LONG_TURNS = 12  # and role turns so far (a small run without trouble takes about 8)


def marker(root: Path) -> Path:
    """There while the active run is big: the launcher looks at this before it starts Python for a Read or Glob."""
    return C.cupid_dir(root) / "big"


def why_big(root: Path, rd: Path) -> str:
    """Why this run counts as big or long, or "". The helper decides, never a model."""
    meta = C.run_meta(rd)
    if meta.get("big"):  # once big, always big: a run doesn't change its rules halfway back
        return str(meta["big"])
    if C.task_ids(rd) and C.planned_judge(rd) == "each":  # the same line that decides how a run is judged
        return f"{len(C.task_ids(rd))} tasks" + (", one of them large" if C.run_size(rd) == "large" else "")
    files = (C._git(["ls-files"], cwd=root, check=False) or "").splitlines()
    code = sum(Path(f).suffix.lower() in C.CODE_EXTS and not set(f.lower().split("/")[:-1]) & C.NOT_CODE for f in files)
    if code >= BIG_FILES:
        return f"{code} code files in the project"
    turns = len((C.read_json(rd / "lead-timeline.json", {}) or {}).get("points") or [])
    return f"{turns} role turns so far" if turns >= LONG_TURNS else ""


def mark(root: Path, rd: Path) -> str:
    why = why_big(root, rd)
    if why:
        if not C.run_meta(rd).get("big"):
            C.update_json(rd / "run.json", lambda m: m.update(big=why))
        C.write_text_atomic(marker(root), rd.name + "\n")
    else:
        unmark(root)
    return why


def unmark(root: Path) -> None:
    try:
        marker(root).unlink()
    except OSError:
        pass


def _context_mode() -> tuple[bool, str, str]:
    found = C.installed_plugin("context-mode")
    if not found or not Path(found).is_dir():
        return True, C.find_tool("context-mode") or "", ""  # only on PATH: preflight's own line says whether it's there
    for f in (C.claude_plugins_dir().parent / "settings.json", C.project_root() / ".claude" / "settings.json",
              C.project_root() / ".claude" / "settings.local.json"):
        for key, on in ((C.read_json(f, {}) or {}).get("enabledPlugins") or {}).items():
            if key.split("@")[0] == "context-mode" and on is False:
                return False, f"installed, but switched off in {f}", "switch it on: claude plugin enable context-mode"
    servers = (C.read_json(Path(found) / ".claude-plugin" / "plugin.json", {}) or {}).get("mcpServers")
    server = servers.get("context-mode") if isinstance(servers, dict) else None
    if not isinstance(server, dict) or not server.get("command"):
        return True, "installed (this version doesn't say how it starts, so it wasn't tried)", ""
    cmd = [str(x).replace("${CLAUDE_PLUGIN_ROOT}", str(found)) for x in [server["command"], *(server.get("args") or [])]]
    names, why = F.mcp_tools([shutil.which(cmd[0]) or cmd[0], *cmd[1:]], C.project_root())
    if names is None:
        return False, f"installed, but {why}", "run /context-mode:ctx-doctor, then preflight again"
    if "ctx_search" not in names:
        return False, "it starts, but without its search: most often Node.js is too old", \
            "install Node.js 24.15 or newer, restart Claude Code, then preflight again"
    return True, "answers", ""


def preflight_rows(root: Path, rd: Path, skipped: dict) -> list[tuple[str, bool, str, str]]:
    """(name, ok, detail, fix) for a big run: each tool is asked something real, not just looked for."""
    why = mark(root, rd)
    if not why:
        return []
    rows = [("big run", True, f"{why}: Codanna, context-mode and, on Windows, Everything have to answer", "")]

    def add(tool, name, ok, detail, fix):
        rows.append((name, ok, detail, "" if ok else fix + f"; or, on the user's word, cupid state skip {tool} --reason \"...\""))

    if "codanna" not in skipped and C.find_tool("codanna") and C.codanna_index(root)[0] == "ok":
        import cupid_codanna
        text, bad = cupid_codanna.ask("get_index_info", {})
        add("codanna", "codanna answers", not bad, "" if not bad else text[:300],
            f'in {root}: codanna index {" ".join(C.code_folders(root))}')
    if "context-mode" not in skipped and C.find_tool("context-mode"):
        ok, detail, fix = _context_mode()
        add("context-mode", "context-mode answers", ok, detail, fix)
    if F.WINDOWS:
        if "everything" in skipped:
            rows.append(("everything", True, f"skipped by the user: {skipped['everything'].get('reason', '')}", ""))
        else:
            add("everything", "everything answers", *F.everything_state(root))
    return rows


def index_worktree(root: Path, rd: Path) -> None:
    """A big run's worktree gets its own Codanna index, so what Work changed is in the answers. A few seconds; when it
    fails, the main tree's index goes on answering, as in a small run."""
    wt, exe = rd / "wt", shutil.which("codanna")
    if not C.run_meta(rd).get("big") or not exe or not (root / ".codanna").is_dir() or (wt / ".codanna").is_dir() or \
            "codanna" in C.overrides(C.run_meta(rd)) or not C._git(["check-ignore", ".codanna/index"], cwd=wt, check=False):
        return
    # .cupid/ ignores itself, and Codanna goes by that, so it would index nothing here; this file, above the worktree,
    # lets it in again. The project's own ignore files, inside the worktree, still count.
    C.write_text_atomic(rd / ".codannaignore", "!wt/\n!wt/**\n" + "".join(
        f"{d}/\n" for d in (*(x for x in F.SKIP if x != ".cupid"), "dist", "build", "target", "vendor", "coverage")))
    extras = [f for f in (wt / ".codannaignore", wt / ".fastembed_cache") if not os.path.lexists(f)]
    for cmd in (["init"], ["index", *C.code_folders(wt)], ["mcp", "search_symbols", "query:*", "limit:1"]):
        try:
            r = subprocess.run([exe, *cmd], cwd=wt, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
            done = r.returncode == 0 and not (cmd[0] == "mcp" and b"No results" in r.stdout)  # an empty index is none
        except (OSError, subprocess.TimeoutExpired):
            done = False
        if not done:
            shutil.rmtree(wt / ".codanna", ignore_errors=True)
            break
    for f in extras:  # what `codanna init` leaves beside its folder would look like files Work made
        if f.is_symlink() or f.is_file():
            f.unlink()
        elif f.is_dir():
            shutil.rmtree(f, ignore_errors=True)


def index_root(root: Path) -> Path:
    """Whose index answers: the active big run's worktree once it has one, else the project."""
    rd = C.active_run(root)
    wt = rd / "wt" if rd else None
    return wt if wt and (wt / ".codanna").is_dir() and C.run_meta(rd).get("big") else root


def count(rd: Path | None, tool: str, what: str) -> None:
    """tools.json: how often each tool was used in this run, so "did the roles use it" has an answer."""
    if not rd:
        return
    try:
        def add(d):
            t = d.setdefault(tool, {})
            t[what] = t.get(what, 0) + 1
        C.update_json(rd / "tools.json", add)
    except (OSError, ValueError, C.LockTimeout):
        pass  # a count must never break an answer


def used(rd: Path) -> str:
    """One line for state.md, or ""."""
    d = C.read_json(rd / "tools.json", {}) or {}
    return "; ".join(f"{t}: " + ", ".join(f"{n} {w}" for w, n in sorted(v.items())) for t, v in sorted(d.items())
                     if isinstance(v, dict))


def answer(event: dict, root: Path, rd: Path) -> str | None:
    """What a role gets in place of this Read, Glob or Bash call, or None to let it run (cupid_find.instead)."""
    meta = C.run_meta(rd)
    if not meta.get("big"):
        return None
    skipped, base = C.overrides(meta), index_root(root)
    f = Path(event.get("cwd") or root) / str((event.get("tool_input") or {}).get("file_path") or "")
    tool, text = F.instead(event, root, base if C.is_inside(f, base) else root, rd / ".mapped",
                           wide="everything" not in skipped and C.role_of(event) in ("work", "test"), maps="codanna" not in skipped)
    if text:
        count(rd, tool, "wide searches sent there" if tool == "everything" else "maps given for a long file")
    return text or None
