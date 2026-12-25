---
name: install
description: Add a skill to Cupid.js through quarantine, inspection, classification, a conflict check and an adapter file, so the original stays unedited and updatable. Use when the user types /js:install.
argument-hint: "<skill source>"
disable-model-invocation: true
---

# /js:install

Load the `js:lead` skill first and follow it. Source: $ARGUMENTS

`cupid state paths` prints Cupid's data folder (`skills` below means its `skills/` folder).

1. **Quarantine:** `cupid lock skill <folder or git URL> --fetch` copies it into `skills/_incoming/<name>/` (a GitHub `/tree/<branch>/<path>` link works too) and lists its files, with every script (an extension or not), empty or hidden text (HTML comments, invisible characters), links to files that aren't there, and every line that reaches the network or runs commands. It's named by its SKILL.md; when a skill of that name is already installed, the output says it would be replaced: tell the user. Nothing in quarantine runs. The helper does the copy, so it works during a run too, where a direct copy into Cupid's data folder is refused.
2. **Inspect:** read what the helper listed, especially scripts, shell commands and network calls. A skill is code that runs with the user's permissions, so all of it goes in front of them at step 6.
3. **Classify:** its domain (web design, backend, testing, docs...) and which roles may use it.
4. **Conflict check:** different domains never conflict; they're picked by task. Only two skills with opposite rules for the same domain get one question: which wins, or split by scope.
5. **Adapter:** write it in the project's `.cupid/` folder (say `.cupid/adapter-<name>.md`): roles and tasks it's bound to, and overrides for anything that fights Cupid's rules (strip "ask the user" for Work, strip "declare done", redirect output paths into Cupid's folders).
6. **Ask, then adopt and register:** run `cupid lock skill <name> --adopt .cupid/adapter-<name>.md --domain <domain> --roles work,test` first: it records the question and stops. Then show the user, in a few lines, what the skill holds (the scripts and flagged lines from step 1), its domain and roles, and the adapter, and ask whether to add it. Stop here without their yes. On their yes, the same command with `--approved "<their reply>"`. The helper moves the skill into `skills/<name>/` unedited (an older copy goes to the trash), puts the adapter beside it and hashes the whole folder into `skills/registry.json`. Preflight refuses a run if a registered skill changed or vanished since this review, so an update always comes back through /js:install.
7. **Evidence keys** (optional): if the skill's method produces an artifact that proves it was followed (a screenshot, a benchmark file), put `evidence: <key>, <key>` in `adapter.md`. Work's report must then name a file for each key, or the verdict can't pass.
8. **Remove:** to take a skill out, ask the user, then `cupid lock skill <name> --remove --approved "<their reply>"`. Its folder goes to the trash and no plan can name it any more.

Installed skills reach the team by themselves: Brain's planning step lists them, so it can name them in `skills.txt`, and each role's step names the `SKILL.md` of the skills installed for that role.
