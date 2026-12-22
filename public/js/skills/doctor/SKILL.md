---
name: doctor
description: Check that Cupid.js can run here and set it up for the user. Health check, model per role, installed skills, recommended tools, Auto-Adapt, trusted folders, home and workspace. Use when the user types /js:doctor.
argument-hint: "[section or change]"
disable-model-invocation: true
model: haiku
effort: low
---

# /js:doctor

Input: $ARGUMENTS

Doctor is cheap on purpose: the helper does the checking, you only show what it prints. Don't read files, don't load other skills, don't explore.

1. Run `cupid state doctor`. Show the user its output as it is. Keep its OK, MISSING, BROKEN and NOT SEEN YET words (NOT SEEN YET only means no hook has fired yet; it clears after one edit).
2. For every MISSING or BROKEN line, give the fix the line names. Change nothing yet.
3. Make a change only when the user asks for it, with the command below. Run one command per change. Then run `cupid state doctor` again and show the changed section.

| The user wants | Command |
|---|---|
| A model for a role | `cupid state settings set models.<brain\|work\|test\|digger> <model[:effort]\|auto>` (add `--project` for this project only) |
| Auto-Adapt on or off | `cupid state adapt on` or `cupid state adapt off` |
| See or delete a preference | `cupid state adapt list`, `cupid state adapt remove <P-id>` |
| Trust a folder | `cupid state trust add "<folder>" --approved "<their words>"` |
| Stop trusting a folder | `cupid state trust remove "<folder>"` (its .cupid/ data stays) |
| Move the home | `cupid state settings set home "<folder>"` asks first (the seal moves with it); on their yes, the same with `--approved "<their reply>"`. It copies; the old copy stays |
| Set the workspace | `cupid state settings set workspace "<folder>"` |
| Turn the compressor on or off (off by default) | `cupid state settings set compress on` (add `--project` for this project only) |
| Install a tool | `cupid state doctor install <name>` shows the command. Ask the user about that one item. On their yes: `cupid state doctor install <name> --approved "<their words>"` |

Rules:
- Lead's own model is the session's: point the user to `/model`.
- Install one item at a time, each with its own yes. Never install without one.
- Auto-Adapt is about this user and project. It never changes a check, verdict, lock or approval. The helper refuses those.
