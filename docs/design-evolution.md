# Cupid.js design evolution

The ledger of improvement cycles. Each cycle records what was looked at, what was wrong, what changed, how it was checked and what is still open, so the next session starts where this one stopped.

Status words used below:
- **reproduced**: shown by running code, before the fix
- **designed**: the spec says how it works
- **implemented**: the code does it
- **tested (cloud)**: covered by `tools/selftest.py`, which passes in the cloud
- **unverified on PC**: needs a live Claude Code session on a real install; how to check it is given

An implemented feature is not a verified feature. Nothing here has run inside a live Claude Code session yet except the Stage 0 checks listed in SPEC section 12.

## Rule for every cycle: built for cheap models

Cupid.js exists to make cheap and weak models do the work properly; the rigid structure is the point. Before any change, ask: does this still work when the model filling the role is weak? A step that needs a strong model's judgment becomes a mechanical check or gets rewritten. Any change that loosens structure is listed under "Loosenings" in its cycle, with why and what would tighten it again.

---

## Cycle 1 (Dec 19, 2026)

Branch: `claude/project-thread-x87r5d`, built on PR #2's skeleton (`f58f1c8`). Main is untouched.

### Areas investigated
- SPEC v0.2, all sections, against itself.
- The Stage 0 skeleton from PR #2, read line by line: `src/lib/cupid_cli.py`, the hooks, agents, skills, `tools/`.
- Claude Code docs, re-read for the facts the design leans on: hook input fields, SubagentStop blocking, `CLAUDE_PLUGIN_DATA` in hooks, subagent `tools` vs `disallowedTools`, MCP tool inheritance, subagent resume.
- Stage 0 results from a real install: checks 1, 2, 4, 5, 9 passed; `autoCompactWindow` works as a session setting at 250K; local model comparison blocked; plain `claude -p` is the Haiku fallback.

### Confirmed problems

| # | Problem | Kind | Status |
|---|---|---|---|
| P1 | An honest multi-task run can never merge: T1's verdict goes stale the moment T2 commits, and merge required every task verdict to be current. The spec's own staleness rule (section 6) implied it. | Confirmed defect (spec and code) | reproduced, fixed, tested (cloud) |
| P2 | A verdict that types `"exit": 0` for a check that actually fails is valid: the helper never ran the checks. So a fabricated PASS was still possible. | Confirmed defect | reproduced, fixed, tested (cloud) |
| P3 | The trivial-check blacklist is the only defence against vacuous checks; `assert True`, `pytest --co` or a test of the wrong function pass it. | Architectural weakness | fixed by red-first, tested (cloud) |
| P4 | `not_checkable` could be declared at verdict time, so Test could dodge a hard criterion. | Confirmed loophole | fixed (manual at lock time), tested (cloud) |
| P5 | Merge after PASS merged into whatever the user's branch had become; if the branch moved, the landed code was never verified. Conflicts and a dirty tree were unhandled. | Missing requirement | fixed (base check, rebase, landed-tree check), tested (cloud) |
| P6 | I6 says nothing executes outside /js:exec, but /js:read accepted "a command that shows the bug" as evidence. | Spec contradiction | designed (I6 defined, read runs nothing) |
| P7 | A /js:read report could be fed to /js:exec as the spec, so Test would judge a spec Test wrote. | Independence gap | designed (Brain converts the report) |
| P8 | Agent files used a `tools` allowlist without MCP tools, which drops Codanna's tools from every role, contradicting 9.4 ("every role gets its tools"). | Likely defect (docs: omitted tools inherit MCP; an allowlist names what you get) | fixed with `disallowedTools`, unverified on PC |
| P9 | Codanna indexes the main tree; Work edits the worktree (D4). Codanna can't see Work's changes, and Test reviewing through Codanna would read the old code. | Architectural gap (D4 × 9.4) | designed (rule in Work, Test, ficent); per-run index deferred |
| P10 | The cache keyed Codanna answers by one file's hash, but callers and impact depend on other files, so stale answers could be served. | Confirmed design flaw | designed (key by commit or don't cache); cache code doesn't store Codanna answers yet |
| P11 | "Tokens per passed task" decides every evo change, but nothing measured tokens. | Missing requirement | implemented (transcript parsing in hooks), tested (cloud) with synthetic transcripts, unverified on PC |
| P12 | A run left active by a closed session blocked every edit in the project, in every session, forever. | Confirmed defect | fixed (stale_hours), tested (cloud) |
| P13 | A fresh worktree has no installed dependencies, so checks fail for the wrong reason; nothing defined who installs them. | Missing requirement | fixed (locked `setup`), tested (cloud) |
| P14 | Work adding a third-party dependency was unaddressed (supply-chain risk, and not covered by the user's yes). | Missing requirement | fixed (`deps.txt` + manifest check), tested (cloud) |
| P15 | SPEC_GAP and touch-list BLOCKED mid-run had no re-entry protocol (spec hash, lock, verdicts, retries). | Missing requirement | designed |
| P16 | The hooks only watch edit tools; any role can edit through Bash. | Architectural weakness | partly closed: detection by hashes and ancestry (tested); Brain has no Bash; deliberate forgery stays open |
| P17 | A `claude -p` tiny job is a full Claude Code session: it loads Cupid's own hooks (SessionEnd ran the recorder inside it) and a large system prompt. | Potential risk | guard implemented (`CUPID_NESTED`), tested (cloud); cost unmeasured |
| P18 | A `.pyc` from the base run shadowed a same-size fix written in the same second, so the fixed code still failed its check. | Confirmed defect, found by the new tests | fixed (`PYTHONDONTWRITEBYTECODE` for checks); general build-cache risk is Q3 |
| P19 | The skeleton's SubagentStop alert used `systemMessage`, which reaches the user, not Test; Lead had to relay. | Weakness | fixed: exit 2 sends Test back once (docs: SubagentStop exit 2 keeps the subagent working) |
| P20 | Subagents survive only inside one session, but the spec promised a fresh Lead could resume a run with the same Work. | Spec contradiction | designed (fresh Work from the task packet) |
| P21 | Found on reread: the new SPEC_GAP protocol re-locks checks mid-run, but red-first refused to lock once Work had commits. | Defect in this cycle's own design | fixed (re-lock proves checks on a throwaway checkout of the base), tested (cloud) |
| P22 | The touch list is in `spec.md` (hashed) and `touch.txt` (not hashed). Lead may widen `touch.txt` for a BLOCKED; then the two disagree. | Ambiguity | designed: `touch.txt` is authoritative during a run, each widening is a logged decision shown in the summary; evidence checks against `touch.txt` at run time |

### Improvements made

Design (SPEC v0.3, tagged `[v0.3]`): I3 and I6 reworded; Test's lock and verdict passes; run verdict; task packet; SPEC_GAP and BLOCKED re-entry; merge rules; locked-check format (setup, change/keep, manual); evidence format; staleness with "superseded"; hook table; Bash limits; tool grants; run-folder layout; token source; `claude -p` cost note; cache keys; Codanna and the worktree; open questions Q1 to Q5; Stage 0 additions and results.

Code (commits `950f7f5`, `8972a48`, and the re-lock fix after the reread):
- `cupid verdict run <task|RUN>` writes evidence by running every locked check.
- `cupid verdict check` validates verdicts against evidence; with no file it answers "is the run verified now" from the run verdict.
- `cupid lock checks` proves red-first on the base tree, runs setup, keeps old locks.
- `cupid state merge` checks base, branch, cleanliness and the landed tree; `cupid state rebase` moves the run.
- Hooks: `subagent-stop` (tokens, send Test back once), `session-end` (Lead tokens, plus evo in the private build), evidence hand-edit block, stale-run release, nested-session guard.
- Agents and skills rewritten to match.

Tests: `tools/selftest.py` 44 pass, 1 skipped (FastAPI not installed), up from 31. New cases: two-task merge, made-up exit code, red-first (vacuous change check, failing keep check), setup failure, manual-only refused, criteria mapping, manual criteria rules, edited evidence, undeclared dependency, Work report commit mismatch, moved branch and rebase, re-lock mid-run, invalid verdict sent back once, token counting with duplicate messages, abandoned run, nested guard. `claude plugin validate` passes for `src --strict`, the marketplace and the release build.

### Ideas weighed

| Idea | Problem it solves | Cost and risk | Simpler alternative | Decision |
|---|---|---|---|---|
| Helper-run evidence | Models can write fake exit codes (P2) | Checks run twice when Test also wants to look; long checks need a timeout | Ask Test to paste output (still forgeable) | **Adopted** |
| Run verdict on the final tree | P1, and task verdicts don't prove the combination | One more check run per run | Only judge the last task (loses per-task feedback) | **Adopted** |
| Red-first checks | Vacuous checks (P3) | Refactor-only runs have no change checks; a check can fail on base for the wrong reason (Test reviews base output) | Longer blacklist (always behind) | **Adopted** |
| Manual criteria at lock time | P4 | User has more to check by eye | None | **Adopted** |
| Token accounting from transcripts | P11 | Transcript format may change; field names unconfirmed | Ask Lead to estimate (worthless as a metric) | **Adopted**, verify on PC |
| SubagentStop sends Test back once | P19 | A loop if `stop_hook_active` isn't sent; guarded by a checked-marker | Lead relays (costs Lead context) | **Adopted**, verify on PC |
| `disallowedTools` instead of `tools` | P8 | A new write tool in Claude Code would be allowed by default; hooks still block writes by role | Name the plugin's MCP tools (prefix unknown) | **Adopted** |
| Mutation testing of locked checks | Checks that pass for the wrong reason | Slow, language-specific | Red-first covers the common case | **Deferred** |
| Fresh checkout per evidence run | Build caches masking changes (P18) | Setup every run, slow | `PYTHONDONTWRITEBYTECODE` now, opt-in later | **Investigate** (Q3) |
| Per-run Codanna index of the worktree | P9 | Re-indexing cost per run | Read touched files directly | **Deferred** |
| Session-bound runs | Other sessions blocked by a run | Session id may not reach Bash | Idle timeout (done) | **Investigate** (Q4) |
| Run-level token budget | Runaway cost | Needs real token numbers first | Retry budget (exists) | **Investigate** (Q5) |
| Compression proxy optional | Optional tool blocking every run | Challenges locked D12 | Keep D12 | **Proposed** (Q1) |
| Parallel tasks with a worktree each | Speed | Merge conflicts between tasks, more Test runs, more ceremony | Sequential (now) | **Rejected for v1** |
| Signing evidence (HMAC) against forgery | P16 deliberate forgery | Any role with Bash can read the key | Detection by hashes (done) | **Rejected**: no real protection without isolation |
| Per-project learned facts (setup command, test command) | Brain re-discovers them each run | Stale facts become wrong instructions | Test writes setup in checks.json each run | **Deferred** |

### Decisions taken in this cycle (ordinary engineering, recorded)
- Verdict files cite evidence by path and sha256; `tree_hash` and `accept_lock` come from the evidence.
- `RUN` is the reserved task id for the run verdict.
- PASS needs a non-empty diff review with `file:line`.
- A task without a `Criteria:` line is required to meet every criterion; with two or more tasks, every task needs the line.
- Merge needs the run verdict only; task verdicts must exist and say PASS, but may be superseded or pre-rebase.
- Old locks are kept as `accept.lock.v<n>`.
- Checks get `CUPID_RUN_DIR`, `CUPID_ACCEPT_DIR`, `CUPID_NESTED=1` and `PYTHONDONTWRITEBYTECODE=1`.
- The SessionEnd hook stays in the public build for Lead's tokens; evo code is still stripped.

### Needs a decision (no approval assumed)
Q1 to Q5 in SPEC section 11. Q1 challenges locked decision D12 for the compression proxy only.

### Unverified on PC (how to check)
1. Codanna's tools reach Brain, Work and Test with `disallowedTools`: in a /js:think session, ask Brain to list its tools.
2. SubagentStop gets `agent_transcript_path`: run any subagent, then look for `tokens.json` in the run folder with a non-zero total.
3. SubagentStop exit 2 sends Test back and `stop_hook_active` stops a loop: leave a broken verdict file, end Test, watch it fix the file once.
4. `tokens.json` totals roughly match Claude Code's own usage display for the same subagent.
5. `CUPID_NESTED` reaches hooks of a nested `claude -p` (no evo record or token entry from the tiny job).
6. A `claude -p` tiny job's tokens vs the same job by a Haiku digger.
7. Red-first, setup and evidence on a real project with `npm ci` or a virtualenv.
8. The bash launcher and hooks on Windows (Git Bash).

### Areas not yet investigated
- /js:install in depth: how Work actually loads a skill from the data folder, adapter precedence, update diffs.
- /js:evo analysis prompts and the proposal format against real run records.
- `cupid tidy` scope inside `.cupid/` and the trash notes.
- The FastAPI service once a local model is wired in (timeouts, model swap).
- Windows path handling in `in_touch_list` and the hooks.
- The explainer page (`site/`) still describes v0.2 flow; left alone on purpose.

### Cycle 2 (same day, short)
Reread what the run verdict and worktree changes touched elsewhere.
- **Found:** ended, stopped or abandoned runs left their worktree and branch behind with nothing reporting them; `cupid tidy` flagged identical check output across tries as duplicates (noise).
- **Changed:** `cupid tidy` lists worktrees of ended runs and `--apply` removes the clean ones (branches keep the commits); `evidence/` is skipped in duplicate detection. SPEC section 3 and the ficent skill updated.
- **Tested (cloud):** 45 self-tests pass.
- **Checked and fine:** evo counts run-verdict FAILs as fails (intended); `cupid state` labels the run verdict; the 9.2 rule "Test starts fresh" matches "a fresh Test per verdict".


---

## Cycle 3 (Dec 20, 2026): crash safety, run discipline and the token layer

This cycle plans the parts that make a run crash-safe and resumable (atomic writes, locked outcomes, a small hand-off, lessons, idea tags, skill delivery, skips, side effects, finalize), each added with its tests, and decides how Cupid saves tokens beyond context-mode. Codanna, Ponytail and context-mode stay.

### What was read
- **context-mode** (`mksglu/context-mode` README, read Dec 20).
- **Claude Code hooks reference** (`code.claude.com/docs/en/hooks.md`, PostToolUse section).

### Parts considered

| Part | What it prevents | Decision | Status |
|---|---|---|---|
| Atomic writes (temp, fsync, rename) and a lock file | Half-written state after a crash; two writers corrupting a file | **Add.** Short-lived per-file lock (not a run-long lock), age-based staleness | **Added** `3512acc`; reproduced the bug first (12 parallel digger stops kept 2 to 11 of 12 token entries); tested |
| Locked outcome (an attempt's verdict is final) | Re-asking Test until it says PASS | **Add**, keyed on Cupid's evidence try | **Added** `561269c`; tested |
| Lead answers only from a recorded source | Lead inventing the user's decisions | **Add** as a rule in the Lead skill | **Added** (text) `561269c` |
| "No core gate depends on a hook" | Silent loss of guarantees when hooks don't fire or differ by host | **Adopt** as a principle; already true of Cupid's verify and merge | **Written into SPEC section 7** |
| A hand-off note of 2 KB or less and a pointer-only next step | Lead context rot; slow resume after compaction | **Add**: cap `state.md`, add the exact next step | **Added** `0db597f` (cycle 4); tested |
| Lessons: every role's `issues` plus pauses, gaps and failed attempts, collected for Lead's "fix it?" list | Repeating the same mistake across runs | **Add**: from verdicts, evidence, BLOCKED reports, alerts, Lead's log | **Added** `7abcc2a` (cycle 4); tested |
| Pause and resume (`retry`, `skip` with override, `abort`) with a "Degraded guarantees" list | Losing work when a tool breaks; silent degradation | **Adapt**: D12 already pauses; add the recorded skip override and the summary list | **Added** `0d83259` (cycle 5); tested |
| Interrupted attempt and the side-effect rule (resume refused until the user says what happened) | Re-running half-done work blindly; repeating a deploy or migration | **Adapt**: the worktree keeps Work's edits; put the side-effect rule into the task packet | **Added** `0d83259`, `c829bf0` (cycle 5); tested |
| Enhanced prompt tags (`core`/`added`/`optional`; `guarded`/`build`/`creative`; at most 3 `added`) | Lead ideas passed off as user requirements; protection weakened in "creative" work | **Add** into Brain's spec format, with the control-protecting rules checked at freeze | **Added** `7e03e44` (cycle 4); tested |
| Findings cache with file-hash staleness, "advice, never evidence" | Fresh roles re-exploring the same code | **Adapt** with the cache rules in SPEC 9.4; overlaps context-mode's index, so measure first | Deferred |
| Finalize: re-index and a report-only architecture review | The codebase drifting messier run by run | **Add** | **Added** `0d83259` (cycle 5); tested |
| Skill delivery and acknowledgement, skill evidence keys, an adapter per skill | A chosen skill silently not used | **Adapt** into /js:install: register with a hash, deliver in the packet, confirm, evidence keys | **Added** `0d83259` (cycle 5); tested. Profile merge (global plus repo), conditional skills and conflict detection not added: /js:install's own conflict check covers the clash case |
| Mutation probe (revert the change; every command must fail) | Tautological checks | **Equivalent already**: red-first proves the same on the base tree, earlier and cheaper. Keep mutation as a deferred opt-in | Not added |
| Criteria pin, start snapshot, scope gate | Weakened criteria; blaming the user's dirty files on the Worker; edits out of scope | **Equivalent already**: `spec.lock` and `accept.lock`, the worktree plus clean preflight, the touch-list check in evidence | Not needed |
| Nonce bound to a dispatch | Stale or hand-written verdicts | **Mostly equivalent**: verdicts must cite helper evidence by sha256. A nonce would also prove which Test wrote it; deferred | Deferred |
| Ledger hash chain | Silent edits to state files between verbs | Deferred: the evidence and lock hashes cover what gates read | Deferred |
| Known failure modes (unbound verdicts, trivial commands, empty evidence, builder-written tests counting, Lead self-edits, a silent max-attempts stop, too much gate machinery) | | **Stay out**: each is a self-test case or a rule in Cupid already | Guarded |

### context-mode and plugin hooks: what each can do (verified vs assumed)

| Claim | Source | Status |
|---|---|---|
| context-mode: PostToolUse swaps output over 4 KB for matching chunks plus a search line; PreToolUse sends full-file Reads over 16 KB, curl and WebFetch to its sandbox; SQLite full-text index; a state block of at most 2 KB after compaction; hooks always exit 0 | context-mode README | Read, not run |
| context-mode's savings: median 99.4% of output bytes kept out of context on rows of 10 KB or more | context-mode README benchmark | Their numbers, not reproduced |
| A plugin hook can replace a built-in tool's output (Bash's shape: stdout, stderr, interrupted, isImage) | Claude Code hooks reference | **Verified in the docs**; not run in a live session |
| A plugin hook can't rewrite earlier turns, Claude's own messages or the system prompt; only a proxy in front of the model can | Hooks reference (no such field exists) | Inference from the docs |

### Decision at the time: glue plus measurement first
- **Considered:** a Cupid PostToolUse hook that sends big Bash output to a file and returns head, tail and collapsed repeats (step 1 of an in-house compression layer).
- **Rejected for now:** context-mode, which stays in the stack, already does this on the same hook with search and compaction recovery. Two replacers on one output would double the work and could fight over the result shape. Building a proxy to compress history would make Cupid a runtime, which it deliberately isn't.
- **Adopted:** D12 changed (Codanna and context-mode required, no outside compressor, D11 retired, Q1 settled); evidence keeps its raw-file path; Test reads raw evidence by line range, which context-mode doesn't touch; `tokens.json` is the measuring stick.
- **Measurement plan (needs the PC):** one real task with context-mode and without it, comparing tokens per passed task from `tokens.json`. Build anything more only where that shows a gap. Candidates already named: squeezing repeated JSON or log lines below context-mode's 4 KB trigger; a capped Lead hand-off (being added anyway).
- **Open risks to check on the PC:** context-mode's PreToolUse and PostToolUse hooks running beside Cupid's (they watch different tools, so no clash is expected: inference); whether context-mode's redirect of a big full-file Read ever catches Test reading evidence (Test is told to use ranges).

### Tests and pushes this cycle
- Self-tests: 48 pass, 1 skipped (FastAPI not installed). `claude plugin validate` passes for src, the marketplace and the release build.
- Commits: `3512acc` (atomic writes and locks), `561269c` (locked FAIL, context-mode preflight, Lead source rule), and this documentation commit.


---

## Cycle 4 (Dec 20, 2026): hand-off, lessons and idea tags

Decision: keep context-mode as is, don't rebuild it, and move to the next stage.

| Part | How it landed in Cupid | Tested (cloud) |
|---|---|---|
| Hand-off and next step | Cupid has no state machine, so `cupid state next` reads the next step from the files (think, freeze, preflight, lock, task packet with the right try and FAIL evidence, fresh Test, 3-fail stop, SPEC_GAP or BLOCKED, run verdict, merge or what blocks it, summary). `state.md` always holds the user's words, verdicts, tokens, last alerts and the next step, at or under 2,048 bytes. It's a reading, never a gate. | A whole run step by step; 3 fails; the cap with a huge brief, 40 alerts and 60 verdicts |
| Lessons | `cupid state end` writes `lessons.md` from verdicts (and Test's optional `issues`), evidence problems, Work's `issue:` lines, alerts, Lead's corrections and decisions, an abandoned end; appended once per run to `.cupid/lessons.md`; Lead shows it as a "fix it?" list; evo counts it | Collected items; appended once |
| Idea tags | Brain tags every `## What` item; `cupid lock spec` refuses untagged items, more than 3 added, an added guarded item, added items in a pure build or fix, and unapproved optional items. Cupid checks only the rules that protect the user's control | Five refusal cases and one valid spec |

**Decided:** in-house compression stays glue plus measurement while context-mode does tool output (confirmed). Next candidates, only after the three-way token test: squeeze repeated JSON or log lines under context-mode's 4 KB trigger.

**Self-tests:** 53 pass, 1 skipped (FastAPI not installed). `claude plugin validate` passes for src, the marketplace and the release build.


---

## Cycle 5 (Dec 20, 2026): the last planned additions, then a review pass

This stage and the remaining ones run back to back; a stage stops only for a decision outside the design.

| Part | How it landed | Tested (cloud) |
|---|---|---|
| Skill delivery | `cupid lock skill` registers a reviewed skill from the store with a hash over its files, roles and evidence keys; preflight refuses changed or missing skills (pins always on: cheap, and every update comes back through review); `cupid state skills` lists what goes in the packet; evidence flags unconfirmed skills and missing evidence files | Register, refuse from quarantine, deliver, flag, accept, refuse a changed skill |
| Skip with override | `cupid state skip <item> --reason`, only for Codanna, context-mode or a run skill; state.md leads with what was lost; logged as a decision so lessons carry it | Refuses without a reason and for non-skippable items; waives only the named item |
| Side effects | `Side effects:` in tasks.md; Work's report must say done or not-done; no retry until Lead logs the user's answer; unknown stops | Flag, wait, stop on unknown, go on after not-done |
| Finalize | `cupid state finalize` after the merge: keeps the review, appends backlog proposals once, refuses if code changed since the merge; `--skip` | Before merge refused, tamper refused, review and backlog kept |
| Work lost mid-edit | `cupid state next` names the uncommitted files; nothing reset | Files named, edit left in place |

**Found while doing it:** `_git()` strips its output, so the first line of `git status --porcelain` loses its leading space; file names cut by position came out wrong ("rc/add.py"). Fixed by splitting on whitespace; caught by the new test.

**Self-tests:** 58 pass, 1 skipped (FastAPI not installed). `claude plugin validate` passes for src, the marketplace and the release build.

### Status at the end of the planned additions

Added (10): atomic writes and locks, locked FAIL, Lead's source rule, the 2 KB hand-off and next step, lessons, idea tags, skill delivery, skip with degraded guarantees, side effects with the interrupted-Work rule, finalize. Adopted as a principle: no gate depends on a hook.

Already covered another way (5): criteria pin, start snapshot, scope gate, mutation probe (red-first), most of the nonce (evidence sha256).

Deferred, each waiting on evidence rather than a decision: the findings cache (overlaps context-mode's index; measure first), a mutation probe opt-in, the nonce, the ledger hash chain, skill profile merging and conditional skills.


### Still needs a decision
- Merging `claude/project-thread-x87r5d` into main (a release decision; Cloudflare deploys `site/` from main).
- Open questions Q2 to Q5 in SPEC section 11 (Q1 settled Dec 20).

### Still needs the PC (unverified until run there)
The 8 checks listed in cycle 1, plus: the token measurement (with and without context-mode); context-mode's hooks beside Cupid's; Test reading raw evidence by line range under context-mode; `codanna index` from Lead at finalize; one real /js:install of a skill with an evidence key.

### Where the next cycle should start
1. Run the PC checks; feed any failure back here before building more.
2. With real token numbers: Q5 (run budget), then whether anything beyond context-mode is worth building (squeezing repeated JSON or log lines under its 4 KB trigger).
3. Q3 (fresh checkout per evidence run) after a real project run shows whether build caches cause trouble.
4. Update the explainer page (`site/`) to the successor design once it's decided to change it.

---

## Cycle 6 (Dec 20, 2026): audit against the cheap-model rule

The design principle: Cupid.js exists to make cheap and weak models work properly, which is why the structure is rigid. A strong model like Opus tends to call the structure unnecessary because it could do the task alone, and the structure gets lost. Recorded at the top of SPEC.md and of this ledger.

### Audit: where the design leaned on a strong model, and what replaced it

| # | Where | What it trusted | Now | Status |
|---|---|---|---|---|
| A1 | Brain's spec | That Brain writes every section, maps tasks and sizes them | `cupid lock spec` refuses missing sections, no criteria ids, unsized or unmapped tasks, unknown or uncovered criteria, touch paths outside the repo, missing skills.txt or deps.txt; tasks.md and deps.txt hashed | Implemented, tested |
| A2 | Test's lock | That Test writes one check per criterion | checks.json ids must equal the spec's Acceptance ids | Implemented, tested |
| A3 | Test's lock | That Test only marks truly untestable criteria manual | Manual only where the spec marks `(manual)` | Implemented, tested |
| A4 | Work's report | Work's own list of changed files and commit | Report required; commit and the exact file list compared with git | Implemented, tested |
| A5 | Retry budget | Lead counting to 3 | `cupid verdict run` refuses a 4th try without the user's recorded yes | Implemented, tested |
| A6 | Test's review | That cited lines are real | Every `file:line` in a PASS review must exist in the judged commit | Implemented, tested |
| A7 | Touch list | Lead judging whether a path "stays inside the spec" (the v0.3 design) | `cupid lock touch --approved "<user's words>"`; hand edits flagged | Implemented, tested |
| A8 | dig | The root re-reading each digger quote | `cupid state confirm` checks quotes mechanically | Implemented, tested |
| A9 | Every role | Following steps it might find unnecessary | Each agent file opens with the rule; Lead's loop is fixed (`cupid state next`, do it, repeat) | Text; can only be judged by live runs with weak models |

### Loosenings made earlier on this branch (flagged)

| Cycle | Change | Why it loosened structure | Status |
|---|---|---|---|
| 1 (v0.3) | Lead could widen the touch list on its own judgment | A judgment call a weak Lead gets wrong | **Reverted** (A7) |
| 1 | Agents use `disallowedTools` instead of a `tools` allowlist | Roles see every other tool, so a weak model has more ways to wander | **Open**: done so Codanna's MCP tools reach the roles. On the PC, find the plugin MCP tool prefix, then go back to an allowlist plus `mcp__<prefix>__*` |
| 1 | A run idle for 12 hours stops blocking edits | A guard that switches itself off | **Kept, flagged**: mechanical (time-based), and the alternative was a forgotten run blocking every edit forever |
| 5 | `cupid state skip` and every `--approved` record the user's words as Lead reports them | Cupid can't verify the user said them | **Kept, flagged**: the words are stored verbatim for audit; the only way to close it is the user confirming in the app, outside the plugin |
| 4 | `cupid state next` is a reading, never a gate | A weak Lead can ignore it | **Fine**: the helper's gates (verify, merge, lock, extra-try) still refuse whatever matters |

### Not changed, with reason
- **Model tiers (9.1)** stay as set in cycle 1. The rule says structure must hold on the cheapest tier, not that every role must use it.
- **Brain's ideas and Lead's talk with the user** stay judgment work; the tags and the freeze checks bound them.

### Tests and pushes
- Self-tests: 66 pass, 1 skipped (FastAPI not installed). Validator passes for src, the marketplace and the release build.
- Commits: `7d691ea` (mechanical checks), `b19cfd2` (rule in every role, Lead's loop), and the manual-marker check with this documentation.

### Needs the PC to prove the rule
Run one small task with Work and Test on Haiku (`model:` override per task) and see whether the checks catch what a weak model gets wrong. That is the real test of this cycle; the cloud tests only prove the checks themselves.

---

## Cycle 7 (Dec 21, 2026): wording pass, no behaviour change

### What changed
- **SPEC v0.4** describes Cupid.js as it stands. The history tags (`[YOURS]`, `[CHANGED]`, `[NEW]`, `[v0.3]`, dated tags) are gone; this ledger keeps the history. The old section 10 ("what changed from the original") is dropped, since every row is recorded here; its reasons that still matter moved into the rule they explain. Section 10 is now "Design choices" (D1 to D12, D11 retired), section 11 the open questions, section 12 the build order, so existing references still point to the right place.
- Invariants now give a reason per rule instead of a provenance column.
- Rules are written about "the user" (whoever runs the plugin), not a named person. The weak-model rule stays at the top of the spec as the design principle.
- Role files and skills: two provenance notes removed (the tagging heading in Brain, the source note in Lead's decision rule). The rules themselves are unchanged.
- This ledger, README, CLAUDE.md and a few code comments: decision records restated as design decisions, without attributing them to a person.
- Cupid.js is described on its own terms: no mentions of other projects in the spec, README, roles, code comments, tests or this ledger. The parts added in cycles 3 to 5 are recorded by what they do and what they prevent. Three test names were renamed (`test_stage2_*`); their bodies are unchanged.
- No outside compressor is named or checked anywhere: the Stage 0 token test is context-mode against no context-mode, and the self-test assertion about an outside compressor is gone.
- **Planned, not built: Cupid's own cache and compressor.** Cupid.js will save tokens with its own cache and compressor instead of an outside tool (SPEC 9.4). The design is open; the facts it must respect (context-mode already owns the PostToolUse output swap, hooks can't rewrite earlier turns, evidence is never compressed) and its yardstick (tokens per passed task against the context-mode baseline) are recorded in the spec.

### Checks
- No helper, hook or test logic changed; only comments and docs. Self-tests and the validator run before the push.

### Kept on purpose
- `## Your words (verbatim)` in `brief.md`: the helper parses that heading, and it means the plugin user's words. Renaming it would change behaviour.
- `"owner"` in `.claude-plugin/marketplace.json`: a required manifest field.

### Explainer page (site/)
- A top bar and a footer link the repo, the install steps, the spec and this ledger; the step list and each mode link their spec section. Only the repo and its files are linked.
- Fixed from an outside review: the curved "checks" label hidden behind the caption (the caption is now a strip below the diagram), the low-contrast frame when a box changes state (box and text now swap colour together), grey-on-grey steps in the list (no colour fade on state change), Reset leaving the diagram and list behind (everything resets at once), modes without their roles (role pills per mode), and the cursor ring blurring text (no blur, hidden over text).
- The copy follows SPEC v0.4 and names no other project. Checked in a browser at 1366 px and 500 px wide (the narrowest the test browser allows).

---

## Cycle 8 (Dec 21, 2026): design for Cupid's own cache and compressor (not built)

Recorded as SPEC 9.5, design only, so it can be read before anything is built.

- **Read cache first:** hashes of what a role already read; an unchanged second read returns "unchanged since step N" and a path. Cheap, mechanical, and it never touches evidence.
- **Compressor per receiver:** the same output is cut differently for Work (what to fix), Test (what to judge) and Lead (one status line), which is smaller than one summary for everyone.
- **The model picks lines, it never rewrites them.** Rules cut the safe lines first, code keeps each receiver's must-keep lines, the model selects from the rest by line number, and the helper checks every kept line exists word for word in the original. A bad pick falls back to the rules-only cut. Why: a model that rewrites output can paraphrase an error or drop the one line that mattered, and nobody can tell afterwards. That is the failure Cupid.js exists to prevent, and picking is easy enough for the cheapest tier.
- **Full output always kept and retrievable** for the session, at least about an hour.
- **Opt-in, never automatic.** After about an hour of work Lead suggests it once, as a token and context saving for smaller plans, not as a fix. It only shrinks output from then on; it can't shrink what is already in the context.
- **Settled the same day:** Q6, only output Cupid.js produces itself (no sixth hook, no clash with context-mode); Q7, one `cache/` folder per run with an `index.json`, so no role browses unrelated files; Q8, full outputs kept for the whole run.
- **Nudge made adaptive:** instead of a fixed hour, Lead suggests compression once when the run's token burn in the first 30 minutes or its share of the context window passes a threshold, read mechanically from the recorded token counts. Thresholds are tuned on a real install (stage 7). Still opt-in, still once.
- **Loosenings:** none. The design adds checks; a compressed view never counts as proof.

### Principles and naming (same day)
- Four principles added beside the weak-model rule: cheap to run, easy to set up, flexible, survives long sessions.
- Naming made explicit: "js" means "just" (short and fast, not JavaScript); "ficent" is any word ending in -ficent, not only efficient.
- Tension flagged, not redesigned: Lead defaults to Opus and Work's 300K compaction needs a large-window model (cost); Codanna and context-mode are both required at preflight, and Windows hooks need Git Bash (setup); a fresh Test per verdict re-reads context each time (cost, kept on purpose for independent judging). Each is a candidate for the cheapest-tier test on a real install.

---

## Cycle 9 (Dec 21, 2026): /js:doctor, settings, Auto-Adapt and the recap

Recorded as SPEC 4.6 and built on its own branch, not merged until it has run on a real install.

- **No new mechanism:** everything is a `cupid state` subcommand in a new module (`cupid_doctor.py`), so the five hooks and five helpers stay five. The only hook change: each hook leaves a timestamp, so the health check can say whether hooks fire at all.
- **Settings per project over global defaults,** with the source of each value shown.
- **Model picker:** `auto` is a fixed shipped table, not a model's choice. Model per subagent call is confirmed; effort per call is not, so a chosen effort is stored and marked "not applied yet" rather than claimed.
- **Trusted folders:** a run starts only in an approved folder; this is the one behaviour change for existing users, and its refusal names the exact command, so a weak Lead can follow it.
- **Auto-Adapt:** off by default; preferences are plain lines with a source; a mechanical filter refuses any preference that names a protection; the offer follows a fixed counter rule in the helper, not Lead's judgment.
- **Recap:** written mechanically from the run's files at `cupid state end` and shown once through `cupid state next`. Showing it on its own after idle minutes isn't possible: Claude Code's `idle_prompt` notification exists, but a Notification hook's text is discarded (only a terminal bell or desktop notification gets through), and it would be a sixth hook.
- **Install from doctor:** shows the exact command and runs it only with a recorded yes, one item at a time. Codanna's command comes from its own README (script or Homebrew); on Windows doctor points to its installation guide instead of guessing.
- **Loosenings:** none. Two honest limits: "never twice in a session" is a 12-hour window, since the helper can't see session ids; "outdated" is shown only where a version can be compared.
- **Tests:** 7 new self-tests (73 in all).
### The marketplace serves the public build (same day)
- Found on a real install: the marketplace pointed at `src/`, so installing from it delivered the private build, `/js:evo` included.
- Fix: `tools/release.py` now writes `public/js/`, which is committed, and the marketplace serves that. A self-test fails whenever `public/js/` differs from a fresh build, and it checks that only the user's modes are commands. The private build is `claude --plugin-dir ./src`.
- lead, dig and ficent stay in the install, since the roles load them, but they are marked `user-invocable: false`, so they never show as commands.

---

## Cycle 10 (Dec 21, 2026): the read cache and the compressor, built (stages 6 and 7)

Built from SPEC 9.5 as `cupid state cache`, `cupid state compress` and `cupid state nudge` in a new module (`cupid_cache.py`). No new hook or helper.

- **Read cache:** a role asks `cupid state cache read <path> --role <role>` before reading a file again; an unchanged file answers "unchanged since step N" with the copy's path. It is per role (Work's read doesn't count for Test) and refuses anything under `evidence/`. Asking is a rule in the role files, not a hook: a role that skips it reads normally and loses only tokens, never correctness.
- **Compressor:** saves the full output first, cuts colour codes, progress bars, passing tests and repeated lines in code, keeps each receiver's must-keep lines in code, and calls the model (`cupid local pick`) only when the view would pass 60 lines. The model answers line numbers; a number that isn't one of the offered lines, or any answer that isn't a plain list, means the rules-only cut is used. Lead's line is computed in code, no model.
- **Opt-in:** a `compress` setting, off by default, per project over global. When on, `cupid state next` tells Lead to compress the FAIL evidence for Work and still sends the evidence path itself.
- **Nudge:** once per run, while compression is off, from `tokens.json`: tokens in the run's first 30 minutes, or the fullest single prompt as a share of the window. The token counter now records that fullest prompt (`context`, kept out of the total). The thresholds are placeholders, marked in the code and shown by `cupid state nudge`, until a real install tunes them.
- **Found while testing:** the count reader matched a number on one line with "FAILED" on the next ("expected 5" + "FAILED test_b" read as "5 failed"); counts are now read within a line only.
- **Loosenings:** none. A view is never proof; the evidence files are untouched by compression.
- **Not proven here:** that it saves tokens per passed task against the Stage 0 baseline, and the thresholds. Both need a real install.

---

## Cycle 11 (Dec 21, 2026): fixes from the first live run

The first real run (`claude -p` on a Windows PC, v0.4.0) stopped at Brain before it wrote anything. What each failure taught, and the fix:

- **Brain was refused by a safety filter for "reasoning extraction".** Brain's file was called `think.md`, and Brain was told to log each round's "paths, rejected options and why". That reads as a request for its working. Fix: the file is `notes.md` and holds conclusions only (ideas, dropped options, decisions, each with a one-line why). Lead's skill has a rule to ask roles only for decisions and results, and a self-test scans every role file for requests for thinking or reasoning. The trigger itself isn't confirmed; the empty brief below may have contributed.
- **The brief was empty.** Lead opened the run and never wrote the user's words in, so Brain got a blank page. Fix, mechanical: the existing main-session PreToolUse hook now also matches the Agent tool (and its old name, Task) and refuses to start Brain while any brief section is empty, and `cupid state next` says to fill it first. Still five hooks; one matcher got wider. A section can say `not given`, so a run in `claude -p` isn't stuck.
- **No tokens.json.** The docs say SessionEnd hooks share a 1.5-second budget; a Python helper reading a transcript on Windows can pass that, and the hook was cancelled. Fix: SubagentStop (which has no such budget) also records Lead's tokens from the session transcript under the same key, so SessionEnd only has to top it up.
- **Doctor called context-mode missing.** It's installed as a Claude Code plugin, not a command on PATH. Fix: doctor and preflight also read Claude Code's `installed_plugins.json` (format checked on a scratch install).
- **Doctor cost $0.29.** It loaded Lead's skill and read files to show a status. Fix: the doctor skill runs on Haiku at low effort (skill frontmatter, from the skills docs), doesn't load other skills, and only shows what `cupid state doctor` prints.
- **The trust question can't be answered in `claude -p`.** Fix: the refusal also prints the full helper path and the command the user runs in a terminal.
- **Learned on the way:** the subagents docs now say the Agent tool takes an `effort` per call, so doctor's "effort stored, not applied yet" can probably become real. Not changed here; it needs a check on a real install.
- **Loosenings:** none.

---

## Cycle 12 (Dec 21, 2026): fixes and cost cuts from the second live run

The second run (0.4.1, `claude -p`, Work and Test on Haiku) got through the spec and red-first lock; Work wrote the code, then Claude Code's auto mode refused Work's commit. Cost about $0.85: Brain on Opus $0.43, Lead on Sonnet $0.36 (1.2M tokens, about 95% cache reads), Work and Test on Haiku $0.03.

- **Commits:** Work's packet now carries the exact commit line from `cupid state next`. It runs from inside the worktree, so plain `Bash(git add *)` and `Bash(git commit *)` rules match (the permissions docs warn that a `*` before the subcommand, as in `git -C <dir> commit`, is unsafe). When the repo has no git name or email it passes `-c user.name=cupid-work -c user.email=work@cupid.invalid` for that commit only; nothing is written to git config. Doctor names the allow rules and the `--allowedTools` form; Cupid.js never edits the user's permission settings. A refused commit comes back as BLOCKED and Lead shows the rule.
- **Run reuse:** resuming a run that wasn't saved (and isn't a just-frozen think run) needs `--approved "<their words>"`; init and the refusal print both commands for `claude -p`.
- **Stray tokens:** a session counts as a run's Lead only after it ran one of Cupid's roles. Doctor sessions no longer land in the run.
- **Hook health, root cause:** hooks get `CLAUDE_PLUGIN_DATA` (`data/<name>-<marketplace>`) but the Bash tool doesn't (plugins reference), so the helper run by Lead used `data/js` while hooks used `data/js-cupid`. Both now derive the folder from the install path; the old folder's files are copied across once, never overwritten. Doctor also counts a run's `tokens.json` as proof a hook fired.
- **Effort per call:** the subagents docs say the Agent tool takes `effort` per call, so the "stored, not applied" note is gone and Lead passes model and effort.
- **Cost cuts that keep every check:** Brain writes /js:exec's micro-spec on Sonnet at medium effort when `models.brain` is auto (`cupid lock spec` checks it the same; /js:think keeps Opus). A run whose tasks are all tiny skips the architecture review, which would spawn Brain again. Every role's last message to Lead is 5 lines at most, and Lead passes `next` paths to the roles instead of opening them, because each line Lead reads is paid again on every later turn.
- **Not measured here:** the saving. The next PC run and its comparison variants (Brain on Sonnet or Haiku, Lead on Haiku) give the real numbers.
- **Loosenings:** none.

---

## Cycle 13 (Dec 21, 2026): third live run, first verified pass

The third run (0.4.2) went all the way to `cupid verdict check` reporting verified. Then `cupid state merge` failed: the repo has no git identity, and only Work's commit line passed one. $0.69 in all, Lead on Sonnet 92% of it (1.7M tokens).

- **Merge and rebase identity:** the helper's own merge and rebase pass `-c user.name=cupid-merge -c user.email=merge@cupid.invalid` (rebase: Work's stand-in) only when the repo has none, and write nothing to git config.
- **Doctor shows Brain per command:** with `auto`, opus:high in /js:think and sonnet:medium for /js:exec's micro-spec, instead of one line that hid the second.
- **Fewer Lead turns, the real cost:** Lead's tokens are about 95% cache reads, so cost follows the number of turns times the context size. Every Lead helper (init, preflight, worktree, step, lock spec, lock touch, verdict check, merge, finalize, rebase, skip, trust) now ends with a `cupid next:` line on stderr, so Lead no longer spends a turn on `cupid state next` after each one. Preflight and worktree are one Bash call. `cupid state init --new` starts a new run over an unfinished one (the old run is kept, marked abandoned), so a new request no longer costs a question; resuming an unfinished run still needs the user's word.
- **Why Test ran three times:** by design. One Test does the spec check and red-first lock, a fresh one judges T1, and a fresh one judges the final tree (RUN). On a one-task run the last two judge the same tree with the same checks, so the RUN verdict is redundant there. Dropping it changes a guarantee (a fresh judge on the final tree), so it's left for the user to decide. On Haiku it costs cents; its real cost is the two Lead turns around it.
- **Loosenings:** none.

---

## Cycle 14 (Dec 21, 2026): the run verdict is reused only when nothing can have changed

On a one-task run, the run verdict re-judged the exact tree Test had just passed, at the cost of a Test and two Lead turns. Decided with the user: keep the final-tree check, make it mechanical.

- **`cupid verdict reuse`:** allowed only when a PASS task verdict's evidence has the same tree hash as the final tree, the same lock of the checks, it covers every locked criterion, and `cupid verdict check` still finds it valid. The helper then runs every locked check on the final tree again (new `evidence/RUN-<n>.json`), copies the verdict onto that evidence with `reused_from`, and checks it like any other run verdict. If that check fails, the copy is kept aside, never used, and a fresh Test judges.
- **Anything else means a fresh Test:** a one-byte change in the tree, re-locked checks, or a verdict that doesn't cover every criterion.
- **Loosenings:** none. The guarantee was "a valid PASS on the exact final tree under the locked checks"; a reused verdict meets it with fresh evidence. What's dropped is only a second model reading the same diff.
- **Tests:** identical tree reuses and verifies; a one-byte change and re-locked checks both refuse.

---

## Cycle 15 (Dec 21, 2026): four outside reviews, sorted and fixed (0.4.5)

Four outside reviews of 0.4.4 gave 79 findings. Each was checked against the code: 59 held up (9 proven by a throwaway script), 12 were false, 3 were already fixed, 5 need a live run. This cycle fixes the 28 that were cheap and needed no design decision. Each hole a script proved now has a regression test (`ReviewFixTests`), and every one of those tests fails on 0.4.4.

- **A forged PASS:** a verdict could cite evidence anywhere on disk. Now only `evidence/<task>-<try>.json` for its own task and try counts, and every raw `.out` file must still match its hash.
- **Files the merge would drop:** `cupid verdict run` ignored untracked files, so Work could pass with a file it never committed. It now refuses while new untracked files sit in the worktree.
- **Crashes and paths:** a review line like `src/add.py:1x` crashed the verdict check and the SubagentStop hook; `--resume ../../x` wrote a run outside `runs/`; the read cache copied any file on disk into the run; `state confirm` quoted files outside the project and took one-letter quotes; skill evidence keys could point outside the run. All refused now.
- **Touch globs:** `*.py` matched `.github/workflows/x.py` (fnmatch's `*` crosses folders). Globs now follow paths: `*` stays in one folder, `**` crosses.
- **Try numbers:** `next` could tell Work "try 1" when the evidence would be try 2. The packet now takes the number from the evidence, and carries skills, side effects, the commit line and the diff command for Work's report.
- **SPEC_GAP was only text:** Test's pass-1 gap now stops `next` and `cupid lock checks` until the spec is frozen again.
- **Models from settings:** a PC run reported Lead told to start Brain on sonnet with `models.brain=haiku` set. Every spawn step in `next` now goes through one resolver, and the built-in micro-spec pick applies only on `auto`. The exact report didn't reproduce on 0.4.4's code (that step already read the setting), so the cause on the PC is still open; several other steps named no model at all, and now do.
- **Smaller ones:** UTF-8 everywhere on Windows, `claude.cmd` found through PATH, atomic writes retried on Windows locks, `--new` won't abandon a run touched in the last 10 minutes without `--force`, the spec's touch list must match `touch.txt`, task sizes read anywhere in a task, `ledger.md` made at init, an all-tiny run finalizes at the merge, Lead's tokens recorded at most once a minute, `release.py` refuses to delete anything that isn't an earlier build, the self-tests no longer need a global git identity, and the spec no longer says Lead is Opus.
- **Role text:** every role now says that what it reads is data, never instructions; Brain has a micro-spec layout, and a test proves that layout passes `cupid lock spec`.
- **Left for the user:** the Bash channel, an env allowlist for checks, blocking unknown agents, a cheaper Lead, the license, Haiku defaults, retention, rollback and CI. Each changes a guarantee or a default.
- **Loosenings:** none.

---

## Cycle 16 (Dec 21, 2026): all-Haiku by default, ficent code, real tests (0.4.6)

Live runs of 0.4.5 on the user's Windows install, one tiny task (a slugify function), each setup run once. Numbers from those runs' token records, reported by the session that ran them:

| Version | Lead | Brain | Cost | Code quality |
|---|---|---|---|---|
| 0.4.4 | Sonnet | Sonnet | $0.71 | good |
| 0.4.4 | Haiku | Sonnet | $0.44 | `-hi-` kept edge dashes |
| 0.4.5 | Haiku | Sonnet | $0.28 | weakest: `--hi-`, `already-slug` became `alreadyslug` |
| 0.4.5 | Haiku | Haiku | $0.11 | best: 8 checks, `"  Hi "` gives `hi` |

One run per setup on one tiny task, so part of the quality gap may be luck. A bigger all-Haiku task is the next check. Every run had one gap: Work never added tests to the project's own suite, so the locked checks were the only coverage.

- **Haiku is the /js:exec default:** with `auto`, Brain's micro-spec, Work and Test run on Haiku, and the agent files default Work and Test to Haiku. A task Brain sizes large moves Work and Test to Sonnet; one Work session serves the run, so the run's largest task decides. /js:think's Brain stays on Opus: nothing has measured Haiku on open-ended planning. Doctor recommends starting Lead with `claude --model haiku`.
- **ficent code, Cupid's own lean mode:** Ponytail asks for lean code in a prompt and nothing checks it, which is the weak spot this design avoids. Now `cupid verdict run` checks the result. Blocking: a code change without a test when the project already has tests (and `cupid lock spec` refuses a touch list that reaches no test); a function, class or import the diff adds that nothing references (Python, by `ast` plus a word search over the tracked files); a manifest package `deps.txt` doesn't declare; a facts report over 40 lines (the cap was text only before). Flag only, shown before the merge: code lines over the task size's budget (tiny 60, medium 400, large 1500, placeholders). Ponytail stays an optional extra.
- **Task range:** each check looks at the commits since the last commit another task passed on, so a test added on try 1 still counts on try 2.
- **Not covered:** a project with no tests at all isn't asked to start a suite, dead code in languages other than Python is skipped with a flag, and the budgets are guesses until real runs tune them.
- **Spec:** stage 2's "live run still to do" is done; the 9.1 tier table now matches what the helper applies.
- **Loosenings:** none. The model change is a default; any role can still be set to any model, and every check runs the same on any model.

---

## Cycle 17 (Dec 21, 2026): six round-2 reviews, sorted and fixed (0.4.7)

Six outside reviews of 0.4.6 gave 59 distinct findings after merging duplicates: 22 to fix now, 10 that needed a decision, 19 for later and 8 that were false, already fixed or didn't reproduce. 25 of the claims were reproduced by script before any fix. Each confirmed hole has a regression test (23 in `Round2Tests`); 21 of them fail on 0.4.6's code, and the other 2 pin behaviour that was already right.

- **Forged task verdicts merged:** `cupid state merge` only checked the run verdict, so a hand-written `{"verdict": "PASS"}` for a task plus a valid run verdict merged. The merge now runs `check_verdict` on every task's latest verdict; superseded and stale count, invalid or not PASS blocks.
- **Roles writing each other's files:** Test could write `run.json` or `spec.md`, and Lead could rewrite `accept/`, `verdict/` and the helper's files and re-lock. Now Brain and Test each have a write allowlist inside the run, Lead can't touch the checks, verdicts or helper files during a run, and `role_of` only treats `js:`-prefixed agents as Cupid's roles (an agent merely named "test" was getting Test's rights).
- **Approvals recorded:** every spec freeze and every check re-lock needs `--approved "<the user's words>"`, stored in the lock and the run log.
- **Keep-only locks:** a lock of `keep` checks alone made red-first optional, and a vacuous check could pass. Now at least one `change` check is required unless the spec marks every criterion `(keep)`, and a `met` criterion whose check printed output must quote a line of that output (`proof`), which the helper finds in the raw `.out`.
- **Test rule fooled:** any changed test file satisfied "a test with every code change". Now the diff must add a test or assert line, and for Python the helper runs Work's tests: pass on Work's commit, fail on the task's start commit. `go.mod`, `Cargo.toml` and a `package.json` without a known runner no longer count as a test suite (Go and Rust false positives); `#[test]`, `Tests/`, `_test.rb` and `Test.php` now do.
- **Dead-code check fooled by a comment or string:** the word search counted any mention as a use. It now reads loads with `ast` (a name in its own body or a comment doesn't count; an import counts only in its own file), runs once on the final tree in the RUN evidence, and only a non-builtin decorator excuses a function.
- **Try budget:** `next_action` ignored extra tries the user granted, and a FAIL caused only by Work's report format burned one of the three tries. Both now go through one counter.
- **Format traps for weak models:** review lines accept `path:10-15`, backslashes and `./`; `files changed` tolerates spaces and backticks; dependency pins (`x==1.2`, `x>=1`) match `x`; `package.json` and `composer.json` are read as JSON; the touch list section tolerates a trailing note; a config-only touch list no longer has to reach a test.
- **Smaller ones:** the SPEC_GAP Brain step picks Haiku on a micro-spec run, `(manual)` is matched exactly, a worktree missing its branch or base in `run.json` is repaired, doctor says hooks are "not seen yet" instead of MISSING before the first edit, and the spec's role diagram no longer says Work and Test are Sonnet.
- **Decisions (the user asked for all of it, the picks were proposed with the sort):** unknown agents are kept out of the project and `.cupid/` while a run is active unless allowlisted (`allow_agents`, shown in doctor); checks on Windows run through Git Bash, never System32's `bash.exe`; a run-wide size flag beside the per-task ones; budgets stay flags; `ficent: keep <name>` excuses a name the check can't see, always shown to the user; MIT license.
- **Loosenings, each on purpose:** pure deletions and refactors that add no code lines no longer need a test change (forcing a test edit there produced busywork tests); blank lines no longer count toward the 40-line report cap; a report-format-only FAIL doesn't cost a try (the code passed; the report gets fixed on the next turn); `ficent: keep` lets Work excuse a name, but every keep reaches the user before the merge.
- **Not done here:** the proof quote is required only when a check printed something; Git Bash on Windows and the Python red-first run on Windows still need a live run; the 19 "later" items go into 0.4.8.
- **Test fix found on the way:** a test helper treated any report starting `commit: 0` as the deliberate fake one, so about one run in sixteen failed when a real commit hash began with 0.

---

## Cycle 18 (Dec 21, 2026): the round-2 "later" items and the round-1 leftovers (0.4.8)

The user asked for all of it, built in two releases; this is the second. 18 regression tests in `Round3Tests`; 17 fail on 0.4.7's code (the eighteenth pins the installed-layout lookup, which already worked at the usual depth).

- **The seal (round-1 leftover, the Bash channel):** moving the gate files out of the repo would have changed every reader and the worktree permissions. Instead the helper keeps the hashes of `spec.lock`, `accept.lock`, each evidence record, the FAIL locks and the granted extra tries in its own data folder, and `cupid verdict check` and `cupid state merge` refuse when the run folder disagrees. Fake evidence with a recomputed hash no longer passes. It detects, it doesn't prevent: a role that also rewrites the data folder still gets through, and the spec says so.
- **Check environment (round-1 leftover):** checks and setup get an allowlist of variables (paths, locale, proxies, certificates, common toolchain variables); `check_env` adds names, `*` restores everything. Doctor shows it.
- **Schema version and migrate:** `run.json` carries `schema_version: 1`; `cupid state migrate` upgrades runs step by step, and a newer run stops an older helper.
- **Rollback:** the merge records its commit; `cupid state rollback` reverts it with `git revert -m 1` on the user's `--approved` words. Never a reset.
- **Retention (L19):** `cupid tidy --older-than DAYS` lists finished runs, `--apply` moves them to the trash; temp files a killed process left (L15) are listed and trashed the same way. Opt-in, as decided.
- **Doctor:** a Claude Code version row (2.1.296 or newer, the version the spec already names for `autoCompactWindow`) and one "Next:" line (L8, L12). Codanna's Windows guide names `cargo install codanna --locked` (L9); the PowerShell installer's address wasn't confirmed, so doctor doesn't run it.
- **Cheaper hooks:** Lead's transcript is read from the byte where the last read stopped (L3); ancestry answers are cached within a call (L4); the launcher reads Python's version with `--version`, so each call starts Python once, not twice (L1, launcher half).
- **Smaller ones:** `cupid verdict fix` repairs only a verdict's types and spelling (L11); the installed layout is found by looking for Claude Code's `cache` folder among the parents (L6); a `--plugin-dir` copy shares one data folder between hooks and Bash (L5); a live lock holder keeps its lock up to 5 minutes on POSIX (L14); git paths come back as UTF-8 (L16); `node -e ";"` and `python -c "import sys"` are trivial checks (L7).
- **CI:** GitHub Actions runs the self-tests on Linux and Windows. The tests start the launcher through Git Bash on Windows, the way Claude Code runs hooks.
- **Skipped, with why:** merging the three PreToolUse hooks into one (L1) would change the five-hook design limit; the hook matcher's tool names (L10) are by design, and the helper's gates hold whatever the tool is called; wrapping Codanna's MCP server so a missing Codanna starts quietly (L18) would need bash or a fixed Python name to launch it, which isn't reliable on Windows, where Codanna works today; `claude.cmd` through `cmd /c` for tiny jobs (L17) puts prompt text through cmd's quoting and needs a live Windows test first. L2 (dead-code reads) and L13 (duplicate notes) were already handled in 0.4.7.
- **First real 0.4.7 run on Windows (run 012, all Haiku, $0.235, verified pass and merged by the helper), reported by the session that ran it:** Git Bash ran every check (the 0.4.7 Windows decision, now seen live). Four gaps, fixed here with tests: Work's own new tests were never run red-first, because the rule only ran in a project that already had tests, and this one didn't (inferred from the code; the PC session ran them on the old code by hand: 16 failed, 28 passed); they now run red-first whenever Work adds test code. Doctor now names the plugin version. `cupid tidy` kept listing stale worktrees and moved none: it now says why each one stays (uncommitted files are kept for a person to look at) and moves a folder git no longer tracks to the trash. context-mode cut `spec.md` on a read twice; Work and Test are told to read a cut contract again whole, since Cupid.js can't change context-mode. Still open: the SessionEnd hook is cancelled when a `claude -p` process exits (Claude Code's 1.5-second budget; SubagentStop already records Lead's tokens, so nothing is lost but the message).
- **First CI run on Windows:** 12 failures, all in the test setup (short temp paths, line endings in the public build, a PATH that hid bash, a shell-script fake for `claude.cmd`, the commit line run by cmd.exe, a system `core.autocrlf`). The fake `claude.cmd` now runs through the helper's tiny-job path on Windows, which is some evidence for L17, but only with a fixed prompt.
- **Loosenings:** none. `check_env: *` brings back the old behaviour only when the user sets it.

---

## Cycle 19 (Dec 22, 2026): what was left that needed no PC (0.4.9)

- **Run 012's gap, looked at again:** the 0.4.8 guess (the project had no tests) was wrong: run 012 started from run 009's code with 21 tests. Reading the code, the red-first run of Work's tests had no record anywhere: a pass added no problem and no line to the evidence. With 16 of Work's tests failing on the old code, the rule most likely ran and passed silently; the other possibility is that the helper's Python had no pytest (the PC's pytest may belong to another Python), which only adds a flag. Which one happened can't be told without that run's evidence. Both are covered now: the evidence records `work_tests` (the pytest summary on the old code and on Work's commit, `red_first: ok|failed`, or why it was skipped), `cupid verdict run` prints it, and pytest is also looked for on PATH. A test built like run 012 (an existing suite, Work's new tests partly passing on the old code) checks the record.
- **Site at phone width:** the browser here can't go below 500 px. At 500 px every section stacks to one column with nothing cut or scrolling sideways, and the CSS has no fixed width over 375 px outside a decorative glow that the page clips. 375 px itself is still unrendered.
- **"Hook cancelled":** in the public build the launcher answers SessionEnd in bash when the session is no run's Lead, the project has no `.cupid/`, or Cupid started the session; only a run's Lead still starts Python there, and may still be cancelled. The private build keeps going to Python, where SessionEnd files evo records.
- **Python 3.9:** runners no longer offer it, so CI runs vermin, which fails on anything newer than 3.9 in the helper; it reports 3.8 as the minimum today.
- **Still skipped:** merging the hooks (five-hook limit), a Codanna MCP wrapper (needs bash or a fixed Python name to start on Windows), `claude.cmd` quoting (needs the PC).
- **Loosenings:** none.

---

## Cycle 20 (Dec 22, 2026): GPT's review of 0.4.9, integrity hardening (0.4.10)

GPT scored 0.4.9 at 7.5 and traced three holes in the code without running them. Each was reproduced here by script before the fix, and each has a regression test that fails on 0.4.9 (5 in `Review3Tests`).

- **F01, the seal writable by the edit tools:** half real. Brain, Test and Work were already blocked (their hook allows only `.cupid/` or the worktree, and the data folder is neither), so the trace misread that branch. Lead wasn't: its hook counted the whole data folder as Cupid's own, so Lead could rewrite a seal with Write. Now nobody edits `seals/` with the edit tools, run or no run, and during a run Lead edits nothing in the data folder.
- **F02, red-first failing open:** real. The old-code checkout's result was ignored, so when git couldn't make it (a leftover folder was enough), Work's test failed to import, and that failure counted as "red": a vacuous test passed. Now a checkout that fails or isn't at the start commit is a BLOCKED problem, the temp folder is unique per run of the helper and cleaned first, every changed test-support file (`conftest.py`, fixtures, data under the test folders) goes onto the old code too, and only pytest's exit 1 or 2 counts as red (3 to 5 mean pytest itself had trouble or found nothing).
- **F03, a README mention as a use:** real. `.md` and `.txt` counted in the dead-code word search. Documentation no longer counts; config and entry points (toml, cfg, ini, json, yaml, sh) still do.
- **Approvals:** GPT's point stands and is now in the spec in plain words: the helper records the user's words, it can't prove a person typed them. Not new; it's the known Bash limit.
- **Loosenings:** none.

---

## Cycle 21 (Dec 22, 2026): dishonest agents (0.4.11)

GPT's CouncilFlow review asked for tests that play a dishonest agent, not only an honest one. The user wants Cupid.js past CouncilFlow's 8.7.

- **`AdversarialTests`:** 11 tests, each a role trying to make the helper accept unearned work: Bash writes to the locks, evidence, verdicts or seal; edit-tool writes to them; writing out of the worktree through a link; committing a link out of the project; a forged PASS; rewritten evidence with a recomputed hash; checks edited after the lock; code changed after the verdict; a check that edits the code; FAIL rewritten as PASS; re-locking or skipping without the user. Each asserts prevented or detected.
- **Bash guard:** role-scope now also gets Bash calls (still five hook commands, one more matcher). During a run it refuses a write to a helper-owned file or the seal; with no run the launcher answers in bash, so ordinary Bash calls cost nothing. Best effort by design: a shell can't be parsed reliably. Reads, `2>/dev/null` and `python -c` that only reads stay allowed, because a false refusal stalls a weak model.
- **Links:** the evidence run refuses a committed symbolic link that points out of the project.
- **`docs/threat-model.md`:** who is trusted, every attack with prevented, detected or open, and the test that plays it.
- **The user's decisions on the gap list:** no separate trusted process for the seal (setup ease); yes to approvals that must match a real user message (a sixth hook); yes to a fresh Lead per step after a per-stage token measurement on the PC; yes to Claude Code's sandbox as an opt-in setting until a PC test proves it.
- **Loosenings:** none.

---

## Cycle 22 (Dec 22, 2026): approvals checked against the user's own messages (0.4.12)

Every reviewer flagged that `--approved` was a string any role could type. The user chose a sixth hook to fix it.

- **`user-prompt` (UserPromptSubmit):** keeps the user's last 100 messages, normalised, in the data folder, only for a project that already has `.cupid/`; elsewhere the launcher answers without Python. Nobody edits that record with the edit tools or Bash during a run.
- **The check:** every `--approved` (except `cupid state trust add`, often typed in a terminal) must appear in one of the user's messages from the last 24 hours, ignoring case, quotes and extra spaces. No record at all means the hook never ran here (an older Claude Code), so the approval is allowed and logged as unchecked; once a run has seen the record (it's noted in the seal), a missing record is refused.
- **Lead:** told to copy the user's words, not summarise them, since a paraphrase is now refused.
- **Limits, stated:** this proves the user wrote those words, not that they meant this step. The five-hook rule in CLAUDE.md is now six, by the user's decision.
- **Loosenings:** none.

## Cycle 23 (Dec 22, 2026): measure before changing Lead, and the sandbox as an option (0.4.13)

The user said yes to a fresh Lead per step, but only after a per-stage token measurement on a real install, and yes to Claude Code's sandbox, but opt-in and off until a real test.

- **Tokens per stage:** Lead's tokens are now recorded at every Cupid role stop (the old every-few-stops throttle is gone), each as a point in `lead-timeline.json` with the role and step. `cupid state tokens [run]` shows tokens per role and Lead's tokens per stage. `tokens.json` keeps its shape, because the cache nudge and the recap read it.
- **Fresh Lead per step, designed, not built:** if the per-stage numbers show Lead's later stages costing far more than its first (a long context re-read on every turn), the change is that Lead hands each step to a fresh session started from `state.md`, the run files and `cupid state next`, which already hold everything a step needs. If they don't, it isn't built. The default doesn't change before the numbers.
- **Agent ficent handoffs (the user's idea):** a `handoff_format` setting (Auto, English, YAML, JSON) for Work's report, parsed tolerantly into one canonical form. Auto is today's behaviour. No invented compact language, since a weak model slips on a format it has never seen. Which format costs the fewest tokens with no drop in passes is measured on a real install before Auto changes.
- **Sandbox, opt-in:** found in Claude Code's docs while designing it: the sandbox doesn't run on native Windows (the user's PC is native Windows, so the test needs WSL2), and it covers the whole session, subagents included, so it can't be scoped to Test and the checks alone. Hooks run outside it, so Cupid's guards still work. Doctor checks it and preflight refuses a run when it's on but not set up (Cupid's data folder must be writable for the seal). Doctor never edits Claude Code's settings.
- **Loosenings:** none.

## Cycle 24 (Dec 22, 2026): the helper split into modules, no behaviour change (0.4.14)

Every reviewer counted a 3,800-line `cupid_cli.py` against maintainability.

- **Split:** `cupid lock`, the ficent code checks and `cupid verdict` moved to `cupid_verdict.py` (about 1,500 lines), the hook handlers to `cupid_hooks.py` (about 380). `cupid_cli.py` keeps the entry point, paths, run state, `cupid state`, the seal, tidy, local, approvals and the HOOKS table (about 2,100). Still one `cupid` command and five helpers.
- **How:** the moved code is unchanged apart from `_ARGS` (below); each new module imports what it uses from `cupid_cli` by name, and `cupid_cli` imports them back after the code they depend on, so every `cupid_cli.<name>` still works. Run as a script, `cupid_cli` registers itself under its module name first, so the doctor and the new modules share one copy of its state instead of loading a second one (they used to load a second one; nothing depended on it). `_ARGS`, the one global `main()` reassigns, is read at call time.
- **Role text, trimmed where it was never used (the user's "agent ficent" idea):** the ficent checklist that Brain, Work and Test all load lost the lines no role acts on: which roles are resumed (Lead's job, already in /js:exec), "one number decides" (a design note) and how context-mode works inside (kept as one line: let it hold big output). 465 words to 384, read by every role start. Lead's and /js:exec's texts were compared sentence by sentence and share nothing to cut; deeper cuts, like sending each role only its part of the spec, wait for the per-format and per-stage token runs on a real install, since a blind cut can cost passes.
- **Checks:** the 198 self-tests pass unchanged, except one that copied only `cupid_cli.py` into a fake install, which now copies every module.
- **Loosenings:** none.

## Cycle 25 (Dec 22, 2026): the explainer page leaves the repo and catches up with 0.4.14

The user asked for the page not to live in the repo at all.

- **Where:** `site/` is gone from the repo; git history still has it, since nothing was rewritten. Its source is kept outside the repo and deployed to the same Cloudflare Pages project directly, so cupidjs.pages.dev didn't change address. Automatic deploys and preview builds from this repo are switched off in Pages, so a push no longer touches the page. The new page went live before the folder was removed.
- **Content:** the page now covers the approval check, the Bash guard and threat model, tokens per stage, report formats, the opt-in sandbox (macOS, Linux and WSL2 only, untried on a live run, so off by default) and CI on three systems, and links the quickstart and changelog. The README says which versions had live runs (0.4.3 to 0.4.7) and that everything since is tested in CI only, and no longer says the hooks ignore Bash.
- **Loosenings:** none.

## Cycle 26 (Dec 22, 2026): every subagent kept off the seal and the messages (0.4.16)

An outside review of 0.4.15 (8/10, the three earlier findings confirmed fixed) found F04: role-scope returned early for any agent that isn't one of Cupid's roles, so a general-purpose or user-made subagent could Write to the seal or to the record of the user's messages, and plant words that `--approved` would then accept. Reproduced: four new tests fail on 0.4.15.

- **The fix:** role-scope checks the data folder for every subagent before it looks at the role: the seal and the messages at any time, the whole data folder during a run (as for Lead), and for a Cupid role always. Main-edit still lets subagent events through, because role-scope sees the same calls.
- **Found while there:** Brain and Test could write the project's `.cupid/settings.json` (and so allow another agent or widen the check environment) and `.cupid/state.json`. Roles now write only their own run files, and Test a /js:read report.
- **Bash:** the guard used to sleep outside a run. Now a command that writes the seal or the messages, named by its full path (as is, with `~` or `$HOME`), is refused at any time; the launcher still answers without Python when a command names neither. Loose matches like `/prompts/` were dropped, so a project's own `prompts/` folder is never mistaken for Cupid's.
- **Limits, stated:** shell parsing stays best effort; a write through a variable or a computed path still gets through and is caught later only for the seal (its hashes), not for the messages record.
- **Loosenings:** none.

## Cycle 27 (Dec 22, 2026): approvals as a question and its answer; the Bash guard's gaps made into tests (0.4.17)

An outside review of 0.4.16 (8.5/10, F04 confirmed closed) advised no new features and an adversarial look at the Bash guard and the approval lifecycle. Testing the approval check directly showed it weaker than the review described: it asked only whether the quote appeared somewhere in the user's messages of the last day, so "do not ship it" approved "ship it", "look at the token count" approved "ok" (inside "look" and "token"), "don't merge yet" approved "merge", and one "yes" worked three times for anything. Reproduced: 11 new tests fail on 0.4.16.

- **The question first:** a command that needs a yes (`lock spec`, `lock checks --force`, `lock touch <path>`, `verdict run <task> --extra-try`, `state init --resume <run>`, `state rollback <run>`, `state doctor install <name>`), run without one, records the question with its target and run, beside the record of messages in the data folder. The command already refused there, so Lead's habit doesn't change: run it, ask, run it again with the reply. Order comes from the record (the question stores the newest message's hash), not the clock, which is only to the second.
- **The answer:** only a message after the question answers it. The quote must be whole words of it, and the whole message is what's judged: a yes word, no no-word, no question mark, at most 25 words. Word lists in English and Indonesian, since the user may answer in either; "Save for later" counts because it's how /js:think's last question is answered and both answers freeze. Used once, for that action only, and only when the command succeeds (a freeze refused for the spec's shape keeps the yes). Words from before the question get one honest refusal: the question is recorded then and Lead asks again in one line. Strict on purpose: a weak Lead can't argue a half-yes through, and the cost of a false refusal is one more question.
- **The record's hash:** each line carries a hash of itself and the line before; the newest goes into the run's seal. A hand-added or dropped line stops every approval; the hook starts a fresh record at the user's next message, so the fix is asking again. Lines from before 0.4.17 carry no hash and never answer a question.
- **Bash:** a command that names the seal or message folders and redirects anywhere is now refused, which closes `cd <folder> && echo >> x` and a variable that holds the folder (both got through on 0.4.16). The gaps that remain (a computed path, a script file, a base64-decoded command, a path assembled inside Python) are self-tests that pass while open, plus one that forges the record, its chain and the seal's hash together and gets through. Only a seal kept out of the agents' reach closes that, and the user chose not to build one.
- **Not done:** trust add stays unchecked (it often runs in a terminal before `.cupid/` exists); a yes can't be tied to one of two questions asked at once; word lists can't read every way of saying yes.
- **Loosenings:** none. The approval rule is stricter; the one new allowance ("later" isn't a no-word) is bounded by needing a recorded question and a yes word. (Closed in cycle 28.)

## Cycle 28 (Dec 22, 2026): a deferral never approves (0.4.18)

Checking 0.4.17 showed the one allowance it made: with "later" out of the no-words so "Save for later" could answer /js:think, "ok later", "do it later", "ok nanti" and "ok nanti saja ya" all read as a yes. Reproduced: the new tests fail on 0.4.17.

- **The fix:** deferral words (later, tomorrow, tonight, soon, nanti, besok, lusa, ntar) make a message not a yes, for every action. For the spec freeze alone, the option's own wording ("save for later", "save it for later", "simpan untuk nanti") reads as a yes, and "save" or "simpan" count as yes words there and nowhere else. So "save for later" no longer approves a touch-list widening, and "save for later, do it tomorrow" is still refused.
- **Loosenings:** none.

## Cycle 29 (Dec 22, 2026): the round-4 reviews' ten small holes (0.4.19)

Four outside reviews (Gemini, Grok, DeepSeek, GPT) were sorted and replayed against 0.4.17; the user said yes to fixing section A, ten items, and again chose not to build a seal service. Each item was reproduced as a failing test first; all ten reproduced.

- **A fake data folder (1):** `CUPID_DATA_DIR=/tmp/fake cupid ...` made the helper read a fake seal and no record of messages, so approvals went unchecked. Two layers: the Bash guard refuses `CUPID_*` and `CLAUDE_PLUGIN_DATA` assignments, and HOME, PATH or the profile folder changed in a command that runs the helper; and the data folder gets a random `data-id`, recorded in each run, so a run seen through another folder is refused before anything else runs. The variable still works for the self-tests, which set it from the start, and for `--plugin-dir` development and hooks, which never set it mid-run. Doctor, settings, paths and trust still answer, so the user can see what's wrong.
- **The helper shortcut (2, 3):** one plain helper call skipped the guard; a second command on a new line, or any program named `cupid`, rode along. The shortcut is one line now, and a `cupid` with a path must resolve to the installed launcher.
- **Global settings (4):** outside a run, Lead, any subagent or Bash could edit the data folder's `settings.json`, whose `home` moves the seal and the record. `settings.json`, `config.json`, the skills registry and `data-id` are the helper's at all times; the launcher now hands Bash calls that mention them, `CUPID_`, `CLAUDE_PLUGIN` or a helper call to Python even outside a run.
- **Spellings (5, 6):** `perl -pi`, `awk -i inplace` count as writes; paths are matched lower case in every spelling (`/c/...`, `/mnt/c/...`, `%USERPROFILE%`, `$USERPROFILE`, `~`, `$HOME`); quoted redirect targets with spaces are read whole.
- **Skip (7), touch list (8):** `cupid state skip` joins the question-and-yes approvals; `cupid lock touch` writes its hash into the seal, and a re-freeze clears it there too.
- **Checks that prove nothing (9, 10):** a keep check is allowed only where the spec marks `(keep)`, and must fail in an empty folder beside the worktree. Each change check runs again on a throwaway checkout of the base with a comment appended to a touch-list file of a known kind (or a new `.cupid-probe`), committed with hooks off, and must still fail. No setup there, so the extra run costs one checkout and one run of the change checks, and a check that needs packages fails there rather than being refused. Honest checks beside every refusal test lock as before.
- **Not done:** the seal service (the user's call); computed paths and scripts in Bash; moving the home needs no yes; a check can escape the empty folder with `cd`.
- **Loosenings:** none.

## Cycle 30 (Dec 22, 2026): JavaScript red-first, a yes to move the home, no warnings (0.4.20)

Next on the standing go-ahead after 0.4.19: two of the open items it listed, and one warning found while checking it.

- **JavaScript red-first:** Work's tests were run on the old code for Python only (flagged otherwise). Now JS tests are too, with the project's own runner and nothing installed: vitest, jest or mocha from the worktree's `node_modules/.bin` when `package.json` names it (in its dependencies or its `test` script), else `node --test` for plain JavaScript; TypeScript and JSX need vitest or jest. The old-code checkout has no `node_modules`, so it borrows the worktree's through a symlink (a junction on Windows, which needs no privilege), removed before the checkout, never deleted through. A bare module name the run can't find is an environment gap and only a flag; a relative or absolute path the old code lacks is red. "No tests found" and a timeout aren't red. `CI=1` keeps runners from waiting or watching. Real cases run with `node --test` in CI on Linux, Windows and macOS; jest and vitest are covered by the runner choice only, since nothing gets installed.
- **Home move:** `cupid state settings set home` moves the seal and the record of messages, so it joins the question-and-yes approvals; the rest of /js:doctor's settings don't.
- **Warning:** a backslash in a docstring of `cupid_hooks.py` gave a SyntaxWarning on newer Python, printed the first time a hook loaded. Fixed, and a self-test compiles every source file with warnings as errors, on every CI system.
- **Loosenings:** none.


## Cycle 31 (Dec 22, 2026): /js:doctor like Claude Code's /config (0.5.0)

The user ran /js:doctor on 0.4.20 on their PC and got a wall of text ("is it supposed to be look like this?"), then sent a photo of Claude Code's /config: "make it like claude code". Their screenshot also showed two faults: opened in a folder of projects, doctor offered to trust the whole folder, and the hooks row left out the hook that hadn't fired.

- **The pane:** a Claude Code mod in the plugin (`hooks/hooks.json` names `doctor-pane.js` under `modules`, beside the six hooks). It catches the `command.run` of `js:doctor` only for origin `composer` (the user's own Enter) with nothing after the name, opens a pane, and answers with nothing, so no model turn runs. Five tabs, one row per item, a status word in color (never color alone), the selected row's long text at the bottom, its own keys (arrows, Tab, 1 to 5, Enter, Esc; Esc closes or leaves the model picker). Data is `cupid state doctor --json`; Python is found as the launcher finds it (python3, python, `py -3`), so Windows doesn't need Bash for the pane.
- **What it may change:** models per role, Auto-Adapt, the compressor and the handoff format, through `cupid state settings set`, saved where the current value comes from. Sandbox, check env and other agents are shown only. Trust, home, installs and skips are explained only: the pane has no way to run them, so neither an agent, another mod nor a stray key can approve through it. Its code is read by a self-test for `prompt.submit`, `--approved` and any helper command beyond the two it uses.
- **Why not more:** `$.config` rows in Claude Code's own /config were possible but would be a second store of the same settings. A backup command name (Claude Code refuses a mod command called `doctor`, a built-in) was left out to keep one name; if a real install shows that a plugin skill's command doesn't raise `command.run`, that is the fallback.
- **The text doctor:** same five sections, problems first (broken, the trusted folder, missing, hooks not seen), short aligned rows under 90 columns, the long fixes numbered once at the end (a tool missing from Health and Tools shares one fix). Each health row gained `value` (the short text) and `step` (for the Next line); `detail` and `fix` stay whole in the JSON.
- **The two faults:** a folder that isn't in a git repo but holds projects (trusted ones first, then git repos) gets "doesn't look like a project" and the project to open, never a trust command. The hooks row lists every hook in `HOOKS`, an unseen one as "not seen yet", with a note that user-prompt fires only in a project with `.cupid/` (the launcher skips Python elsewhere).
- **Verified:** failing tests first for the layout, the hooks row and the parent folder; the pane's logic run in Node with a stand-in for Claude Code against the real helper (`tools/doctor_pane_test.mjs`, in CI where node is): who opens it, each tab's rows, the keys, the picker, that Health, Tools and Folders run nothing, narrow widths. `claude plugin validate` lists the module's hooks and calls.
- **Not verified:** Claude Code drawing the pane. Mods are turned off by policy in the cloud session that built it (`claude plugin test` refuses there), so there was no terminal capture; the first real look is on the user's PC. Whether `command.run` fires for a plugin skill's `/js:doctor` comes from the API's types, not a run.
- **Loosenings:** none.

## Cycle 32 (Dec 22, 2026): updates without installing again (0.5.1)

The user asked: "how do we make cupid.js auto update? i don't think people need to redownload everytime we update".

- **What Claude Code does (its plugin loading docs, read today):** it refreshes a marketplace and updates its plugins a random few minutes after the first message of an interactive session, but only for marketplaces with auto-update on, which is off by default for ours and can't be turned on from `marketplace.json`. The user switches it on once in `/plugin` > Marketplaces. A new copy arrives only when `version` changes (we bump it every release). The new copy loads at the next start or `/reload-plugins`; until then hooks keep the old path. The old version folder stays at least 14 days, and longer while a session uses it. `data/<plugin-id>/` is kept across updates.
- **Built:** the switch and the manual update in README and the quickstart; a read-only "auto-update" row in doctor's Settings (text and pane) that follows Claude Code's own order (settings entry, then `known_marketplaces.json`, then off; the environment switches) and gives the steps when it's off.
- **A run across an update (the check the coordinator asked for):** a test installs two copies the way Claude Code lays them out, starts a run on the first (spec frozen, checks locked, Work's fix committed), switches to the second and finishes: verdicts, run verdict and merge pass, the seal holds. It already worked before any change, because nothing a run keeps depends on the version folder: the run lives in the project, the seal and the record of messages in the data folder, whose path comes from the plugin id. Added: `run.json` records `cupid_version`, `cupid state next` carries a one-line note for Lead to pass on, the newer-schema refusal names `/reload-plugins`, and the test checks that the old copy's full path in Bash is refused with the new path named while `cupid` on the PATH passes.
- **A Windows race (found by this PR's CI):** the twelve-hooks token test lost one entry on both Windows jobs. Windows refuses to create a file that another process is still deleting, with PermissionError rather than FileExistsError, so the lock loop crashed the hook. The loop now waits on both, and an unreadable lock no longer skips the deadline check (a folder nobody may write in gives up after `LOCK_WAIT`, never spins). A unit test plays both; the parallel test runs on Windows CI.
- **Not verified:** a real auto-update on a real install (the timing, `/reload-plugins` refreshing the Bash PATH). If the PATH kept the old `bin/` after a reload, an older helper would carry the run on; with the same run format that works, and a newer format is refused with the reload step.
- **Loosenings:** none.

## Cycle 33 (Dec 22, 2026): the doctor pane outside the terminal (0.5.2)

The user's first real look at the 0.5.0 pane: "i cannot control it via here but its wroking on claude code cli". In the Claude desktop app's Code tab it drew fine (tabs, rows, the detail area) but nothing responded.

- **Why:** the pane took all input through `ui.key`, which Claude Code raises only in the terminal (its type declarations: "Fires in the terminal for a key pressed at the prompt, in a Pane or in the band"), and drew only Box and Text. Outside the terminal there was nothing to press.
- **Fix:** the render hook reads `e.surface`. The terminal keeps exactly the 0.5.0 tree and keys (a test checks it has no controls). Every other surface (`desktop`, `vscode`, `mobile`) gets a second tree: each tab a Button (`tab-<name>`), each row a Button that selects it (`row-<tab>-<n>`), an on/off setting a Button (`set-<key>`) and a model or the handoff format a Select (`set-<key>`), all with their own keys. They call the same `save()` the keys do, for the same settings. The hint line there names no keys.
- **Safety, rechecked:** the only `set-` controls are the four model roles on Models and auto-adapt, compress and handoff format on Settings; Health, Tools and Folders have none. The test presses every Button on those three tabs and checks that no helper command runs, then checks every command the pane ran against the two allowed shapes. Claude Code gives another mod no method to press a mod's buttons; a mod can watch presses (`ui.press`), which tell it nothing it can use.
- **The guard against a repeat:** the test fails when, outside the terminal, a tab or a row isn't a Button or a changeable value isn't a Button or a Select, so no action can exist only as a key again.
- **Not verified:** how the desktop app lays out a Button with Text children beside a Select in a row, and whether a plain Button draws as a tab the way the terminal's inverse text did; the user's next look in the app is the check.
- **Loosenings:** none.

## Cycle 34 (Dec 22, 2026): docs and website brought to the current state (0.5.3)

The user: "okay update .md and website to current state". Every claim in the repo's Markdown was checked against the code on main, not only version numbers.

- **Wrong and fixed:** the spec's approvals paragraph still led with the 0.4.12 rule (words found in any recent message) before the 0.4.17 one; it now states the current rule once, with the full list of commands that need a yes (spec freeze, forced re-lock, touch widening, extra try, resume, skip, rollback, install, home move) and trust add as the unchecked exception. The README, the spec's Bash guard paragraph and the architecture page said Bash writes were refused only during a run; since 0.4.16 and 0.4.19 the seal, the record of messages and the global settings are guarded at all times. The README's ficent list said only Python tests run red-first (JavaScript since 0.4.20). Spec stage 2 said live runs passed on 0.4.3 to 0.4.5 (0.4.7's run 012 passed too). The spec's folder tree missed `doctor/`, the mod and the data folder's seals, prompts, settings and data-id. The doctor skill said the pane opens only in a terminal.
- **Added:** the doctor pane and the mod in the architecture page, a spec stage row for the pane with what's been seen live, the status line naming what's CI-only.
- **Shipped with it:** the held fix from cycle 33's review: a saved model outside the pane's list shows as itself in the desktop app.
- **Website:** updated outside the repo (by the user's choice) to the same state and deployed directly to the Pages project.
- **Loosenings:** none.

## Cycle 35 (Dec 22, 2026): ficent as Cupid's own answer to Ponytail (0.6.0)

The user asked whether Cupid had "invented our own ponytails yet" and said yes to closing the two gaps: ficent checked the result but gave Work one line on how to write less, and the dead-code check read only Python.

- **Write less, before the code:** Work's packet gets Cupid's own four questions, in an order a weak model can follow: does a criterion need it, is it already in the project (Codanna), does the standard library or a `deps.txt` package do it, the smallest change that passes. The guard is part of the line: input checks, error handling and security the criteria need stay. It lives in the packet, not the role file, so turning it off removes it completely, which an A/B needs. About 70 tokens a packet; the line has a test that keeps it under 320 characters and its order and guard intact.
- **Checked where it can be:** step 1 by the dead-code block and the size flag, step 3 by the `deps.txt` block, step 4 by the size flag, and step 2 by a new flag: a function the diff adds whose body repeats one already in the project (Python by parsed body without the docstring, JS/TS by text without whitespace; under 3 lines and test files left out). A flag, not a block, because a copy can be on purpose. Stand-ins for the standard library and the guard stay advice; the locked checks prove the criteria.
- **JavaScript and TypeScript dead code without a parser:** the helper stays standard library only, so the Python rule is turned round. A name blocks only where nothing can reach it: a module file, not exported, written once in the whole file with comments and strings included (module paths in `from`/`require` aside), no `eval`/`new Function`/`with`, not a test, and a clean scan of the file's comments and strings, from which the definitions are read (so `function x()` in a template string isn't one). Everything else flags. Exports nothing uses are flagged, except framework entry files, `package.json` entry points, default exports and framework names. `declare` blocks, `.d.ts`, decorated classes, minified, generated and build folders are left out.
- **False positives first:** the tests cover JSX and type-only uses, every export form, entry files, template strings, dynamic strings, comments, `eval`, classic scripts, tests, ambient declarations, decorators, overloads and JSX text that breaks the scan, before the cases that must block. Mutating the check (blocking without the module or clean-scan guards, reading definitions from the raw text, dropping the ambient skip or the path stripping) makes them fail.
- **Ponytail:** stays an optional extra. Where it differs from Work's role file or packet, those win, and Ponytail may only make the code plainer.
- **Measuring:** `write_less` is fixed in `run.json` at the start; `cupid state compare <run> <run>` shows setting, run verdict, tries, code lines and tokens side by side; `docs/ab-write-less.md` is the procedure. Not run: the A/B needs the user's PC and yes, so no effect is claimed.
- **Also fixed:** Work's role file said the helper ran only Python tests both ways; JavaScript too since 0.4.20.
- **Loosenings:** none.

## Cycle 36 (Dec 22, 2026): seven faults from real use (0.6.1)

The user built a small app with 0.6.0 (clip-drop: a Node uploader, an OBS Lua script and a static page) and pasted two Claude reviews of those runs. Each point was checked against the code before anything changed, and the user said yes to all seven fixes. What it kept: Test locks the checks first, Work never grades itself, and the end-of-run review found a real bug.

- **Lead's tokens covered the whole chat.** The hooks read Lead's transcript from its first line, so a run's Lead number held everything said before it and every earlier run in the same chat (reproduced). `run.json` now keeps the run's open windows: start to end, plus each resume to its end. A transcript message counts only when its timestamp falls inside a window; one with no timestamp still counts. The token cache gets a version, so a 0.6.0 cache holding the whole chat is thrown away. Runs from before keep one window from their start.
- **/js:install couldn't copy the skill during a run.** The guard refused Lead's `cp` into the store's quarantine, by design (reproduced). The helper now does the writes: `--fetch` copies a folder or clones a git source (without `.git`) into `_incoming/` and lists scripts and risky lines; `--adopt` moves it in unedited with Cupid's adapter, only on the user's recorded yes, and registers it. The guard is unchanged. Testing it found a bug before release: adopt called the registration with `--adopt` still set and re-entered itself.
- **Codanna read a parent folder's index.** Codanna looks for `.codanna` up through parent folders, and clip-drop had no index of its own, so it got one built for other files (seen in the review). Preflight and doctor now want the project's own index and give `codanna init`, then `codanna index .`; skipping Codanna, on the user's yes, waives it. The connect failures are only inferred to come from two chats serving one index, so doctor names that as a possible cause, not a fact.
- **`skills read: skills/ui-shots` failed.** The packet shows skills by path and the report was matched by bare name. Names are now compared after stripping quotes, backticks, the folder and `/SKILL.md`; a wrong name still fails.
- **A task with only manual criteria could never pass**, but the lock let it through, so a run reached Test and stopped there. The spec check refuses it with what to do instead.
- **"Verified" said more than the run showed.** A passed run's check now says "checks passed" and names the manual criteria and changed code that no check names and Cupid doesn't parse (the Lua file nobody loaded; shell scripts too). The evidence run flags that code. The `ok` boolean and what it means are unchanged.
- **The user typed every mode command.** `disable-model-invocation` came off /js:think and /js:exec. Their descriptions let Claude start one only on the user's command or right after their yes, and the spec lock stays the gate. Think goes on into exec itself on "execute now". Lead suggests a new chat per run and /js:exec straight away for a one-task fix. No lighter mode and no skipped steps.
- **Seven tests failed on the user's PC, not in CI** (unchanged 0.6.0, Windows, Python 3.12, cp1252). Two were test problems on a machine without the right to make symlinks: they now skip with that reason, and a Windows-only test covers the same guard with a junction. Two more (context-mode expected missing) saw the PC's real Claude Code plugins: every test now gets its own empty Claude Code config folder. Three were decoding: the tests read UTF-8 as cp1252. Looking for the same in the shipped code found a real one: the helper read hook events from stdin, and printed, in the system encoding, so on that PC a reply with an emoji was misread (a yes in emoji didn't count) and printing a character cp1252 lacks would crash. Every stream is now UTF-8, and five git calls read their output as UTF-8. Tested by running the helper with `PYTHONIOENCODING=cp1252`.
- **Ponytail showed as missing although installed,** because doctor looked only in Cupid's own skill store. A Claude Code plugin counts now. What OK promises: Claude Code offers a plugin's skills in every session, Work's included (inference, not checked on a real install); Cupid doesn't put it in Work's packet unless it's also added with /js:install, and the row says so.
- **Not in this release:** skipping re-judging of unchanged tasks, which changes what a verdict covers and gets its own cycle. The reviews' setup cost (all the README steps a user still had to do by hand) leads to 0.7.0.
- **Tested:** 17 new self-tests (one runs only on Windows), each failing with its fix reverted where tried (windows, manual-only), plus the old tests updated for the new wording. Not tested on a real install: token numbers from a real chat, Codanna on Windows, /js:install from a real source, Claude starting a mode after a yes.
- **Loosenings:** none. Claude starting a mode is gated by the user's yes, and the install's yes is recorded like every other.

## Cycle 37 (Dec 22, 2026): built isn't set up (0.7.0)

After clip-drop passed every check and merged, the user still had a README of setup to do by hand: a Google Cloud project, an API key, GitHub Pages, OBS settings, a sign-in. Their words: "its literally just me doing it still baby sitting ... WHY do i have to do this?" Cupid treated "the code passes its checks" as finished, nothing covered getting the result running, and the cost was never shown before the spec was frozen. The user said yes to both fixes, and to the flow below before it was built.

- **Setup cost before the yes:** `## Setup` joins the required spec sections. It holds `none` or steps tagged `[claude]` or `[you]`, the real try last (`[you, try]`, or `[claude, try]` with a `(check: <command>)`), and an optional `Simpler:` line. Every rule is mechanical so a weak model is held to it: a missing section, a line that isn't a step, no real try or one that isn't last, Claude's try without a check, files on a user's step, paths outside the repo and a step that looks like a secret are all refused at the lock. Lead shows the setup beside the criteria in both the think freeze and the micro-spec yes.
- **A stage, not a new mechanism:** setup lives in /js:exec after finalize and before the summary, so I6 still holds and nothing runs outside /js:exec. `cupid state next` asks once, then hands out one step at a time; `cupid state setup [show|start|later|done <n>]` records each. Starting needs the user's recorded yes like every other approval, and so does each of their steps. Their reply to a step's question may be "done" or "it works" as well as a yes; a no-word ("didn't") still refuses.
- **The guard stays strict:** Lead still can't edit project code during a run. The one opening is the file list a `[claude]` step names, and only while that step is the current one, after the merge. The summary names those files as not judged by Test. A step that needs a code change belongs in `## What`, not in setup.
- **Recorded without a typed verdict:** the run counts as set up only when the real try is recorded: the user's own reply to its question, or the helper running Claude's check (exit 0, output kept in `setup/`). Being set up is read from that record alone, so no other state can claim it; a mutation that drops it fails the tests.
- **Honest when nobody answers:** the setup line has five readings: nobody asked yet, asked with no answer, later, k of n done, and worked for real. Summary and recap use it word for word, so a run ended while the user was quiet says "built, not set up yet: you were asked ... and haven't answered". Resuming the run brings setup back.
- **Secrets:** a note that looks like a key, token or password is refused, and so is a spec step; keys go only into the user's own config folders. A browser key that's public by design can still go in a file the step names.
- **Cost:** `none` adds no step and no question. One `cupid state next` reads the spec once more after the merge.
- **Tested:** 7 new self-tests: the lock refusals, the shape rules, the freeze question, `none` going straight to the summary, a whole setup in order (guarded edit, secret note, the user's no and yes, the recap), the never-answered and later endings across resumes, and Claude's check failing then passing. Not run on a real install: a real setup like clip-drop's.
- **Loosenings:** one, scoped: during a Claude setup step, Lead may edit the files that step names, after the merge, with the user's yes to start setup. Everything else in the guard is unchanged.

## Cycle 38 (Dec 22, 2026): read and doctor after a yes (0.7.1)

The user said yes to letting Claude start /js:read and /js:doctor after their yes, as think and exec can since cycle 36. /js:install and /js:evo stay typed only.

- **What changed:** `disable-model-invocation` came off both. Their descriptions allow a start only on the typed command or right after the user's yes, never on Claude's own.
- **Nothing reachable from doctor gets easier:** trust, installs, moving the home, skips and settings are gated in the helper (`--approved` with a recorded question, or the user's words for trust add), not by who started the skill, so starting doctor reaches nothing a Bash call couldn't already. The skill adds one rule: a yes to start doctor is a yes to look, never to a change. Trust add is still checked less strictly than the rest (a known limit since 0.4.17), and that is unchanged.
- **Tested:** the skills test now holds read and doctor to the startable rules, install and evo to typed only, and doctor to the look-only rule.
- **Loosenings:** none to any gate. Who may start two read-only modes widened, on the user's yes.

## Cycle 39 (Dec 23, 2026): asking less (0.7.2)

The user asked why Cupid.js keeps asking for input. Reading parts of two real runs (win-picker, clip-drop) against the code found three causes, and the user added that Lead itself should handle this better.

- **One change, two yeses:** a mid-run spec revision needed a yes for `cupid lock spec` and another for `cupid lock checks --force`, for the same change. Now the re-lock needs no second yes when the spec was frozen again after the checks were locked: `run.json` records which freeze the checks serve (`accept_spec_at`), and the re-lock logs the yes that froze the revised spec. A re-lock with no new freeze still asks.
- **Normal answers refused:** any "later" or "but" anywhere refused a yes ("keep everything, hotkey can be change later, freeze then start" was refused for "later"; reproduced on 0.7.1). The check now reads clauses: a later-word counts as a side remark only in a clause of its own with no yes word and at least two other words. Still refused: every no-word ("no", "wait", "don't", "jangan", "tunggu"), a condition ("except", "unless", "instead", "without", "kecuali"), anything after "but"/"tapi" that isn't such a side remark ("yes but rename it first"), a deferred yes ("ok later", "yes, later", "gas lusa", "ship it tomorrow"). The 0.4.17 and 0.4.18 tests pass unchanged.
- **Questions one at a time:** a spent answer was spent for everything. Now one reply can answer every question put to the user together (no message of theirs between the questions being recorded), never the same question twice, never a question asked after one it answered. Lead's skill says to put waiting questions in one numbered message.
- **Asking before a clean merge:** the skill only asks when flags are listed, but nothing said plainly not to ask otherwise. `cupid state next` now says "no question for the user" for a clean merge, and the lead and exec skills say a clean run merges without asking.
- **Lead stopping for mechanical steps:** a new "Asking less" section lists what Lead does itself (steps and fixes the helper names, retries inside the budget, a lost role started again, the covered re-lock) and what is the user's (what a helper says needs a yes, a real choice).
- **Weaker:** a side remark can quietly narrow a yes (a later-word clause is taken as a remark, not a condition), and one plain yes answers every question asked together even if the user meant one. Both are in the threat model. Everything that needs a yes still needs one.
- **Tested:** 5 new self-tests, each failing with its rule reverted (relock cover, questions together, the spent-answer rule, side remarks, deferred yes).

## Cycle 40 (Dec 23, 2026): what Cupid learns has to reach the run (0.7.3)

The user asked whether /js:evo and Auto-Adapt really work. Reading the code at 57b8b87: both stored data and nothing used it. The existing tests only checked storage, so they passed.

- **Auto-Adapt:** `cupid state adapt add` wrote preferences that no skill, agent file or helper output ever read; a preference added in a test appeared in none of `cupid state next`, `cupid state`, state.md or a hook's output. Now, with Auto-Adapt on, `active_prefs` (project then global, newest first, at most 10 and 800 characters, filtered again by the protections pattern so a hand-edited line can't slip one in) goes to Lead in `cupid state init` and `cupid state next`, and to Brain as the run's `prefs.md`, which the Brain steps list in their paths. Lead's and Brain's files say to follow them in how they talk and plan, never in what a check, verdict, lock, approval or step does. Off: nothing is applied and a resumed run's `prefs.md` is removed.
- **Evo (private build):** records were written and `evo/due.json` was marked, but nothing told the user, and nothing cleared it after an analysis. Now `cupid state next` adds one line to its `note` while runs are due (the lead skill already passes a note on once), and `cupid state evo done [<run> ...]` clears what an analysis covered, logged in `evo/analysed.json`. /js:evo stays typed only and proposals still need GO.
- **Release:** the private parts now sit in three `# evo:begin` blocks in `cupid_cli.py`, so `tools/release.py` strips every block as whole lines and refuses to build if a marker is left. The public build has no `state evo` command (a test runs it and gets "invalid choice").
- **Tested:** 4 new self-tests check delivery, not storage: the preference text reaches Lead's init line, `cupid state next` and Brain's `prefs.md`, a protection added by hand doesn't, the cap holds, Auto-Adapt off applies nothing, a due analysis shows in Lead's note and clears after `evo done`, and the public build has no evo command. Mutating the filter or the clearing makes them fail.
- **Not proven without a real run:** that Lead and Brain actually change how they talk or plan when they read a preference (a model's behaviour, not checkable here), and that a real /js:evo analysis then runs `evo done`.
- **Loosenings:** none.

## Cycle 41 (Dec 23, 2026): two real runs, replayed (0.8.0)

The user: win-picker failed twice using only Cupid.js, and clip-drop took too long for such a simple app; fix it properly, rework if needed. A post-mortem of both runs' `.cupid` logs found 8 ranked faults and 6 bugs still in 0.7.2. A checker session turned them into replays that drive the real `cupid` command in throwaway projects (11 bug replays that fail on 0.7.2, 22 guards that must keep passing, 10 of them aimed at what this release loosens), plus a script for 5 faults it found in 0.7.3.

**The shared cause.** Most faults were one design error: proof was tied to things that don't decide whether code works. A PASS stopped counting because the plugin updated mid-run (its old evidence had no seal, and any unsealed record made every verdict invalid), because the checks were re-locked for a new criterion (every task verdict under the old lock became invalid and had to be judged again, though the run verdict judges everything anyway), or because another task's lines landed after it (the size flag counted from the last other task's PASS). The second cause: refusals with no working next step (a re-judge asked Work for a report it had no reason to write; `state worktree` crashed on a repo with no commit).

**The design now.**
- **The run verdict is the merge proof.** It runs every locked check on the final tree under the current lock and judges every criterion. Task verdicts are the path to it. Under an earlier lock they're "superseded"; the lock history is sealed (`accept_history`). Still blocking: a latest task FAIL (a later PASS can't outvote Test), an invalid task verdict (a tampering sign; `next` sends a fresh Test), and, in a run judged task by task, a task with no verdict.
- **Judge once for small runs.** Decided by the helper at the first lock from the approved sizes (at most 3 tasks, none large; a placeholder): Work builds every task, then one Test judges the whole run. Each task's report, Work's tests, dependencies and per-task size are still checked, inside the run verdict. A FAIL goes back to the task that owns the failed criterion; the run verdict carries the 3 tries. Fixed in `run.json` at the first lock, so relabelling tasks later changes nothing.
- **Only cited evidence must be sealed;** a sealed file that changed still blocks everything. `run.json`'s `schema_version` no longer turns the seal off (the checker forged a pass that way).
- **`next` checks validity, not the word PASS:** a PASS that stopped counting gets "judge it again", Test only.
- **Judging again with no new Work** uses the report from when that commit was judged; any later commit not named as another task's try is a problem.
- **Size per task:** counted from the task's own commits (`<task> try <n>: ...`).
- **Never write over an unreadable record:** reads retry for a second; `update_json` refuses and the command stops (an antivirus lock on the seal file erased every seal in the replay). Evidence whose seal couldn't be written is taken back.
- **Bytecode:** checks run with `PYTHONPYCACHEPREFIX` in an empty folder, so `accept/__pycache__` is never read and is left out of the lock. Ignoring the folder alone would have let planted bytecode fake a pass (a guard replay plants it).
- **A repo with no commit:** preflight names it with the exact command; `state worktree` says the same instead of a traceback.
- **0.7.3's preferences:** `prefs.md` is refreshed each step and after each change; one preference is at most 200 characters; `next` drops preferences before any path. **Evo:** Test's BLOCKED and SPEC_GAP count as not clean.

**Weaker, said plainly.**
- A run's merge no longer needs every task's own verdict to be valid at the end: in a small run no task gets one, and after a re-lock the old ones count as superseded. The run verdict, by a fresh Test over every criterion under the current lock, is the proof; what a per-task verdict added was a diff review of that task alone and its own report check at the time. Judge once keeps the report and size checks inside the run verdict, but a failure now points at the run, and finding which task caused it can take a try longer.
- Judging a task again skips comparing its report with the later commits (they're other tasks'); a commit nobody claims is still caught.
- A run started before 0.4.8 (no seal) can't be finished by 0.8.0: start a new one.

**Tested:** the 33 replays and the feature script pass on both builds; new self-tests walk judge-once runs start to finish (built task by task, judged once, merged; a FAIL sent back to the owning task with the 3-try stop; the one verdict still catching a lying report and a tiny task over budget; a large task judged each; the mode fixed at the first lock). Not proven without a real run: that Haiku follows the judge-once steps, and how much it saves.

## Cycle 42 (Dec 23, 2026): the rest of the post-mortem (0.8.1)

The second half of the post-mortem's ranked fixes, after 0.8.0 fixed the proof.
- **Carry passed work:** win-picker's second run started from nothing. `cupid state init --from <run>` branches the new worktree from the old run's tip, keeps the old base for red-first (a throwaway checkout, as for a re-lock), copies Work's reports, and counts the old run's judged commits when Test judges the carried work again. Nothing about the proof changes: every check runs again in the new run.
- **A new app's first run is a slice:** win-picker 001 planned 27 checks before anything worked. A project with no code in git gets at most 6 criteria and 3 tasks, none large (placeholders), checked by the helper at the freeze; the rest goes to `## Later`, kept in `.cupid/later.md`. No override: a bigger app is built over several runs, each on the merged code before it.
- **No question about extras:** clip-drop waited 16 minutes on an optional-extras question. Brain writes extras to `## Later` instead; mid-run ideas go there by default (`cupid state later add`).
- **Screen checks:** checks that need the user's screen were run by Test while the user used the computer, and a near miss failed the try. Now they're marked, deferred to the run verdict, run last after one yes, and measured once more on a miss.
- **The plan meets the machine:** `## Machine` is checked with `shutil.which` at the freeze.
- **Weaker:** a screen check that fails once and then passes counts as passed (both results are kept in the evidence). A new app can't be planned whole in one run.
- **Tested:** 6 new self-tests (machine probe, the slice and `## Later`, a mid-run idea, a screen check deferred and asked for, a near miss measured again, a replacement run that carries two tasks' work, judges it again with no Work and merges); the 33 replays still pass. Not proven without a real run: that Brain keeps a first slice small when the helper doesn't force it (an existing project), and how a real screen check behaves on Windows.

**Then an independent check of 0.8.0 found seven faults**, all reproduced, so 0.8.1 fixes them first, in the same release. The cause behind most of them: 0.8.0's own tests and replays wrote the files a run expects by hand, so a correct run of two or three small tasks that followed its packets to the letter couldn't pass, and nobody had walked one.
- **The diff for a small run's report:** nothing is judged between tasks in a run judged once, so T2's packet gave a diff from the run's base and its report listed T1's files; the helper then refused the PASS. The packet's diff now starts where this try starts, past any commit the try already made (a Work that stopped before its report is resumed from `cupid state next`, and its packet says the commit is there).
- **A wrong report loops:** a FAIL whose only problem was a report that didn't match git sent a fresh Test, for ever, and a FAIL went to T1 whatever task was at fault. Each report problem now names its task (`T2: ...`); a wrong report goes back to that task as a report fix (no code, no try), and a FAIL goes to the task the evidence names first.
- **Three tasks shared three tries:** the run verdict carried them all. Each task has its own 3, counted from the distinct commits its reports name, and `--extra-try` raises the tasks that used them.
- **Work's BLOCKED counted as built:** it now stops the run in both modes until something answers it: a decision logged with `cupid state step "decision T1: ..."`, a wider touch list or a new freeze. A BLOCKED answer is no try.
- **A deleted seal was re-made trusted:** judging again wrote a fresh seal holding only the new evidence, so swapped checks with a rewritten lock merged (0.7.3 refused this). Only the freeze can start a run's seal now; a missing, damaged or stripped one stops the run, and `cupid lock checks --force`, with the user's yes, runs every check on the base again and records the locks anew (checks that pass on the base are refused there).
- **The judging mode wasn't sealed:** editing `run.json`'s `judge` let a large task merge unjudged. The seal holds it and decides; `run.json` is only a copy, and a mismatch is a problem. A run locked by 0.8.0 keeps `once` only while the frozen tasks still say so.
- **A stray commit in a small run:** a commit no task's try claims is a problem in the run verdict's evidence, as it was for a task judged again.
- **Smaller ones:** sizes edited between the freeze and the lock no longer decide the mode (the lock refuses a `tasks.md` that changed since the freeze); the spec check's note isn't a verdict, so a small run with a spec gap stays judged once; dropping the lock hashes from the seal is noticed; build output the checks leave with no `.gitignore` isn't taken for Work's unfinished edit; a BLOCKED verdict says it can simply be judged again; a damaged seal has a next step.
- **How it's tested now:** literal-walk self-tests follow `cupid state next` and the packet text to the letter (Work runs the packet's own commit and diff commands, Test judges from the checks' exits) for 1, 2, 3 and 4 tasks and a large one, every task wrong once, a task wrong three times, Work BLOCKED, a wrong report, and a Work that stopped after its commit. The feature audit (docs/audit.md) uses the same standard: a feature counts as working only when following its own instructions gets to the end.
- **Two loops more, found before the merge:** a commit message in Work's own words (`feat: add p1`) made the stray-commit check refuse every PASS, and `next` asked for a fresh Test for ever; and Work's BLOCKED on task 2 or 3 of a small run was skipped because earlier tasks' commits are unjudged there, so Work was sent the same packet again and again, past three tries. Now a commit a report names (`commit:` or `also:`) counts as that task's, and its files as that try's; a commit nobody claims gets one step that ends it (name it in a report, or revert it); a wrong report gets a report fix with the exact two lines to write, in both modes; and BLOCKED is checked whatever was committed before. The general guard: `state next` keeps a fingerprint of the run (its step, the worktree's head, and its work, verdict and evidence files) and says so when it gives the same step twice with nothing changed. The walk tests fail if that guard ever fires.
- **The checker's second pass on 0.8.1:** seven more, all fixed in the same release. The one with a lesson in it: `accept_freeze` was the third run.json field a gate read and nobody sealed (after `schema_version` and `judge`), so the class is fixed, not the field. The helper seals run.json's hash after each of its own writes and refuses to write over a file that doesn't match it; a test edits every field in turn, so a field added later is covered without anyone remembering to. The only way to record an edited run.json is a forced re-lock with the user's yes, which runs every check on the base again. The others: a rebase now updates the commit hashes in Work's reports (a small run looped on a report fix naming a commit that no longer existed); a replacement run doesn't count the old run's tries; nothing is judged against a plan edited after the freeze; a commit for a task the plan doesn't have, or a try's name reused after its report, is a problem; the screen question is recorded first and appears only in the run verdict's steps.
- **Weaker:** someone who deletes the seal and swaps in checks that still fail on the base is only caught by the user's yes to the re-lock, because the old lock's hash went with the seal.

## Cycle 43 (Dec 23, 2026): integrity and concurrency repair (0.8.2)

From a written repair spec against 0.8.1. Every fault below is the helper trusting something it couldn't know.
- **History only from the seal.** `earlier_locks` also counted the kept `accept.lock.v<n>` files and `run.json`'s history. Both live in the project, so a planted file made a verdict look like it came from an earlier lock. Only the seal's `accept_history` counts now, and a re-made seal has none. The cost: after a lost seal, good verdicts are judged again too.
- **Missing, damaged, unreadable are three things.** `read_seal` says which. Before, "can't be read now" and "damaged" both ended in the seal being renamed and re-made.
- **A FAIL is a union.** The merge checks FAIL locks itself instead of relying on the verdict file. Chosen: a later judged try of the same task lifts the block, because FAIL then PASS on the next try is how the loop works; blocking for good would have ended every run with one failure.
- **One way to change both records** (`update_pair`): both locks, `run.json` first; the seal written first. Rejected: a journal or a "pending" field. `run.json` has held `accept_lock` since the first version, so "the two hashes differ" already says a lock never finished, with no change to the schema.
- **The proof runs outside the locks.** It can take minutes, and a waiter gives up after ten seconds. The new lock is only written if the seal and the frozen spec are still the ones the proof started from.
- **OS locks instead of a file that exists.** The old lock guessed from age and a pid whether its holder was dead; on Windows from age alone. `flock` rather than `lockf`: a POSIX record lock is per process and is dropped when any descriptor of the file closes. Threads still queue in the process first, so a wait is fair to both. Fork: the child closes its copies and starts empty; it never unlocks, since that would release the parent's lock.
- **Weaker, said plainly:** a session still on 0.8.1 and one on 0.8.2 don't exclude each other. A `.lock` file stays beside each record. Someone who deletes the seal and swaps in checks that still fail on the base is still only caught by the user's yes.
- **Tested:** the helper is stopped at four points of each paired change and run again; readers are held off while a writer is between its two writes; threads and real processes contend for one lock; a holder is killed; the lock order is checked in every one of these tests. Fork is tested on Linux only.

- **Combined with 0.8.1's second pass.** Both set out to protect run.json, from two sides: the repair makes every write take run.json's lock, then the seal's, and write the seal first and run.json last (`update_pair`); 0.8.1 sealed the whole file's hash after each write. Done separately, the second would have broken the first: run.json written, then the seal, and a crash in between reads as tampering, a dead end that only the user's yes could clear. Together: the seal records the hash of the run.json about to be written (`run_json`) and the one there now (`run_json_prev`), in the same seal write that comes first. A file that matches either is consistent; one that matches neither was edited outside the helper, nothing more is written to it, and only a forced re-lock with the user's yes records it anew. Weaker: rolling run.json back by exactly one write isn't noticed, but what that could undo that matters (FAIL locks, extra tries, the touch list, the judging mode, the checks' lock) is held in the seal itself.
- **A regression found while combining:** `unfinished_lock` and the dropped-hash check refused any run whose checks were locked by a version before 0.4.8, which never sealed the lock: an update mid-run turned its PASS into "two different locks" (replay `bug_update_mid_run`). Both now apply only to a seal that records a lock or a judging mode.

### Cycle 43, second part: Work's ordinary mistakes, stops in the middle (0.8.2, before merge)
An independent check walked every step with no model and made Work do what Haiku will do: leave an unused import, write a file outside the touch list, word a commit again after its report, answer a FAIL with "my code is fine". Nine replays came of it. The common fault: a refusal whose next step went to the role that couldn't fix it.
- **Every refusal has an owner.** `REFUSAL_OWNERS` in `cupid_verdict.py` maps each reason a verdict can be refused to Work, Test, Lead (a report fix) or the user, and `next_action`'s `refused()` sends it there. Rejected: "Test said PASS, so ask Test again", which is what looped, and "refuse and stop", which turns every slip into a question for the user. A suite test reads the helper's source for every refusal it can write; one with no owner fails it. No owner at runtime means the user, never a loop.
- **Tries count answers, not commits.** A report naming the same commit after a FAIL that counts is a try. Rejected: counting report files, which would charge a report fix (no code change) a try.
- **The repeat guard compares what matters.** The worktree's commit, the plan and lock files, Work's reports, the decisions logged, the tries used, and the step's own words. Not evidence and verdict files, which every repeated Test step writes itself and which made each loop look like progress. Tries count as progress because each is capped by D5, so counting them can't make a loop endless.
- **A hard limit.** The same step for the same reason, a third time with the code, plan, locks and tries unchanged, becomes a stop for the user, with a decision to log. Steps that already wait on the user are left out: asking again costs nothing. Chosen over a budget cap, which the helper can't see.
- **A stop in the middle names its rerun.** The seal now holds the command whose write it opens (`pending`). If run.json still matches `run_json_prev`, the command stopped between its two writes, and `next` says to run it again, words and all; the user's yes was already given. This reverses the earlier rejection of a "pending" field: the two hashes say that a write stopped, but not which command finishes it, and without that an unattended run stopped. After git's own step: `state rebase` finds the new hashes from what the reports name, so a rerun repairs them; `state worktree` already repaired its record and `next` now says to run it; `state merge` records a merge git already has and never merges twice.
- **Smaller fixes on the same rule:** the three-try stop gives the command for one more try (the yes came before Lead knew it), and in a small run the grant is for tasks at their limit, as in 0.8.0 (0.8.1 granted only past it, so the yes did nothing). A recovered record keeps the frozen plan's judging mode. A FAIL with every criterion met goes to the task whose try last changed the file it names.
- **Still weaker:** a stop during `state end` can lose the recap. The kill test covers twelve commands at every write; a full disk and rolling back both records at once are untested.

### Cycle 43, third part: a random walk instead of the next hand-written case (0.8.2, before merge)
The checker's second round on de6eff3 found five more faults, three of them new in that round. Each round's hand-written cases found the next fault one round later, so the tests now include `tools/random_walk.py`: Lead follows `next` to the letter, while Work and Test pick at random, per seed, between honest work and every mistake seen so far, and a user's commit or a stop in the middle can come at any step. Mistakes are budgeted so that a walk whose roles turn honest within their tries must land, and one task that is wrong on every try must never land. Its first 80 seeds found five faults no replay had: a task-by-task run FAIL stopped for the user; a Test that stopped between running the checks and writing its verdict left the run stuck; `next` and `cupid verdict run` counted tries differently, so `next` sent Test to a command that refused; a report fix offered while the code also failed got the same code judged, and its FAIL counted, twice; in a run judged task by task, a report problem was weighed against the checks of tasks not built yet.
- **A report fix is never a try, and only offered when the code passes.** Rejected: counting report files (charges a fix), and offering the fix first anyway (judges failing code twice).
- **One count of tries.** `max(counted FAILs, tries Work made)`, in `next` and in `cupid verdict run`, so the two can't disagree.
- **The limit counts steps done, not steps read.** A step's own writes (evidence, verdicts) separate "done to no effect" from "asked again"; three of the first count, so three tries at a step, then the user. Report contents count as progress.
- **Caps where something changes each time.** BLOCKED three times on a task since the user's last word, and three commits for a task with no report, each become a stop for the user. Lead's own decisions don't reset the first.
- **Merged means this branch's commit was merged.** A new run with an old run's name starts at that run's merge, so "its tip is in a merge" was true with nothing built; now the merge's second parent must be this branch's own commit.

### Cycle 43, fourth part: every answer the user gives must move the run (0.8.2, before merge)
The checker's third round on 16ffdb0 found that a stop only the user can settle never reopened: allowing the dependency, refusing it or putting the touch list back all brought the same stop back, because the verdict was re-read against the evidence it was made from. It also found that a retried task's failing test could land after a run verdict FAIL, because the task's old PASS still stood. The class, not the two cases, was fixed: every stop that asks the user was listed with each answer it offers, and the random walk now gives those answers and fails when the same stop comes back with nothing done.
- **Judge against now.** A user-owned refusal compares the files, locks and decision log with the present. Cause gone: a fresh Test. "Take it out": Work, no try used. Rejected: clearing the old verdict (loses the record of why it stopped).
- **A user-only FAIL is the user's.** A FAIL whose own checks pass and whose problems are all user-owned goes to the user and isn't a try. Rejected: sending it to Work (it can't fix a plan or a lock, and it burned tries until D5).
- **One commit, one try.** FAILs are counted per commit, so the fresh Test after the user's answer isn't a second try; Work's "my code is fine" still counts through its report.
- **A new try outranks an old PASS.** Task by task, a task whose report is newer than its PASS is judged before the run verdict.
- **Try numbers never repeat.** After a new plan the count starts again, but the numbers continue, so Work can't overwrite its own report; reports from before the refreeze don't count.
- **The helper's own edits aren't Work's.** A rebase's hash update keeps the report's time, so it isn't read as a new try.
- **A problem goes to the task that made it.** A stray file shows in every later range, so the task whose try added it (or whose name it carries) gets the Work step. And an evidence with only other tasks' problems is never a report fix for this one: that vacuous "yes" let tries run forever.
- **Ask `next` after the end, too.** The random walk stopped at the merge, so a crash in `next` after it went unseen until `gap_walk.py` asked; the walk now asks once more after every merge.
- **Caps reset on the user's word.** BLOCKED and commits-with-no-report count only since the user's last decision on that task.

## Cycle 43b (Dec 24, 2026): Codanna without its server (0.8.3, merged before 0.9.0)
**Trigger:** Codanna kept showing "Connection closed" on the user's PC. `codanna serve` holds a lock on the project's index, so a second session in the same project is always refused. The user asked for "our own codanna thing", then chose the small connector.
- **Built:** `lib/cupid_codanna.py`, an MCP server over stdio (standard library only) with Codanna's nine tools. Each call runs `codanna mcp <tool> --watch` and ends, so no session holds the index between questions.
- **Measured first:** with ten files edited and eight lookups at once, 36 of 40 answers came from the old index: Codanna's index takes one writer, and the others skip their refresh and answer anyway. One at a time, every answer was right. So calls take turns on a lock (the helper's own `locked`), a refresh that loses to another writer is tried again, and an answer that still couldn't refresh says so.
- **Rejected:** writing our own index (many languages, a call graph and an embedding model to keep up). One shared `codanna serve --http` (tried on this PC: it needs a sign-in, a port per project, a background task and about 800 MB).
- **Stricter than before:** a project with no index of its own is refused with the fix, as preflight does; `codanna serve` silently used a parent folder's.
- **Known limit:** a `codanna` the user set up for themselves still runs `codanna serve` beside this one and can still show its own error.

## Cycle 44 (Dec 24, 2026): Lead is the user's own assistant (0.9.0)
The user, Dec 24: Lead is "the leader", the user's "personal assistant", "by native natural speaking to the human"; "their trusted" assistant, whatever they call it; and Cupid.js is for weak or free models, not "cheap" ones. Until now the Lead file told Lead it was a cheap model, to follow every step, never improvise and never ask what the step didn't ask, which made it a clerk reading out helper output.
- **The voice is free, the process isn't.** Lead keeps its own name, voice, memory and the user's preferences, and talks naturally. The loop, the invariants and what counts as proof are unchanged. Rejected: letting Lead judge PASS itself (I3), or skip steps it thinks are pointless (the reason the structure exists).
- **Every concern has a route.** A PASS Lead doesn't trust: `cupid state doubt`, one fresh Test with the concern, then the user. A weak plan: the user, then Brain and a new freeze. Anything else: a line to the user with options. Rejected: a free-form "Lead may refuse a PASS" (a loop with no end, LESSONS "every refusal needs a next step") and a doubt that blocks the merge (the helper's PASS is proof; a doubt only buys a second look).
- **Bounded objection.** One fresh Test per doubt; a second doubt on the same code is a stop for the user; a user decision after it ends the doubt. A weak Lead that never doubts changes nothing; one that doubts every PASS costs one Test each, then asks the user.
- **No trusted model is hardcoded.** Lead is whatever model the session runs on. Docs and doctor stop steering Lead to Haiku; all Haiku stays documented as the cheapest setup that passed.
- **The Lead file didn't grow:** 1970 words before, about the same after, because every line is paid for on every turn.
- **The pitch changed with it (Dec 24, later):** the user, on the page and README: "don't mention cheap or weak", "use your trusted agent and plug in cupid.js"; Lead is "the leader role that speak for the team", and "lead will inherit their own trusted agent". So the design principle reads "every step checked, whatever model fills the role", the agent files keep "follow every step as written" without the reason about cheap models, and doctor's Lead row recommends no model ("mine use mine settings it's my preference"). The principle itself didn't move: a rule only some models can follow is rewritten or becomes a check.
- **Folder trust is a question and a later yes, like every other approval.** Until now `cupid state trust add --approved` was taken on its word (a known limit since 0.4.17), and the setup file for agents would have had the agent type that yes. Now the command records the question, the `user-prompt` hook keeps the folder's messages from then on (even before `.cupid/` exists; the launcher looks for a marker file so other folders still start no Python), and only the user's own reply after the question counts. A bare shell keeps no messages, so there trust is refused and waits for the first Claude Code session after the reload. Rejected: a terminal yes (a model's Bash call types the same thing), and a token shown to the user to paste back (the user would only be copying a string the model also sees).
- **One limit on paid Work with nothing judged (the checker, round 4).** Work sent to a task 5 times since its last counted try, valid verdict or answer from the user, whatever changed in between, is a stop for the user. Asking `next` again with nothing changed is the same send. Spotting "nothing changed" can't catch a Work that changes something useless each time (an amend with new code, a report under a new wrong name); this count can. Fact lines written as list items, in bold or as headings now read as facts, and a report Cupid can't read is named in the next packet with what's wrong.
- **Three faults from the gap walks (4+ tasks).** A refused PASS forgotten after a new criterion: the run verdict now runs the code checks of any task whose latest verdict isn't valid, since `next` leaves stale and superseded verdicts to it. A task judged again on a newer tree ran every test since its start, other tasks' included: now only the test files its own commits touched. `next` named a verdict step `verdict run` then refused (extra tries read from run.json alone): `next` reads extra tries from both records, as `verdict run` does, and turns any such step into the three-try stop. Rejected for the first: refusing to move past a refused task after a new plan (it can be right to move on; the run verdict is the gate either way).
- **Work's own test as a criterion's check (the first real win-picker run on the user's PC, 0.8.2, Opus Lead, Haiku roles).** Brain wrote C1 and C2 as "tests/test-win-picker.ps1 passes", a file on Work's touch list; Test answered "spec ok", the checks ran Work's file, and only Lead noticed, by judgement, after the user's yes (about $0.38 and one more yes). A smaller Lead would likely have gone on. Now it's mechanical, and names don't decide (the checker: a verify.py or checks.ps1 does the same harm, and on 0.8.2 an always-empty app list merged with Work's own test calling empty right): a check for new behaviour is refused when it runs a file on Work's touch list that wasn't there at the base commit, unless it goes through Test's own script in accept/. `lock spec` applies it to commands in a criterion's backticks before it records the question; `lock checks` to every locked command. Allowed: Test's script loading or running the built code, and a (keep) check on a test the project already had (Cupid's own advice for keep). Running a new built program straight from the check (`python app.py --selftest`, or `python app.py list` against expected output) is refused too: no rule can tell a self-grading program from one whose output is compared, so both go through Test's script. Rejected: matching test-like names (misses verify.py, checks.ps1). Also: Bash writes to accept/ stay refused (who wrote them can't be told), and the message now says Test writes checks with the Write tool.
- **A PASS must mean the app works (Dec 24, the first real win-picker run on 0.8.2).** It got a PASS and a merge, and for the user "nothing happened". The core use (press the key, see the list) was a manual criterion; the checks covered two helper functions with fake data; Lead tried the app twice with its own script (the first, started hidden, failed, and wasn't recorded); and the hand-over was a terminal command, so when the user pressed the key no app was running. The user: "its stil hasnt work or run properly once". So 0.9.0's goal is one real run from an empty folder that ends with an app they can use, and nothing that only guards paperwork:
  - `(core)` criterion, required for a new app; `## Real use` with a `start:` file the user double-clicks (and `running:` for a background app). The core check is Test's own script, locked `core: true`, that starts the app with that file, sends real input (never a message posted to the window: that skipped what the real key goes through, and selected the wrong app) and needs a visible result in 3 seconds. Recipes for Windows and Linux in `skills/real-use/`, loaded only for a core check. The plan's yes covers the few seconds of screen it needs.
  - A manual core use needs a reason a machine here can't get past, in the freeze question ("you'd be the first to try it"); "needs a screen" is refused. Such a run isn't merged as proven: the user tries it, and "doesn't work" goes to Work with their words, reproduce first, no new freeze.
  - `cupid state try` records every live try; a failed one blocks the merge until the same try passes on Work's next commit or the user decides. Rejected: letting a passing try replace the failed one (that's exactly what hid the hidden-window failure).
  - Done means running: the merge gives a hand-over step (start it the user's way, check it's running, one line). The merge's first line says whether the app was used.
  - Enforced at the merge, not only asked: flags and an untried core use are a recorded question; Lead ran `next` and `merge` in one Bash command and merged past "only on their yes".
  - The start follows the kind of app (`kind:` window, cli, web, library): only a window or hotkey app needs a file to double-click; a CLI's start is its command, a web app's its server plus a real page, a library needs none.
  - `decision ...: user: <words>` lines were Lead's word, checked by nothing: now the words must be in a message the user sent since the run's last decision, each reply backing one decision; with no record they're kept and marked "Lead's word".
  - The Lead file lost what the helper now enforces (the merge question, trust, models, the long helper list): 1,607 words, from 1,970. Rules only written down were skipped on the PC run; what's left there is how to talk and what to tell the user.
  Limits: Cupid can't stop Lead running the app outside `state try` (the Lead file says not to, and only recorded tries count in the report); `running:` is required only when `## Real use` reads as a background app.
- **Codanna indexes code folders, not "."""**: the fix text names the top-level folders git tracks code in, minus docs, built copies, vendored code and archives, so one index doesn't hold the same code twice (our own repo indexed src/ and public/js/). The smarter index the user asked for comes with the next version.

- **The checker's "not yet" on d5b2536, and our own walk (Dec 24).** The app worked but wasn't left running (the hand-over was a `state try`, which ends with Claude Code's command limit), and a small app needed questions nobody should have to answer. Changes:
  - `cupid state handover`, its own step after the merge: it starts a window or web app with the plan's `start:` (Linux: its own session; Windows: detached, its own group, out of the job when allowed), waits up to 10 s for the running sign, checks it's still there a moment later, records the result and gives Lead one line. `state end --status passed` refuses until it ran, or the user said not now (`--skip`, their recorded yes). A command-line tool isn't started: the report's first line gives the command. Rejected: starting it from `state merge` itself (a merge that also launches programs is harder to reason about and to retry).
  - Screen checks, and only those, get `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY` and `XDG_RUNTIME_DIR`: without them the core check of a Linux window app could never see its window (threat model notes it). The plan's yes now covers every screen check when the plan has a non-manual core use of a window or web app; `next` no longer prints the second question.
  - A start file the core check ran is code something loaded (the accept script that names it is read). A command-line tool's criterion may name its own command; only a test-like file Work writes is refused at the freeze, and `lock checks` stays strict.
  - The first git commit (and `git init` in a folder with no repository) is part of the plan's question, made at the freeze.
  - Walked here with Xvfb and xdotool, every helper command as printed, from an empty folder: a Tk tally window (real `+` key presses, title read back, left running after the merge) and a word-count command. Two questions each (trust, plan), plus one per missing Codanna or context-mode. The walk found four gaps, fixed above: no repository at all, the second screen question in `next`, the merge still pointing at `state try`, and a sentence run into the screen line.
  Limits: `## Machine` checks only that a program is on the PATH, not that it can do the job (this machine's `python3` had no Tk; Brain wrote `python3.12`). The Windows half of `state handover` is tested by the suite on Windows CI (a .cmd start file), not yet on a desktop.
- **The rest of the check on d5b2536 (Dec 24).** A merge never happens without the user's yes: the plan's question now says, word for word, that its yes covers a merge with every check passed and nothing flagged; the lock records it (`merge_ok`), and `state merge` refuses without it (a plan frozen before) or with a flag (the flags are part of that question). Rejected: a third question at the merge for a small clean app (the walk showed it adds nothing the plan's yes didn't already say). A failed live try is cleared only by the same try passing after Work's next commit or by `decision try-N: user: <their reply>`, checked against their messages; any other decision line had cleared it, and the app merged with no yes. One reply backs every decision asked together while it's the user's newest message (the Lead file asks several questions in one message). Lead's pick (`decision T1: lead's pick: <choice> (user said: <words>)`) rests on standing words said any time, and counts for the BLOCKED and doubt stops, never for the stops that would spend more on Work.
- **Two more from the checker's replays (Dec 24).** `state end --status passed` in an exec run refuses until the run merged (it ended as passed with nothing judged, and the recap said "We built ..."). And gap_walk 9004: after a lost record, T1 judged again on a tree that already held T2's commits became T2's "where it began", so T2's right code counted as the code before the change and every real test of it was refused; a PASS whose history holds the task's own `<task> try` commits no longer counts as its start.
- **The second check, on 7fbe2de (Dec 24).** A user's "no" (or any reply, or a remark from before the try) cleared a failed live try, and the broken app merged. Now the helper, not Lead, records the answer: the quoted message must be newer than the try and read as a yes (the approvals' reader); anything else is the user saying it's broken and goes to Work as their failure. `state handover --skip` needs the user's recorded yes. A failed start after the merge no longer repeats for ever: `next` names the output and the ways on (a new run on the merged code, one more start, or ending as failed), and "doesn't work" after the merge is recorded as a failed hand-over instead of crashing on the removed run copy. An error line in the app's output ("could not get ready") is never read as its running sign. Left for 0.9.1, by the checker's word: a window app that prints nothing waits 10 s, and a second copy can start when one already runs.
- **The third check, on 64c96bf (Dec 24).** "Yes, fix it" cleared a failed try, because the helper never recorded what was asked: a word list can't tell a yes to merging from a yes to a repair. Now a failed try is a part of the merge question, in fixed words ("Merge it although try-N failed?"): `cupid state merge` records it and only `--approved` with the user's later reply sets the try aside. A `decision try-N: user: ...` line always goes to Work, and a user who said no can still say yes to the question afterwards (their no's Work packet is dropped with it). Rejected: a longer list of words. At the hand-over, the running sign on a line that isn't an error, with the process alive, means running; a warning before it ("settings missing, using defaults") no longer reads as a dead app. Errors are read only when there's no sign.

## Cycle 45: 0.9.1, /js:install that reaches the team, and the checker's small list (Dec 25)
Small repairs only, no new features: a much smaller Cupid.js is being designed apart, and the smarter team waits for later.
- **Installed skills never reached the plan or the right role, and couldn't be removed (the checker's 11 replays on d5b2536).** Nothing told Brain which skills were installed, so `skills.txt` never named one; Work's packet said `skills/<name>`, a path that exists nowhere Work stands; a skill for Test went to Work. Now Brain's planning step lists the installed skills with their roles, and each role's step names the `SKILL.md` of its own skills where they really are in the store. `cupid lock skill <name> --remove`, on the user's yes, puts the folder in the trash and takes it out of the registry. Rejected: copying skills into the run folder (a second copy to keep in step with the reviewed one).
- **Install itself:** a quoted YAML name kept its quotes, so no report could ever confirm the skill; a repository that is one skill was named by the clock; a second skill with an installed one's name replaced it unasked; a mistyped role was found only after the move (quarantine emptied, old copy in the trash, nothing registered); registering a changed skill's folder again cleared preflight's "changed" without a yes; `__pycache__` from the skill's own script marked it changed. Each fixed where it happens: the name comes from SKILL.md without quotes, roles are checked before anything moves, the fetch says when an installed skill of that name would be replaced, so the user hears it before their yes (and registering another folder under a taken name is refused), a changed skill needs `--approved`, and runtime leftovers aren't hashed.
- **The list the user says yes to:** it stopped at 40 lines without a word, and in real skills README links filled it before any script showed. Now scripts (with an extension or not) and empty files come first, then hidden HTML comments, invisible characters, links to files the skill doesn't hold and risky lines, and a long list says how much it left out.
- **The hand-over:** an app still alive when the wait ends is "unconfirmed", never "failed", whatever it printed; a start file that ended with an error in its output, and no running sign, is "unconfirmed" with the error named (the app it put in the background may or may not run); a crash printed after a backgrounded app said "started" turns "running" into "unconfirmed"; "box is not running" isn't the running sign.
- **"Yes, fix it" to "Merge it although try-1 failed?"** merged: the yes reader now refuses a reply that asks for a fix, for that question only.
- **After a merge in spite of a failed try**, the report's first line said "Used for real: yes ... worked". It now names the failed try and that it was merged on the user's yes.
- **Gap walk 9502:** when the run's record was lost after the touch list was widened, the widening it could no longer prove read as a hand edit, and its fix (`lock touch` on a path already listed) did nothing. Re-making the record now puts touch.txt back to the frozen list when what's extra is exactly what `lock touch` added, so a path that's still needed is asked about again; any other difference is still a hand edit.
- **Small ones from the page work:** doctor's Codanna fix counts files not committed yet, so a new repository with its code in src/ is told to index src, not "."; a few public lines said "cheap" or "weak" (wording only).

### 0.9.1, continued: four faults from a full review (Dec 25)
**Trigger:** a review of the whole code (asked for by the user on Dec 24) reproduced nine faults on 0.8.3, all still in 0.9.0. The user said yes to fixing the four that cost the most; the other five wait.
- **A test file's own code isn't dead code.** The Python check skipped only names starting with `test`, so `TestAdd` and `setUp` were "never used" and right work lost a try. A runner finds tests by name, by class or by hook, so in a test file (Django's `tests.py` too) only imports are checked, much as the JS check never blocks there. Rejected: a list of unittest and pytest names (each framework adds its own), and a flag for them (since 0.9.0 a flag costs the user a question). Known limit: a helper nobody calls in a test file goes unseen.
- **A method on a class with a base class is a flag.** The base may call it (`do_GET`), and the check can't see into other packages. With no base class, or only `object`, it still blocks.
- **The question names the run.** `approval_action` returned no question for a rollback with no name, and a command with no question takes any words. The default run is now worked out in one place, used by the question and the command.
- **A merge lands or leaves nothing.** Git's merge runs the project's hooks. On a failure the helper aborts the merge; `git merge --abort` refuses when a formatter hook changed a merged file again, so those files (only those) are staged first. Rejected: `git reset --hard` (it would take the user's edits to other files made meanwhile) and `--no-verify` (the hook is the user's rule).
- **`--skip` proves nothing, so it needs nothing unchanged.** Finalize refuses on moved code because a review must be a record of what was merged. A skip keeps no review. It now goes through, logs that the code moved, and the summary says Test didn't judge what's there now. `next` offers it only after a later commit; an uncommitted edit may still be Lead's own, so the review's refusal says to undo that or, if it's the user's, to skip.
- **Tidy moves only what Cupid writes.** Cupid writes no `cupid-*` file into a project, so the prefix was a guess about someone else's file. Tracked files are left out, other `cupid-*` files are listed and never moved.
- **A bare verb isn't a yes (the full review, 7, reproduced by the checker).** "go back", "start over please", "do nothing yet" and "ok let me think" froze plans, merged flagged code and rolled back; on "Merge it although try-1 failed?", "retry" and "build it again" merged the failed app. Now a verb (go, do, build, start, merge, continue, retry, lanjut...) counts only alone or in a set phrase in its clause ("go", "go ahead", "do it", "start building"); "back", "over", "nothing", "think" and "again" make a message no yes; on the merge-anyway question "retry" asks for a fix. Rejected: a list of every phrase people use (it never ends); asking again is cheap.
- **Nothing a check started outlives it (the full review, 6, reproduced by the checker).** A server a check started kept the output pipe open, so a passing check counted as a timeout and right code used up its tries; and a server left by try 1 kept its port and answered try 2's check, so a broken page passed and landed. Now each check, setup command and live try runs in its own process group (a job object on Windows), its output goes to files instead of pipes, the helper waits for the shell only and then stops the whole group. Test's file and the real-use skill say a web check starts and stops its own server. The hand-over's app isn't run through this, so the app started for the user keeps running. Limits: a process that leaves the group on purpose (setsid, a Windows service) isn't stopped; on Windows, when the job can't be made (a job that forbids nesting), it falls back to taskkill on the process tree.
- **Each command's output files are its own (the checker, on aee0b6c).** The files above were named after the evidence file, so two tries at once (both try-1 until 0.9.2 numbers them first) shared them: the one that ended first deleted them, and the other crashed unrecorded, so a failed try could merge with no question. Each call now makes its own temporary files.

## Cycle: tokens, measured (Dec 24, 2026): cut views on by default, by rules only

The user asked for Cupid.js's own compressor and cache "like Headroom", researched first, and then for it to be on by default: "we need to turn it on by default so cupid.js not only smart it's actually help user reduce the token usages". That replaces the opt-in and the one-time offer of cycles 8 and 10. His other decisions stand: rules first, per-receiver must-keep lists, a model only ever picks lines, the full output is kept, Cupid's own output first.

- **Outside evidence.** In independent tests Headroom raised Claude Code's cost (+7.7%, +44%, +48%) and RTK moved it between -5% and +8%, while both cut most of the visible text. About 80% of a bill is cache writes and reads, and one extra turn eats the saving. No delayed-deletion setup of 42 was cheaper once caching was priced in.
- **Our own measurement: `tools/bench`.** The real Claude Code runs whole Cupid.js runs against a scripted model on localhost, so the prompts, tools, hooks and cache marks are real and nothing is paid. In a small run about 60% of the cost is Claude Code's own tools and start-up text, about 14% Cupid's skills, about 1% check output; with large failing tasks check output reaches about 24%. With Opus as Lead, Lead is about 95% of a small run.
- **Built:** the cut view arrives in Work's packet (no Lead turn, no command); `cupid verdict check` ends with the next step; the packet says when the code files are as Work left them; helper JSON is one line for a role; the recap names what was kept out. SPEC 9.5 has the rules.
- **Found while measuring:** the old Haiku line-picker started a whole session, about 25,000 tokens to save about 4,000, and turning compression on cost Lead a turn per retry: on, it could cost more than off. The read cache told a fresh Test it already had a file only an earlier Test had read. Both fixed.
- **The loop limit moved with the shortcut.** `cupid verdict check` now hands out the step, so it counts it too (`counted_step`); otherwise a loop of verdicts would never pass through `cupid state next`.
- **Dropped after measuring:** a fresh Lead per step (cycle 23). Lead's context grows from about 27,000 to 48,000 tokens in a run, and about 30,000 of it is start-up text a fresh session pays for again.
- **After the independent check of the pull request:** a failing test called "server is ok" was cut as if it had passed (a rule read the end of the line); now only the runner's own mark counts. The view claimed that every error was in it; now it says the cause can be missing and where to look. Counting what each gap left out took the square of the output (19 seconds at 2 MB); now one pass, a time limit, and never the same output twice. "Code unchanged since your last commit" compares with this task's own report, not the newest of any task.
- **Not proven here:** that a weak model fixes code as well from a cut view as from the full output. The bench's Work is a script that checks the lines it needs are there. That needs a real run.
- **Loosenings:** none. Test still judges from raw evidence, and locks, seals, approvals and verdicts are untouched.
