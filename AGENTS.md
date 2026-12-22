# Agents working on this repo

Read `CLAUDE.md` first; it applies to every coding agent, not only Claude.

Quick map:
- `docs/SPEC.md`: the design. `docs/design-evolution.md`: the ledger of design cycles and what's still open. Section 7 lists the hooks and helpers, section 8 the folder layout, section 12 the build stages.
- `src/`: the plugin (`js`). Agents in `src/agents/`, skills and modes in `src/skills/`, guardrail hooks in `src/hooks/`, helper code in `src/lib/`, the local-model stub in `src/server/`.
- `tools/`: `selftest.py`, `release.py`, `validate.sh`.

Rules: run `tools/validate.sh` before you push, keep changes inside the spec. The explainer page isn't in this repo.
