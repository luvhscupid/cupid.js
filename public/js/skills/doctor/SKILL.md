---
name: doctor
description: Check that Cupid.js can run here and set it up for the user. Health check, model per role, installed skills, recommended tools, Auto-Adapt, trusted folders, home and workspace. Start it when the user types /js:doctor, or right after they say yes to your offer to check Cupid.js's setup. Never start it on your own for ordinary chat, questions or code help.
argument-hint: "[section or change]"
model: haiku
effort: low
---

# /js:doctor

Input: $ARGUMENTS

Doctor is light on purpose: the helper does the checking, you only show what it prints. Don't read files, don't load other skills, don't explore.

When the user types /js:doctor in Claude Code's terminal or desktop app, the doctor pane opens instead (Claude Code draws it; you don't run then). You run when the pane can't: `claude -p`, Remote Control from the phone or web, another plugin, or words after /js:doctor.

1. Run `cupid state doctor`. Show the user its output as it is, inside one code block so the columns stay aligned. Keep its OK, MISSING, BROKEN and NOT SEEN words (NOT SEEN only means a hook hasn't fired yet; user-prompt fires only in a project Cupid.js works in).
2. Below the block, say in one line what to do first (its Next line). The numbered Fixes at the end hold the long fixes. Change nothing yet.
3. Make a change only when the user asks for it, with the command below. If you started doctor after the user's yes to a check, that yes was to look: it is never a yes to any change below. Trusting a folder, installing a tool, moving the home and every other change still need the user's own ask, and the ones that say so their own yes. Run one command per change. Then run `cupid state doctor` again and show the changed section.

| The user wants | Command |
|---|---|
| A model for a role | `cupid state settings set models.<brain\|work\|test\|digger> <model[:effort]\|auto>` (add `--project` for this project only) |
| Auto-Adapt on or off | `cupid state adapt on` or `cupid state adapt off` |
| See or delete a preference | `cupid state adapt list`, `cupid state adapt remove <P-id>` |
| Trust a folder | `cupid state trust add "<folder>"` records the question; after their yes, the same with `--approved "<their words>"` |
| Stop trusting a folder | `cupid state trust remove "<folder>"` (its .cupid/ data stays) |
| Move the home | `cupid state settings set home "<folder>"` asks first (the seal moves with it); on their yes, the same with `--approved "<their reply>"`. It copies; the old copy stays |
| Set the workspace | `cupid state settings set workspace "<folder>"` |
| Turn the compressor on or off (off by default) | `cupid state settings set compress on` (add `--project` for this project only) |
| Install a tool | `cupid state doctor install <name>` shows the command. Ask the user about that one item. On their yes: `cupid state doctor install <name> --approved "<their words>"` |

Rules:
- Lead's own model is the session's: point the user to `/model`.
- Install one item at a time, each with its own yes. Never install without one.
- Auto-Adapt is about this user and project. It never changes a check, verdict, lock or approval. The helper refuses those.
