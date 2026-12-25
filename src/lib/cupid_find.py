"""Finding files through Everything (voidtools, Windows only), a map of a long code file from Codanna, and asking whether
a tool really answers.

Stands alone (standard library, nothing from Cupid), so the same file serves both builds of Cupid.js.
Everything keeps an index of whole drives, so a lookup doesn't walk the folders. `es.exe` is its command line; it needs
Everything itself running in the user's session (its Windows service alone isn't enough: es says error 8). Only files
inside the folder that was asked for are ever returned, and an answer that can't be trusted is no answer (None): the
caller then lets the normal search run."""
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
from pathlib import Path

WINDOWS = os.name == "nt"
SKIP = (".git", ".codanna", ".cupid", "node_modules", "__pycache__", ".venv", "venv")
MOST = 20_000   # files taken from Everything for one question; more than that is no useful answer
ES_WAIT = 5     # seconds
ES_ERRORS = {8: "Everything isn't running in your session (its Windows service alone isn't enough)",
             7: "Everything didn't take the question"}


def glob_regex(pattern: str) -> re.Pattern:
    """A glob as Claude Code's Glob reads it: ** crosses folders, {a,b} is either; no slash means any depth."""
    p = pattern.replace("\\", "/").removeprefix("./")
    if "/" not in p:
        p = "**/" + p
    out, i, depth = "", 0, 0
    while i < len(p):
        c = p[i]
        if p.startswith("**/", i):
            out, i = out + "(?:[^/]+/)*", i + 3
            continue
        if p.startswith("**", i):
            out, i = out + ".*", i + 2
            continue
        if c == "[" and "]" in p[i + 2:]:
            end = p.index("]", i + 2)
            inner = p[i + 1:end].replace("\\", "\\\\")
            out, i = out + "[" + ("^" + inner[1:] if inner[0] in "!^" else inner) + "]", end + 1
            continue
        if c == "{" and "}" in p[i:]:
            out, depth = out + "(?:", depth + 1
        elif c == "}" and depth:
            out, depth = out + ")", depth - 1
        elif c == "," and depth:
            out += "|"
        else:
            out += {"*": "[^/]*", "?": "[^/]"}.get(c) or re.escape(c)
        i += 1
    return re.compile(out + r"\Z", re.I if WINDOWS else 0)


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


def find_files(folder: Path, pattern: str) -> list[str] | None:
    """Files in `folder` that fit the glob, relative and with forward slashes. None: let the normal search answer
    (Everything isn't there, or it found nothing, which can also mean a file too new for its index)."""
    folder = Path(folder).resolve()
    last = pattern.replace("\\", "/").rsplit("/", 1)[-1]
    # only plain wildcards mean the same to Everything; the rest is filtered here
    found, _ = _es(folder, last if re.fullmatch(r"[\w.*?-]+", last) and last.strip("*") else "", MOST)
    if not found or len(found) >= MOST:
        return None
    fits, base, out = glob_regex(pattern), len(str(folder).rstrip("\\/")) + 1, []
    for f in found:
        if not os.path.normcase(f).startswith(os.path.normcase(str(folder).rstrip("\\/") + os.sep)):
            continue  # never anything outside the folder
        rel = f[base:].replace("\\", "/")
        if fits.match(rel) and not any(d in SKIP for d in rel.split("/")[:-1]) and os.path.isfile(f):
            out.append(rel)
    return sorted(out) or None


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
LISTED = 200        # files named in one answer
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


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def instead(event: dict, project: Path, index_root: Path, seen: Path, files: bool = True, maps: bool = True) -> tuple[str, str]:
    """(the tool, its answer) for a role's Glob or whole Read of a long code file, or ("", "") to let the call run.
    Never a dead end: a search nothing answered runs as usual, a read of part of a file always runs, and so does a
    second whole read of the same file by the same agent (`seen` keeps those)."""
    ti, cwd = event.get("tool_input") or {}, Path(event.get("cwd") or project)
    project = Path(project).resolve()
    if event.get("tool_name") == "Glob" and files:
        folder, pattern = (cwd / str(ti.get("path") or ".")).resolve(), str(ti.get("pattern") or "")
        if not pattern or os.path.isabs(pattern) or ".." in pattern or not _inside(folder, project):
            return "", ""
        found = find_files(folder, pattern)
        if not found:
            return "", ""
        more = f"\n... and {len(found) - LISTED} more: ask for a narrower pattern" if len(found) > LISTED else ""
        return "everything", (f"Everything answered this search. {len(found)} files in {folder.as_posix()} fit "
                              f"{pattern}:\n" + "\n".join(found[:LISTED]) + more)
    if event.get("tool_name") != "Read" or not maps or any(ti.get(k) for k in ("offset", "limit", "pages")):
        return "", ""
    f = (cwd / str(ti.get("file_path") or "")).resolve()
    try:
        if f.suffix.lower() not in CODE or not _inside(f, project) or f.stat().st_size < LONG_FILE:
            return "", ""
        with open(f, encoding="utf-8", errors="replace") as fh:
            lines = sum(1 for _ in fh)
        known = seen.read_text(encoding="utf-8").splitlines() if seen.is_file() else []
        line = f"{event.get('agent_id') or event.get('session_id') or ''} {f}"
        text = None if line in known else code_map(index_root, f)
        if not text:
            return "", ""
        with open(seen, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        return "", ""
    return "codanna", (f"{f.name} has {lines:,} lines, so here is Codanna's map of it (line, name). Read the part "
                       "you need with offset and limit. If you really need all of it, read it again the same way.\n" + text)


def in_place(answer: str) -> str:
    """The hook's output. The answer goes along as context, because context-mode refuses whole reads of long files too, and
    of two refusals only one reaches the model; context always does (tried with the real Claude Code, 2.1.358)."""
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "additionalContext": answer,
        "permissionDecisionReason": "not an error: Cupid.js answered this one itself, the answer is right below"}})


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
