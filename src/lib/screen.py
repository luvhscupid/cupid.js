"""Windows on the screen, real key presses, and starting a file the way a double-click does. Linux (X11) and Windows.

Used by drive.py (the checks) and by the hand-over, so what was tried and what the user gets start the same way."""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

WINDOWS = os.name == "nt"
NO_CONSOLE = {"creationflags": 0x08000000} if WINDOWS else {}  # a console that pops up would take the keys away from the app
MARK = "CUPID_APP_ID"  # in the environment of an app we start: every process it starts inherits it (Linux)

if WINDOWS:
    import ctypes
    from ctypes import wintypes
    user32, kernel32, shell32 = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.shell32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]

    class JobLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; only the flags are used
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64), ("flags", wintypes.DWORD), ("smallest", ctypes.c_size_t),
                    ("largest", ctypes.c_size_t), ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.VkKeyScanW.argtypes = [wintypes.WCHAR]

    class KeyInput(ctypes.Structure):
        _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class Input(ctypes.Structure):  # the union's largest member is the mouse's, 32 bytes on 64-bit
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", type("U", (ctypes.Union,), {"_fields_": [("key", KeyInput), ("room", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]}))]

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                    ("exe", ctypes.c_wchar * 260)]

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("mask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("verb", wintypes.LPCWSTR), ("file", wintypes.LPCWSTR), ("params", wintypes.LPCWSTR),
                    ("folder", wintypes.LPCWSTR), ("show", ctypes.c_int), ("inst", wintypes.HINSTANCE),
                    ("idlist", ctypes.c_void_p), ("cls", wintypes.LPCWSTR), ("key", wintypes.HKEY),
                    ("hotkey", wintypes.DWORD), ("icon", wintypes.HANDLE), ("process", wintypes.HANDLE)]


def trouble() -> str:
    """Why this computer can't show windows or take key presses from a program, or ''."""
    if WINDOWS:
        return ""
    if not os.environ.get("DISPLAY"):
        return "there is no X display here (a Wayland-only session can't be tried)"
    return "" if shutil.which("xdotool") else "xdotool isn't installed (it presses the keys): sudo apt install xdotool"


def _xdo(*args: str) -> str:
    r = subprocess.run(["xdotool", *args], capture_output=True, text=True, errors="replace", timeout=20)
    return r.stdout.strip() if r.returncode == 0 else ""


def windows() -> dict[int, tuple[int, str]]:
    """Every visible window with a title: {window id: (process id, title)}."""
    found: dict[int, tuple[int, str]] = {}
    if not WINDOWS:
        for _ in range(5):  # a window that closes while xdotool lists them makes it give up halfway: look again
            r = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "."], capture_output=True, text=True, timeout=20)
            if r.returncode == 0 or not r.stderr.strip():
                break
        for wid in r.stdout.split():
            title = _xdo("getwindowname", wid)
            if title:
                found[int(wid)] = (int(_xdo("getwindowpid", wid) or 0), title)
        return found

    def each(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if length and user32.IsWindowVisible(hwnd):
            title, pid = ctypes.create_unicode_buffer(length + 1), wintypes.DWORD()
            user32.GetWindowTextW(hwnd, title, length + 1)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found[int(hwnd)] = (pid.value, title.value)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return found


def front() -> int:
    return int(user32.GetForegroundWindow() or 0) if WINDOWS else int(_xdo("getactivewindow") or 0)


def to_front(wid: int) -> None:
    """What a user's own double-click does by itself: the new window comes to the front. Windows keeps a window behind when the
    program that started it isn't the one being used. Only for right after a start: after a shortcut the app has to manage it."""
    if WINDOWS and front() != wid:
        _key(0xE8)  # a key nobody uses: whoever sent the last key press may choose the window in front
        user32.ShowWindow(wintypes.HWND(wid), 9) if user32.IsIconic(wintypes.HWND(wid)) else None
        user32.SetForegroundWindow(wintypes.HWND(wid))


def is_console(wid: int) -> bool:
    """The black window a .cmd start file opens. On Windows 11 it belongs to Windows Terminal, not to the app."""
    if not WINDOWS:
        return False
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(wintypes.HWND(wid), name, 64)
    return name.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")


def picture(wid: int, file: Path) -> None:
    """A picture of this one window, if this computer has something to take it with. Never a reason to fail."""
    try:
        if WINDOWS:
            box = wintypes.RECT()
            user32.GetWindowRect(wintypes.HWND(wid), ctypes.byref(box))
            w, h = box.right - box.left, box.bottom - box.top
            if w > 0 and h > 0:
                file.write_bytes(_png(w, h, _screen(box.left, box.top, w, h)))
        else:
            subprocess.run(["import", "-window", str(wid), str(file)], capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _screen(left: int, top: int, w: int, h: int) -> bytes:
    """What the screen shows there, as blue, green, red and a spare byte for each point, the first line on top."""
    gdi32, points = ctypes.windll.gdi32, ctypes.create_string_buffer(w * h * 4)
    for f in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
        f.restype = ctypes.c_void_p
    screen = ctypes.c_void_p(user32.GetDC(None))
    memory = ctypes.c_void_p(gdi32.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi32.CreateCompatibleBitmap(screen, w, h))
    before = ctypes.c_void_p(gdi32.SelectObject(memory, bitmap))
    gdi32.BitBlt(memory, 0, 0, w, h, screen, left, top, 0x00CC0020)
    gdi32.SelectObject(memory, before)
    head = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0), 40)
    gdi32.GetDIBits(memory, bitmap, 0, h, points, head, 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(None, screen)
    return points.raw


def _png(w: int, h: int, points: bytes) -> bytes:
    rgb = bytearray(w * h * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = points[2::4], points[1::4], points[0::4]
    lines = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))

    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(lines, 6)) + part(b"IEND", b"")


def page_picture(url: str, file: Path) -> bool:
    """A picture of a web page as a browser draws it, with whatever Chrome or Edge this computer has."""
    names = ["google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"]
    fixed = [Path(os.environ.get(v, "-")) / p for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
             for p in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")]
    browser = next((b for b in map(shutil.which, names) if b), None) or next((str(p) for p in fixed if p.is_file()), None)
    if not browser:
        return False
    profile = tempfile.mkdtemp(prefix="cupid-page-")  # its own, so it never joins or touches the user's open browser
    try:
        subprocess.run([browser, "--headless=new", "--disable-gpu", f"--user-data-dir={profile}", "--no-first-run", *([] if WINDOWS else ["--no-sandbox"]), "--window-size=1280,900",
                        "--virtual-time-budget=3000", f"--screenshot={file}", url], capture_output=True, timeout=60, **NO_CONSOLE)
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return file.is_file()


def close(wid: int) -> None:
    """Ask a window to close, as its X button does."""
    if WINDOWS:
        user32.PostMessageW(wintypes.HWND(wid), 0x0010, 0, 0)
    elif subprocess.run(["xdotool", "windowquit", str(wid)], capture_output=True).returncode:  # older xdotool
        _xdo("windowactivate", "--sync", str(wid))
        if front() == wid:
            press("alt+f4")


# ------------------------------------------------------------------ keys

NAMES = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "super": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B,
         "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "home": 0x24, "end": 0x23,
         "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "pageup": 0x21, "pagedown": 0x22}
X_NAMES = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab", "backspace": "BackSpace",
           "delete": "Delete", "home": "Home", "end": "End", "left": "Left", "up": "Up", "right": "Right", "down": "Down",
           "pageup": "Prior", "pagedown": "Next", "win": "super"}


def key_codes(combo: str) -> list[int]:
    """'ctrl+alt+p' as Windows key codes. A key it doesn't know is an error, not a guess."""
    codes = []
    for name in combo.lower().replace(" ", "").split("+"):
        if name in NAMES:
            codes.append(NAMES[name])
        elif len(name) == 1 and name.isalnum():
            codes.append(ord(name.upper()))
        elif name[:1] == "f" and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
            codes.append(0x6F + int(name[1:]))
        else:
            raise ValueError(f"unknown key {name!r} in {combo!r}")
    return codes


EXTENDED = {0x2E, 0x24, 0x23, 0x25, 0x26, 0x27, 0x28, 0x21, 0x22, 0x5B}  # without this flag they're the number pad's


def _key(code: int, up: bool | None = None) -> None:
    """Press and release, or only one of them. With the scan code: some shortcut libraries look at nothing else."""
    for release in ((False, True) if up is None else (up,)):
        user32.keybd_event(code, user32.MapVirtualKeyW(code, 0), (code in EXTENDED) | (2 if release else 0), 0)


def press(combo: str) -> None:
    """A real key press through the system, so it takes the same road as the user's. drive.py decides when it's allowed."""
    codes = key_codes(combo)
    if not WINDOWS:
        names = combo.lower().replace(" ", "").split("+")
        _xdo("key", "--clearmodifiers", "+".join(X_NAMES.get(k) or (k.upper() if len(k) > 1 and k[0] == "f" else k) for k in names))
        return
    for c in codes:
        _key(c, up=False)
    time.sleep(0.05)  # some apps look at the keys now and then instead of being told
    for c in reversed(codes):
        _key(c, up=True)


def type_text(text: str) -> None:
    if not WINDOWS:
        for part in re.findall(r"[ -~]+|[^ -~]", text):
            if part.isascii():
                _xdo("type", "--delay", "30", "--", part)
            else:  # `xdotool type` turns a capital like Ä into ä on a keyboard that doesn't have it
                _xdo("key", ("shift+" if part.isupper() else "") + f"U{ord(part):04X}")
                time.sleep(0.03)
        return
    for ch in text:
        scan = user32.VkKeyScanW(ch) if ord(ch) < 0x10000 else -1
        if scan == -1 or scan >> 8 > 1:  # not on this keyboard, or only with AltGr: sent as the character itself
            units = ch.encode("utf-16-le")
            for n in range(0, len(units), 2):
                for flags in (4, 6):
                    one = Input(type=1, key=KeyInput(0, int.from_bytes(units[n:n + 2], "little"), flags, 0, 0))
                    user32.SendInput(1, ctypes.byref(one), ctypes.sizeof(one))
        else:
            _key(0x10, up=False) if scan >> 8 else None
            _key(scan & 0xFF)
            _key(0x10, up=True) if scan >> 8 else None
        time.sleep(0.03)


def shortcut_taken(combo: str) -> bool | None:
    """Whether another program already holds this shortcut. None when this system can't say."""
    if not WINDOWS:
        return None
    *mods, key = key_codes(combo)
    flags = sum({0x12: 1, 0x11: 2, 0x10: 4, 0x5B: 8}.get(m, 0) for m in mods)
    if not user32.RegisterHotKey(None, 0xC0D1, flags, key):
        return True
    user32.UnregisterHotKey(None, 0xC0D1)
    return False


# ------------------------------------------------------------------ starting and following an app

def start(file: Path, app_id: str, log: Path, minimized: bool = False) -> int:
    """Start a file as a double-click does, from its own folder. Returns the process id it knows (0 if none)."""
    if WINDOWS:
        info = ShellExecuteInfo(mask=0x40, verb="open", file=str(file), folder=str(file.parent), show=7 if minimized else 1)
        info.size = ctypes.sizeof(info)
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            raise OSError(f"Windows couldn't open {file.name}: {ctypes.FormatError()}")
        # its handle stays open: as long as we live, nobody else gets the number
        return ours(kernel32.GetProcessId(info.process)) if info.process else 0
    command = [str(file)] if os.access(file, os.X_OK) else ["bash", str(file)]
    if file.suffix == ".desktop":
        line = next((ln[5:] for ln in file.read_text(encoding="utf-8").splitlines() if ln.startswith("Exec=")), "")
        command = ["bash", "-c", line.split("%")[0]]
    log.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CUPID_", "CLAUDE", "ANTHROPIC_"))}
    with open(log, "wb") as out:
        return subprocess.Popen(command, cwd=file.parent, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                start_new_session=True, env={**env, MARK: app_id}).pid


def last_words(file: Path) -> str:
    """Windows keeps nothing of what a double-clicked file printed. When it didn't start, run it once more, unseen, and listen."""
    if not WINDOWS or file.suffix.lower() not in (".cmd", ".bat"):
        return ""
    with tempfile.TemporaryFile() as out:
        p, pids = subprocess.Popen(["cmd", "/c", str(file)], cwd=file.parent, stdin=subprocess.DEVNULL, stdout=out, stderr=out, **NO_CONSOLE), set()
        ours(p.pid)
        end = time.monotonic() + 6
        while p.poll() is None and time.monotonic() < end:
            pids |= processes_of("", {p.pid})
            time.sleep(0.1)
        kill(processes_of("", pids | {p.pid}))
        out.seek(0)
        return out.read().decode("utf-8", "replace").strip()[-600:]


def processes_of(app_id: str, known: set[int]) -> set[int]:
    """The app's living processes: on Linux those carrying its mark, on Windows the known ones and their children
    (call it now and then while the app runs, so a launcher that ends early doesn't lose its children)."""
    if not WINDOWS:
        found = set()
        for p in Path("/proc").iterdir():
            try:
                if p.name.isdigit() and f"{MARK}={app_id}".encode() in (p / "environ").read_bytes().split(b"\0") \
                        and (p / "stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
                    found.add(int(p.name))
            except OSError:
                continue
        return found
    snapshot, entry, parents = kernel32.CreateToolhelp32Snapshot(2, 0), ProcessEntry(), {}
    entry.size = ctypes.sizeof(entry)
    more = kernel32.Process32FirstW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
    while more:
        parents[entry.pid] = entry.parent
        more = kernel32.Process32NextW(wintypes.HANDLE(snapshot), ctypes.byref(entry))
    kernel32.CloseHandle(wintypes.HANDLE(snapshot))
    for pid in known:
        ours(pid) if pid not in BORN else None
    family = _family({p: BORN[p] for p in known}, parents, born)
    BORN.update(family)
    known |= set(family)
    return set(family)


BORN: dict[int, int] = {}  # Windows: the processes that are ours by number, and when each began


def ours(pid: int) -> int:
    """Windows gives a number to another process once the first one is gone, so ours is a number and a beginning. When it can't be
    told any more, only what begins from now on can come from it."""
    BORN[pid] = born(pid) or int((time.time() + 11_644_473_600) * 10**7)
    return pid


def _family(known: dict[int, int], parents: dict[int, int], born) -> dict[int, int]:
    """Of the living processes {number: its parent's number}, those that are known and what they started, each with its beginning.
    A process keeps its parent's number for good. So an old one can seem to come from ours, when ours got the number of its parent."""
    found, tree = {}, dict(known)
    grown = True
    while grown:
        grown = False
        for pid, parent in parents.items():
            if pid in found or not pid:
                continue
            began = born(pid) if pid in known or parent in tree else 0
            if pid in known and began == known[pid]:
                found[pid] = began
            elif parent in tree and began >= tree[parent] > 0:  # not older than its parent
                now = born(parent) if parent in parents else 0  # another process may have the parent's number by now, and it's that one's
                if not now or now == tree[parent] or began < now:
                    found[pid] = tree[pid] = began
                    grown = True
    return found


class Fence:
    """Everything a command starts ends with it, also a server that cut itself loose. Otherwise yesterday's code goes on answering, and a
    check passes for an app that's broken now. Windows: a job. Linux: what loses its parent is handed to us, so it's still below us."""

    def __init__(self):
        if WINDOWS:
            self.job = kernel32.CreateJobObjectW(None, None)
            limits = JobLimits(flags=0x2000)  # it all ends when we do, also when we're killed: what's left would hold on to the folder
            kernel32.SetInformationJobObject(self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        else:
            from ctypes import CDLL
            CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
            self.before = _below(os.getpid())

    def around(self, p: subprocess.Popen) -> None:
        if WINDOWS and self.job:
            kernel32.AssignProcessToJobObject(self.job, int(p._handle))

    def clear(self) -> None:
        if WINDOWS:
            if self.job:
                kernel32.TerminateJobObject(self.job, 1)
                kernel32.CloseHandle(self.job)
                self.job = None
            return
        for _ in range(5):  # one that ends may have started another
            left = _below(os.getpid()) - self.before
            if not left:
                return
            kill(left)
            for pid in left:
                try:
                    os.waitpid(pid, os.WNOHANG)
                except OSError:
                    pass


def _below(pid: int) -> set[int]:
    """The living processes below this one (Linux)."""
    children: dict[int, list[int]] = {}
    for p in Path("/proc").iterdir():
        try:
            if p.name.isdigit():
                state, parent = (p / "stat").read_text(errors="replace").rsplit(")", 1)[1].split()[:2]
                children.setdefault(int(parent), []).append(int(p.name) if state != "Z" else 0)
        except (OSError, IndexError):
            continue
    found, todo = set(), [pid]
    while todo:
        new = [c for c in children.get(todo.pop(), []) if c]
        found |= set(new)
        todo += new
    return found


def born(pid: int) -> int:
    """When this process started, on Windows, or 0. A number of a process that's gone is given to another one sooner or later."""
    if not WINDOWS:
        return 0
    handle, times = kernel32.OpenProcess(0x1000, False, pid), [wintypes.FILETIME() for _ in range(4)]
    if not handle:
        return 0
    ok = kernel32.GetProcessTimes(handle, *map(ctypes.byref, times))
    kernel32.CloseHandle(handle)
    return (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) if ok else 0


def serving(url: str) -> set[int]:
    """Windows: the process that listens on this address's port. Explorer started it, so nobody else can say its number."""
    port = re.search(r":(\d+)", url.split("//")[-1])
    if not WINDOWS or not port:
        return set()
    lines = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, errors="replace", **NO_CONSOLE).stdout.splitlines()
    # local address, foreign address with port 0 when it listens (the word for that is translated), ..., the process
    return {ours(int(c[-1])) for c in map(str.split, lines) if len(c) > 3 and c[1].endswith(":" + port.group(1)) and c[2].endswith(":0") and c[-1].isdigit()}


def program(pid: int) -> str:
    """The name of the program a process runs, like notepad.exe, or ''."""
    if not WINDOWS:
        try:
            return Path(f"/proc/{pid}/comm").read_text().strip()
        except OSError:
            return ""
    handle, name, size = kernel32.OpenProcess(0x1000, False, pid), ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    if not handle:
        return ""
    ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, name, ctypes.byref(size))
    kernel32.CloseHandle(handle)
    return Path(name.value).name.lower() if ok else ""


def kill(pids: set[int]) -> None:
    """These and, on Windows, what they started. Not with `taskkill /T`: nothing says it looks further than the numbers."""
    for _ in range(5 if WINDOWS else 0):  # one that ends may have started another
        left = processes_of("", set(pids))
        for pid in left:
            handle = kernel32.OpenProcess(0x101001, False, pid)  # end it, wait for it, and ask when it began
            if handle:
                if born(pid) == BORN[pid]:
                    kernel32.TerminateProcess(handle, 1)
                    kernel32.WaitForSingleObject(handle, 3000)
                kernel32.CloseHandle(handle)
        if not left:
            return
    if WINDOWS:
        return
    for pid in pids:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    if pids:
        time.sleep(0.3)
        for pid in pids:
            try:
                os.kill(pid, 9)
            except OSError:
                pass


def ready(sign: dict, root: Path, own: set[int] | None = None, before: set[int] = frozenset()) -> str:
    """What was seen when the plan's running sign shows, or ''. sign: {"window": title} | {"url": ...} |
    {"file": path, "text": ...}. With `own`, a window counts only when it belongs to one of these processes; those
    in `before` were there already and never count."""
    if sign.get("window"):
        for wid, (pid, title) in windows().items():
            if wid not in before and sign["window"].lower() in title.lower() and (own is None or pid in own or not pid):
                return f'the window "{title}"'
    elif sign.get("url"):
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(sign["url"], timeout=2) as r:
                return f"{sign['url']} answers ({r.status})"
        except (OSError, urllib.error.URLError, ValueError):
            return ""
    elif sign.get("file"):
        f = Path(os.path.expandvars(sign["file"])).expanduser()
        try:
            if sign.get("text", "").lower() in (f if f.is_absolute() else root / f).read_text(errors="replace").lower():
                return f"{f.name} says it's running"
        except OSError:
            return ""
    return ""
