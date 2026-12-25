# Cupid.js

Plug Cupid.js into your agent, and it runs the whole team for you. A Claude Code plugin ("js" means just): you keep talking to the agent you trust, which steps into the Lead role; behind it a Brain plans, Work builds and Test proves the result with evidence tied to the exact code state. Every step is checked by a helper, so whatever model fills a role, it gets caught when it's wrong.

Modes: /js:think (plan), /js:exec (build and verify), /js:read (review with evidence), /js:install (add a skill through quarantine and an adapter), /js:doctor (health check and settings). Run /js:doctor once in a project first.

Needs Python 3.9+ for the cupid helper, git, and on Windows Git Bash. Codanna and context-mode are checked before every run.

Cost: one tiny task, run once per setup on a real install: $0.11 with every role on Haiku, $0.28 with Brain on Sonnet, $0.71 on 0.4.4 with Lead and Brain on Sonnet. Your own agent is Lead; pick the roles' models in /js:doctor or leave them on auto, and a model you set is always used.

ficent code: the helper checks that Work's code is lean and tested: a test that fails before the change when the project has tests, no name nothing references, no undeclared dependency, a short report, and a diff budget per task size that's flagged to you.

The local-model option is a stub for now: its jobs fall back to Haiku.

Details: https://github.com/luvhscupid/cupid.js

License: MIT (see LICENSE).
