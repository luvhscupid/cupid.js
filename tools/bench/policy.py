"""The scripted roles. Each follows its own instructions to the letter: it reads what they say to read and runs
what they say to run. `kind` names what a block of the prompt is, so the cost can be split."""
import itertools
import json
import os
import re
from pathlib import Path

import project as P

ROOT = Path(os.environ.get("BENCH_ROOT", "/nonexistent"))
FAILS = {t: int(n) for t, n in (x.split(":") for x in os.environ.get("BENCH_FAILS", "").split(",") if x)}
TASKS = os.environ.get("BENCH_TASKS", "T1").split(",")
DISTRUST = bool(os.environ.get("BENCH_DISTRUST"))  # Work opens the full output even after the cut view
LOG_LINES = int(os.environ.get("BENCH_LOG", "0"))  # lines a check prints before its tests, as a noisy build does
SIZE = os.environ.get("BENCH_SIZE", "medium")
IDS, REF = itertools.count(1), itertools.count(1)
YES = "yes, go ahead"


def tool(name, **inp):
    return {"type": "tool_use", "id": f"toolu_{next(IDS):08d}", "name": name, "input": inp}


def text(t):
    return {"type": "text", "text": t}


def bash(c, d="Run a helper"):
    return tool("Bash", command=c, description=d)


def read(p, **k):
    return tool("Read", file_path=str(p), **k)


def read_raw(p):
    """A failing output read in full: Read gives the first page of a long one, so a reader goes on to its end."""
    lines = Path(p).read_text(encoding="utf-8", errors="replace").count("\n")
    if lines <= 1000:
        return [read(p)]
    return [read(p), read(p, offset=lines - 500, limit=510)]


def write(p, c):
    return tool("Write", file_path=str(p), content=c)


def rd():
    return ROOT / ".cupid" / "runs" / json.loads((ROOT / ".cupid/state.json").read_text())["active"]


def blocks(m):
    return [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else m["content"]


def result_text(x):
    c = x.get("content") or ""
    return c if isinstance(c, str) else "\n".join(z.get("text") or "" for z in c)


def who(b):
    s = json.dumps(b.get("system") or "")
    role = next((r.lower() for r in ("Brain", "Work", "Test") if f"You are **{r}** in Cupid.js" in s), None)
    if not role:
        role = "lead" if any(t.get("name") == "Agent" for t in b.get("tools", [])) else "side"
    ref = next((m.group(1) for ms in b["messages"] if ms["role"] == "user" for x in blocks(ms) if x["type"] == "text"
                for m in [re.search(r"ref#(\d+)", x["text"])] if m), "")
    return role, role if role in ("lead", "side") else f"{role}:{ref}"


def last_user(b):
    out = []
    for m in reversed(b["messages"]):
        if m["role"] == "assistant":
            break
        out[:0] = [x["text"] if x["type"] == "text" else result_text(x) for x in blocks(m)
                   if x["type"] in ("text", "tool_result")]
    return "\n".join(out)


def step(conv, role, key, b):
    if role == "side":
        return [text("ok")]
    if key not in conv:
        conv[key] = {"lead": lead, "brain": brain, "work": work, "test": test}[role](last_user(b))
        r = next(conv[key])
    else:
        r = conv[key].send(last_user(b))
    return r if isinstance(r, list) else [r]


def kind(where, t, blk, names):
    if where in ("tools", "system") and blk is None:
        return "fixed: tools and system prompt"
    if where == "assistant":
        return "own replies and tool calls"
    if blk and blk["type"] == "tool_result":
        u = names.get(blk["tool_use_id"])
        n, i = (u["name"], u["input"]) if u else ("?", {})
        p = str(i.get("file_path") or i.get("command") or "")
        if n == "Skill":
            return "instructions: skills"
        if n in ("Agent", "SendMessage"):
            return "role reports to Lead"
        if n == "Read":
            if re.search(r"/evidence/|/cache/", p):
                return "check output and evidence"
            return "run files (spec, tasks, ledger)" if "/.cupid/" in p and "/wt/" not in p else "code files"
        if n == "Bash" and "pytest" in p:
            return "check output and evidence"
        if n == "Bash" and "git diff" in p and "name-only" not in p:
            return "diffs"
        if n == "Bash" and re.match(r"\s*cupid\b", p):
            return "helper output"
        return "small tool results"
    if "Base directory for this skill" in t or "<command-name>" in t or "# ficent checklist" in t or "# Lead rules" in t:
        return "instructions: skills"
    return "task packets" if "ref#" in t else "fixed: session context"


# ------------------------------------------------------------------ the roles

def agent(role, prompt, nxt=""):
    m = re.search(r"model (\w+)", nxt)
    return tool("Agent", description=f"{role} step", subagent_type=f"js:{role}", prompt=f"ref#{next(REF)} {prompt}",
                run_in_background=False, **({"model": m.group(1)} if m else {}))


def nxt_of(out):
    m = re.findall(r"cupid next: (.*)", out)
    if m:
        return m[-1]
    m = re.findall(r'"next": ?"((?:[^"\\]|\\.)*)"', out)
    return json.loads(f'"{m[-1]}"') if m else ""


def lead(msg):
    names = ", ".join(P.FEATURE[t][1] for t in TASKS)
    yield tool("Skill", skill="js:lead")
    yield bash("cupid state next", "Get the next step")
    yield bash("cupid state init shop-helpers --mode exec --new", "Open the run")
    r = rd()
    yield read(r / "brief.md")
    yield write(r / "brief.md", f"# Brief\n\n## Your words (verbatim)\nAdd the missing shop helpers: {names}.\n\n## Why\n"
                                "The till needs them.\n\n## Limits\nnot given\n")
    out = yield bash("cupid state next", "Get the next step")
    yield agent("brain", f"Write the micro-spec for run {r}. Read brief.md, then write spec.md, tasks.md, touch.txt, "
                         "skills.txt and deps.txt. Hand back the files and any question.", nxt_of(out))
    yield bash("cupid lock spec", "Check the spec and record the question")
    yield text("Here is the plan. " + "; ".join(P.FEATURE[t][5] for t in TASKS) + ". It touches src/ and tests/, adds no "
               "dependency and needs no setup. Shall I run it?")
    yield bash(f'cupid lock spec --approved "{YES}"', "Freeze the spec")
    out = yield bash("cupid state preflight; cupid state worktree", "Preflight and worktree")
    worker, loaded = None, False
    for _ in range(60):
        n = nxt_of(out)
        if not n:
            out = yield bash("cupid state next", "Get the next step")
            n = nxt_of(out)
        if "the task packet" in n:
            pre = re.search(r"first run (cupid state compress \S+ --for work)", n)
            extra = ""
            if pre:
                v = yield bash(pre.group(1), "Make the cut view")
                extra = " cut view: " + re.search(r'"view": ?"([^"]+)"', v).group(1)
            packet = f"Run folder {r}. " + n.split("the task packet: ", 1)[-1] + extra
            if not worker:
                out = yield agent("work", packet, n)
                m = re.search(r"agentId: (\w+)", out)
                worker = m.group(1) if m else None
            else:
                if not loaded:
                    loaded = True
                    yield tool("ToolSearch", query="select:SendMessage", max_results=1)
                out = yield tool("SendMessage", to=worker, summary="next task for Work", message=f"ref#{next(REF)} {packet}")
                if "committed" not in out:
                    out = yield text("Work is on it.")
            out = yield bash("cupid state next", "Get the next step")
        elif "cupid verdict reuse" in n:
            out = yield bash("cupid verdict reuse && cupid verdict check", "Reuse the passed verdict")
        elif re.search(r"cupid verdict run \w+", n):
            t = re.search(r"cupid verdict run (\w+)", n).group(1)
            yield agent("test", f"Pass 3 (verdict) for {t} in run {r}. Step: {n}", n)
            out = yield bash("cupid verdict check", "Check the verdict")
        elif "cupid state merge" in n:
            out = yield bash("cupid state merge", "Merge the run")
        elif "finalize" in n:
            out = yield bash("cupid state finalize --skip", "Finish the run")
        elif "summary" in n or "state end" in n:
            yield write(r / "summary.md", f"# Summary\nBuilt: {names}.\nChecks passed on the final tree.\n")
            yield bash("cupid state end --status passed", "End the run")
            break
        elif re.search(r"spec check|cupid lock checks", n):
            yield agent("test", f"Pass 1 then pass 2 for run {r}. Step: {n}", n)
            out = yield bash("cupid lock verify", "Confirm the lock")
        else:
            yield text("BENCH STUCK: " + (n or out)[:600])
            return
    while True:
        yield text(f"Checks passed and it's merged: {names} are in. BENCH DONE")


def brain(msg):
    r = rd()
    yield read(r / "brief.md")
    for t in TASKS:
        yield read(ROOT / "src" / f"{P.FEATURE[t][0]}.py")
    spec = ("Requires /js:exec\n\n# Shop helpers\n## Why\n> Add the missing shop helpers\n## What\n"
            + "".join(f"- [core, build] {P.FEATURE[t][1]} works\n" for t in TASKS) + "## Acceptance\n"
            + "".join(P.FEATURE[t][5] + "\n" for t in TASKS) + "C9: the project's own tests still pass (keep)\n"
            "## Touch list\nsrc/\ntests/\n## Out of scope\nnone\n## Risks\nnone\n## Setup\nnone\n")
    tasks = "".join(f"## {t} Add {P.FEATURE[t][1]} ({SIZE})\nCriteria: {P.FEATURE[t][5][:2]}"
                    f"{', C9' if t == TASKS[-1] else ''}\n" for t in TASKS)
    yield [write(r / "spec.md", spec), write(r / "tasks.md", tasks), write(r / "touch.txt", "src/\ntests/\n"),
           write(r / "skills.txt", ""), write(r / "deps.txt", "")]
    while True:
        yield text("spec ready: spec.md, tasks.md, touch.txt. No question.")


def work(msg):
    while True:
        r = rd()
        wt = r / "wt"
        m = re.search(r"Task (T\d) try (\d+)", msg)
        t, n = m.group(1), int(m.group(2))
        mod, fn, good, (right, wrong), own, _ = P.FEATURE[t]
        yield [read(r / "spec.md"), read(r / "ledger.md")]
        view = re.search(r"cut view: ([^\s;,]+)", msg)
        ev = re.search(r"FAIL evidence: (evidence/\S+\.json)", msg)
        if view:
            o = yield read(r / view.group(1))
            if P.NEEDED[t] not in o:
                raise RuntimeError(f"the cut view hides what {t} needs to be fixed: {P.NEEDED[t]}")
        if ev and (not view or DISTRUST):
            yield read(r / ev.group(1))
            d = json.loads((r / ev.group(1)).read_text())
            for c in d["checks"].values():
                if c.get("exit") not in (0, None):
                    yield read_raw((r / ev.group(1)).with_suffix("") / c["output"])
        src, tst = wt / "src" / f"{mod}.py", wt / "tests" / f"test_{mod}.py"
        if n == 1 or "code unchanged since your last commit" not in msg:
            yield [read(src), read(tst)]
        if n == 1:
            body = good.replace(right, wrong) if FAILS.get(t, 0) else good
            yield bash(f"cat >> {src} <<'PY'\n{body}PY", "Add the function")
            yield bash(f"cat >> {tst} <<'PY'\n{own}PY", "Add its test")
        else:
            fix = right if n > FAILS.get(t, 0) else wrong + " + 0" * (n - 1)
            old = wrong + " + 0" * (n - 2)
            o = yield tool("Edit", file_path=str(src), old_string=old, new_string=fix)
            if "has been updated" not in o:  # Edit wants the file read since it last changed
                yield read(src)
                yield tool("Edit", file_path=str(src), old_string=old, new_string=fix)
        yield bash(f"cd {wt} && python3 -m pytest -q tests", "Run the project's tests")
        c = re.search(r'commit with: (cd .*?git .*?commit -m "[^"]*")', msg).group(1)
        yield bash(c.replace("<what>", f"{'add' if n == 1 else 'fix'} {fn}"), "Commit")
        o = yield bash(re.search(r'(cd "[^"]*" && git diff --name-only \S+ HEAD)', msg).group(1) + " && git rev-parse HEAD",
                       "List what changed")
        files = [x for x in o.split() if x.startswith(("src/", "tests/"))]
        sha = re.findall(r"\b[0-9a-f]{40}\b", o)[-1]
        yield [write(r / "work" / f"{t}-{n}.md", f"commit: {sha}\nfiles changed: {', '.join(files)}\ncommands run:\n"
                     "- python3 -m pytest -q tests -> exit 0\nnot done: none\nskills read: none\n"),
               bash(f"echo '{t} try {n} {sha[:10]} {fn}' >> {r}/ledger.md", "Note it in the ledger")]
        msg = yield text(f"{t} try {n} committed {sha[:10]}. Report: work/{t}-{n}.md, ledger.md updated.")


def test(msg):
    r = rd()
    wt = r / "wt"
    if "Pass 1" in msg:
        yield [read(r / "spec.md"), read(r / "tasks.md")]
        for t in TASKS:
            yield read(wt / "src" / f"{P.FEATURE[t][0]}.py")
        cs = [P.FEATURE[t][5][:2] for t in TASKS]
        run = "python3 -m pytest -v -p no:cacheprovider "
        noise = f"python3 ../accept/steps.py {LOG_LINES} && " if LOG_LINES else ""
        checks = [{"id": c, "run": f"{noise}{run}../accept/test_{c.lower()}.py", "kind": "change"} for c in cs]
        checks.append({"id": "C9", "run": run + "tests", "kind": "keep"})
        yield [write(r / "accept" / f"test_{c.lower()}.py", P.CHECK[c]) for c in cs] + \
              [write(r / "accept" / "steps.py", P.STEPS)] * bool(LOG_LINES) + \
              [write(r / "accept" / "checks.json", json.dumps({"checks": checks}, indent=1))]
        yield bash("cupid lock checks", "Lock the checks")
        while True:
            yield text("spec ok, checks locked.")
    t = re.search(r"verdict\) for (\w+)", msg).group(1)
    o = yield bash(f"cupid verdict run {t}", "Run the locked checks")
    j = json.loads(re.search(r"\{.*\}", o, re.S).group(0))
    ev = r / j["evidence"]
    d = json.loads(ev.read_text())
    yield [read(r / "spec.md"), read(r / "tasks.md"), read(ev)]
    base = json.loads((r / "run.json").read_text())["base"]
    yield bash(f"cd {wt} && git diff {base[:12]} HEAD", "Read the diff")
    crit, fail = [], False
    mine = {P.FEATURE[x][5][:2] for x in (TASKS if t == "RUN" else [t])} | ({"C9"} if t in ("RUN", TASKS[-1]) else set())
    for cid, c in d["checks"].items():
        if cid not in mine:
            continue
        f = ev.with_suffix("") / c["output"]
        lines = f.read_text().splitlines()
        if c["exit"] == 0:  # a line with no time in it: a copied verdict must find it again in the next run's output
            crit.append({"id": cid, "result": "met", "proof": [x for x in lines if "PASSED" in x][-1]})
            yield read(f, offset=max(1, len(lines) - 5), limit=10)
        else:
            fail = True
            crit.append({"id": cid, "result": "not_met", "why": "see its .out"})
            yield read_raw(f)
    review = []
    for x in TASKS if t == "RUN" else [t]:
        src = f"src/{P.FEATURE[x][0]}.py"
        at = next(i for i, ln in enumerate((wt / src).read_text().splitlines(), 1) if f"def {P.FEATURE[x][1]}" in ln)
        review.append({"claim": f"{P.FEATURE[x][1]} is added", "at": f"{src}:{at}"})
    f = r / "verdict" / f"{t}-{j['try']}.json"
    yield write(f, json.dumps({"task": t, "try": j["try"], "verdict": "FAIL" if fail else "PASS",
                               "evidence": j["evidence"], "evidence_sha256": j["evidence_sha256"], "criteria": crit,
                               "review": review, "missed": ["wrong at a tier's exact edge"] if fail else [],
                               "left_to_do": []}, indent=1))
    yield bash(f"cupid verdict check {f}", "Check the verdict")
    while True:
        yield text(f"{t}: {'FAIL' if fail else 'PASS'}, verdict/{f.name}")
