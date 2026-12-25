"""A map of a long code file from Codanna, wide file searches through Everything (voidtools, Windows only), and asking
whether a tool really answers.

Stands alone (standard library, nothing from Cupid), so the same file serves both builds of Cupid.js.
Everything keeps an index of whole drives. Inside one project that gains nothing (Windows CI: 12 ms to walk the project,
about 80 ms to ask Everything), so a search there runs as usual. Over a whole drive it's the other way round: 0.2 seconds
against more than 90. `es.exe` is its command line; it needs Everything itself running in the user's session (its Windows
service alone isn't enough: es says error 8)."""
from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePath, PureWindowsPath

WINDOWS = os.name == "nt"
SKIP = (".git", ".codanna", ".cupid", "node_modules", "__pycache__", ".venv", "venv")
ES_WAIT = 5     # seconds
ES_ERRORS = {8: "Everything isn't running in your session (its Windows service alone isn't enough)",
             7: "Everything didn't take the question"}


def es_path() -> str | None:
    return shutil.which("es") if WINDOWS else None


def _es(folder: Path, name: str, most: int) -> tuple[list[str] | None, str]:
    """Files under `folder` whose name fits, or (None, why not)."""
    exe = es_path()
    if not exe:
        return None, "Everything's command line tool (es.exe) isn't on PATH"
    fd, tmp = tempfile.mkstemp(prefix="cupid-es-", suffix=".txt")  # es prints in the console's code page; a file is UTF-8
    os.close(fd)
    try:
        ask = [exe, "-timeout", "2000", "-n", str(most), "-export-txt", tmp, "-path", str(folder), "/a-d"]
        r = subprocess.run(ask + ([name] if name else []), stdin=subprocess.DEVNULL, capture_output=True, timeout=ES_WAIT)
        if r.returncode:
            return None, ES_ERRORS.get(r.returncode, f"es.exe ended with error {r.returncode}")
        return Path(tmp).read_text(encoding="utf-8-sig", errors="replace").splitlines(), ""
    except subprocess.TimeoutExpired:
        return None, f"Everything didn't answer in {ES_WAIT} seconds"
    except OSError as e:
        return None, f"es.exe couldn't be run: {e}"
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def everything_state(folder: Path) -> tuple[bool, str, str]:
    """(it answers for this folder, what was found, the fix)."""
    found, why = _es(folder, "", 1)
    if found:
        return True, f"answers for this folder ({es_path()})", ""
    if found is None:
        fix = "get es.exe from voidtools.com and put it in a folder on PATH" if not es_path() else \
            "start Everything (it can sit in the tray), then try again"
        return False, why, fix
    return False, "Everything knows no files in this folder", \
        "add this drive or folder in Everything: Tools > Options > Indexes"


# A command that walks folders: what it is, and what has to be in it to go deep. `find` always does.
WALKS = re.compile(r"(?:^|[;&|(\n]\s*|\b(?:cmd|powershell|pwsh)\S*\s[^;&|\n]*?)(?P<what>find|ls|dir|where|gci|get-childitem)(?:\.exe)?\s"
                   r"(?P<rest>[^;&|\n]*)", re.I)
DEEP = {"ls": r"(?:^|\s)-\w*R", "dir": r"/s\b", "where": r"/r\b", "gci": r"-r(?:ec\w*)?\b", "get-childitem": r"-r(?:ec\w*)?\b"}
PLACE = re.compile(r"""(?:^|\s)(?:"((?:[A-Za-z]:|/)[^"]*)"|'((?:[A-Za-z]:|/)[^']*)'|((?:[A-Za-z]:|/)[^\s"']*))""")
NAMED = re.compile(r"""(?:-i?name|-filter|-include)\s+["']?([^\s"']+)""", re.I)


def wide_search(event: dict, project: Path) -> tuple[str, str] | None:
    """(the folder, the file name or "") when a role is about to walk a folder outside the project, else None."""
    ti = event.get("tool_input") or {}
    if event.get("tool_name") == "Glob":
        where, name = str(ti.get("path") or ""), str(ti.get("pattern") or "").replace("\\", "/").rsplit("/", 1)[-1]
        found = [(where, name)] if where else []
    else:
        found = []
        for m in WALKS.finditer(str(ti.get("command") or "")[:4000]):
            what, rest = m["what"].lower(), m["rest"]
            if what in DEEP and not re.search(DEEP[what], rest, 0 if what == "ls" else re.I) or re.search(r"-(max)?depth\s+[0-3]\b", rest, re.I):
                continue
            named = NAMED.search(rest)
            for place in PLACE.finditer(rest):
                where = next(g for g in place.groups() if g is not None)
                if what in ("dir", "where") and re.fullmatch(r"/[a-z](?::?[a-z-]*)?", where, re.I):
                    continue  # a switch like /s or /a-d, not Git Bash's /c
                found.append((where, named[1] if named else ""))
                break
    for where, name in found:
        drive = re.match(r"^/([A-Za-z])(/.*)?$", where)  # Git Bash writes C:\ as /c/
        where = f"{drive[1].upper()}:{drive[2] or '/'}" if drive else where
        if not name and re.search(r"[^\\/:]+\.[^\\/]+$|[*?]", where):  # dir /s C:\python.exe: the last part is the name
            where, name = re.split(r"[\\/](?=[^\\/]*$)", where, maxsplit=1)
            where += "/" if where.endswith(":") else ""
        if re.match(r"^[A-Za-z]:", where) and not _inside(PureWindowsPath(where), PureWindowsPath(str(project))):
            return str(PureWindowsPath(where)), name.strip("*/\\") and name
    return None


def mcp_tools(cmd: list[str], cwd: Path, wait: float = 15) -> tuple[list[str] | None, str]:
    """Start an MCP server the way Claude Code does and ask for its tools: (their names, "") or (None, why not).
    Being installed says little: with a Node.js that's too old, context-mode starts and offers only its doctor."""
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError as e:
        return None, f"it couldn't be started: {e}"
    lines: queue.Queue = queue.Queue()

    def reader():
        with p.stdout:
            for ln in p.stdout:
                lines.put(ln)
        lines.put(None)

    threading.Thread(target=reader, daemon=True).start()
    ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
               "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "cupid", "version": "1"}}},
           {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    try:
        p.stdin.write("".join(json.dumps(m) + "\n" for m in ask).encode())
        p.stdin.flush()
        end = time.monotonic() + wait
        while True:
            ln = lines.get(timeout=max(0.01, end - time.monotonic()))
            if ln is None:
                return None, "it stopped before it answered"
            try:
                msg = json.loads(ln)
            except ValueError:
                continue
            if isinstance(msg, dict) and msg.get("id") == 2:
                return [str(t.get("name")) for t in (msg.get("result") or {}).get("tools", [])], ""
    except queue.Empty:
        return None, f"it didn't answer in {wait:.0f} seconds"
    except OSError:
        return None, "it stopped before it answered"
    finally:
        p.kill()
        p.wait()
        try:
            p.stdin.close()
        except OSError:
            pass  # it was gone before it read everything


LONG_FILE = 16_000  # bytes; context-mode sends whole reads over 16 KB away too, so the map is there when that happens
MAP_KINDS = {"Function", "Method", "Class", "Struct", "Enum", "Trait", "Interface", "TypeAlias", "Macro"}
MAP_CHARS = 9_000
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".cs", ".c", ".h", ".cpp",
        ".hpp", ".rb", ".php", ".swift", ".scala", ".lua", ".sh", ".ps1"}


def code_map(index_root: Path, file: Path) -> str | None:
    """What a long code file holds and at which lines, from Codanna's index of `index_root`. None: no map to give."""
    exe = shutil.which("codanna")
    try:
        rel = Path(file).resolve().relative_to(Path(index_root).resolve()).as_posix()
    except ValueError:
        return None
    if not exe or not (Path(index_root) / ".codanna").is_dir():
        return None
    try:  # --watch reads changed files again first, so a file Work just edited is mapped as it is now
        r = subprocess.run([exe, "mcp", "search_symbols", "--watch", "--json", "--args", '{"query": "*", "limit": 200000}'],
                           cwd=index_root, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        found = json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("data") or []
        rows = [s["symbol"] for s in found if isinstance(s, dict) and isinstance(s.get("symbol"), dict)]
        rows = sorted((int(s["line"]), str(s["name"]), " ".join(str(s.get("signature") or "").split())) for s in rows
                      if str(s.get("file_path", "")).replace("\\", "/").removeprefix("./") == rel and s.get("kind") in MAP_KINDS)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired):
        return None
    if len(rows) < 3:  # nothing worth steering by
        return None
    for width in (90, 40, 0):  # the signatures get shorter before any name is left out
        text = "\n".join(f"{n} {name}{' ' + sig[:width] if width and sig else ''}" for n, name, sig in rows)
        if len(text) <= MAP_CHARS:
            break
    cut = text[:MAP_CHARS].rsplit("\n", 1)[0] if len(text) > MAP_CHARS else text
    left = len(rows) - cut.count("\n") - 1
    return cut + (f"\n... and {left} more, not listed: Grep this file for them" if left else "")


def _inside(path: PurePath, folder: PurePath) -> bool:
    return path == folder or folder in path.parents


def _again(seen: Path, line: str) -> bool:
    """Whether this very call was answered before; notes it."""
    if seen.is_file() and line in seen.read_text(encoding="utf-8").splitlines():
        return True
    with open(seen, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return False


def instead(event: dict, project: Path, index_root: Path, seen: Path, wide: bool = True, maps: bool = True) -> tuple[str, str]:
    """(the tool, what it says) in place of a role's call, or ("", "") to let the call run. Never a dead end: the same call
    once more by the same agent always runs (`seen` keeps those), and so does a read of part of a file."""
    ti, cwd = event.get("tool_input") or {}, Path(event.get("cwd") or project)
    who, project = str(event.get("agent_id") or event.get("session_id") or ""), Path(project).resolve()
    try:
        if event.get("tool_name") in ("Bash", "Glob"):
            found = wide_search(event, project) if wide and es_path() else None
            if not found or not everything_state(Path(found[0]))[0] or \
                    _again(seen, f"{who} {found} {ti.get('command') or ti.get('pattern')}".replace("\n", " ")):
                return "", ""
            return "everything", (f"This would walk {found[0]}, outside the project, folder by folder, which can take minutes. Everything has "
                                  f"it in an index. Run this with Bash: es -n 50 -path \"{found[0]}\" {found[1] or '<the file name>'}\n"
                                  "If you really need the slow search, run it again the same way.")
        if event.get("tool_name") != "Read" or not maps or any(ti.get(k) for k in ("offset", "limit", "pages")):
            return "", ""
        f = (cwd / str(ti.get("file_path") or "")).resolve()
        if f.suffix.lower() not in CODE or not _inside(f, project) or f.stat().st_size < LONG_FILE:
            return "", ""
        with open(f, encoding="utf-8", errors="replace") as fh:
            lines = sum(1 for _ in fh)
        text = code_map(index_root, f)
        if not text or _again(seen, f"{who} {f}"):
            return "", ""
    except OSError:
        return "", ""
    return "codanna", (f"{f.name} has {lines:,} lines, so here is Codanna's map of it (line, name). Read the part you need with offset "
                       "and limit. If you really need all of it, read it again the same way.\n" + text)


def in_place(answer: str) -> str:
    """The hook's output. The answer goes along as context, because context-mode refuses whole reads of long files too, and
    of two refusals only one reaches the model; context always does (tried with the real Claude Code, 2.1.358)."""
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "additionalContext": answer,
        "permissionDecisionReason": "not an error: Cupid.js has something quicker, right below"}})


def main() -> int:
    """As a hook of its own: cupid_find.py <project> <folder with the index> <file for what was mapped>."""
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        answer = instead(json.loads(sys.stdin.read() or "{}"), *(Path(a) for a in sys.argv[1:4]))[1]
    except (ValueError, TypeError, AttributeError):
        return 0
    if answer:
        print(in_place(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main())
