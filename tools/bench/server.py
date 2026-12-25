"""A stand-in for the Messages API, on localhost only. It plays each role from policy.py and logs every request.

Real Claude Code sends the requests, so the prompts, tool lists, hook effects and cache marks are the real ones; only
the model's words are scripted. Token counts are characters / CPT, an estimate (see README.md)."""
import gzip
import hashlib
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import policy

OUT, CPT = Path(os.environ["BENCH_OUT"]), 2.5
LOCK, CONV, CACHE = threading.Lock(), {}, set()


def toks(s):
    return max(1, round(len(s) / CPT))


def flat(b):
    """Every block in the order the prompt cache sees it: (where, text, cache mark, block)."""
    out = [("tools", json.dumps({k: v for k, v in t.items() if k != "cache_control"}, ensure_ascii=False),
            bool(t.get("cache_control")), None) for t in b.get("tools", [])
           if not t.get("defer_loading")]  # the API keeps deferred tools out of the cached prefix
    out += [("system", s["text"], bool(s.get("cache_control")), None) for s in b.get("system") or []
            if not s["text"].startswith("x-anthropic-billing")]
    for m in b["messages"]:
        for x in policy.blocks(m):
            t = x["text"] if x["type"] == "text" else policy.result_text(x) if x["type"] == "tool_result" else \
                x["name"] + json.dumps(x["input"], ensure_ascii=False) if x["type"] == "tool_use" else json.dumps(x)
            out.append((m["role"], t, bool(x.get("cache_control")), x))
    return out


def cache(model, rows):
    """(last block read from the cache, last block written). A hit needs the exact same prefix, found at or up to 20
    blocks before a cache mark, as the prompt caching docs describe. Entries never expire here."""
    h, hashes = hashlib.sha256(model.encode()), []
    for where, t, _, _ in rows:
        h.update(f"{where}\0{t}\1".encode("utf-8", "replace"))
        hashes.append(h.hexdigest())
    marks, got = [i for i, r in enumerate(rows) if r[2]], -1
    for m in marks:
        got = max(got, next((i for i in range(m, max(-1, m - 21), -1) if hashes[i] in CACHE), -1))
    CACHE.update(hashes[m] for m in marks)
    return got, marks[-1] if marks else -1


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def give(self, body, ctype="application/json"):
        self.send_response(200)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.give(b"{}")

    do_HEAD = do_GET

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        raw = gzip.decompress(raw) if self.headers.get("content-encoding") == "gzip" else raw
        b = json.loads(raw or b"{}")
        if "messages" not in b or "count_tokens" in self.path:
            return self.give(json.dumps({"input_tokens": round(len(raw) / CPT)}).encode())
        with LOCK:
            rows = flat(b)
            got, last = cache(b.get("model", ""), rows)
            role, key = policy.who(b)
            try:
                content = policy.step(CONV, role, key, b)
            except Exception:
                traceback.print_exc()
                content = [policy.text("BENCH ERROR " + traceback.format_exc()[-300:])]
            names = {x[3]["id"]: x[3] for x in rows if x[3] and x[3]["type"] == "tool_use"}
            split = [(policy.kind(w, t, x, names), toks(t), "read" if i <= got else "write" if i <= last else "input")
                     for i, (w, t, _, x) in enumerate(rows)]
            said = "".join(c.get("text") or c["name"] + json.dumps(c["input"]) for c in content)
            sums = {k: sum(r[1] for r in split if r[2] == k) for k in ("read", "write", "input")}
            with open(OUT / "requests.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"role": role, "key": key, "model": b.get("model"), "sums": sums, "out": toks(said),
                                     "split": split, "answer": said[:300]}) + "\n")
            if os.environ.get("BENCH_RAW"):
                with open(OUT / "raw.jsonl", "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"role": role, "key": key, "body": b, "answer": content}) + "\n")
        usage = {"input_tokens": sums["input"], "cache_creation_input_tokens": sums["write"],
                 "cache_read_input_tokens": sums["read"], "output_tokens": toks(said)}
        ev = [{"type": "message_start", "message": {
            "id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": b.get("model"), "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {**usage, "output_tokens": 1}}}]
        for i, c in enumerate(content):
            is_text = c["type"] == "text"
            ev += [{"type": "content_block_start", "index": i,
                    "content_block": {"type": "text", "text": ""} if is_text else {**c, "input": {}}},
                   {"type": "content_block_delta", "index": i, "delta": {"type": "text_delta", "text": c["text"]}
                    if is_text else {"type": "input_json_delta", "partial_json": json.dumps(c["input"])}},
                   {"type": "content_block_stop", "index": i}]
        stop = "tool_use" if any(c["type"] == "tool_use" for c in content) else "end_turn"
        ev += [{"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
               {"type": "message_stop"}]
        self.give("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in ev).encode(), "text/event-stream")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["BENCH_PORT"])), Handler).serve_forever()
