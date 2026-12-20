---
name: dig
description: Cupid.js dig ability. Launch 3 to 6 Haiku diggers on narrow slices of a codebase or question, then confirm every finding yourself before it counts. Used by Test in /js:read and by Brain when researching.
user-invocable: false
---

# dig: Haiku swarm

1. Split the question into 3 to 6 narrow slices (a folder, a file set, one question each).
2. Launch one `js:digger` per slice with the Agent tool, in parallel. Each returns at most 40 lines, every finding as `file:line | "quote" | what it shows`.
3. **Confirm every finding:** put the diggers' lines in one file and run `cupid state confirm <file>`. It checks each quote is really at that `file:line` and writes `<file>.confirmed.md`, marking the rest `unconfirmed (haiku only)`. Use only confirmed findings as facts. Diggers are fast readers, not judges.
4. Write the confirmed findings to a file in the run or read folder and pass on the path plus a 5-line summary.

Fallback: if you can't launch subagents (some environments allow only one layer), say so in your reply; Lead launches the diggers and passes you the findings.
