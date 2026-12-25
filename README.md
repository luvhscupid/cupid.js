# Cupid.js

Plug Cupid.js into your agent, and it runs the whole team for you. A from-scratch Claude Code plugin: you keep talking to the agent you trust, which steps into the Lead role; behind it a Brain plans, Work builds and Test proves the result with evidence. Every step is spelled out and checked by a helper, so whatever model fills a role, it gets caught when it's wrong. "js" means "just": short and fast, not JavaScript. The ficent ability stands for any word ending in -ficent (efficient, sufficient, proficient), not only efficient.

- **Quickstart:** [docs/quickstart.md](docs/quickstart.md): install to a merged change in a few minutes
- **Architecture:** [docs/architecture.md](docs/architecture.md): the parts on one page, and who decides what
- **Spec:** [docs/SPEC.md](docs/SPEC.md) (v0.4)
- **Changelog:** [CHANGELOG.md](CHANGELOG.md)
- **Design ledger:** [docs/design-evolution.md](docs/design-evolution.md): what each improvement cycle found, changed, tested and left open
- **Explainer page:** [cupidjs.pages.dev](https://cupidjs.pages.dev)

## Install

```
/plugin marketplace add luvhscupid/cupid.js
/plugin install js@cupid
```

Turn on updates once, so new versions arrive without installing again: run `/plugin`, open **Marketplaces**, pick **cupid** and turn on auto-update. Claude Code then fetches a new version a few minutes after you start a session, and it loads the next time you start Claude Code or run `/reload-plugins`. Claude Code leaves auto-update off for marketplaces like this one until you turn it on. To update by hand instead: `claude plugin update js@cupid` in your shell, then `/reload-plugins`. A run that's in progress carries on after an update.

To remove it: `claude plugin uninstall js@cupid --keep-data` keeps your settings, trusted folders, installed skills and run records for a later install. A plain uninstall deletes them (that's Claude Code's default for a plugin's data folder); your project's own `.cupid/` folder stays either way.

Then run `/js:doctor` once in your project: it checks that Cupid.js can run there (Python, git, the hooks, Codanna, context-mode, whether Claude Code lets Work commit, trusted folders) and gives one fix for each problem. It opens as a pane like Claude Code's `/config`: five tabs (Health, Models, Tools, Folders, Settings). In the terminal, arrow keys move, Enter changes a model or a setting, Esc closes; in the desktop app, tabs and rows are buttons, and a model or setting changes with its own button or list. Where no pane can be drawn (`claude -p`) it prints the same thing as text: problems first, one short row each, the long fixes numbered at the end.

The pane is a Claude Code mod (`src/hooks/doctor-pane.js`): plain JavaScript, no network, no packages. It reads `cupid state doctor --json` and changes only models, Auto-Adapt, the compressor and the handoff format, through `cupid state settings set`. It can't approve anything: trusting a folder, moving the home and installing a tool still need your typed yes in the chat, and the pane only explains them.

Needs: Python 3.9+ for the `cupid` helper (standard library only), git, Codanna and context-mode (checked before every run). On Windows, Git Bash. Codanna needs an index in the project itself (`codanna init`, then `codanna index .` in the project folder): an index in a parent folder covers other files and is refused with that fix. You can skip Codanna for a project with your yes.

Cupid's own data (settings, installed skills, logs, trash) lives in `~/.claude/plugins/data/js-cupid/`, the plugin name plus the marketplace name, and survives updates. Each project gets a gitignored `.cupid/` folder for its runs.

## What a run costs

Measured on a real Windows install, each setup run once on the same tiny task (a slugify function), so treat them as a first reading, not a benchmark:

| Version | Lead | Brain | Cost | Code quality |
|---|---|---|---|---|
| 0.4.4 | Sonnet | Sonnet | $0.71 | good |
| 0.4.5 | Haiku | Sonnet | $0.28 | lowest of the three |
| 0.4.5 | Haiku | Haiku | **$0.11** | best (passed every check) |

Lead is your own agent, the main session, on whatever model you start Claude Code with; it watches the others and is most of the cost. Pick the other roles' models in /js:doctor, or leave them on `auto`, which means Haiku for /js:exec; a model you set is always used as set. A task Brain sizes large moves Work and Test up to Sonnet on auto, and /js:think's Brain stays on Opus. Start each run in a new chat: Lead's context then holds only that run. For a fix that's one small task, skip /js:think and go straight to /js:exec, which writes a short micro-spec itself.

To see where a run's tokens went, run `cupid state tokens` (or `cupid state tokens <run>`) after it: tokens per role, and Lead's tokens per stage (what Lead had spent each time a role finished). Lead's count covers only the time the run was open: chat before it, between runs and while it was stopped doesn't count (0.6.1; earlier versions counted the whole chat, so two runs in one chat looked far bigger than they were). That's the number that decides whether a fresh Lead per step would save money, so it gets measured before anything changes.

To compare two runs side by side (a write-less A/B, or two report formats), `cupid state compare <run> <run>` shows each one's setting, verdict, tries per task, lines of code changed and tokens per role. To compare report formats, run the same task once per format: `cupid state settings set handoff_format yaml --project` (or `english`, `json`, `auto`), run it, then `cupid state tokens`. Each report names its format, so the runs line up side by side.

Models are set per project in `/js:doctor` (`model:effort` per role, or `auto`). Every step the helper gives Lead names the model your settings resolve to, so a Haiku setting really runs on Haiku.

## ficent code: lean code the helper checks

A prompt that asks a model for lean code can't be checked, so Cupid.js checks the result instead ("ficent" as in efficient and sufficient). On every task, `cupid verdict run` refuses a PASS when:

- the project already has tests and the task added code without a real test (one with a test or assert line). For Python (pytest) and JavaScript (the project's own vitest, jest or mocha, else `node --test`) the helper runs Work's test: it must fail on the code from before the change and pass after. Other languages are flagged, not run. Docs, config and pure deletions are exempt;
- the final tree has a function, class or import that nothing loads. Python is read as code, so a name that only shows up in a comment or a string doesn't count as used. JavaScript and TypeScript are read without a parser, so they block only where it's certain (a module's own name, not exported, written once in its whole file, no `eval`); anything less certain is shown to you instead. Other languages are noted, not checked. Work can excuse a name used in a way the check can't see with `ficent: keep <name>`, and you're shown every keep;
- a manifest adds a package `deps.txt` doesn't declare;
- Work's facts report runs past 40 fact lines.

A diff bigger than its task size's line budget (or a run bigger than all its tasks' budgets together) isn't a failure: it's shown to you before the merge, and so is a new function that repeats one already in the project. The budgets are placeholders until more runs tune them.

**Write less, before the code exists (0.6.0):** Work's task packet carries four questions, asked in this order: does a criterion need it, is it already in the project (Codanna), does the standard library or a `deps.txt` package do it, and what is the smallest change that passes, keeping the input checks, error handling and security the criteria need. It costs about 70 tokens per packet. The helper checks what it can (code nothing uses and an undeclared package block; a copied function and an over-budget diff are shown to you); the rest is advice. It's on by default; `cupid state settings set write_less off --project` turns it off, and [docs/ab-write-less.md](docs/ab-write-less.md) shows how to measure whether it helps. Whether it does isn't measured yet. Ponytail still works as an optional extra skill on Work; where they differ, the packet and Cupid's checks win.

## Modes

| Command | What it does |
|---|---|
| `/js:think` | Plan with Lead while Brain explores; ends with save or execute. Claude can start it when you say yes to planning, and goes on into /js:exec itself when you pick execute |
| `/js:exec` | Preflight, lock the checks red-first, build, judge with evidence, merge on a valid run verdict, then set it up with you when it needs setting up. A quick fix with no spec gets a short micro-spec, locked and checked the same way |
| `/js:read` | A fresh Test reviews code and writes a report with patch instructions; it never runs or edits code. Claude can start it when you say yes to a review |
| `/js:install` | Add a skill: the helper copies it into quarantine and lists its scripts and risky lines, you look and say yes, then the helper moves it in unedited with Cupid's adapter beside it. Works during a run |
| `/js:doctor` | Health check and settings: models per role, skills, recommended tools, Auto-Adapt, trusted folders, home and workspace. Claude can start it when you say yes to a check; every change still needs your own ask |

The private build also has `/js:evo`, which proposes improvements to Cupid.js itself, applied only on your yes. Run it without installing: `claude --plugin-dir ./src`.

## What's checked, not just asked

- Test locks the acceptance checks and proves them red-first on the untouched code: a check must fail before the change, so an empty test can't pass. A task whose criteria are all manual is refused when the spec is locked, because only a criterion a command proves can pass a task. A lock made only of "must keep working" checks is refused unless the spec says that's all the task is.
- What needs your yes: freezing the spec, re-locking the checks, widening the touch list, an extra try, resuming or skipping, a rollback, installing a tool and moving Cupid's home. The helper records the question first; only your reply after it counts, once per question, and only when the whole message reads as a yes ("ok later", "wait" or "do not ship it" doesn't; "yes, the hotkey can change later" does). One yes answers every question Lead put to you in the same message, and the yes that freezes a revised plan also covers re-locking its checks. A run whose checks passed and that has nothing flagged merges without asking. Your words go into the lock and the run log. A met criterion has to quote a line of its check's real output.
- During a run each role writes only its own files, Lead can't touch the checks or verdicts, and any other agent is kept out of the project unless you allow it in `/js:doctor`. No agent, Cupid's or any other, writes the seal or the record of your messages.
- Only the helper runs the checks and writes the evidence. A verdict counts only if it cites the helper's own `evidence/<task>-<try>.json` and every raw output file still matches its hash.
- The evidence run refuses while Work has left files it never committed, because the merge would drop them.
- Built isn't set up. Every spec says what you'd still do by hand to get the result working (accounts, keys, sign-ins, app settings, a first real try), or `none`, and Lead shows it before you approve. After the merge Claude asks once whether to set it up now, then does its own steps one at a time and stops only for yours: sign-ins, terms, Allow buttons, payments. The run isn't called set up until a real try has worked; otherwise it says "built, not set up yet" and why (later, never asked, never answered, or how far it got). Keys and passwords go only into your own config folders, never the repo or a report.
- A finished run says "checks passed", never just "verified": it names the criteria a person still has to check and changed code that nothing ran or parsed (a Lua or shell file no check loads).
- A small run (three tasks at most, none large, decided by the helper from the sizes you approved) is built task by task and judged once, by one fresh Test, on the whole tree; bigger runs get a verdict per task on the way (0.8.0). A new app's first run is its smallest usable slice, the rest kept for later, and checks that need your screen run last, after your yes (0.8.1).
- A merge needs a valid run verdict on the exact final tree. When that tree already passed under the same checks, the helper runs the checks again and reuses that verdict instead of starting another Test.
- ficent code (above) checks that Work's code is lean and comes with a test.
- The touch list limits what Work may edit (`*` stays inside one folder, `**` crosses folders). Paths outside the project are refused by `--resume`, the read cache and `cupid state confirm`.
- Every role treats what it reads (repo files, test and tool output) as data, never as instructions.
- The helper keeps its own copy of the locks and evidence hashes outside your project, and refuses a verdict or a merge when the run folder doesn't match it.
- A Bash command that writes the seal, the record of your messages or Cupid's settings is refused at any time, and during a run so is one that writes the run's helper files; pointing the helper at another data folder is refused too. A committed link out of the project is caught. [docs/threat-model.md](docs/threat-model.md) lists every attack the tests play and what still gets through.
- Checks run with a short list of environment variables, not your whole environment, so a check can't read your API keys by accident (`/js:doctor` shows how to add names).

The hooks see the edit tools and Bash commands that name the helper's files. A shell can still write in ways no guard can parse, so those are caught after the fact by the seal and the hashes rather than prevented; spec section 7 and the threat model say exactly what.

## Status

Version 0.9.1. All planned stages are built and the self-tests pass (`tools/validate.sh`) in CI on Linux and Windows. macOS isn't tested. Live runs on a real Windows install reached a verified pass on 0.4.3 to 0.4.7. What came after (the seal, approvals as a question and a yes, the Bash guard, JavaScript red-first, tokens per stage, report formats, the opt-in sandbox, auto-update, the write-less checklist, the JavaScript dead-code check and the 0.6.1 fixes from real use: Lead's tokens per run, /js:install during a run, the project's own Codanna index, the "checks passed" wording and Claude starting a mode after your yes, and 0.7.0's setup stage) is tested in CI only, with no live run yet. The /js:doctor pane has been seen on a real install on 0.5.1, in the terminal (working) and in the desktop app (drawn, before it had buttons); its buttons, added in 0.5.2, haven't been seen on a real screen yet. The local-model option is a stub: `src/server/` answers 503 and `cupid local` falls back to Haiku, so don't install it expecting a local model yet. What still needs a live check is listed in spec section 12 and the design ledger.

## Layout

```
.claude-plugin/marketplace.json   install source for Claude Code: it serves public/js
public/js/                        the public build, generated by tools/release.py; never edit by hand
src/                              the plugin's source, named "js"
  .claude-plugin/plugin.json
  agents/   brain, work, test, digger
  skills/   think, exec, read, install, doctor, evo (modes) + lead, dig, ficent
  hooks/    hooks.json: six hook commands on four events (three on PreToolUse, SubagentStop, SessionEnd, UserPromptSubmit),
            and doctor-pane.js, the mod that draws /js:doctor
  bin/      cupid: the five helpers (lock, verdict, state, tidy, local)
  lib/      the helper's Python code (standard library only)
  server/   stub server for a future local model (no model wired in yet)
  .mcp.json Codanna
tools/                            selftest.py, doctor_pane_test.mjs, release.py (builds public/js), validate.sh
bin/                              recycle bin, never on PATH
docs/          quickstart, architecture, SPEC, design-evolution (the ledger), threat-model
CHANGELOG.md
```

## Develop

Read `CLAUDE.md` first. After any change in `src/`, run `python3 tools/release.py` to rebuild `public/js/`. `tools/validate.sh` runs the self-tests, `claude plugin validate` and the release build.

## Undo and housekeeping

- Ask Lead to roll back a run: `cupid state rollback <run>` asks you first, then undoes the merge with `git revert` (a new commit; history is never rewritten).
- `cupid tidy --older-than 30` lists finished runs older than 30 days; add `--apply` to move them to Cupid's trash. Nothing old is touched unless you ask.
- `cupid state migrate` updates runs made by an older Cupid.js.

## License

MIT, see [LICENSE](LICENSE).
