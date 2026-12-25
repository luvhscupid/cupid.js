# Feature audit (0.8.1, Dec 23, 2026)

Every shipped feature, end to end. Asked for after win-picker failed twice and clip-drop took too long, and redone after an independent check found that 0.8.0's own tests passed while a correct run of two or three small tasks couldn't: the tests wrote the files a run expects by hand instead of doing what each step says.

**The standard now:** a feature that hands out instructions counts as working only when following those instructions to the letter gets to the end. For a run, that means following `cupid state next` and each packet as written: Work runs the packet's own commit and diff commands and writes the report it names, Test runs the command it's given and judges from the checks' exits, Lead does only what the step says (`LiteralWalkTests`, and the replays that walk a run the same way). Each line is one of:

- **walked:** following its own instructions reaches the end, in a self-test or a replay.
- **tested, not walked:** a test drives the real `cupid` command and checks what it produces, but no test follows its instructions from `state next` to the end. Listed so nothing claims more than it is.
- **tested directly:** not a flow with instructions (a guard, a check, a setting): a test feeds it the real event and checks the answer.
- **unfinished:** it doesn't do what its name says yet.

"Seen live" means seen on a real install with a real model. Most of what came after 0.4.7 hasn't been: that's what the planned win-picker run is for.

## Walked to the end (0.8.1)

| Walk | What it covers |
|---|---|
| 1, 2 and 3 small tasks, judged once | build each task, one run verdict, merge |
| 4 tasks, and 2 with one large | judged task by task, run verdict, merge |
| every task wrong on its first try | each task's own 3 tries, then merge |
| a task wrong three times (both modes) | stops for the user (D5) after exactly 3 tries |
| Work answers BLOCKED (both modes) | stops until a decision is logged, then goes on to the merge |
| a report that doesn't match git | goes back to its own task as a report fix, costs no try, then merge |
| a Work that stopped after its commit (both modes) | a fresh Lead resumes from `state next`, the packet says the commit is there, merge |
| after the merge | finalize, summary, end |
| Work BLOCKED on a later task (2, 3 of a small run; 3 of 4) | shown to Lead, decided, then merge |
| a commit message in Work's own words (both modes) | counts as the task's try, merge |
| a commit nobody claims (both modes) | one step that ends it (claim it in a report), merge |
| a wrong report in a run judged each | report fix, merge |
| a rebase in the middle of a small run | report hashes updated, merge |
| every field of run.json edited in turn | refused, and no helper write records it |
| an unused import, or a file outside the touch list, with Test saying PASS anyway (2 and 4 tasks) | the refused PASS goes to Work, which fixes it, then merge (0.8.2) |
| a commit rewritten after its report (2 and 4 tasks) | the report fix names the commit in the history, merge (0.8.2) |
| Work answers each FAIL with no new commit (2 and 4 tasks) | each answer is a try: the three-try stop after three (0.8.2) |
| a Test that writes the same bad verdict again and again | stops for the user on the third, and goes on after their decision (0.8.2) |
| three tries used in a small run, the user says one more | Work gets a fourth (0.8.2) |
| a FAIL over unused code in task 2 of a small run | goes to task 2 (0.8.2) |
| the record lost after the run verdict, recovered with a yes | keeps judging once, no Work, merge (0.8.2) |
| the helper stopped between its two writes (re-lock, touch, step), after git's worktree, rebase or merge | `next` says to run the same command again, which finishes it with no question (0.8.2) |
| random walks (`tools/random_walk.py`): 1 to 5 tasks, both modes, roles that pick at random between honest work and every known mistake, a user's commit and stops in the middle | ends within a cap of paid steps; lands right code when the roles turn honest in time; never lands wrong code. Eight seeds in the suite, hundreds by hand (0.8.2) |
| every walk | fails if `state next` gives the same step twice with nothing changed |
| replays | 39 bug replays and 25 guards, among them win-picker 001 and clip-drop 001 whole and four that walk packets to the letter |

## Modes

| Feature | Status | Proof | Seen live |
|---|---|---|---|
| /js:think: plan, then save or execute | tested, not walked (the plan is a model's job; the freeze and hand-off are tested) | NextAndHandoffTests, CheckedStepsTests | 0.4.3 to 0.4.7 |
| /js:exec: preflight, lock, build, judge, merge | walked (fixed in 0.8.0: an update or re-lock mid-run made a run impossible; fixed in 0.8.1: a correct run of 2 or 3 small tasks couldn't pass) | 33 replays (win-picker 001, clip-drop 001 whole), JudgeOnceTests | 0.4.3 to 0.4.7; 0.7.x failed (that's the fix) |
| Judge once for small runs | walked (new in 0.8.0, broken for 2 and 3 tasks until 0.8.1) | LiteralWalkTests, JudgeOnceTests, replays `bug_small_run_to_the_letter`, `guard_d_*` | no |
| /js:read: a review report | tested, not walked (the folder had no test until this audit) | Release081Tests read-mode test | no |
| /js:install: quarantine, look, adopt | tested, not walked | Fixes061Tests, Stage5Tests | no |
| /js:doctor: health, models, settings | tested directly | DoctorTests, DoctorLookTests | 0.5.1 (terminal) |
| /js:doctor pane | tested directly, with a stand-in for Claude Code | DoctorPaneTests, tools/doctor_pane_test.mjs | drawn on 0.5.1; its buttons never seen on a real screen |
| /js:evo (private build) | fixed in 0.7.3 (nothing said an analysis was due) and 0.8.0 (a run Test blocked counted as clean) | LearningReachesTheRunTests, features.py | no real analysis yet |

## The run's proof

| Feature | Status | Proof |
|---|---|---|
| Red-first lock of the checks | tested directly | StateAndLockTests, ChecksThatProveNothingTests |
| Evidence only from the helper, raw outputs hashed | tested directly (the raw-output hash had no test until this audit) | VerdictTests, AdversarialTests, Release081Tests raw-output test |
| The seal outside the project | fixed in 0.8.0 (an unreadable seal was erased; run.json could switch it off; any unsealed record blocked every verdict) and 0.8.1 (judging again re-made a deleted seal as trusted; the judging mode wasn't in it; dropped lock hashes went unnoticed) | Round3Tests, replays `bug_seal_erased_*`, `bug_forged_schema_zero`, `bug_seal_deleted_then_judged`, `bug_judge_mode_edited`, `guard_c_*` |
| Run verdict as the merge proof | walked (changed in 0.8.0) | replays `guard_a_*`, VerdictTests |
| Judging a task again with no new Work | walked in the replays (new in 0.8.0); a stray commit shows in a small run too since 0.8.1 | replays `bug_judge_again_needs_work`, `guard_b_unreported_change`, `bug_stray_commit_small_run` |
| A FAIL locks its try | tested directly | Round3Tests |
| Retry budget and extra tries | walked to the D5 stop (fixed in 0.8.1: three tasks shared three tries); the extra try itself is tested, not walked | LiteralWalkTests, JudgeOnceTests, replay `bug_three_wrong_tasks` |
| Verdict reuse when the tree didn't change | tested directly | RunVerdictReuseTests |
| `__pycache__` and the check lock | fixed in 0.8.0 (a check run by hand broke the lock); planted bytecode is never loaded | replays `bug_pycache`, `guard_poisoned_pycache` |
| Checks see a short list of environment variables | tested directly | Round3Tests, UnknownAgentTests |
| Screen checks, run last after a yes | tested, not walked (new in 0.8.1) | Release081Tests |

## What needs a yes

| Feature | Status | Proof |
|---|---|---|
| Approvals as a question, then the user's own reply | tested directly | ApprovalTests, ApprovalLifecycleTests |
| One yes for questions asked together; side remarks | tested directly (0.7.2) | AskLessTests |
| The yes that freezes a revised plan covers its re-lock | fixed in 0.7.3 (two freezes in one second) | AskLessTests |

## Guards (hooks)

| Feature | Status | Proof |
|---|---|---|
| main-edit, role-scope, folders (edit tools) | tested directly | HookTests, AdversarialTests, Review4Tests |
| Bash guard on the helper's files | tested directly (best effort; the threat model lists what gets through) | BashBypassTests, Review4Tests |
| SubagentStop: verdict re-check, tokens | tested directly | HookTests, LiveRunFixTests, TokenAndSandboxTests |
| SessionEnd: Lead's tokens (and evo in the private build) | tested directly | HookTests, LiveRunFixTests, EvoTidyReleaseTests |
| UserPromptSubmit: keeps the user's messages | tested directly | ApprovalLifecycleTests |

## Planning and size

| Feature | Status | Proof |
|---|---|---|
| Spec shape, `## Setup`, tasks sized and mapped | tested directly | CheckedStepsTests, SetupStageTests |
| Side effects: ask before a retry | tested, not walked | Stage5Tests |
| A new app's first run is a slice; `## Later` | tested directly at the freeze (new in 0.8.1) | Release081Tests |
| `## Machine` checked at the freeze | tested directly (new in 0.8.1) | Release081Tests |
| A carried replacement run (`--from`) | tested, not walked: the test follows `state next` for the judging but writes the plan by hand (new in 0.8.1) | Release081Tests |
| Size flag per task | fixed in 0.8.0 (it counted other tasks' lines) | replays `bug_size_flag`, `guard_real_size_flag` |
| A repo with no commit | fixed in 0.8.0 (a crash) | replay `bug_empty_repo` |

## ficent code and write less

| Feature | Status | Proof |
|---|---|---|
| A test with every code change; Work's tests red-first (Python, JavaScript) | tested directly | FicentCodeTests, Round2Tests, JsRedFirstTests |
| Dead code (Python as code, JavaScript where certain) | tested directly | FicentCodeTests, FicentJsTests |
| Undeclared dependencies | tested directly | Round2Tests, VerdictTests |
| Copied functions, over-budget diffs: flags | tested directly | CopiedCodeTests |
| The write-less checklist in Work's packet | tested directly that it's sent; whether it helps isn't measured | WriteLessTests |

## After the merge

| Feature | Status | Proof |
|---|---|---|
| Setup stage, one step at a time | tested, not walked; a run with setup `none` is walked to its end | SetupStageTests, LiteralWalkTests (never run on the PC) |
| Finalize: architecture review and backlog | walked | NextAndHandoffTests |
| Lessons (`lessons.md`, the "fix it?" list) | tested directly | NextAndHandoffTests, Stage5Tests |
| Incident note after a failed run | a rule in Lead's skill only; nothing checks that it's written | none |
| Rollback by `git revert` | tested directly | Round3Tests, ApprovalLifecycleTests |
| Rebase when the branch moved | tested directly | VerdictTests |
| Recap after idle | tested directly | DoctorTests |

## Learning, tokens, cost

| Feature | Status | Proof |
|---|---|---|
| Auto-Adapt preferences | fixed in 0.7.3 (never read) and 0.8.0 (Brain missed changes mid-run, ten preferences pushed out the step's files, one long one hid the rest) | LearningReachesTheRunTests, features.py; whether a model follows them isn't provable here |
| Tokens per role and per stage; compare runs | tested directly | TokenAndSandboxTests, WriteLessTests |
| Handoff formats | tested directly; which format is cheaper isn't measured | HandoffFormatTests |
| Read cache and cut views of failing output (on by default) | tested directly | CacheTests, CutViewTests; that a weak model repairs code as well from a cut view isn't shown yet |
| dig swarm and `cupid state confirm` | tested directly | CheckedStepsTests |
| Trusted folders, home move, workspace | tested directly | HomeMoveTests, DoctorTests |
| Auto-update setting | tested directly; a real update arriving never seen | AutoUpdateTests |
| Claude Code sandbox (opt-in) | tested directly that it's required when on; never tried on WSL2 | TokenAndSandboxTests |
| `cupid tidy` | tested directly | EvoTidyReleaseTests |
| `cupid state migrate` | tested directly | Round3Tests |

## Unfinished

| Feature | What it does now | What's needed |
|---|---|---|
| Local model (`cupid local`, `src/server/`) | the server answers 503 and every call falls back to Haiku; the README says so | the user's call: finish it (a real local model behind the FastAPI stub) or remove it |

Two checks had no test of their own and got one in the first pass of this audit: `cupid state read` and the raw-output hash. The second pass added the walks above; the flows still marked "tested, not walked" are the next ones to walk. Nothing else was found that produces output nobody reads. The user decides on the local model; until then it stays a labelled stub.

## Lessons against the helper (Dec 23, 2026)

Each lesson in the project's lessons file, checked against this release: **enforced** (the helper checks it and refuses, with the check or test named), **role text** (written in a skill or agent file, nothing checks it), or **not covered**.

| Lesson | Coverage | Where |
|---|---|---|
| Follow the instructions word for word in a test | enforced in the tests | LiteralWalkTests, the walking replays, the repeat guard in `state next` |
| Start with the smallest thing the user can use | enforced for a new app only; role text for an existing project | `spec_shape_problems` (6 criteria, 3 tasks, none large); Brain's first-slice rule |
| Tie proof only to what decides whether the code works | enforced | run verdict as proof, superseded task verdicts; replays `bug_update_mid_run`, `bug_win_picker_001` |
| Every refusal needs a next step that can work | enforced for the run's steps; not for every command's own error | every verdict refusal has an owner (`REFUSAL_OWNERS`, `RefusalOwnerTests` reads the source), `evidence_fix`, BLOCKED stop, D5 stop with its command, repeat guard and the three-time limit, "run it again" after a stop in the middle; walk tests |
| The builder doesn't clear its own release | process, outside the helper | the separate checker and replays |
| Look at the real machine before freezing | enforced when the plan lists `## Machine`; role text to list it | `machine_problems` at the freeze; preflight's first-commit check |
| Every task has a check a machine can run | enforced | lock refuses an all-manual task (Fixes061Tests) |
| Checks that take over the screen run last | enforced | `screen` checks: run verdict only, last, after a yes, measured again on a miss |
| Keep new ideas for the next run | role text, with a helper command | `cupid state later add`; a mid-run spec change still needs a freeze and the user's yes |
| Show the setup work before the yes | enforced that `## Setup` exists; role text that Lead shows it | lock refuses a spec without it; `state next` tells Lead to show it |
| Carry passed work forward | enforced when the run is started with `--from` | Release081Tests; nothing makes Lead use `--from` |
| Don't update the plugin mid-run | enforced that an update can't break the run; the version note tells Lead | replays from 0.7.2 and 0.7.3; never seen on the PC |
| Judge small runs once | enforced | `planned_judge`, sealed mode |
| Don't let format cost a try | enforced | report problems cost no try; report fix step |
| BLOCKED isn't built | enforced | `work_blocked`, walk tests |
| Each task its own tries | enforced | `task_tries`, replay `bug_three_wrong_tasks` |
| One change, one question | enforced in part | one yes for batched questions (AskLessTests); asking less is role text |
| A normal yes has to count; a no never does | enforced | approval parser (AskLessTests, ApprovalTests) |
| Never write an approval for the user | enforced for the session's own record | approvals need the user's own message; a prompt's yes before the question is refused |
| Ask everything before an unattended part | not covered | nothing tells Lead which yeses a run will need, or that `claude -p` can't get one |
| Rules in code hold, rules in text get ignored | the principle behind this table | |
| One clear action per step, with the exact command | not covered for Work's packet | the packet is one long sentence of about ten instructions |
| Never let a role report its own proof | enforced | evidence only from the helper |
| A check must fail first | enforced | red-first lock |
| An independent Test earns its cost | enforced | Test is a separate session; Work can't write verdicts |
| Haiku everywhere can do a small job | measured on tiny runs only | PC runs 0.4.4 to 0.4.7 |
| Cost follows Lead's turns times its context | not covered | no context limit or turn budget for Lead; a fresh Lead per step is designed, not on |
| A budget cap covers one call | not covered | the helper doesn't know about `--max-budget-usd`; a run plan has to split it |
| Status shouldn't cost much | not covered | doctor's cost isn't measured or capped |
| Measure before redesigning | process | |
| Test every loosening with an attack; don't trust an editable field; a missing seal isn't a new run; beware the easy fix; never write over a file you couldn't read | enforced | seal, sealed judging mode, `update_json` refusing unreadable files, `PYTHONPYCACHEPREFIX`; threat model |
| Say what isn't covered | in the threat model | docs/threat-model.md |
| Green on Linux isn't proof for the PC | enforced in part | CI on Windows and Linux; Git Bash, encoding and locks still only seen on the PC |
| Test delivery, not storage | enforced for preferences and evo | LearningReachesTheRunTests, features.py |
| Turn each real failure into a replay | process | replays folder |

Not covered, ranked by how much each would hurt a run on a small model:
1. **Work's packet is one long sentence of about ten instructions.** Work is the role that writes the code, and a model that drops one instruction (the report's file name, the commit format, the skills to read) costs a try or a loop. Splitting it into numbered lines, each with its exact command, is the fix (guess: not measured).
2. **Nothing prepares an unattended part.** In `claude -p` nobody can answer, so any yes the run needs halfway (a wider touch list, a spec gap, a fourth try, a flag before the merge) stops it while it still costs money. A `state next` mode that lists the questions a run can still raise, and a headless flag that turns each into a clean stop with a summary, would cover it.
3. **Lead's context and turns aren't bounded.** Cost follows Lead's turns times its context, and Haiku 5.5's price goes up five times past 100K tokens of prompt. A fresh Lead per step is designed but off.
4. **A budget cap covers one call.** The helper can't see the spend, so a plan has to split the cap by hand.
5. **Doctor's own cost.** Small next to the rest.
