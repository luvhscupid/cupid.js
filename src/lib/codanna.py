"""Codanna, the code finder, as tools for every role. Claude Code starts this for each session (.mcp.json).

Codanna's own server allows one session per project, so this asks its command line instead. The index lives in
.cupid/codanna, is made on the first question, and is brought up to date on every question after that.
"""
import json
import shutil
import subprocess
import sys
import time

TEXT, NUMBER = {"type": "string"}, {"type": "integer"}
WAITS = (0.5, 1, 2, 4, 8)  # Codanna lets one session write at a time; the others try again
NAME = {"function_name": TEXT, "symbol_id": NUMBER}
READY = {"anthropic/alwaysLoad": True}  # else Claude Code lists a tool by name only, and no role ever loaded one
UPFRONT = ("semantic_search_with_context", "find_callers")
TOOLS = {  # name: (description, arguments, required)
    "semantic_search_with_context": ("Find code by what it does. Returns places, callers and what they call.",
                                     {"query": TEXT, "limit": NUMBER}, ["query"]),
    "search_symbols": ("Find functions, classes and types by part of their name.",
                       {"query": TEXT, "kind": TEXT, "limit": NUMBER}, ["query"]),
    "find_symbol": ("Find a symbol by its exact name.", {"name": TEXT}, ["name"]),
    "find_callers": ("What calls this function.", NAME, []),
    "get_calls": ("What this function calls.", NAME, []),
    "analyze_impact": ("Everything that would be touched by changing this symbol.",
                       {"symbol_name": TEXT, "symbol_id": NUMBER, "max_depth": NUMBER}, []),
}


def run(root, *args, timeout):
    config = root / ".cupid" / "codanna" / "settings.toml"
    return subprocess.run([shutil.which("codanna"), "--config", str(config), *args], cwd=root, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=timeout, text=True, encoding="utf-8", errors="replace")


def make_index(root):
    from cupid import keep_out_of_git, write_text
    folder = root / ".cupid" / "codanna"
    keep_out_of_git(root)
    # json.dumps writes a quoted string that TOML reads the same way, backslashes included
    write_text(folder / "settings.toml", f"version = 1\nindex_path = {json.dumps(str(folder / 'index'))}\n"
               f"workspace_root = {json.dumps(str(root))}\n\n[indexing]\nindexed_paths = [{json.dumps(str(root))}]\n")
    for wait in (*WAITS, 0):
        done = run(root, "index", str(root), "--no-progress", timeout=900)
        if done.returncode == 0:
            write_text(folder / "ready", "")
        if (folder / "ready").is_file():  # made here, or by another session meanwhile
            return
        time.sleep(wait)
    raise OSError(f"Codanna couldn't index this project: {done.stderr.strip()[-600:]}")


def ask(root, tool, given):
    """One question. Return (answer, is it an error)."""
    try:
        if not (root / ".cupid" / "codanna" / "ready").is_file():
            make_index(root)
        args = ["mcp", tool, "--args", json.dumps(given)]
        for wait in (*WAITS, 0):
            answer = run(root, *args, "--watch", timeout=180)
            if "reindex failed" not in answer.stderr:
                break
            time.sleep(wait)
        else:
            answer = run(root, *args, timeout=180)
            answer.stdout += "\n(The newest edits may be missing: another session is updating the index.)"
    except subprocess.TimeoutExpired:
        return "Codanna took too long. Search with Grep instead.", True
    except OSError as problem:
        return f"{problem}\nSearch with Grep instead.", True
    if answer.stdout.strip():
        return answer.stdout.strip(), False
    return answer.stderr.strip()[-600:] or "nothing found", answer.returncode != 0


def reply(root, message):
    method, params = message.get("method"), message.get("params") or {}
    if method == "initialize":
        return {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "codanna", "version": "1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": about, "annotations": {"readOnlyHint": True}, "inputSchema": {
            "type": "object", "properties": arguments, "required": required}, **({"_meta": READY} if name in UPFRONT else {})}
            for name, (about, arguments, required) in TOOLS.items()] if shutil.which("codanna") else []}
    if method == "tools/call" and params.get("name") in TOOLS:
        text, failed = ask(root, params["name"], params.get("arguments") or {})
        return {"content": [{"type": "text", "text": text}], "isError": failed}
    return None


def serve(root):
    """MCP over stdio: one JSON message a line, until Claude Code closes it."""
    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or "id" not in message or "method" not in message:
            continue
        result = reply(root, message)
        answer = {"result": result} if result is not None else {"error": {"code": -32601, "message": "not known here"}}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], **answer}), flush=True)
