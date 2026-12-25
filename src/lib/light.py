"""The light road, for an app small enough that Lead builds it alone: one independent try, then it's started for the user.

Test writes the checks from the user's words, once. The program runs them on a copy, as often as Lead repairs the app."""
from __future__ import annotations

import re
import shutil
import threading
import time
import traceback
from pathlib import Path

import screen
from checks import Checks
from plan import LIST, START_FILE, TEXT, form, tracked_files
from run import TRIES, Run, alive, listed, new_run
from store import PLUGIN, WINDOWS, Stop, cap, load_record, remove_tree, said_since, user_said_yes, write_json, write_text

TRY_ANSWER = form({"criteria": {"type": "array", "items": form({"id": TEXT, "text": TEXT})}, "not_tested": LIST})
LEFT_OUT = (".git", ".cupid", "__pycache__")
STILL_WRONG = "It still isn't right. Shall I go on trying? The team can also plan it properly."
MOST = 3000  # files: more than this isn't a small app


def cmd_try(root: Path, words: str, window: str, url: str, start: str, again: bool) -> str:
    if alive(root):
        raise Stop("A run is already going in this project. `cupid stop` ends it.")
    rec = load_record(root)
    if again:
        if rec.get("state") not in ("tried", "trying") or not rec.get("locked"):
            raise Stop("There's no try to repeat. Start with `cupid try` and the user's words.")
    else:
        start = inside(start, root)
        old, rec = rec, new_run(root, words)
        if old.get("state") == "tried" and not old.get("passed") and not said_since(root, old["asked_at"]):
            rec["rounds"] = old.get("rounds", 0)  # the user said nothing, so it's still the same app and the same tries
        kind = "window" if window else "web" if url else "cli"
        problem = "Give me the user's words on stdin." if not words.strip() else _problem(root, kind, start, url)
        if problem:
            raise Stop(problem)
    if rec.get("rounds", 0) >= TRIES:
        if not user_said_yes(root, rec.get("asked_at") or old["asked_at"]):
            raise Stop(f"It has failed {rec['rounds']} times, and the user hasn't said to go on.", STILL_WRONG)
        rec["rounds"] = 0
    run = Run(root, rec)
    run.stop_file.unlink() if run.stop_file.exists() else None
    run.save(state="trying")
    threading.Thread(target=run.heartbeat, daemon=True).start()
    try:
        if not again:
            run.plan = {"name": root.name, "summary": "", "kind": kind, "start": start, "running": {"window": window} if window else {"url": url} if url else {},
                        "shortcut": "", "opens": [], "criteria": [], "contract": [], "prepare": []}
            _write_checks(run, words)
        return _try(run)
    except Stop as s:
        run.save(**({"out_of_money": time.time(), "offer": cap(run.root)} if s.kind == "money" and s.ask else {}))
        raise
    except Exception as e:  # a fault in Cupid.js itself, said plainly
        write_text(run.folder / "crash.txt", traceback.format_exc())
        raise Stop(f"Cupid.js itself failed ({type(e).__name__}: {str(e)[:300]}), so the app hasn't been tried. That isn't the app's fault. The details "
                   f"are in {run.folder / 'crash.txt'}") from e
    finally:
        run.save(state="tried", asked_at=time.time())


def inside(start: str, root: Path) -> str:
    """The start file as a path from the project's folder. A full path would start the user's own copy, with their data."""
    start = start.replace("\\", "/")
    for here in {root.as_posix(), root.resolve().as_posix()}:
        git_bash = re.sub(r"^([A-Za-z]):", lambda m: "/" + m.group(1), here)  # /e/projects/x for E:/projects/x
        for full in (here, git_bash):
            start = re.sub(re.escape(full) + "/+", "", start, flags=re.I if WINDOWS else 0)
    return start


def _problem(root: Path, kind: str, start: str, url: str) -> str:
    if root.name in start.split("/") or kind != "cli" and (Path(start).is_absolute() or ".." in start):
        return "--start has to be inside this project, as a path from its folder."
    if kind == "cli":
        return "" if start else "--start must be the command the user types, without its arguments."
    if not (root / start).is_file() or not start.lower().endswith(START_FILE):
        return f"--start must be the file in the project that the user double-clicks ({' or '.join(START_FILE)}). Make one first."
    if kind == "web" and not re.match(r"http://(localhost|127\.0\.0\.1):\d+", url):
        return "--url must be the page's address on this computer, like http://127.0.0.1:8123/"
    if kind == "window" and screen.trouble():
        return f"A window app can't be tried on this computer: {screen.trouble()}. Tell the user it's untested."
    return ""


def _write_checks(run: Run, words: str) -> None:
    run.say("Test is working out how to try it")
    test = run.folder / "test"
    (test / "checks").mkdir(parents=True)
    p = run.plan
    ask = (f"The user's words:\n{words}\n\nThe app: {run.root} (read only). It's started with `{p['start']}`"
           + (f" and is ready when this shows: {p['running']}" if p["running"] else "")
           + f"\n\ndrive.py, which you import:\n{(PLUGIN / 'lib' / 'drive.py').read_text(encoding='utf-8').split('import atexit')[0]}")
    session = ""
    for _ in range(TRIES):
        got, session = run.team.ask("test", "try", ask, test, TRY_ANSWER, "Read,Glob,Grep,Write,Edit", writes=True, session=session)
        p["criteria"] = [{**c, "core": c["id"] == "C1"} for c in got["criteria"]]
        run.checks = Checks(test / "checks")
        # there's no plan that names the app's other windows, so the ones Test read in its code count as the app's
        p["contract"] = sorted({m for b in run.checks.files.values() for m in re.findall(r"""\.window\(\s*["']([^"']+)""", b.decode("utf-8", "replace"))})
        bad = run.checks.problems(p, tracked_files(run.root))
        bad += [] if "C1" in run.checks.ids else ["C1 is missing: the thing the person will do with it"]
        if not bad:
            write_json(run.folder / "plan.json", p)
            run.save(locked=run.checks.hash(), rounds=run.rec.get("rounds", 0), not_tested=got["not_tested"])
            return
        ask = "These have to be fixed:\n- " + "\n- ".join(bad)
    raise Stop("Test couldn't write checks that hold up, so nobody but you has tried the app. Tell the user that. The last problem: " + bad[0])


def _try(run: Run) -> str:
    run.checks = Checks(run.folder / "test" / "checks")
    if run.checks.hash() != run.rec["locked"]:
        raise Stop("The checks were changed after Test wrote them. Start again with `cupid try` and the user's words.")
    run._executable(run.root)
    files = [f for f in run.root.rglob("*") if not set(LEFT_OUT) & set(f.relative_to(run.root).parts)]
    if len(files) > MOST:
        raise Stop("This project is too big for the light road. Use `cupid plan`.")
    tree, shown = run.folder / "try", run.checks.on_screen(run.plan)
    run._stop_our_app()
    run.say("trying the app on your screen, please don't type" if shown else "trying the app")
    remove_tree(tree)
    shutil.copytree(run.root, tree, ignore=shutil.ignore_patterns(*LEFT_OUT), symlinks=True)
    failing = run._failing(run.checks.ids, tree, "try")
    remove_tree(tree)
    run.say("your screen is free again") if shown else None
    pictures = [str(p) for c in run.checks.ids for p in sorted((run.folder / "out" / "try").glob(f"{c}-*.png"))[-1:]]
    see = f"\nLook at these pictures yourself, as the user would, before you say it's good: {', '.join(pictures)}" if pictures else ""
    if failing:
        run.save(rounds=run.rec["rounds"] + 1, passed=False)
        out = "It isn't right yet:\n- " + "\n- ".join(failing) + see
        if run.rec["rounds"] >= TRIES:
            return out + f"\nThat was try {run.rec['rounds']}.\nASK THE USER: {STILL_WRONG}"
        return out + "\nFOR LEAD: find the cause, repair the app, then run `cupid try --again`. If a check asks for something the user didn't, " \
                     "don't bend the app to it: tell the user."
    run.save(passed=True, rounds=0)
    hand = run._hand_over()
    out = ["Tried by someone who didn't build it, on a fresh copy each time: " + listed([c["text"] for c in run.plan["criteria"]])]
    if hand:
        out.insert(0, f"It's running: I started `{run.plan['start']}` and saw {hand['running']}." if hand["running"]
                   else f"It passes, but it is NOT running now: {hand['why']}. Start it with `{run.plan['start']}`.")
    looks = [] if pictures or run.plan["kind"] == "cli" else ["how it looks"]
    out.append("NOT tested, or not handled: " + (listed(run.rec["not_tested"] + looks) if run.rec["not_tested"] + looks else "nothing I know of."))
    out.append(f"The try used ${run.rec.get('spent', 0):.2f} at list price. That leaves out this chat itself.")
    run.say("done")
    return "\n".join(out) + see
