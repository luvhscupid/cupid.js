---
name: install
description: Add a skill to Cupid.js through quarantine, inspection, classification, a conflict check and an adapter file, so the original stays unedited and updatable. Use when the user types /js:install.
argument-hint: "<skill source>"
disable-model-invocation: true
---

# /js:install

Load the `js:lead` skill first and follow it. Source: $ARGUMENTS

`cupid state paths` prints Cupid's data folder (`skills` below means its `skills/` folder).

1. **Quarantine:** fetch into `skills/_incoming/<name>/`. Nothing in it runs.
2. **Inspect:** show the user what it contains, especially scripts, shell commands and network calls. A skill is code that runs with their permissions. Stop here without their yes.
3. **Classify:** its domain (web design, backend, testing, docs...) and which roles may use it.
4. **Conflict check:** different domains never conflict; they're picked by task. Only two skills with opposite rules for the same domain get one question: which wins, or split by scope.
5. **Adapter:** move it to `skills/<name>/` unedited and write `skills/<name>/adapter.md` beside it: roles and tasks it's bound to, and overrides for anything that fights Cupid's rules (strip "ask the user" for Work, strip "declare done", redirect output paths into Cupid's folders).
6. **Register:** `cupid lock skill skills/<name> --domain <domain> --roles work,test` hashes the whole folder into `skills/registry.json`. Preflight refuses a run if a registered skill changed or vanished since this review, so an update always comes back through /js:install.
7. **Evidence keys** (optional): if the skill's method produces an artifact that proves it was followed (a screenshot, a benchmark file), put `evidence: <key>, <key>` in `adapter.md`. Work's report must then name a file for each key, or the verdict can't pass.
