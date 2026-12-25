# Measuring write less (an A/B)

Cupid.js 0.6.0 puts a four-question checklist in Work's task packet (`write_less`, on by default). The guess is that it helps the smallest models most, since they'd write less to begin with. That's a guess until it's measured. This page is how.

## What it costs

About 70 tokens per packet (the line is 286 characters; characters / 4 is the rough count). A packet goes out once per try, and Lead both reads it from `cupid state next` and writes it to Work, so a run with three tries pays it about six times. The exact cost shows up in `cupid state tokens`. Since 0.6.1 Lead's count covers only the time each run was open, so both arms can run in one chat; a new chat per arm is still cleaner, because Lead's context then starts empty for each.

## The comparison

Run the same task twice on the same project, from the same commit, with the same models. Only the setting changes.

1. Pick a small task with a clear criterion, ideally one where there's an easy way to write too much (a helper that already exists in the project, a standard-library function that does the job).
2. Arm A, checklist on (the default):
   ```
   cupid state settings set write_less on --project
   ```
   Run `/js:exec` with the task. Let it finish or stop. Don't merge yet if you want arm B to start from the same commit; otherwise roll back after (`cupid state rollback`).
3. Arm B, checklist off:
   ```
   cupid state settings set write_less off --project
   ```
   Run `/js:exec` with the exact same words and the same frozen spec if you kept it.
4. Put them side by side:
   ```
   cupid state compare <run A> <run B>
   ```
   Each run shows the setting it started with (fixed in `run.json` at the start), the run verdict, tries per task, code lines added and removed on its branch, and tokens per role.
5. Turn the setting back to what you want to keep.

## Reading it

- A better arm passes in no more tries, with fewer code lines, and the checklist's tokens are paid back by shorter work. Fewer lines that fail the checks don't count as better.
- One pair of runs is a first reading, not a result: the same task can go differently twice. Run each arm two or three times before deciding, and compare the spread, not one number.
- If the checklist doesn't pay its way on the smallest models, turn the default off in the next release and say so in the design ledger.
