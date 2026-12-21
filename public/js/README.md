# Cupid.js

A Claude Code plugin ("js" means just) built so cheap models do the work properly. You talk to one Lead; behind it a Brain plans, Work builds and Test proves the result with evidence tied to the exact code state. Every step is checked by a helper, so a cheaper model can fill a role and still get caught when it's wrong.

Modes: /js:think (plan), /js:exec (build and verify), /js:read (review with evidence), /js:install (add a skill through quarantine and an adapter), /js:doctor (health check and settings). Run /js:doctor once in a project first.

Needs Python 3.9+ for the cupid helper, git, and on Windows Git Bash. Codanna and context-mode are checked before every run.

Cost: one small fix on a test project cost about $0.71 with Lead on Sonnet and about $0.44 with Lead on Haiku. Lead is the session's own model (`claude --model haiku` or `/model`) and most of the cost; set the other roles' models in /js:doctor.

The local-model option is a stub for now: its jobs fall back to Haiku.

Details: https://github.com/luvhscupid/cupid.js
