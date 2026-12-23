---
name: evo
description: Private build only. Analyse Cupid.js run records and propose improvements to Cupid.js itself as diffs with evidence; nothing is applied until the user says GO. Use when the user types /js:evo.
disable-model-invocation: true
---

# /js:evo (private build)

Load the `js:lead` skill first and follow it.

A SessionEnd hook records every finished run without a model call, into Cupid's data folder `evo/runs/`. When an analysis is due (D6: after any FAIL, BLOCKED or user correction, plus every 5th clean run), the hook writes `evo/due.json`.

1. `cupid state paths` prints the data folder. Read `evo/due.json` and the run records it lists.
2. Find what worked, what didn't and what repeats. Judge every idea by tokens per passed task; a change that saves tokens but lowers the pass rate is rejected.
3. Write each proposal to `evo/proposals/<NNN>.md`: the problem, the evidence (run ids), the patch as a diff to Cupid.js, the risk, and whether it touches an invariant. Invariant changes are flagged **RED**.
4. Evo may never loosen a guardrail or lower the bar because something keeps failing. Find another allowed way.
5. Ask the user GO or NO per proposal. GO runs the patch through /js:exec on a branch of the Cupid.js repo. Nothing changes otherwise.
6. When the proposals are written, run `cupid state evo done <run ids you covered>` (no ids: every due run). It clears them from `evo/due.json`, so `cupid state next` stops saying an analysis is due. `cupid state evo due` lists what's due.
