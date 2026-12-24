#!/usr/bin/env python3
"""The same runs under several builds of the plugin, side by side.

    python3 tools/bench/matrix.py <new output folder> old=<plugin folder> new=<plugin folder> "off=<plugin folder>|compress off"

A name can carry settings after a `|`, separated by commas. Runs four at a time (about 4 minutes for three builds).
Use it for any change to a role file or the helper: compare money per finished run, never tokens cut."""
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = {
    "small task, passes": ["--tasks", "T1"],
    "small task, fails once": ["--tasks", "T1", "--fails", "T1:1"],
    "small task, fails twice": ["--tasks", "T1", "--fails", "T1:2"],
    "2 large tasks, each fails once": ["--tasks", "T1,T2", "--fails", "T1:1,T2:1", "--size", "large"],
    "large task, 3,000-line log, fails twice": ["--tasks", "T1", "--fails", "T1:2", "--size", "large", "--log", "3000"],
}


def main():
    out, builds = Path(sys.argv[1]), dict(a.split("=", 1) for a in sys.argv[2:])
    out.mkdir(parents=True)
    jobs = []
    for i, (case, args) in enumerate(CASES.items()):
        for name, spec in builds.items():
            plug, _, sets = spec.partition("|")
            jobs.append((case, name, out / f"{i}-{name}", [plug, str(out / f"{i}-{name}"), *args, "--port",
                                                          str(8800 + len(jobs)), *[x for s in sets.split(",") if s for x in ("--set", s)]]))

    def go(job):
        r = subprocess.run([sys.executable, str(HERE / "bench.py"), "run", *job[3]], capture_output=True, text=True)
        return "BENCH DONE" in r.stdout and "ERROR" not in r.stdout and "STUCK" not in r.stdout, r.stdout[-400:] + r.stderr[-400:]
    with ThreadPoolExecutor(4) as pool:
        results = dict(zip([(j[0], j[1]) for j in jobs], pool.map(go, jobs)))
    sys.path.insert(0, str(HERE))
    import bench
    names, first = list(builds), next(iter(builds))
    for title, models in (("Lead on the cheap model", {}), ("Lead on Opus", {"lead": "opus"})):
        print(f"\n{title}: cost, turns, and change against {first}\n| Run | " + " | ".join(names) + " |\n|---" * 1 + "|---" * len(names) + "|")
        for i, case in enumerate(CASES):
            cells, base = [], None
            for n in names:
                ok, tail = results[(case, n)]
                if not ok:
                    cells.append("DIDN'T FINISH: " + " ".join(tail.split())[-160:])
                    continue
                roles, _ = bench.summary(out / f"{i}-{n}", models)
                usd, turns = sum(c["usd"] for c in roles.values()), sum(c["turns"] for c in roles.values())
                base = base or usd
                cells.append(f"${usd:.4f}, {turns} turns" + ("" if n == first else f", {usd / base - 1:+.1%}"))
            print(f"| {case} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
