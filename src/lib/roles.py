"""Starting a role: one `claude -p` with its own instructions, tools, model and a form its answer has to fit."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

import screen
import tools
from plan import LIST, TEXT, form, has_code
from store import FULL, PLUGIN, WINDOWS, Stop, cap, claude_home, held_back, longest_answer, model_for, one_answer, price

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
TOO_LONG = ("\n\nEarlier answers here got longer than {longest:,} tokens and were cut off. Thinking counts in that, and what's cut off is lost. What was "
            "written to files before is still there: look, and go on from it. Think briefly, write one short part (up to 150 lines) "
            "of a file right away, then add the next with Edit, one part per answer.")


class CutShort(Exception):
    """An answer hit the limit on its length."""


def claude_binary() -> str:
    own = os.environ.get("CUPID_CLAUDE") or os.environ.get("CLAUDE_CODE_EXECPATH")
    path = own if own and Path(own).is_file() else shutil.which("claude")
    if not path:
        raise Stop("I can't find the `claude` command on this computer, and Work and Test are started with it.")
    return path


def environment(longest: int) -> dict:
    """The user's own, minus an API key when they're signed in with their plan: `claude -p` would bill the key."""
    env = {**os.environ, "CUPID_NESTED": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_PROMPT_CACHE_TTL": "5m",
           "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(longest), "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(FULL)}  # so one answer can't cost any amount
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
    """The roles of one run. Knows what they've cost so far; the cap holds over every call of the run together.
    CUPID_MOST_USD: a hard total for everything ever done in this project, which no yes raises."""

    def __init__(self, root: Path, folder: Path, rec: dict, limit: float, tick, say, save=lambda: None):
        self.root, self.folder, self.rec, self.limit, self.tick, self.say, self.save = root, folder, rec, limit, tick, say, save
        self.hard = float(os.environ.get("CUPID_MOST_USD") or "inf")

    def budget(self, role: str, model: str, effort: str) -> tuple[float, int]:
        """What the next call may use: what's left, minus what its last answer can go over. And how long its answers may get."""
        self._settle()
        left = min(self.limit - self.rec.get("spent", 0), self.hard - self.rec.get("ever", 0))
        longest = longest_answer(role, model, effort, left, self.rec.get("cut_at", {}).get(role, 0))
        budget = left - held_back(model, longest, min(self.limit, self.hard))
        if budget < 0.01:
            raise self.out_of_money()
        return budget, longest

    def ask(self, role: str, instructions: str, prompt: str, cwd: Path, answer: dict, tool_names: str, writes: bool = False,
            commands: bool = False, session: str = "") -> tuple[dict, str]:
        """One turn of a role. Returns its answer and the session, which a retry can go on with."""
        model, effort = model_for(self.root, role)
        self.budget(role, model, effort)
        servers = self.folder / "servers.json"
        servers.write_text(json.dumps(tools.servers(self.root, has_code(self.root))), encoding="utf-8")
        told = self.folder / f"{instructions}.md"
        told.write_bytes(INSTRUCTIONS[instructions])
        fresh = "" if session else str(uuid.uuid4())
        args = [claude_binary(), "-p", "--model", model, *(["--effort", effort] if effort else []),
                "--append-system-prompt-file", str(told), "--output-format", "json",
                "--json-schema", json.dumps(answer), "--tools", tool_names, "--setting-sources", "project",
                "--no-chrome", "--strict-mcp-config", "--mcp-config", str(servers), "--disable-slash-commands",
                *([] if role == "work" else ["--add-dir", str(self.root)]), "--max-budget-usd", "0",
                *(["--resume", session] if session else ["--session-id", fresh])]
        allow = ["Read", "Glob", "Grep", "mcp__codanna", "mcp__context-mode"] + (["Edit(./**)"] if writes else [])
        # auto: Claude Code itself screens each command. dontAsk: whatever isn't listed is refused, so no command runs.
        args += ["--permission-mode", "auto" if commands else "dontAsk", "--allowedTools", ",".join(allow)]
        out = self.folder / "calls" / f"{len(list((self.folder / 'calls').glob('*.json'))) + 1:02d}-{instructions}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        told = self.rec.get("cut_at", {}).get(role, 0)  # in an earlier call: said at once, so the same call isn't made again
        for go in (1, 2):
            budget, longest = self.budget(role, model, effort)
            args[args.index("--max-budget-usd") + 1] = f"{budget:.3f}"
            self.rec["open"] = {"session": session or fresh, "model": model, "since": time.time(), "most": budget + one_answer(model, longest),
                                "longest": longest}
            self.save()  # if everything is killed now, the next command still counts this call
            since = self.rec["open"]["since"]
            fence = screen.Fence()
            with open(out, "wb") as f, open(out.with_suffix(".err"), "wb") as err:
                p = subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=f, stderr=err, env=environment(longest),
                                     start_new_session=not WINDOWS)
                fence.around(p)
                try:
                    p.stdin.write((prompt + (TOO_LONG.format(longest=told) if told else "")).encode("utf-8"))
                    p.stdin.close()
                except OSError:
                    pass  # it ended before reading: its own message says why
                try:
                    in_time = wait_for(p, LONGEST, self._watch(session or fresh))
                except CutShort:  # Claude Code would go on asking for the same answer, four times or until the money's gone
                    in_time = True
                except BaseException:
                    self._settle()
                    raise
                finally:
                    fence.clear()  # a server Work started to look at its app would answer the checks
            try:
                got = json.loads(out.read_text(encoding="utf-8", errors="replace"))
            except ValueError:
                got = {}
            self._count(got, session or fresh) if "total_cost_usd" in got else self._settle()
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
            cut = longest if "output token maximum" in why or self._cut_short(session or fresh, since) else 0
            if cut:
                self.rec.setdefault("cut_at", {})[role] = told = cut
                why = f"its answers got longer than {cut:,} tokens and were cut off. Thinking counts in that"
                self.say(f"{role}: an answer got too long and was cut off; once more, in smaller parts") if go == 1 else None
            if go == 1 and not session and cut and self._chat(fresh):  # what it read and wrote before the cut is still in its chat
                session = fresh
                at = args.index("--session-id")
                args[at:at + 2] = ["--resume", session]
            elif go == 1 and not session:
                args[args.index("--session-id") + 1] = fresh = str(uuid.uuid4())
        raise Stop(f"{role.capitalize()} couldn't be started or gave no usable answer, twice: {why}", "Shall I try once more?" if cut else "", kind="role")

    def _chat(self, session: str) -> Path | None:
        return next((claude_home() / "projects").glob(f"*/{session}.jsonl"), None)

    def _cut_short(self, session: str, since: float) -> bool:
        """Whether the last answer in this chat hit the limit on its length."""
        chat = self._chat(session)
        said = _answers(chat, since) if chat else []
        return bool(said) and said[-1].get("stop_reason") == "max_tokens"

    def _watch(self, session: str):
        since, looked = self.rec["open"]["since"], time.monotonic()

        def tick() -> None:
            nonlocal looked
            self.tick()
            if time.monotonic() - looked > 3:
                looked = time.monotonic()
                if self._cut_short(session, since):
                    self.rec["open"]["just_begun"] = True
                    raise CutShort
        return tick

    def out_of_money(self) -> Stop:
        if self.hard - self.rec.get("ever", 0) <= self.limit - self.rec.get("spent", 0):
            return Stop(f"${self.rec.get('ever', 0):.2f} of the ${self.hard:.2f} set as the most for this project is used, and another call could "
                        "pass it. That limit is fixed: no more work here. What's built so far is kept.", kind="money")
        return Stop(f"${self.rec.get('spent', 0):.2f} of the ${self.limit:.2f} you agreed to is used, and another call could pass it. "
                    "What's built so far is kept.",
                    f"Shall I go on with up to ${cap(self.root):.2f} more?", "money")

    def _count(self, got: dict, session: str) -> None:
        """A resumed session reports its cost from the start, so count only what's new. (Older versions report only their own part.)"""
        total, before = float(got.get("total_cost_usd") or 0), self.rec.setdefault("sessions", {}).get(session, 0)
        self._add(total - before if total >= before else total)
        self.rec["sessions"][got.get("session_id") or session] = total if total >= before else before + total

    def _add(self, dollars: float) -> None:
        for key in ("spent", "ever"):
            self.rec[key] = round(self.rec.get(key, 0) + dollars, 6)
        self.rec["calls"] = self.rec.get("calls", 0) + 1
        self.rec["open"] = None
        self.save()

    def _settle(self) -> None:
        """A call that was cut off never said what it cost. Count what its chat shows, and one answer that isn't in there yet."""
        cut = self.rec.get("open")
        if not cut:
            return
        seen, longest = self._chat(cut["session"]), cut.get("longest", 16_000)
        if seen:
            used, asked = _used(seen, cut["since"], cut["model"])
            read, written = price(cut["model"])
            # one we ended a moment after it began: all of its chat read once more, and a few seconds of writing
            last = (asked * read * 1.25 + 2_000 * written) / 1e6 if cut.get("just_begun") else one_answer(cut["model"], longest)
            cost = min(used + last, cut["most"])
        else:  # it never got as far as a chat, or it ran and we can't see it
            cost = 0 if time.time() - cut["since"] < 5 else cut["most"]
        self._add(cost)  # not in "sessions": when this chat goes on, Claude Code's total leaves the cut-off part out (measured, 2.1.358)


def _answers(chat: Path, since: float) -> list[dict]:
    """The model's messages in this chat since then."""
    found = []
    for line in chat.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
            if (row["type"] == "assistant" and not row.get("isApiErrorMessage") and row["message"]["id"]
                    and datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp() >= since - 1):
                found.append(row["message"])
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return found


def _used(chat: Path, since: float, model: str) -> tuple[float, int]:
    """What the answers in this chat cost since then, at list price, and how much the last one was asked to read."""
    answers, asked = {}, 0
    for message in _answers(chat, since):
        use, wrote = message.get("usage") or {}, answers.get(message["id"], (0, 0))[1] + len(json.dumps(message.get("content"))) / 3
        read, written = price(message.get("model") or model)
        new, kept, again = (use.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        asked = new + kept + again
        answers[message["id"]] = ((new + 1.25 * kept + 0.1 * again) * read / 1e6, wrote, max(wrote, use.get("output_tokens") or 0) * written / 1e6)
    return sum(a[0] + a[2] for a in answers.values()), asked
