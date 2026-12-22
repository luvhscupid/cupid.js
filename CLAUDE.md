# Working on Cupid.js

This file is for working ON Cupid.js. The plugin never loads it (a CLAUDE.md at a plugin root isn't loaded); role instructions live in `src/skills/` and `src/agents/`.

- The design is `docs/SPEC.md` (v0.4). `docs/design-evolution.md` is the ledger of every design cycle: read it before changing the design, and add to it when you do. Change behaviour only to match it, or update the spec in the same change.
- The plugin is `src/` (plugin name `js`, so commands are `/js:think` and so on). The root `.claude-plugin/marketplace.json` installs `public/js/`, the public build: never edit it by hand; after any change in `src/`, run `python3 tools/release.py` to regenerate it (the self-tests fail while it's stale). For the private build, run `claude --plugin-dir ./src`.
- `src/bin/cupid` is on the Bash PATH once installed; its code is `src/lib/cupid_cli.py`, standard library only.
- Keep it small: six hooks (`src/hooks/hooks.json`; the sixth, `user-prompt`, was the user's call on Dec 22, 2026) and five helpers (`cupid lock`, `cupid verdict`, `cupid state`, `cupid tidy`, `cupid local`). A new rule goes into one of these, not a new mechanism.
- Evo is private: everything evo lives in `src/skills/evo/`, `src/lib/cupid_evo.py` and the `# evo:begin` block in `cupid_cli.py`. `tools/release.py` strips all of it. The SessionEnd hook stays in the public build, where it only records Lead's tokens.
- Public files must not contain the word evo outside those places: the release build checks for leftovers.
- Before you push: `tools/validate.sh` (self-tests, `claude plugin validate`, release build).
- `site/` is the explainer page, deployed by Cloudflare Pages on every push to main. Leave it alone unless the page itself is the task.
- `bin/` at the root is a recycle bin, never on PATH.
