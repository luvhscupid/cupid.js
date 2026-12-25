# Changelog

Every release of the `js` plugin. The why behind each one is in [docs/design-evolution.md](docs/design-evolution.md) (the cycle named on each line). Each heading ends with the release's merge commit in main, which is where its `v<version>` tag goes.

## Next, not released
Big and long runs lean on Codanna, context-mode and, on Windows, Everything, and Cupid.js makes sure of it. Small runs stay as they were.
- In a big run (more than three tasks, a large one, or 200 code files), the check before the start asks each tool something real instead of looking whether it's installed. A tool that's there but dead stops the run with the fix, or goes on without it on your yes.
- A whole read of a long code file is answered with Codanna's map of it, so a role goes straight to the lines it needs. On Windows a search over folders outside the project is sent to Everything, which has a whole drive in 0.2 seconds; inside the project the normal search is faster and stays.
- Codanna sees what Work changed: a big run's worktree gets an index of its own.
- A run that goes on for long (12 role turns) becomes a big one. `state.md` shows what the tools were used for.

## 0.9.1 (Dec 25, 2026), cycle 45
Skills you add with /js:install now reach the team, the hand-over says plainly when it can't tell whether your app runs, and the faults from a full review of the code and from the checker are fixed. One new option: `cupid lock skill <name> --remove`.
- Fixed: a skill added with /js:install was never used. Brain's planning step now lists the installed skills, and each role is pointed at the real file of its own skills (a skill for Test goes to Test, not Work). `cupid lock skill <name> --remove` takes one out on your yes; its folder goes to the trash.
- Fixed: installing a skill could go wrong in quiet ways. Its name now comes from its SKILL.md (without YAML quotes), a mistyped role moves nothing, a changed skill isn't registered again without your yes, and the files its own scripts leave behind don't mark it as changed. The list you see before your yes puts scripts first and also shows hidden comments, invisible characters, links to missing files and an empty SKILL.md, and says how much it left out.
- Fixed: after the merge, an app still running at the end of the wait could be called dead, and one that crashed behind its start file could be called running. When Cupid can't tell, you now hear "unconfirmed" with the error it saw. "Not running" no longer counts as the running sign.
- Fixed: "yes, fix it" to "Merge it although try-1 failed?" merged the app. It's no yes now. When you do merge in spite of a failed try, the report's first line says so.
- Fixed: after a lost record, a touch list widening you had approved was called a hand edit, and the suggested fix did nothing. The list goes back to the frozen one, and a path still needed is asked about again.
- Fixed: "go back", "start over please", "ok let me think" and "build it again" counted as your yes (a plan frozen, a flagged or failed app merged). A verb like go, do or build counts only alone or in a set phrase like "go ahead" or "do it"; anything else is asked again.
- Fixed: a server a check started was left running. It could make a passing check count as a timeout, and a server left by one try answered the next try's check, so a broken page passed. Everything a check, setup command or try starts is now stopped when it ends; the app started for you after the merge keeps running.
- Fixed: right code was refused at the run verdict when its Python test was written as a class: `class TestAdd` and `setUp` counted as "code added but never used", and Work was sent back for another paid try. In a test file only unused imports are refused now. A method a framework may call (`do_GET` on a request handler) is a flag you see before the merge, not a refusal.
- Fixed: `cupid state rollback` with no run name took any quoted words as your yes and reverted the last merge. It now asks about the run it would roll back, and only your later reply counts, as when the run is named.
- Fixed: when the project's own merge hook (or commit signing) failed, `cupid state merge` crashed and left a half-finished merge on your branch. It now undoes the merge, also when the hook had rewritten files, and says what the hook said. A half-finished merge from an older version is named, with the way out.
- Fixed: a commit of your own right after the merge blocked the finalize step for ever, even with `--skip`. `--skip` now goes through and records that the code moved, `cupid state next` names it, and the summary says so. A review is still refused on moved code.
- Fixed: `cupid tidy --apply` moved any file named `cupid-...` to the trash, your committed ones too. It never moves a file git tracks now, and other `cupid-...` files are only listed (`left_in_place`).

## 0.9.0 (Dec 24, 2026), cycle 44
Plug Cupid.js into your agent: it steps into Lead and keeps its own voice. And a PASS now means the app was used for real.
- The core use is tried for real. Brain marks the one criterion the app exists for as `(core)` (a new app must have one), and `## Real use` names the file you double-click to start it. Test's core check starts the app with that file, presses the real key or clicks for real, and needs a visible result within 3 seconds. The plan's question tells you it will use your screen for a few seconds, so there's no second question. A core use left manual needs a reason a machine here can't get past (a sign-in, a phone), and you see it before your yes.
- Live tries count: any try of the app goes through `cupid state try`, recorded with its command, output and scripts, and a failed try blocks the merge until Work's next commit passes the same try or you decide. Changing the try until it passes doesn't clear it.
- What nobody here could try isn't merged as proven: you try it first. If it doesn't work, what you saw goes to Work, which reproduces it before changing code, with no new plan to approve.
- Done means you have it running: after the merge, `cupid state handover` starts a window or web app the way you will (its double-click file, detached, so it outlives Claude Code's own time limit), waits up to 10 seconds for its running sign, and Lead tells you in one line. A run can't end as passed until it has, unless you said not now. If the app stops right after starting, or it never shows its running sign and its output shows an error (even one with "ready" in it; a warning before the sign, like "settings missing, using defaults", doesn't count), that's a failure in plain words, not done, and Lead offers the ways on: read its output, fix it in a new run on the merged code, or end the run as failed. Not starting it needs your yes. A command-line tool isn't started; the report's first line gives you the command to type. A background app shows it's running once it's ready. The report's first line says whether the app was really used. When you say nothing happened, Lead looks first: is it running, was it started, what does its log say.
- The double-click start is only for apps with a window or a hotkey: `## Real use` says the kind (window, cli, web or library), and a command-line tool keeps its command, a web app its server plus a real page, a library a real call.
- A `decision ...: user: <words>` line Lead writes must quote a message you sent since the run's last decision, like every approval; with no record of your messages it's marked as Lead's word. One reply answers every question asked together ("Yes to all three" backs each decision until you write again). A choice you left to Lead ("always choose for me") is logged as Lead's pick with your words, and counts where a stop asks how to go on, not where it would spend more on Work.
- A failed live try is cleared only by the same try passing on Work's next commit, or by your yes to one question in fixed words, "Merge it although try-N failed?", which `cupid state merge` records and only `--approved` with your reply answers. Anything else you say about the try ("fix it", a no) goes to Work with your words; you can still say yes to that question later without another round of Work. A remark from before the try, or a note Lead writes, doesn't count.
- Fixed: a run could end as passed with nothing judged and nothing merged; now it can't. And a task whose code was right but whose first test was wrong could have its real test refused for ever ("also pass on the code before the change") after another task was judged again on a newer tree; that newer PASS no longer counts as where the task began.
- `fable` works as a model name, and a mistake typed into settings.json names the role and the file. To remove Cupid.js and keep your settings, skills and records: `claude plugin uninstall js@cupid --keep-data` (a plain uninstall deletes them).
- The Lead file is shorter (about 1,600 words, from 1,970): what the helper now enforces isn't repeated there.
- A merge with flags (or an untried core use) now waits for your recorded yes; before, Lead could run the merge in the same command and skip the question.
- Lead is a role your own agent steps into, not a character: it keeps its name, voice, memory and your preferences, in your language, and speaks for you to the team and for the team to you. Brain, Work and Test run on the models you pick; Lead watches them for you. It talks through ideas, explains in plain words what the roles are doing, pushes back on a plan that looks wrong and says when something looks off.
- What counts as proof didn't move: the helper alone decides PASS, the checks stay locked, approvals still need your own words, Lead still never edits project code in a run, and I1 to I8 hold.
- New: `cupid state doubt <task|RUN> --reason "<why>"`. When Lead doesn't trust a PASS, it gets one fresh Test with its concern. If that passes and Lead still doubts the same code, `next` asks you (go on, or revise the spec), and your answer ends it.
- Trusting a folder is now a question and your later reply, like every other approval: `cupid state trust add` with no recorded question, or run from a shell where Cupid can't see your messages, is refused. In a setup run before the plugin is loaded, trust waits for the first session after the reload.
- Fixed: Work could be paid with nothing judged and nobody asked (a commit amended with new code and no report each time, or a report under a new wrong name). Now Work sent to a task 5 times since its last judged try, valid verdict or answer from you is a stop for you. Fact lines written as a list, in bold or as headings read as facts, and a report Cupid can't read is named in the next packet with what's wrong.
- Fixed: after a criterion was added to the plan, a task whose PASS had been refused for its own failing test was treated as built, and the test could be merged. The run verdict now runs the code checks of any task whose latest verdict no longer counts.
- Fixed: a task judged again on a newer tree ran another task's failing test and was sent back for it; it now runs only its own tests. And after a lost record, `next` could name a verdict step the helper then refused for the three tries; it now gives the three-try stop instead.
- Fixed (from the first real win-picker run): a check for new behaviour could run a file Work writes (its own test, or a verify.py, checks.ps1 or `app.py --selftest`), so Work decided its own verdict (I4). Such a check is now refused: by the spec freeze when a criterion's command runs it, before anything is asked, and by `cupid lock checks`. A file counts when it's on Work's touch list and wasn't there at the base commit; Test's own script in accept/ may still load or run the built code, and a (keep) check may run a test the project already had. Brain writes criteria as behaviour plus the interface Test needs, and Test calls the case a SPEC_GAP.
- Fixed: a report fix could ask for a file list the check then refused; both now use the list git gave the check.
- The Codanna fix names your code folders (not built copies or docs) instead of `codanna index .`, and context-mode installs as a Claude Code plugin (it needs Node.js 24.15 or newer).
- Wording: the docs, the agent files and /js:doctor describe Cupid.js by what it checks, not by which models it's for, and doctor no longer recommends a model for Lead: your model choice is yours.
- A brand-new folder needs two questions in all, trusting it and the plan. The plan's question says, word for word, that your yes also covers the merge when every check passes and nothing is flagged (anything flagged is asked first, and a plan frozen before this version asks at the merge), the folder's first git commit (and `git init` when there's no repository yet), and the few seconds of your screen every screen check takes. (If Codanna or context-mode isn't installed, each still needs your yes to skip it.)
- On Linux a screen check (and only a screen check) now gets the display variables, so the core check of a window app can open and read its window. A start file the core check ran counts as code something loaded, and a command-line tool's criterion may name its own command.
- Walked here on Linux with a real display (Xvfb) and real key presses, every helper command as printed: a window app (left running after the merge, two questions) and a command-line tool (two questions).
- Includes 0.8.3 (merged to main first): Codanna runs through the plugin's own small connector instead of `codanna serve`, so several sessions can share one project.
- Not yet seen with a real model: how Lead sounds and when it raises a doubt. Tested here with scripted runs only.

## 0.8.2 (Dec 23, 2026), cycle 43
Integrity and concurrency repairs. No new command, and no change to how a run goes.
- Fixed: after the seal was lost, a forced re-lock trusted old lock files in the run folder, so a verdict made under a made-up lock could count. A re-made seal now starts with no history, and every earlier verdict is judged again.
- Fixed: a seal that couldn't be read for a moment could be replaced by a forced re-lock. Only a missing or damaged one can be now, after the checks are proven on the base again.
- Fixed: a FAIL recorded in only one of the two records didn't always stop a merge. Either one now holds, until a later try of that task is judged.
- Fixed: a command that had read run.json earlier could write it back over a FAIL recorded in between.
- Fixed: a lock file older than 30 seconds was taken over (Windows: even from a live process). Locks are now the operating system's own: never taken from a live holder, let go when a process dies.
- A helper stopped halfway through a change leaves the run refusing, never passing; the same command again finishes it.
- You may notice: small `.lock` files stay beside the records; after the seal was lost, extra tries and a widened touch list need your yes again.
- Don't run an older version of Cupid.js on the same project at the same time: it doesn't see the new locks.
- Tested on Linux and Windows only, by your choice: CI no longer runs on macOS, and the docs no longer say it's tested there. Nothing was removed for macOS.
- Combined with 0.8.1 (which never merged on its own): the whole run.json is sealed, now in the same write of the seal, which comes first; if a helper stops between the two, run.json still matches the hash before and the same command again finishes the write. A lock made by a version before 0.4.8 was never sealed, so an update mid-run no longer reads it as "two different locks" (the repair alone refused the PASS there, the same shape as the fault that broke win-picker).
- Fixed (found by an independent check of 0.8.2 before it merged, which followed every step with ordinary small mistakes from Work):
  - A mistake only Work can fix (unused code, a file outside the touch list, a test that proves nothing) refused Test's PASS and then asked for a fresh Test for ever. Every reason a verdict can be refused now has an owner (Work, Test, Lead or you), and `cupid state next` sends it there. A test reads the helper's own code, so a new refusal with no owner fails the suite.
  - A commit Work reworded after its report: the report fix named the old commit for ever. It names the commit in the history now.
  - Work answering a FAIL with "my code is fine" and no new commit was sent back for ever, because tries counted commits. Each such answer is a try now.
  - "One more try" did nothing in a small run: your yes was taken and no try granted (0.8.1 granted it only past the limit). The three-try stop now also gives the command to use.
  - Recovering a lost record after the run verdict switched the run to task-by-task judging and asked Work to build a finished task again, for ever. It keeps the judging mode of the plan you froze.
  - A stop during `state rebase`, `state worktree` or `state merge`, right after git's own step: `cupid state next` now says to run it again, and that finishes it.
  - A stop between the helper's two writes (its record, then run.json) asked you to settle it, though running the same command again would do. `cupid state next` now names that command, so an unattended run doesn't stop for it.
  - Smaller: a small run's FAIL over unused code in task 2 sent Work to task 1; a rebase before a task was built sent Test to judge that task, costing it a try; `state merge` run directly didn't refuse a tasks.md edited after the freeze; after a rebase at the end of a run judged task by task, `next` gave no command.
- Fixed (the same check, second round on de6eff3, and a new random walk of whole runs):
  - Two wrong reports in a small run: both fixed, then the repeat limit stopped the healthy run. A changed report now counts as progress.
  - A commit reworded on the third try: its report fix counted as a fourth try and blocked right code. A report fix is never a try.
  - Task by task: a fixed report sent Work to build the task again instead of sending Test; "one more try" did nothing after three refused PASSes; a run verdict FAIL stopped for you instead of going to the task it names, within that task's tries.
  - A new run with an old run's name was called merged with nothing built.
  - A Test that stopped after running the checks, before its verdict, left the run stuck or sent Work. `next` now asks for a fresh Test.
  - `next` and `cupid verdict run` counted tries differently, so `next` could send Test to a command that refused. Both count the same now. A report fix is offered only when the code passes, so a failing try isn't charged twice.
  - Caps for the two loops a budget alone would stop: Work answering BLOCKED again and again (three times, then you're asked, whatever Lead decided), and Work committing without ever writing its report (three times, then you're asked).
  - A deleted worktree folder comes back on the run's branch, commits and all; a branch left by an earlier run of the same name gets a clear step instead of a Python error; an edited touch or dependency list gets its own next step instead of re-proving the checks.
- Fixed (the same check, third round on 16ffdb0, and the random walk taught to answer every stop the way you would):
  - A stop only you can settle (a dependency the spec doesn't declare, a touch list edited by hand) came back after you answered it, so a run couldn't go on. `next` now compares the files and locks with now, not with the old verdict: once you've allowed the dependency, put the list back or said to take it out, it asks for a fresh Test, or sends Work to take it out.
  - Task by task, after a run verdict FAIL, the retried task's failing or empty test could merge: its old PASS was used. A task with a new try since its PASS is judged again first.
  - A FAIL whose only problem is one you settle (not Work's code) went to Work and used a try. It goes to you now, and doesn't count as a try.
  - The fresh Test after your answer judged the same commit again, and its FAIL counted as a second try. The same commit judged twice is one try.
  - A new plan started the try count again, so Work got a try number already used, wrote over its own report and was sent back for ever. A try number is never used twice, and reports from before the new plan don't count against it.
  - A rebase updates the commit hashes in Work's reports; that made them look newer than the verdicts, so finished tasks were judged again and looped on a report fix. The helper's edit keeps the report's time.
  - Task by task, a file one task's try added outside the touch list also shows in an earlier task's range when that task is judged again, and Work on the earlier task was sent back for ever with no try used. The task that added it fixes it now. (Found by the checker's `gap_walk.py`.)
  - Asking `next` after the merge crashed when the last verdict named a file: this round's new check read the worktree the merge removes. (Found the same way.)
  - Smaller: a report problem about a file another task owns charged this task; the caps on BLOCKED and on commits with no report now start again after your answer; a run verdict FAIL on an older tree asks for a fresh run verdict; checks run again by "one more try" are no longer taken for a stopped Test.
- `tools/random_walk.py` now also answers every stop that asks you, the way you would (one more try, a new plan, allow or remove a dependency, put the touch list back, go on), and fails a walk when the same stop comes back with nothing done. Work's mistakes now include a failing test, an empty test and an undeclared dependency, and a walk fails if any of them lands.
- New: `tools/random_walk.py` drives whole runs with roles that pick at random between honest work and the known mistakes (wrong code, wrong report, reworded commit, nothing changed, BLOCKED, no report, a file outside the touch list, unused code, a bad or lenient verdict, your own commit, a stop and rerun), for 1 to 5 tasks in both judging modes, each walk a seed you can replay. Every walk must end within a cap of paid steps, land right code when the roles turn honest in time, and never land wrong code. Eight fixed seeds run in the self-tests.
- `cupid state next` stops and asks you when a step has been done three times to no effect, with the code, the plan, the locks, Work's reports and the tries unchanged, whatever else changed. Asking `next` again without doing the step doesn't count. No paid step can repeat for ever. Its repeat warning now compares those, not the files a step writes itself.
- Known limits: a stop in the middle of `state end` can leave the run ended without its recap; a stop during `lock spec` before its first write asks for your yes again; two `lock checks` or two `state worktree` at the same moment end one of them in an error (nothing is damaged).

## 0.8.1 (Dec 23, 2026), cycle 42
- A run that went wrong can be replaced without losing its work: `cupid state init <slug> --mode exec --from <run>` starts from that run's commits, and Test judges them again.
- A new app's first run is its smallest usable slice (six criteria and three tasks at most). The rest goes under `## Later` and waits in `.cupid/later.md` for the next run.
- No more questions about optional extras: they go to `## Later`. An idea you bring up mid-run is kept for the next run unless you say it's for this one.
- Checks that need your screen are marked, run last, only after your yes, and measured once more if they miss.
- A plan can list the programs it needs (`## Machine`); the freeze stops if one is missing.
- Fixed (found by an independent check of 0.8.0, which broke every run of two or three small tasks): a correct small run couldn't pass, because each task's report was compared with a diff from the run's start; a report that didn't match git looped for ever instead of going back to its task; three tasks shared three tries; Work's BLOCKED counted as built; deleting the seal and judging again made a new, trusted seal, so swapped checks could merge; the judging mode in run.json wasn't sealed; a commit nobody reported went through a small run unmentioned.
- Also fixed: plan sizes edited after the freeze no longer pick how a run is judged; a spec check's note no longer counts as a verdict; removing the lock hashes from the seal is noticed; build output the checks leave isn't taken for Work's unfinished edit; a resumed Work's packet says its commit is already there; a BLOCKED verdict and a damaged seal each get a next step.
- Fixed two loops the same check found in 0.8.1 before it merged: a commit message in Work's own words made every PASS fail for ever (a commit that Work's report names now counts as that task's), and Work's BLOCKED on the second or third task of a small run was never shown, so Work was sent again and again. A commit nobody claims still stops the run, now with a step that ends it: name it in a report (`also: <hash>`) or revert it.
- Fixed (the same check, second pass): after `cupid state rebase` a small run asked for the same report fix for ever (the helper now updates the commit hashes in Work's reports); a re-lock could pass for covered by an edited run.json, so a weaker check was locked with no yes (the whole run.json is now sealed on every helper write, so a field added later is covered too); `--from` couldn't rescue a run out of tries (the old run's tries don't count); editing tasks.md after the lock hid a size flag (nothing is judged against a plan nobody froze); a commit named for a task the plan doesn't have, or a try's name reused after its report, went through unmentioned; the screen question could be asked twice, and its reminder was in every step, Work's packets included.
- `--from` says when the old run has uncommitted changes it leaves behind, and its printed retry command keeps `--from`. `## Machine` reads "Windows 11" as the system and "Python 3.11" or ".NET SDK" as the programs they stand for.
- `cupid state next` now says so when it gives the same step twice and nothing in the run changed, so a loop nobody foresaw shows itself the second time round.
- New tests follow `cupid state next` and each packet to the letter, for one to four tasks and every judging mode, with BLOCKED, a wrong report, repeated failures and a resume.

## 0.8.0 (Dec 23, 2026), cycle 41, merge commit 521ef39
Rebuilt from the win-picker and clip-drop runs, replayed start to finish.
- Small runs are judged once: Work builds every task, then one Test judges the whole run. The helper decides from the task sizes you approved (three tasks at most, none large), never a model. Each task's report and size are still checked.
- The whole-run verdict proves the merge. Adding a criterion mid-run no longer makes every task be judged again, and an update of Cupid.js mid-run no longer makes every PASS impossible.
- A task can be judged again without Work writing a new report; a commit nobody reported still shows up.
- Fixed: the size flag counted other tasks' lines; Python's cache folder broke the check lock (and bytecode planted there is never loaded); a file locked for a moment by an antivirus could erase the run's seal; a brand-new repo with no commit crashed instead of saying what to do.
- Fixed (found by an independent check of 0.7.3): editing run.json could switch the seal off and let wrong code merge on altered evidence; preferences changed mid-run didn't reach Brain; ten preferences pushed the step's files out of `cupid state next`; one very long preference hid all the others; a run Test blocked counted as clean for evo.
- Corrected: a run started before 0.4.8 can still be finished (this line first said it couldn't). In 0.8.0 its first judging made a new seal; from 0.8.1 that takes a re-lock of the checks, which runs them on the base again, with your yes.

## 0.7.3 (Dec 23, 2026), cycle 40, merge commit 223878b
- Auto-Adapt now does something: with it on, your saved preferences reach Lead at the start of a run and of each session, and Brain when it plans (newest first, ten at most). Before, they were saved and never read. With it off, they're kept but not applied. A preference still can't touch a check, verdict, lock or approval, and a line edited by hand that tries to is dropped.
- Fixed a 0.7.2 bug: the yes that froze a revised plan didn't cover its re-lock when both freezes fell in the same second. Freezes are now counted, not timed.

## 0.7.2 (Dec 23, 2026), cycle 39, merge commit 57b8b87
Cupid.js asks you less often.
- The yes that freezes a revised plan also covers re-locking its checks: one change, one question. A re-lock with no new plan still asks.
- A clear yes with a side remark counts ("keep everything, the hotkey can change later, freeze then start"). "No", "wait", "don't", "except", anything after "but" that isn't a side remark, and a yes that is itself put off ("ok later") still don't.
- When Lead has several questions, it asks them in one message, and one yes answers them all. A question asked after your reply is never answered by it.
- A run whose checks passed and that has nothing flagged merges without asking; flags are still shown first and need your yes.
- Lead does the mechanical steps itself (a retry inside the budget, a lost role started again, a check run again) instead of stopping to ask.

## 0.7.1 (Dec 23, 2026), cycle 38, merge commit 2e7a25a
- Claude can start `/js:read` and `/js:doctor` right after you say yes, as it can `/js:think` and `/js:exec`. Never on its own. A yes to run doctor is a yes to look: trusting a folder, installing a tool, moving the home and every other change still need your own ask. `/js:install` stays typed only.

## 0.7.0 (Dec 23, 2026), cycle 37, merge commit 1cabf2a
macOS untested at merge: GitHub had no Mac machine for its CI job in three tries; Linux and Windows passed. Its code passed on macOS with 0.7.1.
Built isn't set up.
- Every spec has a `## Setup` section: what you'd still do by hand to get the result working (accounts, keys, sign-ins, terms, app settings, a first real try), each step marked as Claude's or yours, the real try last, and a simpler option when the service is what causes the steps. `none` is fine. The lock refuses a spec without it, or with a step that looks like it holds a secret.
- Lead shows the setup beside the criteria before you approve, so you can pick something simpler.
- After the merge, Claude asks once whether to set it up now. `cupid state setup` hands out one step at a time: Claude does its own steps (editing only the files a step names), and stops for yours, which count when you say they're done. Sign-ins, terms, Allow buttons and payments stay yours.
- The run is called set up only after a real try worked: your own words, or a check that passed. Until then the summary and recap say "built, not set up yet" and why: nobody asked yet, you didn't answer, you said later, or how far it got. Resuming the run picks setup up again.
- Keys, tokens and passwords go only into your own config folders, never the repo, the run folder or a report.
- A run whose setup is `none` costs nothing extra.

## 0.6.1 (Dec 22, 2026), cycle 36, merge commit fbdd26e
Seven fixes from building a real app with 0.6.0.
- Lead's tokens count only while a run is open, so earlier chat and earlier runs in the same chat no longer inflate a run's number. A stopped and resumed run counts each open stretch.
- `/js:install` works during a run: the helper copies the skill into quarantine (a folder or a git source), lists its scripts and risky lines, and on your yes moves it in unedited with Cupid's adapter. The guard that blocks direct copies stays.
- Preflight and doctor want the project's own Codanna index, not a parent folder's, and show the exact fix. You can still skip Codanna.
- `skills read: skills/<name>` counts as reading `<name>`.
- A task whose criteria are all manual is refused when the spec is locked, because it could never pass.
- A passed run says "checks passed" and names what wasn't tested for real: manual criteria and changed code nothing ran or parsed, such as a Lua script.
- Claude can start `/js:think` and `/js:exec` right after you say yes, and think goes on into exec itself. Lead suggests a new chat per run, and `/js:exec` straight away for a one-task fix.
- On a Windows PC whose system encoding is cp1252, the helper now reads hook events and prints as UTF-8, so a reply with an emoji or an accent counts as typed and printing one can't crash. Git output is read as UTF-8 too.
- Doctor shows Ponytail as installed when it's a Claude Code plugin, and says Cupid doesn't put it in Work's packet unless it's also added with `/js:install`.
- The self-tests pass on a PC like yours: they read and write UTF-8, never see the machine's own Claude Code plugins, and skip the two symlink tests with a reason where Windows refuses symlinks, covering that guard with a junction instead.

## 0.6.0 (Dec 22, 2026), cycle 35, merge commit 855f636
- Write less: Work's task packet asks four questions before code is added (does a criterion need it, is it already in the project, does the standard library or a declared package do it, what's the smallest change that passes), keeping the input checks, error handling and security the criteria need. About 70 tokens a packet. On by default; `cupid state settings set write_less off` turns it off, and doctor's Settings tab has a switch for it.
- The dead-code check reads JavaScript and TypeScript. It blocks only names nothing can reach (a module's own name, not exported, written once in its file, no eval) and shows you the rest instead.
- A new function that repeats one already in the project is shown to you before the merge.
- `cupid state compare <run> <run>` puts two runs side by side (setting, verdict, tries, lines changed, tokens), and docs/ab-write-less.md shows how to measure whether the checklist helps. It hasn't been measured yet.
- Ponytail stays optional; where it differs, Cupid's packet and checks win. Work's role file now says JavaScript tests are run both ways too.

## 0.5.3 (Dec 22, 2026), cycle 34, merge commit 0d69b0f
- The docs match the code again: what needs your yes (the full list, as a question and your reply), the Bash guard at all times, JavaScript red-first, the doctor pane in the terminal and the desktop app, auto-update, the data folder's contents, and what's been seen live versus only in CI.
- In the desktop app's doctor pane, a role saved as a model the list doesn't hold (such as `opus:low`) shows as itself instead of "auto".

## 0.5.2 (Dec 22, 2026), cycle 33, merge commit 93c2db0
- The /js:doctor pane works in the Claude desktop app (and VS Code and the phone), not only the terminal. There, no key reaches a pane, so tabs and rows are buttons, an on/off setting is a button, and a model or the handoff format is a list. The terminal looks and works as before.
- The hint line names keys only in the terminal.
- The new controls reach the same few settings as the keys; none trusts, installs, moves the home or skips.

## 0.5.1 (Dec 22, 2026), cycle 32, merge commit 92cbf1f
- Updates without installing again: README and the quickstart show the one-time switch (`/plugin` > Marketplaces > cupid > auto-update) and the manual `claude plugin update js@cupid`. Claude Code leaves auto-update off for a marketplace like ours until you turn it on.
- `/js:doctor` shows whether auto-update is on, under Settings, read from Claude Code's own records, with the steps when it's off. It never changes Claude Code's settings.
- A run that's in progress when an update lands carries on with the new version: its files, seal and data folder don't depend on the version. The run records the version it started on, and Lead tells you once when a newer one carries it on. A session still on the old version, seeing a run from a newer one, says to run `/reload-plugins`.
- On Windows, hooks that stop at the same moment no longer lose a token entry: a lock file still being deleted by another process is waited for instead of failing the hook.

## 0.5.0 (Dec 22, 2026), cycle 31, merge commit 772c26b
- `/js:doctor` looks and works like Claude Code's `/config`. In a terminal it opens a pane with five tabs (Health, Models, Tools, Folders, Settings): one line on what to do first, one row per item with a status word, the selected row's details at the bottom. Arrows or Tab move, Enter changes a model or a setting in place, Esc closes. It's a small Claude Code mod in the plugin: plain JavaScript, no network, no packages.
- The pane approves nothing. Trusting a folder, moving the home and installing a tool still need your typed yes in the chat; the pane explains them.
- Everywhere else (`claude -p`, the phone or web) doctor prints the same report as text: problems first, short aligned rows, the long fixes numbered at the end.
- Opened in a folder of projects (not a git repo), doctor no longer suggests trusting the whole folder: it names the project inside to open. The hooks row shows every hook, `user-prompt` too, as "not seen yet" until it fires.

## 0.4.20 (Dec 22, 2026), cycle 30, merge commit aae9893
- Work's new JavaScript tests are run red-first, like Python's: they must fail on the code before the task and pass on Work's commit. Cupid uses the project's own runner (vitest, jest or mocha from node_modules, else `node --test`) and never installs anything; a missing package is a flag, not a false red.
- Moving Cupid's home folder asks for your yes, since the seal and the record of your messages move with it.
- A SyntaxWarning in the hooks module is gone, and a self-test now fails on any such warning.

## 0.4.19 (Dec 22, 2026), cycle 29, merge commit 2ce3d74
- The helper can't be pointed at a fake data folder: the Bash guard refuses `CUPID_*`, `CLAUDE_PLUGIN_DATA` and, with a helper call, HOME or PATH changes, and each run records its data folder's id, so a run seen through another folder is refused.
- Cupid's global settings, config and skills registry are the helper's at all times (settings can move the home, and with it the seal). Use `/js:doctor` or `cupid state settings set`.
- The Bash guard: a second line after a helper call is checked, only the installed helper counts as `cupid`, `perl -pi` and `awk -i inplace` count as writes, and Windows spellings (`/c/...`, `%USERPROFILE%`, any case) are matched.
- `cupid state skip` needs your yes, like other approvals. The touch list's hash is sealed.
- Checks that prove nothing are refused at lock time: a `keep` check the spec didn't mark `(keep)`, a `keep` check that passes in an empty folder, and a `change` check that passes on the old code with only a harmless comment added.

## 0.4.18 (Dec 22, 2026), cycle 28, merge commit 7ef208c
- A deferral never approves: "ok later", "do it later", "ok nanti" or "iya besok aja" is not a yes, in English or Indonesian. "Save for later" still answers /js:think's last question, and only that one (both answers freeze the spec).

## 0.4.17 (Dec 22, 2026), cycle 27, merge commit 76a9a92
- Approvals are a question and its answer. A command that needs your yes, run without one, records the question; only a message you send after that can answer it, once, for that action only. The quote must be whole words, and your whole message must read as a yes: "do not ship it" no longer approves "ship it", "look" no longer approves "ok", and one "yes" no longer works twice. English and Indonesian yes and no words.
- The record of your messages is hash-chained, with its newest hash in the run's seal, so a line added or dropped by hand stops every approval until you write again.
- The Bash guard also refuses a command that names the seal or message folders and redirects anywhere (`cd` into the folder, or a variable that holds it). The known ways still round it are self-tests and listed in the threat model.

## 0.4.16 (Dec 22, 2026), cycle 26, merge commit b4a2e2a
- Every subagent, Cupid's or not, is kept off the seal and the record of your messages (F04 from an outside review: unknown agents skipped the check, so one could plant words for `--approved`). During a run, the whole data folder is off limits to them.
- Brain and Test can no longer write the project's `.cupid/settings.json` or `state.json`.
- The Bash guard protects the seal and the messages outside runs too, by full path.

## 0.4.15 (Dec 22, 2026), cycle 25, merge commit c583173
- The explainer page is out of the repo and deployed to cupidjs.pages.dev directly. It now covers the approval check, the Bash guard, tokens per stage, report formats, the opt-in sandbox and CI.
- The README says which versions had live runs and which are tested in CI only, and no longer says the hooks ignore Bash.

## 0.4.14 (Dec 22, 2026), cycle 24, merge commit 6516e48
- The helper is split into modules: `cupid_verdict.py` (lock, ficent code, verdict) and `cupid_hooks.py` (hook handlers) beside `cupid_cli.py`. No behaviour change; still one `cupid` command.
- CI runs on macOS too, with a linter and a coverage floor (88%; measured at 91%).
- A quickstart, an architecture page and this changelog.

## 0.4.13 (Dec 22, 2026), cycle 23, merge commit cc59ba9
- `cupid state tokens [run]`: tokens per role, and Lead's tokens per stage from a new timeline written at every role stop. It's the measurement taken before deciding on a fresh Lead per step.
- `handoff_format` setting (auto, english, yaml, json) for Work's report. The helper reads every format the same way. Auto keeps the current report.
- Opt-in `sandbox` setting: doctor and preflight check that Claude Code's Bash sandbox is on and can write Cupid's data folder. Off by default; the sandbox doesn't run on native Windows.

## 0.4.12 (Dec 22, 2026), cycle 22, merge commit c5a0088
- A sixth hook, `user-prompt`, keeps the user's recent messages. `--approved` words must appear in one of them, or the helper refuses.

## 0.4.11 (Dec 22, 2026), cycle 21, merge commit 49b607b
- Dishonest-agent tests: 11 attacks played against the guards.
- A Bash guard: during a run, a shell command that writes the helper's files is refused.
- The evidence run refuses a committed link that points outside the project.
- [docs/threat-model.md](docs/threat-model.md).

## 0.4.10 (Dec 22, 2026), cycle 20, merge commit b823613
- The seal folder can't be edited by any role, Lead included.
- Work's red-first test run fails closed when the old code can't be checked out, and test support files like `conftest.py` come along.
- A word in a Markdown file no longer counts as using a function.

## 0.4.9 (Dec 22, 2026), cycle 19, merge commit 0898563
- Work's red-first test run is recorded in the evidence; pytest is found on PATH.
- SessionEnd answers without Python when there's nothing to record.
- CI checks the helper needs nothing newer than Python 3.9.

## 0.4.8 (Dec 21, 2026), cycle 18, merge commit 89f1b63
- The seal: the helper keeps hashes of the locks and evidence outside the project.
- Checks run with an allowlist of environment variables.
- `cupid state rollback` and `cupid tidy`. CI on Linux and Windows.

## 0.4.7 (Dec 21, 2026), cycle 17, merge commit 698893f
- Fixes from six round-2 reviews, among them: forged task verdicts can't merge, and each role has a write allowlist inside the run.
- MIT license.

## 0.4.6 (Dec 21, 2026), cycle 16, merge commit b7fa900
- All Haiku by default for /js:exec.
- ficent code checks: a test with every code change, nothing unused, line budgets, a short report.

## 0.4.5 (Dec 21, 2026), cycle 15, merge commit 29448c0
- Fixes from four outside reviews: a verdict must cite its own evidence file with matching hashes; untracked files block the evidence run.

## 0.4.4 (Dec 21, 2026), cycle 14, merge commit 1b2165a
- `cupid verdict reuse`: the run verdict is reused only when the final tree already passed under the same checks.

## 0.4.3 (Dec 21, 2026), cycle 13, merge commit c3cac2c
- Third live run, first verified pass. The merge works in a repo with no git identity.

## 0.4.2 (Dec 21, 2026), cycle 12, merge commit a59ba17
- Work's packet carries the exact commit command; cost cuts from the second live run.

## 0.4.1 (Dec 21, 2026), cycle 11, merge commit 88f797b
- Fixes from the first live run: Brain can't start on an empty brief, and its notes file was renamed.

## 0.4.0 (Dec 21, 2026), cycle 10, merge commit 79d0c0e
- The read cache and the opt-in compressor.

## 0.3.0 (Dec 21, 2026), cycle 9, merge commit b1296be
- /js:doctor: health check, models per role, skills, recommended tools, Auto-Adapt, trusted folders, home and workspace.

## 0.2.1 (Dec 21, 2026), merge commit 8e4252d
- The public marketplace build (`public/js`).

## 0.2.0 (Dec 21, 2026), cycle 8, merge commit a8faf54
- Cache and compressor design, Windows fixes.

## 0.1.0 (Dec 21, 2026), merge commit 92e75ea
- First version: Lead, Brain, Work and Test, the helper, and the hooks.
