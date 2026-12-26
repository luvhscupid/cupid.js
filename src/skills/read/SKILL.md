---
name: read
description: Have Test inspect existing code or a finished run against its plan, and write a report with ranked problems and exact fixes. Changes nothing. Use when the user types /js:read or asks Cupid to review something.
argument-hint: "[files, a folder, a run, or nothing for the whole project]"
---

# /js:read

Load `js:lead` first. What to read: $ARGUMENTS

1. `cupid start <short-name> --mode read`. Put the user's words and what they worry about in `brief.md`. This doesn't touch a run that's being built.
2. Start a fresh `js:test`: "Job 3: read", with the run folder, what to read, the plan it should match if there is one (`.cupid/log/<run>/plan.md`), and the section below.
3. `cupid finish <run>`. Tell the user the verdict, the problems worth fixing in order, and your recommendation. Attach the report's path.
4. If they want fixes, that's a new run: `/js:think` with the report as input. An `evo:` line in the output is yours to follow.

## For Test: the report
Read for real: open the files, run the project's own tests if that changes nothing, follow the paths a user takes. Use `dig` for breadth and confirm each quote yourself. Try to prove yourself wrong before you call something a bug.

```
# <what was read>
## Verdict
<two or three sentences: is it sound, and what matters most>
## Problems
### 1. <what goes wrong> (critical | major | minor)
- Where: file:line
- What happens: <the input or steps, and the result>
- Seen or reasoned: <the command and its output, or "read only, not run">
- Fix: <the change, exact enough to apply without asking: file, what to replace, with what>
- Check: <how to know it's fixed>
## Missing from the plan
<each criterion or task that isn't there, or `no plan to compare`>
## Could be better
<worth doing, not wrong>
## Not covered
<what you didn't read or couldn't run>
```

Critical: loses data, leaks something, or the main use doesn't work. Major: a real user hits it. Minor: the rest. Order by that. If there are no problems, say so; don't invent any.
