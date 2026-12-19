# Cupid.js spec v0.2

Status: all 12 design decisions settled on Dec 19, 2026 (section 11). Token, caching and reading rules are in section 9.

Your Dec 19 spec, rebuilt to keep its intent and close the holes CouncilFlow fell into.

**Tags used below**
- **[YOURS]** your rule, kept as you wrote it
- **[CHANGED]** your rule, reshaped (the "what changed" table in section 10 says why)
- **[NEW]** something your spec didn't cover
- **(verified)** checked on Dec 19, 2026 against the Claude Code docs
- **(inference)** my reading, needs a Stage 0 test on your machine

---

## 0. What Cupid.js is

A Claude Code plugin ("js" means "just") with four roles, two abilities and five modes. It has the same purpose as CouncilFlow, built from scratch: you talk to one Lead, a Brain thinks with you, a Work role builds production-grade code, and a Test role proves or rejects it. The difference from CouncilFlow is that "verified" has to mean the code is right, not that the records agree with each other.

---

## 1. Invariants (the few rules nothing may loosen)

These are the only hard rules. /js:evo may propose changing one, but the proposal is flagged red and needs your explicit yes.

| # | Rule | Source |
|---|---|---|
| I1 | Only Lead talks to you. | [YOURS]. Also enforced by Claude Code itself: subagents don't get the ask-the-user tool (verified) |
| I2 | Nobody grades their own work. Work never says pass. Test never fixes code. | [YOURS] for Work, [NEW] for Test |
| I3 | PASS needs evidence: a verdict file tied to the exact code state (git tree hash), with commands anyone can re-run and their exit codes. | [NEW]. CouncilFlow reported "verified" after a fix was reverted, with a `python -c pass` check, and with empty evidence |
| I4 | Proof is written before the work. Acceptance checks are locked (hashed) before Work starts. Work's own tests never count toward PASS. | [NEW]. In CouncilFlow a Worker-written empty test passed every check |
| I5 | Lead never edits project code during a run. | [NEW]. CouncilFlow's Lead could edit code itself, which bypassed every gate |
| I6 | Nothing executes outside /js:exec. Nothing is installed or patched without your yes. | [YOURS], tightened |
| I7 | Everything Cupid writes lives in Cupid's own folders. | [YOURS] |
| I8 | No silent dead ends. Every stop ends at Lead with options for you. | [NEW]. CouncilFlow's max-attempts limit just stopped |

---

## 2. Roles

```
                 you
                  │  (only channel)
                ┌─▼──┐
                │LEAD│  main session · Opus · holds the WHY
                └┬─┬─┘
     think rounds│ │exec / read
          ┌──────▼┐ └────────────┐
          │ BRAIN │        ┌─────▼─┐  fail + evidence  ┌──────┐
          │ Opus  │──spec─▶│ TEST  │◀────────────────▶│ WORK │
          └───┬───┘  check │Sonnet │   facts report    │Sonnet│
              │            └───┬───┘                   └──────┘
            dig                │dig
         (Haiku swarm)    (Haiku swarm)
```

| Role | Job | Default model | Holds in context | Writes | Never |
|---|---|---|---|---|---|
| **Lead** | Gateway, supervisor, accountable owner | Opus (long-lived, you said weaker models rot) | Your words verbatim, the why, run state, verdict summaries | `.cupid/` notes and summaries only | Edits code, reads full logs, says "done" without a valid verdict |
| **Brain** | Explore, enhance your prompt, plan, spec, task list | Opus, high effort | The idea, the codebase map, the think log | Think log, spec, tasks, required skills, touch list | Writes code |
| **Work** | Build it, production grade | Sonnet; Opus per task when Brain marks it high risk | Spec, task ledger, the code it touches | Code inside the touch list | Asks questions, grades itself, edits locked checks |
| **Test** | Check Brain's spec, lock the checks, judge Work | Sonnet; Opus for deep `/js:read` | Spec, locked checks, diff, command output | Verdicts, read reports | Edits code, passes anything without evidence |

### Lead [CHANGED]
- **Lead is the main conversation, not a subagent** (verified: plugin agents are subagents, the conversation you type in is the main session). That fits "only one talks to you" for free.
- **Accountable, made concrete:** Lead's summary to you must quote the verdict. If the verdict is missing or older than the code, Lead says "not verified", never "done". When a run fails, Lead writes a short incident note: what broke, at which stage, what changes next time. Those notes feed /js:evo.
- **Small context by design:** Lead keeps the brief (your words verbatim plus why), the current step and the one-line verdict per task. Everything else is in files Lead can point to. A fresh Lead can resume from `.cupid/runs/<run>/state.md`.

### Brain [YOURS + NEW]
- Smartest role in the room [YOURS]. Brainstorms like we do now, enhances your words imaginatively while keeping your vision, and says what could and couldn't work [YOURS].
- **One Brain per think session, kept across rounds** [NEW]: Lead continues the same Brain with SendMessage instead of starting a new one each round (verified: subagents can be resumed with full history). CouncilFlow started its Planner fresh every round and lost the thread.
- Outputs: `think.md` log, `spec.md`, `tasks.md`, acceptance criteria (plain words), required skills, and a **touch list** of files or folders Work may change [NEW].
- Every spec opens with `Requires /js:exec` [YOURS, clarified in 4.1].

### Work [YOURS + CHANGED]
- Production-grade code, no questions, no self-grading [YOURS].
- **Same session across the run** [YOURS]: Lead and Test keep talking to the same Work instance with SendMessage. A new run starts a fresh Work.
- **Auto compact at 300K** [YOURS]: set with `autoCompactWindow: 300000` in Work's agent file (verified field, needs Claude Code v2.1.296+). The model Work runs on needs a context window bigger than 300K, otherwise it compacts at its own limit first (inference).
- **Compaction guard** [NEW]: compaction is the model summarising itself, and caveats get lost. So every task message tells Work to re-read `spec.md` and `ledger.md` first. Consistency comes from the files, the session is a bonus.
- **"No questions" means a BLOCKED report** [NEW]: when Work can't go on (spec unclear, needs a file outside the touch list, missing tool), it stops and returns `BLOCKED` with what, why and two options. Lead decides or asks you.
- **"No self-grade" means a facts report** [NEW]: files changed, commands run with exit codes and the last lines of output, and anything it did not do. No "done", "works", "high quality".

### Test [YOURS + NEW]
- Tests Brain and Work against each other [YOURS], in two passes:
  1. **Spec check** (before Work starts) [NEW]: is every acceptance criterion checkable? Contradictions? Missing edge cases? A bad spec goes back to Brain, cheaply, before Work burns tokens.
  2. **Lock** [NEW]: Test turns each criterion into an executable check and hashes it. Brain wrote the criteria, Test wrote the checks, Work wrote neither.
  3. **Verdict** (after Work): runs the locked checks against Work's exact tree, reviews the diff against the spec and the touch list, lists what Work missed and what's left [YOURS].
- FAIL goes back to the same Work session with the failing evidence [YOURS]. PASS goes to Lead, who explains it to you [YOURS].

---

## 3. Abilities

### dig: Haiku swarm [YOURS + NEW]
- The role that needs it (Test in /js:read, Brain when researching) launches 3 to 6 Haiku diggers, each on a narrow slice (a folder, a question).
- Nesting works: subagents can launch their own subagents up to 3 layers deep by default (verified). Cloud sessions have shown this set to 1, so **fallback** [NEW]: if Test can't launch diggers, Lead launches them and passes the findings to Test.
- **Every digger finding needs `file:line` and a quote.** The root (Sonnet or Opus) confirms each one before it counts. Anything unconfirmed is labeled `unconfirmed (haiku only)` [NEW]. Haikus are fast readers, not judges.
- Output cap per digger (about 40 lines), so the swarm doesn't flood the root's context.

### ficent: efficiency and tidiness [CHANGED]
Your version was a goal ("make everything efficient, clean, tidy"). Here it becomes a checklist skill that every agent preloads (agent files can preload skills, verified) plus a cheap end-of-run script:
- Folder rules from section 8. A hook blocks writes of logs or reports outside Cupid's folders.
- Output budgets: reports stay short, raw logs are written to files and never pasted into Lead's context.
- **Never delete, move to trash** with a one-line note why. CouncilFlow's 3.0 debate settled on "no auto-deletion of records"; this keeps that.
- Each run ends with `cupid tidy`: flags stray files, duplicates and empty folders, and lists what it moved.

---

## 4. Modes

```
/js:think ──▶ spec (frozen, hashed) ──▶ /js:exec ──▶ PASS ──▶ Lead tells you
     ▲              "Requires /js:exec"      │  │
     │                                      │  └─FAIL──▶ Work retries (same session)
     └──── SPEC_GAP / reopen ◀──────────────┘           └─3 fails──▶ Lead asks you
/js:read ──▶ report.md (findings + patch instructions) ──▶ can become a spec for /js:exec
/js:install ──▶ skill adapted into Cupid's skill store
/js:evo (your build only) ──▶ proposals ──▶ your GO / NO ──▶ patched via /js:exec
```

### 4.1 /js:think: plan [YOURS + CHANGED]
- Lead talks with you, Brain explores in the background: paths, other angles, what could break [YOURS]. Lead keeps it moving [YOURS].
- Brain logs everything in `think.md` inside the run folder [YOURS: logs only in Cupid's folder].
- **"The plan requires /js:exec", clarified** [CHANGED]: Brain may brainstorm freely in /js:think. A *spec* is only ever made as input for /js:exec, and it says so on its first line. If you later ask Lead to just do it some other way, Lead stops and asks first. If you're only thinking out loud, no spec is made, only the log. (This matches what you asked for in CouncilFlow on Dec 16.)
- Ends with one question: **Save for later, or execute now?** Both freeze the spec with a hash. "Execute now" is your yes to run it.
- A saved spec can be reopened in /js:think later.

### 4.2 /js:exec: execute [YOURS + NEW]
Steps, in order:
1. **Preflight** [NEW]: spec hash matches, git is clean, required skills are installed, needed tools exist. One combined check (CouncilFlow had two health commands that disagreed). Missing skills: Lead asks you once, here, before any work, then runs the /js:install flow. **No downloads mid-run** [CHANGED].
2. **Staleness check** [NEW]: if the code changed since the spec was written, Brain re-checks the spec first.
3. **Spec check and lock** (Test).
4. **Work loop**: tasks one by one in the same Work session, each in its own commit, inside a git worktree (decision D4).
5. **Verdict** per task (Test). FAIL goes back to Work with evidence. Retry budget 3 per task (D5). Then Lead asks you with options. Never a silent stop.
6. **Summary** (Lead): what was built, the verdict quoted, what wasn't done, what it cost.
7. **Evo record** (your build).

Lead's only job here is holding why the run exists [YOURS]. That's the separation that stops context rot.

### 4.3 /js:read: verify [YOURS + NEW]
- Test as a dedicated engineer [YOURS], run as a **fresh Test**, never the one from the exec run, so its context and its loyalty are clean [NEW].
- Reads the spec, the files and the tests; finds bugs and flaws; rates each from major to minor; lists what was left out of the spec and what could've been done better [YOURS].
- Uses dig for big codebases, with Sonnet or Opus as the root [YOURS].
- Output: `.cupid/reads/<NNN>/report.md` with fixes and detailed patch instructions [YOURS], written in the same format as a spec so you can feed it straight into /js:exec [NEW].
- **Who checks the checker** [NEW]: every finding needs evidence you can re-check (`file:line`, quote, or a command that shows the bug). Read never edits code. When the patches go through /js:exec, the exec Test proves each fix there.

### 4.4 /js:install: skill installer [YOURS + NEW]
"Make it adapt to us, not the other way around" [YOURS] becomes an **adapter layer**, so the original skill is never edited and can still be updated:
1. **Quarantine**: fetch into the skill store's `_incoming/`.
2. **Inspect** [NEW]: show you what it contains, especially any scripts, shell commands or network calls. A skill is code that runs with your permissions.
3. **Classify**: its domain (web design, backend, testing, docs...) and which roles may use it.
4. **Conflict check** [YOURS]: different domains never conflict, they're picked by task (your web-design vs coding example). Only real clashes, two skills with opposite rules for the same domain, get a question: which one wins, or split them by scope ("A for React, B for Python").
5. **Adapter**: a small `adapter.md` beside it that binds it to roles and tasks and overrides anything that fights Cupid's rules. Examples: strip "ask the user" (Work never asks), strip "declare done" (Test grades), redirect its output paths into Cupid's folders.
6. **Register** in `registry.json` with a hash, so an update shows what changed.

### 4.5 /js:evo: self-improvement, your build only [YOURS + CHANGED]
- **Record every run** [YOURS, made cheap]: a hook writes a run record without any model call: verdicts, retries, BLOCKED reports, tokens per role where available, your corrections, the incident note.
- **Analyse** (cadence is decision D6): finds what worked, what didn't, what repeats.
- **Propose, never apply** [YOURS]: each proposal in `evo/proposals/<NNN>.md` holds the problem, the evidence (run ids), the patch as a diff to Cupid.js itself, the risk, and whether it touches an invariant (red flag).
- **You say GO or NO per proposal** [YOURS]. GO runs the patch through /js:exec on a branch of the Cupid.js repo, so Test verifies Cupid's own changes too [NEW].
- **Evo may never loosen a guardrail or lower the bar** because something keeps failing; it has to find another allowed way. (Your own CouncilFlow rule from Dec 16.)

---

## 5. Handoffs

| From → to | File | Must contain | Gate |
|---|---|---|---|
| you → Lead | `brief.md` | Your words verbatim, the why, limits you set | none |
| Lead ↔ Brain | `think.md` | Ideas, paths, rejected options and why | none |
| Brain → Test | `spec.md`, `tasks.md` | `Requires /js:exec`, criteria, touch list, required skills, risk per task | Spec check |
| Test → Work | `accept/` + `accept.lock` | Executable checks and their hashes | Locked before Work starts |
| Work → Test | `work/<task>-<try>.md` | Commit, files changed, commands + exit codes, what it didn't do | Facts only, no claims |
| Test → Work | `verdict/<task>-<try>.json` | FAIL evidence | Same Work session |
| Test → Lead | `verdict/<task>-<try>.json` | PASS evidence bound to the tree hash | `cupid verdict check` |
| Lead → you | `summary.md` | Quoted verdict, what's left, cost | Verdict valid and current |

---

## 6. PASS, FAIL and what counts as proof

**Verdict values:** `PASS`, `FAIL` (Work missed something), `SPEC_GAP` (Brain's spec was wrong or silent, goes back to Brain), `BLOCKED` (environment or a missing decision, goes to Lead).

```json
{
  "task": "T3",
  "try": 2,
  "verdict": "PASS",
  "tree_hash": "<git tree hash of Work's commit>",
  "accept_lock": "<hash of accept.lock>",
  "criteria": [
    { "id": "C1", "result": "met", "check": "npm test -- auth.spec.ts", "exit": 0, "output_tail_hash": "..." },
    { "id": "C2", "result": "not_checkable", "why": "needs a live payment key" }
  ],
  "diff_inside_touch_list": true,
  "missed": [],
  "left_to_do": []
}
```

**Counts as proof**
- A locked check, run by Test, against the exact tree hash, with its exit code.
- A diff review that cites `file:line` for each claim.

**Never counts as proof**
- Work's report, or any test Work wrote.
- "Looks fine", or any claim without a command or a quote.
- A command that doesn't exercise the change (`python -c pass`, `echo ok`, an empty test).
- A check run against a different tree, or a verdict older than the last code change.

**Staleness:** when Lead writes the summary, `cupid verdict check` recomputes the tree hash. If it changed, the summary says "not verified" and why.

---

## 7. Enforcement: what's code, not just text [NEW]

CouncilFlow's reviews kept finding rules that existed only as prose. Here the hard rules are hooks or scripts. Kept deliberately small: five hooks and five helpers, nothing more (CouncilFlow spent 19 of 56 commits on review and gate machinery).

| Hook | Blocks or does | Rule |
|---|---|---|
| PreToolUse, main session, while a run is active | Edit or Write outside `.cupid/` | I5 |
| PreToolUse, Work | Edits to locked checks or outside the touch list | I4, scope |
| PreToolUse, any role | Logs or reports written outside Cupid's folders | I7 |
| SubagentStop, Test | Validates the verdict file's shape and hash, tells Lead if invalid | I3 |
| Stop / SessionEnd (your build) | Writes the evo run record | evo |

Hooks can block a tool call (exit code 2), and a subagent's tool calls carry an `agent_id` (verified). That the main session's calls carry none is my inference from the docs, to test in Stage 0.

Helpers (on PATH through the plugin's `src/bin/`, verified): `cupid lock`, `cupid verdict check`, `cupid state`, `cupid tidy`, `cupid local`.

---

## 8. Folder layout [YOURS + CHANGED]

Three Claude Code facts (all verified) change your layout:
1. **A plugin's `bin/` goes on the Bash PATH**, and claude.ai and Cowork refuse to install a plugin with a top-level `bin/`. Your CouncilFlow 3.0 idea used `bin/` as a recycle bin for junk; at a plugin's root, that junk would become runnable commands.
2. **A `CLAUDE.md` at the plugin root is not loaded**, and the validator warns about it. Instructions for the roles have to live in skills.
3. **The installed plugin folder is replaced on every update.** Anything written there (logs, installed skills) would vanish. Claude Code gives each plugin a data folder that survives updates: `~/.claude/plugins/data/<id>/`.

The fix: the repo root stays as clean as you wanted, and the plugin itself lives in `src/`.

**The repo you build in**
```
cupid.js/
├── src/                     ← the plugin itself (what gets installed)
│   ├── .claude-plugin/plugin.json      name "js", displayName "Cupid.js"
│   ├── skills/  think/ exec/ read/ install/ evo/* lead/ dig/ ficent/
│   ├── agents/  brain.md work.md test.md digger.md
│   ├── hooks/hooks.json
│   ├── server/  FastAPI service for the local model (tiny jobs only)
│   └── bin/     cupid  (lock, verdict check, state, tidy, local)
├── bin/                     ← your recycle bin: junk and failed files to review, never on PATH
├── tools/                   ← dev scripts: release build (strips evo), self-tests, validate
├── README.md
├── CLAUDE.md                ← for working ON Cupid.js, not loaded by the plugin
└── AGENTS.md
   (* evo/ exists only in your private build; one hidden .claude-plugin/marketplace.json
      at the root lets you install from the repo)
```

**Inside each project you use it on** (decision D2)
```
your-project/.cupid/          gitignored by default (Codanna's .codanna/ index sits beside it, also gitignored)
├── state.md                  Lead's ledger: the why, current run, current step
├── runs/007-login-fix/       brief, think, spec, tasks, accept/, work/, verdict/, summary
└── reads/003/report.md
```

**Cupid's own data folder** (survives updates)
```
~/.claude/plugins/data/js/
├── skills/   _incoming/  <skill>/ (original + adapter.md)  registry.json
├── evo/      runs/  proposals/        (your build)
├── cache/    hash-keyed Codanna answers, summaries, Headroom stats
└── trash/    what ficent moved, with notes
```
Note: Claude Code deletes this data folder when the plugin is uninstalled, unless you uninstall with `--keep-data` (verified). Skills stored here are read by Cupid when a task calls for them, rather than registered as native Claude Code skills (inference; Stage 0 confirms it behaves the same).

---

## 9. Token efficiency, model tiers and the local option [YOURS, added Dec 19]

Your standing rule: always token efficient, simple, local where it makes sense, clean folders, FastAPI, and the model sized to the job. Nothing about other providers is claimed until it's measured.

### 9.1 Size every task, then pick the tier
Brain tags every task in `tasks.md` as **tiny**, **medium** or **large**, plus a risk flag. Lead dispatches by that tag. Risk can push a task up a tier, never down (auth, payments, migrations and data deletion are always at least medium). This is the same idea as your Nov 28 Planner rule: pick model and effort per task from the task and its risk.

| Tier | Typical jobs | Claude model | Effort | Other providers |
|---|---|---|---|---|
| tiny | Read and summarise a file, classify a log, dig slices, tidy checks, format a report | Haiku, or the local model (9.3) | low | Unmeasured, slot left empty |
| medium | Most Work tasks, Test verdicts, small specs | Sonnet | medium | Unmeasured, slot left empty |
| large | Brain's thinking, hard or high-risk Work, deep /js:read, Lead | Opus | high | Unmeasured, slot left empty |

Each agent file sets a default `model` and `effort` (verified fields), and Lead can pick a different model when it starts a subagent for a tagged task (inference: to confirm in Stage 0). The "other providers" column stays empty on purpose. A provider gets a row only after a measured run on Cupid's own test tasks, with its tokens per passed task next to Claude's.

### 9.2 Token rules every role follows (part of ficent)
- **Files, not context:** raw logs, command output and diffs go to files. Roles pass a path and a 5-line summary, never the whole thing. Test keeps raw evidence untouched on disk, because a compressed log can hide the failing line.
- **Lead stays thin:** the brief, the current step and one line per verdict. Lead never reads full logs.
- **Read only what's needed:** Work and Test start from the touch list and the codebase map, not by reading the repo.
- **Short reports with a hard cap:** Work's facts report, Test's verdict and digger findings each have a line limit.
- **Reuse sessions only where they save tokens:** Work and Brain are resumed; Test and /js:read start fresh, because a fresh judge is worth the re-read.
- **One number decides:** tokens per passed task, logged per role per run. CouncilFlow spent about 141K to 175K subagent tokens per task and never logged Lead's. /js:evo judges every change by this number, and a change that saves tokens but lowers the pass rate is rejected.

### 9.3 Local model through a small FastAPI service [YOURS + NEW]
- **What it does:** a tiny local service (`src/server/`, FastAPI) in front of a local model you choose (your Qwen 3.5 9B, for example). It answers only tiny-tier jobs: summarise this file, classify this log line, sort these findings, check this folder against the rules.
- **How Cupid calls it:** through the `cupid local` helper in `src/bin/`, which posts to the service on localhost and writes the answer to a file. If the service is off or slow, the helper falls back to Haiku and logs that it did.
- **What it never does:** write code, judge a verdict, or talk to you. Claude Code's roles run on Claude models; as far as I can tell a local model can't simply be a subagent's model, so it works as a tool the roles call (inference).
- **Why behind FastAPI:** one fixed endpoint (`/tiny`) means the model behind it can be swapped (Qwen today, something else later) without touching Cupid.
- **Proof before trust:** it starts switched off (decision D10). Stage 0 runs the same tiny jobs through Haiku and through the local model; it's switched on only if the answers hold up and it saves tokens.

### 9.4 Reading, caching and compression: plug in your tools, don't rebuild them [YOURS, added Dec 19]

Your rule: local caching and compression like Headroom, read files with Codanna, and if they can't be used as they are, build them *into* Cupid.js instead of making a new tool. So Cupid owns the wiring and the rules about who uses what. Codanna and Headroom do the actual work.

| Tool | What it does (checked in its README on Dec 19, 2026) | Who uses it in Cupid | How it's wired in |
|---|---|---|---|
| **Codanna** | Local code index with symbol lookup, callers and callees, impact analysis and semantic search; the embedding model runs locally; watch mode keeps the index current | Brain, Work, Test, diggers: the default way to read code | Declared as an MCP server in the plugin (`codanna serve --watch`), so every role gets its tools without setup |
| **Headroom** | Compresses tool output, logs, files and history on your machine; keeps the originals in a local cache and lets the model pull the full text back on demand | Lead and long Brain sessions always; other roles for big logs and outputs | Its MCP tools (compress, retrieve, stats), or wrapping the whole session (decision D11) |
| **Ponytail** | Simplifies how code is written | Work | Preloaded as a skill on Work: may simplify *how*, never *what* you asked for |

**Cupid's own part (thin glue, not a new tool) [NEW]**
- **Read through Codanna first:** roles ask Codanna for the symbol, its callers and its impact, then open only the lines they need. A full file read is the fallback, and it gets logged so evo can see where Codanna wasn't enough.
- **Cupid's local cache:** in Cupid's data folder, keyed by each file's content hash. It stores Codanna answers, tiny-tier summaries and Headroom stats. If the file hasn't changed, the next role reuses the answer instead of reading again. A changed file means a new hash, so a stale answer can't be served.
- **Evidence stays raw:** Test reads command output and diffs uncompressed. If anything Test sees was compressed, Test pulls the original through Headroom's retrieve first. A compressed log can hide the one failing line.
- **Codanna's index folder:** Codanna keeps its index in `.codanna/` in the project. Cupid adds it to `.gitignore` next to `.cupid/`. I don't know yet whether the index can live inside `.cupid/` instead (Stage 0 checks).
- **When a tool is missing or broken:** preflight checks both before any run. If either is missing or broken, the run pauses, offers the fix or the install, and carries on once it's fixed (D12, decided Dec 19).

**One code reader, not two:** Codanna and Codebase Memory both index your code. Running both means indexing everything twice and two tools that can disagree. Since you named Codanna for reading, Codebase Memory is out of v1. Tell me if you want it back for something Codanna can't do.

Whether each tool pays for itself is measured, not assumed. If one doesn't improve tokens per passed task for a role, evo proposes taking it off that role.

---

## 10. What changed from your original, and why

| Your original | Now | Why |
|---|---|---|
| Commands `/js:think` etc. under project name cupid.js | Plugin named `js`, shown as Cupid.js | Claude Code prefixes every command with the plugin's name, so `/js:think` only exists if the plugin is named `js` |
| Root: src/, bin/, tools/, readme.md, claude.md, agent.md | Same root; the plugin lives inside `src/` | Plugin-root `bin/` is put on PATH, plugin-root `CLAUDE.md` isn't loaded |
| Logs "only in the cupid.js directory" | Per project in `.cupid/`, global things in the plugin's data folder | The installed plugin folder is wiped on each update |
| "The plan should require js:exec, else ask first" | Specs exist only for /js:exec and say so on line 1; think can explore freely | The original read two ways; this matches your Dec 16 CouncilFlow wording |
| Work downloads missing skills during exec | Preflight asks once before work starts | Installing unseen code mid-run is a security hole, and you suggested checking up front in CouncilFlow on Dec 12 |
| Work: same session, auto-compact 300K | Kept, plus a re-read of spec and ledger at every task | Compaction drops caveats; files keep consistency |
| Work: no questions | BLOCKED report to Lead | Work still never asks you; it just can't guess either |
| Test: tests Brain and Work | Spec check, then lock, then verdict | Catches bad specs before Work spends tokens; Work never writes its own proof |
| /js:read under Test | Fresh Test, evidence on every finding, Haiku claims confirmed by the root | Otherwise read is an unchecked opinion |
| /js:install: adapt skills to us | Quarantine, inspect, adapter file, registry | Adapting without editing the original keeps updates possible |
| /js:evo: auto every run | Record every run; analysis cadence is your call (D6) | A full model review after every small run is costly and mostly noise |
| Your caching and reading rule (Dec 19 message) | Section 9.4: Codanna reads, Headroom compresses, Cupid adds a hash-keyed cache and the wiring; Codebase Memory out of v1 | Integrate your tools rather than build new ones; one code index instead of two |
| Your token-efficiency rule (Dec 19 message) | Section 9: tiers by task size, token rules, local model behind FastAPI, your tool stack scoped by role | You asked for it as a standing rule; tiers and the local model are measured before they're trusted |
| ficent: efficient, clean, tidy | A checklist, a hook and a tidy script; trash, never delete | A goal can't be checked, a checklist can |

---

## 11. Decisions (all 12 settled Dec 19)

| # | Question | Options | Your decision (Dec 19) |
|---|---|---|---|
| D1 | Command prefix | A: plugin named `js` → `/js:think` · B: `cupid-js` → `/cupid-js:think` | **DECIDED Dec 19: A.** Short to type; the display name still says Cupid.js. Risk: another plugin named `js` would clash |
| D2 | Where a project's runs live | A: `.cupid/` in each project, gitignored · B: everything in the plugin's data folder | **DECIDED Dec 19: A.** Specs stay next to the code they describe, and you can choose to commit one |
| D3 | Work's session | A: one Work per run, resumed, 300K compact (yours) · B: fresh Work per group of tasks | **DECIDED Dec 19: A** with the re-read guard. B is the fallback if evo shows drift after compaction |
| D4 | Where Work writes | A: a git worktree, merged after PASS · B: straight into your working tree | **DECIDED Dec 19: A.** Test judges a clean diff, and your tree is untouched until PASS |
| D5 | Retry budget | A: 3 tries per task, then Lead asks · B: adaptive to task size with a hard cap | **DECIDED Dec 19: A** for v1. Simple, and evo can tune it later |
| D6 | When evo analyses | A: after every run (yours) · B: after any FAIL, BLOCKED or correction from you, plus every 5th clean run · C: only when you call it | **DECIDED Dec 19: B.** Every run is still recorded; analysis runs when there's something to learn |
| D7 | Keeping evo private | A: private branch, release script strips it · B: a config switch · C: a separate plugin | **DECIDED Dec 19: A.** The public build contains no evo code at all |
| D8 | `/js:exec` without a spec | A: Brain writes a 3-line micro-spec, one yes from you · B: refuse, use /js:think first | **DECIDED Dec 19: A.** Small fixes stay quick but still get locked checks |
| D9 | /js:read's root model | A: Sonnet default, Opus on `/js:read deep` · B: always Opus | **DECIDED Dec 19: A** |
| D10 | Local model via FastAPI | A: built in Stage 0, switched on only after it matches Haiku on test jobs · B: on from day one for all tiny jobs · C: leave it out of v1 | **DECIDED Dec 19: A.** You get the local option without trusting it blind |
| D11 | How Headroom runs | A: roles call its compress and retrieve tools when output is big; Test always reads raw · B: wrap the whole session (your Nov 28 lean), and Test pulls originals with retrieve | **DECIDED Dec 19: A.** Compression goes where it pays, and nothing Test judges is compressed by default. Evo can switch to B if the numbers say so |
| D12 | Codanna or Headroom missing or broken at preflight | A: pause, offer the fix or the install, carry on once it's fixed · B: run without it and log that | **DECIDED Dec 19: A.** The run pauses, offers the fix, and carries on once it's fixed |

---

## 12. Build order (incremental)

| Stage | Build | Done when |
|---|---|---|
| 0 | Empty plugin + a probe skill | On your machine: `/js:think` appears with that name; a subagent can launch a subagent; `autoCompactWindow` is honored; a hook sees `agent_id` on subagent calls and none on yours; Lead can set a model per subagent call; the local FastAPI service answers 10 tiny jobs and is compared with Haiku; Codanna's MCP server starts from the plugin and answers a symbol lookup; Headroom's retrieve returns an original after compression; `claude plugin validate` passes |
| 1 | Lead + Brain + /js:think | A think session keeps the same Brain across 3 rounds and ends with save-or-execute and a hashed spec |
| 2 | /js:exec with lock, verdict and hooks | A planted fake test, a reverted fix and an empty evidence list all end as FAIL (CouncilFlow's three failure cases) |
| 3 | /js:read + dig | Every finding in a report has evidence; a planted bug is found; Haiku-only claims are labeled |
| 4 | /js:install | Installing two clashing skills triggers exactly one question; the originals are unchanged |
| 5 | /js:evo (your build) | A failed run produces a proposal with evidence; nothing changes until you say GO |

Sources checked on Dec 19, 2026: Claude Code docs pages "Plugin manifest reference", "Subagents" and "Hooks reference" on code.claude.com.
