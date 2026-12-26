# Changelog

## 1.2.1 (not released yet)

Two real builds never used Codanna or the compressor. The logs show why, and this fixes what they show.

- Codanna said "not found" for functions that were there, because it doesn't index every kind of code. An answer about a name now also lists the other lines with that name.
- Codanna is asked for what it's good at: what uses a function, and what a change to it touches. Brain asks before planning such a change, Test when judging one. Searching with a user's own words found the right function in 2 of 8 tries, so Grep stays the first search.
- A long answer from Codanna goes through the compressor, with all of it in a file. It used to be cut to one line.
- The compressor is for commands that print pages. The rules asked for it on every test run, most of which are short, and its view of a short output could be longer than the output.
- Work loads its rules again after a compaction, which used to drop them.
- Lead no longer picks a cheaper model for Brain.
- Brain leaves the project's whole test suite to Test.
- The roles read a long diff file by file, because in one piece it was cut and read twice.

## 1.2.0 (Dec 26, 2026)

- Your yes answers one question. Cupid listens only from the moment Lead asks until you say yes, an older message doesn't count, and Lead has to quote your whole message, not a piece of it.
- Saving a plan for later puts it away: Cupid stops keeping what you type.
- A check that fails and then passes on the same code is reported to Test and to you.
- Ordinary edits no longer wait for Cupid in a project where no run is active.
- From a real build: Brain splits a check that mixes old and new behaviour, Lead doesn't wait for agents that are gone after a restart, the roles open files with the Read tool, and evo may read Cupid's own files.

## 1.1.1 (Dec 26, 2026)

- Faster: Cupid's hooks no longer start Python when no run needs them. On a Windows PC that took 2 to 4 seconds on every message, in every project.
- Codanna's two main tools are ready from the start. Before, the roles only saw their names, and in a real run none of them used it.
- `/js:read` saves its report early, so a run that's cut off still leaves one.

## 1.1.0 (Dec 26, 2026)

- Cupid checks your yes itself. It has to be something you typed after you saw that version of the plan; a yes Lead made up, an old one, or one inside an agent's report is refused.
- After a restart, `cupid status` names the Work that was building, so the same one goes on.
- What went wrong in a run is written down and told to you at the end, with a suggestion. `/js:evo` sees it too, with every refusal and who got it.
- New files that git ignores are pointed out to Test, because they never reach your branch.
- `cupid stop --run <name>` closes any run, a read included.
- Learned from CouncilFlow: a check that's stopped from outside cleans up after itself, Work looks for the same mistake in other places, and Test reads error messages, not only exit codes.

## 1.0.0 (Dec 26, 2026)

Cupid.js, written again from nothing. No code from 0.x is left.

- Four roles: Lead talks to you, Brain plans, Work builds, Test proves.
- Five modes: `/js:think`, `/js:exec`, `/js:read`, `/js:install` and `/js:evo`.
- Two abilities: dig, a swarm of Haiku readers, and ficent, the house rules.
- One helper program that locks the checks before work starts, runs them itself, and lets nothing through without a pass.
- Runs from 0.x can't be continued. `/js:doctor` is gone.
- Built on Codanna for finding code and context-mode for big output, with its own lean rules (reuse first, least code) and its own compressor, `cupid squeeze`.
