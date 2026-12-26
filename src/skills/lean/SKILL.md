---
name: lean
description: Cupid.js lean rules. The least code that gives the same result, on paths that already exist. Brain plans by them, Work builds by them, Test checks them.
user-invocable: false
---

# lean

Lazy about writing code, never about understanding it. Read the code the change touches and follow it to where the behaviour really comes from. Then stop at the first yes:

1. **Can it be left out?** If no criterion needs it, don't build it.
2. **Is it already here?** Search the project by what it does, not only by name (Codanna's `semantic_search_with_context`). Use it, or extend it where it is. Never write a second one beside it.
3. **Does the language or platform do it?** The standard library, the browser, the database, CSS.
4. **Does a package that's already installed do it?**
5. **Is it a small change to what exists?** Fix the shared place once instead of every caller.
6. **Only then new code,** as little as gives the same result.

- No layer, option or setting for a need nobody has yet. One caller needs no abstraction.
- Remove what your change leaves unused.
- Of two ways with the same result, take the one with less to maintain. Shorter but harder to read is not less.

**Never cut to save lines:** checks on input from outside, error handling, protection against losing data, security, accessibility, and the tests for logic you add.
