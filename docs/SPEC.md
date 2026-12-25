# Cupid.js spec v0.4

Cupid.js is a Claude Code plugin that turns a request into verified, merged code through four roles with fixed jobs. Every design change and its reasoning is in [design-evolution.md](design-evolution.md); this file describes the design as it stands.

Marks used below: **(verified)** checked against the Claude Code docs; **(inference)** not yet confirmed on a real install (section 12 lists what to check).

---

## The design principle: every step checked, whatever model fills the role

Cupid.js plugs into the agent the user already trusts: that agent steps into Lead, keeps its own name, memory and voice, and speaks for the team. Brain, Work and Test run on whatever models the user picks, and Cupid.js has to get the work right whichever those are (0.9.0: the user's choice of model is final). The rigid structure is the point, not overhead. A model that could do the task alone tends to call it unnecessary, and that is exactly how the structure gets lost. So:
- **Every step is spelled out and checked by the helper**, never left to a model's judgment or self-report. A rule that only some models can follow is rewritten until any model in the table can, or it becomes a check.
- **Roles follow every step as written**, even when they could skip it. Every agent file says so. Lead talks freely, as the user's own assistant, but its loop is fixed: `cupid state next` once, do that step, and follow the `cupid next:` line each Lead helper prints at its end (no extra turn per step).
- **Model choice (9.1) is a cost and quality knob, never a reason to relax structure.** Brain, Work and Test must still work, and fail safely, on the smallest model the table offers; so must Lead, whatever agent the user brings.
- **A design change is judged by this rule first:** does it still work when the model filling the role gets something wrong? Anything that loosens structure is flagged in design-evolution.md.

Beside it, four more principles every design change is held to:
- **Light to run:** tokens per passed task is the number that decides (9.2), and auto picks the smallest model that holds the structure; a model the user sets always wins.
- **Easy to set up:** few prerequisites, one install command, and a missing piece is named with its fix, never a silent failure.
- **Flexible:** tools, models and skills plug in and swap out without changing the roles or the checks.
- **Survives long sessions:** the files carry the run, not the context, so compaction, a restart or a lost subagent never loses work (4.2, 9.4).

## 0. What Cupid.js is

**The name:** "js" means "just", short and fast, not JavaScript. "ficent" is any word ending in -ficent, not only efficient.

A Claude Code plugin with four roles, two abilities and six modes. The user talks to one Lead, a Brain plans with them, a Work role builds production-grade code, and a Test role proves or rejects it. "Verified" means the code is right, not that the records agree with each other.

---

## 1. Invariants (the few rules nothing may loosen)

These are the only hard rules. /js:evo may propose changing one, but the proposal is flagged red and needs the user's explicit yes.

| # | Rule | Why |
|---|---|---|
| I1 | Only Lead talks to the user. | One voice, one holder of the why. Also enforced by Claude Code: subagents don't get the ask-the-user tool (verified) |
| I2 | Nobody grades their own work. Work never says pass. Test never fixes code. | A grader that also builds or fixes stops judging |
| I3 | PASS needs evidence: a verdict file tied to the exact code state, citing an evidence file that the helper (not a model) wrote by running the locked checks. Nobody types an exit code. | A model can write "verified" after a fix was reverted, with a `python -c pass` check, or with empty evidence |
| I4 | Proof is written before the work. Acceptance checks are locked (hashed) before Work starts. Work's own tests never count toward PASS. | An empty test written by the builder passes every check |
| I5 | Lead never edits project code during a run. | A Lead that edits code bypasses every gate |
| I6 | Nothing executes outside /js:exec. Nothing is installed or patched without the user's yes. The setup stage (4.2 step 8) is part of /js:exec, after the merge, one step at a time on the user's yes. "Executes" means running project code, tests, builds, scripts or installers; read-only inspection (`git log`, `git diff`, Codanna) is not execution. | Execution happens only where checks and verdicts guard it |
| I7 | Everything Cupid writes lives in Cupid's own folders. | The user's project stays clean |
| I8 | No silent dead ends. Every stop ends at Lead with options for the user. | A limit that just stops leaves the user with nothing to act on |

---

## 2. Roles

```
                 user
                  │  (only channel)
                ┌─▼──┐
                │LEAD│  main session · your /model · holds the WHY
                └┬─┬─┘
     think rounds│ │exec / read
          ┌──────▼┐ └────────────┐
          │ BRAIN │        ┌─────▼─┐  fail + evidence  ┌──────┐
          │ Opus  │──spec─▶│ TEST  │◀────────────────▶│ WORK │
          └───┬───┘  check │ Haiku │   facts report    │Haiku │
              │            └───┬───┘                   └──────┘
            dig                │dig
         (Haiku swarm)    (Haiku swarm)
```

| Role | Job | Default model | Holds in context | Writes | Never |
|---|---|---|---|---|---|
| **Lead** | The user's own assistant: talks with them, watches the roles, accountable for the run | The session's model (`/model`): the user's own agent, whatever they chose | The user's words verbatim, the why, run state, verdict summaries | `.cupid/` notes and summaries only | Edits code, reads full logs, says "done" without a valid verdict |
| **Brain** | Explore, enhance the request, plan, spec, task list | Opus, high effort in /js:think; Haiku for /js:exec's micro-spec | The idea, the codebase map, the think log | Think log, spec, tasks, required skills, touch list | Writes code |
| **Work** | Build it, production grade | Haiku; Sonnet for a task sized large (9.1) | Spec, task ledger, the code it touches | Code inside the touch list | Asks questions, grades itself, edits locked checks |
| **Test** | Check Brain's spec, lock the checks, judge Work | Haiku; Sonnet for a task sized large | Spec, locked checks, diff, the helper's evidence | Checks, verdicts, read reports | Edits code, types exit codes, passes anything without evidence |

### Lead
- **Lead is a role the user's own agent steps into (0.9.0):** the agent they trust and talk to anyway, with its own name, voice, memory and their preferences, in their language. Brain, Work and Test run on the models the user picked; Lead watches them for the user. It talks naturally: thinks ideas through, explains what the roles are doing in plain words, pushes back on a plan that looks wrong, says when something looks off. Its voice is free, the process isn't: proof comes only from the helper, the steps can't be skipped or replaced, and nothing in I1 to I8 loosens.
- **A concern leads somewhere (0.9.0):** a PASS Lead doesn't trust goes to `cupid state doubt <task|RUN> --reason "..."`. The PASS still counts as proof; `next` sends one fresh Test with the concern. If it passes again and Lead still doubts it on the same code, `next` stops for the user (go on, or revise the spec), and their decision ends it, so a Lead can't object for ever. A plan Lead doubts goes to the user, and on their word back to Brain and a new freeze. Anything else is a line to the user with options.
- **Lead is the main conversation, not a subagent** (verified: plugin agents are subagents, the conversation the user types in is the main session). That gives "only one talks to the user" for free.
- **Accountable, made concrete:** Lead's summary quotes the verdict. If the verdict is missing or older than the code, Lead says the checks haven't passed, never "done". When it passes, Lead says "checks passed", never just "verified", and names what wasn't tested for real (0.6.1): the manual criteria and changed code that no check ran and Cupid doesn't parse. When a run fails, Lead writes a short incident note: what broke, at which stage, what changes next time. Those notes feed /js:evo.
- **Small context by design:** Lead keeps the brief (the user's words verbatim plus why), the current step and the one-line verdict per task. Everything else is in files Lead can point to. A fresh Lead resumes from `.cupid/runs/<run>/state.md`.

### Brain
- The strongest thinker. Brainstorms with the user, enhances the request imaginatively while keeping its intent, and says what could and couldn't work.
- **One Brain per think session, kept across rounds:** Lead continues the same Brain with SendMessage instead of starting a new one each round (verified: subagents can be resumed with full history). A planner started fresh every round loses the thread.
- Outputs: `notes.md` (ideas, dropped options and decisions, each with a one-line why; conclusions only, never a model's working), `spec.md`, `tasks.md`, acceptance criteria (plain words), required skills, and a **touch list** of files or folders Work may change.
- Every spec opens with `Requires /js:exec` (4.1).

### Work
- Production-grade code, no questions, no self-grading.
- **Same session across the run:** Lead and Test keep talking to the same Work instance with SendMessage. A new run starts a fresh Work.
- **Auto compact at 300K:** set with `autoCompactWindow: 300000` in Work's agent file (verified field, needs Claude Code v2.1.296+). The model Work runs on needs a context window bigger than 300K, otherwise it compacts at its own limit first (inference). So far the window is confirmed as a session setting (`--settings`, tested at 250K); the agent-file field is not yet confirmed. A session setting also applies to Lead, so if only that works, Lead compacts at the same window.
- **Lost session recovery:** subagents survive only inside the same Claude Code session (verified: resuming needs the same session and the agent id). If Lead's session restarts, Lead starts a fresh Work with the same task packet; `spec.md`, `ledger.md` and the last evidence carry the run.
- **Compaction guard:** compaction is the model summarising itself, and caveats get lost. So every task message tells Work to re-read `spec.md` and `ledger.md` first. Consistency comes from the files; the session is a bonus.
- **"No questions" means a BLOCKED report:** when Work can't go on (spec unclear, needs a file outside the touch list, missing tool), it stops and returns `BLOCKED` with what, why and two options. Lead decides or asks the user.
- **"No self-grade" means a facts report:** files changed, commands run with exit codes and the last lines of output, and anything it did not do. No "done", "works", "high quality".
- **History is evidence:** one new commit per try, never amend, reset or rebase. The helper refuses a verdict when a passed commit disappears.
- **Dependencies only if declared:** Work adds a third-party dependency only if Brain's `deps.txt` lists it; the user's "execute now" covers that list. Anything else is BLOCKED.

### Test
- Tests Brain and Work against each other, in passes:
  1. **Spec check** (before Work starts): is every acceptance criterion checkable? Contradictions? Missing edge cases? A bad spec goes back to Brain early, before Work spends tokens.
  2. **Lock:** Test turns each criterion into an executable check and hashes it. Brain wrote the criteria, Test wrote the checks, Work wrote neither. **Red-first:** before locking, the helper runs every check on the untouched base tree. A `change` check must fail there and a `keep` check must pass; anything else is refused. A check that already passes can't tell the change apart, which catches empty and vacuous tests without a blacklist. At least one check must be `change`, unless the spec marks every criterion `(keep)`, so a lock of `keep` checks alone can't make red-first optional. Since 0.4.19: a `keep` check is allowed only for a criterion the spec marks `(keep)` (a keep never has to fail first, so only the spec the user approved can ask for one), and it must fail in an empty folder beside the worktree, so `true || false` or a script that imports nothing of the project can't stand in for a real check. Each `change` check also runs once more on a throwaway checkout of the base with only a comment added to a file the touch list covers (or a new `.cupid-probe` file), committed; it must still fail there, so a check that only notices "something changed" (a new commit, a diff) is refused. Setup isn't run for that extra run, so a check that needs installed packages simply fails there and is never refused for it.
  3. **Verdict** (after Work): the helper runs the locked checks against Work's exact commit and writes the evidence (`cupid verdict run`). Test reads it, reviews the diff against the spec and the touch list with `file:line`, and lists what Work missed and what's left. **A fresh Test per verdict**, so earlier tries don't anchor it.
  4. **Run verdict:** when every task has passed, a fresh Test judges the final tree against every criterion. Only this verdict can merge.
- FAIL goes back to the same Work session with the failing evidence. PASS goes to Lead, who explains it to the user.
- **Evidence and judgment are split:** the helper produces facts (exit codes, raw output, hashes) deterministically; Test produces judgment (review, missed items). No model can write "verified" for itself.

---

## 3. Abilities

### dig: Haiku swarm
- The role that needs it (Test in /js:read, Brain when researching) launches 3 to 6 Haiku diggers, each on a narrow slice (a folder, a question).
- Nesting works: subagents can launch their own subagents up to 3 layers deep by default (verified). Cloud sessions have shown this set to 1, so **fallback:** if Test can't launch diggers, Lead launches them and passes the findings to Test.
- **Every digger finding needs `file:line` and a quote.** The root (Sonnet or Opus) confirms each one with `cupid state confirm` before it counts. Anything unconfirmed is labeled `unconfirmed (haiku only)`. Diggers are fast readers, not judges.
- Output cap per digger (about 40 lines), so the swarm doesn't flood the root's context.

### ficent: efficiency and tidiness
The name is any word ending in -ficent: efficient, sufficient, proficient, magnificent. A checklist skill that every agent preloads (agent files can preload skills, verified) plus a small end-of-run script. A goal like "be tidy" can't be checked; a checklist can.
- Folder rules from section 8. A hook blocks writes of logs or reports outside Cupid's folders.
- Output budgets: reports stay short, raw logs are written to files and never pasted into Lead's context.
- **Never delete, move to trash** with a one-line note why. Records are never deleted automatically.
- Each run ends with `cupid tidy`: flags stray files, duplicates and empty folders, and lists what it moved. With `--apply` a stray `accept.lock` or `spec.lock` goes to the trash; a file git tracks never does, and an untracked `cupid-*` file is only listed (0.9.1). It also lists worktrees left by ended runs; `--apply` removes the clean ones, and the run branch (`cupid/<run>`) keeps their commits. For each leftover worktree it says why it stays: one with uncommitted or untracked files is kept for a person to look at, and a folder git no longer tracks is moved to the trash with `--apply`. It lists temp files a killed process left (older than an hour) and, only when asked with `--older-than DAYS`, finished runs older than that; `--apply` moves both to Cupid's trash, never the active run or one that still has a worktree.

---

## 4. Modes

```
/js:think ──▶ spec (frozen, hashed) ──▶ /js:exec ──▶ task PASS ... ──▶ run verdict PASS ──▶ merge ──▶ Lead tells the user
     ▲              "Requires /js:exec"      │  │
     │                                      │  └─FAIL──▶ Work retries (same session)
     └──── SPEC_GAP / reopen ◀──────────────┘           └─3 fails──▶ Lead asks the user
/js:read ──▶ report.md (findings + patch instructions) ──▶ Brain turns it into a spec for /js:exec
/js:install ──▶ skill adapted into Cupid's skill store
/js:evo (private build) ──▶ proposals ──▶ GO / NO per proposal ──▶ patched via /js:exec
```

### 4.1 /js:think: plan
- Lead talks with the user, Brain explores in the background: paths, other angles, what could break. Lead keeps it moving.
- Brain records ideas and decisions in `notes.md` inside the run folder. It starts only from a filled `brief.md` (the user's words verbatim, why, limits): a hook refuses to start Brain while any section is empty.
- **Specs exist only for /js:exec:** Brain may brainstorm freely in /js:think. A *spec* is only ever made as input for /js:exec, and it says so on its first line. If the user later asks Lead to do it some other way, Lead stops and asks first. If the user is only thinking out loud, no spec is made, only the log.
- **Idea tags:** every item under the spec's `## What` is tagged `core` (the user asked for it), `added` (Brain's idea, at most 3, never a change to a protection, none in a pure build or fix) or `optional` (built only if the user approves), and `guarded`, `build` or `creative`. `cupid lock spec` refuses a spec that breaks those rules or still holds an unapproved optional item.
- Ends with one question: **Save for later, or execute now?** Both freeze the spec with a hash. "Execute now" is the user's yes to run it. Above the question Lead shows, in a few lines, the criteria (marking any only a person can check), the touch list, any new dependencies and the setup the user would still do by hand (`## Setup`, below), so the yes is informed.
- A saved spec can be reopened in /js:think later.
- **Who starts a mode (0.6.1, 0.7.1):** the user types `/js:think`, `/js:exec`, `/js:read` or `/js:doctor`, or Claude starts it right after the user says yes to planning, running, a review or a setup check. Claude never starts one on its own, and the spec lock is still the gate. A yes to start doctor is a yes to look: trust, installs, moving the home, skips and settings each keep their own ask, checked by the helper whoever started doctor. `/js:install` and `/js:evo` are typed only. On "execute now", Lead starts /js:exec itself. Lead suggests a new chat per run, and /js:exec straight away for a fix that's one small task.

### 4.2 /js:exec: execute
Steps, in order:
1. **Preflight:** the repository has a first commit (0.8.0: a brand-new repo gets the exact command, with a stand-in identity when git has none, instead of a crash), spec hash matches, git is clean, required skills are installed, needed tools exist, and Codanna has an index in the project itself (0.6.1: Codanna looks for `.codanna` up through parent folders, so a parent's index reads other, maybe deleted, files; the fix is `codanna init`, then `codanna index .` in the project, and the user can skip Codanna instead). One combined check. Missing skills: Lead asks the user once, here, before any work, then runs the /js:install flow, which the helper does inside the open run. **Nothing unseen is installed:** no skill reaches the store before the user has seen what it holds and said yes.
2. **Staleness check:** if the code changed since the spec was written, Brain re-checks the spec first.
3. **Worktree, spec check and red-first lock** (Test). The worktree comes first, so checks are proven on the base tree.
4. **Work loop:** tasks one by one in the same Work session, each try its own commit, inside a git worktree (D4). Lead sends a fixed task packet (task, try, run folder, worktree, criteria, FAIL evidence paths).
5. **Verdict** per task (fresh Test, helper evidence). FAIL goes back to Work with evidence. Retry budget 3 per task (D5), enforced by the helper: a 4th try needs the user's yes, recorded with `--extra-try --approved`. Never a silent stop.
   **Judge once (0.8.0):** a small run is judged once. The helper decides when the checks are first locked, from the sizes the user approved, never a model: at most 3 tasks (a placeholder) and none sized large. Such a run is built task by task in the same Work session with no Test between tasks, then one fresh Test gives the run verdict on the whole tree (step 6). That one verdict still checks each task's Work report against the commits of its try (Work names them `<task> try <n>: ...`), Work's tests (red-first), new dependencies, and each task's own lines against its size budget. A FAIL sends the task at fault back to Work with the run's evidence: the task the evidence names in a problem (`T2: ...`), else the one that owns a failed criterion. Each task has its own 3 tries (0.8.1; in 0.8.0 the run verdict carried 3 for all of them), counted from the distinct commits its reports name. A report that doesn't match git goes back to its own task as a report fix: no code change and no try. Because nothing is judged between tasks, each packet's diff for the report starts where that try starts (0.8.1), past any commit the try already made, so a Work that stopped before its report is resumed from `cupid state next`. A commit counts as a task's try when its message starts `<task> try <n>:` or when the task's Work report names it (`commit:` or `also: <hash>`); a commit that is neither stops the run with one step that ends it: name it in a report, or revert it. A report that doesn't match git gets a report fix with the exact lines to write, in both modes. `cupid state next` says so when it gives the same step twice with nothing in the run changed (0.8.1). Work's BLOCKED isn't built, in either mode: the run stops until a decision is logged (`cupid state step "decision T1: ..."`), the touch list is widened, or the plan is frozen again. The mode is fixed at the first lock and kept in the helper's seal (0.8.1; `run.json`'s `judge` is a copy, and a mismatch is a problem), so editing `tasks.md` or `run.json` later can't change it; the lock refuses a `tasks.md` that changed since the freeze, and the spec check's note doesn't count as a verdict. A run locked before 0.8.0 stays `each`. A task judged on its own anyway still counts: its FAIL blocks the merge until it's judged again.
6. **Run verdict:** every criterion against the final tree, under the current lock. It is the merge proof (0.8.0): task verdicts are the path to it, so one made under an earlier lock (a new criterion, a revised plan) or before later commits counts as "superseded" and no longer has to be judged again. What still blocks the merge: no run verdict, or one that isn't a valid PASS; a task whose latest verdict is FAIL, BLOCKED or SPEC_GAP (Test said no to it, and a later PASS can't outvote that); a task verdict the helper finds invalid (hand-written, edited, or citing evidence without a seal), which `cupid state next` sends to a fresh Test to judge again; and, in a run judged task by task, a task with no verdict at all. When the final tree is byte for byte the tree a valid PASS task verdict judged, under the same lock of the checks, and that verdict covers every criterion, `cupid verdict reuse` makes the run verdict without a fresh Test: the helper still runs every locked check on the final tree, copies the verdict (marked `reused_from`), and it has to pass `cupid verdict check` like any other. Any difference in the tree, the checks or the criteria means a fresh Test.
7. **Merge:** with no question when the checks passed and nothing is flagged (the yes to run the spec covers it, 0.7.2); flags are shown first and need a yes. Only if the user's branch is still at the run's base commit, on the same branch, with no uncommitted changes. Otherwise Lead offers `cupid state rebase` (then a new run verdict) or waiting. After the merge the helper confirms the landed tree is the verified tree.
8. **Setup (0.7.0):** what `## Setup` lists, done with the user after the merge (see below). Skipped when it says `none`.
9. **Summary** (Lead): what was built, the run verdict quoted as "checks passed", every manual criterion listed as "needs your eyes", changed code that nothing ran or parsed, the helper's setup line word for word, Lead's decisions, what wasn't done, tokens per role.

**A run that went wrong, replaced (0.8.1).** `cupid state init <slug> --mode exec --from <run>` starts a new run from an earlier run's commits instead of from nothing (win-picker's second run threw away work that had passed). The old run is kept, marked abandoned; its Work reports come along as facts about the carried commits; the new worktree branches from the old run's tip, while the checks are still proven red-first on the old run's base, on a throwaway checkout. Test then judges the carried work in the new run (judging again with no new Work report, as above), and Brain's plan step lists the old run's spec. A merged run can't be carried (its work is already in the branch).

**A new app's first run is a slice (0.8.1).** When the project has no code in git yet, `cupid lock spec` refuses a plan with more than 6 criteria, more than 3 tasks, or a task sized large (placeholders): the first run is the one thing the user asked for, working end to end. What it leaves out goes under `## Later` (optional, never judged), which the freeze adds to `.cupid/later.md`; the next plan starts from that file. Brain no longer writes `optional` items to ask about at the freeze: an extra that isn't needed now goes to `## Later` with no question. An idea the user brings up mid-run goes there too (`cupid state later add "<their words>"`), unless they say it's for this run, which is then a spec revision with their yes.

**The plan meets the machine (0.8.1).** `## Machine` (optional) lists the programs the plan needs on this computer, one per line. `cupid lock spec` refuses while any of them isn't on the PATH, so a missing tool is found before the freeze, not mid-build.

**Checks that need the user's screen (0.8.1).** A check marked `"screen": true` in `checks.json` (a window must open, a key must be pressed) is proven red-first at the lock like any other, skipped by task verdicts, and run only by the run verdict, last, after the user's yes: `cupid verdict run RUN` refuses with the question until `--screen --approved "<their words>"`. A screen check that fails is run once more right away; both results are kept (`first_try`, `<id>-first.out`) and the second decides.

**Setup by hand (0.7.0).** Code that passes its checks can still need accounts, keys, sign-ins, terms, app settings and a first real try before anyone can use it, and that work used to land in a README for the user. Now the spec says it up front and the run does it with them.
- **In the spec:** every spec has a `## Setup` section, refused at the lock when it's missing. It holds `none`, or one step per line in order: `- [claude] <step>` (Claude can do it; `(files: <paths>)` when it edits project files, which are then the only ones it may edit), `- [you] <step>` (only the user can: a sign-in, terms, an Allow button, a payment, an install, anything public), and last the real try, `- [you, try] <use it once for real>` or `- [claude, try] <what it shows> (check: <command>)`. An optional `Simpler: <option>` names an easier service when the service choice is what causes the steps. A step that looks like it holds a secret is refused: the spec says where a key goes, never what it is.
- **Before the freeze:** Lead shows the steps, how many are Claude's and how many the user's, and the simpler option, beside the criteria.
- **After the merge and finalize:** `cupid state next` has Lead ask once, "set it up now?". `cupid state setup start` records the question and needs the user's yes; `cupid state setup later` leaves it. Then `cupid state next` hands out one step at a time. Lead does Claude's steps and records each with `cupid state setup done <n> --note "<what it did>"` (a note that looks like a secret is refused). For the user's steps Lead gives one instruction and waits; `cupid state setup done <n>` records the question, and the user's own reply ("done", "it works" or any yes) goes in `--approved`. Claude's real try counts only when its check exits 0. During a Claude step with files, the main-session guard lets Lead edit exactly those files; the summary lists them as not judged by Test.
- **Honest ending:** until the real try has worked, the run is "built, not set up yet", and the setup line says why: nobody asked yet, asked and no answer, later, or how many steps are done. A run ended in any of those states says so in its recap; resuming it picks the setup up where it stopped.
- **Secrets:** keys, tokens and passwords go only into the user's own config folders: never the repo, the run folder, a note or a report. Never a sign-in, terms, an Allow button or a payment done for the user.
- **Cost:** with `## Setup` at `none`, there's no extra step and no extra question.
8b. **Lessons:** ending the run writes `lessons.md` (what went wrong and why, read from the run's files) and adds it once to `.cupid/lessons.md`. Lead offers them as a short "fix it?" list; a yes becomes a new run.
8c. **Finalize, report only:** after the merge, Codanna's index is refreshed and Brain writes a read-only architecture review (with `codebase-design` and `improve-codebase-architecture` if installed; their questions written down, not asked). `cupid state finalize` keeps it, appends proposals to `.cupid/backlog.md`, and refuses if any code changed since the merge. A proposal the user wants becomes a new run. `--skip` for quick runs, and when the user's own commit moved the code: it records that, and the summary says so (0.9.1).
9. **Evo record** (private build).

**Skipping a missing tool or skill:** if the user chooses to go on without Codanna, context-mode or one of the run's skills, Lead records it (`cupid state skip <item> --reason`, with the user's yes as `--approved` since 0.4.19, checked like every approval). Only that item is waived; state.md and the summary lead with "Degraded guarantees", naming what each skip removed. The spec, the locks, the checks and the verdicts can never be skipped.

**Side effects:** a task that does something outside the repo that can't be undone (deploy, migration, external call, message) is marked `Side effects:` in tasks.md. Work's report says whether it ran. Before any retry of such a task, Lead asks the user what actually happened and logs it; "unknown" stops the run with options, because a retry could repeat it.

**Work lost mid-edit:** uncommitted edits in the worktree are never reset automatically. `cupid state next` names the files; a fresh Work gets the same packet plus those partial edits.

**SPEC_GAP mid-run:** the loop stops. Brain revises the spec; Lead shows the user what changed in the spec and criteria and needs their yes, since they approved the old one; the spec is re-frozen and Test re-locks with `--force`, which that same yes covers (0.7.2) (the old lock is kept; the new checks are proven red-first on a throwaway checkout of the base commit, since the worktree already holds Work's commits). Verdicts under the old lock no longer count; Work's commits stay. A SPEC_GAP doesn't use up Work's retries.

**BLOCKED for the touch list:** a wider touch list needs the user's yes, recorded with `cupid lock touch <path> --approved "<their words>"`. Lead never decides whether a path "fits the spec": that is a judgment call no model makes reliably. A hand edit of `touch.txt` is flagged by the evidence. Anything that changes what gets built or the criteria goes back to Brain and the user.

Lead's only job here is holding why the run exists. That separation is what stops context rot.

### 4.3 /js:read: verify
- Test as a dedicated reviewer, run as a **fresh Test**, never the one from the exec run, so its context and its loyalty are clean.
- Reads the spec, the files and the tests; finds bugs and flaws; rates each from major to minor; lists what was left out of the spec and what could have been done better.
- **Runs nothing:** I6 holds here too. Read-only inspection is fine; a command that would show a bug is written down as an unrun repro step and becomes a check in /js:exec.
- Uses dig for big codebases, with Sonnet or Opus as the root.
- Output: `.cupid/reads/<NNN>/report.md` with fixes and detailed patch instructions, written in the same format as a spec. /js:exec takes it as input and Brain writes the actual spec from it, so Test never judges a spec Test wrote, and the touch list, tasks and dependencies still come from Brain.
- **Who checks the checker:** every finding needs evidence anyone can re-check (`file:line` and a quote, or an unrun repro command). Read never edits code. When the patches go through /js:exec, the exec Test proves each fix there.

### 4.4 /js:install: skill installer
A skill is adapted to Cupid, not the other way around, through an **adapter layer**, so the original is never edited and can still be updated:
1. **Quarantine:** `cupid lock skill <folder or git URL> --fetch` copies it into the skill store's `_incoming/` (a git source is cloned and copied without its `.git`; nothing in it runs) and lists its scripts and risky lines (network calls, deletes, `eval`). 0.9.1: scripts first (with an extension or not), then hidden text (HTML comments, invisible characters), links to files the skill doesn't hold and an empty SKILL.md; a long list says how much it left out, never cut silently. The skill is named by its SKILL.md (YAML quotes aren't part of the name), so a repository that is one skill isn't named by the clock, and the output says when a skill of that name is already installed. It works during a run, since the guard still refuses any direct write to the store (0.6.1).
2. **Inspect:** show the user what it contains, especially any scripts, shell commands or network calls. A skill is code that runs with the user's permissions.
3. **Classify:** its domain (web design, backend, testing, docs...) and which roles may use it.
4. **Conflict check:** different domains never conflict; they're picked by task (a web-design skill and a coding skill sit side by side). Only real clashes, two skills with opposite rules for the same domain, get a question: which one wins, or split them by scope ("A for React, B for Python").
5. **Adapter:** a small `adapter.md` beside it that binds it to roles and tasks and overrides anything that fights Cupid's rules. Examples: strip "ask the user" (Work never asks), strip "declare done" (Test grades), redirect its output paths into Cupid's folders.
6. **Adopt and register:** Lead writes the adapter in `.cupid/adapter-<name>.md`, shows the user what the skill holds and asks. On their yes, `cupid lock skill <name> --adopt <adapter> --domain <d> --roles <r> --approved "<their reply>"` checks the roles first (a typo moves nothing, 0.9.1), then moves the skill out of quarantine unedited (an older copy goes to the trash), puts the adapter beside it and registers it in `registry.json` with a hash. A skill with links in it, or one that ships its own adapter.md, is refused, so an update shows what changed. The hash covers every file of the skill; preflight refuses a run when a registered skill changed or vanished, so changes come back through review: registering a changed skill's folder again needs the user's yes (0.9.1), and a different skill can't take an installed one's name. What running a skill's own scripts leaves behind (`__pycache__` and the like) isn't a change.
7. **Deliver and confirm:** Brain's planning step lists the installed skills and their roles (0.9.1: before, nothing told Brain, so no plan ever named one). Each role's step names the `SKILL.md` of the skills installed for that role, where it really is in the store (a skill for Test reaches Test, not Work), Work's report confirms with `skills read: ...`, and a skill whose method leaves an artifact declares `evidence: <key>` in its adapter, so Work's report must point to that file. The evidence run flags anything missing, so a chosen skill can't be silently ignored. Confirming a skill was read isn't proof it was applied; only evidence keys check that.
8. **Remove (0.9.1):** `cupid lock skill <name> --remove --approved "<their reply>"`, after the user's yes, puts its folder in the trash and takes it out of the registry.

### 4.5 /js:evo: self-improvement, private build only
- **Record every run:** a hook writes a run record without any model call: verdicts, retries, BLOCKED reports, tokens per role where available, the user's corrections, the incident note.
- **What counts as not clean (0.8.0):** a FAIL, a BLOCKED or SPEC_GAP from Test or Work, or a user correction. Before 0.8.0 only Work's BLOCKED counted, so a run Test blocked was recorded as clean.
- **Tell the user when it's due (0.7.3):** while `evo/due.json` lists runs, `cupid state next` carries one line in its `note` saying an analysis is due and that the user can type /js:evo. `cupid state evo done [<run> ...]` clears the runs a finished analysis covered (logged in `evo/analysed.json`); `cupid state evo due` lists them. All of it is cut from the public build.
- **Analyse** (cadence is D6): finds what worked, what didn't, what repeats.
- **Propose, never apply:** each proposal in `evo/proposals/<NNN>.md` holds the problem, the evidence (run ids), the patch as a diff to Cupid.js itself, the risk, and whether it touches an invariant (red flag).
- **GO or NO per proposal**, from the user. GO runs the patch through /js:exec on a branch of the Cupid.js repo, so Test verifies Cupid's own changes too.
- **Evo may never loosen a guardrail or lower the bar** because something keeps failing; it has to find another allowed way.

---

### 4.6 /js:doctor: health and settings
One place to see whether Cupid.js can run here and to set it up for the user. Every part is a `cupid state` subcommand, so doctor adds no hook and no helper. Nothing changes without the user's word; doctor shows the exact command first.

**Two faces of one report (0.5.0):** `cupid state doctor --json` is the report. In a terminal, the user's own `/js:doctor` (Enter at the prompt, nothing after the name) opens a pane drawn by a Claude Code mod, `hooks/doctor-pane.js`, laid out like Claude Code's `/config`: tabs Health, Models, Tools, Folders, Settings; one line on top saying what to do first; one row per item with a status word (OK, MISSING, BROKEN, NOT SEEN) in color, never color alone; the selected row's long text in one place at the bottom; in the terminal, arrows (or Tab) move, Enter changes, Esc closes; on every other surface (the desktop app, VS Code, the phone), where no key reaches a pane, each tab and row is a Button and each changeable value a Button (on/off) or a Select (a model, the handoff format), with a hint line that names no keys (0.5.2). The pane changes models, Auto-Adapt, the compressor, the handoff format and write less (0.6.0) through `cupid state settings set`, saved where the current value comes from (the project's own value when it has one). It shows and never runs the steps that need the user's typed yes (trust, home, installs, skips): no key, button or list does them, and it never submits a prompt. Anything else (`claude -p`, the bridge, another plugin, words after the name, a terminal that places no pane) runs the skill, which prints `cupid state doctor`: the same five sections as aligned rows, problems first (broken, then the trusted folder, then missing, then hooks not seen), and the long fixes numbered at the end. A folder that isn't a git repo but holds projects is not offered for trust (that would trust every project under it): doctor names the project inside to open instead. The hooks row lists every hook, an unseen one as "not seen yet" (user-prompt fires only in a project with `.cupid/`).

**Updates (0.5.1):** Claude Code updates a plugin by itself only when its marketplace has auto-update on, and it's off by default for a marketplace like ours; `marketplace.json` has no field to change that, so the user turns it on once under `/plugin` > Marketplaces. Doctor's Settings shows an "auto-update" row read the way Claude Code decides: the marketplace's `extraKnownMarketplaces` entry in a settings file (local, project, user), then its `known_marketplaces.json` entry, else off; `DISABLE_UPDATES`, `DISABLE_AUTOUPDATER` or `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` turn it off unless `FORCE_AUTOUPDATE_PLUGINS` is set. Doctor only reads these. A new copy arrives only when `version` changes, which every release does. A run crosses an update unharmed: the run folder, the seal and the data folder (named from the plugin id, not the version folder) are the same for both versions. `run.json` records `cupid_version`, and `cupid state next` adds a one-line `note` when another version carries the run on. A helper older than the run's `schema_version` refuses and says to run `/reload-plugins`. The old copy's full path in a Bash call is refused by the new hooks with the new path named; `cupid` on the PATH works.

**Settings, per project with global defaults:** `.cupid/settings.json` in the project overrides the global `settings.json` in Cupid's home, which overrides the shipped defaults. `cupid state settings` shows the merged view and where each value came from.

The sections, in order:
0. **Health check:** Cupid.js's own version and folder, Python version, git, Git Bash on Windows, the Claude Code version (2.1.296 or newer, the oldest with every agent setting Cupid.js uses; not checked when `claude` isn't on PATH), whether the hooks have fired since install (each hook leaves a timestamp in the home folder), the home folder and whether it's writable, Codanna on PATH, context-mode on PATH or installed as a Claude Code plugin, whether Claude Code's permissions let Work commit (doctor names the allow rules and the `--allowedTools` form; it never edits settings), and whether this folder is trusted. Hooks count as firing when their timestamp is there or a run has a `tokens.json` they wrote. Models show Brain per command when on auto (Opus in /js:think, Haiku for /js:exec's micro-spec). Each line is OK, missing or broken, with one fix, and the section ends with one "Next:" line, the first fix to make or how to start; hooks that haven't fired yet show "not seen yet", since they only fire on the first edit or subagent. Doctor also lists the other agents allowed to write during a run (7).
1. **Model picker:** `model:effort` per role (Brain, Work, Test, digger), or `auto`. Auto is a fixed table Cupid.js ships, not a model's judgment: Brain opus:high in /js:think, Work haiku:medium, Test haiku:medium, digger haiku:low, with the task tiers of 9.1 still applying (Work and Test go to sonnet:medium when a task is sized large). Lead is the main session, so its model is whatever the user picks with `/model`. Lead reads `cupid state models` before it starts a subagent and passes that model (choosing a model per subagent call was confirmed on a real install). The Agent tool takes `effort` per call as well as `model` (from the subagents docs; to confirm on a real install), so Lead passes both. With `auto`, Brain writing /js:exec's micro-spec uses haiku:medium (the lightest, and `cupid lock spec` checks the micro-spec the same way); /js:think keeps opus:high, because nothing has measured Haiku on open-ended planning yet.
2. **Installed skills:** one line each: name, what it's for (from its own description), which roles load it, and "changed since approved" or "gone" when its fingerprint from `cupid lock skill` no longer matches.
3. **Recommended tools:** Codanna, context-mode, Ponytail, and any tool a skill's adapter declares with `requires:`. Each shows installed or missing and its version where the tool reports one; "outdated" is shown only when a version can be compared, otherwise "version not checked". Installing one shows the exact command and runs it only with `--approved "<the user's words>"`, one item at a time.
4. **Auto-Adapt:** learns how this user and project like things done, so Cupid.js grows with them. It is not self-improvement of Cupid.js (that is the private build's job). Off by default. When on, Lead may record a preference with `cupid state adapt add`, which writes one line with its source and date to one plain file (global, or the project's with `--project`); each new preference is announced to the user once; doctor lists them and any can be deleted. The helper refuses a preference that names a protection (a check, verdict, lock, skip, the touch list, approvals, an invariant), so a preference can shape how Lead talks and Brain plans but never loosens a rule. **How they reach the run (0.7.3):** with Auto-Adapt on, the project's and the global preferences, newest first, at most 10 and 800 characters, filtered again for protections, go to Lead in `cupid state init` (a `cupid preferences:` line) and in `cupid state next` (`preferences`), and to Brain as the run's `prefs.md`, which the Brain steps list in their paths. With it off, saved preferences stay on disk and reach nothing. Before 0.7.3 they were stored and never read. **0.8.0:** `prefs.md` is rewritten on every `cupid state next` and after every `cupid state adapt` change, so a preference added, removed or switched off mid-run reaches Brain as well as Lead. One preference is at most 200 characters (a longer one is refused; one made longer by hand is skipped, not every older one with it). In `cupid state next` the step's files come first: preferences are dropped, oldest first, before any path, and when none fit, a `preferences_file` pointer to `prefs.md` takes their place. **When Lead offers it, by a fixed rule the helper applies at `cupid state end`:** after the 3rd finished run, then at most once every 10 finished runs, never twice within 12 hours (the helper can't see session ids, so 12 hours stands in for a session), and never again after two declines.
5. **Trusted folders:** Cupid.js starts runs only inside folders the user approved. `cupid state init` in an untrusted folder stops with the exact command, and Lead asks the user once. Where nobody can answer (`claude -p`), it also prints the full helper path so the user can trust the folder from a terminal. Doctor lists, adds (`--approved`) and removes them; removing a folder never deletes its `.cupid/` data. This is separate from Claude Code's own folder trust.
6. **Default home and default workspace:** the home holds global settings, preferences, logs, skills and caches (Claude Code's data folder for the plugin, `~/.claude/plugins/data/<name>-<marketplace>/`, unless moved: the helper derives it from where the plugin is installed, because the Bash tool doesn't get `CLAUDE_PLUGIN_DATA` while hooks do, and both must use the same folder; moving it copies the contents and leaves the old copy in place). The workspace is where Lead starts a new project when the user doesn't name a folder.

**Sandbox (opt-in, 0.4.13):** `cupid state settings set sandbox on --project` says this project's runs should run inside Claude Code's Bash sandbox. Doctor never turns it on; it checks it. From Claude Code's docs: the sandbox runs on macOS, Linux and WSL2, not native Windows; it covers every shell command of the session, subagents included, so it can't wrap Test alone; and hooks run outside it. So the doctor row says broken on native Windows, missing when the sandbox isn't enabled in Claude Code's settings or when Cupid's data folder (where the seal lives) isn't in `sandbox.filesystem.allowWrite`, and gives the exact JSON to add. With the setting on and the row not OK, preflight fails, since a run without it would be less protected than the user asked for. Off by default until a run on a real install shows it works.

**Tokens per stage (0.4.13):** every time a Cupid role finishes, SubagentStop records Lead's tokens so far in `lead-timeline.json` with the role and the step. `cupid state tokens [run]` reports tokens per role and Lead's tokens per stage. Lead's transcript is the whole chat, so only messages sent while the run was open count (0.6.1): `run.json` keeps the run's open windows (start to end, and each resume to its end), and messages before, between and after them are left out. It's the measurement the user asked for before deciding on a fresh Lead per step.

**Handoff format (0.4.13):** `cupid state settings set handoff_format auto|english|yaml|json` picks how Work writes its facts report. Lead always talks to the user in English; this is only the role-to-role report. Auto keeps the format the role file shows (`key: value` lines), so nothing changes until a measured comparison says otherwise. With English, YAML or JSON, the format is fixed in `run.json` when the run starts and Work's packet names it with a one-line example. The helper reads every format the same way: it turns the report into canonical `key: value` lines (snake_case or dashed keys, YAML block and flow lists, JSON objects, a code fence around either) before any check, and leaves a line it can't place, like `BLOCKED: ...`, as written. A format slip is never a failed try. No invented language: models slip on formats they haven't seen. `cupid state tokens` shows the run's format next to its tokens, so an A/B on a real install compares like with like.

**Recap:** ending a run writes `recap.md` from the run's files, in Cupid.js's voice ("We built X. Test caught 1 failing try on T1 and Work fixed it. The locked checks passed, and it's merged."). It is shown once: `cupid state next` puts an unseen recap first, and `cupid state recap --seen` marks it read. Claude Code has an idle notification (`idle_prompt`, about 60 seconds after Claude stops) but a Notification hook's text is discarded (only a terminal bell or desktop notification gets through), and it would be a sixth hook. So the recap appears at the user's next message, not on its own after a few idle minutes.

## 5. Handoffs

| From → to | File | Must contain | Gate |
|---|---|---|---|
| user → Lead | `brief.md` | The user's words verbatim, the why, limits they set | none |
| Lead ↔ Brain | `notes.md` | Ideas, dropped options and decisions, each with a one-line why | none |
| Brain → Test | `spec.md`, `tasks.md`, `touch.txt`, `skills.txt`, `deps.txt` | `Requires /js:exec`, criteria (new vs keep, manual), a `Criteria:` line per task, touch list, required skills, declared dependencies, risk per task, setup by hand (or `none`) | Spec check |
| Test → Work | `accept/` (checks.json: setup, change/keep/manual checks) + `accept.lock` | Executable checks, proven red-first on the base tree, and their hashes | Locked before Work starts |
| Lead → Work | task packet (message) | Task, try, run folder, worktree, criteria, FAIL evidence paths | Re-read spec and ledger first |
| Work → Test | `work/<task>-<try>.md` | Commit, files changed, commands + exit codes, what it didn't do | Facts only, no claims |
| helper → Test | `evidence/<task>-<try>.json` + raw `.out` files | Exit code per locked check, output hashes, changed files, integrity problems | Written only by `cupid verdict run` |
| Test → Work | `verdict/<task>-<try>.json` | FAIL judgment citing the evidence | Same Work session |
| Test → Lead | `verdict/RUN-<try>.json` | Run verdict: every criterion, evidence bound to the final commit | `cupid verdict check` says ok ("checks passed", with what's untested) |
| Lead → user | `summary.md` | Quoted run verdict, manual criteria, decisions, what's left, tokens | Verdict valid and current |

---

## 6. PASS, FAIL and what counts as proof

**Verdict values:** `PASS`, `FAIL` (Work missed something), `SPEC_GAP` (Brain's spec was wrong or silent, goes back to Brain), `BLOCKED` (environment or a missing decision, goes to Lead).

**Locked checks** (`accept/checks.json`, written by Test, hashed into `accept.lock`):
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
- `setup` installs the project's own dependencies in the fresh worktree (a worktree has no `node_modules` or `.venv`). It re-runs only when a dependency manifest changes. Nothing it starts outlives it (0.9.1): each setup command, check and live try runs in its own process group (a job object on Windows), and the helper stops the group when the command's shell ends, so a server from one try can't answer the next try's check.
- `change`: new behaviour. Must fail on the base tree and pass after. `keep`: behaviour that must not break. Must pass on both.
- `manual`: what no command can check. Declared at lock time with the reason; a verdict can't invent one later. Lead lists every manual criterion in the summary as "needs your eyes".
- At least one criterion must be a command.

**Evidence** (`evidence/<task>-<try>.json`, written only by `cupid verdict run`): the commit and tree it ran on, the lock hash, the exit code, duration, output hash and last lines of every check (raw output in a `.out` file beside it), the changed files, and any integrity problem: files outside the touch list, undeclared dependency changes, a Work report naming a different commit, a passed commit that left the history, checks that changed tracked files or the locked checks. `cupid verdict run` also refuses to run while the worktree has new untracked files (the merge would leave them behind; Work commits everything it made). A verdict counts only if its `evidence` is exactly `evidence/<task>-<try>.json` for its own task and try, and every raw `.out` file the evidence names still matches its recorded hash, so a file written elsewhere or an edited output can't make a PASS.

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
- A **task verdict** covers the criteria `tasks.md` maps to that task. The **run verdict** (`task: "RUN"`) covers every criterion on the final tree; it is either Test's, or a reused one (`reused_from`) when nothing could have changed (step 6 above).
- `met` needs exit 0 in the evidence, and when that check printed anything, a `proof` field: one line (4 characters or more) copied from the check's raw `.out` file, which the helper finds there. A model can't call a check met without having read what it printed. `manual` only for criteria locked as manual. A `keep` check that broke fails any PASS.
- **A FAIL locks its try:** once a valid FAIL verdict for a task and try has been seen, a PASS for that same try is invalid. Asking Test again until it says PASS isn't a new try; new evidence from a new Work commit is. The lock is kept in `run.json` and in the seal, and either one alone holds (0.8.2): it refuses the PASS, blocks the merge until a later try of that task has a verdict, survives every re-lock, and the next `cupid verdict check` or paired change copies it to the side that lacks it. One that only `run.json` has isn't called tampering, since it only makes the run stricter.

**Checked mechanically, so no model can slip:** the spec's shape (sections, criteria ids, every task sized and mapped, touch paths inside the repo); exactly one check per criterion, and manual only where the spec says `(manual)`; no task whose criteria are all manual, since such a task could never pass (0.6.1); Work's report must name its commit and exactly the files git shows changed; every `file:line` a PASS review cites must exist in the judged commit; digger quotes are confirmed with `cupid state confirm`; the touch list, tasks and dependencies can't change after freezing without a recorded yes.

**Counts as proof**
- Evidence the helper recorded by running a locked check against the exact commit, with its exit code.
- A diff review that cites `file:line` for each claim.

**Never counts as proof**
- Work's report, or any test Work wrote.
- "Looks fine", or any claim without a command or a quote.
- An exit code typed by a model.
- A check that already passes before the change (red-first catches `python -c pass`, `echo ok`, empty tests and tests of something unrelated), and a lock made only of `keep` checks when the spec didn't mark every criterion `(keep)`. Since 0.4.19 also a `keep` check the spec didn't mark, a `keep` check that passes in an empty folder, and a `change` check that passes after only a harmless edit.
- A check run against a different commit, or a verdict older than the last code change.

**Judging again with no new Work (0.8.0):** a task whose PASS stopped counting (evidence from an older version without a seal, a broken seal) is judged again by a fresh Test; `cupid state next` says so and asks Work for nothing. The helper then takes the report Work wrote when that commit was first judged, and doesn't compare it with the later commits, which belong to other tasks. Any commit after it that isn't named as another task's try (`T2 try 1: ...`) is a problem in the evidence: a change nobody reported can't pass quietly.

**Evidence and the seal (0.8.0):** a verdict counts only if the evidence it cites carries the helper's seal. Evidence elsewhere in the run without a seal (left by an older version, or planted) no longer makes every other verdict invalid; a sealed file that was changed or deleted still does. The seal applies to every run whatever `run.json` says (setting its `schema_version` to 0 used to skip it). **0.8.1:** only the freeze starts a run's seal. A seal that went missing, is damaged, or lost its lock hashes stops the run; judging again never re-makes it (in 0.8.0 it did, so swapped checks with a rewritten lock could merge). `cupid lock checks --force`, with the user's yes, runs every check on the base again and records the locks anew; that is also how a run started before 0.4.8 is finished. A commit that no task's try claims is a problem in a small run's evidence too. The helper never writes over a record it can't read: a read that fails is tried again for a second, then the command stops and changes nothing.

**When the seal is re-made (0.8.2):** the helper tells three cases apart. *Missing* (no file) and *damaged* (it was read, and it isn't a record) can be replaced, only by `cupid lock checks --force` with the user's yes, and only after the checks were proven on the base again. *Unreadable* (a permission or disk error) is never replaced, moved or renamed: nothing is known about what it holds. A record that reads fine but disagrees with the run is reported, never replaced. The new record starts from nothing: `accept_history` is empty, only the base run just made is sealed as evidence, FAIL locks from `run.json` come along because they only make the run stricter, and extra tries and a widened touch list need a new yes. No file in the run folder says what was locked before (`accept.lock.v<n>` and `run.json`'s history can be written by hand), so every verdict from before the loss is judged again. A damaged record is kept beside the new one as `.damaged-<time>`. On a normal re-lock, the only hash added to the history is the one the seal held.

**Two records, one change (0.8.2):** a change to both `run.json` and the seal takes both locks, always `run.json` first, then writes the seal, the files that go with it, and `run.json` last. Two files can't be replaced at once, so a crash in between leaves them disagreeing, and that never counts as done: a FAIL already holds, an extra try isn't given yet, and a lock of the checks whose hash isn't in both was never the lock (it goes in no history, and the checks are proven again). Running the same command again finishes it once. Every decision reads both records under both locks. After a run is created nothing writes the whole of `run.json` from an older copy.

**Who fixes a refusal (0.8.2):** every reason a verdict can be refused has an owner, kept in one table in the helper: Work (the code, its tests, a file outside the touch list, an undeclared dependency), Test (how the verdict file was written), Lead with a report fix (Work's report doesn't match git; no try used) or the user (anything that says a record, lock or plan was changed outside the helper). `cupid state next` sends the refusal to its owner with the reason, never to a fresh Test by habit; a reason with no owner goes to the user. A refused PASS still never lands. A report that names the same commit again after a FAIL that counts is a try, so "my code is fine" ends at the three-try stop.

**After the user answers (0.8.2):** a stop that only the user can settle (a dependency the spec doesn't declare, a touch list or lock edited by hand) is judged against the files and locks as they are now, not as the old evidence saw them. Once the cause is gone (the dependency is declared and frozen, the list is put back, a decision in their words is logged after the evidence), `next` asks for a fresh Test; if their decision says to take it out, it sends Work, without using a try. A FAIL whose own checks pass and whose only problems are the user's goes to the user and isn't counted as a try. The same commit judged twice is one try. Every stop that asks the user offers an answer that moves the run on, and the random walk tries each one. After a new plan, try numbers continue from the last report, and reports from before the freeze don't count. Task by task, a task with a new try since its PASS is judged again before any run verdict.

**Steps that repeat (0.8.2):** `cupid state next` keeps a fingerprint of what matters: the worktree's commit, the plan and lock files, Work's reports, the decisions logged and the tries used. The same step asked for again with nothing done gets a warning and isn't counted. A step done three times to no effect (its own evidence or verdict written, but the code, plan, locks, report contents and tries unchanged) becomes a stop for the user on the fourth, whatever else changed. A step that already waits on the user isn't counted. Two loops change something each time and have their own caps: Work's BLOCKED three times on a task since the user last answered, and three commits for a task with no report; each becomes a stop for the user. Tries are counted one way everywhere: the larger of the counted FAILs and the tries Work made (a report naming the same commit again after a FAIL is a try; a report fix never is). A stop between the helper's two writes is named: the seal records the command whose write it opens, and while `run.json` still matches the hash before, `next` says to run that command again. After git's own step, `state rebase`, `state worktree` and `state merge` each finish the job when run again, and `next` says so.

**The lock on a file (0.8.2):** `<file>.lock` stays on disk and holds one byte. Holding that byte through the operating system (`flock`, or `msvcrt.locking` on Windows) is the lock; the file's existence, age and content mean nothing. Threads of one process take turns first. A live holder is never preempted: a waiter gives up after 10 seconds and changes nothing. The system lets go when a process ends, however it ends. A forked child holds none of its parent's locks and can't release them. A session still on an older version doesn't see these locks, so don't run two versions on one project at the same time. A data folder on a network drive is as safe as that drive's own file locks.

**Bytecode (0.8.0):** checks run with Python's cache pointed at an empty folder outside the run (`PYTHONPYCACHEPREFIX`), so bytecode in `accept/__pycache__` is never loaded, and those folders are left out of `accept.lock`. A check run by hand no longer breaks the lock, and bytecode planted there can't fake a pass.

**Staleness:** `cupid verdict check` compares the evidence's commit with the worktree. A task verdict whose commit later commits build on is **superseded** (fine: it was the path). A run verdict must be **current**: any other change makes it stale and Lead says the checks haven't passed.

## 7. Enforcement: what's code, not just text

Rules that exist only as prose get skipped, so the hard rules are hooks or scripts. Kept deliberately small: six hooks and five helpers, nothing more, plus one Claude Code mod that only draws /js:doctor (4.6) and holds no rule. The six hooks are six commands on four events: `main-edit`, `role-scope` and `folders` on PreToolUse (role-scope also on Bash), then SubagentStop, SessionEnd and UserPromptSubmit (`user-prompt`, added in 0.4.12 on the user's decision, so approvals can be checked). The table has more rows than that because `role-scope` enforces a different rule for each role. New rules become subcommands of existing helpers, not new mechanisms.

| Hook | Blocks or does | Rule |
|---|---|---|
| PreToolUse, main session, while a run is active | Edit or Write outside `.cupid/`; any hand edit to `evidence/`. A run idle longer than `stale_hours` (default 12) no longer blocks. Also starting Brain (the Agent tool, formerly Task) while any section of `brief.md` is empty | I5, I3, brief |
| PreToolUse, main session, during a run | Lead's edits to `accept/`, `verdict/` and the helper's files (`run.json`, `spec.lock`, `accept.lock`, `state.json`, `tokens.json`, `lead-timeline.json`, `untracked.json`) | I3, I4 |
| PreToolUse, Work | Edits to locked checks, evidence, or outside the touch list | I4, scope |
| PreToolUse, Brain and Test | Each writes only its own files in the run: Brain notes, spec, tasks, touch, skills, deps, review and backlog; Test `accept/` and `verdict/` (never a locked FAIL), and a /js:read report in `.cupid/reads/`. `evidence/` and `cache/` are the helper's, and so are the project's `.cupid/settings.json`, `state.json` and other runs (since 0.4.16) | I3 |
| PreToolUse on Bash, any agent or Lead | During a run, a shell write to a helper-owned file or Cupid's data folder; at any time, a shell write to the seal or the record of the user's messages, named by its full path; a command that names those folders and redirects anywhere (`cd <folder> && echo >> x`, a variable holding the folder; 0.4.17); since 0.4.19 at any time also the global settings, config, skills registry and data-id, perl/awk in-place edits, Windows spellings (`/c/...`, `%USERPROFILE%`, any case), a second line after a helper call, a program named cupid that isn't the installed helper, and a command that sets `CUPID_*` or `CLAUDE_PLUGIN_DATA`, or runs the helper with HOME or PATH changed (best effort) | I3 |
| PreToolUse, any other agent, during a run | Writes to the project or `.cupid/`, unless the user allowlisted it (`cupid state settings set allow_agents <names>`, shown in doctor). Only agents named `js:...` are Cupid's roles | I5, I7 |
| PreToolUse, every subagent, Cupid's or not | Edits to the seal and the record of the user's messages at any time; during a run, to anything in Cupid's data folder; a Cupid role never edits the data folder (0.4.16, after an outside review found other agents skipped this) | I3 |
| PreToolUse, any role | Logs or reports written outside Cupid's folders | I7 |
| SubagentStop | Records the subagent's tokens from its transcript, and Lead's own tokens so far from the session transcript (with a point on Lead's per-stage timeline); for Test, an invalid verdict sends Test back once to fix it (exit 2), then alerts Lead | I3, 9.2 |
| SessionEnd | Records Lead's final tokens (best effort: SessionEnd hooks share a 1.5-second budget and were cancelled on a real `claude -p` run, so SubagentStop also records them; in the public build the launcher answers in bash, without starting Python, when the session is no run's Lead or the project has no `.cupid/`, so most sessions no longer show "Hook cancelled"); in the private build also writes the evo run record (the public build keeps the token part) | 9.2, evo |

Hooks can block a tool call (exit code 2), and a subagent's tool calls carry an `agent_id` (verified). That the main session's calls carry none was confirmed on a real install. SubagentStop can keep a subagent working with exit 2 (verified); the `agent_transcript_path` and `stop_hook_active` fields it relies on are inference, to confirm in Stage 0.

**Approvals are a question and the user's later yes (0.4.12, 0.4.17, 0.4.18, 0.4.20):** these commands need `--approved "<the user's words>"`: freezing the spec (`cupid lock spec`), a forced re-lock of the checks (except right after the user froze a revised spec: that yes covers the re-lock for it, 0.7.2), widening the touch list (`cupid lock touch`), an extra try, resuming a run, `cupid state skip`, a rollback, installing a tool and moving Cupid's home. Run without a yes, a command records the question (the action and its target, such as `lock touch docs/a.md`, and the run) in the data folder, and Lead asks the user in one line. The `user-prompt` hook keeps the user's last 100 messages, only in a project that has `.cupid/` or where a trust question waits (0.9.0). Only a message sent after the question, within 24 hours, answers it: the quoted words must be whole words of that message, and the whole message must read as a yes (a yes word; no no-word such as "not", "wait", "don't" or "jangan"; no condition such as "except" or "unless"; nothing after "but" or "tapi" except a side remark; the yes itself never deferred, so "ok later" or "ok nanti" is refused while a side remark in a clause of its own, such as "freeze it, the hotkey can change later", counts (0.7.2); "Save for later" counts only as the answer to the spec question; no question mark; at most 25 words; English and Indonesian lists). The answer is used once per question, and only when the command succeeds. One reply can answer every question that was put to the user together, with no message of theirs between them (0.7.2), never the same question twice and never a question asked after another one it already answered, and only when the command succeeds, so a freeze that fails on the spec's shape keeps the yes. The words go into the lock and the run log ("decision: spec frozen (user: ...)"). Each line of the record carries a hash of itself and the line before, and the newest hash goes into the run's seal, so a line added or dropped by hand stops every approval until the user writes again (the hook then starts a fresh record). `cupid state trust add` is checked like the rest (0.9.0): run without a yes it records the question, the hook keeps that folder's messages from then on (even before `.cupid/` exists), and only the user's reply after it counts; with no record of messages at all (a bare shell, a setup before the plugin is loaded) trust is refused, never allowed unchecked, and waits for the first session after the reload. With no record at all (a Claude Code without the hook) an approval is allowed and logged as unchecked; once a run has seen the record, a missing record is refused. Each run records the data folder's random `data-id` (0.4.19), and the helper refuses a run seen through another data folder (CUPID_DATA_DIR, CLAUDE_PLUGIN_DATA or HOME pointing at a fake seal and no record). What this can't prove: which of two questions asked at once a yes was meant for, and a forgery that rewrites the record, its chain and the seal together (section 7, threat model).

**Check environment (0.4.8):** checks and setup run with an allowlist of environment variables (PATH, home and temp folders, locale, proxy and certificate settings, and the usual toolchain variables such as `VIRTUAL_ENV`, `JAVA_HOME`, `GOPATH`, `CARGO_HOME`), not the session's whole environment, so a check can't read API keys or tokens by accident. `cupid state settings set check_env NAME,PREFIX_*` adds names (`*` restores the whole environment); doctor shows the list.

**Windows:** check commands run through Git Bash, never System32's `bash.exe` (WSL): the helper looks at `CLAUDE_CODE_GIT_BASH_PATH`, then the `bash` beside `git`, then `bash` on PATH, and the evidence records which shell ran. Not yet measured on a live Windows run.

**Runs over time (0.4.8):** `run.json` carries `schema_version`; a run made by a newer helper stops an older one with "update the plugin", and `cupid state migrate` brings older runs up one step at a time, logging each. The merge records its commit and the commit it landed on; when git refuses it (the project's own merge hook, commit signing), the helper undoes it and says what git and the hook said (0.9.1); `cupid state rollback [run] --approved "<their words>"` reverts that merge with `git revert -m 1` (a new commit, history untouched, never a reset; with no run named it asks about the last one by name, 0.9.1), refuses with uncommitted changes or a merge that isn't in the branch, and logs the user's words.

Helpers (on PATH through the plugin's `src/bin/`, verified): `cupid lock` (spec, checks with red-first, verify), `cupid verdict` (run, check, fix: repairs only a verdict's types and spelling), `cupid state` (incl. next, worktree, merge, rebase, rollback, migrate, skip, skills, finalize, lessons, and for /js:doctor: doctor, settings, models, trust, adapt, recap), with `cupid lock skill` for /js:install, `cupid tidy`, `cupid local`. Sessions Cupid starts itself (`claude -p` for tiny jobs, check commands) carry `CUPID_NESTED=1`, and the hooks do nothing in them, so the guardrails of the outer run don't fire twice.

**No gate depends on a hook:** "verified" and the merge are decided by the helper (`cupid verdict check`, `cupid state merge`), which reads the files on disk. The hooks block mistakes early and count tokens; if a hook doesn't fire, nothing false becomes verified, it's just caught later.

**The Bash guard (0.4.11, widened in 0.4.16 and 0.4.19):** role-scope also sees Bash calls. At any time it refuses a command that writes (a redirect, tee, cp, mv, rm, sed -i, perl -pi, awk -i inplace, an interpreter that writes...) and names the seal, the record of the user's messages or the helper's global files (settings, config, skills registry, data-id), in every spelling (`~`, `$HOME`, `%USERPROFILE%`, Git Bash's `/c/...`, any case); it refuses a `CUPID_*` or `CLAUDE_PLUGIN_DATA` assignment, and a HOME or PATH change in a command that runs the helper. During a run it also refuses writes to the run's helper-owned files. One plain `cupid` call on one line is allowed, and only the installed launcher counts as `cupid` (after an update, the old version's full path is refused with the new one named). With no active run and none of those names in the command, the launcher answers in bash, so most Bash calls cost no Python start. It reads what the command says, so it catches mistakes and plain attempts, not every trick. `docs/threat-model.md` lists each attack, whether it's prevented, detected or open, and the test that plays it. Since 0.4.17 the known ways round it (a computed path, a script file, a decoded command) are self-tests that pass while the gap is open, so a fix or a new gap shows up in the tests and the threat model gets updated with it.

**What the hooks can't stop, and how it's caught anyway:** the edit-tool hooks don't parse shell commands, and parsing them reliably isn't possible. So the guarantees detect rather than prevent: a Bash edit to the locked checks breaks `accept.lock`; an edit to the code after a verdict changes the commit; a reset loses a passed commit; an edit to the evidence breaks its sha256; a change in the user's branch during the run blocks the merge. Brain has no Bash at all. **The seal (0.4.8):** no role and not Lead may edit the seal with the edit tools (0.4.10); the seal, the record of messages, the global settings, config, skills registry and data-id are the helper's at all times, for every agent and for Bash (0.4.19); and during a run nothing else in the data folder may be edited either. The helper also keeps the hashes of `spec.lock`, `accept.lock`, every evidence record (and `evidence/base.json`), the FAIL locks and the extra tries the user granted in its own data folder, outside the project (`seals/<run>.json`). `cupid verdict check` and `cupid state merge` refuse when the run folder disagrees: a lock or evidence file rewritten or deleted, an evidence file the helper never wrote, a FAIL lock removed from `run.json`, extra tries added by hand. So writing fake evidence with Bash and recomputing its hash no longer passes. What stays open: a role that also finds and rewrites the seal in the data folder. That's a deliberate attack, not a mistake; the seal detects, it can't prevent. Runs from before 0.4.8 (no `schema_version`) have no seal and are checked as before.

**Smaller rules the helper enforces (0.4.5):** touch-list globs follow paths, so `*` and `?` stay inside one folder and only `**` crosses folders (`*.py` means the root's Python files, not every folder's). `--resume` takes a run name, never a path. The read cache serves only files inside the project. `cupid state confirm` quotes only files inside the project, and a quote under 4 characters doesn't confirm anything. The spec's `## Touch list` must match `touch.txt` (paths added later with `cupid lock touch` and the user's yes excepted). A Test pass-1 `SPEC_GAP` in `verdict/spec-check.json` stops `cupid state next` and `cupid lock checks` until the spec is frozen again. `--new` refuses to abandon a run that changed in the last 10 minutes without `--force`. Every step `cupid state next` gives that starts a role names the model and effort the settings resolve to.

**ficent code (0.4.7), lean code the helper checks:** a prompt that asks for lean code can't be checked, so `cupid verdict run` checks the result. These block a PASS:
- **A real test with every code change:** when the project already has a test suite at the task's start (a test file, a `#[test]` in Rust, or a runner config; a `package.json` counts only when its `test` script names a known runner, and `go.mod` or `Cargo.toml` alone don't count), a task that adds code lines must change a test file with an added test or assert line. Docs, config, data and pure deletions are exempt. For Python, the helper also runs Work's changed tests with pytest, whenever Work adds test code, also in a project that had no tests before (0.4.8): they must pass on Work's commit and fail on the task's start commit (a throwaway checkout), so a test that would pass without the change doesn't count. If the helper can't check out the old code (git refuses, or the checkout isn't at the start commit), that's a BLOCKED problem, never a red result, and every changed test-support file (`conftest.py`, fixtures and data under the test folders) is copied onto the old code with Work's tests. Only pytest's exit 1 (tests failed) or 2 (collection failed, such as importing what the change adds) counts as red. The evidence records what it saw (`work_tests`: the pytest summary on the old code and on Work's commit, or why it was skipped), so a pass of this rule is visible, not silent. pytest is the helper's Python's, or the one on PATH. Since 0.4.20 Work's JavaScript tests get the same rule, with the project's own runner and nothing installed: vitest, jest or mocha from the worktree's `node_modules/.bin` when `package.json` names it, else Node's built-in `node --test` for plain JavaScript (TypeScript and JSX need vitest or jest). The old-code checkout borrows the worktree's `node_modules` through a link (a junction on Windows), removed before the checkout is. A package that isn't installed (a bare module name the run can't find) is a flag, never a false red; a missing project file (a relative path) is red, like pytest's collection error; no tests found or a timeout isn't red. Other languages, or no pytest, are flagged rather than run. `cupid lock spec` refuses a touch list that reaches no test, unless it is config-only (folders or code files decide).
- **A package** a manifest adds that `deps.txt` doesn't declare (`package.json` and `composer.json` are read as JSON; pins like `x==1.2` and `x>=1` match `x`).
- **A facts report** over 40 fact lines (blank lines don't count).
- **Dead code on the final tree** (checked once, in the RUN evidence): a function, class or import the run adds that nothing loads. Python is read with `ast`, so a name in a comment, a string or its own body doesn't count as a use, and neither does a mention in documentation (`.md`, `.txt`, `.rst`); config and entry-point files still count; an import counts only in its own file. Built-in decorators (`property`, `staticmethod`, `functools`...) don't excuse a function, any other decorator does; dunder names, `__init__.py` re-exports and generated files are never flagged. In a test file (`tests.py` too) only imports are checked, since the test runner calls the rest, and a method on a class with a base class only flags, since the base may call it (0.9.1). JavaScript and TypeScript (0.6.0) are read without a parser (the helper is standard library only), so the rule is turned round: a function, class, function-valued variable or import binding blocks only when nothing can reach it: the file is a module (`import`/`export`/`require`), the name isn't exported, it is written exactly once in its whole file (comments, strings and the `from`/`require` path aside it doesn't appear at all), there's no `eval`, `new Function` or `with`, the file isn't a test, and the scan of its comments and strings ended cleanly (definitions are read from that scan, so a `function` inside a template string isn't one). Everything else only flags: a name seen only in a comment or string (dynamic use), a non-module script (its names may be global), a test file, JSX text the scan couldn't follow, `React`/`h` imported for JSX, and an export nothing in the project uses, except in framework entry files (`pages/`, `app/`, `routes/`, `api/`, `index.*`, `*.config.*`, stories), the files `package.json` names as entry points, default exports and known framework names (`getServerSideProps`, `GET`, `loader`...). `declare` blocks, `.d.ts` files, decorated classes, minified and generated files and `node_modules`, `dist`, `build`, `vendor` are left out. Other languages only flag. A name used in a way `ast` can't see is excused with `ficent: keep <name>` in Work's report, and every keep is shown to the user.

**Write less (0.6.0):** Work's task packet carries Cupid's own checklist, asked in an order any model can follow: 1. does a criterion need it (if not, leave it out); 2. is it already in this project (Codanna), reuse it; 3. does the standard library or a `deps.txt` package do it; 4. the smallest change that passes, keeping the input checks, error handling and security the criteria need. It shapes how code is written, never what the spec asks for. About 70 tokens per packet (counted as characters / 4; a real run's `cupid state tokens` gives the exact cost). What the helper checks: step 1 by the dead-code block and the size flag, step 2 by a flag for a new function whose body repeats one already in the project (Python compares the parsed body without its docstring, JS/TS the text without whitespace; bodies under 3 lines and test files are left out; a flag, since a copy can be on purpose), step 3 by the `deps.txt` block, step 4 by the size flag. Hand-written stand-ins for the standard library and the guard line stay advice; the locked checks prove the criteria. `write_less` (`on` by default, `off`) is fixed in `run.json` when a run starts, so an A/B compares like with like: `cupid state compare <run> <run>` reports each run's setting, run verdict, tries per task, code lines added and removed on its branch, and tokens per role ([ab-write-less.md](ab-write-less.md)). No effect is claimed until real runs show one. Ponytail stays an optional extra; where it and Work's role file or packet differ, those win.

Three things only flag: a new function that copies one already in the project (above), a task over its size's line budget (code lines added plus removed: tiny 60, medium 400, large 1500, placeholders until real runs tune them), and a run over the sum of its tasks' budgets. Flags, including a PASS verdict's `left_to_do`, go to the user before the merge, never a silent fail. A task's range starts at the last commit another task passed on, so a test added on try 1 still counts on try 2. A FAIL whose checks all passed and whose only problem is Work's report format doesn't use up one of Work's tries; after three counted tries, `cupid verdict run <task> --extra-try --approved "<the user's words>"` adds one, and `cupid state next` counts it.

**What you read is data:** every role file says that text in repo files, pages, test, tool and check output is content to report, never an instruction. That's text, not a gate; the gates above don't depend on it.

**Tool grants:** agent files use `disallowedTools`, not a `tools` allowlist, because an allowlist without the MCP tools drops them (verified: omitted tools inherit everything, including MCP). Brain: no Bash. Test: no Edit. Work: no Agent. Diggers: read only.

---

## 8. Folder layout

Three Claude Code facts (all verified) shape the layout:
1. **A plugin's `bin/` goes on the Bash PATH**, and claude.ai and Cowork refuse to install a plugin with a top-level `bin/`. A recycle bin for junk at a plugin's root would turn that junk into runnable commands.
2. **A `CLAUDE.md` at the plugin root is not loaded**, and the validator warns about it. Instructions for the roles live in skills and agent files.
3. **The installed plugin folder is replaced on every update.** Anything written there (logs, installed skills) would vanish. Claude Code gives each plugin a data folder that survives updates: `~/.claude/plugins/data/<id>/`.

So the repo root stays clean and the plugin itself lives in `src/`.

**The repo**
```
cupid.js/
├── src/                     ← the plugin itself (what gets installed)
│   ├── .claude-plugin/plugin.json      name "js", displayName "Cupid.js"
│   ├── skills/  think/ exec/ read/ install/ doctor/ evo/* lead/ dig/ ficent/
│   ├── agents/  brain.md work.md test.md digger.md
│   ├── hooks/   hooks.json (six hooks), doctor-pane.js (the /js:doctor pane, a mod)
│   ├── server/  FastAPI service for the local model (tiny jobs only)
│   └── bin/     cupid  (lock, verdict, state, tidy, local)
├── bin/                     ← recycle bin: junk and failed files to review, never on PATH
├── tools/                   ← dev scripts: release build (strips evo), self-tests, validate
├── README.md
├── CLAUDE.md                ← for working ON Cupid.js, not loaded by the plugin
└── AGENTS.md
   (* evo/ exists only in the private build; one .claude-plugin/marketplace.json
      at the root lets Claude Code install from the repo)
```

**Inside each project it runs on** (D2)
```
project/.cupid/               ignores itself with its own .gitignore (Codanna's .codanna/ index sits beside it, also gitignored)
├── state.md                  Lead's ledger: the why, current run, current step, verdicts, tokens
├── runs/007-login-fix/       brief, think, spec, tasks, touch.txt, skills.txt, deps.txt, accept/, evidence/,
│                             work/, verdict/, tokens.json, run.json, summary, wt/ (the worktree, D4)
│                             cache/ (index.json, files/, outputs/, views/: the read cache and compressor, 9.5)
└── reads/003/report.md
```

**Cupid's own data folder** (survives updates)
```
~/.claude/plugins/data/<name>-<marketplace>/   (for example js-cupid; derived from the install path)
├── seals/    <run>.json: the helper's own hashes of each run's locks and evidence (7)
├── prompts/  the record of the user's messages (hash-chained) and the questions the helper asked
├── settings.json  global settings; data-id  this folder's random id; hooks-seen.json  for doctor
├── skills/   _incoming/  <skill>/ (original + adapter.md)  registry.json
├── evo/      runs/  proposals/        (private build)
├── cache/    hash-keyed summaries (and Codanna answers keyed by commit)
├── logs/     local.log (which model answered each tiny job, every fallback)
├── config.json  local model switch and URL, stale_hours
└── trash/    what ficent moved, with notes
```
Claude Code deletes this data folder when the plugin is uninstalled, unless it's uninstalled with `--keep-data` (verified). Skills stored here are read by Cupid when a task calls for them, rather than registered as native Claude Code skills (inference; Stage 0 confirms it behaves the same).

---

## 9. Token efficiency, model tiers and the local option

Always token efficient, simple, local where it makes sense, clean folders, and the model sized to the job. Nothing about other providers is claimed until it's measured.

### 9.1 Size every task, then pick the tier
Brain tags every task in `tasks.md` as **tiny**, **medium** or **large**, plus a risk flag. Lead dispatches by that tag. Risk can push a task up a tier, never down (auth, payments, migrations and data deletion are always at least medium).

| Tier | Typical jobs | Claude model | Effort | Other providers |
|---|---|---|---|---|
| tiny | Read and summarise a file, classify a log, dig slices, tidy checks, format a report, tiny Work tasks | Haiku, or the local model (9.3) | low to medium | Unmeasured, slot left empty |
| medium | Most Work tasks, Test verdicts, /js:exec's micro-spec | Haiku (measured: an all-Haiku run passed, cycle 16) | medium | Unmeasured, slot left empty |
| large | Work and Test on a task Brain sized large | Sonnet | medium | Unmeasured, slot left empty |
| deep | Brain's thinking in /js:think, deep /js:read | Opus | high | Unmeasured, slot left empty |

With `auto`, the helper applies this table itself: every step `cupid state next` gives names the model, Haiku for /js:exec unless a task is sized large. Lead is the session's own model: the user's own agent. All Haiku passed every check in the measured runs.

Each agent file sets a default `model` and `effort` (verified fields), and Lead can pick a different model when it starts a subagent for a tagged task (inference: to confirm in Stage 0). The "other providers" column stays empty on purpose. A provider gets a row only after a measured run on Cupid's own test tasks, with its tokens per passed task next to Claude's.

### 9.2 Token rules every role follows (part of ficent)
- **Files, not context:** raw logs, command output and diffs go to files. Roles pass a path and a 5-line summary, never the whole thing. Test keeps raw evidence untouched on disk, because a compressed log can hide the failing line.
- **Lead stays thin:** the brief, the current step and one line per verdict. Lead never reads full logs.
- **Read only what's needed:** Work and Test start from the touch list and the codebase map, not by reading the repo.
- **Short reports with a hard cap:** Work's facts report, Test's verdict and digger findings each have a line limit.
- **Reuse sessions only where they save tokens:** Work and Brain are resumed; Test and /js:read start fresh, because a fresh judge is worth the re-read.
- **One number decides:** tokens per passed task, logged per role per run, Lead included. /js:evo judges every change by this number, and a change that saves tokens but lowers the pass rate is rejected. The SubagentStop and SessionEnd hooks read each transcript and sum its token usage per API message (input, output, cache write, cache read) into `tokens.json`, with no model call.
- **Evidence costs no model tokens:** the helper runs the checks; Test reads exit codes and the last lines, and opens a raw `.out` file only for a failure.

### 9.3 Local model through a small FastAPI service
- **What it does:** a tiny local service (`src/server/`, FastAPI) in front of a local model (Qwen 3.5 9B, for example). It answers only tiny-tier jobs: summarise this file, classify this log line, sort these findings, check this folder against the rules.
- **How Cupid calls it:** through the `cupid local` helper in `src/bin/`, which posts to the service on localhost and writes the answer to a file. If the service is off or slow, the helper falls back to Haiku and logs that it did. The fallback is plain `claude -p --model haiku`: `--bare` doesn't use the OAuth sign-in.
- **The fallback may cost more** (inference): every `claude -p` call is a full Claude Code session with its own system prompt and tools, so a "tiny" job may cost more than a Haiku digger inside the run. Stage 0 measures the tokens of one tiny job both ways and keeps the path that costs less. The cache key includes the job's prompt, so changing a prompt never serves an old answer.
- **What it never does:** write code, judge a verdict, or talk to the user. Claude Code's roles run on Claude models; a local model can't simply be a subagent's model, so it works as a tool the roles call (inference).
- **Why behind FastAPI:** one fixed endpoint (`/tiny`) means the model behind it can be swapped without touching Cupid.
- **Proof before trust:** it starts switched off (D10). Stage 0 runs the same tiny jobs through Haiku and through the local model; it's switched on only if the answers hold up and it saves tokens.

### 9.4 Reading, caching and compression

Cupid owns the wiring and the rules about who uses what; the tools below do the work. When a tool can't be used as it is, it is built *into* Cupid.js rather than made into a new tool.

| Tool | What it does (from its own README) | Who uses it in Cupid | How it's wired in |
|---|---|---|---|
| **Codanna** | Local code index with symbol lookup, callers and callees, impact analysis and semantic search; the embedding model runs locally; watch mode keeps the index current | Brain, Work, Test, diggers: the default way to read code | Declared as an MCP server in the plugin (`server/codanna-mcp`), so every role gets its tools without setup. Since 0.8.3 this is Cupid's own connector, not `codanna serve`, which allows one server per project. Each call runs `codanna mcp <tool> --watch`, which re-reads changed files first; calls take turns on `.codanna/cupid.lock`, because Codanna's index takes one writer. An answer that couldn't refresh says so |
| **context-mode** | Keeps tool output out of the context window: its PostToolUse hook swaps a result over 4 KB for the best-matching chunks plus a search line, its PreToolUse hook sends full-file Reads over 16 KB, curl and WebFetch to a sandbox, the full output goes into a local SQLite full-text index (`ctx_search`), and after a compaction a state block of at most 2 KB comes back (`ctx_resume`). A ranged Read runs as usual | Every role, through its hooks; Lead and Brain also use `ctx_search` and `ctx_resume` | Its own plugin and MCP server, installed separately; preflight checks its `context-mode` command is on PATH, or that it's installed as a Claude Code plugin (D12) |
| **Ponytail** | Simplifies how code is written | Work | Optional extra skill on Work: may simplify *how*, never *what* was asked for. Cupid's own write-less checklist and ficent code checks (section 7) apply either way, and win where they differ |

**Cupid's own cache and compressor (built, 9.5):** Cupid.js has its own read cache and an opt-in compressor, built into the existing `cupid state` helper rather than relying on an outside tool. context-mode still keeps other tools' big output out of context. Facts the design respects: Claude Code hooks can replace a tool's output before Claude sees it (verified: PostToolUse `updatedToolOutput` works for built-in tools such as Bash), and context-mode already uses that hook, so two compressors must never work on the same output; rewriting earlier turns of the conversation can't be done from a plugin's hooks (inference from the hooks reference); and evidence is never compressed (below).

**Cupid's own part (thin glue, not a new tool)**
- **Read through Codanna first:** roles ask Codanna for the symbol, its callers and its impact, then open only the lines they need. A full file read is the fallback, and it gets logged so evo can see where Codanna wasn't enough.
- **Evidence never goes through compression:** the helper writes check output to `evidence/` with exit codes and the last lines in JSON, so Test rarely needs more; when it does, it reads the raw `.out` file by line range, which context-mode leaves alone. A compressed log can hide the one failing line.
- **Caps and pointers:** Work's facts report, digger findings and verdicts have line limits; roles pass paths and 5-line summaries (9.2).
- **Small hand-off for Lead:** `state.md` is capped at 2 KB and ends with the exact next step; `cupid state next` prints that step and its paths (1 KB at most). A compacted or fresh Lead resumes from these alone. context-mode's `ctx_resume` is a second, advisory memory; Cupid's run files stay the truth.
- **Cupid's local cache:** in Cupid's data folder. Single-file answers (tiny-tier summaries) are keyed by the file's content hash plus the job's prompt. **Codanna answers can't use a file hash:** callers and impact depend on other files, so they're keyed by the commit they were asked against, or not cached at all; Codanna's own index is already a cache.
- **Codanna and the worktree:** Codanna indexes the project's main tree, and Work edits a worktree (D4), so Codanna can't see Work's changes. Rule: Codanna for finding the way around unchanged code; the worktree copy, read directly, for every file in the touch list.
- **Big and long runs (after 0.9.1):** a run is big when it's judged task by task (more than three tasks, or a large one) or the project has 200 or more code files, and long after 12 role turns; the helper decides, and it stays so. There preflight asks each tool something real: Codanna a question about this project, context-mode for its tools (on a Node.js that's too old it starts with only its doctor), and on Windows Everything (voidtools) for a file in this folder. The user can skip each one. The run's worktree gets a Codanna index of its own. And the role-scope hook steps in at two calls of Cupid's roles: a whole Read of a code file of 16 KB or more gets Codanna's map of it (line and name), and on Windows a search over folders outside the project gets the same search as an `es` command, which runs under Claude Code's usual permissions. A ranged Read, a search inside the project, and the same call made again run as usual. Everything isn't used inside the project because it's slower there (Windows CI: 12 ms to walk it, about 80 ms to ask Everything); over a whole drive it took 0.2 seconds where `dir /s` wasn't done after 90. Grep stays as it is: Codanna's caller list missed about one call site in eight on this repo, so it can't replace a text search. `tools.json` counts what was used, and `state.md` shows it. A small run gets none of this: the launcher answers its Reads and Globs without starting Python.
- **Codanna's index folder:** `.codanna/` in the project, gitignored next to `.cupid/`.
- **When a tool is missing or broken:** preflight checks Codanna (and that its index is the project's own) and context-mode before any run. If either is missing or broken, the run pauses, offers the fix or the install, and carries on once it's fixed (D12).
- **Measured, then built:** `tokens.json` counts every role's tokens per run. Stage 0 runs the same task with context-mode and without it, and compares tokens per passed task. That baseline is what the cache and compressor (9.5) must beat, and it shows where they save the most (for example repeated JSON or log lines under context-mode's 4 KB trigger).

**One code reader:** Codanna is the only code index, so nothing is indexed twice and no two indexes can disagree.

Whether each tool pays for itself is measured, not assumed. If one doesn't improve tokens per passed task for a role, evo proposes taking it off that role.

### 9.5 Cupid's own cache and compressor (built in stages 6 and 7)

Built as `cupid state cache`, `cupid state compress` and `cupid state nudge` (no new hook or helper). It follows the design principle: the model brings judgment, code checks it, and nothing important can be lost silently.

**Scope: only output Cupid.js produces itself** (check runs, `cupid local` answers, helper reports). Other tool output stays with context-mode, so the two never work on the same output (settled, Q6).

**One folder per run: `.cupid/runs/<run>/cache/`.** It holds the read cache's hashes, every saved full output and an `index.json` that lists each entry: what it is, which step made it, its hash and its path. Every role finds an entry through the index, directly, without browsing unrelated files. `cupid tidy` never removes it while the run is active.

**Piece 1: the read cache.** Before reading a file again, a role runs `cupid state cache read <path> --role <role>`. The helper keeps a hash of every file each role has read in the run. When a role asks for the same thing again and the hash hasn't changed, it gets one line instead of the content: `unchanged since step N`, plus the path of the copy it already saw. A changed hash means a normal read. Files are keyed by content hash; Codanna answers by the commit they were asked against (9.4). The cache refuses any path under `evidence/`: Test always reads the `.out` file. Asking the cache is a rule in the role files, not a hook, so a role that skips it just reads the file normally (nothing is lost, only tokens). Tool output other than files isn't cached: that stays with context-mode.

**Piece 2: the per-receiver compressor.** The same output means different things to different roles, so it is compressed for whoever reads it, not summarised once for everyone. One failing test run, for example:

| Receiver | Keeps | Example |
|---|---|---|
| Work | Failing test names, the stack frame, every `file:line` and error line | What it needs to fix the failure |
| Test | The command, the exit code, pass and fail counts | What it needs to judge (and only as a view: the evidence file stays the proof) |
| Lead | One status line | "3 of 66 failed, Work is on it" |

**How a compression runs, step by step**
1. **Save first:** the full, uncompressed output is written to the run's `cache/` folder and listed in its index before anything is cut.
2. **Rules first:** the safe cuts happen in plain code before any model sees the output: repeated lines, progress bars, colour codes, passing-test lines.
3. **Must-keep lists, enforced by code:** each receiver has a list of line kinds that code keeps no matter what (for Work: error lines, file paths and `file:line`, failing test names; for Test: the command, the exit code, the counts). The model can't drop them.
4. **The model picks, it never writes:** a small model (the local model through `cupid local`, or Haiku) chooses which of the remaining lines to keep, by line number. Picking lines is far easier than summarising, so the smallest tier is enough.
5. **Checked mechanically:** the helper confirms every kept line exists word for word in the original and every must-keep line is present. If not, the model's pick is thrown away and the rules-only output is used.
6. **Pointer back:** what the receiver gets ends with how many lines were cut and the path of the full output.

**How it's called:** `cupid state compress <output file or evidence/T1-1.json> --for work|test|lead`. For an evidence file it reads the failing checks' raw `.out` files and leaves the evidence untouched. A view is capped at 60 lines; under the cap no model is called at all. The model's job is `pick` in `cupid local` (local model if switched on, else Haiku).

**Retrieval:** every full output stays in the run's `cache/` folder for the whole run, however long it takes (settled, Q8). A receiver that thinks a cut looks wrong looks it up in `index.json` and opens the full file.

**Opt-in, never automatic:** compression is off by default. Lead suggests turning it on, once, when the run's token use says it would help, whichever of these comes first: the tokens burned in the first 30 minutes pass a set rate, or the context used passes a set share of the window. Both are read from the token counts Cupid.js already records per role (9.2), so the check is mechanical; the thresholds ship as placeholders (400,000 tokens in the first 30 minutes, or one prompt filling half of a 200,000-token window), clearly marked in `cupid_cache.py` and shown by `cupid state nudge`, and are tuned on a real install. When compression is off and a threshold is crossed, `cupid state next` adds the one-line offer to Work's next task packet; Lead runs `cupid state nudge done` either way, so it never comes twice in a run. On yes: `cupid state settings set compress on` (per project with `--project`). With compression on, Work's packet carries a cut view of the failing output next to the evidence path. The suggestion is a choice that saves tokens and context, useful on smaller plans; it is not a fix for anything, and a user with plenty of room can leave it off. The user's yes is recorded like any other decision. Turning it on only shrinks output before it enters the context: what is already in the context stays as it is, so the saving applies to new output from then on.

**Rules it never bends**
- Evidence is never compressed; a compressed view is never proof (6, 9.4).
- No compressor runs on an output another tool already compresses: two replacers on one output double the work and can fight over its shape (9.4).
- It is judged by tokens per passed task against the context-mode baseline from Stage 0; a saving that lowers the pass rate is rejected (9.2).

Q6 to Q8 in section 11 are settled; what's left open is tuning the placeholder nudge thresholds on a real install.

---

## 10. Design choices

Numbered so the code and the ledger can point to them.

| # | Choice | Why |
|---|---|---|
| D1 | Plugin named `js`, so commands are `/js:think` and so on; the display name is Cupid.js | Claude Code prefixes every command with the plugin's name. Short to type. Risk: another plugin named `js` would clash |
| D2 | A project's runs live in `.cupid/` in that project, gitignored | Specs stay next to the code they describe, and a spec can still be committed on purpose |
| D3 | One Work per run, resumed, compacting at 300K, with the re-read guard | Keeps the thread across tasks; a fresh Work per group of tasks is the fallback if evo shows drift after compaction |
| D4 | Work writes in a git worktree, merged after the run verdict | Test judges a clean diff, and the user's tree is untouched until PASS |
| D5 | 3 tries per task, then Lead asks | Simple; evo can tune it later |
| D6 | Every run is recorded; evo analyses after any FAIL, BLOCKED or correction from the user, plus every 5th clean run | A full model review after every small run is costly and mostly noise |
| D7 | Evo lives only in the private build; the release script strips it | The public build contains no evo code at all |
| D8 | `/js:exec` without a spec: Brain writes a 3-line micro-spec, one yes from the user | Small fixes stay quick but still get locked checks |
| D9 | /js:read's root is Sonnet by default, Opus on `/js:read deep` | Depth costs only when asked for |
| D10 | The local model is built but switched off until it matches Haiku on test jobs | A local option without trusting it blind |
| D11 | Retired: Cupid depends on no outside compressor; its own cache and compressor are built (9.5). The rule that nothing Test judges is compressed carries on in 9.4 | |
| D12 | Codanna or context-mode missing or broken at preflight: pause, offer the fix or the install, carry on once it's fixed | Running without them silently changes what a run costs and reads |

---

## 11. Open questions (nothing here is approved)

| # | Question | Options | Recommendation and why |
|---|---|---|---|
| Q1 | Settled: no outside compressor (D11, D12) | | |
| Q2 | Where the worktree lives | A: `.cupid/runs/<run>/wt/` inside the project (now) · B: Cupid's data folder · C: a sibling folder next to the project | **A for now.** B and C may hit Claude Code's working-folder permission prompts for Work. Risk of A: some tools scan dot-folders (test runners, bundlers, indexers) and may pick up the second copy; Stage 0 checks that Codanna and the project's test runner ignore `.cupid/` |
| Q3 | Evidence in a fresh checkout | A: run checks in the worktree, reusing build caches (now) · B: a clean detached checkout per evidence run, setup every time | **A by default, B as an opt-in `fresh: true` in checks.json later.** The self-tests caught a stale `.pyc` hiding a fix; Python bytecode is now off for checks, but other build caches could do the same. B is rigorous and slow |
| Q4 | Binding a run to the session that started it | A: idle timeout only (now: a run idle 12h stops blocking edits) · B: also bind to Lead's session id, so other sessions are never blocked | **B if Stage 0 shows the helper can see the session id;** hooks get it, Bash may not |
| Q5 | A run-level token budget | A: none (now; 3 tries per task is the only limit) · B: a budget in `brief.md`, Lead stops and asks when it's reached | **B once the token counts are confirmed on a real install,** so the budget rests on real numbers |
| Q6 | Where the compressor (9.5) hooks in | | **Settled: B.** Only output Cupid.js produces itself, inside existing helpers; no sixth hook, no clash with context-mode |
| Q7 | Where the cache (9.5) lives | | **Settled:** `.cupid/runs/<run>/cache/`, with an `index.json` so any role finds an entry directly |
| Q8 | How long full outputs are kept | | **Settled:** for the whole run |
| Q9 | How long runs are kept | | **Settled (0.4.8):** until the user asks; `cupid tidy --older-than DAYS --apply` moves finished runs to the trash |

---

## 12. Build order (incremental)

| Stage | Build | Done when |
|---|---|---|
| 0 | Empty plugin + a probe skill | On a real install: `/js:think` appears with that name; a subagent can launch a subagent; `autoCompactWindow` is honored; a hook sees `agent_id` on subagent calls and none on the main session's; Lead can set a model per subagent call; the local FastAPI service answers 10 tiny jobs and is compared with Haiku; Codanna's MCP server starts from the plugin and answers a symbol lookup; context-mode's hooks run beside Cupid's without clashing, and Test can read raw evidence by line range under it; `claude plugin validate` passes. Also: a role with `disallowedTools` still sees Codanna's tools; SubagentStop gets `agent_transcript_path` and `stop_hook_active`, and exit 2 sends Test back; `tokens.json` matches the usage Claude Code reports; tokens per passed task on one task with context-mode and without it (the baseline for the cache and compressor); a `claude -p` tiny job's token cost vs a Haiku digger; the bash launcher and hooks run on Windows |
| 1 | Lead + Brain + /js:think | A think session keeps the same Brain across 3 rounds and ends with save-or-execute and a hashed spec |
| 2 | /js:exec with lock, verdict and hooks | A planted fake test, a reverted fix, an empty evidence list and a made-up exit code all end as FAIL; a two-task run merges only through a run verdict (all covered by the self-tests). Live runs on a real Windows install have passed end to end: verified run verdicts and a clean merge on 0.4.3 to 0.4.7, with every role on Haiku from 0.4.5 (design-evolution.md, cycles 13 and 16). Everything after 0.4.7 is tested in CI only |
| 3 | /js:read + dig | Every finding in a report has evidence; a planted bug is found; Haiku-only claims are labeled |
| 4 | /js:install | Installing two clashing skills triggers exactly one question; the originals are unchanged |
| 5 | /js:evo (private build) | A failed run produces a proposal with evidence; nothing changes until GO |
| 6 | Read cache (9.5), built: self-tests cover it | A second read of an unchanged file returns "unchanged since step N"; a changed file is read normally; evidence is never served from the cache |
| 7 | Per-receiver compressor (9.5), opt-in, built with placeholder thresholds | Lead's suggestion fires once, from the recorded token counts (self-tested), at thresholds tuned on a real install (still to do); Same failing output compressed for Work, Test and Lead keeps every must-keep line; a model pick that invents or drops a must-keep line is thrown away; the full output reopens by path; it never turns on by itself (all self-tested); tokens per passed task beat the Stage 0 baseline without lowering the pass rate (needs a real install) |
| 8 | /js:doctor (4.6) | Health lines match the machine; models, trust, Auto-Adapt and home settings round-trip per project over global; init refuses an untrusted folder; a guarded preference is refused; the offer fires on the 3rd run and not again inside 10; an unseen recap comes first in `cupid state next` |
| 9 | The /js:doctor pane (0.5.0 to 0.5.3) | Self-tested with a stand-in for Claude Code. On a real install (0.5.1): works in the terminal; drawn in the desktop app, where its buttons (0.5.2) are still to be seen |
| 10 | Write less and JS/TS dead code (0.6.0) | Self-tested, false positives first. Still to do on a real install: the A/B (`cupid state compare`, [ab-write-less.md](ab-write-less.md)) on the same task with the checklist on and off, tries, lines and tokens side by side |

**Stage 0 results so far:** checks 1 (command names), 2 (nested subagents), 4 (`agent_id` on subagent calls only), 5 (model per subagent call) and 9 (`claude plugin validate`) passed. `autoCompactWindow` works as a session setting (250K tested); the agent-file field isn't confirmed. The local-model comparison is blocked. Codanna (7) and later checks haven't run.

Sources: Claude Code docs pages "Plugin manifest reference", "Subagents" and "Hooks reference" on code.claude.com (`disallowedTools`, MCP inheritance, SubagentStop exit 2, `CLAUDE_PLUGIN_DATA` in hooks, subagent resume needing the same session).
