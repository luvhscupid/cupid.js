"""How a check uses the app: `import drive`. The only way a check may start the app or press a key.

The program puts this file beside the checks. It reads the plan, so it starts only the plan's start file or command,
presses only the plan's shortcut outside the app, and sends every other key only while the app's own window is in front.
If something else is in front, or a program the plan doesn't name opens, the check fails instead of typing on.

    app = drive.start()                      start the app as the user will, wait for its running sign
                                             (web apps: a second start() is a second double-click)
    app.press("ctrl+alt+p")                  the plan's shortcut (works anywhere, like the user's)
    app.window("Notes", within=3)            wait until this window of the app is visible and in front; returns its title
    app.keys("down", "enter")                keys to the app's window
    app.type("hello")                        text to the app's window
    app.enter(expecting="Calculator")        Enter when it opens another program: only if the title shows the right pick
    app.opened("Calculator")                 that program's window came up (it's closed again)
    app.close("Notes")                       close that window as its X button does, and wait until it's gone
    app.gone("Notes")                        that window went away
                                             (what a list or a label shows can't be read here: check it through what the
                                             app keeps or does. Pictures of the window go to the review by themselves)
    app.page("/")                            web apps: the text the server sends
    done = drive.run("README.md", input="")  command-line tools: the plan's command with these arguments;
                                             done.out, done.err (errors usually go there), done.code
"""
import atexit
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import screen

PLAN = json.loads(os.environ["CUPID_PLAN"])
for name in ("PYTHONUTF8", "PYTHONPATH", "PYTHONUNBUFFERED"):  # these are for the check; the app gets what a double-click gives it
    os.environ.pop(name, None)
TREE = Path.cwd()


class Wrong(AssertionError):
    """The app didn't do it, or going on wasn't safe."""


def _wait(look, seconds):
    end = time.monotonic() + seconds
    while True:
        seen = look()
        if seen or time.monotonic() > end:
            return seen
        time.sleep(0.05)


def _text(said: bytes) -> str:
    """What a program printed: UTF-8, or the code page Windows programs still write."""
    try:
        text = said.decode("utf-8")
    except UnicodeDecodeError:
        text = said.decode("mbcs" if os.name == "nt" else "latin-1", "replace")
    return text.replace("\r\n", "\n")


def run(*args, input="", within=60):
    """A command-line tool's command from the plan (`start`), with these arguments."""
    if PLAN["kind"] in ("window", "web") or not PLAN["start"]:
        raise Wrong("this app isn't a command-line tool: use drive.start()")
    import shlex
    command = shlex.split(PLAN["start"].replace("\\", "/"))
    if command and command[0] in ("python", "python3", "py"):
        command[0] = sys.executable
        if len(command) > 1 and re.fullmatch(r"-\d(\.\d+)?(-\d\d)?", command[1]):  # py -3
            del command[1]
    elif command and not Path(command[0]).is_absolute() and (TREE / command[0]).is_file():
        command[0] = str(TREE / command[0])
    try:
        # into files: something the tool leaves running would hold a pipe open, and a right tool would look as if it never ends
        with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            given.write(input.encode("utf-8"))
            given.seek(0)
            code = subprocess.run([*command, *map(str, args)], stdin=given, stdout=out, stderr=err, timeout=within).returncode
            out.seek(0), err.seek(0)
            said, errors = out.read(), err.read()
    except FileNotFoundError:
        raise Wrong(f"{PLAN['start']} doesn't exist yet") from None
    print(f"ran {PLAN['start']} {' '.join(map(str, args))}: exit {code}")
    return SimpleNamespace(out=_text(said), err=_text(errors), code=code)


def start(within=15):
    return App(within)


class App:
    started: "set[int]" = set()  # what this check has started so far

    def __init__(self, within):
        file = (TREE / PLAN["start"]).resolve()
        if not file.is_file():
            raise Wrong(f"the start file {PLAN['start']} doesn't exist")
        if PLAN["kind"] == "window" and screen.trouble():
            raise Wrong(f"can't try a window app: {screen.trouble()}")
        self.programs: set[str] = set()  # what the app itself runs on; a program it opens later is another one
        self.id, self.pids, self._window = os.environ["CUPID_APP"], set(), 0
        self.before = set(screen.windows()) if PLAN["kind"] == "window" else set()
        sign = PLAN["running"]
        again = sign.get("url") and screen.processes_of(self.id, set(App.started))  # this check's own app is up: the user double-clicks once more
        if sign.get("url") and not again and screen.ready(sign, TREE):
            raise Wrong(f"something else already answers at {sign['url']}")
        self.sign_file = sign.get("file") and TREE / sign["file"]
        if self.sign_file and self.sign_file.is_file():
            self.sign_file.unlink()  # a sign left by an earlier start proves nothing
        self.log = Path(os.environ["CUPID_OUT"]) / f"{Path(sys.argv[0]).stem}-app.log"
        atexit.register(self.stop)
        pid = screen.start(file, self.id, self.log, minimized=os.environ.get("CUPID_START") == "minimized")
        self.pids = {pid} if pid else set()
        seen = _wait(lambda: screen.ready(sign, TREE, self.own(), self.before), within)
        if not seen:
            said = self.log.read_text(errors="replace")[-600:] if self.log.is_file() else ""
            new = [t for w, (_, t) in screen.windows().items() if w not in self.before] if PLAN["kind"] == "window" else []
            if screen.WINDOWS:
                screen.kill(self.own())
                said = screen.last_words(file)
            said += f" (these windows came up: {', '.join(new)})" if new else ""  # on Windows the only words it has
            raise Wrong(f"no running sign after {within} s. The app said: {said.strip() or 'nothing'}")
        self.programs = {screen.program(p) for p in self.own()}
        first = 0
        if sign.get("window"):
            first = next((w for w, (p, t) in screen.windows().items() if p in self.pids and sign["window"].lower() in t.lower()), 0)
            screen.to_front(first)
        if screen.WINDOWS and PLAN["kind"] == "window" and file.suffix.lower() in (".cmd", ".bat"):
            self._settle(pid, first)
        time.sleep(1 if again else 0)  # the second copy's own trouble needs a moment to show
        print(f"started {PLAN['start']}{' again' if again else ''}: {seen}")

    def own(self):
        self.pids |= screen.processes_of(self.id, self.pids)
        App.started |= self.pids
        if screen.WINDOWS:  # a check that's cut off can't close its app: the program does it, from this list
            (Path(os.environ["CUPID_OUT"]) / f"{self.id}.pids").write_text(" ".join(f"{p}:{screen.BORN.get(p, 0)}" for p in self.pids))
        return self.pids

    def picture(self):
        """What the app's window looks like now, for Test's review. Taken by itself after every key and at the end."""
        if self._window in screen.windows():
            screen.picture(self._window, Path(os.environ["CUPID_OUT"]) / f"{Path(sys.argv[0]).stem}-{time.monotonic_ns() // 10**6 % 10**7:07d}.png")

    def stop(self):
        self.picture()
        screen.kill(screen.processes_of(self.id, self.pids))

    # -------------------------------------------------- windows

    def _is_ours(self, w, pid, title):
        """Some Linux toolkits (Tk) don't say whose window it is. Then it counts when it came up after the start and the
        plan knows its title."""
        sign = PLAN["running"].get("window", "").lower()
        known = (sign and sign in title.lower()) or title.lower() in json.dumps([PLAN["contract"], PLAN["criteria"]], ensure_ascii=False).lower()
        if pid in self.own():
            return known or not self.programs or screen.program(pid) in self.programs
        return bool(pid == 0 and w not in self.before and known)

    def _mine(self, title):
        return next(((w, t) for w, (pid, t) in screen.windows().items() if title.lower() in t.lower() and self._is_ours(w, pid, t)), None)

    def window(self, title, within=3):
        t0 = time.monotonic()

        def look():
            hit = self._mine(title)
            return hit if hit and screen.front() == hit[0] else None
        hit = _wait(look, within)
        if not hit:
            back, front = self._mine(title), screen.windows().get(screen.front(), (0, "something without a title"))[1]
            raise Wrong(f'no "{title}" window in front within {within} s' + (f" (it's there, behind {front!r})" if back else ""))
        print(f'saw "{hit[1]}" in front after {time.monotonic() - t0:.1f} s')
        self._window = hit[0]
        return hit[1]

    def close(self, title):
        hit = self._mine(title)
        if not hit:
            raise Wrong(f'there is no "{title}" window to close')
        screen.close(hit[0])
        self.gone(title)

    def gone(self, title, within=3):
        if not _wait(lambda: self._mine(title) is None, within):
            raise Wrong(f'"{title}" is still there after {within} s')
        print(f'"{title}" went away')

    def _settle(self, cmd, first, within=8):
        """Windows can draw the start file's black window seconds after the app's own, on top of it, and it would take the
        keys. A user waits until that's over, so the start does too: the black window has come, unless its program has already
        ended, and the app's window has been in front for a while."""
        end, since = time.monotonic() + within, time.monotonic()
        while time.monotonic() < end:
            new = set(screen.windows()) - self.before
            black = {w for w in new if screen.is_console(w)}
            if screen.front() in black and first in new:
                screen.to_front(first)
                since = time.monotonic()
            elif not black and cmd in screen.processes_of(self.id, {cmd}):
                since = time.monotonic()
            elif time.monotonic() - since > 0.7:
                return
            time.sleep(0.05)

    def _strangers(self):
        """Windows that came up since the start, aren't the app's, and aren't programs the plan says it opens."""
        console = (Path(PLAN["start"]).name.lower(), "cmd.exe")  # the start file's own black window
        return {w: t for w, (pid, t) in screen.windows().items() if w not in self.before and not self._is_ours(w, pid, t)
                and not (screen.is_console(w) and any(c in t.lower() for c in console))
                and not any(name.lower() in t.lower() for name in PLAN["opens"])}

    def _front_is_ours(self):
        w = screen.front()
        pid, title = screen.windows().get(w, (0, "something without a title"))
        if not self._is_ours(w, pid, title):
            raise Wrong(f'"{title}" is in front, not the app: no keys sent')
        if self._strangers():
            raise Wrong(f"another program opened: {', '.join(self._strangers().values())}. No more keys sent")
        return title

    # -------------------------------------------------- input

    def press(self, combo):
        same = lambda a, b: sorted(a.lower().replace(" ", "").split("+")) == sorted(b.lower().replace(" ", "").split("+"))
        if not PLAN["shortcut"] or not same(combo, PLAN["shortcut"]):
            raise Wrong(f"{combo} isn't the plan's shortcut ({PLAN['shortcut'] or 'none'}): use app.keys() for keys in the app")
        if not screen.processes_of(self.id, self.pids):
            raise Wrong("the app isn't running any more: no key sent")
        screen.press(combo)
        print(f"pressed {combo}")

    def keys(self, *combos):
        for combo in combos:
            if PLAN["opens"] and combo.lower() in ("enter", "return"):
                raise Wrong('this app opens other programs: use app.enter(expecting="...")')
            self._front_is_ours()
            screen.press(combo)
            time.sleep(0.2)
            self.picture()
        print(f"keys: {' '.join(combos)}")

    def type(self, text):
        self._front_is_ours()
        screen.type_text(text)
        print(f"typed {text!r}")

    def enter(self, expecting):
        if not any(expecting.lower() == name.lower() for name in PLAN["opens"]):
            raise Wrong(f"the plan doesn't name {expecting} as something the app may open")
        if not _wait(lambda: expecting.lower() in self._front_is_ours().lower(), 1):
            raise Wrong(f'the title "{self._front_is_ours()}" doesn\'t show {expecting} as the pick: Enter not pressed')
        screen.press("enter")
        print(f"pressed Enter on {expecting}")

    def opened(self, name, within=10):
        def look():
            return next(((w, t) for w, (pid, t) in screen.windows().items()
                         if w not in self.before and not self._is_ours(w, pid, t) and w != self._window and name.lower() in t.lower()), None)
        hit = _wait(look, within)
        if self._strangers():
            raise Wrong(f"another program opened: {', '.join(self._strangers().values())}")
        if not hit:
            raise Wrong(f"{name} didn't open within {within} s")
        screen.close(hit[0])
        print(f'"{hit[1]}" opened')

    # -------------------------------------------------- web

    def page(self, path="/", data=None, within=10):
        base = re.match(r"https?://[^/]+", PLAN["running"]["url"]).group(0)
        body = data.encode() if isinstance(data, str) else data
        with urllib.request.urlopen(urllib.request.Request(base + path, data=body), timeout=within) as r:
            text = r.read().decode("utf-8", "replace")
        if not body and "<html" in text[:500].lower():  # what the page looks like, for Test's review
            screen.page_picture(base + path, Path(os.environ["CUPID_OUT"]) / f"{Path(sys.argv[0]).stem}-{time.monotonic_ns() // 10**6 % 10**7:07d}.png")
        print(f"{'POST' if body else 'GET'} {path}: {r.status}, {len(text)} characters")
        return text
