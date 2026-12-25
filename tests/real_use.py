#!/usr/bin/env python3
"""The part that needs a real screen: starting an app, pressing real keys, and not touching anything else.

    xvfb-run -a -s "-screen 0 1280x800x24" bash -c 'openbox & sleep 1; python3 tests/real_use.py'

Needs xdotool, a window manager, and a python3 with tkinter (set APP_PYTHON when it isn't the first one)."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(Path(os.environ.get("CUPID_SRC") or HERE.parent / "src") / "lib")]
import screen  # noqa: E402
from checks import Checks  # noqa: E402
from roles import kill_tree  # noqa: E402
from replays import CUPID, Project, tried  # noqa: E402
from slips import START, WINDOWS, start_file  # noqa: E402

PYTHON = os.environ.get("APP_PYTHON") or (sys.executable if WINDOWS else "python3")
WINDOWLESS = str(Path(PYTHON).with_name("pythonw.exe"))
BOX_COMMAND = f'start "" "{WINDOWLESS}" box.py' if WINDOWS else f"{PYTHON} box.py"
BOX = '''import tkinter as tk, pathlib
r = tk.Tk(); r.title("box"); e = tk.Entry(r); e.pack(); e.focus_set()
notes = pathlib.Path("notes.txt")
def add(_):
    notes.write_text((notes.read_text(encoding="utf-8") if notes.exists() else "") + e.get() + "\\n", encoding="utf-8"); e.delete(0, "end")
r.bind("<Return>", add); r.mainloop()
'''
PLAN = {"name": "box", "summary": "keeps notes", "kind": "window", "start": "box" + START, "running": {"window": "box"}, "shortcut": "", "opens": [],
        "how_to_use": "type and press Enter", "criteria": [{"id": "C1", "text": "a typed note is kept", "core": True}],
        "tasks": [{"id": "T1", "title": "the box", "do": "make it", "criteria": ["C1"]}], "contract": ["title: box", "notes.txt"],
        "files": ["box" + START, "box.py", "notes.txt"], "old_tests": [], "programs": [], "installs": [], "prepare": [], "skills": [], "you_do": [], "not_now": [], "risks": [], "look": ["a box to type in"]}
CORE = '''import drive, pathlib, time
app = drive.start(); app.window("box"); app.type("Buy Milk 2"); app.keys("enter"); time.sleep(.3)
assert pathlib.Path("notes.txt").read_text(encoding="utf-8") == "Buy Milk 2\\n"
'''


def check(body, app=BOX, left=0, command=BOX_COMMAND, **plan):
    """Run one check against an app, as the program does. Returns (passed, what it printed)."""
    tree, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    (tree / "box.py").write_text(app, encoding="utf-8")
    start_file(tree, "box", command)
    (folder / "C1.py").write_text(body, encoding="utf-8")
    got = Checks(folder).run(["C1"], tree, {**PLAN, **plan}, Path(tempfile.mkdtemp()), lambda: None)["C1"]
    there = [t for _, t in screen.windows().values() if t == "box"]
    assert len(there) == left, f"the check left its app running: {there}\n{got['tail']}"
    return got["ok"], got["tail"]


def other_window(title):
    p = subprocess.Popen([PYTHON, "-c", f"import tkinter as tk; r=tk.Tk(); r.title({title!r}); r.bind('<Key>', lambda e: print(e.keysym, flush=True)); "
                          "r.focus_force(); r.mainloop()"], stdout=subprocess.PIPE, text=True)
    end = time.time() + 20
    while title not in [t for _, t in screen.windows().values()]:
        assert time.time() < end, f"the window {title} never showed; there are {list(screen.windows().values())}"
        time.sleep(0.05)
    return p


def typed_note_is_kept():
    ok, said = check(CORE)
    assert ok, said


def notes_in_the_home_folder_start_empty_too():
    """On Windows the second start of the same check is the minimized one."""
    ok, said = check(CORE.replace('pathlib.Path("notes.txt")', '(pathlib.Path.home() / "notes.txt")'), app=BOX.replace('pathlib.Path("notes.txt")', 'pathlib.Path.home() / "notes.txt"'))
    assert ok, said


def capitals_and_signs_arrive_as_typed():
    """Found in a real run: a typed Ä reached the app as ä, and a good app was failed for it."""
    ok, said = check(CORE.replace("Buy Milk 2", "Äpfel & Öl für 3 € É"))
    assert ok, said


def a_page_can_be_started_twice():
    """Found in a real run: a good check for a second double-click was refused, because the app was already up."""
    tree, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    start_file(tree, "serve", f'"{PYTHON}" -m http.server 8766 --bind 127.0.0.1' if WINDOWS else f"{PYTHON} -m http.server 8766 --bind 127.0.0.1")
    (folder / "C1.py").write_text('import drive\ndrive.start()\napp = drive.start(); app.page("/")')
    plan = {**PLAN, "kind": "web", "start": "serve" + START, "running": {"url": "http://127.0.0.1:8766/"}}
    other = None
    for expected in (True, False):
        got = Checks(folder).run(["C1"], tree, plan, Path(tempfile.mkdtemp()), lambda: None)["C1"]
        assert got["ok"] == expected, got["tail"]
        assert expected or "something else already answers" in got["tail"], got["tail"]
        other = other or subprocess.Popen([PYTHON, "-m", "http.server", "8766", "--bind", "127.0.0.1"], stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        time.sleep(1)
    other.kill()


def one_check_doesnt_see_what_another_typed():
    tree, folder = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    (tree / "box.py").write_text(BOX, encoding="utf-8")
    start_file(tree, "box", BOX_COMMAND)
    for c in ("C1", "C2"):
        (folder / f"{c}.py").write_text(CORE, encoding="utf-8")
    got = Checks(folder).run(["C1", "C2"], tree, PLAN, Path(tempfile.mkdtemp()), lambda: None)
    assert got["C1"]["ok"] and got["C2"]["ok"], got
    assert not (tree / "notes.txt").exists()


def a_program_with_a_number_we_had_stays_open():
    if not WINDOWS:
        return "only Windows goes by numbers"
    mine, other = other_window("ours"), other_window("bystander")
    try:
        screen.ours(mine.pid)
        screen.BORN[os.getpid()] = screen.born(os.getpid()) - 10**7  # as if our app had this process's number once, before it began
        assert screen.processes_of("", {os.getpid()}) == set(), "what another program started counts as ours"
        screen.kill({os.getpid(), mine.pid})
        assert mine.poll() is not None and other.poll() is None, (mine.poll(), other.poll())
    finally:
        mine.kill()
        other.kill()


def no_key_reaches_another_program():
    other = other_window("bank")
    wid = next(w for w, (_, t) in screen.windows().items() if t == "bank")
    ok, said = check(f'''import drive, subprocess
app = drive.start(); app.window("box")
{f"import screen, time; screen.to_front({wid}); time.sleep(.5)" if WINDOWS else f'subprocess.run(["xdot" + "ool", "windowactivate", "--sync", "{wid}"])'}
app.type("secret"); app.keys("enter")''')
    other.kill()
    # '??' is the key nobody uses, which to_front presses so that Windows lets it choose the window (screen.py). It types nothing.
    heard = [k for k in other.stdout.read().split() if k not in ('??', b'??')]
    assert not ok and '"bank" is in front, not the app' in said and not heard, f"{said}\nbank heard: {heard!r}"


def a_program_nobody_named_stops_the_check():
    if WINDOWS:  # started by the app itself, and still not the app
        ok, said = check('import drive, time\napp = drive.start(); app.window("box"); [time.sleep(.2) for _ in range(100) if not '
                         'any("notepad" in t.lower() for _, t in drive.screen.windows().values())]; time.sleep(1)\n'
                         'app.keys("enter")',
                         app="import subprocess, threading\nthreading.Timer(1.5, lambda: subprocess.Popen(['notepad.exe'])).start()\n" + BOX)
        subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
        assert not ok and "notepad" in said.lower() and "keys: enter" not in said, said
        return
    ok, said = check('import drive, time\napp = drive.start(); app.window("box"); time.sleep(2.5); app.keys("enter")',
                     app="import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', \"import time; time.sleep(1); import tkinter as t; r=t.Tk(); r.title('admin tool'); r.after(4000, r.destroy); r.mainloop()\"], "
                     "env={k: v for k, v in __import__('os').environ.items() if k != 'CUPID_APP_ID'})\n" + BOX)
    assert not ok and "admin tool" in said and "keys: enter" not in said, said


def only_the_plans_shortcut():
    ok, said = check('import drive\napp = drive.start(); app.press("alt+f4")', shortcut="ctrl+alt+p")
    assert not ok and "isn't the plan's shortcut" in said, said


def enter_only_on_the_right_pick():
    ok, said = check('import drive\napp = drive.start(); app.window("box"); app.keys("enter")', opens=["Calculator"])
    assert not ok and "use app.enter" in said, said
    ok, said = check('import drive\napp = drive.start(); app.window("box"); app.enter(expecting="Calculator")', opens=["Calculator"])
    assert not ok and "doesn't show Calculator" in said and not (Path("notes.txt")).exists(), said


def an_older_copy_isnt_taken_for_the_new_one():
    old = other_window("box")
    try:
        ok, said = check('import drive\ndrive.start(within=2)', app="raise SystemExit('port taken')", left=1)
    finally:
        old.kill()
    assert not ok and "no running sign" in said, said


def an_app_that_never_shows_up_fails_with_its_own_words():
    ok, said = check('import drive\ndrive.start(within=2)', app="raise SystemExit('port taken')")
    assert not ok and ("no running sign" if WINDOWS else "port taken") in said, said
    if WINDOWS:  # pythonw has no words; a start file that keeps its black window does
        ok, said = check('import drive\ndrive.start(within=2)', app="raise SystemExit('port taken')", command=f'"{PYTHON}" box.py')
        assert not ok and "port taken" in said, said


def a_black_window_next_to_the_app_is_no_stranger():
    if not WINDOWS:
        return "only Windows opens one"
    seen = Path(tempfile.mkdtemp()) / "seen.txt"  # the normal start, then the minimized one, which Windows never gives to its Terminal
    look = f"""
print(*[drive.screen.program(p) for w, (p, _) in drive.screen.windows().items() if w not in app.before and drive.screen.is_console(w)],
      file=open({str(seen)!r}, "a"))
"""
    ok, said = check(CORE + look, command=f'"{PYTHON}" box.py')
    assert ok, said
    print("black window in:", hosts := seen.read_text().split())
    assert len(hosts) == 2 and os.environ.get("BLACK_WINDOW", ".exe") in hosts[0], hosts


def a_black_window_never_takes_the_keys():
    if not WINDOWS:
        return "only Windows opens one"
    # it comes up when it likes, so more than one start; at the end one comes in front after the start, and that has to fail
    body = """
import pathlib, subprocess, time
for n in range(1, 6):
    app = drive.start(); app.window("box"); app.type(f"Milk {n}"); app.keys("enter"); time.sleep(.3)
    got = pathlib.Path("notes.txt").read_text(encoding="utf-8").split("\\n")
    assert len(got) == n + 1 and got[-2] == f"Milk {n}", got
    if n < 5:
        app.stop()
        drive._wait(lambda: not set(drive.screen.windows()) - app.before, 5)
there = set(drive.screen.windows())
extra = subprocess.Popen("cmd /k title box.cmd", creationflags=subprocess.CREATE_NEW_CONSOLE)
try:
    it = drive._wait(lambda: next((w for w, (_, t) in drive.screen.windows().items() if w not in there and "box.cmd" in t), 0), 10)
    drive.screen.to_front(it)
    assert it and drive._wait(lambda: drive.screen.front() == it, 3), "no second black window in front"
    try:
        app.window("box")
    except drive.Wrong as e:
        print("behind:", e)
finally:
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(extra.pid)], capture_output=True)
"""
    ok, said = check("import drive" + body, command=f'"{PYTHON}" box.py')
    assert ok and "behind:" in said and "box.cmd" in said.split("behind:")[1], said
    # a start file that's done at once has no such window to wait for
    ok, said = check("import drive, time\nt = time.time(); drive.start(); took = time.time() - t; print('took', took); assert took < 6")
    assert ok, said


def a_cut_off_check_doesnt_leave_the_app():
    import checks
    keep, checks.SECONDS = checks.SECONDS, 3
    try:
        ok, _ = check('import drive, time\ndrive.start(); time.sleep(30)')
    finally:
        checks.SECONDS = keep
    assert not ok


def a_page_leaves_a_picture_for_test():
    """With a stand-in for Chrome on the PATH: the right address, its own profile, and the picture lands with the check's output."""
    tools, tree, folder, out = (Path(tempfile.mkdtemp()) for _ in range(4))
    if WINDOWS:
        return _a_real_browser_takes_it(tree, folder, out)
    (tools / "google-chrome").write_text('#!/bin/bash\necho "$@" > "$0.said"\nfor a in "$@"; do case "$a" in --screenshot=*) echo png > "${a#*=}";; esac; done\n')
    (tools / "google-chrome").chmod(0o755)
    (tree / "index.html").write_text("<!doctype html><html><body>hello</body></html>")
    start_file(tree, "serve", f'"{PYTHON}" -m http.server 8765 --bind 127.0.0.1' if WINDOWS else f"{PYTHON} -m http.server 8765 --bind 127.0.0.1")
    (folder / "C1.py").write_text('import drive\napp = drive.start(); assert "hello" in app.page("/")')
    keep, os.environ["PATH"] = os.environ["PATH"], f"{tools}{os.pathsep}{os.environ['PATH']}"
    try:
        got = Checks(folder).run(["C1"], tree, {**PLAN, "kind": "web", "start": "serve" + START, "running": {"url": "http://127.0.0.1:8765/"}}, out, lambda: None)["C1"]
    finally:
        os.environ["PATH"] = keep
    said = (tools / "google-chrome.said").read_text()
    assert got["ok"] and list(out.rglob("C1-*.png")), got["tail"]
    assert "http://127.0.0.1:8765/" in said and "--user-data-dir=" in said, said


def _colours(picture):
    """How many of 100 points spread over the picture have which colour."""
    import tkinter as tk
    from collections import Counter
    r = tk.Tk()
    img = tk.PhotoImage(master=r, file=str(picture))
    found = Counter(tuple(img.get(img.width() * x // 10, img.height() * y // 10)) for x in range(10) for y in range(10))
    r.destroy()
    return found


def _a_real_browser_takes_it(tree, folder, out):
    """Windows always has Edge, so nothing stands in for it there."""
    (tree / "index.html").write_text("<!doctype html><html><body style='background:#00f'>hello</body></html>")
    start_file(tree, "serve", f'"{PYTHON}" -m http.server 8765 --bind 127.0.0.1')
    (folder / "C1.py").write_text('import drive\napp = drive.start(); assert "hello" in app.page("/")')
    got = Checks(folder).run(["C1"], tree, {**PLAN, "kind": "web", "start": "serve" + START, "running": {"url": "http://127.0.0.1:8765/"}}, out, lambda: None)["C1"]
    pictures = list(out.rglob("C1-*.png"))
    assert got["ok"] and pictures and pictures[0].read_bytes()[:4] == b"\x89PNG", (got["tail"], pictures)
    assert _colours(pictures[-1])[(0, 0, 255)] > 50, "the page is blue and its picture isn't"


def the_window_ends_up_in_a_picture():
    tree, folder, out = (Path(tempfile.mkdtemp()) for _ in range(3))
    (tree / "box.py").write_text(BOX, encoding="utf-8")
    start_file(tree, "box", BOX_COMMAND)
    (folder / "C1.py").write_text(CORE, encoding="utf-8")
    got = Checks(folder).run(["C1"], tree, PLAN, out, lambda: None)["C1"]
    pictures = list(out.rglob("C1-*.png"))
    assert got["ok"] and pictures and all(p.read_bytes()[:4] == b"\x89PNG" and p.stat().st_size > 100 for p in pictures), (got["tail"], pictures)
    if WINDOWS:
        assert len(_colours(pictures[-1])) > 1, f"the picture is all one colour: {_colours(pictures[-1])}"


PICKER = '''import ctypes, subprocess, threading, tkinter as tk
from ctypes import wintypes
r = tk.Tk(); r.title("picker"); e = tk.Entry(r); e.pack(); r.withdraw()
n = tk.Toplevel(r); n.title("picker is running"); tk.Label(n, text="ready").pack(); n.after(2500, n.destroy)
def show(_=None): r.deiconify(); r.lift(); r.focus_force(); e.focus_force()
def pick(_): r.withdraw(); r.title("picker"); subprocess.Popen(["notepad.exe"])
e.bind("<KeyRelease>", lambda _: r.title("picker - Notepad" if e.get().lower().startswith("no") else "picker"))
r.bind("<Return>", pick); r.bind("<<show>>", show)
def listen():
    if not ctypes.windll.user32.RegisterHotKey(None, 1, 1 | 2, 0x78): return
    m = wintypes.MSG()
    while ctypes.windll.user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
        if m.message == 0x312: r.event_generate("<<show>>")
threading.Thread(target=listen, daemon=True).start()
r.mainloop()
'''


def a_shortcut_opens_the_app_and_enter_starts_the_pick():
    """An app that waits in the background: its notice, its shortcut, typing, and Enter that opens another program."""
    if not WINDOWS:
        return "a global shortcut needs Windows here"
    ok, said = check('''import drive, time
app = drive.start(); time.sleep(3); app.press("ctrl+alt+f9"); app.window("picker"); app.type("no"); time.sleep(.5)
app.enter(expecting="Notepad"); app.opened("Notepad"); app.gone("picker")''', app=PICKER, shortcut="ctrl+alt+f9", opens=["Notepad"], running={"window": "picker is running"},
                     contract=["title: picker"])
    subprocess.run(["taskkill", "/F", "/IM", "notepad.exe"], capture_output=True)
    assert ok, said


def a_shortcut_the_app_itself_holds_isnt_taken():
    """The user changes an app that's running for them: its own shortcut may stay in the plan, and it's closed before the new one is tried."""
    if not WINDOWS:
        return "a global shortcut needs Windows here"
    import plan
    from run import Run
    root = Path(tempfile.mkdtemp())
    (root / "picker.py").write_text(PICKER, encoding="utf-8")
    p = subprocess.Popen([sys.executable, "picker.py"], cwd=root)
    end = time.time() + 20
    while not screen.shortcut_taken("ctrl+alt+f9") and time.time() < end:
        time.sleep(.2)

    def says_taken():
        return any("already used" in b for b in plan.problems({**PLAN, "shortcut": "ctrl+alt+f9"}, root))
    assert says_taken(), "another program holds it and the plan was let through"
    app = {"id": "old", "pids": [p.pid], "born": [screen.born(p.pid)]}
    real, plan.load_record = plan.load_record, lambda _: {"app": app}
    try:
        assert not says_taken(), "its own shortcut counts as another program's"
    finally:
        plan.load_record = real
    old = Run.__new__(Run)
    old.rec, old.say = {"app": app}, print
    old._stop_our_app()
    p.wait(10)
    assert not says_taken(), "still held after the app was closed"


def _light(files, checks, *args, again=False):
    p = tried(files, checks, *args)
    first = p.out
    if again:
        p.cupid("try", "--again")
    app = p.record().get("app") or {"id": "none", "pids": []}
    screen.kill(screen.processes_of(app["id"], set(app["pids"])))
    return first, p.out


def _box_files():
    tree = Path(tempfile.mkdtemp())
    start_file(tree, "box", BOX_COMMAND)
    return {"box" + START: (tree / ("box" + START)).read_text(), "box.py": BOX}


def a_second_window_of_the_app_can_be_checked():
    """The plain message for wrong input. On the light road no plan names it."""
    files = _box_files()
    files["box.py"] = BOX.replace("def add(_):\n", "from tkinter import messagebox\ndef add(_):\n    if not e.get():\n        "
                                  "messagebox.showinfo('Nothing to save', 'Type something first'); return\n")
    out, _ = _light(files, {"C1.py": CORE, "C2.py": 'import drive\napp = drive.start(); app.window("box"); app.keys("enter"); app.window("Nothing to save")\n'},
                    "--start", "box" + START, "--window", "box")
    assert "Tried by" in out and "It's running" in out, out


def a_window_with_the_apps_name_isnt_the_app():
    """An editor or a folder window with the app's name in its title, as when the folder is called after the app."""
    other = other_window("box - some editor")
    try:
        out, _ = _light(_box_files(), {"C1.py": CORE}, "--start", "box" + START, "--window", "box")
    finally:
        other.kill()
    assert "It's running" in out, out


def a_page_can_be_tried_again_after_the_hand_over():
    """The copy that was started for the user has to be found and closed, on Windows by the port it listens on."""
    tree = Path(tempfile.mkdtemp())
    start_file(tree, "serve", f'"{PYTHON}" -m http.server 8767 --bind 127.0.0.1' if WINDOWS else f"{PYTHON} -m http.server 8767 --bind 127.0.0.1")
    first, second = _light({"serve" + START: (tree / ("serve" + START)).read_text(), "index.html": "<!doctype html><html>hello</html>"},
                           {"C1.py": 'import drive\napp = drive.start(); assert "hello" in app.page("/")\n'}, "--start", "serve" + START,
                           "--url", "http://127.0.0.1:8767/", again=True)
    assert "It's running" in first and "It's running" in second, (first, second)


def the_whole_road_ends_with_a_running_app():
    """Empty folder, plan, one yes, built, tried with real keys, merged, and left running after the command is gone."""
    p = Project(1, "box_app", git=False)
    p.plan = json.loads(json.dumps(PLAN))
    p.save_plan()
    p.env.update({k: os.environ[k] for k in ("DISPLAY", "XAUTHORITY", "PATH") if k in os.environ}, APP_PYTHON=PYTHON)
    p.planned()
    assert "your screen and keyboard twice" in p.out and "starting it for you" in p.out
    p.says("yes")
    r = subprocess.run([*CUPID, "go"], cwd=p.root, env=p.env, capture_output=True, text=True, encoding="utf-8", start_new_session=not WINDOWS)
    assert f'box is running: I started `box{START}` and saw the window "box"' in r.stdout, r.stdout + r.stderr
    assert "ASK THE USER" not in r.stdout and "Tried for real, with real key presses" in r.stdout, r.stdout
    time.sleep(1)
    app = p.record()["app"]
    assert "box" in [t for _, t in screen.windows().values()] and app["pids"], "it isn't running any more"
    assert not (p.root / "notes.txt").exists(), "the try left its notes in the user's folder"
    screen.kill(screen.processes_of(app["id"], set(app["pids"])))


def an_app_that_passes_but_wont_start_from_the_real_folder():
    p = Project(1, "box_only_in_the_try", git=False)
    p.plan = json.loads(json.dumps(PLAN))
    p.save_plan()
    p.env.update({k: os.environ[k] for k in ("DISPLAY", "XAUTHORITY", "PATH") if k in os.environ}, APP_PYTHON=PYTHON)
    p.planned()
    out = p.go()
    assert "NOT running now" in out and "box is running" not in out, out


def main():
    """Each test in a process of its own, so one that hangs is cut off, named, and doesn't take the rest with it."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    names = [n for n, f in globals().items() if callable(f) and getattr(f, "__module__", "") == "__main__" and n[0] != "_"
             and n not in ("check", "other_window", "main", "tried") and f.__class__.__name__ == "function"]
    if len(sys.argv) == 3 and sys.argv[1] == "--one":
        why = globals()[sys.argv[2]]()
        print(f"SKIP  {sys.argv[2]}: {why}" if why else f"pass  {sys.argv[2]}")
        return 0
    failed = 0
    for name in [n for n in names if len(sys.argv) < 2 or n in sys.argv[1:]]:
        with tempfile.TemporaryFile() as out:
            p = subprocess.Popen([sys.executable, "-X", "faulthandler", __file__, "--one", name], stdout=out, stderr=subprocess.STDOUT)
            try:
                p.wait(150)
            except subprocess.TimeoutExpired:
                kill_tree(p)
                p.returncode = "cut off after 150 s"
            out.seek(0)
            said = out.read().decode("utf-8", "replace").strip()
        failed += p.returncode != 0
        print(said if p.returncode == 0 else f"FAIL  {name} ({p.returncode})\n{said[-2500:]}", flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
