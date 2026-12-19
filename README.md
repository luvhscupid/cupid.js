# Cupid.js

A from-scratch Claude Code plugin. You talk to one Lead; behind it a Brain plans, Work builds and Test proves the result with evidence. "js" means just, not JavaScript.

- **Spec:** [docs/SPEC.md](docs/SPEC.md) (v0.3; the 12 design decisions still stand)
- **Design ledger:** [docs/design-evolution.md](docs/design-evolution.md): what each improvement cycle found, changed, tested and left open
- **Explainer page:** [cupid-js.pages.dev](https://cupid-js.pages.dev), source in [site/index.html](site/index.html)

## Status

Stage 0 skeleton (v0.1.0): the plugin, its four roles, five modes, five guardrail hooks and the `cupid` helper are in `src/`. Self-tests pass in the cloud; the checks that need a real Claude Code session run on your PC (spec section 12, Stage 0).

## Install from this repo

```
/plugin marketplace add luvhscupid/cupid.js
/plugin install js@cupid
```

Or try it without installing: `claude --plugin-dir ./src`.

The helper needs Python 3.9 or newer. The local-model service in `src/server/` needs `pip install -r src/server/requirements.txt` and stays off until Stage 0 shows it matches Haiku (decision D10).

## Layout

```
.claude-plugin/marketplace.json   install source for Claude Code
src/                              the plugin "js" (what gets installed)
  .claude-plugin/plugin.json
  agents/   brain, work, test, digger
  skills/   think, exec, read, install, evo (modes) + lead, dig, ficent
  hooks/    hooks.json: the five guardrails
  bin/      cupid (lock, verdict check, state, tidy, local)
  lib/      the helper's Python code (standard library only)
  server/   FastAPI stub for the local model
  .mcp.json Codanna
tools/                            selftest.py, release.py (strips evo), validate.sh
bin/                              recycle bin, never on PATH
docs/SPEC.md, site/
```

## Develop

`tools/validate.sh` runs the self-tests, `claude plugin validate` and the release build.

## Modes

| Command | What it does |
|---|---|
| `/js:think` | Plan with Lead while Brain explores; ends with save or execute |
| `/js:exec` | Preflight, lock the checks, build, judge with evidence |
| `/js:read` | A fresh Test reviews code and writes a report with patch instructions |
| `/js:install` | Add a skill through quarantine, inspection and an adapter |
| `/js:evo` | Propose improvements to Cupid.js itself, only on your yes (private build) |
