# FutEq Sentinel: technical note

<!-- Authorship. Rewritten on 7 Dec 2026 in my own voice: drafted by Claude from my direction,
     edited by me, and every fact checked against the record by Claude Code. Before that
     (#036 item 8): the abstract, the page-1 paragraph, section 2 and sections 6 to 8 were mine,
     drafted with AI assistance in chat and edited by me, with five passages taken word for word
     from Claude's rewordings; the structure, the results table, sections 3, 4 and 5 and the
     appendix were Claude's draft, edited by me. Every number is checked against the store, the
     replay or the entry that records it. No single stock's figure appears anywhere (#036
     item 7): decisions, dates, names and aggregates only. -->

Chintamani Deogaonkar, November 2026; rewritten in December 2026. The code and the record are in
this repository (`README.md`, `SPEC.md`, `DECISIONS.md`).

## 1. In short

I wanted to know if I could rebuild NSE's F&O ban list every evening from NSE's own public files,
and say why I agree or why I refuse to answer. The arithmetic is easy. It's futures-equivalent
open interest against a market-wide limit. The hard part is state. Between 80% and 95% of the
limit, the number alone doesn't decide. Only yesterday's state does. So the engine has to carry
state from day to day, seed it from NSE's published list, and refuse rather than guess when it's
missing.

A model that always says "never banned" scores 99.25% of scrip-days. So I tested where it
matters. Over 1 Oct 2025 to 9 Nov 2026, I got all 90 ban changes right (45 entries, 45 releases),
and all 1,130 scrip-days that closed inside the band. That tests the ban rule, not my arithmetic:
it ran on NSE's own FutEq OI and MWPL. My own FutEq OI can only be checked as a bound, a range it
has to fall inside, and it met that on 1,080 of 1,080 stock-days, on five days.

For a compliance reader: the engine runs 20 regulatory rules (section 4). Thirteen are verified
against the circular paragraph on disk, two observed in NSE's own files, three are my readings of
texts that don't say it outright, one is a value no primary source on disk states, and one is
unverified. Every threshold the code reads carries its source and status in config/rules.yaml,
and every report footer names the ones used on an assumption. Seven more rules are cut from this
version and one is out of scope. An unverified value is never used: the loader raises rather than
supply a number. A missing input stops only the part of the run that depends on it, and the run
records why. It never fills the gap with a guess, and a refusal can never read as "no breaches".
The penalty figures are verified against NSE Clearing's circulars (NCL/CMPT/70271 and 70085).
How two breached limits of one entity combine is still my assumption, and the report still marks
every penalty figure ASSUMED until I make the marks follow the rules' status.

| 1 Oct 2025 to 9 Nov 2026 | Result | Where it comes from |
|---|---|---|
| Sessions | 273, two of them Muhurat sessions; 272 forecasts scored | `score_bans.py` |
| Ban transitions forecast correctly | **90 of 90**: 45 entries, 45 releases | `score_bans.py`; `score_store.py` |
| Scrip-days agreeing, every scrip in every `combineoi` | 56,997 of 56,997 | `score_bans.py` |
| Scrip-days agreeing, as the pipeline stores them | 56,972 of 56,972 | `sentinel replay`, `score_store.py` |
| A model answering "never banned" | 99.25% of scrip-days | `docs/READING.md` |
| Scrip-days inside the 80-95% band | 1,130: 342 held, 788 stayed out, all correct | `docs/READING.md` |
| `Limit for Next Day` against `0.95 × MWPL − FutEq OI` | 56,786 of 56,787 rows; one exception, in the safe direction | `docs/READING.md` |
| My own FutEq OI, scored as a bound | 1,080 of 1,080 stock-days inside, on five days | the runner's FutEq stage |
| `nse_delta()` against NSE's end-of-day deltas | every NSE-listed option on two days, within 4.6e-8 | `scripts/delta_run.py` |
| Two replays of the year in two processes | 122,118 stored rows and 560 reports identical | `check_reproducible.py` |
| To 19 Nov 2026, from the replay's store | 58,498 of 58,498 scrip-days; 92 of 92 transitions | `score_store.py` |

The last line is a longer window from the same store. I've labelled it so it's never read against
the 9 Nov figures above it.

## 2. Here's the rule

The ban rule asks one question each evening: how much of a stock's market-wide position limit is
used up, and was the stock already in the ban?

**What gets measured.** Open interest is counted in futures-equivalent terms (FutEq OI), not in
contracts. For each client code, futures count at delta 1, calls at N(d1) and puts at N(d1) - 1
(NSE SURV70553 Annexure 2 paras 1.4-1.6, and SURV71090 Annexure 2 paras 2.4-2.6 for stocks,
verified). Delta is how much an option's price moves when the stock's price moves, so an option
counts as a fraction of a future. The client's positions on a stock are netted into one figure.
The stock's FutEq OI is the "gross addition" of those net figures across clients (SEBI 2025/79
para 5.1, which also gives the delta ranges, verified). I read "gross addition" as adding
absolute values, so a net-short client adds to the total instead of cancelling a net-long one.
Neither SEBI nor the FAQ says this outright, so it's inferred.

**The limit.** MWPL, the market-wide position limit, is the lower of 15% of free float and 65
times average daily delivery value, with a floor of 10% of free float, recomputed every quarter
on the last three months (2025/79 paras 5.2.3-5.2.4, verified).

**Going in and coming out.** At the end of each day the exchange checks whether FutEq OI exceeds
95% of MWPL (2025/79 para 5.2.6, verified). If it does, the stock is in the ban from the next day
(2025/79 para 5.3.1 and Master Circular Ch 5 cl 3.3.2.1.2.1, verified). It comes out only when
FutEq OI falls to 80% or below (Master Circular cl 3.3.2.1.2.3, verified). Entry is strict
("exceeds"). Exit is inclusive ("or below").

**The band in between.** Between 80% and 95%, the number alone doesn't decide. A stock stays in
whatever state it was in yesterday: one already in the ban stays in, one outside stays out. So
two stocks at the same utilisation on the same evening can be in opposite states, and the engine
has to carry each stock's state forward instead of reading it off one file. My reading of why the
gap exists is that it stops a stock flipping in and out on small moves. No source says so.

**During the ban.** Nobody may add exposure. Each entity's end-of-day FutEq OI is compared with
its base. The base is the position on the day the stock entered the ban (Day 1), and it only goes
down: trades that reduce FutEq OI lower it, but a passive change or a violation doesn't move it.
So a violation keeps being charged every day until it's cut back or the ban ends (NCL/CMPT/70085
Annexure 1 paras 2.2.2, 2.2.6, 2.2.7 and 2.5, verified). A reduction is allowed. A change of sign
isn't. A rise caused only by the price moving the delta isn't a breach (2025/79 para 5.3.2 and
Table 2, verified). Both positions are valued at the 2 PM delta of the day (70085 paras 2.2.3
and 2.2.4, verified).

**Entity limits.** Separately, each holder is capped at a share of MWPL: 10% for a client or NRI
and for FPI Cat II individuals, family offices and corporates; 20% for a trading member's own
book and other FPI Cat II; 30% for a trading member's own and client positions together, FPI
Cat I and mutual funds (2025/79 para 5.8.1, verified). How a holder's position is counted against
its limit is inferred (#016): contracts are netted on delta within each account, and the absolute
nets of its accounts are then added across the holder, so gross applies across accounts, not
across contracts. The FAQ's table puts all Cat II non-individuals at 20%. That contradicts SEBI,
and the engine follows SEBI.

**Penalties.** These are two rules. For the ban period, SEBI sets the shape, a percentage of the
increase in notional value recovered before the next day, and leaves the rate to the exchange
(Master Circular cl 3.3.2.1.2.2, verified). NSE Clearing sets it at 1% of the violation value,
at least Rs 5,000 and at most Rs 1 lakh, per entity per stock per day (NCL/CMPT/70085 Annexure 1
para 2.5, verified). The engine shows each account's base, per (tm, ucc), and puts no rupee
amount on it, for two reasons: it sees accounts, not entities, and it values positions at the
end-of-day delta, where 70085 values them at the 2 PM delta (#033 item 1). For entity-limit
breaches, the engine prices the excess at 1% of its value at the CM close, capped at Rs 1 lakh
with a Rs 5,000 minimum per entity per stock per day, charged to the clearing member
(NCL/CMPT/70271 Section B, verified). How two breached limits of one entity combine, one penalty
on the larger excess, is my assumption (#033 item 4).

**What that means for an engine built on public files.** The ban test runs on one public number
per stock, FutEq OI against MWPL, plus yesterday's state. So I can reproduce NSE's ban decision
from its own daily files and test it against what NSE publishes. That gives no lead time: NSE puts
out its own decision, and the next day's list, the same evening. The penalty side can't be
reproduced at all. It depends on each entity's positions, which only members see.

## 3. What it does every evening

### What it reads

Every evening I download four of NSE's public files by hand, because NSE's terms of use don't
allow automated collection (`DECISIONS.md` #010 addendum): `combineoi` (each stock's MWPL, open
interest, FutEq OI and NSE's own headroom for the next day), `fo_secban` (the ban list), the F&O
bhavcopy and `Contract_Delta` (open interest and NSE's delta for every contract). On a day with
a breach to price, I add the cash-market bhavcopy.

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

### One day, saved in one go

The runner takes one trading session D, works out the whole day in memory, and writes it to a
SQLite store in a single transaction. If it crashes, nothing of that day is left behind. A run log
outside that transaction records every run: the checksum of every input file, the commit and
whether the working tree was clean, the checksums of the rules and the calendar, and which rules
the run used on an assumption. The stages, in order:

1. **Data-quality monitors** on `combineoi`: row counts, jumps in FutEq OI, MWPL moving away from
   the quarterly resets, and changes to the F&O list. Only a clearly broken file stops the run.
   Everything else is an alert or a notice. The thresholds are in `config/monitors.yaml`, each
   taken from the year's data (#029).
2. **Official state:** D's published ban list, matched to ISINs through D's own `combineoi`.
3. **Forecast** of D+1's ban list, from D's utilisation and D's official state.
4. **Score:** D-1's forecast against D's official state.
5. **Reconciliation** of NSE's `Limit for Next Day` against `0.95 × MWPL − FutEq OI`, every row.
6. **FutEq OI from public data:** open interest times NSE's delta, per contract, summed per stock,
   and scored as a bound against NSE's figure (section 5.3).
7. **Row 6:** trading in a banned stock must reduce each account's FutEq position.
8. **Row 7:** each holder's FutEq position per stock against its entity limit, with the cause of
   any breach: active (the holdings added), passive (MWPL fell or the deltas moved), or unknown
   (no prior day).
9. **Penalties:** row 7's breaches priced, every figure marked assumed; row 6's base shown in
   shares and rupees of notional, never priced.

Every run ends with one Telegram message built from the store alone, "nothing to alert"
included. It's never sent twice for the same results, and it never changes the run's outcome.

### Ban state is carried, not computed

Section 2's band is why: inside it, only yesterday's state decides. So `is_in_ban()` takes three
arguments, FutEq OI, MWPL and whether the stock was banned yesterday, and the third picks which
line applies (`DECISIONS.md` #011).

```mermaid
stateDiagram-v2
    direction LR
    state "Not in ban" as Free
    state "In ban" as Ban
    [*] --> Free: seeded from NSE's published list
    [*] --> Ban: seeded from NSE's published list
    Free --> Ban: utilisation above 95% (strict)
    Free --> Free: 95% or below
    Ban --> Free: utilisation 80% or below (inclusive)
    Ban --> Ban: above 80%
```

Three things follow, and the code enforces each one:

* **Yesterday's state is NSE's published list, never my own forecast.** A wrongly seeded ban flag
  doesn't drift back to the truth. In a test run from two different seeds, the two disagreed on 19
  of 20 days. They agreed on the twentieth only because utilisation fell below the exit and
  overwrote both. So the store keeps the forecast and the published state side by side, and
  there's no way to fetch a forecast as yesterday's state.
* **State is keyed on ISIN, with the symbol kept alongside as a check.** Symbols get renamed and
  reused. ISINs aren't reused. The ban list carries symbols only, so it's matched through the
  same day's `combineoi`, and a banned symbol that can't be matched stops the whole run.
* **"Yesterday" is the previous trading session, from a calendar with four states**: trading,
  holiday, special session (Muhurat) and unknown. An unknown date is refused, not guessed, and a
  holiday is never inferred from a missing file (`DECISIONS.md` #013).

### Refuse, never guess

A missing or broken input stops only what depends on it, and every refusal is saved with its
reason. A missing `combineoi` stops the whole run. A missing ban list stops only the forecasts
inside the band, the score and row 6. Missing deltas or a missing book stop rows 6 and 7, and the
rest of the day runs. Each stage that can refuse writes a marker of where it got to (checked,
flat or refused). So "refused", "nothing held" and "never ran" are three different records, and
none of them can read as "0 breaches" (`DECISIONS.md` #023).

The same rule covers the thresholds. Every number and every comparison direction comes from
`config/rules.yaml`, where each entry is in one of three states: verified, with its circular,
paragraph and read date; assumed, which the loader allows but tags, and which every report footer
names; and unverified, which the loader refuses to use at all. The ban entry is `0.95` with
operator `>` and the exit `0.80` with `<=`. Neither direction is written in Python. FutEq OI is
kept as NSE's exact published decimal, and a float is refused (section 5.2).

### Report, replay, record

The evening report, Markdown and one self-contained HTML page, is built only from the store and
the run log. Every refusal, every section that never ran and every assumed penalty is marked as
such. `sentinel replay` runs any range of sessions through the same `run_day()`, into a fresh
store. And every design choice is in `DECISIONS.md`, with its evidence and the alternatives I
turned down.

## 4. Which rules, and how sure am I?

I re-read every row on **21 Nov 2026** in the document on disk. "First read" is when the record
first shows that reading. The documents' sha256 are in `docs/READING.md`, and all 16 matched on
21 Nov. Pages are each document's own printed numbers. The status words:

* **verified**: I read the paragraph in the primary source on disk;
* **observed**: it matches NSE's own published files but no circular states it, so it can change
  without notice, and I re-check it;
* **inferred**: my reading of texts that don't say it outright;
* **assumed**: a value I use that no primary source on disk states;
* **unverified**: no value; where the engine needs one, it refuses.

"2025/79" is SEBI/HO/MRD/TPD-1/P/CIR/2025/79 (29 May 2025). "MC" is the SEBI Master Circular for
Stock Exchanges and Clearing Corporations, SEBI/HO/MRD-PoD2/CIR/P/2024/00181 (30 Dec 2024),
Chapter 5. "FAQ" is NSE Clearing's FAQ on the new position limits, updated 13 Oct 2025. Its
disclaimer says it doesn't bind NSE Clearing, so anything resting on it alone is assumed.

### What the engine runs

| # | Rule | Source (page) | Status | First read | In the engine |
|---|---|---|---|---|---|
| 1 | FutEq OI is each client code's net delta-adjusted position across futures and options | 2025/79 5.1.1 (p2-3) | verified | 31 Oct | NSE's figure read from `combineoi`; my own scored as a bound |
| 2 | The stock's FutEq OI adds those nets as absolute values | 2025/79 5.1.2 and Table 1 (p3); FAQ 1 (p2) | inferred | 31 Oct | the bound's derivation (#026) |
| 3 | Ban entry: end-of-day FutEq OI **exceeds** 95% of MWPL; trade only to reduce from the next day | 2025/79 5.2.6, 5.3.1 (p4); MC 3.3.2.1.2.1 (p56) | verified | 31 Oct | `rules.yaml` `0.95`, `>` |
| 4 | Ban exit: FutEq OI comes down to **80% or below**; not restated in 2025/79, so the MC governs | MC 3.3.2.1.2.3 (p57); FAQ 9 (p5) drops "or below" | verified | 2 Nov | `rules.yaml` `0.80`, `<=` |
| 5 | In a ban, trading must reduce FutEq on an end-of-day basis; a change of sign is not a reduction; a passive increase is not a breach | 2025/79 5.3.2 (p4), Table 2 in 5.3.3 (p5) | verified | 31 Oct | row 6, per account `(tm, ucc)` |
| 6 | The base is the position on Day 1, the day the stock entered the ban; it is lowered only by trades that reduce FutEq OI (or leave it unchanged), never by a passive change or a violation, so a violation is charged every day until it is cut back; positions are valued at the 2 PM SPAN delta | NCL/CMPT/70085 Annexure 1 2.2.2-2.2.7 (p3-4) and 2.5 (p4); FAQ 8 (p4), FAQ 10 (p5-6) | verified | 19 Nov; 7 Dec | row 6 rolls the base to yesterday's holdings, so it stops counting a violation after its first day (fix next); it uses the end-of-day delta, not 2 PM |
| 7 | Entity limits as a share of MWPL: client/NRI 10%; TM proprietary 20%; TM proprietary plus clients, FPI Cat I, MF 30%; FPI Cat II other 20%; FPI Cat II individuals, family offices and corporates 10% | 2025/79 5.8.1.1-5.8.1.5 (p10); NCL/CMPT/70271 A.1-A.6 (p1-2) | verified | 2 Nov | row 7. FAQ 15 (p7) puts Cat II corporates at 20%: contradicted, not used; 70271 A.5 agrees with SEBI |
| 8 | A holder's position: net within each account, gross-added across its accounts | MC 3.3.2.2.1 (p58); MC 1.3.3.2.3 (p26) via 4.3.3.2 (p64); NCL/CMPT/70271 Section A's last line (p2): end-of-day positions "on a gross basis"; against it, 2025/79 Annexure 1 1.3.2.2.3 (p14) | inferred | 8 Nov | row 7 (#016); the overstating direction if wrong |
| 9 | FPIs and mutual funds are their own holders, not a broker's clients; MF schemes are accounts | MC 1.3.3.3.1 (p27) via 4.3.3.3 (p65); NCL/CMPT/70271 A.3, A.6 (p1-2) | inferred | 8 Nov | row 7's reference tables; each scheme's own 10% (70271 A.6) not checked yet |
| 10 | A breach caused only by a cut in MWPL is passive | MC 4.3.3.4 (p65), importing 1.3.5.1.2-1.3.5.1.3 (p28), written about falling market OI | unverified | 8 Nov | reported over the limit with cause passive; penalties totalled apart |
| 11 | Delta for index options: futures 1, calls N(d1), puts N(d1) − 1; repo rate; T-1 vol, the higher of underlying and futures; T in minutes / 525,600, to 15:40 on expiry day until 6 Dec 2026; from 7 Dec, 15:30 for expiring index contracts (SURV77779, intraday) | SURV70553 Annexure 2 1.1-1.8 (p5-6); SURV75524 (p1) | verified | 31 Oct; 13 Nov | `nse_delta()`, the control group |
| 12 | Delta for single stocks: the same formula with the underlying's T-1 vol; para 2.8's label says "Applicable" vol, its bracket "Underlying" | SURV71090 Annexure 2 2.1-2.9 (p3) | verified | 13 Nov | the wording; the clash is open |
| 13 | NSE's end-of-day `Contract_Delta` file uses day D's vol, `FOVOLT` column N for stocks and indices, and a 15:40 valuation on 30 Oct and 3 Nov 2026; to be re-observed after 7 Dec, when the market closes at 15:45 (FAOP77356) | #024 items 10 and 12, from NSE's files for 30 Oct and 3 Nov | observed | 16 Nov | `rules.yaml` observation keys |
| 14 | The expiry-day end for stock options is 15:40 (assumed; from 7 Dec stocks trade to 15:45, FAOP77356, and no stock SOP states T's end) | SURV75524 covers index derivatives only | assumed | 13 Nov | `expiry_day_end_time_stock`; consistent with the files given a shared 15:40 valuation |
| 15 | Ban-period penalty: a percentage of the increase, by notional value, recovered before the next day's trading; the exchange sets it | MC 3.3.2.1.2.2 (p56-57); 2025/79 5.3.4 (p5); NCL/CMPT/70085 Annexure 1 2.5 (p4), in force from 6 Dec 2025 (NCL/CMPT/71501) | verified | 2 Nov; 7 Dec | row 6's base shown, never priced |
| 16 | Penalty figures: 1% of the excess valued at the CM close, at most Rs 1 lakh, at least Rs 5,000, per entity per stock per day, charged to the clearing member | NCL/CMPT/70271 Section B (p2); NCL/CMPT/70085 Annexure 1 2.5 (p4); FAQ 11 (p6), FAQ 16 (p7) | verified | 19 Nov; 7 Dec | row 7 priced; the report still marks it ASSUMED; one penalty on the larger of two breached limits is my assumption (#033 item 4) |
| 17 | Effective 1 Oct 2025: MWPL definition, ban-period position creation, entity limits; FutEq OI already in force | 2025/79 para 6 (p11) | verified | 31 Oct | the replay starts on 1 Oct 2025 (#020) |
| 18 | MWPL: the lower of 15% of free float and 65 × ADDV, floor 10% of free float | 2025/79 5.2.3 (p4) | verified; cited, not computed | 31 Oct | NSE's published MWPL is read |
| 19 | MWPL is recalculated quarterly on rolling three-month ADDV; no months named | 2025/79 5.2.4 (p4) | verified; months observed | 31 Oct | resets seen on the first trading day of Jan, Apr, Jul and Oct |
| 20 | `Limit for Next Day` = `0.95 × MWPL − FutEq OI`, truncated | NSE's `combineoi` files, 1 Oct 2025 to 9 Nov 2026 | observed | 2 Nov | the reconciliation stage |

### Cut from this version, or out of scope

I re-read each on 21 Nov, and each is verified as a reading. None is implemented (#020).

| SPEC row | Rule | Source (page) |
|---|---|---|
| 8 | Index options at PAN level, end of day: net Rs 1,500 cr, gross Rs 10,000 cr each side | 2025/79 5.5.1, 5.5.1.1 (p6) |
| 9 | Index options intraday: net Rs 5,000 cr, gross Rs 10,000 cr each side, at least four random snapshots, one between 14:45 and 15:30 | 2025/122 4.1-4.4 (p2), 4.10, 6 (p3); SURV70553 Annexure 1 2.1, 2.2, 3.2, 3.3 (p2) |
| 10 | A 15-minute cure period, none at the closing snapshot | SURV70553 Annexure 1 3.9-3.13 (p3) |
| 13 | Index futures, by category: the higher of a share of futures OI or Rs 500 cr, gross notional | 2025/79 5.5.2.1-5.5.2.4 (p6) |
| 14 | Index positions against the previous day's market OI; a breach from falling OI is passive | 2025/79 5.5.2.5.1-5.5.2.5.3 (p7) |
| 16 | Extra index exposure against stock holdings and cash | 2025/79 5.5.3.1, 5.5.3.2 (p7) |
| 15 | Intraday single-stock MWPL utilisation, at least four times a session; the trigger level "certain limits" is unverified | 2025/79 5.4.1, 5.4.1.1 (p5); SURV71090 Annexure 1 1.1-1.4 (p2) |
| — | A joint SOP for the top entities' concentrated positions: surveillance, not a limit | 2025/79 5.8.1.6 (p10) |

## 5. Does it work?

### 5.1 The ban rule against NSE

For each session D, the forecast takes D's published ban list as yesterday's state and D's
utilisation as the input, and I score it against D+1's published list. It never reads NSE's own
`No Fresh Positions` flag in `combineoi`, which is NSE's answer for D+1. My first score did read
it, and it agreed with NSE on every scrip. It was worthless: the answer went in and came back out.

Over the 273 sessions from 1 Oct 2025 to 9 Nov 2026, I scored 272 forecasts. 56,997 of 56,997
scrip-days agree, and all 90 ban changes, 45 entries and 45 releases, were forecast correctly.
Don't read the scrip-day count. A model that always says "never banned" scores 99.25%. The test
is the 90 changes and the 1,130 scrip-days that closed inside the band, where 342 stayed in the
ban and 788 stayed out. A single line at 95% gets the 342 wrong, and a single line at 80% gets
the 788 wrong. Only the two-line rule, with yesterday's state, gets all of them.

The pipeline's own store gives 56,972 of 56,972 and the same 90 changes. The 25 fewer are scrips
that left F&O overnight, which the store leaves unscored instead of counting as agreed. I re-ran
both on 21 Nov 2026 at `68eb63d`: `score_store.py --to 2026-11-09` gives 56,972 and 90 of 90,
and `score_bans.py`'s answers up to 9 Nov give 56,997 and 90 of 90.

What this doesn't test: neither line was ever hit exactly on real data, so both edges are tested
only on files I made up. And it runs on NSE's own FutEq OI and MWPL, so it tests the ban rule,
not my FutEq calculation.

### 5.2 Headroom

NSE publishes each stock's headroom for the next day, `Limit for Next Day`: how much room is left
before the 95% line. If NSE truncates `0.95 × MWPL − FutEq OI`, the published figure must fall in
`[0, 1)` below the exact one. I made the test signed on purpose: NSE showing more headroom than
the formula allows would be the risky direction. 56,786 of 56,787 rows pass. The one exception is
a TRENT row on 3 Jun 2026, with less headroom than the formula gives. That's the safe direction,
and the file doesn't show why. I kept it as a known failure instead of widening the interval to
make it pass.

The same check caught a bug of mine. On one of the five rows in the year whose exact headroom
was a whole number, float arithmetic put my figure just below NSE's. FutEq OI is now parsed,
stored and computed as NSE's exact decimal, and a float is refused.

### 5.3 My own FutEq OI, as a bound

The public files give open interest per contract, not per client, and NSE nets within each
client code before adding across codes. So no public calculation can equal NSE's figure except
by chance. Instead I score it as a bound. Every contract has a long and a short holder, so the
total of the clients' absolute nets lies between 0 (everyone perfectly hedged) and twice the sum
of open interest times |delta| (no netting at all), widened by the open interest `combineoi`
carries beyond NSE's own bhavcopy and by NSE's 8-decimal rounding (#026).

On the five days with both the F&O bhavcopy and `Contract_Delta` on disk (30 Sep, 1 Oct, 30 Oct
and 3 Nov 2026 in the year's replay, and 20 Nov 2026), 1,080 of 1,080 stock-days are inside the
bound. The bound is wide, so passing it proves little on its own. The information is beside it.
NSE's figure is never above the sum of open interest times |delta|, on any of the 1,080, so the
implied netting share never falls below 50%. That's consistent with NSE counting one side of
each contract, and it isn't proof: under a two-side count, every stock on every day would need at
least 50% netting. No document on disk settles it (#026 item 6).

### 5.4 Deltas

I scored `nse_delta()` (NSE's published method) against NSE's end-of-day `Contract_Delta` file
for 30 Oct and 3 Nov 2026. It matches every NSE index option and every NSE-listed stock option on
both days, the largest error 4.6e-8 against a tolerance of 1e-6, but only with day D's vol,
`FOVOLT` column N and a 15:40 valuation, not the SOPs' T-1 vol (#024 items 10 and 12). Two days
only, both before the 15:45 close that starts on 7 Dec 2026 (FAOP77356); the valuation time is
to be re-observed after it. A desk's own `desk_delta()` (Black-76 on the futures price, implied
vol) sits about 0.03 from NSE's on average.

### 5.5 Entity limits and penalties, on a synthetic book

There's no real book, so row 7 ran on a synthetic one. I designed it so every outcome row 7 can
give shows up on a known real market day, with the expected results worked out by hand, not by
the engine. A planted control, one case marked wrongly, failed exactly that one test. Then all
47 designed results matched across the seven book days, and all five designed penalties (#032,
#033).

### 5.6 Does it reproduce?

Two replays of 1 Oct 2025 to 19 Nov 2026, in two processes with different `PYTHONHASHSEED`
values, at `d1ad992` with a clean tree: 280 of 280 sessions completed in each, and 18 tables,
122,118 stored rows and 560 report files are identical, with only run ids and times different.
Before comparing, a planted control changes one stored value and one report line in a copy, and
the comparison has to find exactly those two and nothing else (#035). Deterministic isn't the
same as correct: the same inputs give the same outputs, and both replays read the same
downloaded files.

### 5.7 Testing the tests

I checked each piece of core logic by planting bugs in it and confirming a test fails: for
example 30 of 30 planted bugs caught in the penalty functions, 28 of 28 in the alert conditions
and 35 of 35 in the bound, each counted only after any missing test was added. The full suite
passed 2,291 tests at `f750fba` (3 Dec 2026), the last commit to change code.

## 6. Three calls I made

**A bound, not a match.** NSE nets each client code's positions on delta before adding the codes
together, and the public files give open interest per contract, not per client. So no calculation
from public data can equal NSE's FutEq OI except by chance, and tuning one until it does would
only fit the noise. I scored it as a bound instead: every contract has a long and a short
holder, so the total of the clients' absolute nets lies between zero and twice the sum of open
interest times |delta|, widened for the open interest `combineoi` carries beyond NSE's bhavcopy
and for rounding (#026). A wide bound proves little by passing. The information is beside it:
NSE's figure never rose above the one-side sum on any of the 1,080 stock-days, which is
consistent with NSE counting one side of each contract. It's consistent, not proof, and no
document on disk settles it.

**Alert, not quarantine.** The data-quality monitors take their thresholds from the year's own
data (#029). Only a clearly broken file stops the run. Everything else is an alert or a notice.
The reason is the principle I wrote down before any code: a monitor that silences real data is
worse than one that asks a person to look. Of the 42 jumps above the alert line in the year, 6
moved back the next session, the pattern a bad print leaves, and one of those was real: NSE
banned that stock, LICI, on 5-6 Aug 2026. A quarantine would have silenced it.

**Refuse, never guess.** Ban state latches: a wrong flag doesn't drift back to the truth. In a
test, a wrongly seeded state disagreed with the right one on 19 of 20 days, and agreed on the
twentieth only because utilisation fell below the exit and overwrote both (#011). So I ruled out
falling back to last-known state, and failing open. Where yesterday's state is missing, only the
stocks inside the band, whose answer depends on it, are refused, and the rest are forecast. The
one exception is a banned symbol that can't be matched to an ISIN. That stops the whole run,
because under-reporting a ban is the worst error to make quietly (#019 item 14). A refused stage,
a stage with nothing to check and a stage that never ran leave three different records (#019
item 5, #023), so none of them can read as "0 breaches". The same rule covers the thresholds: an
unverified rule is never used.

## 7. What it can't see

It has no lead time over NSE. NSE publishes its own decision, and the next day's list, the same
evening. So the engine reproduces NSE's decision and makes it checkable, nothing more. It reads
NSE's FutEq OI and MWPL as inputs. My own FutEq OI is only checked as a bound: on five days in
the record (four in the year's replay, plus 20 Nov), and in every live run since 25 Nov except
expiry days, which it refuses. MWPL is cited, not computed.

It can't see positions. Entity positions are in member-only files (the base-position and
violation files, FAQ 8 and 12), so rows 6 and 7 ran on a synthetic book, never a real one. Row 6
works per account, not per entity, and at the end-of-day delta instead of the 2 PM delta in
NCL/CMPT/70085 (doubts 7). Row 6 rolls the base to yesterday's holdings. NSE's rule (70085 para
2.2.6) keeps the Day 1 base and only lowers it on reducing trades, so row 6 stops counting a
violation after its first day. Fix is next. Each MF scheme faces the client's 10% limit
(NCL/CMPT/70271 A.6, which closes doubts 11), and row 7 doesn't check that yet. How two breached
limits of one entity combine is my assumption. Two questions stay open: whether a passive
entity-limit breach after an MWPL cut is penalised (doubts 9), and whether FPI positions net or
gross at the FPI level (doubts 12).

It only sees the end of the day. Nothing is intraday: no snapshots, no cure period, and the index
rules are cut from this version. Neither edge, exactly 95% or exactly 80%, ever came up in real
data, so both are tested only on files I made up. I only have `Contract_Delta` for the days I
downloaded it, since 30 Sep 2026, and the delta harness, which also needs that day's FOVOLT, ran
on two. I download every file by hand, because NSE's terms don't allow automated collection. And
whether an ISIN stays the same through every corporate action is unverified.

## 8. What I took from it

The ban rule looks like one comparison and turns out to be a state machine, and most of the work
was taking that seriously: carrying state, seeding it from what NSE published, keying it on ISIN
and refusing when any of it is missing. The test that mattered was the 90 changes and the 1,130
scrip-days inside the band, not the 99% of scrip-days any model gets right. Where the public data
can't give an answer, the engine says so: my FutEq OI as a bound, row 6's base as a stated gap,
the missing intraday and entity views in section 7. The record behind every decision is in
`DECISIONS.md`, and the whole year replays identically from the files.

## Appendix: reproduce it

You need Python 3.12. NSE's files are never in this repository: download them by hand into
`data/`, as `docs/READING.md` lists them with their sha256.

```
pip install -e ".[dev]"
pytest
python scripts/score_bans.py
sentinel replay --from 2025-10-01 --to 2026-11-09
python -I scripts/score_store.py data/replay/2025-10-01_2026-11-09
python -I scripts/check_reproducible.py --from 2025-10-01 --to 2026-11-19
```

`score_bans.py` scores every file in `data/`, so the 9 Nov figures are its rows for answers up
to 9 Nov 2026. `score_store.py --to` leaves out later answers. The reasoning behind every result
is in `DECISIONS.md`: #011 (ban state), #019 (the runner), #024 (deltas), #026 (the bound), #029
(the monitors), #032 and #033 (the book and penalties), #035 (replay and reproducibility).
