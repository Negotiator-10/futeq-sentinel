# Reproducing the results

<!-- Authorship. Rewritten on 7 Dec 2026 in my own voice: drafted by Claude from my direction,
     edited by me, and every fact checked against the record by Claude Code. Moved from the
     README's "Reproduce it" section on 4 Dec 2026 (DECISIONS.md #037, changing #035 item 2):
     the command block stays in the README; what each command does is here. The text before
     that was Claude's draft from #035, edited by me. No single stock's figure (#037 item 5). -->

The commands are in the README's "Try it yourself" section. Here's what each one does, and what
it checks.

**`score_bans.py`** reads NSE's files directly, with no store. For each session it takes that
day's published ban list as yesterday's state and that day's utilisation as the input, and
compares its forecast with the next session's published list. It never reads NSE's own next-day
flag, because that would be feeding it the answer. It exits 1 if any scrip-day disagrees. It
scores every file in `data/`, so the README's 9 Nov figures are its rows for answers up to
9 Nov 2026.

**`sentinel replay`** runs every session in the range through the same function the daily run
uses (`runner.run_day()`), in order, into a fresh store, and writes each day's report:

* the store, its lock and `reports/` go in `data/replay/<from>_<to>/`, or `--out DIR`; it won't
  use a folder that isn't empty, or any path that is, is inside or holds `data/store/`;
* `--to` defaults to the newest `combineoi` in `data/`;
* it never sends an alert, whatever `.env` holds: each day records "not configured";
* a refused or failed day doesn't stop it; each one is listed at the end, and the exit code is 1
  if any day failed, 2 if any was refused, 0 if every day completed and every report was
  written.

`python -m sentinel.replay` is the same command without the package installed. The whole year
takes about 17 to 21 minutes on my laptop.

**`score_store.py`** scores what the pipeline stored, read-only, from a replay folder or its
store file. A forecast for a session is scored when the store holds both it and that session's
official state. A transition is a scored stock-day whose official state differs from the session
before. `--to` leaves out later answers. It lists every disagreement and exits 1 if there's any.
On the year's replay it gives 56,972 of 56,972 and 90 of 90 (45 entries, 45 exits), the same
transitions as `score_bans.py`.

**`check_reproducible.py`** replays the range twice and compares the two:

* it won't run on a dirty working tree, because the results I quote in the README come only from
  committed code;
* the two replays run in two processes with different `PYTHONHASHSEED` values, so an output that
  depends on the order of a set would differ; it checks each seed took effect;
* what it compares: every stored table, sorted, without the run ids and times; the run log's
  code version, dirty flag and input, rules and calendar checksums included; and every report,
  Markdown and HTML, after each run's own run ids and times are swapped for placeholders by their
  exact stored values. It doesn't compare the SQLite file's bytes;
* before comparing, a planted control changes one stored value and one report line in a copy,
  and the comparison has to find exactly those two. That shows the check can fail.

I ran it on 20 Nov 2026 at `d1ad992` (a commit in the private history), clean, over 1 Oct 2025 to
19 Nov 2026: 280 of 280 sessions completed in each replay; the planted control found both
changes; 18 tables, 122,118 rows and 560 report files the same, with only run ids and times
different.
