"""Starting a role: one `claude -p` with its own instructions, tools, model and a form its answer has to fit."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import uuid
from pathlib import Path

import tools
from plan import LIST, TEXT, form, has_code
from store import PLUGIN, WINDOWS, Stop, cap, claude_home, model_for

WORK_ANSWER = form({"status": {"enum": ["done", "blocked", "check_wrong"]}, "what": TEXT, "why": TEXT, "check": TEXT},
                   ("why", "check"))
CHECKS_ANSWER = form({"status": {"enum": ["written", "gap"]}, "gaps": LIST, "changed": LIST, "why": TEXT}, ("why", "changed"))
LOOK = {"type": "array", "items": form({"number": {"type": "integer"}, "ok": {"enum": ["yes", "no", "can't tell"]}, "what": TEXT})}
REVIEW_ANSWER = form({
    "faults": {"type": "array", "items": form({
        "at": TEXT, "what": TEXT, "how_to_see_it": TEXT, "seen": {"type": "boolean"}})},
    "extra_code": {"type": "array", "items": form({"at": TEXT, "kind": {"enum": ["unused", "copied", "unasked"]}, "what": TEXT})},
    "look": LOOK, "not_tested": LIST, "read": LIST})

# The second look is about the repair. A review that starts over each round never ends: there's always one more thing.
REPAIR_ANSWER = form({
    "still_there": {"type": "array", "items": form({"number": {"type": "integer"}, "how_to_see_it": TEXT})},
    "broken_by_the_repair": {"type": "array", "items": form({"at": TEXT, "what": TEXT, "how_to_see_it": TEXT, "worked_before": {"type": "boolean"}})},
    "look": LOOK, "also_noticed": LIST, "read": LIST})

INSTRUCTIONS = {f.stem: f.read_bytes() for f in (PLUGIN / "roles").glob("*.md")}  # read once: an update mid-run changes nothing
LONGEST = 30 * 60  # seconds one role may take


def claude_binary() -> str:
    own = os.environ.get("CUPID_CLAUDE") or os.environ.get("CLAUDE_CODE_EXECPATH")
    path = own if own and Path(own).is_file() else shutil.which("claude")
    if not path:
        raise Stop("I can't find the `claude` command on this computer, and Work and Test are started with it.")
    return path


def environment() -> dict:
    """The user's own, minus an API key when they're signed in with their plan: `claude -p` would bill the key."""
    env = {**os.environ, "CUPID_NESTED": "1", "CLAUDE_CODE_PROMPT_CACHE_TTL": "5m"}
    if (claude_home() / ".credentials.json").is_file():
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def kill_tree(p: subprocess.Popen) -> None:
    if p.poll() is None:
        if WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def wait_for(p: subprocess.Popen, seconds: float, tick) -> bool:
    """True when it ended by itself in time. `tick` runs twice a second and may raise Stop (the user said stop)."""
    end = time.monotonic() + seconds
    try:
        while p.poll() is None:
            if time.monotonic() > end:
                kill_tree(p)
                return False
            tick()
            time.sleep(0.2)
    except BaseException:
        kill_tree(p)
        raise
    return True


class Team:
    """The roles of one run. Knows what they've cost so far; the cap holds over every call of the run together."""

    def __init__(self, root: Path, folder: Path, rec: dict, limit: float, tick, say):
        self.root, self.folder, self.rec, self.limit, self.tick, self.say = root, folder, rec, limit, tick, say

    def ask(self, role: str, instructions: str, prompt: str, cwd: Path, answer: dict, tool_names: str, writes: bool = False,
            commands: bool = False, session: str = "") -> tuple[dict, str]:
        """One turn of a role. Returns its answer and the session, which a retry can go on with."""
        left = self.limit - self.rec.get("spent", 0)
        if left < 0.01:
            raise self.out_of_money()
        model, effort = model_for(self.root, role)
        servers = self.folder / "servers.json"
        servers.write_text(json.dumps(tools.servers(self.root, has_code(self.root))), encoding="utf-8")
        told = self.folder / f"{instructions}.md"
        told.write_bytes(INSTRUCTIONS[instructions])
        fresh = "" if session else str(uuid.uuid4())
        args = [claude_binary(), "-p", "--model", model, *(["--effort", effort] if effort else []),
                "--append-system-prompt-file", str(told), "--output-format", "json",
                "--json-schema", json.dumps(answer), "--tools", tool_names, "--setting-sources", "project",
                "--no-chrome", "--strict-mcp-config", "--mcp-config", str(servers), "--disable-slash-commands",
                *([] if role == "work" else ["--add-dir", str(self.root)]), "--max-budget-usd", f"{left:.2f}",
                *(["--resume", session] if session else ["--session-id", fresh])]
        allow = ["Read", "Glob", "Grep", "mcp__codanna", "mcp__context-mode"] + (["Edit(./**)"] if writes else [])
        # auto: Claude Code itself screens each command. dontAsk: whatever isn't listed is refused, so no command runs.
        args += ["--permission-mode", "auto" if commands else "dontAsk", "--allowedTools", ",".join(allow)]
        out = self.folder / "calls" / f"{len(list((self.folder / 'calls').glob('*.json'))) + 1:02d}-{instructions}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        for go in (1, 2):
            with open(out, "wb") as f, open(out.with_suffix(".err"), "wb") as err:
                p = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=f, stderr=err, env=environment(),
                                     start_new_session=not WINDOWS)
                try:
                    p.stdin.write(prompt.encode("utf-8"))
                    p.stdin.close()
                except OSError:
                    pass  # it ended before reading: its own message says why
                in_time = wait_for(p, LONGEST, self.tick)
            try:
                got = json.loads(out.read_text(encoding="utf-8", errors="replace"))
            except ValueError:
                got = {}
            self._count(got, session or fresh)
            if isinstance(got.get("structured_output"), dict) and not got.get("is_error"):
                refused = [str(d.get("tool_input", {}).get("command") or d.get("tool_name"))[:120]
                           for d in got.get("permission_denials") or []]
                if refused:
                    self.say(f"{role}: Claude Code refused {len(refused)} command(s), like: {refused[0]}")
                return got["structured_output"], got.get("session_id") or session or fresh
            why = "it took more than 30 minutes" if not in_time else str(
                got.get("subtype") if got.get("subtype") not in (None, "success") else got.get("result")
                or out.with_suffix(".err").read_text(errors="replace")[-400:] or "no answer")
            if "budget" in why:
                raise self.out_of_money()
            if go == 1 and not session:
                args[args.index("--session-id") + 1] = fresh = str(uuid.uuid4())
        raise Stop(f"{role.capitalize()} couldn't be started or gave no usable answer, twice: {why}", kind="role")

    def out_of_money(self) -> Stop:
        return Stop(f"The roles have used the ${self.limit:.2f} you agreed to. What's built so far is kept.",
                    f"Shall I go on with up to ${cap(self.root):.2f} more?", "money")

    def _count(self, got: dict, session: str) -> None:
        """A resumed session reports its cost from the start, so count only what's new."""
        total, before = float(got.get("total_cost_usd") or 0), self.rec.setdefault("sessions", {}).get(session, 0)
        self.rec["spent"] = round(self.rec.get("spent", 0) + max(total - before, 0), 6)
        self.rec["sessions"][got.get("session_id") or session] = max(total, before)
        self.rec["calls"] = self.rec.get("calls", 0) + 1
