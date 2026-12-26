"""Cupid's context compressor: a long output becomes a short view, and the full text stays on disk.

It never rewrites a line, only leaves lines out, and says which. Kept: the start, the end, every kind of line once,
and what looks like trouble with the lines around it. A role that needs more reads those lines from the file.
"""
import json
import re

LIMIT = 3500    # characters. context-mode takes over at 4 KB, so a view is never cut twice
SMALL = 1500    # below this, squeezing saves nothing
TROUBLE = re.compile(r"\b(\w*error|\w*exception|fail(ed|ure|ures|s)?|fatal|panic|traceback|assert\w*|warn(ing)?|denied|"
                     r"refused|not found|undefined|cannot|can't|expected|actual|got|timed? ?out|killed)\b|[✗✘✖×]", re.I)


def clean(text):
    """What a person would see on the screen: no colour codes, only the last state of a progress line."""
    text = re.sub(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\))", "", text).replace("\r\n", "\n")
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1].rstrip() for line in text.split("\n")).strip("\n")


def shape(line):
    """Lines that differ only in numbers and ids have the same shape."""
    return re.sub(r"\b[0-9a-f]{7,}\b|\d+", "#", line.strip())


def numbered(lines, keep, limit):
    """The kept lines in order, with a note at each gap. Long lines are cut in the middle."""
    out, last = [], 0
    for n in sorted(keep):
        if n > last + 1:
            out.append(f"[lines {last + 1}-{n - 1} left out]")
        line = lines[n - 1]
        out.append(line if len(line) <= 300 else f"{line[:200]} [... {len(line) - 280} characters ...] {line[-80:]}")
        last = n
    if last < len(lines):
        out.append(f"[lines {last + 1}-{len(lines)} left out]")
    text = "\n".join(out)
    return text if len(text) <= limit else None


def squeeze_lines(text, limit):
    lines = text.split("\n")
    total = len(lines)
    trouble = [n for n, line in enumerate(lines, 1) if TROUBLE.search(line)]
    seen, new_trouble, new_shape = set(), [], []
    for n, line in enumerate(lines, 1):
        kind = shape(line)
        if kind and kind not in seen:
            seen.add(kind)
            (new_trouble if TROUBLE.search(line) else new_shape).append(n)
    # In order of worth. Each is added while it fits: the end and the first of each kind of trouble matter most.
    wishes = [[n] for n in range(total, max(total - 8, 0), -1)] + [[n] for n in range(1, min(4, total) + 1)]
    wishes += [[n] for n in new_trouble]
    wishes += [[n] for n, line in enumerate(lines, 1) if re.match(r"\s?\d+[.)] \S", line)]  # what a numbered list lists
    wishes += [[m for m in range(n - 2, n + 4) if 1 <= m <= total] for n in new_trouble]
    wishes += [[n] for n in trouble] + [[n] for n in new_shape]
    keep, misses = set(), 0
    for wish in wishes:
        if set(wish) <= keep:
            continue
        if numbered(lines, keep | set(wish), limit) is None:
            misses += 1
            if misses > 20:
                break
        else:
            keep |= set(wish)
    note = f"; {len(trouble)} lines look like trouble, {len(keep & set(trouble))} shown" if trouble else ""
    return numbered(lines, keep, 10 ** 9), f"{total} lines{note}"


def squeeze_list(items, limit):
    """A JSON list: the fields, the first and last items, and every item that looks like trouble while it fits."""
    rows = [json.dumps(i, ensure_ascii=False) for i in items]
    order = [0, 1, len(rows) - 1] + [n for n, row in enumerate(rows) if TROUBLE.search(row)] + list(range(len(rows)))
    keep, used = [], 0
    for n in dict.fromkeys(order):
        size = min(len(rows[n]), 400) + 12
        if used + size > limit:
            break
        keep.append(n)
        used += size
    fields = sorted({k for i in items if isinstance(i, dict) for k in i})
    body = [f"[{n}] {rows[n][:400]}{'...' if len(rows[n]) > 400 else ''}" for n in sorted(keep)]
    if len(keep) < len(rows):
        body.append(f"[{len(rows) - len(keep)} of {len(rows)} items left out]")
    return "\n".join(body), f"a JSON list of {len(rows)}" + (f" with the fields {', '.join(fields)[:300]}" if fields else "")


def squeeze(text, where, limit=LIMIT):
    """Return the text itself when it's short, or a view of it that names the file with everything in it."""
    text = clean(text)
    if len(text) <= min(SMALL, limit):
        return text
    room = limit - len(where) - 500
    view = None
    if text.lstrip()[:1] == "[":
        try:
            items = json.loads(text)
            view = squeeze_list(items, room) if isinstance(items, list) and items else None
        except ValueError:
            pass
    body, about = view or squeeze_lines(text, room)
    short = f"{body}\n[short view of {about}. Everything is in {where}: read the lines you need from there]"
    return short if len(short) < len(text) else text
