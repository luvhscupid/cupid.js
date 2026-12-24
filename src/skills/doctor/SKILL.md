---
name: doctor
description: Cupid.js health check and settings (each role's model, the spending cap). Use it when the user types /js:doctor or asks about Cupid.js's settings.
argument-hint: "[what to change]"
---

Run `cupid doctor` and tell the user what's missing or odd, in a few lines. The user wants: $ARGUMENTS

To change something: `cupid set <brain|work|test> <model[:effort]>` or `cupid set cap_usd <dollars>`, or `cupid set without context-mode` when they don't want a tool, with `--global` for every project. Only set what the user asked for. Never suggest replacing a model they chose. Lead is this chat's own model (`/model`).
