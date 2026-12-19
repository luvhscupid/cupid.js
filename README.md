# Cupid.js

A from-scratch Claude Code plugin. You talk to one Lead; behind it a Brain plans, Work builds and Test proves the result with evidence. "js" means just, not JavaScript.

- **Spec:** [docs/SPEC.md](docs/SPEC.md) (v0.2, all 12 design decisions settled)
- **Explainer page:** [cupid-js.pages.dev](https://cupid-js.pages.dev), source in [site/index.html](site/index.html)

## Status

Design is settled; the plugin code is not in this repo yet. Stage 0 (an empty plugin named `js` plus probe skills, see section 12 of the spec) comes next. Per the spec, the plugin lives in `src/` with a `.claude-plugin/marketplace.json` at the repo root.

## Modes

| Command | What it does |
|---|---|
| `/js:think` | Plan with Lead while Brain explores; ends with save or execute |
| `/js:exec` | Preflight, lock the checks, build, judge with evidence |
| `/js:read` | A fresh Test reviews code and writes a report with patch instructions |
| `/js:install` | Add a skill through quarantine, inspection and an adapter |
| `/js:evo` | Propose improvements to Cupid.js itself, only on your yes (private build) |
