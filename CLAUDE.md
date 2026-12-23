# Working on Cupid.js

This file is for working ON Cupid.js. The plugin never loads it (a CLAUDE.md at a plugin root isn't loaded); role instructions live in `src/skills/` and `src/agents/`.

- The design is `docs/SPEC.md` (v0.4). `docs/design-evolution.md` is the ledger of every design cycle: read it before changing the design, and add to it when you do. Change behaviour only to match it, or update the spec in the same change.
- The plugin is `src/` (plugin name `js`, so commands are `/js:think` and so on). The root `.claude-plugin/marketplace.json` installs `public/js/`, the public build: never edit it by hand; after any change in `src/`, run `python3 tools/release.py` to regenerate it (the self-tests fail while it's stale). For the private build, run `claude --plugin-dir ./src`.
- `src/bin/cupid` is on the Bash PATH once installed; its code is `src/lib/`, standard library only: `cupid_cli.py` is the entry point (paths, run state, `cupid state`, the seal, tidy, local, approvals, the HOOKS table), `cupid_verdict.py` holds `cupid lock`, the ficent code checks and `cupid verdict`, `cupid_hooks.py` the hook handlers, `cupid_doctor.py` and `cupid_cache.py` doctor and the cache. `cupid_cli` re-exports every name of the split-out modules, so `cupid_cli.<name>` keeps working.
- Keep it small: six hooks (`src/hooks/hooks.json`; the sixth, `user-prompt`, was the user's call on Dec 22, 2026) and five helpers (`cupid lock`, `cupid verdict`, `cupid state`, `cupid tidy`, `cupid local`). A new rule goes into one of these, not a new mechanism. The one Claude Code mod, `src/hooks/doctor-pane.js` (0.5.0, the user's call on Dec 22, 2026: "make it like claude code"), only draws /js:doctor: it holds no rule, approves nothing and never submits a prompt. `tools/doctor_pane_test.mjs` tests it with a stand-in for Claude Code.
- Evo is private: everything evo lives in `src/skills/evo/`, `src/lib/cupid_evo.py` and the `# evo:begin` blocks in `cupid_cli.py`. `tools/release.py` strips all of it. The SessionEnd hook stays in the public build, where it only records Lead's tokens.
- Public files must not contain the word evo outside those places: the release build checks for leftovers.
- Before you push: `tools/validate.sh` (self-tests, `claude plugin validate`, release build).
- The explainer page (cupidjs.pages.dev) isn't in this repo, by the user's choice on Dec 22, 2026. Its source is kept outside it and deployed to Cloudflare Pages directly; automatic deploys from this repo are off. Don't add it back.
- `bin/` at the root is a recycle bin, never on PATH.
