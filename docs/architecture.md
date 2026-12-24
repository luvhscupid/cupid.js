# How Cupid.js fits together

A one-page map. The rules and their reasons are in the [spec](SPEC.md); this page shows the parts and how a run moves through them.

## The idea in one line

Models do the thinking and the writing, and a small standard-library helper decides what counts. A role can be cheap and wrong; it gets caught because nothing it says is taken on its word.

## The parts

```
                 you
                  │  plain English
                  ▼
   ┌──────────── Lead (the main Claude Code session) ────────────┐
   │  asks `cupid state next` what to do, starts the roles,      │
   │  talks to you, never writes code, checks or verdicts        │
   └───┬──────────────┬───────────────┬──────────────┬───────────┘
       │              │               │              │
     Brain          Test            Work          digger
   spec, tasks   checks (red      code + its     small lookups
                 first), verdict  own tests      for any role
       │              │               │
       ▼              ▼               ▼
   ┌──────────────── the run folder: .cupid/runs/NNN/ ───────────┐
   │ brief  spec  tasks  accept/  work/  evidence/  verdict/  wt/ │
   └──────────────────────────────▲───────────────────────────────┘
                                  │ reads files, runs checks,
                                  │ writes locks and evidence
                       ┌──────────┴──────────┐        ┌─────────────────────┐
                       │ cupid (the helper)  │◄──────►│ data folder: seal,  │
                       │ lock verdict state  │        │ settings, prompts,  │
                       │ tidy local          │        │ logs, skills        │
                       └──────────▲──────────┘        └─────────────────────┘
                                  │
                 six hooks: block wrong edits early, count tokens,
                 keep the user's messages for approval checks
                 one mod: draws /js:doctor as a pane (shows, never approves)
```

- **Roles** are Claude Code subagents (`src/agents/`): Brain plans, Test locks the checks and judges, Work builds, digger looks things up. Lead is the main session, guided by the `lead` skill.
- **Modes** are skills the user types (`src/skills/`): `/js:think`, `/js:exec`, `/js:read`, `/js:install`, `/js:doctor`.
- **The helper** is `src/bin/cupid`, a bash launcher for `src/lib/cupid_cli.py`, the entry point (paths, run state, `cupid state`, the seal, approvals). Beside it: `cupid_verdict.py` (`cupid lock`, the ficent code checks, `cupid verdict`), `cupid_hooks.py` (the hook handlers), `cupid_doctor.py` (settings and health) and `cupid_cache.py` (the read cache and compressor). `cupid_codanna.py`, started by `server/codanna-mcp`, gives Claude Code Codanna's tools without a Codanna server, so any number of sessions can share one project. Standard library only, five commands: `lock`, `verdict`, `state`, `tidy`, `local`.
- **Hooks** (`src/hooks/hooks.json`): `main-edit`, `role-scope` and `folders` on PreToolUse (role-scope also sees Bash), `subagent-stop`, `session-end` and `user-prompt`.
- **The doctor pane** (`src/hooks/doctor-pane.js`): a Claude Code mod that draws `/js:doctor` as five tabs, driven by keys in the terminal and by buttons and lists in the desktop app. It reads the doctor's JSON and changes only plain settings (models, auto-adapt, compress, handoff format, write less); anything that needs your yes it only explains.

## Who decides what

| Question | Decided by | Not by |
|---|---|---|
| What the task is | your words in the brief, frozen into `spec.lock` with your quoted yes | a role's summary of them |
| What "done" means | the checks Test locked, proven to fail on the old code first | Work's own tests |
| Whether a check passed | the helper's evidence file and the raw output hashes | what any role reports |
| Whether a verdict counts | `cupid verdict check` against the evidence and the seal | the verdict's own words |
| Whether to merge | `cupid state merge`, on a valid run verdict for the exact final tree | Lead |

The hooks stop mistakes early, but no gate depends on them: if a hook doesn't fire, nothing false becomes verified, it's caught at the next helper check.

## A run, step by step

1. **Brief:** Lead writes your words in. Brain can't start on an empty brief.
2. **Spec:** Brain writes the spec and tasks. `cupid lock spec --approved "<your words>"` freezes it; the words must be your reply to the question the helper recorded, and read as a plain yes.
3. **Worktree:** the helper makes `wt/`, a git worktree, so your working copy is never touched.
4. **Red-first lock:** Test writes the checks; `cupid lock checks` runs them on the old code and refuses a lock that already passes, a keep check the spec didn't ask for, and a change check that only notices "something changed".
5. **Work:** one commit per try, with a facts report the helper compares with git.
6. **Evidence:** `cupid verdict run` runs the locked checks and Work's Python or JavaScript tests (both ways: they must fail on the old code), and writes `evidence/<task>-<try>.json` with hashes.
7. **Verdict:** Test writes a JSON verdict citing that evidence; `cupid verdict check` validates it. Three failed tries stop the task.
8. **Run verdict and merge:** a verdict on the final tree, then `cupid state merge`.

## Where state lives

- **In the project:** `.cupid/` (gitignored). `state.md` is Lead's ledger; each run has its own folder.
- **Outside the project:** Claude Code's data folder for the plugin. It holds the seal (hashes of the locks and evidence, so editing the run folder by hand is caught), the record of the user's messages and the questions the helper asked, settings, logs and installed skills. The seal, the record, the settings, the config and the skills registry are the helper's at all times: no role, not Lead and no other agent edits them, by an edit tool or by Bash. It survives plugin updates, so a run in progress carries on after one.

## Builds

`src/` is the private build. `tools/release.py` makes `public/js/`, which the marketplace serves. `tools/selftest.py` holds the self-tests; CI runs them on Linux and Windows (macOS isn't tested), with a linter and a coverage floor.
