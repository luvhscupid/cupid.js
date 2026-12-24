---
name: read
description: A fresh Cupid.js Test reads the code that's here and lists faults, each with its place and how to see it. Changes nothing. Use it when the user types /js:read, or says yes to your offer of a code review.
argument-hint: "[path or question]"
---

Run in the background: `cupid read $ARGUMENTS`. When it ends, check the two or three worst findings in the code yourself, tell the user those, say how many more there are, and offer to fix them with /js:build.
