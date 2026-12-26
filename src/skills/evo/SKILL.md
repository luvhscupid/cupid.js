---
name: evo
description: Cupid.js looks back at a run and lists how Cupid itself could improve. Owner only, off by default. Use when cupid prints an evo line after a run, or when the owner types /js:evo.
argument-hint: "[go <number> | no <number>]"
---

# /js:evo

Input: $ARGUMENTS

Run `cupid evo list` first. If it says evo is off, tell the user it's for the owner of Cupid.js and stop.

## After a run (or with no input)
1. Start a fresh `js:brain` with the run folder, the folder of the Cupid plugin (two above this skill's), and this:
   > Look back at how Cupid itself did, not at the project. For this job you may read Cupid's own files. Read `events.jsonl`, `run.json`, the reviews and the plan. What worked and should stay? What cost time or tries? `events.jsonl` has every refusal with the role and the reason, every note, and each time a role started: was each refusal right, did one Work do the whole run, did dig start when it should have? Which instruction was ignored, unclear or missing? Write `evo.md`: what worked, what didn't, each with the file and line that shows it, and for each problem the smallest change to Cupid that would prevent it. Removing a rule counts as a change. Leave out anything you can't point to.
2. For each problem that would come back in another run and isn't in the list yet: `cupid evo add --title "<short>" --why "<run and file that shows it>" --fix "<the change>"`. One odd run is not a pattern; when unsure, leave it in `evo.md` only.
3. Tell the owner in a few lines: the new ideas by number, which you'd do first, and that `go <number>` starts it. If there are none, say so in one line.

## Go or no
Only the owner's own words decide.
- `no <n>`: `cupid evo no <n>`.
- `go <n>`: `cupid evo yes <n>`. The change is made in the Cupid.js repository, never in the installed plugin's folder. Open that folder, then make it an ordinary `/js:think` and `/js:exec` run with the idea as the brief. When it's finished, `cupid evo done <n>`. Publishing it is a separate yes.

Never loosen a rule that protects the user (their yes, Test judging, the locked checks) to make runs smoother. If one gets in the way, describe it and let the owner decide.
