"""Cupid.js Codanna connector: Codanna's tools over MCP, without `codanna serve`.

`codanna serve` allows one server per index, so a second session in a project got "Connection closed". Here each
call runs `codanna mcp <tool> --watch`, which re-reads changed files and answers. Codanna's index takes one writer:
callers that refresh at the same moment answer from the old index, so calls take turns on a lock beside the index.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time

import cupid_cli as C

CALL_TIMEOUT = 120  # seconds; the first call after a big change re-reads every changed file
REFRESH_TRIES = 5   # another writer (a `codanna serve`, `codanna index`) can hold the index for a moment
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")

_TEXT, _INT, _NUM = {"type": "string"}, {"type": "integer", "minimum": 0}, {"type": "number"}
_BY_NAME = {"function_name": _TEXT, "symbol_id": {**_INT, "description": "Exact symbol, from another answer"}}
_SEARCH = {"query": _TEXT, "limit": _INT, "threshold": {**_NUM, "description": "Lowest similarity, 0 to 1"},
           "lang": _TEXT}
# name: (description, properties, required)
TOOLS = {
    "find_symbol": ("Find a symbol by its exact name.", {"name": _TEXT, "lang": _TEXT}, ["name"]),
    "search_symbols": ("Fuzzy text search over symbol names.",
                       {"query": _TEXT, "kind": _TEXT, "lang": _TEXT, "module": _TEXT, "limit": _INT}, ["query"]),
    "get_calls": ("What a function calls. Give function_name or symbol_id.", _BY_NAME, []),
    "find_callers": ("What calls a function. Give function_name or symbol_id.", _BY_NAME, []),
    "analyze_impact": ("Everything that depends on a symbol: calls, type use, composition. Give symbol_name or "
                       "symbol_id.", {"symbol_name": _TEXT, "symbol_id": _INT, "max_depth": _INT}, []),
    "semantic_search_docs": ("Find code by meaning.", _SEARCH, ["query"]),
    "semantic_search_with_context": ("Find code by meaning, with its docs, callers, calls and impact.", _SEARCH,
                                     ["query"]),
    "search_documents": ("Search indexed documents (markdown, text) by meaning.",
                         {"query": _TEXT, "collection": _TEXT, "limit": _INT}, ["query"]),
    "get_index_info": ("What the index holds.", {}, []),
}


def _run(exe: str, root, tool: str, args: dict, refresh: bool) -> tuple[int, str, str]:
    cmd = [exe, "mcp", tool, "--args", json.dumps(args)] + (["--watch"] if refresh else [])
    r = subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, timeout=CALL_TIMEOUT)
    err = re.sub(r"\x1b\[[0-9;]*m", "", r.stderr.decode("utf-8", "replace"))
    return r.returncode, r.stdout.decode("utf-8", "replace").strip(), err.strip()


def ask(tool: str, args: dict) -> tuple[str, bool]:
    """One lookup: (the answer, whether it's an error)."""
    exe = C.find_tool("codanna")
    if not exe:
        return "Codanna isn't installed or isn't on PATH. /js:doctor shows how to install it.", True
    import cupid_big
    root = cupid_big.index_root(C.project_root())  # a big run's worktree has an index of its own
    state, what, fix = C.codanna_index(root)
    if state != "ok":
        return f"Codanna can't answer here: {what}. Fix, {fix}", True
    try:
        try:
            with C.locked(root / ".codanna" / "cupid"):
                for n in range(REFRESH_TRIES):
                    code, text, err = _run(exe, root, tool, args, True)
                    stale = "reindex failed" in err
                    if not stale:
                        break
                    time.sleep(0.2 * (n + 1))
        except C.LockTimeout:
            stale = True
            code, text, err = _run(exe, root, tool, args, False)
    except subprocess.TimeoutExpired:
        return f"Codanna didn't answer in {CALL_TIMEOUT} seconds. Run `codanna index .` in {root}, then ask again.", True
    except OSError as e:
        return f"Codanna couldn't be run: {e}", True
    if not text:  # "not found" also exits 1, but says so on stdout: that's an answer
        return err or f"Codanna gave no answer (exit code {code})", code != 0
    if stale:
        text += "\n\nNote: the index couldn't be refreshed just now, so recent edits may be missing. Read the file."
    return text, False


def handle(msg: dict) -> dict | None:
    """The JSON-RPC reply to one message, or None for a notification."""
    if "id" not in msg or "method" not in msg:
        return None
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    def fail(code, why):
        return {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": code, "message": why}}

    if msg["method"] == "initialize":
        want = params.get("protocolVersion")
        result = {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "codanna", "version": "cupid"},
                  "instructions": "Code index of this project's main folder. Search by meaning or name first, then "
                                  "callers and impact by symbol_id, then open only the lines you need."}
    elif msg["method"] == "ping":
        result = {}
    elif msg["method"] == "tools/list":
        result = {"tools": [{"name": n, "description": d, "annotations": {"readOnlyHint": True},
                             "inputSchema": {"type": "object", "properties": p, "required": r}}
                            for n, (d, p, r) in TOOLS.items()]}
    elif msg["method"] == "tools/call":
        tool, args = params.get("name"), params.get("arguments") or {}
        if tool not in TOOLS or not isinstance(args, dict):
            return fail(-32602, f"unknown tool or bad arguments: {tool}")
        text, bad = ask(tool, {k: v for k, v in args.items() if v is not None})
        import cupid_big
        cupid_big.count(C.active_run(C.project_root()), "codanna", "questions failed" if bad else "questions answered")
        result = {"content": [{"type": "text", "text": text}], "isError": bad}
    else:
        return fail(-32601, f"unknown method: {msg['method']}")
    return {"jsonrpc": "2.0", "id": msg["id"], "result": result}


def serve() -> int:
    """MCP over stdio: one JSON message per line, until the client closes stdin."""
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not JSON"}}
        else:
            try:
                reply = handle(msg) if isinstance(msg, dict) else None
            except Exception as e:  # one bad call must not end the session's connection
                reply = {"jsonrpc": "2.0", "id": msg["id"],
                         "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}}
        if reply is not None:
            sys.stdout.buffer.write(json.dumps(reply).encode() + b"\n")
            sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(serve())
