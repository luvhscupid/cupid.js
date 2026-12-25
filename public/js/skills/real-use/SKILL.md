---
name: real-use
description: Cupid.js real-use recipes for Test's core check (0.9.0) - start the app the way the user will, send real input, see a visible result in time, stop it by process id. Read windows.md or linux.md only when the spec has a (core) criterion for a desktop app.
user-invocable: false
---

# real use: try the app the way the user will

The core check proves the one thing the app exists for by running it for real. Write it as your own script in accept/, locked with `"core": true` (and `"screen": true` for a desktop app).

1. **Start it with the spec's `start:` file**, the one the user will double-click, in a normal window. Never hidden or minimized: on Windows a hidden or minimized launcher can hide the app's first window or open it off-screen.
2. **Wait until it's ready**, not a fixed second: a hotkey can take 0.8 to 1.5 s to register, and a key pressed before that is lost. Wait for the app's own "running" sign (its notice, its log line, its window), up to 10 s.
3. **Send real input**: an injected key press or mouse click, or a real request. Never a message posted straight to the app's window: it skips what the user's key goes through.
4. **Require a visible result within 3 seconds** (or what `## Real use` says): the window exists, is visible, is in front and shows what the criterion says.
5. **Pick things by real keys** (arrows), read back what's selected before Enter, and open only something harmless (Calculator, Notepad, a text editor).
6. **Stop it by its process id**, always, also when the check fails. Print what you saw at each step: the run verdict quotes it.

Windows: `windows.md`. Linux: `linux.md`. A web app or a command-line tool needs neither: start it the same way and send a real request or real input on stdin. A web check starts its own server and stops it at the end, also when it fails, and waits until the port answers rather than a fixed sleep.
