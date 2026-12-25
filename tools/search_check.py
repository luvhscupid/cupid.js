#!/usr/bin/env python3
"""A big run's tools, for real: Codanna, context-mode and (Windows) Everything, with no model and no cost.

    python tools/search_check.py [folder of the context-mode package]

Checks that preflight sees each tool answer, that the hook's answers are right, and what each one saves; prints the
figures. Needs `codanna` on PATH, and on Windows `es` with Everything running. selftest.py covers the rest with stand-ins.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src" / "lib")]
import cupid_find as F  # noqa: E402
import selftest as T  # noqa: E402

WINDOWS = os.name == "nt"


def timed(fn, n=3):
    """(the last result, the median of n runs in milliseconds)."""
    took = []
    for _ in range(n):
        t = time.perf_counter()
        got = fn()
        took.append((time.perf_counter() - t) * 1000)
    return got, sorted(took)[n // 2]


def walk(folder, pattern):
    fits, out = F.glob_regex(pattern), []
    for d, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in F.SKIP]
        out += [r for r in (Path(d, f).relative_to(folder).as_posix() for f in files) if fits.match(r)]
    return sorted(out)


def files(p, count, extra=0):
    """`count` code files in the project, `extra` more under node_modules."""
    for n in range(count):
        d = p.root / "src" / f"part{n // 50}"
        d.mkdir(exist_ok=True)
        (d / f"mod_{n}.py").write_text("".join(f"def mod_{n}_{i}(a):\n    return a + {i}\n\n" for i in range(5)))
    for n in range(extra):
        d = p.root / "node_modules" / f"pkg{n // 100}"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"f{n}.js").write_text("x\n")


def hook(p, tool, **ti):
    ev = {"hook_event_name": "PreToolUse", "tool_name": tool, "agent_type": "js:brain", "agent_id": f"a{time.time_ns()}",
          "cwd": str(p.root), "tool_input": ti}
    r = subprocess.run([*T.CUPID_CMD, "hook", "role-scope"], input=json.dumps(ev), env=p.env, cwd=p.root,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""


def rows(p):
    r = p.cupid("state", "preflight")
    return {c["name"]: c for c in json.loads(r.stdout)["checks"]}


def main():
    sys.stdout.reconfigure(line_buffering=True)
    p = T.Project()
    try:
        long = p.root / "src" / "long.py"
        shutil.copy(HERE.parent / "src" / "lib" / "cupid_cli.py", long)
        (p.root / "src" / "naïve café 日本.py").write_text("def odd():\n    return 1\n", encoding="utf-8")
        (p.root / ".gitignore").write_text(".codanna/\n.cupid/\nnode_modules/\n.codannaignore\n.fastembed_cache\n")
        files(p, 400)
        p.git("add", "-A")
        p.git("commit", "-qm", "big")
        for cmd in (["init"], ["index", "src"]):
            t = time.perf_counter()
            subprocess.run(["codanna", *cmd], cwd=p.root, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        print(f"codanna: index of 402 code files in {time.perf_counter() - t:.1f} s")
        if len(sys.argv) > 1:
            plugins = Path(p.env["CLAUDE_CONFIG_DIR"]) / "plugins"
            plugins.mkdir(parents=True)
            (plugins / "installed_plugins.json").write_text(json.dumps(
                {"plugins": {"context-mode@context-mode": [{"installPath": str(Path(sys.argv[1]).resolve())}]}}))
        assert p.cupid("state", "init", "x", "--mode", "exec").returncode == 0
        p.write_spec(p.run)

        got = hook(p, "Read", file_path=str(long))
        assert not got, got  # not marked big yet
        t = time.perf_counter()
        r = rows(p)
        print(f"preflight of a big run: {time.perf_counter() - t:.1f} s")
        for name in ("big run", "codanna answers", *(["context-mode answers"] if len(sys.argv) > 1 else []),
                     *(["everything answers"] if WINDOWS else [])):
            print("  ", name, r[name]["ok"], r[name]["detail"][:120])
            assert r[name]["ok"], r[name]
        assert WINDOWS or "everything answers" not in r

        got, ms = timed(lambda: hook(p, "Read", file_path=str(long)))
        assert " next_action" in got, got[:500]
        print(f"map instead of a whole read: {long.stat().st_size:,} characters become {len(got):,}, {ms:.0f} ms")
        assert hook(p, "Read", file_path=str(long), offset=5, limit=50) == ""
        _, quiet = timed(lambda: hook(p, "Read", file_path=str(p.root / "src" / "add.py")))
        (p.root / ".cupid" / "big").rename(p.root / ".cupid" / "big.off")
        _, small = timed(lambda: hook(p, "Read", file_path=str(p.root / "src" / "add.py")))
        (p.root / ".cupid" / "big.off").rename(p.root / ".cupid" / "big")
        print(f"what the hook adds to any other read: {quiet:.0f} ms in a big run, {small:.0f} ms in a small one")

        if WINDOWS:
            everything(p)
    finally:
        p.close()
    print("all right")


def everything(p):
    time.sleep(3)
    for pattern in ("**/*.py", "src/part3/*.py", "*naïve*", "**/mod_1?.{py,js}", "src/**"):
        a, b = F.find_files(p.root, pattern), walk(p.root, pattern)
        assert a == b, (pattern, len(a or []), len(b), sorted(set(a or []) ^ set(b))[:5])
    (p.root / "src" / "just_made.py").write_text("x = 1\n")
    t = time.perf_counter()
    while F.find_files(p.root, "just_made.py") is None and time.perf_counter() - t < 10:
        time.sleep(0.05)
    print(f"Everything knows a new file after {time.perf_counter() - t:.2f} s")
    got, ms = timed(lambda: hook(p, "Glob", pattern="**/mod_39*.py"))
    assert "src/part7/mod_399.py" in got, got
    print(f"a file search through the hook and Everything: {ms:.0f} ms")
    rg = shutil.which("rg")
    for extra in (0, 60_000):
        files(p, 0, extra)
        time.sleep(5 if extra else 0)
        line = [f"es {timed(lambda: F.find_files(p.root, '**/mod_39*.py'))[1]:.0f} ms",
                f"walk {timed(lambda: walk(p.root, '**/mod_39*.py'))[1]:.0f} ms"]
        if rg:
            cmd = [rg, "--files", "--hidden", "--no-ignore", "-g", "**/mod_39*.py"]
            line.append(f"rg, as Glob uses it, {timed(lambda: subprocess.run(cmd, cwd=p.root, capture_output=True))[1]:.0f} ms")
        print(f"one lookup in a project of {403 + extra:,} files: " + ", ".join(line))
    found, ms = timed(lambda: F._es(Path("C:\\"), "python.exe", 1000)[0])
    print(f"python.exe on the whole C: drive with Everything: {len(found)} found in {ms:.0f} ms")
    t = time.perf_counter()
    try:
        r = subprocess.run(["cmd", "/c", "dir", "/s", "/b", "C:\\python.exe"], capture_output=True, timeout=90)
        print(f"the same with dir: {len(r.stdout.splitlines())} found in {time.perf_counter() - t:.0f} s")
    except subprocess.TimeoutExpired:
        print("the same with dir: not done after 90 s")
    exe = subprocess.run(["taskkill", "/F", "/IM", "Everything.exe"], capture_output=True)
    assert exe.returncode == 0, exe.stderr
    time.sleep(1)
    row = rows(p)["everything answers"]
    assert not row["ok"] and "isn't running" in row["detail"] and "cupid state skip everything" in row["fix"], row
    assert hook(p, "Glob", pattern="**/mod_39*.py") == ""  # the normal search answers
    print("Everything stopped: preflight says so, and searches run the normal way")


if __name__ == "__main__":
    tempfile.tempdir = os.environ.get("RUNNER_TEMP") or None
    main()
