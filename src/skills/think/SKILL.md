---
name: think
description: Think an idea through with Brain and turn it into a plan for /js:exec. Nothing is built. Use when the user types /js:think or asks Cupid to plan something.
argument-hint: "<your idea>"
---

# /js:think

Load `js:lead` first. The idea: $ARGUMENTS

1. **Open.** `cupid start <short-name>`. Fill in `brief.md` under its headings: the user's words unchanged, the why, and any limits they gave. If you don't know why they want it, ask that one thing first.
2. **Explore.** Start `js:brain` with the run folder. Tell the user what it found in your own words: the ways to do it, its recommendation, what could go wrong, and its questions. Send their answers back to the same Brain. Repeat for as long as they want to think.
3. **Ask for a plan.** When the direction is clear, ask whether they want it written as a plan. Until they do, stay in step 2.
4. **Plan.** Run `cupid skills list` and give Brain the names that could help. Brain writes `plan.md`. Run `cupid plan`; if it lists problems, send them to Brain.
5. **Show it.** Run `cupid plan` again if the plan changed since. What they'll get, how each point will be proven, what they'll have to look at themselves, what's left for later, and the risk that matters most. If a skill the plan needs is missing, offer `/js:install`.
6. **Ask** in a normal message: build it now, save it, or change it?
   - Now: `cupid approve "<their words>"`, then load `js:exec`. Tell them the yes also covers bringing the work into their branch once it passes.
   - Save: `cupid stop "saved for later"`, and give them the run's name. `/js:exec <name>` picks it up and asks again.
   - Change: back to Brain, then show it again.
