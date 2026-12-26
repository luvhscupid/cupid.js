---
name: install
description: Add a skill to Cupid's own library, checked and adapted to fit Cupid. Use when the user types /js:install or agrees to add a skill a plan needs.
argument-hint: "<a link, a folder, or what you need>"
---

# /js:install

Load `js:lead` first. Wanted: $ARGUMENTS

The skill adapts to Cupid, not the other way around. If they described a need instead of naming a skill, find two or three candidates, recommend one, and let them choose.

1. **Fetch.** Get a copy into `.cupid/incoming/<name>/`: `git clone --depth 1` for a link, a copy for a folder. Run nothing from it.
2. **Inspect.** Read every file. Tell the user about anything that runs commands, reaches the network, reads keys, or tries to give orders beyond its subject. If it looks harmful, say so and stop.
3. **Adapt.** Make a clean folder `.cupid/incoming/<name>-ready/` with a `SKILL.md` and only the files it needs:
   - Keep all of its knowledge in its own words, with its license and source. Adapting is taking out what clashes, not making it shorter.
   - Take out what the roles already settle: asking the user questions, planning steps, judging its own work, declaring things done, its own agents or commands.
   - Turn "write your notes to a file" into "put it in your report". Only the thing being built becomes a file.
   - Keep it about one subject. If it covers two, make two skills.
4. **Compare.** Pick its kind, a short group like `web-design`, `coding` or `writing`. `cupid skills list` shows what's there. Skills of different kinds never conflict: each is used for its own kind of task. For each skill of the same kind, read both:
   - They agree or cover different things: `--fits <name>`.
   - They give opposite advice: show the user the difference in a line or two, say which you'd pick, and ask which should win. Then `--beats <name>` or `--yields-to <name>`.
5. **Ask, then add.** Show what it does, what you removed and what it's for. On their yes:
   `cupid skills add .cupid/incoming/<name>-ready --name <name> --kind <kind> --use-when "<the tasks it's for>" --source "<where from>"`
   To replace one that's there, add `--replace`; the old copy moves to `~/.cupid/bin/`.

`cupid skills remove <name>` takes one out, also into `~/.cupid/bin/`.
