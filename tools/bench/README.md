# Token bench

Runs whole Cupid.js runs through the real Claude Code with a scripted model on localhost, and prices every request. It answers one question: does a change make a finished run cheaper? No paid call, no sign-in, no real key.

```
python3 tools/bench/matrix.py <new folder> old=<plugin folder> new=public/js "off=public/js|compress off"
python3 tools/bench/bench.py run public/js <new folder> --tasks T1,T2 --fails T1:1 --size large --log 3000
python3 tools/bench/bench.py report --kinds --models lead=opus <folder>
```

`matrix.py` plays five runs (passes, fails once, fails twice, two large tasks, a huge log) under each build. To compare role files, point `old` and `new` at two plugin folders. Needs `claude`, `git` and `pytest`; made for Linux.

**Real:** Claude Code's prompts, tool lists, hooks, helper, git, checks and cache marks. A run counts only if it merges with a valid run verdict.
**Scripted:** what each role says and does (`policy.py`). It follows its instructions to the letter: reads the files it's told to read, runs the commands it's told to run. In a retry, Work stops the run with an error if a cut view lacks the lines the fix needs.
**Estimated:** tokens are characters / 2.5 (real usage was 1.9 to 2.6). No thinking is simulated, cache entries never expire, and nobody makes a needless call, so a real run costs more. Trust the differences, not the totals.

`--distrust` makes Work open the full output even after a cut view: the worst case for the view.

It can't show how well a model works with a text, only what the text costs. A change that could confuse a weak model still needs a real run.

Prices are in `bench.py` (Anthropic's list prices, read Dec 24, 2026). Lead's cache writes are priced as 1-hour ones, the roles' as 5-minute ones, as on a subscription.
