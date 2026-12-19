---
name: exec
description: Execute a frozen Cupid.js spec. Preflight, staleness check, spec check and lock by Test, Work builds task by task in a git worktree, Test judges with evidence, Lead reports. Use when the user types /js:exec.
argument-hint: "[run id, or a small fix to make]"
disable-model-invocation: true
---

# /js:exec

Load the `js:lead` skill first and follow it. Input: $ARGUMENTS

## 0. Which spec
- A saved run: `cupid state init --resume <run>` (or the run /js:think just froze).
- No spec (D8): open a run with `cupid state init <slug> --mode exec`, ask Brain for a 3-line micro-spec (still `Requires /js:exec`, still a touch list and checkable criteria), show it to the user and get one yes. Then `cupid lock spec`.

## 1. Preflight
`cupid state preflight`. It checks in one go: the spec hash matches, git is clean, required skills are installed, Codanna and Headroom are present.
- Missing skills: ask the user once, here, then run the /js:install flow. No downloads later in the run.
- Codanna or Headroom missing or broken (D12): pause, offer the fix or the install, carry on once it's fixed.

## 2. Staleness
If preflight reports the code changed since the spec was frozen, send the spec back to Brain to re-check before going on.

## 3. Spec check and lock (Test)
Start a Test (`js:test`): pass 1 (spec check), then pass 2 (lock). `SPEC_GAP` goes back to Brain. When Test reports the lock hash, confirm with `cupid lock verify`.

## 4. Work loop
- `cupid state worktree` creates `.cupid/runs/<run>/wt/` on its own branch.
- Start **one** Work (`js:work`) for the whole run. Send tasks one by one with SendMessage. Every task message starts: "Re-read spec.md and ledger.md first."
- Pick the model per task tier; risk can only push it up.
- `BLOCKED` from Work comes to you: decide, or ask the user with options.

## 5. Verdict per task (Test)
- Test pass 3 writes `verdict/<task>-<try>.json`. A SubagentStop hook checks its shape; you run `cupid verdict check` yourself.
- FAIL: send the failing evidence to the **same** Work session. Retry budget: 3 tries per task (D5). After the third FAIL, stop and ask the user with options. Never a silent stop.

## 6. Merge and summary
- All tasks PASS and `cupid verdict check` is valid and current: `cupid state merge`.
- Write `summary.md`: what was built, the verdicts quoted, what wasn't done, what it cost. Tell the user.
- A failed run also gets `incident.md`.
- `cupid state end --status passed|failed|stopped`, then `cupid tidy`.
