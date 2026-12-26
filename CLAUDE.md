# Working on Cupid.js

For work on this repository. The plugin never loads this file.

- `src/` is the plugin (name `js`). `src/skills/` holds the modes and abilities, `src/agents/` the roles, `src/lib/cupid.py` the helper, `src/hooks/hooks.json` the three events the helper listens to: a tool call (the guard), the user's typing (the yes) and an agent starting (which Work is on the run).
- It stands on four things, each with one job, so no two work on the same text: Codanna finds code (`src/lib/codanna.py`, over its command line), the compressor shortens commands a role runs through `cupid squeeze` and failed checks (`src/lib/squeeze.py`), context-mode takes the other output over 4 KB, and `src/skills/lean/` keeps the code small.
- A squeezed view is never proof. Full outputs stay in the run folder, and verdicts use those.
- Merging to `main` ships: the marketplace serves `src/` from there, and an install updates when `version` in `src/.claude-plugin/plugin.json` changes. Add the release to `src/CHANGELOG.md`.
- Try it without installing: `claude --plugin-dir ./src`.
- Before a push: `tools/check.sh`.

## Keep it small
The version before 1.0 grew to thousands of lines of rules and got in its own way. So:
- The helper holds only what must be true whatever a model says: the user's yes, checks locked before work, results the program recorded itself, no pass without them, no merge without a pass. Anything else is a sentence in a skill, or nothing.
- Standard library only, and the rules stay in one file. If a change needs a new state, a new file format or a second hook event, look for what to remove first.
- Fix a problem a run really had. Don't guard against ones nobody has seen.
- An instruction is written once, in the role that follows it.

## Tidy
The main folder holds `src/`, `bin/`, `tools/`, `README.md`, `CLAUDE.md`, `AGENTS.md` and `LICENSE`. `bin/` is the recycle bin. Run logs stay in `.cupid/`, which git ignores.
