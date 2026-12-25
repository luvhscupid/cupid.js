#!/usr/bin/env python3
"""Drives one whole Cupid.js run through the real Claude Code, with a scripted model on localhost. No paid call.

    python3 tools/bench/bench.py run <plugin folder> <new output folder> [--tasks T1,T2] [--fails T1:1] [--size medium]
                                     [--set "compress off"] [--port 8771]
    python3 tools/bench/bench.py report <output folder> [<output folder> ...]
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
# List prices per million tokens (platform.claude.com pricing, read Dec 24, 2026): input, 5-minute write, 1-hour write,
# read, output. Haiku 5.5 costs five times as much once a prompt passes 100,000 tokens.
PRICE = {"haiku": (0.10, 0.125, 0.20, 0.01, 0.50), "haiku>100k": (0.50, 0.625, 1.0, 0.05, 2.50),
         "sonnet": (2, 2.5, 4, 0.10, 10), "opus": (4, 5, 8, 0.20, 20)}


def price(model, prompt):
    fam = next((f for f in ("haiku", "sonnet", "opus") if f in (model or "")), "sonnet")
    return PRICE["haiku>100k" if fam == "haiku" and prompt > 100_000 else fam]


def run(a):
    sys.path.insert(0, str(HERE))
    import project
    out, plug = Path(a.out).resolve(), Path(a.plugin).resolve()
    if out.exists():
        sys.exit(f"{out} exists: give a new folder")
    (out / "home").mkdir(parents=True)
    (out / "fake").mkdir()
    for t in ("codanna", "context-mode"):  # preflight only asks whether they are there
        f = out / "fake" / t
        f.write_text(f"#!/bin/sh\necho '{t} 1.0'\n")
        f.chmod(0o755)
    shop = out / "shop"
    project.make(shop)
    (shop / ".codanna").mkdir()
    env = {"PATH": os.pathsep.join([str(plug / "bin"), str(out / "fake"), os.environ["PATH"]]), "HOME": str(out / "home"),
           "LANG": "C.UTF-8", "IS_SANDBOX": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
           "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{a.port}", "ANTHROPIC_API_KEY": "sk-ant-not-a-real-key"}
    srv = subprocess.Popen([sys.executable, str(HERE / "server.py")], stderr=open(out / "server.err", "w"), env={
        **env, "BENCH_OUT": str(out), "BENCH_ROOT": str(shop), "BENCH_PORT": str(a.port), "BENCH_TASKS": a.tasks,
        "BENCH_FAILS": a.fails, "BENCH_LOG": str(a.log),
        "BENCH_DISTRUST": "1" if a.distrust else "", "BENCH_SIZE": a.size, "BENCH_RAW": "1" if a.raw else "", "PYTHONPATH": str(HERE)})
    try:
        time.sleep(0.7)
        # the hooks' data folder for --plugin-dir is js-inline; set the trust with the same launcher Lead uses
        def cupid(*c, said=None):
            return subprocess.run(["bash", str(plug / "bin/cupid"), *c], cwd=shop, env=env, capture_output=True, text=True,
                                  input=said)
        env["CLAUDE_PLUGIN_DATA"] = str(out / "home/.claude/plugins/data/js-inline")
        # trusting a folder is a question and the user's later answer (0.9.0): the bench's stand-in user gives it
        cupid("state", "trust", "add", str(shop))
        cupid("hook", "user-prompt", said=json.dumps({"prompt": "yes, trust it", "cwd": str(shop), "session_id": "bench"}))
        r = cupid("state", "trust", "add", str(shop), "--approved", "yes, trust it")
        (out / "trust.txt").write_text(r.stdout + r.stderr)
        for s in a.set:
            r = cupid("state", "settings", "set", *s.split())
            print("set", s, r.returncode, (r.stdout + r.stderr).strip()[:200])
        del env["CLAUDE_PLUGIN_DATA"]
        sid, t0 = str(uuid.uuid4()), time.time()
        base = ["claude", "-p", "--model", a.model, "--plugin-dir", str(plug), "--permission-mode", "bypassPermissions",
                "--output-format", "json"]
        for i, extra in enumerate((["--session-id", sid, "/js:exec Add the missing shop helpers"],
                                   ["--resume", sid, "yes, go ahead"])):
            p = subprocess.run([*base, *extra], cwd=shop, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=900)
            (out / f"claude{i + 1}.txt").write_text(p.stdout + p.stderr)
            try:
                print(f"part {i + 1}:", (json.loads(p.stdout).get("result") or "")[:500])
            except ValueError:
                print(f"part {i + 1} failed:", (p.stdout + p.stderr)[-800:])
        print(f"{time.time() - t0:.0f} s")
    finally:
        srv.kill()


def load(folder):
    rows = [json.loads(ln) for ln in (Path(folder) / "requests.jsonl").read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if r["role"] != "side"]


def money(r, model=None):
    """(cost by token type, cost by kind) of one request. Lead's cache writes are 1-hour ones (a subscription),
    the roles' 5-minute ones (the prompt caching page of Claude Code's docs)."""
    p = price(model or r["model"], sum(r["sums"].values()))
    rate = {"input": p[0], "write": p[2] if r["role"] == "lead" else p[1], "read": p[3]}
    kinds, types = collections.Counter(), collections.Counter()
    for k, n, how in r["split"]:
        kinds[k] += n * rate[how] / 1e6
        types[how] += n * rate[how] / 1e6
    kinds["output"] += r["out"] * p[4] / 1e6
    types["output"] += r["out"] * p[4] / 1e6
    return types, kinds


def summary(folder, models=None):
    roles = collections.defaultdict(collections.Counter)
    kinds = collections.defaultdict(collections.Counter)
    for r in load(folder):
        types, ks = money(r, (models or {}).get(r["role"]))
        c = roles[r["role"]]
        c["turns"] += 1
        c["tokens"] += sum(r["sums"].values()) + r["out"]
        for k in r["sums"]:
            c[k] += r["sums"][k]
        c["out"] += r["out"]
        c["usd"] += sum(types.values())
        for k, v in types.items():
            c["$" + k] += v
        for k, v in ks.items():
            kinds[r["role"]][k] += v
    return roles, kinds


def report(a):
    models = dict(x.split("=") for x in a.models.split(",") if x)
    for f in a.folders:
        roles, kinds = summary(f, models)
        total = sum(c["usd"] for c in roles.values())
        print(f"\n## {f}: ${total:.4f}, {sum(c['tokens'] for c in roles.values()):,} tokens, "
              f"{sum(c['turns'] for c in roles.values())} turns")
        for r, c in sorted(roles.items(), key=lambda x: -x[1]["usd"]):
            print(f"  {r:6} {c['turns']:3} turns {c['tokens']:>9,} tok  ${c['usd']:.4f} ({c['usd'] / total:4.0%})  read "
                  f"{c['$read'] / c['usd']:.0%} write {c['$write'] / c['usd']:.0%} input {c['$input'] / c['usd']:.0%} "
                  f"output {c['$output'] / c['usd']:.0%}")
            if a.kinds:
                for k, v in kinds[r].most_common():
                    print(f"           {v / total:5.1%}  {k}")
        if a.kinds or a.short:
            allk = sum(kinds.values(), collections.Counter())
            print("  all roles:", ", ".join(f"{k} {v / total:.1%}" for k, v in allk.most_common()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("plugin")
    p.add_argument("out")
    p.add_argument("--tasks", default="T1")
    p.add_argument("--fails", default="")
    p.add_argument("--size", default="medium")
    p.add_argument("--log", type=int, default=0, help="lines each check prints before its tests")
    p.add_argument("--distrust", action="store_true", help="Work opens the full output even after a cut view")
    p.add_argument("--set", action="append", default=[])
    p.add_argument("--port", type=int, default=8771)
    p.add_argument("--model", default="haiku")
    p.add_argument("--raw", action="store_true")
    p = sub.add_parser("report")
    p.add_argument("folders", nargs="+")
    p.add_argument("--models", default="", help="price a role as another model: lead=opus,work=haiku")
    p.add_argument("--kinds", action="store_true")
    p.add_argument("--short", action="store_true", help="only the split over all roles")
    args = ap.parse_args()
    run(args) if args.cmd == "run" else report(args)
