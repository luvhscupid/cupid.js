"""Evo run records (private build only; tools/release.py removes this file).

Called by the SessionEnd hook. Records every finished run without any model call, and
marks an analysis as due by decision D6: after any FAIL, BLOCKED or user correction,
plus every 5th clean run.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import cupid_cli as c


def _record_for(rd: Path, meta: dict, project: str) -> dict:
    tries: dict[str, list[str]] = {}  # task id -> verdicts in try order (RUN is the run verdict)
    for p in sorted((rd / "verdict").glob("*.json")):
        m = re.match(r"^(.+)-(\d+)\.json$", p.name)
        if m:
            tries.setdefault(m.group(1), []).append((c.read_json(p, {}) or {}).get("verdict", "?"))
    blocked = sum(1 for p in (rd / "work").glob("*.md")
                  if p.read_text(encoding="utf-8", errors="replace").lstrip().startswith("BLOCKED"))
    corrections = sum(1 for e in meta.get("log", []) if str(e.get("step", "")).lower().startswith("correction"))
    fails = sum(v.count("FAIL") for v in tries.values())
    blocked += sum(v.count("BLOCKED") + v.count("SPEC_GAP") for v in tries.values())  # 0.8.0: Test's too, not only Work's
    return {
        "project": project, "run": meta.get("id"), "mode": meta.get("mode"), "status": meta.get("status"),
        "started": meta.get("started"), "ended": meta.get("ended"),
        "verdicts": tries, "retries": sum(max(len(v) - 1, 0) for v in tries.values()),
        "fails": fails, "blocked": blocked, "corrections": corrections,
        "incident": (rd / "incident.md").exists(),
        "lessons": len(c.collect_lessons(rd)),
        "tokens": _tokens(rd),
    }


def _tokens(rd: Path) -> dict:
    """Totals per role from tokens.json (written by the SubagentStop and SessionEnd hooks)."""
    per_role: dict[str, int] = {}
    for rec in (c.read_json(rd / "tokens.json", {}) or {}).values():
        per_role[rec.get("role", "?")] = per_role.get(rec.get("role", "?"), 0) + int(rec.get("total", 0))
    return {"per_role": per_role, "total": sum(per_role.values())}


def record(root: Path, data: Path) -> int:
    """One recorder at a time: two sessions ending together must not lose a run or a count."""
    try:
        with c.locked(data / "evo" / "counter.json"):
            return _record(root, data)
    except c.LockTimeout as e:
        c.log_line("hooks.log", f"evo record skipped: {e}")
        return 0


def _record(root: Path, data: Path) -> int:
    runs = root / ".cupid" / "runs"
    if not runs.is_dir():
        return 0
    project = hashlib.sha256(str(root).encode()).hexdigest()[:12]
    evo = data / "evo"
    counter = c.read_json(evo / "counter.json", {"clean_since_analysis": 0}) or {"clean_since_analysis": 0}
    due = c.read_json(evo / "due.json", {"runs": []}) or {"runs": []}
    for rd in sorted(p for p in runs.iterdir() if p.is_dir()):
        meta = c.run_meta(rd)
        if not meta or meta.get("status") == "active" or meta.get("evo_recorded"):
            continue
        rec = _record_for(rd, meta, project)
        c.write_json(evo / "runs" / f"{project}-{rec['run']}.json", rec)
        c.update_json(rd / "run.json", lambda m: m.__setitem__("evo_recorded", c.now()))
        if rec["fails"] or rec["blocked"] or rec["corrections"]:
            due["runs"].append({"run": f"{project}-{rec['run']}", "why": "fail, blocked or correction"})
        else:
            counter["clean_since_analysis"] += 1
            if counter["clean_since_analysis"] % 5 == 0:
                due["runs"].append({"run": f"{project}-{rec['run']}", "why": "5th clean run"})
    c.write_json(evo / "counter.json", counter)
    if due["runs"]:
        c.write_json(evo / "due.json", due)
    return 0


def due_runs(data: Path) -> list[dict]:
    return (c.read_json(data / "evo" / "due.json", {"runs": []}) or {}).get("runs") or []


def due_line(data: Path) -> str | None:
    """One line for the user when an analysis is due (0.7.3): before, nothing told them."""
    runs = due_runs(data)
    if not runs:
        return None
    return (f"Tell the user once, in one line: an analysis of {len(runs)} recorded Cupid.js "
            f"run{'s' if len(runs) != 1 else ''} is due; they can type /js:evo to review it (nothing changes "
            "without their GO).")


def cmd(a) -> int:
    """cupid state evo [due|done [<run> ...]]: list what's due, or clear the runs a finished analysis covered."""
    data = c.data_dir()
    action = a.slug or "due"
    runs = due_runs(data)
    if action == "due":
        c.out({"due": runs})
        return 0
    if action != "done":
        c.die("cupid state evo [due|done [<run> ...]]", 2)
    want = set(a.text or [])
    cleared = [r for r in runs if not want or r.get("run") in want]
    unknown = sorted(want - {r.get("run") for r in runs})
    if unknown:
        c.die("not due, so not cleared: " + ", ".join(unknown))
    with c.locked(data / "evo" / "counter.json"):  # the same lock the recorder takes
        left = [r for r in due_runs(data) if r not in cleared]
        c.write_json(data / "evo" / "due.json", {"runs": left})
        c.update_json(data / "evo" / "analysed.json",
                      lambda d: d.setdefault("analyses", []).append({"at": c.now(), "runs": cleared}))
    c.out({"cleared": len(cleared), "still_due": len(left)})
    return 0
