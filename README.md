# Cupid.js

A small team for [Claude Code](https://claude.com/claude-code). You talk to one of them. The others think, build and check.

| Role | Job |
|---|---|
| **Lead** | Talks to you, remembers why you wanted it, runs the team and answers for it |
| **Brain** | Explores the idea, sharpens it and writes the plan |
| **Work** | Builds the plan. One Work stays for the whole job, so quality stays even |
| **Test** | Checks the plan and the result against each other, and passes or fails it |

## What you type

| Command | What happens |
|---|---|
| `/js:think <idea>` | You and Lead think it through with Brain. You end up with a plan. Nothing is built |
| `/js:exec` | The plan gets built and checked. It only builds a plan you said yes to |
| `/js:read <what>` | Test inspects code you already have and writes a report with ranked problems and fixes |
| `/js:install <skill>` | Adds a skill to Cupid's own library, adapted so it fits. If two skills clash, you pick |
| `/js:evo` | The owner's mode: Cupid looks back at its own runs and suggests how to improve itself |

## How a build goes

1. Test writes the checks before any code exists. They have to fail on the old code, then they're locked.
2. Work builds on a separate branch and commits.
3. A small program runs the locked checks on that exact commit. Test reviews the change and passes or fails it.
4. A fail goes back to the same Work with the details. After three fails, you decide what happens.
5. A pass brings the work to your branch, and Lead explains what you got and what still needs your eyes.

## What it stands on

- **[Codanna](https://github.com/bartolli/codanna)** shows what uses a function and what a change to it touches, so the team doesn't break something it didn't look at.
- **[context-mode](https://github.com/mksglu/context-mode)** keeps big tool output out of the conversation.
- **Lean rules**, Cupid's own: use what's already there, and write the least code that gives the same result. Safety is never cut.
- **A compressor**, Cupid's own: long test and build output becomes a short view, and the full text stays on disk.

## Install

You need Claude Code 2.1.296 or newer, git, and Python 3.9 or newer. On Windows, Git Bash too.

```
/plugin marketplace add luvhscupid/cupid.js
/plugin install js@cupid
/plugin marketplace add mksglu/context-mode
/plugin install context-mode@context-mode
```

Codanna is a separate program: follow [its install page](https://docs.codanna.sh/installation). Cupid works without Codanna or context-mode too, but uses more. `cupid tools` says what is missing.

## Where things go

Everything about a project's runs is in its `.cupid/` folder, which git ignores: one folder per run in `.cupid/log/`. The skill library is in `~/.cupid/`, shared by your projects. When Lead asks you for a yes, Cupid keeps what you type there until you give it, so it can check Lead's quote. After that it keeps only the question and the message with your yes. Saving a plan for later ends this too. Nothing is written anywhere else, and removed skills go to `~/.cupid/bin/` instead of being deleted.

## What it can't promise

The helper refuses a pass without recorded checks, a merge without a pass, and edits by the wrong role. It isn't a wall. An agent with a command line can still change files through it, and could forge a yes the same way: the helper checks Lead's quote against what you typed, which stops mistakes, not sabotage. Checks run on your computer as you, without a sandbox.

“js” means “just”. [MIT licensed](LICENSE).
