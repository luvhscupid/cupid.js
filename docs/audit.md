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
| replays | 18 bug replays and 24 guards, among them win-picker 001 and clip-drop 001 whole and four that walk packets to the letter |

## Modes

| Feature | Status | Proof | Seen live |
|---|---|---|---|
| /js:think: plan, then save or execute | tested, not walked (the plan is a model's job; the freeze and hand-off are tested) | NextAndHandoffTests, CheapModelTests | 0.4.3 to 0.4.7 |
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
| Spec shape, `## Setup`, tasks sized and mapped | tested directly | CheapModelTests, SetupStageTests |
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
| Read cache and compressor (opt-in), the one-time nudge | tested directly | CacheTests |
| dig swarm and `cupid state confirm` | tested directly | CheapModelTests |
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
