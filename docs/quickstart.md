# Quickstart

From install to a merged change in a few minutes. Everything here runs inside Claude Code.

## 1. Install

```
/plugin marketplace add luvhscupid/cupid.js
/plugin install js@cupid
```

You need Python 3.9 or newer, git, [Codanna](https://github.com/bartolli/codanna) and [context-mode](https://github.com/mksglu/context-mode) (a Claude Code plugin that needs Node.js 24.15 or newer). On Windows, Git Bash too.

Turn on updates once, so new versions arrive without installing again: run `/plugin`, open **Marketplaces**, pick **cupid** and turn on auto-update. Claude Code then fetches a new version a few minutes after you start a session, and it loads the next time you start Claude Code or run `/reload-plugins`. Claude Code leaves auto-update off for marketplaces like this one until you turn it on. To update by hand instead: `claude plugin update js@cupid` in your shell, then `/reload-plugins`. A run that's in progress carries on after an update.

`/js:doctor` shows whether auto-update is on, under Settings.

To remove it: `claude plugin uninstall js@cupid --keep-data` keeps your settings, trusted folders, installed skills and run records for a later install. A plain uninstall deletes them (that's Claude Code's default for a plugin's data folder); your project's own `.cupid/` folder stays either way.

## 2. Check the project

Open Claude Code in a git project and run:

```
/js:doctor
```

Each row says OK, MISSING, BROKEN or NOT SEEN; the long fixes are numbered at the end, and the line at the top says what to do first. It opens as a pane: in the terminal, arrows move, Enter changes, Esc closes; in the desktop app, press a tab or a row, and change a value with its button or list. The usual first fix is trusting the folder: Cupid.js only starts runs in folders you approved, and Lead asks you once.

## 3. Pick your models

Lead is the main session: your own agent, the one you talk to, on whatever model you start Claude Code with. It watches the others for you. Pick the models for Brain, Work and Test in `/js:doctor`, or leave them on `auto`: Haiku, with Work and Test moved up to Sonnet when Brain sizes a task as large. A model you set is always used as set; the helper checks everything a role claims, whichever model it is.

If Codanna is installed, give the project its own index first: `codanna init`, then `codanna index` with your code folders (for example `codanna index src`), not built copies or docs. `/js:doctor` names the folders it would pick.

## 4. Make a small fix

```
/js:exec make add() in src/add.py return the sum
```

What happens, in order:

1. Lead writes your words into the brief, and Brain turns them into a short spec with checkable criteria.
2. Lead asks you to freeze the spec, and you say yes in your own words. Only a reply to that question counts, and only a yes ("yes", "ok freeze it", "freeze it, the hotkey can change later"; not "ok later" or "wait"). Lead copies your words into the lock.
3. Test writes the acceptance checks and proves they fail on the code as it is now (red first).
4. Work makes the change in a separate worktree and commits it, with a test of its own. For Python and JavaScript the helper checks that test fails on the old code.
5. The helper runs the checks and records the evidence. Test judges it.
6. A run verdict on the final tree. If it's valid, the helper merges.
7. If the spec lists setup you'd do by hand (a fix like this one has `none`), Claude asks whether to set it up now and does it with you, one step at a time. You only do the sign-ins, terms and Allow buttons.

At the end Lead says "checks passed", lists what wasn't tested for real (anything that needs your eyes, and changed code nothing ran), and shows tokens per role. Start the next run in a new chat, so Lead begins with an empty context.

## 5. Bigger work

For anything you want to think through first:

```
/js:think how should we add CSV export?
```

Lead talks it through with you while Brain explores. It ends with one question: save the plan for later, or execute now.

## 6. See what it cost, undo if needed

```
cupid state tokens          # tokens per role, and Lead's tokens per stage
cupid state compare A B     # two runs side by side: setting, verdict, tries, lines changed, tokens
```

To undo a merged run, ask Lead ("roll back run 003"). It runs `cupid state rollback <run>`, which records the question, asks you, and on your yes reverts the merge with `git revert`. Approvals are checked against the messages you send in Claude Code, so a yes typed in a terminal doesn't count.

## Where things live

- Each project gets a gitignored `.cupid/` folder for its runs.
- Settings, skills and logs live in `~/.claude/plugins/data/js-cupid/` and survive updates.

Next: [how it fits together](architecture.md), the full [spec](SPEC.md), and [what the guards stop](threat-model.md).
