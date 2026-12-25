---
name: exec
description: Execute a frozen Cupid.js spec. Preflight, staleness check, worktree, spec check and red-first lock by Test, Work builds task by task, the helper records evidence and Test judges it, a run verdict on the final tree gates the merge. Start it when the user types /js:exec, when /js:think ends with their "execute now", or right after they say yes to your offer to run a fix through Cupid.js. Never start it on your own for ordinary chat or code help; nothing is built before the user's yes to the frozen spec.
argument-hint: "[run id, or a small fix to make]"
---

# /js:exec

Load the `js:lead` skill first and follow it. Input: $ARGUMENTS

## 0. Which spec
- If this chat already holds an earlier Cupid run or a long other conversation, suggest once, in a line, a new chat for this run (Lead re-reads the whole chat every turn). Go on here if the user prefers.
- A saved run: `cupid state init --resume <run>` (or the run /js:think just froze).
- A new request from the user while an unfinished run is active: `cupid state init <slug> --mode exec --new` (the old run is kept, marked abandoned). If the active run changed in the last 10 minutes, `--new` refuses: another window may still be using it. Ask the user, and only on their yes add `--force`. Resuming an unfinished run is only on the user's word: `--resume <run> --approved "<their words>"`.
- A /js:read report: it is input, not a spec. Open a run, give Brain the report path, and Brain writes the spec (D8 flow below). Test never judges a spec Test wrote.
- No spec (D8): open a run with `cupid state init <slug> --mode exec --new`, fill `brief.md` (the user's words exactly, then Why and Limits, or `not given`; a hook refuses Brain until it's filled), start Brain on the model `cupid state next` names and ask for a micro-spec (brain.md's micro-spec layout: still `Requires /js:exec`, every section, a touch list that matches `touch.txt`, `deps.txt` and checkable criteria), run `cupid lock spec` (it records the question), show the spec to the user, with its `## Setup` steps if it has any, and get one yes. Then `cupid lock spec --approved "<their words>"`.

## 1. Preflight
`cupid state preflight`. It checks in one go: the spec hash matches, git is clean, required skills are installed, Codanna and context-mode are present. For a big run (the helper decides: more than three tasks, a large one, or a big project) each tool also has to answer a real question, and on Windows Everything too.
- Missing skills: ask the user once, here, then run the /js:install flow. No downloads later in the run.
- Codanna, context-mode or (big runs on Windows) Everything missing or broken (D12): pause, offer the fix or the install, carry on once it's fixed.
- If the user chooses to go on without a missing tool or skill: run `cupid state skip <item> --reason "<their words>"` (it records the question), then on their yes the same with `--approved "<their reply>"`. Only that item is waived; state.md and the summary then lead with what the run lost ("Degraded guarantees"). The spec, the locks, the checks and the verdicts can never be skipped.

## 2. Staleness
If preflight reports the code changed since the spec was frozen, send the spec back to Brain to re-check before going on.

## 3. Worktree, spec check and lock (Test)
- `cupid state worktree` creates `.cupid/runs/<run>/wt/` on its own branch, at the base commit.
- Start a Test (`js:test`): pass 1 (spec check), then pass 2 (lock). A `SPEC_GAP` is recorded in `verdict/spec-check.json`; `cupid state next` and `cupid lock checks` refuse to go on until Brain revises the spec, the user says yes and `cupid lock spec` freezes it again. `cupid lock checks` proves every check red-first on the base tree; Test fixes any check it refuses.
- Confirm with `cupid lock verify`.

## 4. Work loop
- Start **one** Work (`js:work`) for the whole run. Send tasks one by one with SendMessage. `cupid state next` writes the task packet for you (task and try number, skills to read, side effects, the commit command and the diff command for the report): send it as it is, adding only the FAIL evidence and verdict paths on a retry.
- If Work reports its commit was refused by Claude Code's permissions, stop. Run `cupid state doctor` and give the user its `git commit permission` line: the rule to add and the `--allowedTools` form for `claude -p`. Never commit for Work and never work around the refusal.
- **Side effects** (a deploy, migration, external call or message, marked in tasks.md): before a retry, ask the user what actually happened in the last try and log it: `cupid state step "side effects T<n> try <k>: done|not-done|unknown"`. Unknown stops the run with options; a retry could repeat it. `cupid state next` won't move on without the answer.
- The model for each role comes from `cupid state next` (with `auto`: Haiku, or Sonnet for Work and Test when a task is sized large); risk can only push a size up.
- `BLOCKED` from Work comes to you. A wider touch list needs the user's yes: `cupid lock touch <path> --approved "<their words>"` (a hand edit of touch.txt is flagged by the evidence). Anything that changes what gets built or the criteria goes back to Brain and the user.
- If Work is lost (your session restarted, the agent id no longer answers), start a fresh Work with the same packet. The files carry the run, not the session.

## 5. Verdict per task (Test), or judged once
- **Judge once (small runs):** when `cupid state next` says "every task is built" or "judge once", this run is small (the helper decided from the sizes, at the lock; you don't). Work builds every task one after another, with no Test between them; then one fresh Test runs `cupid verdict run RUN` and writes `verdict/RUN-<try>.json`. A FAIL goes to Work for the task `cupid state next` names, with the run's evidence; the run verdict has the 3 tries. Everything else below still holds.
- **A PASS that no longer counts:** when `cupid state next` says a task's PASS no longer counts and its code is unchanged, start a fresh Test for that task only. Work writes nothing.
- A **fresh** Test per verdict. It runs `cupid verdict run <task>`, reviews, writes `verdict/<task>-<try>.json`. The SubagentStop hook sends an invalid verdict back to Test once; you run `cupid verdict check` yourself.
- FAIL: send the evidence and verdict paths to the **same** Work session. If `cupid state next` says to compress first (the user turned compression on), add the cut view's path to the packet; the evidence path still goes too. If it adds a one-time offer of the compressor, ask the user in one line, then `cupid state nudge done` whatever they say. Retry budget: 3 tries per task (D5), enforced by the helper: after the third FAIL, `cupid verdict run` refuses until the user agrees to more, then `cupid verdict run <task> --extra-try --approved "<their words>"`. Never a silent stop.
- SPEC_GAP mid-run: stop the loop. Brain revises the spec, you show the user what changed in the spec and criteria and get a yes, `cupid lock spec --approved "<their words>"`, then Test re-locks with `cupid lock checks --force` (the old lock is kept). The yes that froze the revised spec covers that re-lock, so don't ask again; a re-lock with no new freeze still needs its own yes. Verdicts under the old lock no longer count. A SPEC_GAP doesn't use up Work's retries.

## 6. Run verdict, merge and summary
- When every task has a PASS (or, judged once, every task is built): if `cupid state next` says the final tree is the one Test already passed, run `cupid verdict reuse && cupid verdict check`. Otherwise (or if reuse refuses) a fresh Test judges the final tree with `cupid verdict run RUN` and writes `verdict/RUN-<try>.json` covering every criterion. Task verdicts are the path; the run verdict is the proof: after a re-lock (a new criterion), old task verdicts don't need judging again.
- `cupid verdict check` must report `ok: true` ("checks passed"). Then `cupid state merge` without asking: the user's yes to run the spec covers merging a run whose checks passed. Ask first only when `cupid state next` lists flags. It refuses if your branch moved or has uncommitted changes; offer the user `cupid state rebase` (then a new run verdict) or waiting.
- **Finalize (report only):** when every task was tiny, `cupid state merge` records the review as skipped by itself. Otherwise refresh Codanna's index (`codanna index`), then start Brain with the architecture skills if installed (`codebase-design`, `improve-codebase-architecture`): a read-only review into a file, its questions written down, never asked live. Then `cupid state finalize --review <file> [--backlog <file>] --reindexed done|unavailable`, or `--skip` for a quick run. It refuses a review if any code changed since the merge; when the user's own commit did that, use `--skip`. A proposal the user wants becomes a new run.
- **Setup (0.7.0), when `## Setup` lists steps:** after finalize, `cupid state next` asks you to show the user the setup steps and ask once: set it up now? Run `cupid state setup start` (it records the question), then on their yes `cupid state setup start --approved "<their reply>"`; on "later", `cupid state setup later`. Then `cupid state next` hands out one step at a time. Do Claude's step yourself (only the files the step names, if any), then `cupid state setup done <n> --note "<what you did>"`. For the user's step, tell them just that step and wait; `cupid state setup done <n>` records the question, and their reply goes in `--approved`. Never do their sign-ins, terms, Allow buttons or payments. Keys, tokens and passwords go only into the user's own config folders: never the repo, the run folder, a note or a report. The real try comes last; until it has worked, the run is "built, not set up yet". With `## Setup` at `none`, this step doesn't exist.
- Write `summary.md`: degraded guarantees first if any, what was built, the run verdict quoted, the `untested` part of `cupid verdict check` in plain words (every manual criterion as "not tested for real, needs your eyes", and any code nothing has loaded yet, like a script only ever read as text), the setup line `cupid state next` gives, word for word (it stays honest whether the user said later, never answered or finished), decisions you made, what wasn't done, the review's top proposals, and the tokens from `cupid state`. Tell the user.
- A failed run also gets `incident.md`.
- `cupid state end --status passed|failed|stopped` writes `lessons.md` (what went wrong and why, from verdicts, evidence, Work's `issue:` lines, alerts and your logged corrections and decisions) and adds it once to `.cupid/lessons.md`. Show the user the lessons as a short "fix it?" list; a yes becomes a new run, never a silent edit. Then `cupid tidy`.
