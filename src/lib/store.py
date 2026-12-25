"""Where Cupid.js keeps things: folders, settings, the run's record, git, and what the user really said.

Two places. `.cupid/` in the project holds what people read (the plan, the checks, logs). The data folder, outside the
project, holds what decides things (the run's record, the user's messages, global settings)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = os.name == "nt"
PLUGIN = Path(__file__).resolve().parent.parent


class Stop(Exception):
    """The run can't go on by itself. `say` is for the user, in plain words; `ask` is the question, if there is one."""

    def __init__(self, say: str, ask: str = "", kind: str = "stopped"):
        super().__init__(say)
        self.say, self.ask, self.kind = say, ask, kind


# ------------------------------------------------------------------ files

def sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def read_json(path: Path, default=None):
    """A missing or broken file gives the default. A file that is there but held by another program (antivirus, an
    indexer) is tried for a second and then raises: treating it as empty would overwrite it."""
    for n in range(20):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, NotADirectoryError, ValueError):
            return default
        except OSError:
            if n == 19:
                raise
            time.sleep(0.05)


def write_text(path: Path, text: str) -> None:
    """Whole or not at all: a temp file, then a rename, retried when Windows holds the old one for a moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(text.encode("utf-8"))
    for n in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if n == 19:
                raise
            time.sleep(0.05)


def write_json(path: Path, value) -> None:
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ folders

def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def base_data_dir() -> Path:
    """The same folder for hooks and for the Bash tool, worked out from where the plugin is installed
    (<plugins>/cache/<marketplace>/<name>/<version>), as Claude Code names it."""
    if os.environ.get("CUPID_DATA_DIR"):
        return Path(os.environ["CUPID_DATA_DIR"]).expanduser().resolve()
    parts = [PLUGIN, *PLUGIN.parents]
    for i, p in enumerate(parts):
        if p.name == "cache" and i >= 3:
            plugin_id = re.sub(r"[^A-Za-z0-9_-]", "-", f"{parts[i - 2].name}@{parts[i - 1].name}")
            return p.parent / "data" / plugin_id
    return claude_home() / "plugins" / "data" / "js"


def data_dir() -> Path:
    moved = (read_json(base_data_dir() / "settings.json", {}) or {}).get("home")
    return Path(moved).expanduser().resolve() if moved else base_data_dir()


def project_root() -> Path:
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        return Path(os.environ["CLAUDE_PROJECT_DIR"]).resolve()
    here = Path.cwd().resolve()
    return next((p for p in [here, *here.parents] if (p / ".cupid").is_dir()), here)


def cupid_dir(root: Path) -> Path:
    folder = root / ".cupid"
    if not (folder / ".gitignore").exists():
        write_text(folder / ".gitignore", "*\n")
    return folder


def project_key(root: Path) -> str:
    return sha(os.path.normcase(root.resolve()))[:16]  # Windows: E:\\ and e:\\ are one place


# ------------------------------------------------------------------ settings

MODELS = {"brain": "opus:high", "work": "haiku:medium", "test": "haiku:medium"}  # only when the user set nothing
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def settings(root: Path) -> dict:
    """Project settings win over global ones, key by key and role by role."""
    merged: dict = {"models": {}}
    for f in (base_data_dir() / "settings.json", root / ".cupid" / "settings.json"):
        for key, value in (read_json(f, {}) or {}).items():
            if key == "models" and isinstance(value, dict):
                merged["models"].update({r: v for r, v in value.items() if v != "auto"})
            else:
                merged[key] = value
    return merged


def model_for(root: Path, role: str) -> tuple[str, str]:
    """(model, effort or ''). What the user set is used as it is, never replaced."""
    model, _, effort = str(settings(root)["models"].get(role) or MODELS[role]).partition(":")
    if not re.fullmatch(r"haiku|sonnet|opus|fable|claude-[a-z0-9.\[\]-]+", model):
        raise Stop(f"The model set for {role}, \"{model}\", isn't one I know. Use haiku, sonnet, opus or a full claude-... name.")
    if effort and effort not in EFFORTS:
        raise Stop(f"The effort set for {role}, \"{effort}\", isn't one of {', '.join(EFFORTS)}.")
    return model, effort


def cap(root: Path) -> float:
    return float(settings(root).get("cap_usd") or 1.0)


# List prices in dollars per million tokens, (read, written), the dearer step where a model has two. Only for what a cut-off call
# may have cost and for what one more answer may cost: every other figure is Claude Code's own.
PRICES = [(r"haiku-5-5|^haiku$", (0.5, 2.5)), (r"haiku", (1, 5)), (r"sonnet-5|^sonnet$", (2, 10)), (r"sonnet", (3, 15)), (r"opus-5-[56]|^opus$", (4, 20)),
          (r"opus", (5, 25)), (r"fable-5-2", (8, 40)), (r"", (10, 50))]
FULL = 100_000  # tokens: when Claude Code sums up a role's chat
# What one answer may hold, in tokens, by effort: (the least that's worth starting, what it gets when there's money for it). Thinking
# counts in it: at high effort 16,000 can go on thinking alone, and then nothing at all is kept.
ANSWER = {"low": (8_000, 16_000), "medium": (16_000, 32_000), "high": (32_000, 64_000), "xhigh": (48_000, 128_000), "max": (64_000, 128_000)}


def price(model: str) -> tuple[float, float]:
    return next(p for name, p in PRICES if re.search(name, model))


def one_answer(model: str, longest: int) -> float:
    """The most one answer can cost: a full chat and 30,000 new tokens, all of it written to the cache again, and the longest answer."""
    read, written = price(model)
    return ((FULL + 30_000) * read * 1.25 + longest * written) / 1e6


def longest_answer(role: str, model: str, effort: str, left: float, cut_at: int = 0) -> int:
    """How long one answer may get, in tokens: what the user's effort needs, as long as holding it back takes no more than a third of
    the money that's left. `cut_at`: a length that wasn't enough before. More than 64,000 only makes the same mistake dearer."""
    least, most = ANSWER[effort or "medium"]
    if role == "brain":  # a plan is short
        least = min(least, 16_000)
    most = max(most, min(2 * cut_at, 64_000))
    fits = int((left / 3 - one_answer(model, 0)) * 1e6 / price(model)[1])
    return max(least, min(most, fits))


def held_back(model: str, longest: int, limit: float) -> float:
    """Claude Code looks at its budget after each answer, so the last one goes over. This much is kept back for it."""
    return min(one_answer(model, longest), limit / 3)


# ------------------------------------------------------------------ the run's record

def record_file(root: Path) -> Path:
    return data_dir() / "runs" / f"{project_key(root)}.json"


def load_record(root: Path) -> dict:
    return read_json(record_file(root), {}) or {}


def save_record(root: Path, rec: dict) -> None:
    write_json(record_file(root), rec)


# ------------------------------------------------------------------ git

def git(cwd: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip() if r.returncode == 0 else ""


def git_ok(cwd: Path, *args: str) -> tuple[bool, str]:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode == 0, (r.stderr or r.stdout).strip()


def identity(cwd: Path) -> list[str]:
    """A name for commits only where git has none, for that command only."""
    if git(cwd, "config", "user.email", check=False) and git(cwd, "config", "user.name", check=False):
        return []
    return ["-c", "user.name=Cupid.js", "-c", "user.email=cupid@localhost"]


def head(cwd: Path) -> str:
    return git(cwd, "rev-parse", "--verify", "-q", "HEAD", check=False)


def retry(do) -> None:
    """Windows: a program that was just closed still holds its files for a moment."""
    for n in range(20):
        try:
            return do()
        except OSError:
            if n == 19:
                raise
            time.sleep(0.25)


def remove_tree(path: Path) -> None:
    """Only for folders this program made itself."""
    def writable(fn, p, _exc):  # Windows: git marks its objects read-only
        os.chmod(p, 0o700)
        fn(p)
    if path.exists():
        retry(lambda: path.exists() and shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": writable}))


# ------------------------------------------------------------------ what the user said

def messages_file(root: Path) -> Path:
    return data_dir() / "messages" / f"{project_key(root)}.json"


def remember_message(root: Path, text: str) -> None:
    """Called by the hook with what the user typed or tapped. Only for a project Cupid already works in: the session's own
    folder, and one inside it that Lead made for the app."""
    here = root.resolve()
    rooms = {Path(r["root"]) for f in (data_dir() / "runs").glob("*.json") if (r := read_json(f, {}) or {}).get("root")}
    for place in {here, *(p for p in rooms if here in p.parents)}:
        if text.strip() and (place / ".cupid").is_dir():
            kept = read_json(messages_file(place), []) or []
            write_json(messages_file(place), [*kept, {"at": time.time(), "text": text[:4000]}][-40:])


def said_since(root: Path, asked_at: float) -> list[str]:
    return [m["text"] for m in read_json(messages_file(root), []) or [] if m["at"] > asked_at]


YES = set("yes y yep yeah yup yea ok okay oke okey sure approve approved lgtm confirm confirmed proceed agree agreed exactly absolutely definitely "
          "iya iyaa iyap yoi boleh setuju lanjut lanjutkan gas gass sip siap betul benar bener mantap acc 👍 ✅ 👌".split())
DO_IT = set("go ship merge build start continue execute run ya jalan jalankan fine".split())  # a yes only as an order: "merge it", not "the merge"
NO = set("no nope nah not never stop wait cancel hold except instead unless without dont doesnt didnt isnt wont cant cannot "
         "shouldnt tidak tdk nggak ngga gak ga enggak engga jangan belum batal tunggu kecuali bukan "
         "jgn jgnlah jngn jangn janganlah gk kagak kaga ogah gausah gajadi gakjadi nggakjadi gjd batalin batalkan dibatalin cancelin cancelled canceled hentikan berhenti stopin "
         "tahan tunda tundain ditunda tunggu tungguin sabar abort halt nvm nevermind 👎 ❌ ✋".split())
PLAIN = set("please just js lets let us oh well and it this that them all with me i am for so now then on up to do looks sounds look good great perfect nice cool "
            "ahead bangun both two three four points love happy anyway keep one more time again whole thing everything the a an plan app my your u you is are thanks thank thx "
            "its thats im ill right correct lol haha hehe sir can building want finish spend works work really awesome amazing excellent clean of course pls "
            "aja saja deh dong sih kok kak bang bro man mate gapapa makasih usd dollar dollars $ + % : 🎉 🙏 🚀 😊 😀 🙂 ❤ 🔥 \ufe0f".split())
OTHER = set("back over undo redo restart retry revert change different use show see look think check first add remove rename replace drop leave explain "
            "make fix forget quit pause delete edit skip try move swap turn put should instead also "
            "why what how which when who read again nothing wrong broken bug bad mahal expensive ulang ubah ganti hapus bikin buat perbaiki lupakan kembali lihat pikir kenapa".split())
LATER = set("later tomorrow tonight soon nanti nnti besok bsk lusa ntar entar bentar sebentar".split())


def reads_as(text: str) -> str:
    """'yes', 'no' or 'unclear' for one whole message. Careful on purpose: a wrong yes builds or merges something, a
    wrong 'unclear' costs one short question. "stop at $1" is a limit, not a no; "the hotkey can change later" is a
    remark, "ok later", "go back" and "yes, make it blue" are not a yes."""
    body = re.sub(r"[\"'`“”‘’]", "", text.lower())
    if "?" in body:
        return "no" if re.search(r"\b(wait|dont|do not|not yet|stop|cancel|jangan|jgn|tunggu|batal\w*)\b", body) else "unclear"
    body = re.sub(r"\bstop (at|when|if|after)\b|\bup to\b|(?:\bbut )?\bno (?:changes?|rush|problem)\b|\bdont change anything\b|[^,;.!\n]*\bcan change later\b"
                  "|\\b(?:tell|ping|text|let) me (?:know )?when\\b[^,;.!\n]*|[\U0001F3FB-\U0001F3FF]", " ", body)
    clauses = [re.findall(r"\w+|[^\w\s]", c) for c in re.split(r"[,;.!\n–—()]|\s-+\s|\b(?:and|then|but|tapi|lalu|terus)\b", body)]
    words = [w for c in clauses for w in c]

    def agrees(c: list[str]) -> bool:
        """A yes stands at the start of what's said, and nothing in the same breath asks for something else: "ok build it", not
        "ok show me the plan", "go back" or "I'm sure it's too expensive". A word it doesn't know makes it no yes."""
        c = [w for w in c if w not in ("please", "just", "js", "lets", "oh", "well", "and")]
        if not c or not all(w in YES or w in DO_IT or w in PLAIN or w.isdigit() for w in c) or "again" in c and (c[0] not in YES or any(w in DO_IT for w in c)):
            return False
        if c[0] in ("the", "it", "this", "that", "so") or c[-1] in ("i", "the", "a", "an", "to", "so"):  # "the merge", "ok so"
            return False
        return c[0] in YES or c[0] in DO_IT or c[:2] in (["looks", "good"], ["do", "it"], ["sounds", "good"], ["of", "course"]) or len(c) <= 3 and any(w in YES for w in c)
    if any(w in NO for w in words):  # also next to a yes, and it takes back one they gave before: "ya batalin aja"
        return "no"
    for c in clauses:  # the yes itself is put off: "ok later", or "yes" next to a bare "tomorrow"
        if any(w in LATER for w in c) and (agrees(c) or len(c) < 4):
            return "no"
    if re.search(r"\b(but|tapi)\b", body) and not any(w in LATER for w in clauses[-1]):
        return "unclear"  # "yes but rename it first" asks for something else
    said = next((n for n, c in enumerate(clauses) if agrees(c)), None)
    if said is None or any(w in OTHER for c in clauses if not agrees(c) for w in c):
        return "unclear"  # "yes, start over", "ok. let me think": a yes and something else
    known = YES | DO_IT | PLAIN
    if any(w not in known and not w.isdigit() for c in clauses[said + 1:] for w in c):
        return "unclear"  # "yes, a darker blue": what comes after the yes may change what it's for
    return "yes"


def their_yes(root: Path, asked_at: float) -> str:
    """The user's own yes since the question, or empty: a no after it takes it back. More than one: all of them, the newest first."""
    yes: list[str] = []
    for text in said_since(root, asked_at):
        reading = reads_as(text)
        yes = [] if reading == "no" else [text, *yes] if reading == "yes" else yes
    return "\n".join(yes)


def user_said_yes(root: Path, asked_at: float) -> bool:
    return bool(their_yes(root, asked_at))


def limit_in(text: str) -> tuple[float, bool] | None:
    """The limit in the user's words, "up to $3" or "stop at 3 dollars", and whether it's on top of what's used ("up to $2 more")."""
    found = re.search(r"\b(?:up to|at most|max(?:imum|imal)?|limit|stop (?:at|when|after)|sampai|maks(?:imal)?)\W{0,3}(?:it'?s |to |at )?"
                      r"(?:(?:usd|\$) ?(\d+(?:[.,]\d{1,2})?)|(\d+(?:[.,]\d{1,2})?) ?(?:\$|usd|dollars?|bucks))( more| lagi| extra)?", text, re.I)
    return (float((found[1] or found[2]).replace(",", ".")), bool(found[3])) if found else None
