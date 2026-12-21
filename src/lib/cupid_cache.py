"""Cupid.js read cache and per-receiver compressor (spec 9.5, build stages 6 and 7).

Standard library only, called from `cupid state cache|compress|nudge`, so no new hook or helper.
Everything lives in the run's own folder, .cupid/runs/<run>/cache/, with one index.json listing every entry.
The model only ever picks line numbers; code keeps the must-keep lines and checks every pick, so nothing it
returns can reword or drop what matters. Evidence is never served from the cache or compressed in place.
"""
from __future__ import annotations

import calendar
import json
import re
import time
from pathlib import Path

import cupid_cli as C

RECEIVERS = ("work", "test", "lead")
VIEW_CAP = 60  # lines a receiver gets at most; under it, no model call is made

# Nudge thresholds: PLACEHOLDERS until tuned on a real install (spec 9.5, build stage 7).
NUDGE_BURN_TOKENS_30MIN = 400_000  # PLACEHOLDER: tokens recorded in the run's first 30 minutes
NUDGE_CONTEXT_SHARE = 0.5          # PLACEHOLDER: share of the context window one prompt filled
NUDGE_CONTEXT_WINDOW = 200_000     # PLACEHOLDER: window size the share is measured against

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PROGRESS = re.compile(r"(\r|^\s*\d{1,3}%|\[[=#>\-. ]{6,}\]|[█▓▒░]{4,}|^\s*[|/\\-]\s*$)")
PASSING = re.compile(r"(\bPASSED\b|^\s*(ok|✓|√)\s|\s(PASS|ok)\s*$|^\s*\.+\s*(\[\s*\d+%\])?\s*$)")
ERROR = re.compile(r"(error|fail|failed|failure|exception|traceback|assert|panic|fatal|\bE\s{2,})", re.I)
FILE_LINE = re.compile(r"(\S+\.\w+:\d+|File \"[^\"]+\", line \d+)")
FAILED_TEST = re.compile(r"(^FAILED\s|\bFAIL:|✗|×|\bnot ok\b)")
COUNTS = re.compile(r"\b(\d+)[ \t]+(passed|failed|errors?|skipped|tests?)\b", re.I)


# ---------------------------------------------------------------- folder and index

def cache_dir(rd: Path) -> Path:
    return rd / "cache"


def index_file(rd: Path) -> Path:
    return cache_dir(rd) / "index.json"


def add_entry(rd: Path, entry: dict) -> dict:
    def change(d):
        d["seq"] = d.get("seq", 0) + 1
        entry["seq"] = d["seq"]
        entry["at"] = C.now()
        d.setdefault("entries", []).append(entry)
    cache_dir(rd).mkdir(parents=True, exist_ok=True)
    C.update_json(index_file(rd), change)
    return entry


def entries(rd: Path) -> list[dict]:
    return (C.read_json(index_file(rd), {}) or {}).get("entries", [])


# ---------------------------------------------------------------- stage 6: read cache

def read(root: Path, rd: Path, path: str, role: str | None) -> dict:
    """Has this role already read this exact content in the run? If so: one line instead of the content."""
    if not role or role not in C.ROLES | {"lead"}:
        C.die("give the reader: --role lead|brain|work|test|digger")
    p = Path(path)
    p = (p if p.is_absolute() else Path.cwd() / p).resolve()
    if not C.is_inside(p, root):  # resolved, so a symlink that points outside counts as outside
        C.die(f"the read cache only serves files inside this project ({root}); read other files directly")
    if C.is_inside(p, rd / "evidence"):
        C.die("evidence is never served from the cache: read the raw .out file the evidence names (9.4)")
    if not p.is_file():
        C.die(f"no file {p}")
    h = C.sha256_file(p)
    last = next((e for e in reversed(entries(rd)) if e.get("kind") == "read" and e.get("path") == str(p)
                 and e.get("role") == role), None)
    if last and last["hash"] == h:
        return {"unchanged": True, "since_step": last["seq"], "copy": last["copy"],
                "note": f"unchanged since step {last['seq']}: you already have it; don't read it again"}
    copy = cache_dir(rd) / "files" / f"{h[:16]}{p.suffix}"
    copy.parent.mkdir(parents=True, exist_ok=True)
    if not copy.exists():
        copy.write_bytes(p.read_bytes())
    e = add_entry(rd, {"kind": "read", "path": str(p), "role": role, "hash": h,
                       "copy": str(copy.relative_to(rd))})
    return {"unchanged": False, "step": e["seq"], "changed_since_last_read": bool(last),
            "note": "read it normally"}


# ---------------------------------------------------------------- stage 7: compressor

def _source(rd: Path, src: str) -> tuple[str, str]:
    """The raw text to compress and a short label. An evidence file means its failing checks' raw output."""
    p = Path(src)
    p = (p if p.is_absolute() else (rd / p if (rd / p).exists() else Path.cwd() / p)).resolve()
    if not p.is_file():
        C.die(f"no file {p}")
    if p.suffix == ".json" and C.is_inside(p, rd / "evidence"):
        ev = C.read_json(p, {}) or {}
        parts = []
        for cid, c in sorted((ev.get("checks") or {}).items()):
            if c.get("exit") in (0, None):
                continue  # passing and manual checks: nothing for Work to read
            raw_file = p.with_suffix("") / str(c.get("output", ""))
            raw = raw_file.read_text(encoding="utf-8", errors="replace") if raw_file.is_file() else ""
            parts.append(f"$ {c.get('run', '')}\nexit {c.get('exit')}\n{raw}")
        return ("\n".join(parts) or "(no failing check output)"), p.stem
    return p.read_text(encoding="utf-8", errors="replace"), p.stem


def rules_cut(lines: list[str]) -> tuple[list[tuple[int, str]], int]:
    """The safe cuts, in plain code: colour codes, progress bars, passing tests, repeated lines."""
    kept, cut, prev = [], 0, None
    for i, raw in enumerate(lines):
        line = ANSI.sub("", raw).rstrip()
        if not line.strip() or PROGRESS.search(raw) or (PASSING.search(line) and not ERROR.search(line)):
            cut += 1
            continue
        if line == prev:
            cut += 1
            continue
        prev = line
        kept.append((i, line))
    return kept, cut


def must_keep(receiver: str, line: str) -> bool:
    if receiver == "work":
        return bool(ERROR.search(line) or FILE_LINE.search(line) or FAILED_TEST.search(line))
    if receiver == "test":
        return bool(line.startswith("$ ") or line.startswith("exit ") or COUNTS.search(line)
                    or FAILED_TEST.search(line))
    return False


def lead_line(text: str, label: str) -> str:
    """One status line, computed in code: the last summary line with counts, else how many checks failed."""
    summary = next((ln.strip() for ln in reversed(text.splitlines()) if len(COUNTS.findall(ln)) >= 1
                    and not ERROR.search(ln.replace("failed", "").replace("FAILED", ""))), None)
    exits = re.findall(r"^exit (\S+)$", text, re.M)
    failing = sum(1 for e in exits if e != "0")
    if summary:
        return f"{label}: {ANSI.sub('', summary)[:200]}"
    return f"{label}: " + (f"{failing} failing check(s)" if exits else "output saved")


def model_pick(receiver: str, candidates: list[tuple[int, str]], room: int) -> list[int] | None:
    """Ask the cheapest tier for line numbers only. Any bad answer means None: the rules-only cut is used."""
    numbered = "\n".join(f"{n}: {line[:300]}" for n, line in candidates)
    text = f"Reader: {receiver}\nKeep at most: {room}\n\n{numbered}\n"
    try:
        answer = C.tiny_answer("pick", text)
        picks = json.loads(re.search(r"\[[\d,\s]*\]", answer).group(0))
    except (SystemExit, AttributeError, ValueError, TypeError):
        return None
    valid = {n for n, _ in candidates}
    if not isinstance(picks, list) or any(not isinstance(x, int) or x not in valid for x in picks):
        return None  # a number that isn't one of the offered lines: thrown away
    return sorted(set(picks))[:room]


def compress(root: Path, rd: Path, src: str, receiver: str, use_model: bool = True) -> dict:
    if receiver not in RECEIVERS:
        C.die(f"receivers: {', '.join(RECEIVERS)}")
    text, label = _source(rd, src)
    full = cache_dir(rd) / "outputs" / f"{label}-{C.sha256_bytes(text.encode())[:12]}.txt"
    full.parent.mkdir(parents=True, exist_ok=True)
    if not full.exists():
        C.write_text_atomic(full, text)  # 1. save first: the full output stays for the whole run
    lines = text.splitlines()
    if receiver == "lead":
        view, how = [lead_line(text, label)], "rules"
    else:
        kept, _ = rules_cut(lines)                                         # 2. rules first
        keep = [(n, l) for n, l in kept if must_keep(receiver, l)]         # 3. must-keep, by code
        rest = [(n, l) for n, l in kept if not must_keep(receiver, l)]
        room = max(0, VIEW_CAP - len(keep))
        how = "rules"
        if len(rest) <= room:
            chosen = rest
        else:
            picks = model_pick(receiver, rest, room) if use_model else None   # 4. the model picks, never writes
            if picks is None:
                half = room // 2
                chosen = rest[:half] + rest[len(rest) - (room - half):] if room else []
                how = "rules (model pick unavailable or refused)"
            else:
                chosen = [(n, l) for n, l in rest if n in picks]
                how = "rules + model pick"
        ordered = sorted(keep + chosen)
        originals = set(ANSI.sub("", x).rstrip() for x in lines)
        if any(l not in originals for _, l in ordered) or any(k not in ordered for k in keep):  # 5. checked
            ordered, how = sorted(keep), "must-keep only (check failed)"
        view = [l for _, l in ordered]
    cut = max(0, len(lines) - len(view))
    view.append(f"[{cut} of {len(lines)} lines cut; full output: {full.relative_to(rd)}]")  # 6. pointer back
    e = add_entry(rd, {"kind": "output", "source": str(src), "receiver": receiver, "full": str(full.relative_to(rd)),
                       "lines": len(lines), "kept": len(view) - 1, "how": how})
    out = cache_dir(rd) / "views" / f"{e['seq']:04d}-{label}-{receiver}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    C.write_text_atomic(out, "\n".join(view) + "\n")
    return {"view": str(out.relative_to(rd)), "full": str(full.relative_to(rd)), "kept": len(view) - 1,
            "lines": len(lines), "how": how, "proof": "a view is never proof; the evidence files are"}


# ---------------------------------------------------------------- stage 7: the opt-in nudge

def compress_on(root: Path) -> bool:
    import cupid_doctor
    return bool(cupid_doctor.merged(root)[0].get("compress"))


def burn(rd: Path) -> dict:
    meta = C.run_meta(rd)
    start = _ts(meta.get("started"))
    tok = C.read_json(rd / "tokens.json", {}) or {}
    early = sum(int(v.get("total", 0)) for v in tok.values() if isinstance(v, dict)
                and start and _ts(v.get("at")) and _ts(v.get("at")) - start <= 1800)
    peak = max([int(v.get("context", 0)) for v in tok.values() if isinstance(v, dict)] + [0])
    return {"first_30min_tokens": early, "peak_context": peak,
            "peak_share": round(peak / NUDGE_CONTEXT_WINDOW, 3)}


def _ts(s) -> float | None:
    try:
        return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")) if s else None
    except (TypeError, ValueError):
        return None


def nudge_due(root: Path, rd: Path) -> str | None:
    """Once per run, by fixed thresholds, and only while compression is off."""
    if compress_on(root) or C.run_meta(rd).get("compress_nudged"):
        return None
    b = burn(rd)
    if b["first_30min_tokens"] >= NUDGE_BURN_TOKENS_30MIN:
        return f"this run used {b['first_30min_tokens']} tokens in its first 30 minutes"
    if b["peak_share"] >= NUDGE_CONTEXT_SHARE:
        return f"one prompt filled {int(b['peak_share'] * 100)}% of the context window"
    return None


def cmd(root: Path, a) -> int:
    rd = C.active_run(root)
    if a.sub == "cache":
        if not rd:
            C.die("no active run: the cache lives in a run's cache/ folder")
        act, rest = a.slug or "list", list(a.text or [])
        if act == "read":
            C.out(read(root, rd, rest[0] if rest else "", a.role))
        elif act == "list":
            C.out({"index": str(index_file(rd).relative_to(root)), "entries": entries(rd)})
        elif act == "get":
            e = next((x for x in entries(rd) if str(x["seq"]) == (rest[0] if rest else "")), None)
            if not e:
                C.die("no such entry: cupid state cache list shows them")
            C.out({**e, "path": str((rd / (e.get("full") or e.get("copy", ""))).resolve())})
        else:
            C.die("cache actions: read, list, get")
        return 0
    if a.sub == "compress":
        if not rd:
            C.die("no active run: compressed views live in a run's cache/ folder")
        C.out(compress(root, rd, a.slug or "", a.receiver or "work"))
        return 0
    if a.sub == "nudge":
        if not rd:
            C.die("no active run")
        if a.slug == "done":
            meta = C.run_meta(rd)
            meta["compress_nudged"] = C.now()
            C.save_meta(rd, meta)
            C.out({"nudged": True})
        else:
            C.out({"due": nudge_due(root, rd), "burn": burn(rd), "compress": compress_on(root),
                   "thresholds": {"first_30min_tokens": NUDGE_BURN_TOKENS_30MIN, "context_share":
                                  NUDGE_CONTEXT_SHARE, "window": NUDGE_CONTEXT_WINDOW, "placeholder": True}})
        return 0
    return 1
