# Cupid.js design evolution

The ledger of improvement cycles. Each cycle records what was looked at, what was wrong, what changed, how it was checked and what is still open, so the next session starts where this one stopped.

Status words used below:
- **reproduced**: shown by running code, before the fix
- **designed**: the spec says how it works
- **implemented**: the code does it
- **tested (cloud)**: covered by `tools/selftest.py`, which passes in the cloud
- **unverified on PC**: needs a live Claude Code session on the owner's PC; how to check it is given

An implemented feature is not a verified feature. Nothing here has run inside a live Claude Code session yet except the Stage 0 checks listed in SPEC section 12.

---

## Cycle 1 (Dec 19, 2026)

Branch: `claude/project-thread-x87r5d`, built on PR #2's skeleton (`f58f1c8`). Main is untouched.

### Areas investigated
- SPEC v0.2, all sections, against itself.
- The Stage 0 skeleton from PR #2, read line by line: `src/lib/cupid_cli.py`, the hooks, agents, skills, `tools/`.
- Claude Code docs, re-read for the facts the design leans on: hook input fields, SubagentStop blocking, `CLAUDE_PLUGIN_DATA` in hooks, subagent `tools` vs `disallowedTools`, MCP tool inheritance, subagent resume.
- Stage 0 results reported from the owner's PC (relayed): checks 1, 2, 4, 5, 9 passed; `autoCompactWindow` works as a session setting at 250K; local model comparison blocked; plain `claude -p` is the Haiku fallback.

### Confirmed problems

| # | Problem | Kind | Status |
|---|---|---|---|
| P1 | An honest multi-task run can never merge: T1's verdict goes stale the moment T2 commits, and merge required every task verdict to be current. The spec's own staleness rule (section 6) implied it. | Confirmed defect (spec and code) | reproduced, fixed, tested (cloud) |
| P2 | A verdict that types `"exit": 0` for a check that actually fails is valid: the helper never ran the checks. CouncilFlow's fabricated-PASS failure class was still open. | Confirmed defect | reproduced, fixed, tested (cloud) |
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
| Headroom optional | Optional tool blocking every run | Challenges locked D12 | Keep D12 | **Proposed to owner** (Q1) |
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

### Needs the owner (no approval assumed)
Q1 to Q5 in SPEC section 11. Q1 challenges locked decision D12 for Headroom only.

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

### Where cycle 3 should start
1. /js:install and skill loading (not yet investigated).
2. Decide Q3 (fresh checkout) after a real project run; prototype `fresh: true` if caches cause trouble.
3. Once PC checks 1 to 4 pass, build Q5 (run budget) on the real token numbers.
