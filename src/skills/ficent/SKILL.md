---
name: ficent
description: Cupid.js efficiency and tidiness checklist that every role follows. Files not context, short capped reports, read only what's needed, trash never delete, everything inside Cupid's folders.
user-invocable: false
---

# ficent checklist

- **Cupid's folders only:** run files go in `.cupid/` in the project; global things in Cupid's data folder (`cupid state paths`). A hook blocks logs and reports anywhere else.
- **Files, not context:** raw logs, command output and diffs go to files. Pass a path and a 5-line summary, never the whole thing.
- **Evidence stays raw:** Test reads command output and diffs uncompressed. If something was compressed by Headroom, pull the original with its retrieve tool first.
- **Read only what's needed:** start from the touch list and Codanna (symbol, callers, impact), then open only the lines you need. Log any full-file fallback.
- **Caps:** Work's facts report 40 lines, digger findings 40 lines, verdict files only the fields they need.
- **Reuse only where it saves tokens:** Work and Brain are resumed; Test and /js:read start fresh.
- **Never delete:** move to the trash in Cupid's data folder with a one-line note why. `cupid tidy --apply` does this.
- **One number decides:** tokens per passed task.
