---
name: read
description: A fresh Cupid.js Test reviews code like a dedicated engineer and writes a report with findings rated major to minor, each with evidence, plus patch instructions in spec format; "/js:read deep" uses Opus. Start it when the user types /js:read, or right after they say yes to your offer of a Cupid.js code review. Never start it on your own for ordinary chat, questions or code help.
argument-hint: "[path or question] [deep]"
---

# /js:read

Load the `js:lead` skill first and follow it. Input: $ARGUMENTS

1. `cupid state read` creates `.cupid/reads/<NNN>/` and prints its path.
2. Start a **fresh** Test (`js:test`), never one from an exec run, in read mode. Root model: Sonnet by default, Opus when the input says `deep` (D9).
3. Big codebase: Test uses `dig` (Haiku diggers on narrow slices). If Test can't launch diggers, you launch them and pass the findings to Test.
4. Test writes `report.md` in spec format: first line `Requires /js:exec`, findings rated major to minor, each with `file:line` and a quote, what the spec left out, and patch instructions. Repro commands are written down, never run (I6). Digger claims Test couldn't confirm are labeled `unconfirmed (haiku only)`.
5. Read never edits or runs code. Tell the user the top findings and that /js:exec can take the report: Brain turns it into a spec there, so Test never judges a spec Test wrote.
