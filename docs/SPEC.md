# Cupid.js spec v0.3

Status: v0.3, Dec 19, 2026. The 12 design decisions settled on Dec 19 still stand (section 11). v0.3 closes gaps found by reading the Stage 0 skeleton and running its tests: evidence is now recorded by the helper, a run verdict gates the merge, checks are proven red-first, and section 11 lists the open questions that need your call. Every change and its reasoning is in [design-evolution.md](design-evolution.md).

**Dec 20:** Cupid.js is now CouncilFlow's successor, not a separate project. It keeps its name and this design, and brings over CouncilFlow 3.0's proven parts one at a time, each tested before the next (carry-over list in design-evolution.md, cycle 3). Headroom is out (D11 retired, D12 changed); context-mode, Codanna and Ponytail stay.

Your Dec 19 spec, rebuilt to keep its intent and close the holes CouncilFlow fell into.

**Tags used below**
- **[YOURS]** your rule, kept as you wrote it
- **[CHANGED]** your rule, reshaped (the "what changed" table in section 10 says why)
- **[NEW]** something your spec didn't cover
- **(verified)** checked on Dec 19, 2026 against the Claude Code docs
- **(inference)** my reading, needs a Stage 0 test on your machine
- **[v0.3]** added or changed in v0.3 (see design-evolution.md)

---

## The rule above all: built for cheap models [Dec 20, your words]

Cupid.js exists to make cheap and weak models (Haiku, a local model) do the work properly. The rigid structure is the point, not overhead: a strong model like Opus tends to call it unnecessary because it could do the task alone, and that's exactly how the structure gets lost. So:
- **Every step is spelled out and checked by the helper**, never left to a model's judgment or self-report. If a rule can only be followed by a smart model, it's rewritten until a weak one can follow it, or it becomes a check.
- **Roles follow every step as written**, even when they could skip it. Every agent file says so, and Lead's loop is fixed: `cupid state next`, do that step, repeat.
- **Model choice (9.1) is a cost and quality knob, never a reason to relax structure.** Any role must still work, and fail safely, on the cheapest tier.
- **A design change is judged by this rule first:** does it still work when the model filling the role is weak? Anything that loosens structure is flagged in design-evolution.md.

## 0. What Cupid.js is

A Claude Code plugin ("js" means "just") with four roles, two abilities and five modes. It has the same purpose as CouncilFlow, built from scratch: you talk to one Lead, a Brain thinks with you, a Work role builds production-grade code, and a Test role proves or rejects it. The difference from CouncilFlow is that "verified" has to mean the code is right, not that the records agree with each other.

**Successor, not a restart** [Dec 20]: Cupid.js replaces CouncilFlow. What CouncilFlow 3.0 proved (crash-safe writes and locks, locked FAIL outcomes, pause and resume, lessons, small checkpoints, the enhanced-prompt tags) comes over as it's needed, adapted to this design and ported with its tests. What failed or grew into ceremony stays behind.

---

## 1. Invariants (the few rules nothing may loosen)

These are the only hard rules. /js:evo may propose changing one, but the proposal is flagged red and needs your explicit yes.

| # | Rule | Source |
|---|---|---|
| I1 | Only Lead talks to you. | [YOURS]. Also enforced by Claude Code itself: subagents don't get the ask-the-user tool (verified) |
| I2 | Nobody grades their own work. Work never says pass. Test never fixes code. | [YOURS] for Work, [NEW] for Test |
| I3 | PASS needs evidence: a verdict file tied to the exact code state, citing an evidence file that the helper (not a model) wrote by running the locked checks. Nobody types an exit code. | [NEW], [v0.3] evidence by the helper. CouncilFlow reported "verified" after a fix was reverted, with a `python -c pass` check, and with empty evidence |
| I4 | Proof is written before the work. Acceptance checks are locked (hashed) before Work starts. Work's own tests never count toward PASS. | [NEW]. In CouncilFlow a Worker-written empty test passed every check |
| I5 | Lead never edits project code during a run. | [NEW]. CouncilFlow's Lead could edit code itself, which bypassed every gate |
| I6 | Nothing executes outside /js:exec. Nothing is installed or patched without your yes. "Executes" means running project code, tests, builds, scripts or installers; read-only inspection (`git log`, `git diff`, Codanna) is not execution. | [YOURS], tightened; [v0.3] defined, because /js:read's "command that shows the bug" contradicted it |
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
| **Test** | Check Brain's spec, lock the checks, judge Work | Sonnet; Opus for deep `/js:read` | Spec, locked checks, diff, the helper's evidence | Checks, verdicts, read reports | Edits code, types exit codes, passes anything without evidence |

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
- **Auto compact at 300K** [YOURS]: set with `autoCompactWindow: 300000` in Work's agent file (verified field, needs Claude Code v2.1.296+). The model Work runs on needs a context window bigger than 300K, otherwise it compacts at its own limit first (inference). **Stage 0 so far** [v0.3]: the window works when passed as a session setting (`--settings`, tested at 250K); the agent-file field is not yet confirmed. A session setting also applies to Lead, so if only that works, Lead compacts at the same window.
- **Lost session recovery** [v0.3]: subagents survive only inside the same Claude Code session (verified: resuming needs the same session and the agent id). If Lead's session restarts, Lead starts a fresh Work with the same task packet; `spec.md`, `ledger.md` and the last evidence carry the run.
- **Compaction guard** [NEW]: compaction is the model summarising itself, and caveats get lost. So every task message tells Work to re-read `spec.md` and `ledger.md` first. Consistency comes from the files, the session is a bonus.
- **"No questions" means a BLOCKED report** [NEW]: when Work can't go on (spec unclear, needs a file outside the touch list, missing tool), it stops and returns `BLOCKED` with what, why and two options. Lead decides or asks you.
- **"No self-grade" means a facts report** [NEW]: files changed, commands run with exit codes and the last lines of output, and anything it did not do. No "done", "works", "high quality".
- **History is evidence** [v0.3]: one new commit per try, never amend, reset or rebase. The helper refuses a verdict when a passed commit disappears.
- **Dependencies only if declared** [v0.3]: Work adds a third-party dependency only if Brain's `deps.txt` lists it; your "execute now" covered that list. Anything else is BLOCKED.

### Test [YOURS + NEW]
- Tests Brain and Work against each other [YOURS], in two passes:
  1. **Spec check** (before Work starts) [NEW]: is every acceptance criterion checkable? Contradictions? Missing edge cases? A bad spec goes back to Brain, cheaply, before Work burns tokens.
  2. **Lock** [NEW]: Test turns each criterion into an executable check and hashes it. Brain wrote the criteria, Test wrote the checks, Work wrote neither. **Red-first** [v0.3]: before locking, the helper runs every check on the untouched base tree. A `change` check must fail there and a `keep` check must pass; anything else is refused. A check that already passes can't tell the change apart, which catches empty and vacuous tests without a blacklist.
  3. **Verdict** (after Work): the helper runs the locked checks against Work's exact commit and writes the evidence (`cupid verdict run`); Test reads it, reviews the diff against the spec and the touch list with `file:line`, lists what Work missed and what's left [YOURS]. **A fresh Test per verdict** [v0.3], so earlier tries don't anchor it.
  4. **Run verdict** [v0.3]: when every task has passed, a fresh Test judges the final tree against every criterion. Only this verdict can merge.
- FAIL goes back to the same Work session with the failing evidence [YOURS]. PASS goes to Lead, who explains it to you [YOURS].
- **Evidence and judgment are split** [v0.3]: the helper produces facts (exit codes, raw output, hashes) deterministically; Test produces judgment (review, missed items). CouncilFlow failed because a model could write "verified" itself.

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
- Each run ends with `cupid tidy`: flags stray files, duplicates and empty folders, and lists what it moved. [v0.3] It also lists worktrees left by ended runs; `--apply` removes the clean ones, and the run branch (`cupid/<run>`) keeps their commits.

---

## 4. Modes

```
/js:think ──▶ spec (frozen, hashed) ──▶ /js:exec ──▶ task PASS ... ──▶ run verdict PASS ──▶ merge ──▶ Lead tells you
     ▲              "Requires /js:exec"      │  │
     │                                      │  └─FAIL──▶ Work retries (same session)
     └──── SPEC_GAP / reopen ◀──────────────┘           └─3 fails──▶ Lead asks you
/js:read ──▶ report.md (findings + patch instructions) ──▶ Brain turns it into a spec for /js:exec
/js:install ──▶ skill adapted into Cupid's skill store
/js:evo (your build only) ──▶ proposals ──▶ your GO / NO ──▶ patched via /js:exec
```

### 4.1 /js:think: plan [YOURS + CHANGED]
- Lead talks with you, Brain explores in the background: paths, other angles, what could break [YOURS]. Lead keeps it moving [YOURS].
- Brain logs everything in `think.md` inside the run folder [YOURS: logs only in Cupid's folder].
- **"The plan requires /js:exec", clarified** [CHANGED]: Brain may brainstorm freely in /js:think. A *spec* is only ever made as input for /js:exec, and it says so on its first line. If you later ask Lead to just do it some other way, Lead stops and asks first. If you're only thinking out loud, no spec is made, only the log. (This matches what you asked for in CouncilFlow on Dec 16.)
- **Idea tags** [Dec 20, ported from CouncilFlow]: every item under the spec's `## What` is tagged `core` (you asked), `added` (Brain's idea, at most 3, never a change to a protection, none in a pure build or fix) or `optional` (built only if you approve), and `guarded`, `build` or `creative`. `cupid lock spec` refuses a spec that breaks those rules or still holds an unapproved optional item.
- Ends with one question: **Save for later, or execute now?** Both freeze the spec with a hash. "Execute now" is your yes to run it. [v0.3] Above the question Lead shows, in a few lines, the criteria (marking any only a person can check), the touch list and any new dependencies, so the yes is informed.
- A saved spec can be reopened in /js:think later.

### 4.2 /js:exec: execute [YOURS + NEW]
Steps, in order:
1. **Preflight** [NEW]: spec hash matches, git is clean, required skills are installed, needed tools exist. One combined check (CouncilFlow had two health commands that disagreed). Missing skills: Lead asks you once, here, before any work, then runs the /js:install flow. **No downloads mid-run** [CHANGED].
2. **Staleness check** [NEW]: if the code changed since the spec was written, Brain re-checks the spec first.
3. **Worktree, spec check and red-first lock** (Test) [v0.3: the worktree comes first, so checks are proven on the base tree].
4. **Work loop**: tasks one by one in the same Work session, each try its own commit, inside a git worktree (decision D4). Lead sends a fixed task packet (task, try, run folder, worktree, criteria, FAIL evidence paths) [v0.3].
5. **Verdict** per task (fresh Test, helper evidence). FAIL goes back to Work with evidence. Retry budget 3 per task (D5), enforced by the helper [Dec 20]: a 4th try needs your yes, recorded with `--extra-try --approved`. Never a silent stop.
6. **Run verdict** [v0.3]: every criterion against the final tree. Task verdicts that later commits build on are "superseded", not stale; the run verdict is the proof.
7. **Merge** [v0.3]: only if your branch is still at the run's base commit, on the same branch, with no uncommitted changes. Otherwise Lead offers `cupid state rebase` (then a new run verdict) or waiting. After the merge the helper confirms the landed tree is the verified tree.
8. **Summary** (Lead): what was built, the run verdict quoted, every manual criterion listed as "needs your eyes", Lead's decisions, what wasn't done, tokens per role.
8b. **Lessons** [Dec 20, ported from CouncilFlow]: ending the run writes `lessons.md` (what went wrong and why, read from the run's files) and adds it once to `.cupid/lessons.md`. Lead offers them as a short "fix it?" list; a yes becomes a new run.
8c. **Finalize, report only** [Dec 20, ported from CouncilFlow's FINALIZE, your OD-1]: after the merge, Codanna's index is refreshed and Brain writes a read-only architecture review (with `codebase-design` and `improve-codebase-architecture` if installed; their questions written down, not asked). `cupid state finalize` keeps it, appends proposals to `.cupid/backlog.md`, and refuses if any code changed since the merge. A proposal you want becomes a new run. `--skip` for quick runs.
9. **Evo record** (your build).

**Skipping a missing tool or skill** [Dec 20, ported from CouncilFlow]: if you choose to go on without Codanna, context-mode or one of the run's skills, Lead records it (`cupid state skip <item> --reason`). Only that item is waived; state.md and the summary lead with "Degraded guarantees", naming what each skip removed. The spec, the locks, the checks and the verdicts can never be skipped.

**Side effects** [Dec 20, ported from CouncilFlow]: a task that does something outside the repo that can't be undone (deploy, migration, external call, message) is marked `Side effects:` in tasks.md. Work's report says whether it ran. Before any retry of such a task, Lead asks you what actually happened and logs it; "unknown" stops the run with options, because a retry could repeat it.

**Work lost mid-edit** [Dec 20, from CouncilFlow's interrupted attempt]: uncommitted edits in the worktree are never reset automatically. `cupid state next` names the files; a fresh Work gets the same packet plus those partial edits.

**SPEC_GAP mid-run** [v0.3]: the loop stops. Brain revises the spec; Lead shows you what changed in the spec and criteria and needs your yes (you approved the old one); the spec is re-frozen and Test re-locks with `--force` (the old lock is kept; the new checks are proven red-first on a throwaway checkout of the base commit, since the worktree already holds Work's commits). Verdicts under the old lock no longer count; Work's commits stay. A SPEC_GAP doesn't use up Work's retries.

**BLOCKED for the touch list** [v0.3, tightened Dec 20]: a wider touch list needs your yes, recorded with `cupid lock touch <path> --approved "<your words>"`. v0.3 let Lead decide whether a path "stays inside the spec's What"; that was a judgment call a weak model can't make reliably, so it's gone. A hand edit of `touch.txt` is flagged by the evidence. Anything that changes what gets built or the criteria goes back to Brain and you.

Lead's only job here is holding why the run exists [YOURS]. That's the separation that stops context rot.

### 4.3 /js:read: verify [YOURS + NEW]
- Test as a dedicated engineer [YOURS], run as a **fresh Test**, never the one from the exec run, so its context and its loyalty are clean [NEW].
- Reads the spec, the files and the tests; finds bugs and flaws; rates each from major to minor; lists what was left out of the spec and what could've been done better [YOURS].
- **Runs nothing** [v0.3]: I6 holds here too. Read-only inspection is fine; a command that would show a bug is written down as an unrun repro step and becomes a check in /js:exec.
- Uses dig for big codebases, with Sonnet or Opus as the root [YOURS].
- Output: `.cupid/reads/<NNN>/report.md` with fixes and detailed patch instructions [YOURS], written in the same format as a spec [NEW]. [v0.3] /js:exec takes it as input and Brain writes the actual spec from it, so Test never judges a spec Test wrote and the touch list, tasks and dependencies still come from Brain.
- **Who checks the checker** [NEW]: every finding needs evidence you can re-check (`file:line` and a quote, or an unrun repro command). Read never edits code. When the patches go through /js:exec, the exec Test proves each fix there.

### 4.4 /js:install: skill installer [YOURS + NEW]
"Make it adapt to us, not the other way around" [YOURS] becomes an **adapter layer**, so the original skill is never edited and can still be updated:
1. **Quarantine**: fetch into the skill store's `_incoming/`.
2. **Inspect** [NEW]: show you what it contains, especially any scripts, shell commands or network calls. A skill is code that runs with your permissions.
3. **Classify**: its domain (web design, backend, testing, docs...) and which roles may use it.
4. **Conflict check** [YOURS]: different domains never conflict, they're picked by task (your web-design vs coding example). Only real clashes, two skills with opposite rules for the same domain, get a question: which one wins, or split them by scope ("A for React, B for Python").
5. **Adapter**: a small `adapter.md` beside it that binds it to roles and tasks and overrides anything that fights Cupid's rules. Examples: strip "ask the user" (Work never asks), strip "declare done" (Test grades), redirect its output paths into Cupid's folders.
6. **Register** in `registry.json` with a hash (`cupid lock skill`), so an update shows what changed. [Dec 20, ported from CouncilFlow] The hash covers every file of the skill; preflight refuses a run when a registered skill changed or vanished, so changes come back through review.
7. **Deliver and confirm** [Dec 20, ported from CouncilFlow]: Lead puts each required skill's files in the task packet (`cupid state skills`), Work's report confirms with `skills read: ...`, and a skill whose method leaves an artifact declares `evidence: <key>` in its adapter, so Work's report must point to that file. The evidence run flags anything missing, so a chosen skill can't be silently ignored. Confirming a skill was read isn't proof it was applied; only evidence keys check that.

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
| Brain → Test | `spec.md`, `tasks.md`, `touch.txt`, `skills.txt`, `deps.txt` | `Requires /js:exec`, criteria (new vs keep, manual), a `Criteria:` line per task, touch list, required skills, declared dependencies, risk per task | Spec check |
| Test → Work | `accept/` (checks.json: setup, change/keep/manual checks) + `accept.lock` | Executable checks, proven red-first on the base tree, and their hashes | Locked before Work starts |
| Lead → Work | task packet (message) | Task, try, run folder, worktree, criteria, FAIL evidence paths | Re-read spec and ledger first |
| Work → Test | `work/<task>-<try>.md` | Commit, files changed, commands + exit codes, what it didn't do | Facts only, no claims |
| helper → Test | `evidence/<task>-<try>.json` + raw `.out` files | Exit code per locked check, output hashes, changed files, integrity problems | Written only by `cupid verdict run` |
| Test → Work | `verdict/<task>-<try>.json` | FAIL judgment citing the evidence | Same Work session |
| Test → Lead | `verdict/RUN-<try>.json` | Run verdict: every criterion, evidence bound to the final commit | `cupid verdict check` says verified |
| Lead → you | `summary.md` | Quoted run verdict, manual criteria, decisions, what's left, tokens | Verdict valid and current |

---

## 6. PASS, FAIL and what counts as proof

**Verdict values:** `PASS`, `FAIL` (Work missed something), `SPEC_GAP` (Brain's spec was wrong or silent, goes back to Brain), `BLOCKED` (environment or a missing decision, goes to Lead).

**Locked checks** [v0.3] (`accept/checks.json`, written by Test, hashed into `accept.lock`):
```json
{"setup": ["npm ci"],
 "timeout": 600,
 "checks": [
   {"id": "C1", "run": "node ../accept/c1.test.js", "kind": "change"},
   {"id": "C2", "run": "npm test", "kind": "keep"},
   {"id": "C3", "manual": "needs a live payment key"}
 ]}
```
- Checks run from the worktree root; the check files are in `../accept/` (also `$CUPID_ACCEPT_DIR`).
- `setup` installs the project's own dependencies in the fresh worktree (a worktree has no `node_modules` or `.venv`). It re-runs only when a dependency manifest changes.
- `change`: new behaviour. Must fail on the base tree and pass after. `keep`: behaviour that must not break. Must pass on both.
- `manual`: what no command can check. Declared at lock time with the reason; a verdict can't invent one later. Lead lists every manual criterion in the summary as "needs your eyes".
- At least one criterion must be a command.

**Evidence** [v0.3] (`evidence/<task>-<try>.json`, written only by `cupid verdict run`): the commit and tree it ran on, the lock hash, the exit code, duration, output hash and last lines of every check (raw output in a `.out` file beside it), the changed files, and any integrity problem: files outside the touch list, undeclared dependency changes, a Work report naming a different commit, a passed commit that left the history, checks that changed tracked files or the locked checks.

**Verdict** (written by Test):
```json
{
  "task": "T3",
  "try": 2,
  "verdict": "PASS",
  "evidence": "evidence/T3-2.json",
  "evidence_sha256": "<from cupid verdict run>",
  "criteria": [
    { "id": "C1", "result": "met" },
    { "id": "C3", "result": "manual", "why": "needs a live payment key" }
  ],
  "review": [ { "claim": "empty input returns 400", "at": "src/api/login.ts:42" } ],
  "missed": [],
  "left_to_do": []
}
```
- A **task verdict** covers the criteria `tasks.md` maps to that task. The **run verdict** (`task: "RUN"`) covers every criterion on the final tree.
- `met` needs exit 0 in the evidence. `manual` only for criteria locked as manual. A `keep` check that broke fails any PASS.
- **A FAIL locks its try** [Dec 20, ported from CouncilFlow]: once a valid FAIL verdict for a task and try has been seen, a PASS for that same try is invalid. Asking Test again until it says PASS isn't a new try; new evidence from a new Work commit is.

**Checked mechanically, so a weak model can't slip** [Dec 20, the cheap-model rule]: the spec's shape (sections, criteria ids, every task sized and mapped, touch paths inside the repo); exactly one check per criterion, and manual only where the spec says `(manual)`; Work's report must name its commit and exactly the files git shows changed; every `file:line` a PASS review cites must exist in the judged commit; digger quotes are confirmed with `cupid state confirm`; the touch list, tasks and dependencies can't change after freezing without a recorded yes.

**Counts as proof**
- Evidence the helper recorded by running a locked check against the exact commit, with its exit code.
- A diff review that cites `file:line` for each claim.

**Never counts as proof**
- Work's report, or any test Work wrote.
- "Looks fine", or any claim without a command or a quote.
- An exit code typed by a model.
- A check that already passes before the change (red-first catches `python -c pass`, `echo ok`, empty tests and tests of something unrelated).
- A check run against a different commit, or a verdict older than the last code change.

**Staleness** [v0.3]: `cupid verdict check` compares the evidence's commit with the worktree. A task verdict whose commit later commits build on is **superseded** (fine: it was the path). A run verdict must be **current**: any other change makes it stale and Lead says "not verified".

## 7. Enforcement: what's code, not just text [NEW]

CouncilFlow's reviews kept finding rules that existed only as prose. Here the hard rules are hooks or scripts. Kept deliberately small: five hooks and five helpers, nothing more (CouncilFlow spent 19 of 56 commits on review and gate machinery). v0.3 added subcommands to existing helpers, not new mechanisms.

| Hook | Blocks or does | Rule |
|---|---|---|
| PreToolUse, main session, while a run is active | Edit or Write outside `.cupid/`; any hand edit to `evidence/`. A run idle longer than `stale_hours` (default 12) no longer blocks [v0.3] | I5, I3 |
| PreToolUse, Work | Edits to locked checks, evidence, or outside the touch list | I4, scope |
| PreToolUse, Test | Rewriting a verdict that is a locked FAIL [Dec 20, CouncilFlow port] | I3 |
| PreToolUse, any role | Logs or reports written outside Cupid's folders | I7 |
| SubagentStop | Records the subagent's tokens from its transcript; for Test, an invalid verdict sends Test back once to fix it (exit 2), then alerts Lead [v0.3] | I3, 9.2 |
| SessionEnd | Records Lead's tokens; in your build also writes the evo run record [v0.3: the public build keeps the token part] | 9.2, evo |

Hooks can block a tool call (exit code 2), and a subagent's tool calls carry an `agent_id` (verified). That the main session's calls carry none was confirmed in Stage 0 on your PC. SubagentStop can keep a subagent working with exit 2 (verified); the `agent_transcript_path` and `stop_hook_active` fields it relies on are inference, to confirm in Stage 0.

Helpers (on PATH through the plugin's `src/bin/`, verified): `cupid lock` (spec, checks with red-first, verify), `cupid verdict` (run, check), `cupid state` (incl. next, worktree, merge, rebase, skip, skills, finalize, lessons), with `cupid lock skill` for /js:install, `cupid tidy`, `cupid local`. Sessions Cupid starts itself (`claude -p` for tiny jobs, check commands) carry `CUPID_NESTED=1`, and the hooks do nothing in them, so the guardrails of the outer run don't fire twice [v0.3].

**No gate depends on a hook** [Dec 20, from CouncilFlow's design principles]: "verified" and the merge are decided by the helper (`cupid verdict check`, `cupid state merge`), which reads the files on disk. The hooks block mistakes early and count tokens; if a hook doesn't fire, nothing false becomes verified, it's just caught later.

**What the hooks can't stop, and how it's caught anyway** [v0.3]: the hooks watch the edit tools, not Bash, and parsing shell commands reliably isn't possible. So the guarantees are built to detect rather than prevent: a Bash edit to the locked checks breaks `accept.lock`; an edit to the code after a verdict changes the commit; a reset loses a passed commit; an edit to the evidence breaks its sha256; a change in your branch during the run blocks the merge. Brain has no Bash at all. What stays open: a role that writes fake evidence with Bash and recomputes the hash. That's a deliberate attack, not a mistake, and is out of scope for v1 (see design-evolution.md).

**Tool grants** [v0.3]: agent files use `disallowedTools`, not a `tools` allowlist, because an allowlist without the MCP tools drops them (verified: omitted tools inherit everything, including MCP). Brain: no Bash. Test: no Edit. Work: no Agent. Diggers: read only.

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
your-project/.cupid/          ignores itself with its own .gitignore (Codanna's .codanna/ index sits beside it, also gitignored)
├── state.md                  Lead's ledger: the why, current run, current step, verdicts, tokens
├── runs/007-login-fix/       brief, think, spec, tasks, touch.txt, skills.txt, deps.txt, accept/, evidence/,
│                             work/, verdict/, tokens.json, run.json, summary, wt/ (the worktree, D4)
└── reads/003/report.md
```

**Cupid's own data folder** (survives updates)
```
~/.claude/plugins/data/js/
├── skills/   _incoming/  <skill>/ (original + adapter.md)  registry.json
├── evo/      runs/  proposals/        (your build)
├── cache/    hash-keyed summaries (and Codanna answers keyed by commit)
├── logs/     local.log (which model answered each tiny job, every fallback)
├── config.json  local model switch and URL, stale_hours [v0.3]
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
- **One number decides:** tokens per passed task, logged per role per run. CouncilFlow spent about 141K to 175K subagent tokens per task and never logged Lead's. /js:evo judges every change by this number, and a change that saves tokens but lowers the pass rate is rejected. [v0.3] **Where the number comes from:** v0.2 named the metric but no source for it. The SubagentStop and SessionEnd hooks now read each transcript and sum its token usage per API message (input, output, cache write, cache read) into `tokens.json`, with no model call. Lead's tokens are counted too.
- **Evidence costs no model tokens** [v0.3]: the helper runs the checks; Test reads exit codes and the last lines, and opens a raw `.out` file only for a failure.

### 9.3 Local model through a small FastAPI service [YOURS + NEW]
- **What it does:** a tiny local service (`src/server/`, FastAPI) in front of a local model you choose (your Qwen 3.5 9B, for example). It answers only tiny-tier jobs: summarise this file, classify this log line, sort these findings, check this folder against the rules.
- **How Cupid calls it:** through the `cupid local` helper in `src/bin/`, which posts to the service on localhost and writes the answer to a file. If the service is off or slow, the helper falls back to Haiku and logs that it did. Stage 0 found that the fallback has to be plain `claude -p --model haiku`: `--bare` doesn't use your OAuth sign-in.
- **The fallback may not be cheap** [v0.3, inference]: every `claude -p` call is a full Claude Code session with its own system prompt and tools, so a "tiny" job may cost more than a Haiku digger inside the run. Stage 0 should measure the tokens of one tiny job both ways and keep the cheaper path. The cache key includes the job's prompt, so changing a prompt never serves an old answer.
- **What it never does:** write code, judge a verdict, or talk to you. Claude Code's roles run on Claude models; as far as I can tell a local model can't simply be a subagent's model, so it works as a tool the roles call (inference).
- **Why behind FastAPI:** one fixed endpoint (`/tiny`) means the model behind it can be swapped (Qwen today, something else later) without touching Cupid.
- **Proof before trust:** it starts switched off (decision D10). Stage 0 runs the same tiny jobs through Haiku and through the local model; it's switched on only if the answers hold up and it saves tokens.

### 9.4 Reading, caching and compression: plug in your tools, don't rebuild them [YOURS, added Dec 19; changed Dec 20]

Your rule: local caching and compression, read files with Codanna, and if a tool can't be used as it is, build it *into* Cupid.js instead of making a new tool. On Dec 20 you asked whether Cupid could do Headroom's job itself, and said Codanna, Ponytail and context-mode stay. So Cupid owns the wiring and the rules about who uses what; the tools below do the work, and Headroom is no longer one of them.

| Tool | What it does (from its own README) | Who uses it in Cupid | How it's wired in |
|---|---|---|---|
| **Codanna** | Local code index with symbol lookup, callers and callees, impact analysis and semantic search; the embedding model runs locally; watch mode keeps the index current (read Dec 19) | Brain, Work, Test, diggers: the default way to read code | Declared as an MCP server in the plugin (`codanna serve --watch`), so every role gets its tools without setup |
| **context-mode** | Keeps tool output out of the context window: its PostToolUse hook swaps a result over 4 KB for the best-matching chunks plus a search line, its PreToolUse hook sends full-file Reads over 16 KB, curl and WebFetch to a sandbox, the full output goes into a local SQLite full-text index (`ctx_search`), and after a compaction a state block of at most 2 KB comes back (`ctx_resume`). A ranged Read runs as usual (read Dec 20) | Every role, through its hooks; Lead and Brain also use `ctx_search` and `ctx_resume` | Its own plugin and MCP server, installed by you; preflight checks its `context-mode` command is on PATH (D12) |
| **Ponytail** | Simplifies how code is written | Work | Preloaded as a skill on Work: may simplify *how*, never *what* you asked for |

**Why Cupid doesn't build its own Headroom** [Dec 20, reasoning in design-evolution.md cycle 3]: Claude Code hooks can replace a tool's output before Claude sees it (verified: PostToolUse `updatedToolOutput` works for built-in tools such as Bash). That is exactly what context-mode already does, with a search index and compaction recovery on top, so a second Cupid version would run twice on every output and could fight it. What Headroom does beyond that (rewriting the whole conversation, including history, through a local proxy) can't be done from a plugin's hooks, and a proxy is a separate runtime, which Cupid deliberately isn't. So Cupid's own part is the glue below plus the measurement that decides whether anything else is worth building.

**Cupid's own part (thin glue, not a new tool)**
- **Read through Codanna first:** roles ask Codanna for the symbol, its callers and its impact, then open only the lines they need. A full file read is the fallback, and it gets logged so evo can see where Codanna wasn't enough.
- **Evidence never goes through compression** [v0.3, Dec 20]: the helper writes check output to `evidence/` with exit codes and the last lines in JSON, so Test rarely needs more; when it does, it reads the raw `.out` file by line range, which context-mode leaves alone. A compressed log can hide the one failing line.
- **Caps and pointers:** Work's facts report, digger findings and verdicts have line limits; roles pass paths and 5-line summaries (9.2).
- **Small hand-off for Lead** [Dec 20, ported from CouncilFlow]: `state.md` is capped at 2 KB and ends with the exact next step; `cupid state next` prints that step and its paths (1 KB at most). A compacted or fresh Lead resumes from these alone. context-mode's `ctx_resume` is a second, advisory memory; Cupid's run files stay the truth.
- **Cupid's local cache:** in Cupid's data folder. Single-file answers (tiny-tier summaries) are keyed by the file's content hash plus the job's prompt. [v0.3] **Codanna answers can't use a file hash:** callers and impact depend on other files, so they're keyed by the commit they were asked against, or not cached at all; Codanna's own index is already a cache.
- **Codanna and the worktree** [v0.3]: Codanna indexes the project's main tree, and Work edits a worktree (D4), so Codanna can't see Work's changes. Rule: Codanna for finding your way around unchanged code; the worktree copy, read directly, for every file in the touch list.
- **Codanna's index folder:** Codanna keeps its index in `.codanna/` in the project, gitignored next to `.cupid/`.
- **When a tool is missing or broken:** preflight checks Codanna and context-mode before any run. If either is missing or broken, the run pauses, offers the fix or the install, and carries on once it's fixed (D12).
- **Measured, then built:** `tokens.json` counts every role's tokens per run. Stage 0 runs the same task with context-mode alone, with Headroom wrapped, and with neither, and compares tokens per passed task. Anything further Cupid builds (for example squeezing repeated JSON or log lines that are under context-mode's 4 KB trigger) comes only after that shows a gap.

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
| v0.2: Test runs checks and writes exit codes | [v0.3] The helper runs checks and writes evidence; Test judges it | A model could write exit 0 for a failing check and the verdict was valid (reproduced) |
| v0.2: every task verdict must be current at merge | [v0.3] Task verdicts can be superseded; a run verdict on the final tree gates the merge | An honest two-task run could never merge (reproduced) |
| v0.2: trivial-command blacklist | [v0.3] Red-first on the base tree, blacklist kept as a second net | A blacklist misses `assert True`, `pytest --co`, tests of the wrong thing |
| v0.2: `not_checkable` decided in the verdict | [v0.3] `manual` declared at lock time | Test could dodge a hard criterion at verdict time |
| v0.2: merge after PASS | [v0.3] Merge only onto the unchanged base; rebase means a new run verdict | Otherwise the merged code was never the verified code |
| Dec 20: Headroom for compression | context-mode for tool output, Cupid's glue and token measurement for the rest | You asked to stop relying on Headroom and keep context-mode; hooks can do what context-mode already does, and the rest needs a proxy |
| Dec 20: Cupid.js as a new project | CouncilFlow's successor, porting its proven parts with their tests | You asked to build on what CouncilFlow learned rather than start over |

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
| D11 | How Headroom runs | A: roles call its compress and retrieve tools when output is big; Test always reads raw · B: wrap the whole session (your Nov 28 lean), and Test pulls originals with retrieve | DECIDED Dec 19: A. **RETIRED Dec 20:** Cupid no longer uses Headroom (your word: build our own instead of relying on it; context-mode stays). Its rule that nothing Test judges is compressed carries on in 9.4 |
| D12 | Codanna or Headroom missing or broken at preflight | A: pause, offer the fix or the install, carry on once it's fixed · B: run without it and log that | DECIDED Dec 19: A. **CHANGED Dec 20:** the tools are now Codanna and context-mode; A still applies to both. Headroom is no longer checked. This also settles open question Q1 |

---

### Open questions [v0.3] (need your call; nothing here is approved)

| # | Question | Options | My recommendation and why |
|---|---|---|---|
| Q1 | ~~Challenge to D12 for Headroom~~ | | **Settled Dec 20 by you:** Headroom is out; see D11 and D12 |
| Q2 | Where the worktree lives | A: `.cupid/runs/<run>/wt/` inside the project (now) · B: Cupid's data folder · C: a sibling folder next to the project | **A for now.** B and C may hit Claude Code's working-folder permission prompts for Work. Risk of A: some tools scan dot-folders (test runners, bundlers, indexers) and may pick up the second copy; Stage 0 should check Codanna and the project's test runner ignore `.cupid/` |
| Q3 | Evidence in a fresh checkout | A: run checks in the worktree, reusing build caches (now) · B: a clean detached checkout per evidence run, setup every time | **A by default, B as an opt-in `fresh: true` in checks.json later.** The self-tests caught a stale `.pyc` hiding a fix; Python bytecode is now off for checks, but other build caches could do the same. B is rigorous and slow |
| Q4 | Binding a run to the session that started it | A: idle timeout only (now: a run idle 12h stops blocking edits) · B: also bind to the Lead's session id, so your other sessions are never blocked | **B if Stage 0 shows the helper can see the session id;** hooks get it, Bash may not |
| Q5 | A run-level token budget | A: none (now; 3 tries per task is the only limit) · B: a budget in `brief.md`, Lead stops and asks when it's reached | **B once the token counts are confirmed on your PC,** so the budget rests on real numbers |

---

## 12. Build order (incremental)

| Stage | Build | Done when |
|---|---|---|
| 0 | Empty plugin + a probe skill | On your machine: `/js:think` appears with that name; a subagent can launch a subagent; `autoCompactWindow` is honored; a hook sees `agent_id` on subagent calls and none on yours; Lead can set a model per subagent call; the local FastAPI service answers 10 tiny jobs and is compared with Haiku; Codanna's MCP server starts from the plugin and answers a symbol lookup; context-mode's hooks run beside Cupid's without clashing, and Test can read raw evidence by line range under it; `claude plugin validate` passes. [v0.3] Also: a role with `disallowedTools` still sees Codanna's tools; SubagentStop gets `agent_transcript_path` and `stop_hook_active`, and exit 2 sends Test back; `tokens.json` matches the usage Claude Code reports; tokens per passed task on one task with context-mode alone, with Headroom wrapped, and with neither (the D12 change is judged by this); a `claude -p` tiny job's token cost vs a Haiku digger; the bash launcher and hooks run on Windows |
| 1 | Lead + Brain + /js:think | A think session keeps the same Brain across 3 rounds and ends with save-or-execute and a hashed spec |
| 2 | /js:exec with lock, verdict and hooks | A planted fake test, a reverted fix, an empty evidence list and a made-up exit code all end as FAIL; a two-task run merges only through a run verdict (all covered by the self-tests in the cloud; a live run on your PC still to do) |
| 3 | /js:read + dig | Every finding in a report has evidence; a planted bug is found; Haiku-only claims are labeled |
| 4 | /js:install | Installing two clashing skills triggers exactly one question; the originals are unchanged |
| 5 | /js:evo (your build) | A failed run produces a proposal with evidence; nothing changes until you say GO |

**Stage 0 results reported so far** (from your PC, Dec 19): checks 1 (command names), 2 (nested subagents), 4 (`agent_id` on subagent calls only), 5 (model per subagent call) and 9 (`claude plugin validate`) passed. `autoCompactWindow` works as a session setting (250K tested); the agent-file field isn't confirmed. The local-model comparison is blocked. Codanna (7) and later checks haven't run.

Sources checked on Dec 19, 2026: Claude Code docs pages "Plugin manifest reference", "Subagents" and "Hooks reference" on code.claude.com (re-read for v0.3: `disallowedTools`, MCP inheritance, SubagentStop exit 2, `CLAUDE_PLUGIN_DATA` in hooks, subagent resume needing the same session).
