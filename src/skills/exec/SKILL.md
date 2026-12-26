---
name: exec
description: Build an approved Cupid plan. Test locks the checks, Work builds, Test judges, and only passed work reaches the user's branch. Use when the user types /js:exec or says yes to building a plan.
argument-hint: "[a saved run, or a small job]"
---

# /js:exec

Load `js:lead` first. Input: $ARGUMENTS

## 1. A plan with a yes
- A saved run: `cupid resume <run>`. Show the user the plan in a few lines if they haven't just seen it.
- No plan yet: don't build. Say so and ask whether to make one now. On yes, do `/js:think` steps 1, 4, 5 and 6, and tell Brain to keep it as small as the job.
- `cupid status` must say `approved`. If it says `planning`, run `cupid plan`, show it, get their yes and run `cupid approve "<their words>"`.

## 2. Start
`cupid go`. It needs a clean git folder and puts the work on its own branch. If the folder has the user's uncommitted files, ask them what to do with those.

## 3. Checks first
Start `js:test`: "Job 1: lock", with the run folder. On `PLAN GAP`, take it to Brain, run `cupid plan`, show the user what changes, `cupid approve` again on their yes, and continue.

## 4. Build
Run `cupid plan`: it lists the plan's skills. If one isn't installed anywhere, offer the user `/js:install` first. Start one `js:work` with the run folder, each skill's `SKILL.md` path (for one Claude Code already has, its name), and any `the user's choice` line, word for word. Pass on nothing Test said about its checks. Where a skill and the plan disagree, the plan wins. **Keep this Work's id: it is the only Work for the whole run.** After a restart, `cupid status` tells you the id.

On `BLOCKED`, take it to Brain or the user. Don't answer for them.

## 5. Judge
Start a **fresh** `js:test`: "Job 2: judge", with the run folder and the name of the user's branch. Don't pass on Work's opinion of its own work.
- **Fail:** send the review's path to the same Work with SendMessage, then a fresh Test again.
- **Three fails:** the helper stops you. `cupid ask "<question>"`, then tell the user what keeps failing and why, with choices: more tries, a changed plan, or stop.
- **`CHECK WRONG`:** `cupid ask "<question>"`, then explain it to the user. On their yes `cupid approve "<their words>"`, then Test corrects the check and locks again.

## 6. Hand over
`cupid finish`. Then tell the user, against why they wanted it:
- what they have now and how to use it
- what was proven, and what still needs their own eyes
- choices Work made for them, what Test couldn't prove, any check the helper calls unsteady, and anything left for later
- what went wrong along the way, if the helper lists notes
- how to undo it

If the output has an `evo:` line, do what it says. If the user wants to stop at any point: `cupid stop "<why>"`; the work is kept.
