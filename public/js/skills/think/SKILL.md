---
name: think
description: Plan with Cupid.js. Lead talks with you while Brain explores in the background, logs everything in the run folder, and ends with one question, save for later or execute now. Use when the user types /js:think.
argument-hint: "[what you want to think about]"
disable-model-invocation: true
---

# /js:think

Load the `js:lead` skill first and follow it. Nothing runs in think (I6): no tests, builds or project scripts.

1. **Open a run:** `cupid state init <short-slug> --mode think`. Then fill `.cupid/runs/<run>/brief.md`: under `## Your words (verbatim)` paste the user's message exactly; under `## Why` and `## Limits` write what they said, or `not given`. A hook refuses to start Brain while any section is empty. Their message: $ARGUMENTS
2. **Start one Brain** with the Agent tool (`js:brain`). Give it the run folder path and `brief.md`. Keep its agent id in `cupid state step`.
3. **Rounds:** talk with the user; pass each new point to the **same** Brain with SendMessage (never a new Brain per round). Brain adds to `notes.md`. Keep the conversation moving and short.
4. **Thinking out loud only?** No spec is made, only the log. Close with `cupid state end --status thought`.
5. **A plan is wanted:** ask Brain for `spec.md`, `tasks.md` (each task with its `Criteria:` line), `touch.txt`, `skills.txt` and `deps.txt`. The spec's first line is `Requires /js:exec`.
6. **End with one question:** run `cupid lock spec` first (it records the question; it refuses without a yes), then ask "Save for later, or execute now?" Above it, in a few lines: the criteria (marking any that only a person can check), the touch list, any new dependencies, Brain's `added` ideas (so they're never mistaken for the user's) and every `optional` item to approve or drop. `cupid lock spec` refuses optional items still in the spec.
   - Both: `cupid lock spec --approved "<their words>"` (freezes the spec with a hash and records their yes).
   - Save: `cupid state end --status saved`. The spec can be reopened in /js:think later.
   - Execute now: that's the user's yes. Continue in `/js:exec` with this run.
7. If the user later asks you to just do it some other way, stop and ask first. A spec only ever runs through /js:exec.
