# FutEq Sentinel

[![tests](https://github.com/Negotiator-10/futeq-sentinel/actions/workflows/tests.yml/badge.svg)](https://github.com/Negotiator-10/futeq-sentinel/actions/workflows/tests.yml)

<!-- Authorship. Rewritten on 7 Dec 2026 in my own voice: drafted with Claude in chat from my
     direction, edited by me, and every fact checked against the record by Claude Code. Nothing
     in this file may quote a single stock's figure: decisions and aggregate results only (R5,
     and my rule in my working plan's Week 6, kept in my private repository). -->

I built this to answer one question: can I rebuild NSE's F&O ban list myself, from the files NSE
publishes every evening, and get it exactly right?

Here's the rule. Futures-equivalent open interest (FutEq OI) counts every open futures and
options position on a stock in shares, with each option weighted by its delta: how much its
price moves when the stock's price moves. A stock goes into the F&O ban when its futures-equivalent open interest crosses
95% of its market-wide position limit (MWPL). It comes out only when it falls to 80% or below.
Between 80 and 95, the number alone doesn't decide. Yesterday does. Two stocks at 90% on the
same evening can be in opposite states, and that one detail shaped this whole project.

**Why it matters:** a desk making markets in stock options has to know every evening which
stocks are banned, and how close its positions are to SEBI's entity limits. By NSE Clearing's
circulars (NCL/CMPT/70271 and 70085), breaches are penalised per stock, per day.

Every evening it:

- works out tomorrow's ban list and scores itself against NSE's;
- checks positions against SEBI's entity limits, and says whether a breach was active or
  passive (all five categories in unit tests; three on a synthetic book);
- flags NSE files that look broken or unusual;
- keeps a log of my daily check of SEBI, NSE and NSE Clearing circulars, and warns me when one
  goes stale;
- refuses, with a reason, instead of guessing when something's missing;
- writes a report and sends me a Telegram alert.

Since 11 November I've run it on every session, some a few days late, and its ban forecast has
matched NSE's list every time.

## Does it work?

I tested it on a full year of real data, 1 Oct 2025 to 9 Nov 2026. It reads NSE's own
published FutEq OI and MWPL, so this tests the ban rule, not my own FutEq calculation.

| 1 Oct 2025 to 9 Nov 2026 | Result | How to reproduce it |
|---|---|---|
| Sessions | 273, two of them Muhurat sessions; 272 forecasts scored | |
| Ban changes I got right | **90 of 90**: 45 entries, 45 releases | both commands below |
| Scrip-days agreeing, every scrip in every `combineoi` | 56,997 of 56,997 | `python scripts/score_bans.py` |
| Scrip-days agreeing, as the pipeline stores them | 56,972 of 56,972 | `sentinel replay`, then `python scripts/score_store.py` |
| What a model that always says "never banned" scores | 99.25% of scrip-days | |
| Scrip-days inside the 80-95% band | 1,130: 342 stayed in, 788 stayed out, all correct | |
| NSE's `Limit for Next Day` against `0.95 × MWPL − FutEq OI` | 56,786 of 56,787 rows; the one exception is TRENT | |

**Don't read the 56,997.** A model that always says "never banned" already gets 99.25%. The real
test is the 90 changes, and the 1,130 scrip-days that closed between 80% and 95%: 342 of them
stayed in the ban and 788 stayed out. A single line at 95% gets the 342 wrong. A single line at
80% gets the 788 wrong. Only the two-line rule, with yesterday's state, gets all of them right.

**Why two scrip-day counts?** 25 times in the year, a scrip left F&O overnight. The score script
pairs it with the next day's ban list, where it's absent and so not banned, and counts that as
agreement. The store has no next-day row to pair it with, so it scores 25 fewer. Neither is
wrong; they answer slightly different questions, and each command reproduces its own.

**The headroom check.** NSE publishes how much room each stock has before the 95% line. My
hypothesis is that NSE truncates the formula's result, so my exact figure minus NSE's must fall
in `[0, 1)`. That holds on 56,786 of 56,787 rows. I made the test signed on purpose: NSE showing
more headroom than the formula allows would be the risky direction. The one exception is a TRENT
row, where NSE showed slightly less, the safe direction. I kept it as a failure instead of
widening the test to make it pass.

**It caught my own bug too.** On one of the five rows where the exact headroom was a whole
number, float arithmetic put my figure just below NSE's. I now keep FutEq OI as NSE's exact
published decimal. And the quarterly MWPL resets, which I saw on the first trading day of each
quarter, are recorded in `config/rules.yaml` as an observation, not a rule.

**And the whole year reproduces.** Two replays in separate processes give the same 122,118
stored rows and the same 560 report files across 280 sessions, 1 Oct 2025 to 19 Nov 2026. A
change I plant on purpose gets caught and located.

## What it can't do

- It doesn't beat NSE. NSE publishes its own decision the same evening; this reproduces it and
  makes it checkable.
- It reads NSE's FutEq OI and MWPL as inputs. My own FutEq OI is only checked as a range: on
  five days in the record (four in the year's replay, plus 20 Nov), and in every live run since
  25 Nov except expiry days, which it refuses. And I don't compute MWPL yet.
- Nothing is intraday. Every check is end of day.
- There's no real book. The position checks and penalties run on a synthetic one I designed, on
  real market days.
- I cut the index-derivative rules from this version.
- Neither boundary, exactly 95% or exactly 80%, ever came up in real data, so those edges are
  tested only on made-up cases.
- I only have NSE's `Contract_Delta` file for the days I downloaded it, since 30 Sep 2026.
- I download NSE's files by hand, because NSE's terms don't allow automated downloads.
- The penalty figures are verified against NSE Clearing's circulars (NCL/CMPT/70271 and 70085).
  How two breached limits of one entity combine is still my assumption, and the report still
  marks every penalty figure ASSUMED until I change it.
- Row 6 rolls the base to yesterday's holdings. NSE's rule (70085 para 2.2.6) keeps the Day 1
  base and only lowers it on reducing trades, so row 6 stops counting a violation after its first
  day. Fix is next.
- Whether a passive breach of an entity limit gets penalised is still an open question.
- I can't see NSE's member-only files, like the violation reports (`F_MWPLVIOL01` and `02`).

## How I built it

I read every SEBI and NSE paragraph the engine's rules cite, decided how each rule the engine
runs should be read, and made the design decisions. I wrote the core rules myself: the ban rule, the
ban-period check and the entity-limit check. I built the rest with Claude, an AI assistant. Some
functions were drafted with Claude in chat, then reviewed and committed by me, and a few I
reworked. Claude Code wrote most of the plumbing and the tests. Most `DECISIONS.md` entries, from
#011 on, open with a note saying who did what, and every commit in my private history marks
Claude as co-author.

## Try it yourself

You need Python 3.12. NSE's files are never in this repository: download them by hand into
`data/`, as `docs/READING.md` lists them with their sha256, or run only the synthetic tests.

```
pip install -e ".[dev]"
pytest                                                    # the suite; real-data tests skip without data/
python scripts/score_bans.py                              # 56,997 of 56,997, and 90 of 90
sentinel replay --from 2025-10-01 --to 2026-11-09         # every session through the pipeline
python -I scripts/score_store.py data/replay/2025-10-01_2026-11-09   # 56,972 of 56,972, and 90 of 90
python -I scripts/check_reproducible.py --from 2025-10-01 --to 2026-11-19
```

What each command does, and the reproducibility run's result (20 Nov 2026: two replays in two
processes, 280 of 280 sessions, 122,118 stored rows and 560 report files the same), are in
[`docs/reproduce.md`](docs/reproduce.md).

**No NSE files? It still runs.** CI runs the same code on synthetic files in NSE's layouts:
`tests/test_synthetic_window.py` (the ban rule, with made-up scrips placed exactly on each
boundary and inside the band), and `tests/test_replay.py` and `tests/test_reproduce.py` (two
replays of the synthetic window in two processes, compared, with planted controls). The
real-data tests build their fixtures from `data/` with `scripts/build_nse_fixtures.py`, check
each against `tests/fixtures/nse_built.sha256`, and skip when the files aren't there.

This public repository is a single clean snapshot; my full development history is private.
Commit hashes quoted in these files refer to that private history. My working notes stay there
too: the plan, the task list, the daily progress log, `LEARNING.md`, and my study notes and hand
calculations. `DECISIONS.md`, `SPEC.md`, `docs/READING.md` and `docs/doubts.md` name some of them.

## How it works

```mermaid
flowchart LR
    subgraph nse["NSE's files, downloaded by hand into data/"]
        oi["combineoi<br/>FutEq OI, MWPL"]
        ban["fo_secban<br/>the ban list"]
        fo["F&O bhavcopy and<br/>Contract_Delta"]
        cm["CM bhavcopy"]
    end
    cfg["config/<br/>rules, calendar,<br/>monitors, expiries"]
    book["data/book/<br/>synthetic prop book"]
    circ["docs/circulars/<br/>circular check log"]

    parse["parsers.py<br/>data contracts"]
    run["runner.py<br/>one session,<br/>one transaction"]
    store[("store.py<br/>SQLite: results,<br/>stage markers, run log")]
    rep["report.py<br/>Markdown and HTML"]
    alert["alerts.py<br/>Telegram"]
    replay["replay.py<br/>every session in a range,<br/>into a fresh store"]

    oi --> parse
    ban --> parse
    fo --> parse
    cm --> parse
    parse --> run
    cfg --> run
    book --> run
    circ --> run
    run --> store
    store --> rep
    store --> alert
    replay -. "runs" .-> run
```

The prop book is only a test harness: made-up positions that exist to check the compliance logic
against the rules. It isn't a trading or simulation system and holds nobody's real positions.
Nothing here is investment advice, and no orders are sent anywhere.

Each evening I run one command for the day. It works out the whole day in memory, stage by
stage, then saves it all at once:

| Stage | What it does |
|---|---|
| Official state | the day's published ban list, matched to ISINs through that day's `combineoi` |
| Forecast | tomorrow's ban list, from today's utilisation and today's official state (enter above 95%, strictly; leave at 80% or below) |
| Score | yesterday's forecast against today's official state |
| Reconciliation | NSE's `Limit for Next Day` against `0.95 × MWPL − FutEq OI`, every row |
| Data-quality monitors | row counts, FutEq OI jumps, MWPL moving off a reset day, stocks joining or leaving; a clearly broken file stops the run |
| FutEq OI from public data | open interest × NSE's delta per contract, summed per stock, checked as a range against NSE's figure |
| Ban-period check (row 6) | trading in a banned stock must reduce FutEq OI (SEBI 2025/79) |
| Entity limits (row 7) | each holder's gross FutEq per stock against its limit, 10%, 20% or 30% of MWPL, with each breach marked active, passive or unknown |
| Penalties | row 7's breaches priced by NCL/CMPT/70271 Section B; the report still marks every figure ASSUMED |

Every stage that can refuse leaves a marker saying what happened: checked, flat or refused
(`DECISIONS.md` #023). So a flat book, a refusal and a stage that never ran are three different
records, and none of them can look like "0 breaches". If anything crashes halfway, nothing of
that day is saved. Separately, a run log records every run: the checksum of every input file,
the commit and whether the working tree was clean, the rules and calendar checksums, and which rules it
used on an assumption.

**It refuses rather than guesses.** The whole run stops on a holiday, a date it doesn't know, an
unverified special session, a missing `combineoi` file, a banned symbol it can't match, or a
file the monitors judge broken. A missing ban list stops only what depends on it, and the rest
of the day still runs. Every refusal is saved with its reason.

## Running a day

```
python -m sentinel.runner 2026-11-04    # exit 0 COMPLETED, 2 REFUSED, 1 FAILED
python -m sentinel.report 2026-11-04    # writes reports/2026-11-04.md and .html from the store
python -m sentinel.alerts 2026-11-04    # resends the day's alert if it wasn't sent
```

The run ends by sending me one plain-text Telegram message, even when there's nothing to alert.
It never sends the same results twice, and a failed send never changes the run's outcome
(`DECISIONS.md` #033). The token and chat id live only in `.env`.

The report is built only from what the run saved, in a fixed order: refusals, anywhere the
engine disagrees with NSE's own flag, the ban-period check, the entity limits with each limit,
excess and cause, tomorrow's ban list, the 80-95% watchlist, the checks that passed, FutEq OI
from public data, the data-quality monitors, and an audit footer. A refused section says
"Refused" and why. A section with no marker says "Not run". One whose rows disagree with its
marker says "Inconsistent", without picking a side. A run from uncommitted code is marked "not
reproducible".

The HTML version is one self-contained page (`DECISIONS.md` #034): no scripts, no outside fonts
or images, black and white, and it prints cleanly to PDF from the browser. At the top there's a
one-screen summary and a contents list, each giving a state word (shown, nothing found, nothing
held, refused, not run, inconsistent), never a bare count. Every missing result is boxed, a
stale circular check is boxed at the top, and every penalty figure is marked ASSUMED.

Two sample reports are in `docs/sample_reports/`, each as Markdown and HTML: an ordinary day,
and a day whose ban list is missing. Both come from made-up data
(`scripts/render_sample_reports.py`), never from a real day, because a real report quotes NSE's
own figures.

## What's in the code

| | |
|---|---|
| `parsers.py` | reads NSE's files and checks their layout; computes nothing |
| `rules.py` | loads every threshold with its source, and refuses the ones the circulars leave unverified |
| `calendar.py` | which dates NSE traded on, with `UNKNOWN` as a state rather than a guess |
| `engine.py` | utilisation, headroom, ban state, reconciliation, and the ban-period and entity-limit checks |
| `futeq.py`, `futeq_join.py`, `futeq_result.py` | my own FutEq OI from contract open interest and deltas, checked as a range |
| `delta*.py` | `nse_delta()` and `desk_delta()`, measured against NSE's `Contract_Delta`, and what explains the gap |
| `monitors.py`, `monitor_*.py` | the data-quality monitors, their inputs and their thresholds |
| `book.py`, `entities.py` | the synthetic prop book, keyed on `(tm, ucc)`, and who holds which account |
| `penalty.py` | the entity-limit breaches priced, and the ban-period base valued |
| `circulars.py` | the log of my daily circular check, and circulars kept under review against the rules they affect |
| `store.py`, `ingest.py` | the store: results keyed on ISIN and date, stage markers, the run log |
| `runner.py`, `runlock.py` | one day end to end, saved in one go, one run at a time |
| `report.py`, `report_doc.py` | the day's report, and its Markdown and HTML writers |
| `alerts.py` | the evening Telegram message |
| `replay.py`, `reproduce.py` | `sentinel replay`, and the comparison of two replays |

Everything is under `src/sentinel/`, and two rules run through all of it.

**No threshold is written in the code.** Every number, and which way each comparison goes, comes
from `config/rules.yaml`, where each entry carries its source (a circular and paragraph, NSE
Clearing's FAQ, or the NSE files I observed it in) and, where I read one, the date, or from `config/monitors.yaml` for my own thresholds. Each rule is verified, assumed or
unverified, and the loader refuses an unverified one rather than make up a plausible number. The
ban entry is `0.95` with `>`; the exit is `0.80` with `<=`; neither direction appears in any
Python file.

**The engine never reads its own answer back.** Ban status latches: a wrong flag doesn't fix
itself over time. So the store keeps my forecast and NSE's published state side by side, and
only NSE's is carried forward. The code enforces it: there's no way to fetch a forecast as
yesterday's state.

## Where my reasoning is written down

* `SPEC.md`: every rule with its circular, paragraph, function and tests; rows marked
  `UNVERIFIED` where no primary source confirmed them.
* `DECISIONS.md`: every design choice, with what, why, the evidence, the alternatives I turned
  down and the outcome. #011 is why ban state needs yesterday's answer, #019 the runner, #020
  the replay window, #035 the replay and the reproducibility check, and the #010 addendum why
  downloads stay manual.
* `docs/READING.md`: every source, every downloaded file with its sha256, and the file-format
  traps.
* `LEARNING.md`, in my private repository: what I got wrong and what it taught me, including my
  first score, which agreed with NSE on every scrip and was worthless, because it had read NSE's
  own answer.
