# Cupid.js, slim

One plan, one yes, a running app that was really tried.

    claude --plugin-dir ./src        then: /js:build <what you want>

A small new app: your agent builds it, and someone who didn't build it tries it once. Anything bigger gets a plan, your one yes, and the team.
Early version, on its own branch. Its tests run on Windows and Linux.

| | |
|---|---|
| `src/skills/build` | Lead: understand, show the plan, hand over |
| `src/lib/light.py` | the short road for small apps |
| `src/lib/run.py` | the conductor: plan, lock, build, gate, merge, start |
| `src/lib/plan.py` | the plan's form, what's checked before you see it, how you see it |
| `src/lib/checks.py`, `drive.py`, `screen.py` | the locked checks and the only way they may start an app or press a key |
| `src/lib/roles.py`, `src/roles/` | starting Brain, Work and Test with `claude -p` |
| `src/lib/store.py`, `tools.py`, `cupid.py` | files, git, your words; Codanna and context-mode; the command and two hooks |

    python3 tests/replays.py -j 8    the saved faults, with scripted roles
    python3 tests/real_use.py        real windows and keys (needs a display, see the file)
    python3 tests/ask_lead.py        tools/ask_lead.py: a fixed total for Lead and the team, when a script sends the messages
