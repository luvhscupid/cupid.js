# Cupid.js

**Plug Cupid.js into your agent, and it runs the whole team for you.**

You keep talking to the agent you already trust. It keeps its name, its memory and the way it talks to you. When there's something to build, it calls in a team:

- **Brain** thinks it through and writes the plan.
- **Work** builds it, one piece at a time.
- **Test** tries to break it, and nothing gets merged until the proof is there.

Your agent watches all three and only comes to you when a decision is yours.

Cupid.js is a free plugin for [Claude Code](https://claude.com/claude-code), tested on Windows and Linux.

## Set it up

Copy this line and give it to your agent:

```
Read https://cupidjs.pages.dev/setup.md and set up Cupid.js for me.
```

It checks what you have, asks before it installs anything, explains what changes and offers a tiny first job. The [setup file](https://cupidjs.pages.dev/setup.md) is short, so read it first if you like.

<details>
<summary>I'd rather do it myself</summary>

You need Claude Code, Python 3.9 or newer, git, [Codanna](https://github.com/bartolli/codanna) and [context-mode](https://github.com/mksglu/context-mode) (which needs Node.js 24.15 or newer). On Windows, Git Bash too. Then, in Claude Code:

```
/plugin marketplace add luvhscupid/cupid.js
/plugin install js@cupid
/reload-plugins
```

Run `/js:doctor` in your project. It says what's missing and how to fix it.

</details>

## What a job looks like

```
/js:exec let people download their orders as a spreadsheet
```

1. Brain writes a short plan with checks a computer can run. Your agent brings it to you, and nothing is built until you say yes. That yes also covers the merge, as long as every check passes and nothing is flagged.
2. Test sets up the checks. They have to fail on today's code, then they're locked.
3. Work builds it in a separate copy of your project.
4. The checks run. If one fails, Work gets it back with the exact error. After three tries, your agent asks you what to do.
5. When everything passes, Test goes over the final version, it's merged, and your agent tells you what still needs your own eyes.

## What you can ask for

| Command | What it does |
|---|---|
| `/js:think` | Talk an idea through and get a plan. Nothing is built |
| `/js:exec` | Build it, prove it, merge it |
| `/js:read` | Have Test review code you already have. It only reads |
| `/js:doctor` | Check that everything is healthy, and choose the model for each role |

## “Done” needs proof

Any agent can say it's finished. Cupid.js keeps the rules in code, so they hold for your own agent too:

- A small program runs the checks and records the result. No agent types it in.
- Every new check has to fail on the old code first, so an empty check can't pass.
- The checks are locked before Work starts. Changing them needs your yes.
- Work never judges its own code. Test does, on the exact version that gets merged.
- A new app gets started and used for real before it's merged. If that can't be done on your computer, your agent says so and you try it first.
- Your yes has to be in a message you sent after the question was asked.

It isn't a vault: an agent with a full command line can still find ways around some of this. The [threat model](docs/threat-model.md) lists what's stopped and what still gets through.

## Lead is a role, not a character

In the docs you'll see the name **Lead**. That's the role your agent steps into when you call Cupid.js: it speaks for the team and speaks for you. It brings its own voice, and Cupid.js keeps the rules.

You choose the model for every role, your agent's included.

## Where it stands

Every version is tested automatically on Windows and Linux. Full runs on a real Windows computer have passed on 0.4.3 to 0.4.7, 0.6.0 and 0.8.2. The 0.8.2 app passed its checks but was never started for the person who asked for it, so 0.9.0 now starts a new app and uses it for real before calling it done. 0.9.0 itself hasn't had a full run with a real model yet.

## Updates and removal

Turn on auto-update once in `/plugin`, under **Marketplaces**, **cupid**. To remove Cupid.js and keep your settings and run records, use `claude plugin uninstall js@cupid --keep-data`. Without `--keep-data` they're deleted. Your project's own `.cupid/` folder stays either way.

## Read more

- [Quickstart](docs/quickstart.md): from install to a merged change
- [How it fits together](docs/architecture.md): the parts on one page
- [In detail](docs/details.md): costs, code checks, status and the repo's layout
- [Threat model](docs/threat-model.md) and [spec](docs/SPEC.md)
- [Changelog](CHANGELOG.md) and [design ledger](docs/design-evolution.md)

To undo a merged job, ask your agent to roll it back. To work on Cupid.js itself, start with [CLAUDE.md](CLAUDE.md).

“js” means “just”, not JavaScript. [MIT licensed](LICENSE).
