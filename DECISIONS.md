# Decision log

Append only. Each entry: the decision, why, the evidence, and the outcome.

## #001: Project choice, 28 Oct 2026
- **Decision:** build FutEq Sentinel, an automated NSE F&O position-limit, ban-period and OTR replay engine.
- **Why:**
  - It addresses a new burden on Indian prop and HFT desks: SEBI 2025/79 and 2025/122, effective 1 Oct 2025, with 10+ new or changed member files, random intraday snapshots and per-day penalties.
  - No open replay tool was found.
  - NSE's published ban list gives an external referee to validate against.
  - It fits the trade-monitoring roles at NK, Qode, Graviton and iRage.
- **Evidence:** `docs/research_report.md` (deep research, 28 Oct 2026), where it ranked 1 of 12 ideas.
- **Alternatives rejected:**
  - Model-validation report generator: too close to my VaR engine.
  - Point-in-time NIFTY constituents: data risk, and it overlaps my NSE project.
  - PMS, wealth and tax engines: weak signal to prop-firm recruiters.
- **Outcome:** accepted.

## #002: Tutor mode, 28 Oct 2026
- **Decision:** I write the core logic myself. Claude gives hints, reviews my code and handles the plumbing.
- **Why:** in my NSE project Claude wrote most of the code. For interviews I must be able to explain and re-derive every rule without notes.
- **Outcome:** accepted; written into `CLAUDE.md`.

## #003: Schedule and scope, 28 Oct 2026
- **Decision:** 5 weeks at about 30 hours a week (Mon to Sat, Sunday off), with week 6 as a buffer.
- **Scope:** all 9 automation pieces plus the full engine and the OTR module.
- **Releases:** v0.1 on 14 Nov for middle-office applications, v1.0 on 5 Dec for prop firms.
- **If the plan slips:** cut the live page first, then OTR.
- **Outcome:** accepted.

## #004: No C++ for now, 28 Oct 2026
- **Decision:** skip the optional C++ port of the snapshot hot path.
- **Why:** my target roles (trade monitoring, middle office) value domain fluency and data correctness more than C++.
- **Revisit if:** I start aiming at core HFT developer roles.
- **Outcome:** accepted.

## #005: Environment, 28 Oct 2026
- **Decision:** dedicated conda env `sentinel` (Python 3.12, 64-bit).
- **Why:** the default Python on PATH is a 32-bit 3.13 without pandas wheels.
- **Outcome:** accepted.

## #006: Start today, 29 Oct 2026
- **Decision:** start Week 1 on Thu 29 Oct instead of Mon 2 Nov. Weeks run Thursday to Wednesday (six working days, Sunday off). Week 0 reading moves into Week 1 Day 1.
- **New release dates:**
  - v0.1 on Wed 11 Nov
  - v1.0 on Wed 2 Dec
  - Buffer from Thu 3 to Wed 9 Dec, which still includes the 7 Dec format cutover
- **Why:** I want to start immediately.
- **Outcome:** accepted; `PLAN.md` rewritten with the new dates.

## #007: Per-key provenance in the rules config, 2 Nov 2026
- **Decision:** every threshold in `config/rules.yaml` carries its own `source` and `verified`
  fields, with no block-level or inherited provenance anywhere in the file. The seven entity
  limits each repeat the same circular, differing only in the paragraph.
- **Why:** the alternative was one shared `source` per block, which is shorter and reads better.
  All seven entity limits do come from one paragraph range, 5.8.1.1 to 5.8.1.5, so the shared
  form is defensible. I chose repetition because the loader then has exactly one rule to enforce
  and no exceptions to it. A validator with a special case is a validator somebody has to read
  before trusting, and the whole point of this file is that a reviewer should not have to.
- **Evidence:** my own first attempt at the file. The `entity_limits` block was the one place I
  wrote bare values with no provenance at all — seven reasonable-looking numbers that a
  block-level-provenance loader might well have waved through.
- **Cost:** the file is about three times longer than it needs to be.
- **Outcome:** accepted. Revisit if a block ever appears where repeating the source would be
  actively misleading.

## #008: Three states for a threshold, not two, 2 Nov 2026
- **Decision:** a threshold is `verified` (a date), `assumed` (`verified: null` with a source
  beginning "ASSUMPTION"), or `unverified` (listed in `meta.unverified`, value null, and the
  loader refuses to evaluate it).
- **Why:** two states were not enough. `single_stock.mwpl.reset_calendar` is a guess — the
  circular names no reset months — but the engine cannot compute any MWPL at all without it, so
  listing it as unverified would stop the engine dead. The penalty rate is the opposite: unknown
  and genuinely unusable, so the engine must refuse rather than guess. Collapsing those two into
  one state means either the engine stops working or a guess gets treated as a citation.
- **How `assumed` stays honest:** the source must literally begin with "ASSUMPTION", so the
  state can never be reached by forgetting to fill in a date, and `load_rules()` emits one
  warning per run naming every assumed threshold. Tests run with `-W error::UserWarning`, so a
  new assumption fails the suite until somebody acknowledges it.
- **Outcome:** accepted. Implemented in `src/sentinel/rules.py`, 34 tests in
  `tests/test_rules_loader.py`.

## #009: The engine reads thresholds only through the loader, 2 Nov 2026
- **Decision:** no module imports `yaml` to read `config/rules.yaml`. Everything goes through
  `sentinel.rules.load_rules()`, and comparison directions come from `Threshold.compare()`
  rather than from `if` statements in the rule functions.
- **Why:** the two ban boundaries are inclusive in opposite directions — entry "exceeds 95%",
  exit "80% or below". Written as `>` and `<=` in two different functions, that asymmetry has to
  be remembered correctly by whoever writes the second one. Held in the config and applied by
  one method, it is checked once, by a test, against the wording of each circular.
- **Evidence:** 2 Nov. My first draft of the config put the operator inside the value as the
  string `">0.15"`, which would have compared as a string and never raised.
- **Outcome:** accepted. `Threshold` is frozen, so the engine cannot adjust a limit it was handed.

## #010: NSE blocks plain HTTP clients, so acquisition is deferred, 2 Nov 2026
- **Finding:** NSE's daily report files are public in a browser but cannot be fetched by a plain
  HTTP client. Two distinct mechanisms, measured on 2 Nov:
  - `https://www.nseindia.com/` returns **403 in 0.12s** to curl with an honest user-agent.
  - Archive file paths under `nsearchives.nseindia.com` are **tarpitted**: the connection is
    accepted, zero bytes are sent, and it is never closed. Nine consecutive requests each burned
    their full timeout at 0 bytes.
  - Control, same machine and same second: `https://www.sebi.gov.in/` returned **200 in 0.27s**.
    So this is NSE policy, not a network fault.
- **This corrects an earlier reading.** `TASKS.md` recorded a 120-second zero-byte stall on
  31 Oct as an intermittent fault, to be handled with timeouts and backoff. It was not
  intermittent. It is the tarpit. A downloader built on the retry assumption would have failed
  every night and looked like a bug in my own code.
- **What I did not do:** a probe that sent a spoofed Chrome user-agent was written and then
  discarded. It was blocked by the permission layer and it also breaks the "clear user-agent"
  rule in `CLAUDE.md`. Fetching through the browser pane was also tried and fails on CORS:
  `nsearchives` is a different origin and sends no cross-origin headers.
- **Decision:** download manually for now. The automation decision moves to Week 2 D1.
- **Why defer rather than solve:** D6 needs parsers, and parsers need files on disk, not a
  scheduler. Choosing how to acquire data before knowing what the data contains is the wrong
  order - and it was the right call, because the files turned out to contain NSE's own
  next-day headroom and per-contract deltas, which changes what is worth automating.
- **Options for Week 2 D1:** drive a real browser engine (Playwright runs actual Chromium, which
  is what NSE is checking for, with no spoofing); or keep manual downloads and automate only the
  parsing. Not yet decided.
- **Outcome:** accepted. Five files downloaded by hand on 2 Nov; checksums and column maps in
  `docs/READING.md`.

## #010 addendum: automated acquisition ruled out, 10 Nov 2026

**What.** NSE files stay manually downloaded unless NSE gives written
permission. v1.0 adds an **importer**, not a downloader: I download each
file by hand into `data/`; the importer checks its heading date and
checksum, records provenance, and reports which files for day D are
still missing. The runner does not change.

NSE content is also kept out of the public repository: fixtures built
from NSE rows are replaced by checksums plus builder scripts, and CI
runs on small synthetic fixtures written by hand.

**Why.** The original #010 reasons were technical: NSE blocks scripted
requests. Re-reading NSE's terms of use shows the stronger reason is
contractual: automated collection is prohibited outright, with no
route to consent. Any workaround, including driving a real browser,
would still be automated collection, and would also defeat the block
NSE uses to enforce its terms.

**Evidence.**
- **Terms of use, para 9** (nseindia.com/static/nse-terms-of-use,
  read 10 Nov 2026): prohibits "systematic or automated data
  collection activities (including scraping". Other NSE sites' terms
  (the investor helpline and the NSE Data portal) allow automated
  access with written consent; the main site's terms offer no consent
  route.
- **Terms of use, para 8:** NSE content may not be reproduced, uploaded
  or posted without prior written permission. This affects publishing
  NSE rows in `tests/fixtures/`. Para 8 also bars use of NSE data for
  "gaming, virtual trading or simulation activities".
- **Para 8 also covers storage:** content shall not be "stored (either
  in hardcopy or in an electronic retrieval system)". Its next sentence
  begins "Unless the information or Content is available for download".
  The files used here are offered by NSE for download, which is what
  keeping local copies in `data/` and the store relies on. Those copies
  stay local and are never published.
- **Technical:** www.nseindia.com returns 403 to an honest user-agent;
  archive URLs accept a connection and send nothing (tarpitted).
  Retries against a tarpit would only fail slowly every night.
- **robots.txt allows `/`.** That is a convention for crawlers; the
  terms of use are the contract, and they prohibit automated collection.
- **Not tested:** no scripted request was made against the archive to
  check the terms, because running the test would itself break para 9.

**Consequences.**
1. v1.0 acquisition: manual download plus importer.
2. Retries are dropped entirely (#019 item 12): there is no downloader
   to retry.
3. The year-long replay is limited by how many files I download by
   hand. Scope decided Thursday.
4. Before the repo goes public, NSE content leaves the fixtures and the
   git history: the combineoi rows (three files) and the 22 fo_secban
   copies. The SEBI Table 2 book, the hand-made empty ban list and the
   illustrative hand calculations stay. Published as a fresh public
   repository built from filtered history; this repository stays private
   as the full record.
5. The README describes the prop book as a test harness with synthetic
   positions for checking compliance logic, not a trading or
   simulation system. My reading is that para 8's simulation wording
   targets paper-trading games, but the description should leave no
   doubt.
6. Optional: written permission can be requested from
   nsewebmaster@nse.co.in. Nothing depends on the answer.

**Not legal advice.** These are my reading of NSE's published terms
for a portfolio project; a commercial use would need a licence through
NSE's data vendor.

**Outcome.** Accepted, 10 Nov 2026. v0.1 tagged privately; published
once the fixtures are replaced and the filtered history is verified.

## #011: Ban state between days, 2 to 4 Nov 2026
<!-- Authorship, recorded for the same reason it is recorded in SPEC.md and rules.yaml.
     The reasoning in all four answers is mine, worked out against the data on 2 and 4 Nov.
     Claude transcribed it, and in three places did more than transcribe:
       - Q2: supplied the index answer, which I had not attempted, and corrected a factual
         error about which files carry an ISIN - an error Claude had itself introduced in
         this file's own prompt text, which I then repeated.
       - Q3: my first answer carried a warm-up replay over from my VaR engine, where it is
         correct. Claude showed with a 19-of-20 counterexample why it is impossible here.
       - Q4: my first answer was scoped to blocking orders, which this engine never sees.
         Claude remapped it to a monitoring system; the three arguments are unchanged.
     Claude also wrote the Decision paragraph as a synthesis of the four answers.
     The pattern in Q3 and Q4 is the same and is worth naming: sound reasoning aimed at
     the wrong system. The repayment is at the bottom. -->

- **1. The signature of `is_in_ban()`:**

  ```python
  def is_in_ban(futeq_oi, mwpl, was_in_ban_yesterday) -> bool:
  ```

  Three arguments, because two are provably insufficient. On 30 Oct, SAIL sat in the 80-95%
  band and was banned while BANDHANBNK sat slightly higher in it and traded freely. A function
  given only `(futeq_oi, mwpl)` receives near-identical inputs for those two rows and must
  return opposite answers, which no implementation can do. The missing input is not extra
  information for its own sake: it is the thing that **selects which threshold applies.**
  A scrip already in ban is measured against the 80% exit; one still free is measured
  against the 95% entry. One utilisation, two thresholds, and nothing in the first two
  arguments says which to use.

  The return is `bool` because tonight's output becomes tomorrow's `was_in_ban_yesterday`.
  Output type must equal input type, which means this is not a predicate at all - it is a
  state transition, and the function is one step of a state machine.

  **Known limitation, deliberately not solved yet.** A bare `bool` discards the reason. A
  scrip banned tonight for the first time and a scrip still banned and holding above 80%
  both return `True`, and the alert text for those is not the same sentence. Revisit when
  the alerting work starts in Week 4.

  **Rejected:** `(futeq_oi, mwpl, yesterday_utilisation)` - a number is not a state. SAIL's
  utilisation yesterday was also in the eighties, as was BANDHANBNK's, so the ambiguity
  survives one day older, and resolving it needs the day before that. There is no bottom.

  **Rejected:** `(futeq_oi, mwpl, threshold)` - this does not solve the problem, it relocates
  it. Choosing between 0.95 and 0.80 requires knowing whether the scrip is in ban, which is
  the question the function exists to answer. The caller would need the answer to ask.

- **2. What the state is keyed on:**

  **Key on ISIN, never on symbol. Store the symbol alongside as a check.**

  The symbol is the field that gets renamed (ZOMATO to ETERNAL) and reused (a freed ticker
  later assigned to a different company). Those are two different bugs. A rename silently
  cold-starts the model for that scrip; a reuse silently hands one company's risk history to
  another. Neither raises an error, and both produce wrong alerts that look right. The ISIN
  is not reused, so it is the safe key.

  Every alert, report and conversation uses the symbol, so the record carries both fields.
  Keying and displaying are different decisions, and conflating them is why people end up
  keying on the readable field.

  **How the seed resolves, which is where this gets awkward.** `fo_secban` is the only file
  that can seed day one, and it carries **no ISIN** - 62 bytes, symbols only, not even a
  header row. So symbol-to-ISIN must be resolved through the same day's `combineoi`, which
  carries both. The consequence is a real constraint on question 3: **the ban-state store
  cannot be seeded from the ban list alone.** It needs the ban list and a `combineoi` for a
  date close enough to resolve every symbol in it.

  If a symbol in the ban list does not resolve, **raise and stop the run.** Do not skip the
  row. A banned scrip that cannot be identified is the worst thing to drop silently, because
  it under-reports a real ban, and that is the error direction that gets a desk fined. Same
  discipline as `src/sentinel/rules.py` refusing on `penalty_rate`: when the engine does not
  know, it says so loudly.

  **The nine indices are refused, not stored.** NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY,
  NIFTYNXT50, SENSEX, BANKEX, NIFTYFPI and FOCIT all carry `ISIN = NA` in
  `combineoi_deleq`, and they are absent from `combineoi` altogether. That absence is not an
  oversight in the file: MWPL does not apply to indices, which are governed instead by the
  index position limits of `SPEC.md` row 13. A store keyed on ISIN cannot hold a row with no
  ISIN, and a store that accepts rows it cannot key will one day return the wrong one. So
  this store rejects them. The corollary is worth stating plainly, because it will look like
  a missing feature in Week 4: **there is no such thing as ban state for an index.** Ban
  periods are a single-stock mechanism.

  **One open claim, marked `unverified`.** A security may be issued a new ISIN after a
  corporate action, in which case state has to be carried across the old-to-new mapping
  deliberately or it cold-starts anyway. I believe face-value splits can do this; I have not
  checked, and the counter-recollection is that Indian splits usually retain the ISIN while
  new ISINs come from partly-paid conversions and demergers. **What would settle it:** an NSE
  circular on ISIN assignment for corporate actions. Until then this is a flagged risk, not a
  design input, held to the same standard as every threshold in `config/rules.yaml`.

  **The date-effective symbol-to-ISIN table is buildable from files already downloaded.**
  `combineoi` gives ISIN and NSE Symbol per day, so accumulating it daily produces the
  mapping with effective dates for free. No new data source is needed.

- **3. Day one, and after a gap:**

  **Day one seeds from `fo_secban`. There is no warm-up that can replace it.**

  My first attempt at this answer said the opposite - start from a fixed date with enough
  history and replay forward, no special seed step - which I had carried over from my VaR
  engine, where it is correct. It is impossible here, and the reason is the most useful thing
  I learned today.

  A GARCH variance seeded wrongly **decays** toward the truth. Feed it correct returns and a
  10x initial error falls monotonically - 9.45x, 5.85x, 2.80x over twenty days, half-life
  about 6.6 days at beta 0.90 - with no intervention. That is what makes a warm-up window
  legitimate there.

  A ban flag seeded wrongly **latches**. Running the same utilisation path from both seeds,
  the two runs disagreed on **19 of 20 days**. They agreed only on the last day, and not
  because the system corrected itself: utilisation happened to fall below the 80% exit, which
  forces both runs to the same answer regardless of where they started. The state was not
  repaired, it was overwritten by an unrelated event. Had utilisation stayed in the eighties
  all month, the two runs would still disagree and nothing in the data could say which was
  right.

  The reason there is no restoring force: 0.95 and 0.80 form a deadband, and inside it the
  flag depends only on itself - `util > EXIT if was_in_ban else util > ENTRY`. Each day's
  answer is yesterday's answer propagated. It is a memory cell, not an estimator. Estimators
  forget their initial conditions; memory cells are built not to.

  **The test that tells the two apart,** worth keeping for any carried state I design later:
  run the same inputs from two different initial states. If they converge, the state decays
  and a warm-up is legitimate. If they diverge, the state latches and it must be seeded from
  an observation.

  So the only ground truth about ban state is NSE publishing it. Day one reads `fo_secban`,
  and - per question 2 - also needs a `combineoi` close enough in date to resolve those
  symbols to ISINs.

  **After a gap: Wednesday resumes by computing, not by re-seeding.** It sees Tuesday's state
  is missing, recomputes Tuesday from Tuesday's data, then runs Wednesday. Replay works
  *between* seeds; it cannot replace one. Re-seed only if Tuesday's input data is genuinely
  lost, and even then replay from the last good checkpoint.

  **The deciding detail: key state by date, and check that the state loaded is from the
  previous trading day.** If Wednesday simply loads the "latest" state, it uses Monday's state
  as if it were Tuesday's. That silently corrupts every day after it, because a wrong ban flag
  never decays. With the date check and the catch-up, one bad night only loses a day.

  The word *trading* is doing real work there. `progress.md` has the holiday table: 8 Nov 2026
  is a Sunday **with** Muhurat trading, and 10 Nov is a holiday. A naive previous-calendar-day
  check would reject the valid Sunday file and silently accept the gap across the holiday,
  which are the two opposite failures in one rule.

  **Falls out of this, and is question 4:** if no trustworthy seed can be established, the
  honest thing is to refuse rather than guess.

- **4. When state is unavailable:**

  **Refuse, scoped narrowly: refuse to emit a verdict for that one scrip, and complete the
  run for the other 217.** Per-scrip refusal, never per-run. The report carries 217 verdicts
  and one explicit `UNKNOWN - ban state unavailable` row with the reason attached, worded so
  it cannot be read as "compliant". The refusal is logged loudly enough that someone fixes
  the feed.

  My first draft of this answer scoped the refusal to blocking new or position-increasing
  orders. That is a pre-trade risk control, and this engine is not one - it runs every evening
  on published files and never sees an order. `docs/research_report.md` makes the point in the
  other direction: OMS and RMS vendors sit in the pre-trade order path, and the gap this
  project fills is that nobody replays these calculations afterwards. The structure of the
  answer survived the remap unchanged; only the mechanism moved.

  **Why "assume not-banned" is the dangerous one.** It fails open. If the scrip really is in
  the ban period, the engine reports a clean book while the desk is accruing a penalty under
  para 5.3.2, and the error stays silent until the exchange raises it. That is the error
  direction that costs money, and it is also the one direction a monitoring system must never
  take by default.

  **Why "assume last-known" sounds safer and is not.** Ban status changes on exactly the days
  that matter. A scrip enters when FutEq OI crosses 95% of MWPL and exits when it comes down
  to 80% or below, so yesterday's status is wrong *precisely on the transition day* - which
  is the day the penalty lands and the only day the system has any reason to exist. Carrying
  state forward is harmless on the 99% of days when nothing changes, and the days it is wrong
  are not randomly distributed: they are concentrated entirely on the transitions. An
  estimator that is accurate except when it matters is worth nothing.

  **Why refusing costs less than it sounds.** Reducing a position is permitted during a ban,
  so the safe advice under *unknown* state is identical to the safe advice under *known
  banned*: reduce only. The engine can therefore say something useful about that scrip
  without knowing its state, which is why refusing one row out of 218 is cheap. The run still
  completes, the other 217 verdicts are unaffected, and the operator at 18:40 gets a full
  report with one flagged row rather than no report at all.

  **Does the `penalty_rate` discipline apply?** Yes - `Rules.get()` raises
  `UnverifiedRuleError` rather than returning a plausible number, and this is the same call.
  But the analogy carries less weight than I first gave it: there is no last-known penalty
  rate to fall back on, because SEBI never published one and delegated the rate to the
  exchange. That is an *absent* value, not a stale one. So `penalty_rate` tests only the cost
  axis of the rule below. Ban state tests both axes.

  **The rule that decides it, kept for reuse:** how fast does the missing value change, and
  what does being wrong in the unsafe direction cost? Slow-changing with a modest cost means
  last-known is acceptable. Fast-changing with an exchange-penalty cost means refuse. Ban
  state is a daily flag whose entire purpose is to change, with a penalty attached - so it
  refuses.

- **Decision:** `is_in_ban(futeq_oi, mwpl, was_in_ban_yesterday) -> bool` is a state
  transition, not a predicate, so the engine carries ban state between days. State is stored
  per trading date, keyed on ISIN with the symbol held alongside as a check, and index rows
  are rejected because they have no ISIN and no MWPL. Day one is seeded from `fo_secban`
  together with a `combineoi` close enough in date to resolve its symbols to ISINs; no
  warm-up or replay can substitute for that seed, because a wrongly seeded ban flag never
  decays. Each run loads the state for the previous **trading** day, recomputing any missing
  intermediate day from its own files before proceeding, and re-seeding only when input data
  is genuinely lost. Where state for a scrip cannot be established, the engine refuses to
  emit a verdict for that scrip alone, marks the row `UNKNOWN` with its reason, logs loudly,
  and completes the run for every other scrip.

- **Why:** two numbers cannot answer the question. On 30 Oct SAIL was banned inside the band
  while BANDHANBNK traded freely slightly higher in it, so the function needs the prior state
  to know which of the two thresholds applies. Everything else above follows from that one
  fact: if state is carried, it has to be keyed on something stable, seeded from an
  observation, matched to the right previous day, and refused rather than guessed when
  missing.
- **Evidence:** 30 Oct 2026, `data/extracted/combineoi_30102026/combineoi_30102026.csv`,
  218 securities. SAIL flagged `No Fresh Positions` inside the band; BANDHANBNK trading
  freely slightly higher in it. Neither anywhere near 95%. Of 218 rows, 7 sit in the ambiguous
  80-95% band, 2 of them banned and 5 free. No row at all exceeds 95%, so the entry rule has
  **zero test cases** in this file - a test asserting it would have passed vacuously.
  Separately, a wrongly seeded flag run against the same utilisation path as a correctly
  seeded one disagreed on 19 of 20 days, and agreed on the twentieth only because utilisation
  fell below the 80% exit and overwrote both.
- **Alternatives rejected:** the two insufficient signatures (recorded under Q1); keying on
  symbol (Q2); a warm-up replay in place of a seed (Q3); failing open or carrying last-known
  state (Q4). Also rejected: refusing the whole run when one scrip's state is missing, which
  would turn one bad row into no report.
- **Outcome:** accepted, 4 Nov 2026. Nothing implemented yet. `SPEC.md` rows 4 and 5 need
  their `is_in_ban()` signature updated to three arguments, and `PLAN.md` W2 needs the state
  store added to the runner's design.

- **Repayment, owed next session.** All four answers above were reached in conversation with
  Claude rather than written cold, and Claude wrote the Decision paragraph as a synthesis of
  them. Before anything else next session, re-derive Q1 to Q4 into a blank file from memory
  and diff against this entry.
  - Q1: reproduce the signature, and say why two arguments cannot work.
  - Q2: answer "why not just use the ticker?" in two sentences without looking.
  - Q3: state the test that distinguishes a latching state from a decaying one, and say which
    of my two projects each one is.
  - Q4: state the rule that decides between refusing and falling back to last-known, and say
    why ban status fails it.
  - Then write the Decision paragraph again myself, from the four answers, without reading
    Claude's version first.

## #012: The point-in-time ban-state store, 6 Nov 2026
<!-- Authorship. The four decisions below are mine, worked out on 6 Nov after Claude walked
     the shape of `is_in_ban()` and before the store existed. Claude transcribed them,
     quantified two against the real file, and in two places did more than transcribe:
       - it pointed out that my "re-seed from NSE's ban list" contradicts my own #011 Q2,
         where I had already established that `fo_secban` carries no ISIN and cannot seed
         anything on its own;
       - it showed that my 218-of-218 score is circular under the likely reading of the
         source column, which is the open question at the end of this entry.
     Decisions 1 and 2 of my original answer are not here: they were already settled in #011
     and this entry cites them rather than restating them. -->

#011 settled the function and what carrying state means. This entry is about the store that
holds it: what a record is, what happens when an input is missing, and what feeds forward.
Everything in #011's Decision paragraph still stands - the `(ISIN, trade_date)` key, the symbol
held alongside as a label, the previous **trading** day rather than the previous calendar day,
refusing per scrip rather than per run, and the seed needing `fo_secban` plus a `combineoi`
close enough to resolve its symbols.

- **1. State only matters inside the dead zone, so a missing previous day blocks seven scrips
  and not two hundred and eighteen.**

  #011 says to refuse a scrip whose state cannot be established. That is right but broader
  than it needs to be, because for most scrips the state is irrelevant to the answer. Above
  the 95% entry the scrip is banned whatever yesterday was; at or below the 80% exit it is
  free whatever yesterday was. Only inside the band - just above 80%, up to and including 95%,
  since entry is strict - does the third argument decide anything at all.

  So a missing previous day is not a lost day. Answer every scrip outside the band normally,
  refuse only the ones inside it, and name them. On 30 Oct that is **7 of 218**: KAYNES,
  BANDHANBNK, MANAPPURAM, SAIL, LICHSGFIN, INOXWIND and AMBUJACEM. Two of the seven were banned and five were free, which is the
  point: nothing in the measurement separates them.

  This is the same discipline as `rules.py` refusing on `penalty_rate` - the engine declines
  exactly where it does not know, and nowhere else. The cost of over-refusing is a report
  nobody can use; the cost of under-refusing is a guess in the one region where a guess is
  undetectable.

- **2. Two fields per record. The engine's own output never feeds back into the engine.**

  Each record carries both:

  - **`forecast`** - what the engine computed. Scored against NSE, never read as input.
  - **`official`** - NSE's published ban list for that date. This is the only thing the next
    day reads as `was_in_ban_yesterday`.

  The reason is the latch. A wrong ban flag does not decay toward the truth the way a wrongly
  seeded GARCH variance does; it stays wrong every day until utilisation leaves the band. Run
  the same flat utilisation path at SAIL's 30 Oct level from both seeds and they agree on **0 of 20
  days**. So if the engine's forecast fed forward, one bad night would corrupt an open-ended
  run of nights, and the run would look entirely self-consistent.

  Feeding the observation forward instead bounds the damage: an engine error costs exactly one
  scored miss. It also makes the score meaningful, because forecast and input are then
  independent - the engine is predicting something it was not told.

  **Rejected:** feed `forecast` forward and reconcile against NSE periodically. This is the
  design that latches. Between reconciliations there is no bound on how long a wrong flag
  persists, and inside the band there is no measurement that would reveal it.

  **Rejected:** store only `official` and compute the forecast on the fly for the report. It
  would work, and it throws away the scoring history - which is the project's own claim, and
  the only evidence that my reading of the rule is right rather than merely consistent.

- **3. A day with no published ban list is reported `unscored`, never `agreed`.**

  #011's missing-file rule was written for the MWPL file. The ban list is the other input and
  its absence breaks something different: `official` is the only thing that feeds forward, so
  a missing list leaves the next day with no state to read and leaves the current day with
  nothing to score against.

  The rule: the day's `official` is **unknown** and is never filled in from `forecast`, since
  that is exactly the feedback this design exists to prevent. Scrips outside the dead zone are
  still answered. Scrips inside it are refused until `official` is recovered - either the list
  arrives late, or the state is re-seeded from a later published list **together with a
  `combineoi` for a date close enough to resolve its symbols to ISINs**, per #011 Q2, as a
  logged step. The day is reported `unscored`.

  Counting it as `agreed` would be the dangerous failure. With a base rate of 2 bans in 218
  securities, a handful of silently-agreed empty days would lift the headline agreement rate
  without anyone noticing, which is the kind of number that reads as success.

- **4. Every record carries its provenance and the hash of the file it came from.**

  A `source` of `seed`, `computed` or `nse`, plus the hash of the input file. Three values
  rather than two for the same reason `rules.yaml` has three threshold states: "where did this
  come from" has more than two answers, and collapsing them loses the one that matters. A
  `seed` record is an assertion from an observation, a `computed` record is the engine's own
  work, and an `nse` record is published fact. They are not interchangeable and a reader at
  18:40 needs to know which one they are looking at.

  The hash is what makes any day traceable back to the bytes it was derived from, and it is
  the same manifest the file watcher needs, so it is written once and used twice.

- **5. The `combineoi` flag is a T+1 declaration. Settled 6 Nov, and it never mattered.**

  Does `is_in_ban()` computed from day T's file answer "banned on T" or "banned on T+1"? When I
  wrote this entry the answer was unknown and I recorded it as unknown. It is now known.

  With seven `combineoi` files and fifteen ban lists, the flag can be compared against both
  candidate dates on the days when those dates differ. It matches T+1 on all seven days, and on
  **five** of them T and T+1 differ, so those five discriminate. The two that match both are days
  with no change - which is why 30 Oct alone could never settle it, and why the three identical
  sets I first reasoned from were non-identifying.

  So the `No Fresh Positions` sentence in day T's file is NSE's ban declaration for T+1.

  **Two consequences.** The useful one: the engine's output and NSE's flag are about the same
  date, so a disagreement is a real disagreement rather than an off-by-one, and the reconciliation
  in `engine.py` compares like with like.

  The deflating one: **the answer is in the same file as the inputs.** NSE publishes the T+1 ban
  determination in the very file whose numbers the engine computes from. There is no time
  advantage of any size, so what this engine does is reproduce NSE's determination independently,
  not forecast something unpublished. The honest word is reconciliation. That is also the job
  description, so it is a narrowing of the claim rather than a loss.

  **It never mattered for the score**, which is the part worth keeping. `was_in_ban_yesterday` is
  read from the previous day's published ban list, never from this flag, so the ambiguity was
  quarantined from the forecast the whole time. Had the seed come from the flag, the agreement
  would have been circular: both banned scrips on 30 Oct sat inside the dead zone, where the
  forecast is the seed.

  `docs/READING.md` asserted T+1 on 2 Nov from the non-identifying coincidence, and I corrected it
  to "unresolved" on 6 Nov before the evidence arrived. Both the claim and the retraction are now
  superseded by the table above. The lesson is not about this flag: a conclusion can be right while
  the reasoning for it is worthless, and only the reasoning tells you whether to trust the next one.

- **Decision:** the ban-state store holds one record per `(ISIN, trade_date)` carrying both
  the engine's `forecast` and NSE's `official` state, where only `official` is ever read
  forward as `was_in_ban_yesterday`. A missing previous state refuses only the scrips inside
  the 80-95% band, because outside it the state cannot change the answer. A day with no
  published ban list is `unscored`, its `official` left unknown rather than filled from the
  forecast, and recovery is an explicit logged re-seed from a later ban list together with a
  `combineoi` that resolves its symbols. Every record names its source as `seed`, `computed`
  or `nse` and carries the hash of the file behind it.

- **Why:** a wrongly seeded ban flag latches instead of decaying, so the single most important
  property of this store is that nothing the engine computes is ever read back as an input.
  Everything else follows: if the observation feeds forward, the observation has to be present
  or the day has to say so; if the forecast is kept but never consumed, it can be scored; and
  if the two are stored side by side, a reader has to be told which is which.

- **Evidence:** 30 Oct 2026, `combineoi_30102026`, 218 securities. 7 rows sit in the 80-95%
  band - 2 banned, 5 free - and no row exceeds 95%, so 211 of 218 scrips can be answered with
  no stored state at all. A flat utilisation path at SAIL's 30 Oct level replayed from both seeds
  agrees on **0 of 20 days**; #011's 19-of-20 agreed on the twentieth only because that path
  eventually fell below the exit.   Forecasting 2 Nov from the 30 Oct file, seeded from the 30 Oct
  **ban list** rather than that file's own flag, reproduces NSE's published list exactly: 218
  of 218 scrips agree, 2 true positives and 216 true negatives, no false positive and no false
  negative, with both ban-list symbols resolving to ISINs on first use. The same forecast
  seeded from the `combineoi` flag gives the same number and means nothing, because both banned
  scrips sit inside the dead zone where the forecast is the seed. **What the 218 does not
  contain: a single transition.** Entry fired 0 times and exit fired 0 times, so only the
  "held in ban" branch was exercised and 216 of the answers are "nothing happened" on a day
  whose highest free utilisation was well below 95%. The entry and exit thresholds still have no real
  test case.

- **Alternatives rejected:** feeding the forecast forward and reconciling periodically, which
  is the latching design; storing only `official` and recomputing the forecast for the report,
  which discards the scoring history that is the project's own claim; refusing the whole day
  when a previous state is missing, which throws away 211 good answers to protect 7; and
  filling a missing `official` from the forecast, which is the feedback loop wearing a
  different hat.

- **Outcome:** accepted, 6 Nov 2026, all five decisions closed, decision 5 answered the same day
  it was raised. The store itself is still not implemented - what is implemented is the function
  it will feed, and the scoring that proves the function reproduces NSE's determination. The forecast is scored and non-circular, but it has exercised one of three branches, so
  the hunt was done the same day: `fo_secban` for consecutive trading days, diffed
  to find where a symbol appeared or disappeared, then `combineoi` for the day before each change
  - 62-byte files locating the 22 KB ones. Seven transitions in three weeks, three entries and
  four releases.

  **Scored the same evening: 1502 of 1502 scrip-days agree with NSE's published lists across
  seven measurement days, zero false positives and zero false negatives, and all seven
  transitions forecast correctly.** Every entry above 95% and every release at or below 80%.
  Every branch of `is_in_ban()` has now fired on real data. SAIL entered a hair past the 95%
  line, which is the case that earns para 5.2.6's "exceeds" and the strict `>` in the config.

  The honest reading of that number: 1,495 of the 1502 are a scrip nowhere near a threshold
  staying there, so 1502 measures false alarms and **seven** measures the logic. Untested still:
  either exact boundary (no row has sat on 95.00% or 80.00%), a missing prior state, and a newly
  listed scrip near a threshold - the universe moved 213 to 219 to 218 inside the sample, so new
  scrips did appear.
  Also outstanding from #011's own Outcome and still not done:
  `SPEC.md` rows 4 and 5 still carry a three-argument `is_in_ban()` with no `rules`, and
  `PLAN.md` W2 still has no state store in the runner's design.

## #013: The trading calendar, and the fourth state, 7 Nov 2026
<!-- Authorship. The four-state decision and the reasoning for it are mine, made on 7 Nov
     before the calendar existed. Claude implemented it, found the next-trading-day bug that
     made the calendar necessary in the first place, compared the two holiday lists, and wrote
     this entry from my answer. The clearing-holiday question was mine to notice: I pasted
     that second list because the download was not available, which is the only reason the
     difference came to light. -->

`#012` said the engine loads the state for the previous **trading** day. It did not say where
the calendar comes from, and that turned out to matter more than the store itself.

- **1. The calendar exists because of a bug, not a plan.**

  `scripts/score_bans.py` took "the next trading day" to mean "the next date for which a file
  happens to be on disk". Hiding one ban list made it score 14 Oct's forecast against 16 Oct's
  published answer, skip the 15th entirely, report **1502 of 1502 with zero errors**, and exit
  0. A missing file silently re-dated the answer and the result still looked perfect.

  I had the problem the wrong way round when I set the task: I thought the calendar was for
  resolving the previous trading day, and the live bug was in the next one.

- **2. A date has four states.**

      TRADING          a session happened, verified against NSE's published calendar
      SPECIAL_SESSION  a session happened on a day that is not a normal trading day
      HOLIDAY          no session, verified the same way
      UNKNOWN          no verified calendar covers this date

  The first three and `UNKNOWN` are the same move as the three threshold states in `rules.py`
  and the three `source` values in `#012`: "I do not know" gets its own state rather than being
  forced into one of the others. `UNKNOWN` cannot be written down, only inferred from absence -
  a recorded `UNKNOWN` would make an unverified date look verified.

  An empty calendar knows nothing and says so. It does not default to "weekdays are trading
  days", which is the same inference wearing a better coat.

- **3. `SPECIAL_SESSION` is a state, not a flag on `TRADING`.**

  This is the decision I was asked for and it is the one worth defending. The open question
  about Muhurat trading is **not** whether there is data on 8 Nov 2026 - there will be. It is
  whether that session counts as the previous trading day for 9 Nov's ban state. I do not know
  yet. A flag on a trading day would quietly answer "yes" by default. A fourth state forces the
  store to treat it explicitly: accept its files, decide separately how it chains, and refuse
  until that is verified.

  So `has_session()` is true for it and its data is stored, while `next_trading_day()` and
  `previous_trading_day()` raise `ChainUnverifiedError` on it - a different exception from
  `UnknownDateError`, because the date is not unknown. The calendar knows exactly what it is;
  what is unknown is its place in the chain.

  The consequence is concrete and lands in two days: **Monday 9 Nov's run will refuse to seed**
  until the chaining is settled. That is fail-closed, which is the point. After Sunday's
  session, check whether NSE's next published ban list carries 8 Nov's state forward, record the
  answer here, and pass the date in `chaining_verified`.

  NSE's own wording is why caution is right rather than fussy. Circular NSE/FAOP/71777 lists
  8 Nov as a Sunday holiday and says in the same breath that "Muhurat Trading will be conducted
  on Sunday, November 08, 2026", with timings "notified subsequently" - the exchange had not
  settled the session's shape when it published the calendar.

- **4. The calendar is reference data, not typed configuration.**

  A hand-typed date list cannot be verified, and one typo becomes a silent stale seed - which
  is the error this whole module exists to prevent. So it is generated from NSE's own published
  circular, whose checksum is recorded in `docs/READING.md`, and `config/calendar_2026.csv`
  carries **one source string per row**, the same per-key provenance as `config/rules.yaml`
  (#007). A row with no source is refused at load time.

  The file lists only the exceptions. Every other weekday in the covered year is a trading day,
  and **that complement is a deduction rather than a guess**: the circular says "the Exchange
  hereby notifies trading holidays for the calendar year 2026 as below", which is exhaustive for
  that year. It holds only inside the stated year, which is why a `year_covered` row is required
  and a calendar without one is refused - without a boundary, 2030 would silently look like
  trading days. Weekends are holidays by rule rather than by the circular, which lists only the
  weekend dates carrying a named holiday; the Muhurat Sunday is exactly why the file has to be
  able to override that rule.

- **5. Clearing holidays are a finding, not a dimension. Tested, n=1.**

  NSE publishes a separate clearing-holiday list, and it is a **superset** of the trading
  holidays: every trading holiday appears in it, plus five more in 2026 - 15 Jan (Municipal
  Corporation Election), 19 Feb (Chhatrapati Shivaji Maharaj Jayanti), 19 Mar (Gudhi Padwa),
  1 Apr (Annual Bank Closing) and 26 Aug (Id-E-Milad). On those five dates the market trades
  and the clearing corporation is shut.

  That looked load-bearing, because `combineoi` is served from the clearing corporation's own
  archive path, `/archives/nsccl/mwpl/`. If the MWPL file were not published on a clearing
  holiday, those five dates would be a trading day with no measurement file - which `#012`'s
  four-case matrix reads as "missing file, state unknown, refuse the dead zone". A false alarm:
  the file would never have been published rather than lost.

  All five dates had passed, so one download settled it. `combineoi_26082026.zip` exists, parses,
  and carries 211 rows for 26 Aug 2026 - a clearing holiday that was a trading day. So the
  calendar needs one axis, not two.

  **This rests on one observation of five dates, and on one of the two files.** A systematic
  non-publication would have shown up here, which is why I am willing to act on it, but it is
  n=1 and the entry says so rather than stating a rule. The ban list half is untested; the
  reason I expect it to hold is that `fo_secban` is served from `/archives/fo/sec_ban/` - the
  F&O segment, not the clearing corporation - and the segment was open that day. That is
  reasoning, not a file.

- **6. Twenty October closes.**

  On 6 Nov the date was `UNKNOWN`: no ban list, and I had wrongly concluded from a 404 that it
  was a holiday and written that into `docs/READING.md` and a commit. The circular settles it -
  item 12, Dussehra - so the walk across it is now a deduction from a primary source rather than
  an inference from a failed download. The two situations are worth keeping side by side: I had
  a belief and acted on it; Chintamani had a belief about the same date and refused to let the
  engine act on it until the file was in the repo.

- **Decision:** the trading calendar is loaded from `config/calendar_2026.csv`, generated from
  NSE circular NSE/FAOP/71777 with its checksum recorded, carrying one source per row and a
  required `year_covered` boundary. A date has four states, with `SPECIAL_SESSION` separate from
  `TRADING` so that a special session's data is accepted while chaining through it refuses until
  verified. Clearing holidays are recorded as a finding and not modelled. `score_bans.py` asks
  the calendar and no longer infers; where the next trading day's ban list is absent it reports
  the day as unscored rather than scoring against a later list.

- **Why:** the engine's answer is dated, so every operation that moves between dates has to be
  a fact rather than a guess. Inferring the calendar from which files exist makes a missing file
  indistinguishable from a holiday, and that difference decides which day's published answer a
  forecast is scored against.

- **Evidence:** hiding `fo_secban_15102026.csv` made the old script score 14 Oct against 16 Oct
  and still report 1502 of 1502 with exit 0. With the calendar, the same removal drops the day
  explicitly and the total falls to 1289 of 1289 - 213 fewer, exactly the one measurement day,
  named with its reason. The two holiday lists differ by five dates, and
  `combineoi_26082026.zip` (21,000 bytes, 211 rows) shows the MWPL file is published on a
  clearing holiday. 41 store and calendar tests; suite 132 to 173.

- **Alternatives rejected:** a flag on `TRADING` for the special session, which answers the
  chaining question by default; inferring trading days from file presence, which is the bug;
  a hand-typed holiday list, which cannot be verified and whose typos are silent; and modelling
  the clearing calendar as a second axis, which the 26 Aug file shows is unnecessary.

- **Outcome:** accepted, 7 Nov 2026. One thing deliberately left open and failing closed: the
  chaining of Sun 8 Nov, which Monday's run will refuse until observed. Also open: the ban-list
  half of the clearing question, and whether NSE amends the 2026 circular.

### #013 addendum: Sunday 8 Nov chains, 9 Nov 2026
<!-- Authorship. Claude ran the check against the five files and pointed out the state the
     calendar was missing. Accepting the conclusion, requiring the verdict to be sourced to the
     files rather than to a circular, and building the missing state before it is needed are
     mine. -->

- **The question point 3 left open is closed: the Muhurat session is a link in the chain.**
  Friday 6 Nov -> Sunday 8 Nov -> Monday 9 Nov. Monday's previous trading day is Sunday, and
  Sunday's is Friday.

- **The test point 3 planned did not discriminate, and I am recording that rather than quietly
  swapping it.** The plan was to see whether Monday's ban list carried Sunday's state forward.
  But the three lists are identical - KAYNES alone on 6, 8 and 9 Nov - and with no transition
  over the weekend, "Sunday chains" and "Sunday is skipped" predict exactly the same lists. They
  are consistent with chaining and are not the evidence for it.

- **The evidence is that NSE ran a full end-of-day cycle on Sunday:**
  - `combineoi_08112026.zip` and `fo_secban_08112026.csv` exist, and both are dated
    `08-NOV-2026` inside, not only in the file name;
  - FutEq OI differs from Friday's on 218 of 218 scrips, same scrip set, so Sunday was measured
    rather than copied; MWPL is unchanged on all of them;
  - "Limit for Next Day" equals floor(0.95 x MWPL - FutEq OI) on 217 of 217 scrips, computed
    from Sunday's OI, with KAYNES on "No Fresh Positions".

  A day whose close sets the next day's limits is, by definition, the previous day for the next
  one. One wording correction from the summary I first agreed: the file never names the date its
  "Limit for Next Day" applies to, so "declared for 9 Nov" was an inference from the calendar,
  not something the file says. The calendar row records what the file shows.

- **How it is recorded.** Not as a test argument, which is what point 3 said and which would
  have left the fact living nowhere the pipeline reads. It is a meta row in
  `config/calendar_2026.csv`, the same pattern as `year_covered`:

      chaining_verified,special_session,2026-11-08,observed 9 Nov 2026 (not a circular): ...

  Its source names both files with their full sha256 and the three facts above. **It must be
  distinguishable from the circular-sourced rows, and the loader enforces that**: a verdict row
  whose source does not begin `observed` and carry a sha256 is refused. A finding from data and
  a line from a circular are different kinds of authority, and the file now says which is which.
  A test checks that the two checksums the row quotes are the ones `docs/READING.md` records for
  those files, so the row cannot drift from the table.

- **The gap, closed before it is needed.** Until today the calendar could say a special session
  was unverified (refuse) or verified (stop on it). It could not say "verified, and it does
  **not** chain" - a session whose files are real but which the next day's state skips over. No
  date needs that today. But the first time one does, the only way to express it would have
  been to edit the walk under deadline, which is how a rule gets bent to fit the day. So the
  state exists now, the same way `NoPriorDay` was decided before the first run needed it: a
  `chaining_excluded` row, same source rule, which stores the session's files and steps over it
  like a holiday. A session cannot be both; that is refused rather than resolved by precedence.

- **What changes downstream.** Row 6 on Monday now needs **Sunday's** book as yesterday.
  Friday's book handed in on Monday is refused as stale - before today it was refused for a
  different reason (chain unverified). A test pins both halves.

- **Evidence:** the five files and checksums are in `docs/READING.md`. 9 new tests; three old
  ones now strip the verdict row to reproduce the pre-9-Nov state, since the real calendar no
  longer refuses. Five mutations, all caught: an excluded session treated as unverified, an
  excluded session treated as a link, the loader ignoring verdict rows, the loader accepting any
  source, and one checksum digit changed in the row. Suite 342 to 351.

- **Still open:** this is one special session observed once. It says nothing about a Muhurat
  session in another year, which gets its own row from its own files or refuses.

## #014: Expiry in the ban-period baseline, 7 Nov 2026
<!-- Authorship. The rule, the physical-settlement reasoning and all seven predicted outcomes
     are mine, worked out on 7 Nov when Claude's expiry demonstration showed the baseline
     crashes on every expiry day. Claude found the NSE FAQ answer that confirms it, and found
     that the FAQ's wording sits one day earlier than my rule triggers - which is the open
     question at the end. -->

- **1. The rule.** When building the baseline for the ban-period check, a contract whose expiry
  is **before** today's trade date contributes zero delta. A contract expiring today, or later,
  is valued normally at today's NSE delta factor.

- **2. Why.** Indian stock derivatives are physically settled. At expiry an in-the-money
  position stops being an F&O position and becomes a delivery obligation in the cash market,
  and an out-of-the-money option expires worthless. Either way its F&O delta is gone the next
  day, which is why NSE publishes no factor for it.

  And the disappearance is **passive**. Para 5.3.2 restrains changes the holder causes; the
  holder did not trade to make an expired contract vanish, the calendar did. So it belongs in
  the passive part of the day's change, which is never a breach, and treating the contract as
  zero in the baseline puts it there.

  **NSE says the same thing, in the same word.** NSE Clearing FAQ question 14, updated
  13 Oct 2025: *"Increase in FutEq open interest for a stock in ban on account of expiry of near
  month positions will be considered as a passive breach and shall not be considered as a
  violation for levy of penalty on expiry day."* I derived the rule from physical settlement and
  from 5.3.2's wording before reading that answer, which is in a document I had already summarised
  on 30 Oct and had not connected to this problem.

- **3. Where it goes, and where it does not.** The filtering happens where the baseline is
  built, not inside `DeltaFactors.factor()`. Refusing a missing factor is correct everywhere
  else - it normally means a position in a contract NSE did not price, which needs a person.
  Expiry is the one case where the absence is expected, so it is handled before the lookup
  rather than by weakening the lookup. `book.live_on()` is the selection; it decides nothing.

- **4. Read the contract's `expiry` field, never a computed "last Thursday".** NSE moves an
  expiry earlier when it would fall on a holiday. My own worked example used 24 Nov 2026 as the
  November expiry and the verified calendar refused it: 24 Nov is Guru Nanak Jayanti
  (NSE/FAOP/71777), and the last Thursday is the 26th. A rule that computed the date would have
  to know that; reading the field does not.

  Weekends need no special handling either. A contract expiring on a Friday has
  `expiry < Monday`, so Monday's comparison drops it. The calendar decides which day is
  yesterday; the expiry field decides whether the contract still counts.

- **5. What it implies, including one consequence worth saying out loud.** Rolling **before or
  on** expiry is permitted, because the old contract is still in the baseline, so closing it and
  opening the same size in the next month leaves today's delta equal to the baseline.
  Re-entering **after** expiry is a breach, because the baseline is zero and the new contract is
  a position created from nothing - which is what "no fresh positions" means. An entirely
  expired book gives a baseline of zero, so anything held the next day is a breach. Short
  positions behave identically; the band is about delta moving away from zero in either
  direction, not about sign.

- **6. Expiry alone can never cause a breach, and that needed proving.** Zeroing an expired
  contract shrinks the baseline, which **tightens** the band, so it is not obvious that the
  tightening cannot fail by itself. It cannot: with no trading, today's holdings are yesterday's
  minus whatever expired, and the baseline drops exactly the same contracts and values the
  survivors at the same factors - so today's delta equals the baseline exactly.

  This holds **only** because the baseline zeroes expired contracts. Valuing them at yesterday's
  factor instead would leave today short of the baseline on a long book and over it on a short
  one, and the expiry would read as the holder's doing. Tested across five holdings shapes,
  including ones where the expiry makes the net delta *rise* - which is precisely the case FAQ
  14 is answering.

- **7. RESOLVED, 8 Nov: `expiry < today` is right, and the expiry day itself is confirmed.**

  FAQ 14 scopes its relief to "on expiry day" while this rule triggers the day after, so the
  threshold turned on a fact about NSE's end-of-day position rather than about the circular:
  does an expiring contract still carry open interest at its own expiry-day close? If not, the
  EoD position on expiry day would already exclude it while yesterday's included it, the
  baseline would have to zero it a day earlier (`expiry <= today`), and rolling on expiry day
  would become a breach instead of being permitted.

  It does. From `BhavCopy_NSE_FO_..._20261027`, the October monthly expiry:

      contracts expiring 27 Oct, in the 27 Oct file : 16,961
      of which open interest > 0                    : 13,590
      total open interest across them               : 7,304,736,812

  So the expiring contract is in the end-of-day position on its own expiry day, the strict
  `expiry < today` is correct, and case 5's roll on expiry day is permitted. Confirmed for the
  day after as well: nothing expiring on or before 27 Oct appears in the 29 or 30 Oct bhavcopy,
  or in `Contract_Delta_30102026.csv`.

- **8. The expiry calendar is not what either of us assumed.** Claude first sent me to the
  29 Oct bhavcopy on the assumption of a last-Thursday expiry - the twenty-year Indian
  convention, and no longer true, because SEBI moved expiry days in 2025. That file contains
  **no contract expiring that day**, so it answered nothing.

  The real pattern, read out of the files rather than assumed: **expiry is Tuesday, and moves
  EARLIER to the Monday when that Tuesday is a holiday.**

      2026-11-23  Monday     because Tue 24 Nov is Guru Nanak Jayanti
      2026-12-29  Tuesday    Wed 30 Dec is a trading day, so no move
      2027-01-25  Monday     because Tue 26 Jan is Republic Day

  Two of three monthlies moved. A computed "last Tuesday" would be wrong twice in three months,
  and wrong in the direction a calculation never guesses, because the shift is earlier rather
  than later. **That is the real argument for decision 4** - read the contract's own `expiry`
  field - and it is a good deal stronger than the one first recorded here, which rested on my
  own slip in a worked example.

  Consequence for the fixtures: `tests/test_expiry.py` and the Table 2 fixture were built on
  29 Oct and 26 Nov, neither of which is an expiry date at all. Corrected to 27 Oct and 23 Nov,
  which are. The arithmetic and the verdicts never depended on it, the positions being
  synthetic, but a fixture that implies it is realistic should use dates that exist.

- **Decision:** a contract expired before today contributes zero to the ban-period baseline;
  one expiring today or later is valued at today's factor. Filtered in the caller, not in the
  factor lookup. Read from the contract's own `expiry` field.

- **Why:** the delta genuinely disappears at expiry under physical settlement, and it
  disappears without the holder acting, so it is passive and a passive change is never a breach.

- **Evidence:** NSE Clearing FAQ 14 calls an expiry-driven increase during a ban a "passive
  breach" carrying no penalty. `Contract_Delta_30102026.csv` lists no contract expiring before
  30 Oct, earliest 3 Nov, so a lookup for an expired contract refuses - which is what crashed.
  The 30 Oct bhavcopy likewise carries zero rows for any expiry on or before 29 Oct. Sixteen
  tests in `tests/test_expiry.py`, covering all seven predicted outcomes and the
  cannot-breach-alone property across five holdings shapes.

- **Alternatives rejected:** defaulting a missing factor to 1.0, which would silently treat an
  unpriced option as a futures position and weaken a check that is correct everywhere else;
  valuing an expired contract at yesterday's factor, which breaks the cannot-breach-alone
  property; and computing the expiry date rather than reading it, which my own November example
  showed to be wrong.

- **Outcome:** accepted 7 Nov 2026 and closed 8 Nov, the expiry-day scope settled by the
  27 Oct bhavcopy. `check_ban_period_reduction()` is still unwritten; this is the rule it
  will apply. One thing left open and logged in `docs/doubts.md`:
  `Contract_Delta_30102026.csv` lists Thursday expiries - 5, 12, 19 and 26 Nov, 14,076
  contracts on the 26th - that neither the 29 nor the 30 Oct bhavcopy contains. Two NSE
  files a day apart disagreeing about the contract universe, with no explanation yet.

## #015: A flat day is a marker row, never an absence, 8 Nov 2026
<!-- Authorship. The marker-row design, the reasoning for trusting the file over the filename
     or the caller, and all four refusals are mine. Claude found the failure by running my
     first draft of check_ban_period_reduction() against a missing file, walked the shape of
     the fix, and built PropBook.flat() and the loader support. -->

- **The failure.** My first `check_ban_period_reduction()` took `today: PropBook | None` and
  `yesterday: PropBook | None`, with `None` meaning "verified, nothing held". The natural way to
  fetch a book is `books.get(day)`, which also returns `None` when the file never arrived. Run
  against the real day-5 breach with today's file missing:

      permitted=True  baseline=250  today=0  reason='held or reduced toward zero'

  The breach vanished: every holder looked as though they had closed out. A missing yesterday
  failed the other way, flagging an unchanged book as a fresh position. The docstring said
  "the caller must never pass None for a missing file", which was a type that could not say
  "unknown", guarded by prose - the same shape as `was_in_ban_yesterday: bool` in #011.

- **Three conditions, three representations.**

      positions were held          PropBook([...])
      verified: nothing was held   PropBook.flat(trade_date)
      the file never arrived       no PropBook at all

  `PropBook([])` still refuses, because an empty list is what a missing file produces by
  accident. A flat book can only be built by saying so, with a date; the constructor's name is
  the assertion. With non-optional parameters the caller's lookup becomes `books[day]`, and a
  missing day raises `KeyError` - the dictionary access is the guard and nobody has to remember
  anything.

- **Where the flat day comes from: a marker row in the file itself.**

      2026-10-30,,,FLAT,,,,

  Not the filename, because filenames get renamed and copied - `combineoi_13102026 (1).zip`
  broke the parser that way. Not a date the caller states, because then nothing in the file can
  contradict a wrong date. A marker row makes the file describe itself, the same way the ban list
  carries its date in its own heading and the transition diff trusted that heading over the
  filename. And a FLAT row can only be written on purpose, where an empty or missing file can
  happen by accident.

- **The four refusals.** A FLAT row beside position rows for the same date - the file
  contradicts itself, so neither statement can be trusted. A second FLAT row for one date. A
  FLAT row with any field other than the date filled - overloading the `instrument` column is
  safe only because of this, since it stops a half-written position row carrying FLAT in the
  wrong column from passing as "nothing was held". And a file with a header and no rows, which
  is what a truncated write looks like.

- **What it fixes beyond the missing file.** Every book now carries a date, including a flat
  one, so the check can always verify `calendar.previous_trading_day(today) ==
  yesterday.trade_date`. Under `None` that comparison was impossible on exactly the days it
  mattered. The calendar also brings the Muhurat refusal with it: `previous_trading_day()`
  raises through 8 Nov 2026 until the chaining is verified (#013), so the prop book fails closed
  there without any code of its own.

  That check closes a second hole found in the same review: my draft compared 21 Oct against a
  14 Oct book without objecting, which is `score_bans.py`'s "next file on disk" bug moved into
  the prop book.

- **Decision:** a verified flat day is `PropBook.flat(date)`, loaded only from a FLAT marker row
  whose other fields are blank. `check_ban_period_reduction()` takes non-optional books and the
  trading calendar, and verifies yesterday is the previous trading day.

- **Alternatives rejected:** `None` for flat, which is the failure; the filename as the date
  source; a caller-stated date; a separate `FlatDay` type, which would make every consumer
  handle two types where one empty book iterates as nothing.

- **Outcome:** accepted, 8 Nov 2026. `PropBook.flat()` and the loader support are in, with 15
  tests. **Format note, later the same day:** a `tm` column was added to the positions file
  (#016 addendum), so the marker row shown above, `2026-10-30,,,FLAT,,,,`, now has nine
  columns - the date, a blank `tm`, and FLAT under `instrument`. The rule is unchanged: the date
  and FLAT, every other field blank, `tm` included. The signature change and both date checks belong to `check_ban_period_reduction()`,
  which is not yet in the repo.

## #016: Entity-level position limits, SPEC row 7, 8 Nov 2026
<!-- Authorship. All five decisions are mine, made on 8 Nov from the source text of SEBI
     2025/79 para 5.8, the Master Circular clauses it recalibrates, and NSE Clearing FAQ
     questions 15 and 16, which Claude laid out before I decided anything. Claude found the
     FAQ 15 error and the doubling of the Cat II limits in the history; the two consequences
     at the end are Claude's, put to me as questions. -->

The limits are in para 5.8.1, as a share of MWPL for futures and options combined on one
underlying: Client/NRI 10%; TM proprietary 20%; TM proprietary plus clients, FPI Category I and
mutual funds 30%; FPI Category II other than the sub-category of individuals, family offices and
corporates 20%; that sub-category 10%. `config/rules.yaml` already carried all seven keys.

- **1. FPI Category II is two categories and never one.** `FPI_CAT_II_IFC` at 10% and
  `FPI_CAT_II_OTHER` at 20%, with no bare Cat II member.

  The trap is sharper than "collapsing Cat II into one number". NSE's own Clearing FAQ,
  question 15, summarises the split as individuals versus "non-individuals". Under SEBI a Cat II
  corporate or family office belongs with individuals at 10%; under the FAQ's wording it is a
  non-individual at 20% - double. A Cat II holder can therefore only be categorised through
  `Category.for_fpi_cat_ii()`, which puts corporates and family offices with individuals and
  refuses an unrecognised sub-category instead of defaulting, since the only available default
  is the lenient 20%. A regression test pins it. Logged in `docs/doubts.md` entry 8.

  The FAQ answered two of my questions correctly this week - Q14 on expiry and Q16 on the
  penalty - and is wrong here. Near-primary is not primary.

- **2. The measure: net within each UCC, gross-added across an entity's UCCs, in shares.**
  Para 5.8 sets percentages and never says how a holder's position is counted, so this is an
  inference, recorded as one, from four places that all point the same way:

  * para 5.1.1 measures participants' OI as **net** delta-adjusted positions at portfolio level;
  * para 5.1.2 nets within a UCC and **gross-adds across** UCCs;
  * Master Circular cl 3.3.2.2.1, the customer-level clause 5.8.1 replaces, limited the **gross**
    open position across all contracts on a stock;
  * the FPI monitoring clause stock derivatives import (cl 4.3.3.2 into 1.3.3.2.3) computes limits
    on a **gross basis at the level of the FPI**.

  It is also the cautious direction: the sum of each UCC's absolute net is never less than the
  entity's net, so if the inference is wrong it over-reports rather than hides. A long UCC and a
  short UCC of the same entity do not cancel - the same spirit as the per-UCC ban-period check in
  SPEC row 6.

- **3. The function aggregates, not the caller.** SPEC row 7's original signature,
  `check_entity_limit(category, futeq_oi, mwpl)`, took one number, so the caller summed. But a
  trading member faces two limits on two different totals - its proprietary book against 20%,
  and its proprietary book plus all its clients against 30% - and a function given one number
  cannot know which total it was handed. So it returns one check per (entity, scrip, limit), a TM
  gets two, and the signature changes. `SPEC.md` row 7 is updated.

- **4. An MWPL cut that pushes an unchanged position over the limit is reported as over the
  limit, with cause = passive.** Whether it is exempt from penalty is unresolved: Master Circular
  cl 4.3.3.4 imports the index rule that a breach caused by falling market OI is "passive" and not
  a violation, but that rule is written about OI, not about MWPL, which is what moves a stock
  limit. Reporting it with its cause hides nothing while the exemption stays open - `doubts.md`
  entry 9.

- **5. Every check is returned, carrying `excess_shares`; the penalty amount is a separate
  step.** FAQ question 16 charges the entity-limit penalty on the "excess quantity over the
  allowed quantity", valued at the cash-market close: 1% of that value or Rs 1 lakh, whichever is
  lower, with a Rs 5,000 minimum, per entity per stock per day. So the excess in shares is what the
  report has to carry. Returning every check, not only breaches, is the same reason
  `reconcile()` and `check_ban_period_reduction()` do: "nothing checked" must not look like
  "everything passed".

  The same three figures appear in `rules.yaml` against the **ban-period** `penalty_rate`, which
  is marked unverified. Same numbers, different rule; not assumed to be the same thing.

- **The history, because it changes the numbers.** The Master Circular clauses 5.8.1 recalibrates
  (3.3.2.3 to 3.3.2.5) had brokers, FPI Cat I and MFs at 20%, Cat II other at 10%, and the Cat II
  individual / family-office / corporate group at 5%. The 2025 circular doubled both Cat II
  limits. Anything written before October 2025 gives half the current figure.

- **Out of scope: para 5.8.1.6.** A joint exchange SOP to watch concentrated positions of top
  entities at delta and notional level. Surveillance, not a limit - no threshold to test. Kept as
  a v0.2 idea, since the per-entity FutEq positions already exist. `doubts.md` entry 10.

- **Two consequences, still open and both mine to answer before the function is written.**

  * Decision 3 needs reference data that does not exist yet. "Proprietary plus clients" needs to
    know which UCCs are a TM's clients, so the date-effective `ucc -> category` table needs a
    trading-member column. And underneath it: does an FPI or a mutual fund that trades through a
    TM count as one of its "clients" for the 30%?
  * Decision 4 needs yesterday. "Unchanged or reduced, and MWPL fell" compares two days, so - like
    row 6 - the function takes yesterday's position and yesterday's MWPL as well.

- **Decision:** the five above. `sentinel.entities.Category` is built, with the two Cat II members
  and the FAQ regression test. `check_entity_limit()` is not yet written.

- **Alternatives rejected:** one Cat II member with an "is individual" flag, which is the FAQ's
  error in a different shape; netting across an entity's UCCs, which is not what any of the four
  clauses describes and is the lenient direction; the caller aggregating, which cannot serve a
  TM's two limits; silently exempting MWPL-driven breaches, which would decide an open question by
  omission.

- **Outcome:** accepted, 8 Nov 2026. The function waits on the two consequences above.

### #016 addendum: the aggregation units and the cause rule, 8 Nov 2026
<!-- Authorship. A, B, 1a, 1b and the revised citation are mine, answered on 8 Nov to questions
     Claude raised from the source text. The (tm, ucc) key and the sign-flip edge case are mine;
     Claude added the sub_category check that holds decision 1 at the table. -->

- **1a. A broker's "clients" are only CLIENT/NRI accounts.** Master Circular cl 1.3.3.3, imported
  for stock derivatives by cl 4.3.3.3, says that for position-limit monitoring mutual funds are
  treated as trading members, the same way registered FPIs are. So an FPI or MF that trades
  through a broker is not inside that broker's book: each is a top-level holder with its own limit.
  The three holders in para 5.8.1.3 share a percentage, not a pool. Recorded as an inference - the
  text never defines "client", it gets there by treating FPIs and MFs as TMs.

- **1b. A mutual fund is its own level, with its schemes as its accounts.** The same clause treats
  MF schemes as clients, and Annexure 1 of 2025/79 computes index-futures limits gross at the level
  of the MF. Whether each scheme also faces the client limit is open - `doubts.md` entry 11.

- **Decision 2's fourth citation is contradicted, and the rule stands.** I cited the FPI monitoring
  clause's "gross basis at the level of FPI". Annexure 1 of the same 2025 circular restates the
  index-futures rule as gross at the level of the MF but **net** at the level of the FPI, client,
  MF sub-scheme and proprietary position. Two caveats: that is an index-futures, gross-notional
  regime rather than single-stock FutEq; and "net at the level of the FPI" may mean netting within
  one holder, which is my rule. If it does apply to single stocks, gross-adding across an FPI's
  sub-accounts reports at least the true figure, so the error would be an overstatement - the safe
  direction. The rule keeps three supporting citations and the direction argument; it no longer
  claims the fourth cleanly. `doubts.md` entry 12.

- **A. Two date-effective tables.** `holders (effective_from, holder_id, category, sub_category)`
  and `accounts (effective_from, tm, ucc, holder_id, is_proprietary)`.

  * Accounts are keyed on **(tm, ucc)**, not ucc, because a UCC is a code a trading member assigns
    and the same string can exist under two brokers.
  * The trading member belongs to the **account**, not the holder. A client can hold UCCs at two
    brokers: the client's own 10% gross-adds both, while each broker's 30% counts only the UCC
    registered under it.
  * The aggregates: a holder's own limit spans all its accounts across every TM; a TM's 20% is its
    proprietary accounts; a TM's 30% is those plus CLIENT/NRI accounts registered under it.
  * Cat II holders carry a sub_category and the loader refuses a row where it disagrees with the
    category, so a corporate cannot be typed in as `fpi_cat_2_other`. That holds decision 1 at the
    table rather than only in code.
  * Invariants checked per date: every account's holder exists; `is_proprietary` agrees with the
    holder being `tm_proprietary`; and a proprietary account's `holder_id` equals its `tm`.
  * **A trading member's `holder_id` is its member code - a convention, enforced.** Review on 8 Nov
    found that a proprietary account registered under TMA but owned by TMB loaded without error, so
    TMA's 20% would have been computed on positions TMA does not own. Nothing linked a TM's member
    code in the accounts table to its row in the holders table. NSE's member code already identifies
    a TM uniquely, so it serves as the holder id; a separate `tm` column on holders would be a second
    copy of the same fact, blank on nearly every row, needing its own filled-exactly-when rule, and
    able to disagree with the first. The same reasoning kept delta out of `Position` and the category
    out of the accounts table. A convention stated only in prose is the risk, so the loader refuses
    any proprietary account whose `holder_id` is not its `tm`, naming both. That also makes a TM's
    proprietary book single-owned by construction, which replaced a separate two-owners check.

- **B. The cause of a breach uses row 6's baseline.** For one holder and scrip,

      G = sum over the holder's UCCs of |net FutEq of that UCC|

  which is decision 2's gross measure. **ACTIVE** if G at today's holdings exceeds G at yesterday's
  live holdings, both at today's factors; otherwise **PASSIVE**. Comparing G at constant factors
  isolates what the change in holdings did, exactly as row 6's active part does.

  "Passive" therefore covers two mechanisms, not one: an MWPL cut, and FutEq rising with unchanged
  holdings because option factors moved - row 6's 21 Oct, up 200 shares with no trade. Yesterday's
  MWPL only names which mechanism it was, in the reason string. So a missing MWPL file makes the
  reason less specific; it never makes the cause unknown.

  **The sign-flip edge case, recorded deliberately.** A UCC that goes from +100 to -100, or a holder
  that moves exposure from a long UCC to a short one, has really traded, but G is unchanged, so the
  cause is not ACTIVE. That is correct for the question G answers - did the holdings change add to
  the gross position - and it means PASSIVE does not mean "did not trade".

- **2 (revised). Yesterday is `PropBook | NoPriorDay`.** A newly listed scrip is not a gap:
  yesterday's book is the whole book and simply holds nothing in that scrip. Only the first run
  has no prior day, and that is written deliberately as `NoPriorDay`, the same lesson as
  `PropBook.flat()` in #015. The verdict is always computed; the cause is ACTIVE, PASSIVE or a
  stated UNKNOWN, and is None exactly when the check is permitted, enforced in `__post_init__`.

- **Outcome of the addendum:** the reference tables are built in `sentinel.entities`, with 22 tests.
  `Position` then had a `ucc` field and no `tm`, so a book could not tell the same UCC at two
  brokers apart - and my `check_ban_period_reduction()` keyed on `(ucc, isin)`, so it would have
  merged two brokers' clients who shared a code into one check. Fixed the same day: `Position`
  carries `tm`, the account is `(tm, ucc)`, `PropBook.uccs` and `for_ucc()` are removed because
  a UCC alone answers a question with no answer, and row 6 is keyed on `(tm, ucc, isin)`. A test
  puts C001 at two brokers, one opening a fresh position and one holding, and asserts the breach
  lands on the right client.

### #016 addendum 2: how the runner records row 7, 12 Nov 2026
<!-- Authorship. The three answers are mine, given on 12 Nov to three gaps Claude found when it
     checked my first answer against store.py and runner.py. Claude added the RefusalStage.ROW7
     plumbing, the old-store guard, and the cross-table check in record_row7(). -->

My first answer was that an unknown account is a whole-stage row 7 refusal in the `refusal`
table, inside the day's transaction, like row 6's. It is not recorded in `run_log`, because
`run_log` holds the outcome of the whole run. Row 7 stopping does not make the ban forecast,
reconciliation or row 6 wrong, so the run still ends COMPLETED. The report shows row 7 as
"Refused" with the reason, never as zero breaches. That answer had three gaps.

- **1. A scrip with no MWPL: one refusal per scrip, and the holders it affected go in row 7's
  own table.** The refusal is `(date, ROW7, isin)` with a reason such as "no MWPL in today's
  combineoi; 2 checks not made". I chose one per scrip because the cause, no MWPL, is a fact
  about the stock, not about any holder: one cause, one row, and it fits the table's existing key
  `(trade_date, stage, subject)`. With the ISIN as subject and one refusal per holder, my own
  no-MWPL test would have broken it: H1's client check and TMA's 30% both fall on scrip Y, the
  second insert would collide, and the whole day would roll back.

  I rejected a subject like `holder|isin|limit`, because it packs three fields into one string,
  a key that has to be parsed later. The split instead: the `refusal` table says what could not
  be done and why; `row7_not_checked` holds each `NotChecked(holder, isin, limit_key, reason)`
  beside the checks in `row7_check`, and says who it affected. The report says the scrip was
  refused and why, and lists the holders from row 7's table.

- **2. NoPriorDay is declared, never inferred.** The runner must not infer a first run from a
  missing book: that is the same mistake as inferring a holiday from a missing file. So the book
  gets a declared start date in config, and:

  | Situation | Result |
  |---|---|
  | D is the declared start date | `NoPriorDay`, reason "first day of the book"; causes are UNKNOWN |
  | D is later, and yesterday's book is missing | row 7 refused: "no prop book for D-1" |
  | D is earlier than the start date | row 7 refused: "before the book's start date" |

  I rejected inferring it from "no earlier date in the file", because a truncated file would look
  exactly like a first run and every cause would quietly become UNKNOWN. A declared date is a
  statement someone made on purpose, like the FLAT marker (#015).

- **3. Two failure points, two reasons.** `ReferenceDataError` is raised both by
  `load_reference()` for a malformed holders or accounts file and by `check_entity_limit()` for
  a position in an unknown account. The runner catches it in two separate places, so the reason
  says which it was: "reference data could not be loaded: [message]" and "position in unknown
  account: [message]". Both are whole-stage row 7 refusals with an empty subject, and the run
  still completes. Nothing else is caught: any other exception is a real failure.

- **Plumbing these needed.**
  * `RefusalStage.ROW7`, and `'row7'` in the `refusal` table's stage CHECK. The schema is
    CREATE TABLE IF NOT EXISTS, so an older store keeps its old CHECK and its first row 7 refusal
    would fail mid-transaction, rolling the day back. Such a store is refused when it is opened,
    the same remedy as the REAL-column guard: move it aside and re-run its days.
  * `record_row7()` refuses a (holder, scrip, limit) already stored in the *other* table. Each
    table's own re-run rule cannot see this: a re-run where a scrip lost its MWPL would add a row
    to `row7_not_checked` and leave the old one in `row7_check`, so the day would say both.
  * `cause` is NULL in `row7_check` exactly on a pass, enforced by a CHECK. That NULL means "no
    breach to explain", not a missing value, so decision 5 of #019 holds.

- **Outcome.** Accepted, 12 Nov 2026. `check_entity_limit()` landed in 8390691 with 20 tests;
  its mutation check killed 8 of 8 mutants, including a Cat II corporate given FAQ 15's 20%. The
  refusal stage and its guard are in 5738320. The two row 7 tables, their writer and reader are
  built with 8 store tests. Still to do: the book start date in config, and the runner and report
  wiring.

- **Point 2's date, declared 12 Nov 2026: 1 Oct 2025.** It is the first day of the 2025/79
  regime and of the replay window (#020), so a book built for the replay starts where the replay
  does. It lives in `config/book.yaml`, not `rules.yaml`, because it is a project choice with no
  circular: the rules loader would report it as an unverified rule on every run. It is
  overridable the way `RunPaths` is, through `RunPaths.book_config`, so the synthetic tests can
  declare 12 Oct 2026 as their own start. The loader refuses a missing file, a misspelt key, a
  quoted or timestamped date, a blank reason, and a start the calendar does not call a trading
  day, since the runner would never see that date and would refuse every later one.

## #017: SAIL's release as a second fixture window, 9 Nov 2026
<!-- Authorship. What to assert - held on 3 and 4 Nov, released for 6 Nov, kept out on 6 Nov -
     and that both in-band cases belong in CI on one stock, are mine. Claude read "held on 3 and
     4 Nov" as the 3 and 4 Nov closes (the 4 Nov close is the 80.51% one), added the 2 Nov close
     since its seed was in the fixture anyway, chose the layout below, wrote the builder and the
     tests, and ran the mutations. -->

- **Decision:** SAIL's 2 to 6 Nov closes are a separate fixture directory,
  `tests/fixtures/sail_release/`, with tests in their own section of `tests/test_transitions.py`.
  The next session comes from the calendar, not from the next file in the folder. The builder,
  `scripts/build_sail_fixture.py`, is committed.
- **Why separate:** the first window's tests count exactly 51 scrip-days, 7 transitions and 15
  ban lists, and require both kinds of in-band control on every day. SAIL-only rows dropped into
  the same files would break those counts rather than extend them, and the fix would have been
  to loosen the tests that make the first window's claim. A second directory keeps both claims
  exact.
- **Why the calendar:** the 6 Nov close is answered by Sunday 8 Nov's list, because the Muhurat
  session chains (#013 addendum). "The next file on disk" is the bug #013 was written for.
  This needs one more ban list than "3 to 6 Nov" suggests at each end: 2 Nov is the seed for
  the first close, and 8 Nov is the answer for the last one. Both are copied byte for byte.
- **Why a committed builder:** the first fixture set's `SOURCES.md` says to "regenerate with the
  builder recorded in DECISIONS.md", and no builder is recorded there. This one is a script in
  the repo, it copies NSE's strings rather than round-tripping them through floats, and rerunning
  it reproduces the fixture byte for byte.
- **Evidence:** 8 tests; suite 351 to 359. Five mutations, all caught: a single line at 95%
  (fails the 2, 3 and 4 Nov closes), a single line at 80% (fails the 6 Nov close), the calendar
  saying Muhurat does not chain, SAIL added back to the 6 Nov list by hand, and one digit of a
  READING.md checksum changed. The first two are the point: each half of the band catches a
  different lazy engine, which is why both had to be fixtures.
- **Outcome:** accepted, 9 Nov 2026. Still open: the first fixture set has no builder in the repo.

## #018: v0.1 scope cut, 9 Nov 2026

- **What:** the pipeline runner moves into v0.1; row 7 (`check_entity_limit()`) moves to
  Week 3; the file watcher and the break workflow move to v1.0.
- **Why:** correctness work (calendar, Muhurat, expiry, flat days, keying) took precedence
  over features. v0.1 ships as an engine that runs a day, not a set of functions.
- **Evidence:** Week 2 as planned against what exists on 9 Nov:
  - D1 file and deadline watcher: not built.
  - D2 point-in-time store: done, with the calendar and ingest. The hash manifest is not:
    the checksum table in `docs/READING.md` is still pasted by hand.
  - D3 reconciliation of positions: partly. The prop book and row 6 are done; row 7 has its
    reference tables but not the check.
  - D4 break workflow: not built.
  - D5 pipeline runner: not built.

  The time went to work the plan did not have: the four-state calendar and Muhurat chaining
  (#013), the expiry rule (#014), the flat-day marker (#015), row 7's design and (tm, ucc)
  keying (#016), and SAIL's scoring and fixtures (#017).
- **Outcome:** accepted, 9 Nov 2026. Recorded in `PLAN.md` under Week 2. Row 7's design is
  complete, so only its implementation waits.

## #019: The pipeline runner, 9 Nov 2026

**What.** One command runs a trading day D end to end: ingest, check,
forecast D+1, reconcile, row 6, report.

1. **Per-consumer refusal.** Everything is framed from run date D.
   - Missing `combineoi_D`, or D unknown/unverified in the calendar:
     the whole run refuses.
   - Missing `fo_secban_D`: the forecast seed refuses in-band scrips
     only (#012); D's official state is stored as missing; D-1's
     forecast is reported unscored; row 6 refuses.
   - Missing positions or delta factors for D or the previous trading
     day: row 6 refuses; everything else runs.
2. **Why combineoi_D is required.** The store is keyed on ISIN; ban
   lists carry symbols, resolved only through the same day's combineoi
   (#011 Q2). An older mapping goes silently wrong on the day of a
   rename or reuse.
3. **Atomic per run.** All of D's results commit in one transaction,
   only after every stage finishes. A refusal is a stored result, not
   a failure. Inside run D's transaction the store enforces #011's
   timing: ban_state accepts D's official state and the next trading
   day's forecast, and nothing else.
4. **Run log, outside the transaction.** RUNNING before; COMPLETED,
   REFUSED or FAILED after. Columns: run_id, trade_date, started_at,
   finished_at, outcome, reason, input_checksums, code_version, dirty,
   rules_checksum, calendar_checksum, rules_status (the rules file's
   keys by state, {"assumed": [...], "unverified": [...]}, so the footer
   names the thresholds used on an assumption and the ones refused).
5. **Missing vs not run.** A missing input is a refusal record in the
   day's transaction. "Not run" is no COMPLETED row in the run log.
   A NULL alone means nothing.
6. **Stale RUNNING row.** With no lock held, mark it ABANDONED (time,
   superseding run_id) and start a new row. With the lock held, refuse.
7. **Uncommitted code.** Record commit plus dirty flag; the report
   footer says "not reproducible". README results come only from clean
   runs.
8. **Report rendered from the store** plus the run log, never from
   memory. Same store, same report; a crash after commit costs nothing.
   Order: refusals, flag disagreements, row 6 breaches, tomorrow's ban,
   watchlist, checks passed, audit footer.
9. **Watchlist is the 80–95% band**, with distance to the line that
   applies to each scrip. No new threshold.
10. **Residuals:** the report shows the count; min and max stay in the
    store.
11. **Re-runs:** identical inputs give identical results. A changed
    input refuses, naming the file and both checksums. Supersede and
    the stale-day cascade move to v1.0.
12. **No retries in the runner.** PLAN.md's "retries with backoff" is
    dropped: there is no downloader, and there will not be one,
    because NSE's terms of use prohibit automated collection (#010
    addendum). v1.0 adds an importer instead: I download each file by
    hand into `data/`, and the importer verifies its heading date and
    checksum. The runner reads `data/` either way, so it does not
    change.
13. **Unverified next trading day refuses only the forecast.** D itself is
    settled, so its official state, reconciliation, row 6 and D-1's score
    are still correct; only the forecast's target day is unknown. Recorded
    as a whole-stage FORECAST refusal (subject "").
    The store enforces it too: the ban-state guard consults the calendar
    only for forecast writes, so D's official state is stored either way.
14. **Unresolved banned symbol refuses the whole run.** Matches
    ingest.load_official_day: under-reporting a ban is the worst error to
    make quietly (#011 Q2), and one failure handled two ways in two code
    paths is worse than either choice.
15. **Excluded special session refuses the whole run.** Its official state
    is not a link in any chain, so storing it invites misuse as a seed.
    No date uses it yet; revisit if a real excluded session occurs.

**Why.** Every piece applies a rule already in the project: missing
inputs are stated, never inferred (#011, #015); nothing derived is
stored beside its inputs; results that cost money fail loudly.

**Evidence.** On 4 Nov, no prop book exists for 3 or 4 Nov, so row 6
refuses there: the per-consumer rule in a real case. ban_state.official
is nullable, so "missing" and "not run" are indistinguishable without
the refusal record and run log.

**Outcome.** Accepted, 9 Nov 2026. Store tables (run_log, measurement,
reconciliation, row6_check, refusal) built as plumbing; the runner
itself is mine, Tue 10 Nov.


## #020: The replay window, and what is cut for it, 11 Nov 2026
<!-- Authorship. The window, the reasons, the cuts and the rules.yaml approach are mine, written
     up from my 11 Nov notes. Claude checked the FutEq basis of the 1 Oct 2025 file, found that
     the calendar does not cover 2025, corrected the SPEC rows the index cut names (row 15 is not
     an index row, and I cut it separately), and filed this. -->

**What.** The replay covers every trading day from **1 Oct 2025** to now: option A of the three I
weighed. About 520 files, downloaded by hand one month at a time, newest first, each month
checked before the next is started. Cut to make room for it: the **live page** (automation 9b)
and **OTR**, since neither adds evidence; the **index-derivative rows**, SPEC 8, 9, 10, 13, 14
and 16, from Week 4; and **row 15**, intraday MWPL monitoring for single stocks, because it needs
intraday data and every file this project has is end of day. They go in the README as not
covered, and the time goes to the replay and row 7.

**Why.**
- It is the only window that can verify the MWPL reset calendar for all four quarters, not only
  October.
- It gives far more real transitions, in-band days and expiries than the current 15 sessions.
- It is the best chance of a real scrip closing exactly on 95% or 80%, which no real row has done.
- If it finds days where the engine disagrees with NSE, that is what the replay is for. I will
  record each one and why.
- 1 Oct 2025 is the right start, not earlier: it is the first day of the regime the project
  implements (2025/79 para 6 - the MWPL definition, ban-period position creation and entity
  limits all took effect that day), and FutEq OI was already the basis.

**Evidence.**
- **Archive depth,** checked by hand on 10 Nov: both daily files download for Fri 31 Jul 2026 and
  Wed 1 Oct 2025, so NSE's archive reaches at least the start of the window.
- **Timing,** by hand: five `combineoi` files (16, 19, 21, 22, 23 Oct 2026) in 2 minutes 3
  seconds, about 25 seconds a file. 508 files still to fetch is about 3.5 hours, spread over
  several sessions.
- **The FutEq basis on day one:** `combineoi_01102025.zip` has the same eight columns as today's,
  and its `Limit for Next Day` matches `0.95 x MWPL - FutEq OI` on 207 of 207 rows and the
  notional formula on 0. Checksums of all nine files in `docs/READING.md`.
- **The reset, so far:** MWPL changed for 158 of 213 scrips between 30 Sep and 1 Oct 2026 and on
  no other pair of days (READING.md). October is observed; January, April and July are not.

**Consequences.**
1. **The calendar must be extended to 2025 first.** `config/calendar_2026.csv` covers only the
   year whose NSE holiday circular it cites, so every date from 1 Oct to 31 Dec 2025 is UNKNOWN
   and the runner refuses it. It needs NSE's holiday circular for 2025, read and cited the same
   way as 2026's, before those 66 days can be replayed. Until then their checklist pages list
   every weekday and say so.
2. **`reset_calendar` stays `verified: null`,** with a note recording October as observed from
   the 30 Sep and 1 Oct files. The replay should let me observe January, April and July too.
3. **Downloads are tracked by `scripts/download_checklist.py`:** one page of links per month in
   `reports/downloads/` (gitignored), and a `check` that verifies a finished month - present,
   readable, dated as named, no stray copies - and records each file's size and sha256 in
   `docs/data_manifest.csv`. That manifest replaces hand-pasting rows into READING.md's table.
4. **Row 15 is cut on its own reason, not as an index row.** It is single-stock intraday MWPL
   monitoring - at least four random checks a session, for Additional Surveillance Margin - and
   it needs intraday positions, which no end-of-day file carries.

**Outcome.** Accepted, 11 Nov 2026. Downloads start with November 2026, newest first.

## #021: Week 3's order, and how each piece is done, 12 Nov 2026
<!-- Authorship. The decisions are mine, given on 12 Nov before any Week 3 code. The free-float
     source and manual route in 5 are Claude's answer to my question, not yet checked against
     SEBI 2025/79 para 5.2.3. -->

1. **Order.** Row 7 first, since it is fully designed (#016 and its addendum). Then deltas,
   FutEq OI, MWPL, the data-quality monitors, and the circular watcher.

2. **Row 7.** I write `check_entity_limit()` to #016 and its addendum: net within each account,
   gross across a holder's accounts, one check per holder, scrip and limit, the excess in shares,
   and the cause as ACTIVE, PASSIVE or UNKNOWN. How the runner records it is #016 addendum 2.

3. **Deltas: Path B.** I compute them with Black-76, using the convention in SURV70553
   Annexure 2, and measure the error against the one `Contract_Delta` file I have. Part of the
   result is whether that index-option convention holds for stock options (`SPEC.md` row 11,
   unverified). Claude writes the file reading and the comparison harness.

4. **FutEq OI, computed from open interest and my deltas.** It will be gross, because public
   files have no per-client positions, so it cannot match NSE exactly. The gap is the result,
   reported as such.

5. **MWPL: all 218.** I validate the formula on about 10 chosen stocks first, including some of
   the 55 whose MWPL did not move at the 1 Oct reset, then extend to the rest. I record the
   source of every free-float figure, report every mismatch grouped by cause, and list any stock
   I cannot compute as "not computed" with the reason.
   * Free float, `unverified`: each company's quarterly shareholding pattern, by hand from its
     NSE page (Corporate Filings, Shareholding Pattern), taking the quarter in force at the
     reset and citing the public shares, the filing period and the filing date. Para 5.2.3's
     own definitions of free float and ADDV come first.
   * ADDV needs three months of cash-market data per stock, about 63 trading days for each reset
     I validate. Ten stocks first keeps that download small until the formula is proven.

6. **Data-quality monitors: every threshold set from the year's data, not guessed.** Claude
   measures across the 273 sessions: the largest genuine one-day changes in FutEq OI and in row
   count, the 8 single-stock MWPL moves, and the F&O list changes. My starting position:
   * an implausible OI jump quarantines that stock;
   * a sharp row-count drop refuses the file;
   * a many-stock MWPL change on a non-quarter day is an alert; a single-stock one is a notice
     to check for a corporate action;
   * new or removed stocks, and lot-size changes, are notices.

   Each is a project choice. Open: where they live. The book start date went to
   `config/book.yaml` rather than `rules.yaml` because the rules loader would report a project
   choice with no circular as an unverified rule on every run; the thresholds raise the same
   question.

7. **The circular watcher is manual and daily, not automated.** I check NSE's and SEBI's circular
   pages by hand each trading evening, with the day's downloads. The 15 Jan 2026 holiday was
   announced three days ahead, so a weekly check could miss one. The tool records each check,
   lets me log a relevant circular against the rules it affects, and the report shows "circulars
   not checked since [date]" when a day is missed. I read SEBI's terms before considering
   automating that side, as NSE's ruled it out (#010 addendum). This replaces PLAN.md Week 3
   D5's daily automated scan.

**Outcome.** Accepted, 12 Nov 2026. Row 7's engine and store are done the same day (8390691,
5738320, e3bb265, 553b210); its runner and report wiring are next.

## #022: Row 7 in the run's inputs and the report, 12 Nov 2026
<!-- Authorship. The file locations, reading yesterday's MWPL from combineoi(D-1), and the
     report's position and wording are mine, given on 12 Nov to five points Claude raised.
     Claude built RunPaths, the checksums, the report section and the tests. -->

1. **The reference tables sit beside the positions file.** `holders.csv` and `accounts.csv` are
   `RunPaths.holders()` and `RunPaths.accounts()`, built from `book`'s folder. Not fields with
   defaults like `book_config`: a default would point a test's RunPaths at the real `data/`
   folder, and the test would read real files without saying so.

2. **Yesterday's MWPL comes from `combineoi(D-1)`, not the store.** Row 7's reason for a
   passive breach names its mechanism from yesterday's MWPL, and the reason is stored. Read from
   the store, D's stored rows would depend on whether D-1 had been run, so a re-run of D could
   change with no input changed. Read from the file, it is an input, like row 6's `delta(D-1)`.
   A missing `combineoi(D-1)` passes None, not a refusal: only the reason gets less specific,
   never the cause (#016 addendum B).

3. **Row 7's inputs are checksummed:** `book.yaml`, `holders.csv`, `accounts.csv` and
   `combineoi(D-1)`, beside the files already recorded. A missing one is left out, as before.

4. **The report puts row 7 at section 4,** after row 6 and before tomorrow's ban, so #019 item
   8's order becomes: refusals, flag disagreements, row 6, row 7, tomorrow's ban, watchlist,
   checks passed, audit footer. The two breach rows sit together because both are about the
   book, not the market.

5. **Row 7 has three states in the report, never merged.**
   * Refused as a whole stage: "Refused:" and the reason.
   * Checked: the breaches, with limit, gross FutEq, excess and cause, and the count; or
     "None: N check(s), every one permitted." A scrip refused for want of an MWPL is listed
     with the refusal's reason and the holders `row7_not_checked` names.
   * Nothing stored and no refusal: "Nothing checked, and no refusal recorded: either the book
     held nothing that day, or this run predates row 7." Every run before row 7 looks like
     this, and so does a flat day, so the report says both rather than "0 breaches".

- **Open, decided as #023 next:** row 7 and row 6 record that they ran, in a `stage_ran` table
  written from the stage's own outcome (CHECKED, FLAT or REFUSED), never unconditionally in
  `write_day()`, so that a flat day and a run from before row 7 stop looking the same
  (follow-up 4a). Until then, state 5's third case stays two-way.
- **Outcome:** accepted, 12 Nov 2026, and done the same day.
  * The runner's row 7 stage is mine (`b4754f2`): `_entity_limit_stage()` returns a
    `Row7Outcome` - status CHECKED, FLAT or REFUSED, its result, and its own refusals - and
    `DayResults.row7` is None when the stage did not run. `__post_init__` refuses an outcome
    that disagrees with itself. FLAT comes from the book, never from an empty result: a book
    with positions and no entries, or a flat book with entries, fails the run.
  * Three review fixes before the commit, all mine: the delta factors load outside the `try`
    whose reason is "position in unknown account"; the engine names its one not-checked reason
    as `NO_MWPL_REASON`, and the stage fails on any other rather than store it under the wrong
    wording; `__post_init__`'s comments renumbered.
  * Evidence: 604 tests pass, 53 of them row 7's in the runner. Claude's mutation check killed
    33 of 33 mutants, after a first pass at 20 of 31 found 11 gaps in Claude's tests, none in
    my code: `Row7Outcome`'s invariants had no direct test, the window's MWPL never changes from
    day to day, no day had two no-MWPL scrips, and no reference failure was anything but a
    `ReferenceDataError`.
  * The sample reports are re-rendered at the clean commit (`57ecd85`); row 7 shows as
    "Refused", missing the book files, beside row 6.

- **Correction to #019 item 11, found 12 Nov 2026 while answering follow-up 4b.** Item 11 says
  "a changed input refuses, naming the file and both checksums". The code does not do that.
  `start_run()` records the input checksums and never compares them with an earlier run's; the
  re-run rule is enforced on results, in `_insert_results()`: an identical row is a no-op, a
  different row is a `StoreError` naming the table and the rows, and a new row is inserted. Two
  consequences:
  * A changed input whose results do not change passes silently, and one whose results do
    change fails naming the table, not the file.
  * **A re-run that moves a stage from refused to computed leaves both on the day.** The first
    run stores a whole-stage refusal; the second, with the missing file now present, writes the
    stage's rows and no refusal. Nothing removes the old refusal row, and `record_row7()`'s
    cross-table guard compares only `row7_check` and `row7_not_checked`, not `refusal`. So the
    day says both "refused" and "checked". Row 6 has the same hole today.

  Nothing is fixed now. No real day can hit it yet, because `data/book/` does not exist, and the
  replay re-run is held until it does. The fix belongs with v1.0's supersede (item 11's
  "supersede and the stale-day cascade"), recorded in `TASKS.md` under Week 5. Until then, a
  day that moved from refused to computed is re-run into a fresh store.


## #023: stage_ran, a marker that each stage reached an outcome, 13 Nov 2026
<!-- Authorship. What FLAT means for each stage, whether row 6's CHECKED may be empty, one
     shared status with two outcome types, the loud re-run conflict, treating rows with no
     marker as inconsistent, and checking the store by rebuilding the outcome types are mine,
     given on 13 Nov to five questions Claude raised and four corrections Claude found when it
     checked my first draft against runner.py, engine.py, store.py and report.py. Claude builds
     the table, its writer and reader, the report change and the tests. -->

A stage that leaves nothing in the store could have found a flat book, been skipped by a bug,
or never been run. All three look the same. Absence is not a statement (#015), so each stage
now records the outcome it reached. This settles #022's open point and its follow-up 4a.

1. **The marker.** `stage_ran(trade_date, stage, status, run_id, written_at)`, primary key
   `(trade_date, stage)`, written inside the day's transaction. `stage` is 'row6' or 'row7' and
   `status` is 'checked', 'flat' or 'refused', each held by a CHECK. It stores no counts: they
   can be worked out from the check and refusal tables, and nothing derived is stored beside
   its inputs. `run_id` is not compared, so a clean re-run is a no-op.

2. **The marker comes from the stage's own outcome,** never written unconditionally by
   `write_day()`. Written for every day, it would only prove the code had the stage; a stage
   skipped by a bug must leave no marker.

3. **FLAT means every book the stage checks is flat,** decided from the books, never from an
   empty result. A book the stage only reads to explain a result does not count.
   * Row 7 checks today's holdings; yesterday's book only names a breach's cause. So FLAT is
     `today.is_flat`. Test case: D flat after a D-1 with positions is FLAT.
   * Row 6 checks the change between yesterday's and today's books, so FLAT is both flat.
     "Today is flat" would be wrong: a flat D after a D-1 that held a banned scrip gives real
     checks, each a close-out. Test case: D-1 held only non-banned scrips and D is flat, which
     is CHECKED with zero checks, because D-1 was not flat and nothing banned was held.
   * FLAT needs the stage's inputs first. A stage that refuses for a missing input is REFUSED
     even when its books are flat: row 6 refuses for a missing ban list before it looks at the
     books, so a flat day with no ban list is REFUSED.
   * A flat stage whose check returns any entry is a bug, and the run fails.

4. **Row 6's CHECKED may be empty; row 7's may not.** `_row6()` returns `()` in four cases:
   refused, both books flat, no account holding a banned scrip, and nothing banned on D. The
   last two are ordinary days. Row 6 checks only banned scrips, so an empty CHECKED is normal,
   and it stores a marker with no check rows. Row 7 checks every scrip held, so a book with
   positions always gives entries, and an empty result there is a bug.

5. **One shared status, two outcome types.** `Row7Status` is renamed `StageStatus` (CHECKED,
   FLAT, REFUSED), and the marker's `status` column uses its values. Row 6 gets its own
   `Row6Outcome(trade_date, status, checks, refusals=())`, with
   `checks: tuple[ReductionCheck, ...] | None`:
   * REFUSED: `checks` is None, and there is exactly one whole-stage ROW6 refusal.
   * FLAT: `checks` is `()`, with no refusals.
   * CHECKED: `checks` is a tuple, empty allowed, with no refusals. Row 6 has no per-scrip
     refusals.
   * Every refusal is ROW6 and dated `trade_date`; every check is dated `trade_date`.

   One type for both would need `__post_init__` to branch on which stage it is, which is two
   types under one name. The results differ (a tuple of `ReductionCheck` against an
   `EntityLimitResult`), row 7's CHECKED needs one refusal per no-MWPL scrip and row 6's has
   none, and the empty-CHECKED rule differs. `DayResults.row6: Row6Outcome | None = None`
   replaces `row6_checks`, and None means "not run", as for row 7.

6. **A re-run that changes a stage's status fails loudly.** Moving from refused to checked
   conflicts on `stage_ran` and rolls the day back. The marker's writer reads the stored status
   itself, so the error names the stage and both statuses, for example "row6 was refused, now
   checked", and says to re-run into a fresh store until v1.0's supersede exists. This turns
   #022's "both on the day" hole from silent to loud.

7. **Rows with no marker are inconsistent, not old.** No store holds days from before #023:
   `data/store/` is empty, the replay ran into a temporary store, and a store from before 12
   Nov is refused at open because its `refusal` CHECK has no 'row7' (`5738320`). So the case an
   "older record" label would protect does not exist, while the bug it would hide could: a
   stage that wrote its rows and skipped its marker. In the report:
   * No marker and no rows: "Not run: no record that this stage ran."
   * No marker but rows: "Inconsistent", like any other contradiction.
   * A store found to hold such days is moved aside and its days re-run, the same remedy as
     the store's two other old formats.

8. **The store is checked by rebuilding the outcome.** For each stage with a marker, the reader
   rebuilds `Row6Outcome` or `Row7Outcome` from the marker, the stage's rows and its refusals.
   If `__post_init__` refuses, its message is the "Inconsistent:" text. The invariants live in
   one place, the outcome types, so the report cannot drift from them, and no list of
   contradictions has to be kept by hand. The report shows the contradiction, names what
   disagrees, and lists it at the top with the refusals. It never picks a side, and it does not
   stop: tomorrow's ban list must still render on the day the store is wrong.

- **Outcome:** accepted, 13 Nov 2026.

## #024: Deltas, two methods and the gap between them, 13 Nov 2026
<!-- Authorship. Building both methods (D4), the names, the Shapley split, T as shared, the
     tolerance and its file, index options as the control group, the stock vol rule, and
     desk_delta's volume and forward rules are mine, given on 13 Nov. The evidence from the
     30 Oct files and the open questions in item 9 are Claude's, from reading the files.
     Claude writes the reader, the harness and the attribution runner; I write both delta
     functions (delta.py was written with AI assistance in chat, 7ac3ed1; Rewrite from memory
     dropped by Chintamani's decision, 16 Nov 2026). Item 9's answers are mine, given on 15 Nov. The same day the split
     changed: I also write the bucket assignment and the Shapley sum over orders; Claude writes
     the readers, the rate loader, config/deltas.yaml and the scorer's bookkeeping. Item 11's
     answers are mine, given on 16 Nov; its measured sizes and the listing tag are Claude's.
     Item 13's answers are mine, given on 16 Nov, and so is the implied_vol() reasons fix;
     its test is Claude's, written first. Item 14's readings are Claude's, from the run, and
     its two checks (futures against carry, implied vol against N) are Claude's code; the
     conditions on them, and the snapshot reading of the refusals, are mine. -->

This replaces #021 item 3, which asked for "Black-76, using the convention in SURV70553
Annexure 2". That contradicts itself. Annexure 2 is Black-Scholes on the spot price with
historical vol, not Black-76 on the futures price with implied vol (`docs/READING.md`, and the
`volatility_basis_index` note in `config/rules.yaml`). It also settles the open TASKS items
"amend PLAN.md W3 D1" (D4) and "choose Path A or Path B" (D5).

1. **Two methods, both built and both recorded.** One reproduces NSE, the other is a desk's
   own model, and the gap between them is part of the result.
   * `nse_delta()`: Black-Scholes N(d1) on the spot price, as in `SPEC.md` row 11. Call =
     N(d1), put = N(d1) - 1, future = 1. RBI repo rate, NSE's time-to-expiry rule, T-1
     historical vol. Sources: SURV70553 Annexure 2, SURV71090, SURV75524.
   * `desk_delta()`: Black-76 on the futures price, with implied vol from the contract's own
     traded price.
   * The names are not "Method A" and "Method B", because `PLAN.md` already uses "Path A" for
     reading NSE's deltas off the file. Both methods sit inside Path B.

2. **The vol rule depends on the underlying.** For an index, the higher of underlying and
   futures annualised vol (SURV70553 Annexure 2 para 1.2): NSE's `FOVOLT` file, column N. For a
   single stock, underlying annualised vol only (SURV71090 Annexure 2 paras 2.2 and 2.8, read
   13 Nov 2026): column F. Both are in `config/rules.yaml` as `volatility_basis_index` and
   `volatility_basis_stock`. The harness reads them there and picks the vol for each contract,
   so no code hard-codes it.
   * **SURV71090's wording disagrees with itself.** Para 2.2 says "Volatility of the underlying",
     and para 2.8's bracket says "Underlying Annualised volatility". But 2.8's label is
     "Annualized Applicable Volatility", which is `FOVOLT`'s name for column N. So the harness
     scores stock options with column N as well as F. The stocks where F and N differ show which
     reading NSE uses: 67 of 218 in `FOVOLT_30102026.csv` and 65 of 218 in `FOVOLT_03112026.csv`,
     the day D files that item 10 found the end-of-day file uses. (This first said 66, counted in
     `FOVOLT_29102026.csv`, the T-1 file, before item 10; corrected 16 Nov.)

3. **T is shared, not a switch.** Both methods use NSE's rule: minutes to expiry / 525,600,
   counted midnight to midnight, and midnight to the expiry-day end time on expiry day,
   truncated to the minute. The end time is 15:40 for index derivatives (SURV75524, replacing
   SURV70553's 15:30; `expiry_day_end_time_index`, verified). For stocks it is 15:40 as an
   ASSUMPTION (`expiry_day_end_time_stock`), because SURV75524 is for index derivatives and
   reaches stocks only through SURV71090's reference to SURV70553.
   * The valuation time of an end-of-day file is not stated anywhere. It is a parameter tested
     only for `nse_delta()`'s match to NSE: 15:40 on the trade date first, then 15:30.
   * **The two times cannot be told apart from one another** (Claude, 13 Nov). Every option's T
     is (end time - valuation time) plus whole days, so the data measures only the difference.
     The index contracts, whose end time is verified, fix the valuation time; with it, the stock
     contracts test the stock end time.

4. **`desk_delta()` prices only what traded.** Implied vol is solved only for contracts with
   volume > 0 (`TtlTradgVol` in the bhavcopy). A zero-volume row is "not computable: no traded
   price", because its close is NSE's theoretical price, not a market one. An expiry with no
   future uses the forward S·e^(rT). Implied vol that cannot be solved, for example a price
   below intrinsic, is "not computable" with its own reason.

5. **Three comparisons, each with the full count.** `nse_delta()` against NSE's
   `Contract_Delta` file; `desk_delta()` against `nse_delta()`; `desk_delta()` against NSE. Each
   reports:
   * matched, mismatched, missing (on one side only) and not computable, as counts, with the
     not-computable rows grouped by reason;
   * the tolerance used, and the largest error with the contract it came from;
   * counts within 1e-6, 1e-4, 1e-3 and 1e-2, so the whole spread shows, not one pass mark;
   * errors grouped by moneyness, by time to expiry, and by underlying type (index or stock).

   Never a bare "ok". A comparison of nothing is not a pass (`reconcile()`'s lesson, 6 Nov).

6. **Index options are the control group.** Annexure 2 is written for index options, so that is
   where the convention is verified. If `nse_delta()` matches on index options and not on stock
   options, the stock convention differs, and that answers `SPEC.md` row 11's open question.
   #020 cut the index *limit* rows (8, 9, 10, 13 to 16), not index deltas.

7. **The tolerance is a project choice, in `config/deltas.yaml`, with its reason.** 1e-6
   absolute to start. NSE publishes 8 decimals, so its rounding is at most 5e-9; 1e-6 leaves room
   for differences in how the normal CDF and floats are computed, and for nothing else. It is not
   in `rules.yaml`, for the reason in #021 item 6: the loader would report a project choice with
   no circular as an unverified rule on every run.

8. **The gap is explained, not just reported.** Three switches take `nse_delta()`'s inputs to
   `desk_delta()`'s, one at a time: spot to futures price (or the forward), historical to implied
   vol, and the discount factor e^(-rT) off to on.
   * The order changes the split, because d1 is not linear in its inputs. So each switch's share
     is its average effect over all 6 orders (a Shapley split). The three shares add up to the
     whole gap exactly, and the harness checks that they do.
   * Each switch's effect on its own, from `nse_delta()`'s inputs, is recorded too. The gap less
     the sum of the three solo effects is the interaction, so it is visible rather than spread
     silently over the shares.
   * Only for contracts where both methods compute. Both functions take each input as an
     explicit argument, so the harness can swap one at a time; the signature is agreed before I
     write them.
   * **How the corners are priced** (decided 15 Nov). Every corner is a `desk_delta()` call:
     the forward is the market forward or S·e^(rT), the vol is implied or historical, and the
     discount is on or off. Undiscounted, at S·e^(rT) and the historical vol, `desk_delta()`
     is `nse_delta()`, so the all-off corner is NSE's method and the all-on corner is the
     desk's.
   * **The implied vol is solved once, with the market forward, and held in every corner**
     (decided 15 Nov). So each switch changes one thing: `vol` means the desk's number instead
     of NSE's, and `forward` means the real future instead of S·e^(rT). Re-solving per corner
     would let the forward switch move the vol too, and its share would mix two effects.
   * `shapley_shares(value, switches)` is mine: the average over every order of each switch's
     effect. Claude builds the corner function, checks that the shares add up to the gap, and
     works out the solo effects and the interaction.

9. **Decided 15 Nov 2026, before the first run** (my answers; first listed as open on 13 Nov):
   * **The spot for `nse_delta()` is tested as candidates.** For `Contract_Delta` day D the spot
     is D's close, and the vol is T-1, from the previous trading day's `FOVOLT` (30 Oct uses
     29 Oct's file, 3 Nov uses 2 Nov's). Indices: the index close, from `FOVOLT_D` column A.
     SURV75524 says the snapshots after the equilibrium price use the index's close; that the
     end-of-day file does too is what the harness measures. Stocks, in this order: `FOVOLT_D`
     column A, then the F&O bhavcopy's `UndrlygPric`, then the CM bhavcopy's close (30 Oct
     only, the one CM file on disk). I keep the candidate where the errors collapse and record
     the others' results.
   * **The price `implied_vol()` inverts is the option's close** (`ClsPric`), on rows with
     volume > 0 only (item 4). Settlement (`SttlmPric`) is tested as an alternative. The futures
     price for `desk_delta()`'s forward is the futures close of the same expiry, for the same
     reason; where no future exists for the expiry, the forward is S·e^(rT).
   * **A future that exists but did not trade does not set the forward** (decided 15 Nov, once
     Claude found the case the rule above did not cover). Its close is NSE's theoretical price,
     the same reason the options need volume > 0, so the forward falls back to S·e^(rT). Each
     contract carries its forward's source - `future`, `carry: no future` or `carry: future
     untraded` - so the attribution can split them out. It is rare: 30 of 666 futures had zero
     volume on 30 Oct, and 5 of the 11,995 traded options sat on one; on 3 Nov, 16 futures and 1
     option.
   * **The BSE indices are declared, not inferred** (decided 15 Nov). BANKEX, FOCIT, SENSEX,
     SENSEX50 and SX40 are in `Contract_Delta` but not in the NSE bhavcopy, so no NSE file says
     what they are. `config/deltas.yaml` declares them indices, marked `unverified`, with the
     reason. They are kept out of the valuation-time fit and reported as their own group: the
     index rules are verified only for NSE's indices, so the control group stays clean, and how
     NSE treats BSE contracts becomes a finding.
   * **`desk_delta()`'s rate is the same repo rate as `nse_delta()`'s,** 5.50%, so the
     comparison measures the model, not the rate.
   * **The buckets are half-open and reported by option type.** Moneyness K/S: [0, 0.90),
     [0.90, 0.97), [0.97, 1.03), [1.03, 1.10), [1.10, ∞). Time to expiry in days: (0, 7],
     (7, 30], (30, 90], (90, ∞). Both sets of edges live in `config/deltas.yaml`.
     * The days are calendar days, (expiry - trade date).days, not T × 365 (decided 15 Nov). A
       bucket describes the contract, not the setting under test. With T × 365, a contract
       exactly 7 days out is 7.0 days at a 15:40 valuation and 7 days 10 minutes at 15:30, so
       contracts would move between buckets as the valuation time changes, and the scores
       across candidates and the sweep would not be comparable.
     * Either half-open direction leaves no gaps and no overlaps; it only decides where an
       exact boundary goes. K/S [low, high) sends exactly 1.03 up into [1.03, 1.10). Days
       (low, high] keeps exactly 7 days in (0, 7], "within a week". Every contract has at least
       1 day left, because the end-of-day file leaves out its own day's expiries, so the open 0
       never matters.
     * `moneyness_bucket()` and `days_bucket()` are mine; Claude writes their tests first.
   * **The valuation time** (item 3): the decision is between 15:40 and 15:30 on the trade date,
     fitted on index contracts only. Every minute from 15:00 to 16:00 is also swept, recorded as
     a diagnostic and not as a candidate, so a minimum somewhere else would show. With the time
     fixed, the stock contracts test the stock spot candidates, F against N, and the stock end
     time.
   * **If time runs short,** the Shapley attribution is cut first, then the stock candidates.

10. **Found on the first run (16 Nov 2026): NSE's end-of-day file uses its own day's vol.**
    * The first fit, with the T-1 vol of items 1 and 2, could not find a valuation time. About a
      fifth of NSE's index options matched to 1e-6 at either candidate, almost none near the
      money, and the 15:00-16:00 sweep had no minimum: the mean error fell all hour on 30 Oct
      and rose all hour on 3 Nov. Something else was off by about ten times the time's effect.
    * One change at a time at 15:40 found it: **day D's FOVOLT, column N.** With it, nse_delta()
      matches all 12,189 NSE index options on 30 Oct and all 11,841 on 3 Nov, the largest error
      4.6e-8. T-1's column N, column F (either day), rates from 0 to 6.50% and T-1's spot are
      all worse. The vol implied by NSE's delta near the money is one number per index, and it
      equals that day's N for all six NSE indices on both days.
    * The SOPs' T-1 is right for what they describe: intraday snapshots, where yesterday's vol
      is the latest there is. The end-of-day file is computed after the close. So `rules.yaml`
      keeps the SOP rows as they are and adds `contract_delta_file_vol_day: "trade_date"`, an
      observation and not a citation, with the files it rests on. It holds only the day; the
      column stays the SOP key's per group. The builder takes the vol day from it.
    * **The valuation time for indices is 15:40,** a sharp minimum once the vol is right:
      15:39 and 15:41 each leave about 8,400 to 8,900 matched with errors up to 2.3e-5, and
      15:30 about 4,400. Away from 15:40 the worst contract is always the nearest NIFTY weekly,
      where T matters most. This settles item 3's valuation time for NSE's index options.
    * **The residual is not all rounding.** N's 8-decimal rounding (±5e-9 in vol) plus NSE's own
      8-decimal output explains about 83% of contracts (10,118 of 12,189; 9,815 of 11,841). The
      rest exceed that band by up to 4e-8, and the excess caps near 4.6e-8 on unrelated
      contracts. A polynomial normal CDF (Abramowitz and Stegun 26.2.17) makes it worse (max
      7.4e-8), so that is not the cause. The cause is unknown; single-precision arithmetic at
      NSE is a guess, untested. It is 20 times inside the 1e-6 tolerance.
    * **Two days, NSE index options only.** The stocks are still to test, now with day D's vol:
      F against N (item 2), the spot candidates (30 Oct only, item 9), and the stock end time
      with the valuation time fixed at 15:40 (item 3). The BSE indices stay out of the fit.

11. **The stock tests, decided 16 Nov 2026 before the stock run** (my answers). Day D's vol
    and a 15:40 valuation, both fixed by the index group (item 10).
    * **Which stock contracts are fitted.** Two thirds of the stock options in `Contract_Delta`
      are not in the NSE bhavcopy (82,759 of 110,679 on 30 Oct). `nse_delta()` does not need
      the bhavcopy, so they are scored too, but reported apart in two groups and never fitted:
      NSE expiries at strikes the bhavcopy does not list, and other expiries, which are
      Thursdays and probably BSE's (unverified). The fit uses the NSE-listed contracts only.
      Claude tags each contract from the bhavcopy: listed if its key is there, an NSE expiry if
      the bhavcopy lists that symbol and expiry, otherwise another expiry. The weekday is
      checked, not used, so a holiday-moved expiry is not misfiled.
    * **The sizes, measured before any score** (Claude, from `nse_delta()` alone, no NSE
      numbers). At 15:40, on NSE-listed stock options: F against N moves the delta by a median
      1.3e-3; column A against the CM close by a median 3.0e-5 (gamma times 1 to 61 paise); the
      end time 15:40 against 15:30 by a median 1.1e-5. All three are well above the 1e-6
      tolerance, so each test can decide something. A wrong vol would hide the other two, as it
      hid the valuation time on the first index run.
    * **The order.** All 8 combinations (F or N, A or CM close, end 15:40 or 15:30) are scored
      on 30 Oct first, so the result does not depend on which is tested first. 3 Nov then
      checks vol and end time; it cannot test the spot (A equals `UndrlygPric` for every stock,
      and there is no CM file).
    * **F against N is decided on the deciding contracts:** the NSE-listed options on the
      symbols where F differs from N whose deltas under the two vols are more than 1e-6 apart
      (7,689 on 30 Oct). A win is one column matching within tolerance on essentially all of
      them while the other does not, and the vol implied by NSE's delta, per symbol, equalling
      that column. The stocks where F equals N decide nothing about the vol, but are a clean test
      of the spot and the end time.
    * **The spot is decided on the contracts it moves.** 97 of 218 stocks differ between
      column A and the CM close on 30 Oct, about 12,300 NSE-listed options whose deltas move by
      more than 1e-6. That is enough. A contract moved by less than 1e-6 does not count either
      way, and the result must hold across most of the 97 symbols, not one or two. If neither
      candidate reaches the tolerance, the result is "spot unresolved": column A is kept, as for
      the indices, and the errors are diagnosed.
    * **The end time is evidence only under a stated assumption.** No stock contract expires on
      its own file date, so the end time acts only as a shift in every contract's T, and one
      end-of-day file cannot tell the end time from the valuation time (item 3). Assuming stocks
      share the index group's 15:40 valuation time, a 15:40 win is recorded as "15:40
      consistent, given a shared 15:40 valuation time", not as proven, and
      `expiry_day_end_time_stock` stays an ASSUMPTION.
    * **If none of the 8 matches:** the implied-vol inversion per symbol first, then the spot,
      then the end time, one input at a time, before anything is changed.

12. **Found on the stock run (16 Nov 2026): stocks use column N, column A and 15:40.**
    Observations from `Contract_Delta_30102026.csv`, `FOVOLT_30102026.csv` and the 30 Oct F&O
    and CM bhavcopies, and from `Contract_Delta_03112026.csv`, `FOVOLT_03112026.csv` and the
    3 Nov F&O bhavcopy. Reproduced by `python scripts/delta_run.py stocks` and
    `... implied --group stock --listing nse_listed`. Nothing needed diagnosing: one setting
    matched every contract on both days.
    * **The winner:** vol N, spot column A, end 15:40, valuation 15:40. It matches all 27,920
      NSE-listed stock options on 30 Oct and all 29,383 on 3 Nov, the largest error 4.6e-8
      (on two contracts), the same ceiling as the indices
      (item 10). No contract is not computable.
    * **Vol: N, not F, by both of item 11's conditions.** On the vol-deciding contracts N matches
      7,689 of 7,689 (30 Oct) and 7,795 of 7,795 (3 Nov); F matches 0 of either, with errors up
      to 1.8e-2 (on a January 2027 stock put). F's misses are exactly those contracts: 27,920 - 7,689
      = 20,231 matched. The vol implied by NSE's delta, per symbol, is within 1e-7 of N on all 67
      F != N symbols on 30 Oct and all 65 on 3 Nov, and of F on none; the spread within a symbol
      is at most 1.1e-6. So SURV71090 para 2.8's label, "Annualized Applicable Volatility", is
      what the end-of-day file follows, and para 2.2's "volatility of the underlying" is not: the
      stock rule is the index rule.
    * **Spot: column A (= `UndrlygPric`), not the CM close.** On the 12,280 NSE-listed options
      that the CM close moves by more than 1e-6 at N, across all 97 symbols where it differs,
      column A matches 12,280 and the CM close 0 (at F, 12,277 contracts are moved). The test was
      decisive, not inconclusive: gamma times the 1 to 61 paise difference is about 3e-5 at the
      median, 30 times the tolerance. 30 Oct only; 3 Nov cannot test it.
    * **End time: "15:40 consistent, given a shared 15:40 valuation time".** With 15:30, 1,111 of
      27,920 match on 30 Oct and 1,160 of 29,383 on 3 Nov, only contracts deep in or out of the
      money where 10 minutes of T moves nothing. Not proven, for item 3's reason, and
      `expiry_day_end_time_stock` stays an ASSUMPTION.
    * **Reported apart, not fitted (item 11).** The same setting matches every stock option not in
      the bhavcopy: NSE expiries at unlisted strikes, 52,933 of 52,933 (30 Oct) and 53,694 of
      53,694 (3 Nov); other expiries, all Thursdays, 29,826 of 29,826 and 31,310 of 31,310. So
      NSE computes Thursday stock options with its own rule. That they are BSE's stays a guess.
    * **The BSE indices (item 9), reported, not fitted.** With the index rule (N, A, 15:40) they
      match 9,428 of 9,428 on 30 Oct and 9,582 of 9,582 on 3 Nov, the largest 4.6e-8. With F,
      4,442 and 4,658; with a 15:30 valuation, 1,954 and 2,472. Declaring them indices
      (`config/deltas.yaml`) gave the right rule; it stays `unverified`, because the match shows
      how NSE computes them, not what they are.
    * **Not changed yet:** `rules.yaml` `volatility_basis_stock` still says F (para 2.2), so
      the builder's "rule" vol for stocks is F, which these files contradict. The run passes
      `vol="N"` explicitly. How to record it is decided before any change.

13. **The stock rule's record, the desk comparisons and the attribution, decided 16 Nov 2026
    before the desk run** (my answers).
    * **The end-of-day file's vol column is one observation key, a per-group map:**
      `{index: N, stock: N}`, for NSE's end-of-day `Contract_Delta` file only, beside
      `contract_delta_file_vol_day`. It rests on items 10 and 12, so the file's column is stated
      once, from what the files show. The index entry's note says it agrees with SURV70553
      Annexure 2 para 1.2. The stock entry's note says it follows SURV71090 para 2.8's label,
      "Annualized Applicable Volatility", not para 2.2's "volatility of the underlying".
      `volatility_basis_index` and `volatility_basis_stock` stay as the circulars read, for
      intraday snapshots; `volatility_basis_stock` keeps F with a note that paras 2.2 and 2.8
      disagree. The builder's "rule" vol comes from the new key, so it gives N for stocks
      with nothing passed explicitly, and the SOP's F stays reachable as `vol="F"`.
    * **Which contracts.** NSE-listed options with volume > 0, NSE indices and stocks, on
      30 Oct and 3 Nov. The BSE indices have no NSE prices; futures are 1 by both methods.
    * **Both traded prices are scored,** the close as primary and the settlement beside it,
      with the count of traded rows whose `SttlmPric` differs from `ClsPric` reported alongside.
    * **Shares are summarised three ways, side by side:** mean signed, mean absolute and median
      signed, because signed means can cancel. No per-contract fraction of the gap, which blows
      up wherever the gap is near zero.
    * **Proportions are size-based, per group and option type.** A group's total gap can cancel
      just as one contract's can: the discount lowers a call's delta and raises a put's toward
      zero, so in a group mixing calls and puts the signed totals offset (Claude, 16 Nov,
      before any run). So for each group x option type (calls and puts apart), a switch's
      proportion is the sum over contracts of its absolute share, divided by that sum taken
      over all three switches. The denominator is zero only if every share is zero, and the
      three proportions add to 100%. They measure how much each switch moves the delta, not
      which way: direction stays with the signed mean and median, reported beside them.
    * **The desk gap is read with the existing bands alone** (1e-6, 1e-4, 1e-3, 1e-2), no
      second tolerance. The desk is not expected to match NSE, so the question is the gap's
      size and its cause; the matched count at 1e-6 is expected near zero and read that way,
      not as a failure.
    * **The implied-vol refusals are counted by fixed reasons.** `implied_vol()`'s four
      NotComputable reasons are categories, the contract's numbers in `detail`, so the score
      groups them (my fix, 16 Nov, against Claude's test written first). Before it, each
      refusal carried its own price in its reason and would have been a group of one.
    * **If time runs short,** the attribution's bucket splits are cut first; never the desk
      scores or the split by forward source.

14. **Found on the desk run (16 Nov 2026): the desk's delta sits about 3e-2 from NSE's, and the
    vol is most of it.** Observations from `Contract_Delta_30102026.csv`, `FOVOLT_30102026.csv`
    and `BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip`, and from `Contract_Delta_03112026.csv`,
    `FOVOLT_03112026.csv` and `BhavCopy_NSE_FO_0_0_0_20261103_F_0000.csv.zip`, with the 5.50%
    in `config/repo_rate.csv`. Reproduced by `python scripts/delta_run.py desk`, `... attribute`,
    `... attribute --price settlement --no-buckets`, `... forward` and `... ivs`. Valuation 15:40,
    spot column A, vol by rule (N), the close unless stated. Readings 1 to 4 are Claude's, from
    the run; I accepted 1 and 4 as they stood and had 2 and 3 tested before recording them.
    * **The population:** 11,995 traded NSE-listed options on 30 Oct (NSE indices 1,653, stocks
      10,342) and 12,919 on 3 Nov (1,646; 11,273). On it `nse_delta()` matches NSE's file on
      every contract, the largest error 4.6e-8, so desk against `nse_delta()` and desk against
      the file give the same counts. `SttlmPric` differs from `ClsPric` on 348 index and 2,554
      stock rows (30 Oct), and 300 and 2,840 (3 Nov).
    * **The desk scores, close.** Compared 11,501 and 12,352. Within 1e-6 / 1e-4 / 1e-3 / 1e-2:
      1 / 19 / 264 / 2,681 on 30 Oct and 0 / 25 / 242 / 2,612 on 3 Nov. The largest 0.26
      and 0.34, both on November stock puts; mean |error| 3.0e-2
      for indices and 3.6e-2 for stocks on 30 Oct. The matched count at 1e-6 is near zero, as
      item 13 expected. At the settlement, 11,624 and 12,478 compared and 2,671 and 2,617 within
      1e-2: the price choice changes little.
    * **Not computable: one reason only,** "price at or below the discounted intrinsic": 494 and
      567 at the close, 371 and 441 at the settlement. Every one is in the money, calls with K/S
      below 1.03 and puts above it; on 30 Oct, 98 of the 244 calls below 0.90 and 289 of the 586
      puts above 1.10. None reached the vol search range. I read it as a sign that the option
      close and the futures close are not one consistent snapshot; not tested.
    * **Reading 1, accepted: the vol is most of the gap.** Every attributed contract is checked:
      its shares add up to its gap, and its all-off corner equals `nse_delta()` within 6.8e-15.
      By size, the vol is 68 to 72% of the gap, the forward 25 to 28% and the discount about 4%,
      for calls and puts, on both days and at both prices. Near the money (K/S [0.97, 1.03)) the
      forward and the vol are about equal, 45 to 50% each. The interaction is small: a mean
      |interaction| near 2e-3 against a mean |gap| of 3e-2 to 4e-2.
    * **Reading 4, accepted: the discount has e^(-rT)'s signs,** negative for calls and positive
      for puts, and its share grows with time to expiry, to about a third beyond 90 days.
    * **Reading 2, the forward, tested: observed, cause not recorded.** The forward switch lowers
      the delta of calls and puts alike (mean share about -5e-3 on 30 Oct, -9e-3 to -1e-2 on
      3 Nov), so the traded futures close below S·e^(rT) on balance. Per future (505 and 507,
      symbol x expiry): the median spread is -13.6 and -24.7 bp of carry for stocks and -11.5 and
      -31.1 bp for indices; below carry are 288 of 494 and 378 of 496 stock futures, and 8 of 11
      and 11 of 11 index futures. Stocks spread widely, p10 -118 bp to p90 +47 bp on 30 Oct.
      Across one symbol's expiries the spread does not grow with T (median far/near spread ratio
      1.02 and 0.80 for stocks, 0.12 and 0.82 for indices, against T ratios of 2.5 to 4.2), so
      it behaves like a price offset, not a yield. That does not settle the cause: an offset fits
      closes taken at different moments, and also a dividend going ex before the near expiry,
      which lowers every expiry by the same amount; and 30 to 40% of stock futures sit above
      carry, which dividends cannot give.
    * **Reading 3, the vol, tested: true of the body, not the wings.** Implied vol is below N on
      9,334 of 11,501 contracts and 9,426 of 12,352, the median -4.9 vol points on both days.
      Near the money it is almost every contract (30 Oct: stock calls 1,171 of 1,222, index calls
      309 of 311). Not in the far wings: index puts with K/S below 0.90 sit above N (median +7.9
      and +10.0 points; 90 of 94 and 153 of 155 contracts), consistent with the index put skew
      (interpretation, not tested), and deep in-the-money stock calls are mixed.
    * **Caveats.** The 0 to 7 and over 90 day buckets hold no traded futures, so their forward
      share is 0% by construction. The "carry: future untraded" cells hold 5 and 1 contracts:
      anecdotes. Two days only. The implied vol is the close's, solved with the market forward
      (item 8).

**Evidence, from the 30 Oct files (Claude, 13 Nov).**
- `Contract_Delta_30102026.csv`: 133,620 rows, 229 symbols, 39 expiries, no duplicate keys.
  Delta Factor always to 8 decimals; futures exactly 1. 276 calls sit at exactly 0 and 1,470 at
  exactly 1, so NSE rounds or clamps at the extremes, and the tolerance will see it.
- All 33,925 contracts in the 30 Oct NSE F&O bhavcopy are in the delta file. 99,695 are not,
  including every Thursday expiry and wider strike ranges on NSE's own expiries (one stock's
  23 Nov expiry has more than twice the bhavcopy's call strikes). That they are BSE contracts, since `combineoi` is
  combined OI, is a guess and `unverified`. It would explain `docs/doubts.md` 6.
- 21,264 of the bhavcopy's 33,259 option rows had zero volume. So `desk_delta()` can be scored
  on at most 11,995 contracts, while `nse_delta()` needs no option price and can be scored on
  any row whose spot and vol are known.
- Two `Contract_Delta` days, 30 Oct and 3 Nov (137,136 contracts). **The 3 Nov file holds no
  contract expiring on 3 Nov**, although the 3 Nov bhavcopy does. So NSE's end-of-day file
  leaves out its own day's expiries, and an expiry day does not test the end time by itself.
- `FOVOLT` (29 Oct, 30 Oct, 2 Nov) covers all 229 `Contract_Delta` symbols, the BSE indices
  included. Its header gives NSE's formulas: daily vol E = sqrt(0.995·D² + 0.005·C²) on log
  returns, annualised F = E·sqrt(365), N = max(F, L) on 229 of 229 rows. sqrt(365) is the same
  calendar-day basis as T's 525,600 minutes. The files chain: 30 Oct's D equals 29 Oct's E on
  229 of 229.
- Repo rate: 5.50% in `config/repo_rate.csv`, from RBI's Monetary Policy Statement of 7 Oct 2026.
  On 13 Nov 2026 the rbi.org.in home page's "Current Rates" showed Policy Repo Rate 5.50%. The
  statement's own link redirected to the home page, so the statement itself was not read.

**Evidence for item 9, from the 3 Nov files (Claude, 15 Nov).**
- `FOVOLT_03112026.csv`, downloaded by hand, is in `docs/data_manifest.csv` (40,787 bytes). It
  holds 229 rows for 3 Nov, one per symbol, with the same header as 2 Nov's and every cell
  numeric. NSE's own formulas hold: C = ln(A/B) and N = max(F, L) on 229 of 229, and
  F = E·sqrt(365) on 229 within the 1e-7 that rounding E and F to 8 decimals allows. It chains
  to 2 Nov: 3 Nov's D equals 2 Nov's E on 229 of 229. It covers all 229 `Contract_Delta`
  symbols for 3 Nov.
- 3 Nov's B (previous close) differs from 2 Nov's A for two symbols. INFY's is lower in
  both the underlying and the futures series; MAZDOCK's is lower in the underlying only.
  That these are ex-dividend adjustments is a guess, `unverified`. Column A, the spot, is not
  affected.
- **On 3 Nov, `FOVOLT` column A equals the bhavcopy's `UndrlygPric` for all 224 symbols in the
  bhavcopy**, and no symbol has more than one `UndrlygPric`. The 5 `Contract_Delta` symbols
  missing from that bhavcopy are all BSE indices (BANKEX, FOCIT, SENSEX, SENSEX50, SX40), so
  they take column A whatever the stock rule is. So on 3 Nov the first two stock spot candidates
  are the same number everywhere and cannot be told apart. Only 30 Oct, and the CM close, can
  separate them.

**Why it matters.** If NSE's delta for a contract differs from a desk's own, the desk can be over
MWPL or an entity limit by NSE's count while its own system says it is inside. The limit that
binds is the one measured with NSE's delta, so the desk has to know how far its model sits from
NSE's, and why.

- **Outcome:** accepted, 13 Nov 2026 (`84374d7`). Amended the same day once SURV71090 and
  SURV75524 were on disk and read: the stock vol rule verified, the expiry-day end time split by
  underlying, and the valuation time 15:40 first. My Annexure 2 read-back was given 13 Nov; the
  four functions are in 7ac3ed1. Item 9 decided 15 Nov 2026, before the harness's first run.
  Item 10, 16 Nov 2026: the first run found the end-of-day file's vol is day D's, not T-1's,
  and fixed the index valuation time at 15:40. Items 11 to 14, 16 Nov 2026: the stocks use
  column N, recorded as an observation key (`88355a4`); the desk run and its attribution.

## #025: Re-planning Week 3's last two days and Week 4, 16 Nov 2026
<!-- Authorship. The decisions and the time-box rules are mine, given on 16 Nov. The options,
     their costs in days and what each would show a recruiter are Claude's, set out before I
     answered. -->

Week 3 is behind. The data-quality monitors, the circular watcher and the runner wiring were
planned for 16 to 18 Nov, and the deltas (#024) took that time. Week 4's first two days, the
replay and its score against NSE's ban list, were done early on 11 Nov with NSE's published
FutEq OI and MWPL (56,997 of 56,997 scrip-days, 90 of 90 transitions). So the headline exists;
what the replay does not yet have is an input I computed myself. From Tue 17 Nov to Wed 2 Dec
there are 14 working days, and about 8.5 are committed to work this entry does not touch (the
synthetic book, the penalty calculator and alerts, the supersede fix, the report, the README and
CLI, the technical note, the release and two teach-backs). That leaves about 5.5 days, against
these options:

| Option | Cost (days) | What it shows |
|---|---|---|
| A. FutEq OI from public data (#021 item 4), on 30 Oct and 3 Nov | 2 | NSE's exposure figure rebuilt from contract data and reconciled to the published one, each break with a cause |
| B. MWPL recomputed for 10 stocks (#021 item 5) | 2.5, the riskiest | That I can derive the limit; desks take NSE's as given |
| C. Data-quality monitors, Automation 6 (#021 item 6) | 1.5 to 2 | How I catch a bad print, on files already on disk |
| D. Circular watcher, the manual log (#021 item 7) | 0.5 to 1 | A control: "circulars not checked since [date]" |
| 2a. A as a runner stage, with `nse_delta()` as a check | +1 on A | A running control, not a one-off script |
| #024 item 14's three open questions | 0.5 to 1.5 each | Hypotheses tested; no feature |

1. **Kept: A, C and D. MWPL moves to Week 6.** A first, because it is the one that makes the
   replay's input mine, and it is a reconciliation, which is the work the target roles do. C
   because every file it needs is on disk and "how do you catch a bad print" is already in
   `PLAN.md`'s interview questions. D because it is cheap and closes #021 item 7. MWPL is the
   costliest and riskiest (free float by hand, about 63 CM bhavcopies for one reset, and the
   open price doubt in `docs/doubts.md`), and the exchange's MWPL is what a desk uses anyway.
   Until it is done the README lists it as not covered: the engine uses NSE's published MWPL.

2. **2a: FutEq OI goes into the runner, but only after A's breaks are explained.** The stage
   computes FutEq OI per underlying from the bhavcopy's open interest and NSE's `Contract_Delta`,
   checks each contract against `nse_delta()`, reconciles to `combineoi`, and writes a
   `stage_ran` marker (#023) and a report section. On a day without the files it records
   "inputs missing", an outcome, not a failure. No unexplained number goes into the report: if
   A's breaks are not explained inside A's time-box, 2a moves to Week 6 with A's remainder.

3. **#024 item 14's three open questions are parked** in `progress.md`, each with the data it
   would need: the futures offset (dividend and corporate-action dates, or two closes known to be
   taken at the same moment); the refusals as a snapshot mismatch (the data on disk is enough:
   recompute the intrinsic from the spot, not the futures close); the index put skew (a smile
   fit). The refusals test is the one to pick up if half a day of slack appears.

4. **Time-boxes.** A 2 days, C 2, D 1, 2a 1: six days, Tue 17 to Mon 23 Nov. If an item runs
   over, I stop, record what is left, and move it to Week 6. Nothing slips into the release days
   (Week 5, Thu 26 Nov to Wed 2 Dec).
   * No new side questions this week. Anything new is parked with the data it would need.
   * Week 6 (3 to 9 Dec) stays the buffer: MWPL first, then whatever slipped.

5. **The `delta.py` rewrite from memory is dropped, by my decision,** because it was breaking the
   flow of the sessions. It is not deferred. Rewrite from memory dropped by Chintamani's
   decision, 16 Nov 2026. #024's authorship note and `delta.py`'s header say so, and it is off
   the owed list in `progress.md`. For the record: the attempts on 15 and 16 Nov matched the
   committed text, so no rewrite was done. `delta.py` stays as #024 describes it, written with
   AI assistance in chat (7ac3ed1).

**Outcome.** Accepted, 16 Nov 2026. A starts the same day with a check before any code: whether
`combineoi`'s open interest includes contracts that are not in NSE's F&O bhavcopy.

## #026: FutEq OI from public data is scored as a bound, not a match, 17 Nov 2026
<!-- Authorship. The read-back of SEBI 2025/79 paras 5.1.1 and 5.1.2, the bound's derivation
     and decisions 1 to 3 are mine, given on 17 Nov. Claude checked the read-back against the
     text and corrected two points, proposed scoring A as a bound check, ran the open-interest
     check below, and raised the four points in item 4. The join, the run script and the
     scores in item 6 are Claude's; the readings in item 6, and the choice of the file-derived
     allowance, are mine, given on 17 Nov. -->

**What SEBI 2025/79 para 5.1 says** (read 17 Nov 2026, from `data/sebi_2025_79.pdf`). Para
5.1.1: open interest is measured "at a portfolio level by computing the net Delta adjusted open
positions across futures and options for an underlying at a given point in time"; long futures
+1 times notional, long calls 0 to +1, long puts 0 to -1, short calls negative, short puts
positive. Para 5.1.2: "Gross addition of such net Future Equivalent Open Interest (FutEq OI)
across all Unique Client Codes (UCCs)" is the scrip's FutEq OI. Table 1: 300 + 250 + 350 + 0 =
900 against a notional of 2,800. "Notional" is a quantity in shares, not rupees.
* That "gross" means each UCC's net is taken as an absolute value is my reading of the word;
  the text does not say "absolute". Table 1 has no net-short client (Client 4's short put and
  short call net to 0), so it does not illustrate it either.
* Para 5.1 does not say whose delta or which day's. That `combineoi`'s FutEq OI uses the deltas
  in NSE's `Contract_Delta` file is an assumption, which this scoring tests.

**Why it cannot be a match.** NSE nets inside each UCC before the gross addition, and the public
files give open interest per contract, not per client. So no figure from them equals NSE's,
except by chance.

**Evidence, before any code (Claude, 17 Nov).** From `combineoi_30102026.zip` and
`BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip`, and the 3 Nov pair. Both list the same 218
stocks. `combineoi`'s "Open Interest" equals the bhavcopy's stock futures plus stock options
`OpnIntrst` on 204 of 218 stocks (30 Oct) and 200 of 218 (3 Nov); futures alone match on none.
On the rest `combineoi` is larger, never smaller: by at most 9.0e-5 of the stock's open interest
across both days. (Claude first wrote "at most 1.1e-5", which was the 95th percentile, not the
maximum; the test pinning this evidence caught it.) That the extra is BSE contracts is a guess,
`unverified`. `OpnIntrst` is in shares, so no lot-size multiplication is needed.

1. **The bound** (my derivation). Every contract has a long holder and a short holder of OI_c
   shares each. By |a + b| <= |a| + |b|, each UCC's absolute net is at most the sum of its
   positions' |delta| times their size; summed over all UCCs, each contract contributes at most
   OI_c x |delta_c| on each side. So the upper bound is 2 x sum(OI x |delta|), reached only with
   no netting. The UCCs' signed nets sum to zero contract by contract, so the lower bound is 0,
   reached only if every UCC is perfectly hedged. With the known extra open interest, whose
   |delta| is at most 1:
   **[0, 2 x sum(OI x |delta|) + 2 x the extra combineoi open interest]**, the extra term named
   as its own cause.

2. **Pass rule: inside the bound on every stock-day.** The lower bound is weak, so the
   information is in two measurements beside it:
   * the netting share, 1 - published / (2 x sum(OI x |delta|));
   * the one-side test: a published figure above sum(OI x |delta|) proves NSE counts both sides
     of a contract, since any one-side count is at most that sum. Two caveats (Claude's, 17 Nov,
     accepted): it proves both sides count only if our deltas are NSE's, since a wrong delta
     could also put a figure above the line; and it works one way only, so a figure never above
     the line would not prove that NSE counts one side.

3. **The 2a report** shows the bound check, the netting share per stock and the one-side
   indicator. Any stock-day outside the bound is listed as a break with its cause.

4. **Raised by Claude, 17 Nov; all four defaults accepted by me the same day.** The tests were
   written with them first, each marked.
   * (a) **Rounding.** NSE's delta factors are rounded to 8 decimals (#024 evidence), so each
     |delta| can be up to 5e-9 above the printed one. Default: both the upper bound and the
     one-side threshold widen by 5e-9 x OI per side, and the allowance is an argument, not a
     constant. For the stock with the most open interest that is about 11 shares a side.
   * (b) **The netting share's denominator** is 2 x sum(OI x |delta|) as decided, without the
     extra term or the allowance. Default: as decided.
   * (c) **A negative extra** (`combineoi` below NSE's own bhavcopy) is a break with its own
     cause, never clipped to 0. Default: a break.
   * (d) **Nothing to net** (sum(OI x |delta|) is 0): a published 0 is inside the bound, and the
     netting share is not computable ("sum(OI x |delta|) is zero"). A published figure above 0 is
     then outside the bound, so a break (my addition). Claude's note: that holds as stated when
     the stock also has no open interest and no extra, where the top is 0. With open interest
     whose printed deltas are all 0, the top is the allowance, 2 x 5e-9 x OI, and with an extra
     it is 2 x the extra, so a small published figure can still be inside; the bound decides,
     not the zero.

5. **The join and the report's wording** (agreed 17 Nov, after review of my two functions).
   A `NotComputable` open interest from the parser is turned into a not-computable stock-day,
   with its count, before it reaches `side_sums()`, since data is validated where it enters;
   `side_sums()` itself refuses one with ValueError. A stock-day carries one cause, the first in
   the order negative extra, below zero, above the top, so the 2a report says "first cause".

6. **Found on the first run (17 Nov 2026): every stock-day is inside the bound, and NSE's figure
   is never above the one-side sum.** Observations from
   `BhavCopy_NSE_FO_0_0_0_20261030_F_0000.csv.zip`, `Contract_Delta_30102026.csv` and
   `combineoi_30102026.zip`, and the 3 Nov set. Reproduced by `python scripts/futeq_run.py`;
   pinned by `tests/test_futeq_join.py`.
   * **The rounding allowance is derived from the file** (my choice): half a unit in the coarsest
     decimal NSE printed that day, so one coarser factor widens the whole day. Both days print
     every factor to 8 decimals, so it is 5e-9, item 4 (a)'s default.
   * **The scores.** 218 stocks in both files on both days, the same 218, none not computable.
     **Inside the bound: 218 of 218 on 30 Oct and 218 of 218 on 3 Nov,** no breaks. The bound is
     wide, so passing it proves little on its own. The stocks with a positive extra (14 and 18)
     are all inside.
   * **Above the one-side line: 0 of 436.** The netting share (median 0.5720 on 30 Oct and
     0.5797 on 3 Nov) is never below 0.5: the published figure is at or below
     sum(OI x |delta|) on every stock-day, even before the allowance and the extra. SAIL is closest on both days; SYRMA is
     furthest.
   * **My reading: consistent with a one-side count, not proof of one.** Every UCC's signed net
     sums to zero over the market, so sum(|net|) is exactly twice the net-long total. Under a
     two-side count, every stock-day would need at least 50% netting, with SAIL almost exactly
     on that line, on all 436: a suspicious coincidence. Under a one-side count (the net-long total,
     or half the gross), staying at or below the one-side sum is guaranteed, and the netting
     is smallest for SAIL and largest for SYRMA. `combineoi`'s own Open Interest column counts
     each contract once (it matched the bhavcopy on 204 and 200 stocks), which supports a
     one-side convention. The one-side test works one way only, so this stays a reading.
   * **What the sources on disk say, checked 17 Nov (Claude).** NSE Clearing's FAQ on the new
     position limits (`data/nse_clearing_faq.pdf`, updated 13 Oct 2025), question 1, repeats
     2025/79 para 5.1.2's "gross addition ... across all UCCs" and says nothing on one side or
     both. SURV70553, SURV71090, SURV75524 and the SEBI Master Circular's chapter 5 say nothing
     on it for the market-wide figure; SURV70553 para 2.2's "separately both on long and short
     side" is an entity's intraday gross limit, not the market figure. **Parked,** with the data
     it would need: first, NCL circular NCL/CMPT/65087 of 14 Nov 2024, which the FAQ's question 2
     names as the methodology for client-level FutEq OI (not on disk, not read); failing that,
     client-level positions (question 3 names member-only files,
     `F_TM_DELOI_<member>_DDMMYYYY.csv.gz`, which a public project cannot get). **Read 17 Nov
     (Claude):** NCL/CMPT/65087, 68790 and 70194 (`docs/READING.md`) do not settle it either.
     **A lead, kept with the parked question:** before 30 Jun 2025, `combineoi` carried two
     columns, "Delta Equivalent Open Interest Contract wise" and "... Portfolio wise" (68790
     para 2). Set against sum(OI x |delta|) for the same day, the contract-wise figure, with no
     netting, might show the convention. It needs a `combineoi` from before 30 Jun 2025, that
     day's bhavcopy, and deltas from `nse_delta()` under the older method in 65087's Annexure,
     since `Contract_Delta` began on 30 Jun 2025.
   * **One FAQ line bears on the extra open interest.** Question 9 says trading resumes when "the
     Combined FutEq Open Interest across all Exchanges" falls to 80% of MWPL. So `combineoi`
     spans exchanges, which fits the extra being other exchanges' contracts; the FAQ does not
     name BSE, so "BSE" stays `unverified`.

**Outcome.** Accepted 17 Nov 2026, items 1 to 5; item 6 recorded the same day. `side_sums()`
and `score_stock_day()` are mine, written in chat and put in verbatim; their 29 tests were
Claude's, written first, and 20 more were added after them to close the mutation check (35 of
35). All arithmetic stays in Decimal: `OpnIntrst` is an integer, NSE's delta factors and
published FutEq OI are Decimals, so every sum and comparison is exact.

### #026 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: `side_sums()` and `score_stock_day()` were drafted by Claude in chat and
reviewed and committed by me; the decisions behind them, listed above, are mine.

## #027: FutEq OI as a runner stage (2a), 17 Nov 2026
<!-- Authorship. Decisions 1 to 4 are mine, given on 17 Nov before any code. The split of the
     work in 5 follows row 7's (#022); the two points in 6 are Claude's, raised for my answer. -->

#025 item 2 put #026's bound into the runner once A's results were explained, and #026 item 6
explained them. The stage reads D's F&O bhavcopy and D's `Contract_Delta`, joins them
(`futeq_join.py`), scores each stock against `combineoi_D` with `side_sums()` and
`score_stock_day()`, and writes a `stage_ran` marker (#023).

1. **No new status.** The stage's outcome is CHECKED or REFUSED, as rows 6 and 7.
   * **Missing inputs are REFUSED,** with the reason "inputs missing: [files]", the files named
     by kind (item 6 (b)). One of the two files present without the other counts as inputs
     missing.
   * **Files that are present but cannot be used** get their own fixed reasons: the bhavcopy
     unreadable, the `Contract_Delta` file unreadable, or the two from different days.
   * **On a replay day without the files,** the report says "refused: inputs missing" (item 6
     (a)), never "0 breaches".
2. **Stored per stock-day:** published FutEq OI, the signed and absolute sums, the bhavcopy's open
   interest, the extra, the top of the bound, inside or not, the netting share, the one-side
   indicator and the first cause; and once per day, the rounding allowance used. Stock-days that
   are not computable (#026 item 5) go in their own table, as `row7_not_checked` does.
3. **The report** shows the summary (inside n of N, breaks by first cause, the netting share's
   spread, the count above the one-side line), the lowest and highest five netting shares, and
   every break with its first cause. The full per-stock table stays in the store, not the
   report.
4. **A break or a refusal does not change the run's outcome.** The run ends COMPLETED, as with
   rows 6 and 7.
5. **The split, as for row 7 (#022).** I write the stage function and its outcome type. Claude
   writes the paths, the store tables, the report section and the tests, tests first.
6. **Raised by Claude, answered by me the same day.**
   * (a) **"Refused: inputs missing", never "not run".** "Not run" stays reserved for no marker
     at all (#023): the stage never ran, as on a run from before it existed. On a day without
     the files the stage runs and writes REFUSED, and the report says "refused: inputs
     missing", never "not run" and never "0 breaches".
   * (b) **The missing-files reason names the kinds, not the dated files:** "inputs missing:
     F&O bhavcopy, Contract_Delta", so the replay counts at most three such reasons. (Rows 6 and
     7 name the dated files, because `Refusal` has no detail field.)

7. **Not-computable stock-days, and who wires the stage in** (my answers, 17 Nov, to Claude's
   two questions before the tests).
   * **Mirror row 7:** each not-computable stock-day gets one refusal row, subject its ISIN, and
     its row in `futeq_not_computed`, and `FutEqOutcome` checks that the two match both ways. A
     stock in the F&O bhavcopy but not in `combineoi` has no ISIN, so it stays in the table
     only, with no refusal row; it is listed, not scored, since `combineoi` is the scrip list.
   * **The wiring is Claude's, as plumbing:** the two lines in `compute_day()` and
     `write_day()`. `FutEqOutcome` and `_futeq_stage()` stay mine.

8. **"Unreadable" is a broken file, never a bug** (my decision, 17 Nov, on reviewing my
   `_futeq_stage()`). A broken download refuses the stage; it does not fail the run. So the
   bhavcopy is unreadable on ValueError, `zipfile.BadZipFile` or `zlib.error` (a zip whose
   compressed data is corrupt), and Contract_Delta on BookError, ValueError or `csv.Error`.
   Anything else still ends the run FAILED. The delta file's date is checked against D; the
   bhavcopy parser already checks its own against its filename.
   * Found while writing the tests (Claude): a NUL byte does not raise `csv.Error` on this
     Python (3.12); the csv module has read one without complaint since 3.11. The test uses a
     field over the reader's 131,072-character limit instead, which does.

**Outcome.** Accepted 17 Nov 2026, items 1 to 7, before any code; item 8 the same day, after
review. `FutEqOutcome`'s checks and `_futeq_stage()` are mine, written in chat and put in
verbatim; the tests, the types, the store, the report section and the wiring are Claude's.
Mutation check on my two functions: 35 of 35.

### #027 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: `FutEqOutcome`'s checks and `_futeq_stage()` were drafted by Claude in
chat and reviewed and committed by me; the decisions behind them, listed above, are mine.

## #028: The per-contract nse_delta() check, moved to Week 6, 17 Nov 2026
<!-- Authorship. The decision is mine, given on 17 Nov while ticking PLAN.md. The gap was
     found by Claude, compiling the tick list's evidence. -->

#025 item 2 said the FutEq OI stage "checks each contract against `nse_delta()`". #027, which
built the stage, does not do this and does not say it was dropped: the stage reads NSE's
`Contract_Delta` factors as given and never calls `nse_delta()`. Claude missed the gap on 17 Nov
when #027 was written; it was found the same day while gathering evidence for the `PLAN.md` ticks
(Week 4 D1).

1. **The gap is closed by moving the check to Week 6, not by dropping it.** In Week 6, each
   `Contract_Delta` factor is checked against `nse_delta()` as a data-quality check on NSE's
   file: a factor my own computation cannot reproduce is a finding about the input, not about
   the FutEq OI bound.
2. **Nothing changes in the stage now.** #025 item 4 allows nothing new this week, and the
   stage scores NSE's own factors, so its result on 30 Oct and 3 Nov stands without the check;
   what the check would add is evidence about NSE's file (#024 items 10 to 12 matched it on the
   NSE-listed options scored there, which is not every contract).

**Outcome.** Accepted 17 Nov 2026. `PLAN.md` Week 4 D1's second tick is left open, and Week 6
lists the check.

## #029: The data-quality monitors (C), 17 Nov 2026
<!-- Authorship. The decisions are mine. The measurements they rest on are Claude's,
     scripts/dq_measure.py, run 17 Nov over the 273 combineoi files from 1 Oct 2025 to
     9 Nov 2026 (output data/runs/dq_measure_17nov.txt, sha256 0435ee87...0bf1f; the same
     output under three hash seeds). The options in item 1 are Claude's, set out before I
     answered. -->

#021 item 6 asked for every threshold to come from the year's data, not a guess, and left open
where the thresholds live. This entry records the monitors, one item each, before any code.

1. **Where the thresholds live: `config/monitors.yaml`, with its own loader** (option B). They
   are project choices, not circulars, so in `rules.yaml` the rules loader would report each one
   as unverified on every run, which is the `book.yaml` question again (#021 item 6).
   * **Rejected, A:** `rules.yaml` with a new "project choice" source kind. It has a precedent
     (`reset_calendar`, an observation already in `rules.yaml`), but it would stop `rules.yaml`
     being regulation only, and monitor thresholds will be tuned as runs accumulate while rules
     change only with a circular.
   * **`CLAUDE.md` changed to match:** "Regulatory thresholds in `config/rules.yaml`, project
     thresholds in `config/monitors.yaml`; never hard-coded."

**The monitors** (my decisions, 17 Nov, from the measurements; thresholds go in
`config/monitors.yaml`):

2. FutEq OI jump, in utilisation points (the change in FutEq OI against the new MWPL): alert
   above 12 pts on normal pairs (just above p99.9, 11.16; 41 in the window, about 37 a year),
   above 21 pts on pairs into or out of expiry (into expiry, 0 above 21 pts; out of expiry, 1
   (KAYNES, 27-28 Oct 2026)). Alert, not quarantine: the stock is still forecast on NSE's
   figure. This changes my #021 starting position, because LICI's very large jump was real
   and NSE banned it on 5-6 Aug. A quarantine would have missed a real ban.
   * **Pairs where MWPL changed:** item 2 applies as written (FutEq OI change against the new
     MWPL), except on a split. A split is an MWPL ratio of at least x1.9 with the
     open-interest ratio within ±25% of it. No reset ratio outside a split reaches x1.9; the
     highest reset ratio is ADANIENT's, well below the x1.9 split line. So it can't catch a
     reset stock, and KPITTECH's real jump still alerts.
   * **Checked (Claude, 17 Nov).** Six of the seven MWPL moves of x1.9 or more are splits under
     the rule (CAMS, NUVAMA, MCX, KOTAKBANK, ANGELONE, LICI). HDFCAMC (25 Nov 2025) is not:
     its move fell on an expiry day, so its open interest had lost the expiring contracts and
     fell outside the ±25%. It stays under 21 pts, so no alert; item 6 gives its notice. On
     MWPL-changed pairs the rule leaves one alert in the window: KPITTECH, 30 Jun to 1 Jul
     2026, above 21.
3. Spike and revert: after a jump above the item 2 threshold, a move back of more than
   4.5 pts the next session is a notice: possible bad print. Of the 42 item 2 jumps, 6 moved
   back more than 4.5 pts (about 5 a year), LICI among them, which NSE acted on; so it is a
   notice, not an alert.
4. Row count: a drop of more than 4 rows (the year's largest) is a notice; more than 10
   (about 5% of 208) refuses the file.
5. MWPL on a reset day: a ratio outside exactly 2/3 to 3/2, with 1 share allowed for rounding,
   is a notice, unless open interest scales by about the same ratio (a split). "About the same
   ratio" uses the item 2 split rule, not a separate tolerance, because DRREDDY's sits on
   the ±25% edge and must stay a notice. Notice, not alert, because the cap is parked and
   unchecked against a circular.
   * **Checked (Claude, 17 Nov):** 3 notices across the 4 observed resets (ADANIENT and
     DRREDDY above 3/2, ZYDUSLIFE just under 2/3); MCX is exempt as a split. Written
     as the decimal x0.6667, the band would have fired 8 times, on stocks capped at exactly
     2/3 and rounded to whole shares.
6. MWPL on other days: one or two stocks is a notice to check for a corporate action;
   three or more on the same day is an alert (never seen outside a reset).
7. F&O list: additions, exits, ISIN changes, renames and one-session absences are notices.
   An addition on any day other than the session after an expiry, or an exit other than on
   expiry day or after two sessions at zero OI, is an alert (all 26 and 17 followed those
   patterns).
   * **An addition** is a stock whose ISIN and symbol have never appeared before in the
     store's history; returns and ISIN changes stay notices.
   * **On the day a stock vanishes,** an exit cannot be told from a one-session absence. So
     TATAMOTORS (13 Oct 2025), HINDUNILVR (4 Dec 2025) and VEDL (29 Apr 2026) would each have
     alerted on day one, then become an absence notice when they returned. That is the
     intended behaviour.
   * **More than 4 stocks vanishing on the same expiry day alerts for all of them** (added
     17 Nov, from Q2 of the explain-back check). Without it, a file cut short by up to 10 rows
     on an expiry day raises only notices, because each missing stock looks like a normal
     expiry-day exit, and the forecast runs without those stocks. The most that ever vanished
     on one expiry day was 4 (30 Dec 2025). Alert, not refuse, because a genuine large exit is
     possible and a person should decide.
     * **Checked (Claude, 17 Nov):** 0 alerts in the window. Of the 13 expiry days, 10 had no
       stock vanish, 2 had one (SYNGENE 30 Mar 2026, SAMMAANCAP 30 Jun 2026) and 1 had four
       (CYIENT, HFCL, NCC, TITAGARH, 30 Dec 2025). The 11 exits listed at zero leave two
       sessions after expiry, not on it, so they never count here.
8. FutEq OI above Open Interest is an alert (never seen). A zero value is an alert, except
   a notice for a stock exiting F&O.
   * **Exiting** means zero open interest on an expiry day, or still zero the session after.
     All 22 zero stock-days in the window fit it (11 on expiry day, 11 the session after).
9. Lot sizes: parked, needs about 250 F&O bhavcopies.

**Principle:** refuse only when the file is clearly broken; otherwise alert or notice, because a
monitor that silences real data is worse than one that asks a person to look.

**My explain-back, 17 Nov, before any code** (checked by Claude; the four tightenings are
Claude's, accepted by me):
* **Item 2, FutEq OI jump.** It catches a sudden move in a stock's FutEq OI that could push it
  towards or into a ban. That's either a real build-up the desk must see, or a bad print. It
  alerts rather than quarantines, because quarantine would silence real data: LICI's 80-point
  jump was real, and NSE banned it on 5-6 Aug. Pairs into or out of expiry get a higher
  threshold, because big moves are normal then. Splits are skipped, because the share count
  changes without any real change in position.
  * *Tightened:* it works both ways: a false fall can release a ban early (RBLBANK's large fall).
  * *Tightened:* the expiry mechanism is `combineoi` dropping the expiring contracts on expiry
    day, and new contracts opening the session after.
* **Item 3, spike and revert.** It catches the pattern a bad print leaves: a big jump that
  comes back the next session. It is only a notice, because it is seen a day late and real
  moves revert too. LICI did.
* **Item 4, row count.** It catches a file that is cut short or missing stocks. A drop of more
  than 10 rows means the file itself is broken, so that is the one case where we refuse the
  file. A smaller drop is a notice, and item 7 alerts on each missing stock anyway.
  * *Tightened:* a row count is needed because a cut-short CSV still parses cleanly and
    `combineoi` has no checksum, the same lesson as `fo_secban` on 5 Nov. (And "item 7 alerts
    anyway" held only off expiry days, which item 7's 4-stock rule now closes.)
* **Item 5, MWPL on a reset day.** It catches a reset that moves a stock's limit outside the
  usual 2/3 to 3/2 band. It is a notice, because that band is my observation, not a rule
  checked against a circular. Splits are exempt.
* **Item 6, MWPL on other days.** One or two stocks usually means a corporate action such as a
  split, so it is a notice to check. Three or more on one day has never happened outside a
  reset, so it points to a bad file or an unannounced rule change, and it alerts.
* **Item 7, F&O list.** It catches stocks appearing or disappearing outside NSE's normal
  pattern. Additions only come the session after an expiry; exits come on expiry day or after
  two sessions at zero. Anything else could be a dropped row, so it alerts. Normal changes are
  notices, so the list still gets recorded.
* **Item 8, impossible values.** FutEq OI above Open Interest, or a zero, should not happen, so
  each is a likely data error and alerts. A zero on a stock exiting F&O is expected, so that is
  only a notice.
  * *Tightened:* the reason is "never seen, and impossible under the one-side reading" (#026's
    parked question), not "can't happen".

**Outcome.** Item 1 accepted 17 Nov 2026. Items 2 to 9 given 17 Nov and revised the same day
after Claude's check against the measurements (items 2, 3, 5, 7 and 8); item 7's 4-stock rule
added the same day, from the explain-back check. Explain-back done 17 Nov. Code next.

**Readings where #029 was silent** (Claude's, written into `tests/test_monitors.py`; confirmed by
me 17 Nov, before I wrote the conditions):
1. Item 4's drop is net: yesterday's row count minus today's.
2. Item 6: with 3 or more stocks changed on a non-reset day, every one of them alerts.
3. Item 7: a symbol seen before, arriving under a new ISIN on a later day, is a return (notice),
   not an addition.
4. Item 7: "after two sessions at zero" is at least two (`>=` in `monitors.yaml`); with fewer
   earlier sessions on hand it cannot be confirmed, so it alerts.
5. Item 3: yesterday's jump uses yesterday's own threshold; a split today is not a move back.
6. Item 8: zero means Open Interest or FutEq OI is zero; FutEq OI equal to Open Interest is not
   above it.
7. Items 2, 5, 6 and 8 compare only stocks in both sessions; appearing and vanishing are item 7's.
   * **Corrected for item 8, 18 Nov (my decision, after Claude's review):** reading 7 does not
     apply to item 8. Item 8 checks every stock in today's file, a stock new today included,
     because its checks need only today's row; it reads yesterday only for "still zero after an
     expiry", and a stock with no row yesterday cannot be still zero, so its zero alerts. Found
     in review of my first version, which looped over the stocks in both sessions and so never
     checked a stock on its first day (26 additions, 3 returns and 5 ISIN changes in the window).
     Reading 7 stands for items 2, 5 and 6, which compare two days.

### #029 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: the nine monitor functions in `monitors.py`, and the fix to
`impossible_values` (item 8), were drafted by Claude in chat and reviewed and committed by me;
the decisions behind them, listed above, are mine. The item 8 correction of 18 Nov, that every
stock in today's file is checked, a stock new that day included, was my decision after Claude's
review of my first version, as recorded above.

## #030: The data-quality monitors in the runner, 18 Nov 2026
<!-- Authorship. Decisions 1 to 5 and 7 are mine, given on 18 Nov before any code; the options
     for each were Claude's. The plumbing in 6 is Claude's, approved by me. -->

#029's monitors are written and tested but nothing calls them. This entry says how the runner
does. Every stage reads `combineoi_D`, and a missing `combineoi_D` already refuses the whole run
(`RunRefused`, #019 item 2).

1. **An item 4 REFUSE refuses the whole run,** with the reason "combineoi refused by the
   data-quality monitors", and the monitor findings are written first so the report shows
   them. A broken `combineoi` is treated the same as a missing one.
   * Rejected: completing the run with every stage refused (the same effect, but a COMPLETED run
     with nothing computed), and mapping D's ban list through yesterday's `combineoi` (a file the
     monitors did not check today).
   * D+1 then runs as after any day with no stored official state (#012): only in-band stocks
     refuse their forecast.
2. **D-1, D-2 and the seen history all come from the files in `data/`,** not the store, so the
   monitors work on a fresh store and in a replay started on any day.
3. **A missing or refused D-1 refuses the monitors stage with its reason; nothing else is
   blocked.** A missing D-2 does not refuse: only the sessions that exist are passed, so item 3
   finds nothing and item 7's zero rule alerts, which is the safe direction.
   * **The hole, recorded:** on the first session, or after a missing day, item 4 cannot run,
     so a cut-short `combineoi_D` goes unchecked and the other stages use it.
4. **Findings never change the run's outcome.** ALERTs and NOTICEs are stored and reported; the
   Week 5 alerts read them from the store.
5. **The report's section 9 lists every finding,** grouped REFUSE, ALERT, NOTICE, with its
   monitor, stock and reason; a refused stage shows "Refused: <reason>".
6. **Plumbing (Claude's, approved):** the monitors run first in `compute_day`, before anything
   uses the file; a `stage_ran` marker `monitors` (CHECKED or REFUSED); one table,
   `monitor_finding`, keyed on day and a sequence number, since item 8 can give one stock two
   findings; a store whose CHECKs predate the new stage is refused at open; `RunPaths` gains
   `monitors_config`.
7. **The time-box (my decision, overriding #025 item 4 for this wiring only):** the wiring is
   finished properly however long it takes, because the monitors protect nothing until they are
   wired in. If it runs past 18 Nov, `progress.md` records how far over it went and what moves.

**Outcome.** Accepted 18 Nov 2026, before any code.

### #030 addendum: findings kept on every refusal after the monitors ran, 18 Nov 2026
<!-- Authorship. The decision is mine, given on 18 Nov from Claude's three options. The
     plumbing is Claude's, as #030 item 6's wiring was. -->

Found 18 Nov in the interview answers: only `CombineoiRefused` carries the monitors' outcome,
so a run refused after the monitors ran for any other reason (today only "ban list symbols not
in combineoi") stores no findings, although the monitors may have seen the cause.

1. **Every `RunRefused` raised after the monitors ran carries their outcome, and `run_day()`
   stores it before logging the refusal** (option B). This generalises #030 item 1. The refused
   page already shows section 9 whenever a `monitors` marker exists. A refusal raised before the
   monitors ran (the date gate, a missing `combineoi_D`) carries none and stores nothing, as now.
   * **A FAILED run still stores nothing.** A failure is a bug, not a finding; the day
     transaction rolls back, as #019 says.
   * **Rejected, A:** leave it and record the gap. The ban-list refusal is the case where a
     dropped row is most likely, so it is where the findings matter most.
   * **Rejected, C:** write the findings in their own transaction as soon as the monitors finish.
     It breaks #019's compute in memory, write once, and a FAILED run would leave findings
     behind with no day.
2. **Tests first,** before D.

**Outcome.** Accepted 18 Nov 2026, before any code.

### #030 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: `MonitorsOutcome.__post_init__` and `_monitors_stage` in `runner.py`
were drafted by Claude in chat and reviewed and committed by me; the decisions behind them,
listed above, are mine.

## #031: The circular watcher (D), 18 Nov 2026
<!-- Authorship. The decisions are mine, given on 18 Nov before any code; the options for each
     were Claude's, set out before I answered. The staleness condition and what a logged
     circular does to a rule are mine to write; the plumbing, store, report, CLI and tests are
     Claude's, tests first. -->

#021 item 7 made the circular watcher manual and daily, and #010's addendum rules out automated
collection from NSE. Pulled forward from Mon 23 Nov (PLAN Week 4 D4) because Week 4 is ahead of
plan; time-boxed to 1 day (#025 item 4). If it runs over, I stop, record what is left, and move
it to Week 6.

1. **A check, and what it records** (option b). A check is me looking at a source's circulars
   page by hand. Each check records:
   * when it was made (the time of recording, always now: **no backdating**, because nobody can
     look at yesterday's page as it was yesterday);
   * which sources were looked at, from three: **NSE circulars, NSE Clearing circulars and SEBI
     circulars.** NSE Clearing because the penalty circulars come from there (`SPEC.md` row 12);
   * for each source, **the newest circular number seen**, so a check is evidence, not a tick,
     and the next check knows what is new since;
   * the result: "nothing relevant", or the number of circulars logged (item 3).

   **Staleness is per source:** a check of SEBI alone says nothing about NSE.

2. **The session a check covers** (option a). A check dated d covers the latest session on or
   before d, by the verified calendar: a Saturday check covers Friday. A special session that has
   a session in the calendar (Muhurat) counts as a session. A check dated outside the calendar's
   coverage is refused, never guessed.

3. **Logging a circular, and what it does to a rule.**
   * **A logged circular records** its issuer (one of item 1's three), number, circular date,
     effective date, my one-line summary in my own words, and the targets it affects.
   * **Targets** (option ii): `rules.yaml` dotted paths, checked against the rules loader, plus a
     closed list of three non-rule targets: `calendar`, `expiries` and `file_formats`. The
     holiday circular is the reason the check is daily (#021 item 7), and it touches the
     calendar, not `rules.yaml`.
   * **Effect: under review** (option b). The rule stays in use. Every run until the circular is
     resolved records each open target in `run_log`'s `rules_status`, in a third bucket,
     `under_review`, beside `assumed` and `unverified`, and the report names it. Every target
     goes in, `calendar`, `expiries` and `file_formats` included, or a holiday circular would
     never show in `run_log`.
   * **Resolved** as either "applied" or "no change, because ..." with the reason. **The tool
     never edits `rules.yaml`;** I do, by hand, with its source and verified date.
   * **Rejected, c:** marking the rule unverified until I update it. A circular often takes
     effect later than it is published (2025/79's measures ran from 1 Jul to 6 Dec 2025), so the
     old rule stays right until then; and no stage catches `UnverifiedRuleError` today, so the
     run would fail instead of refusing a stage. **Rejected, d:** refusing the stages that use a
     rule once its effective date passes unresolved; it needs a rule-to-stage map that does not
     exist, and does not fit the day.

4. **Logged, read and applied are three separate stages** (option a). Logged (in the check log)
   means seen and relevant. Read means in `docs/READING.md`, with size and checksum, as every
   circular read already is. Applied means cited in `rules.yaml` and `SPEC.md`. **Either
   resolution, "applied" or "no change, because ...", is accepted only when the circular's
   number appears in `docs/READING.md`:** I cannot decide a circular does not affect me without
   reading it. The tool never writes to `READING.md`.

5. **The warning, and blocking.**
   * **One missed session warns** (option a), per source, with the line "<source> circulars not
     checked since <date>" in the **report header**, not in a section.
   * **It never blocks a run** (option i), as #030 item 4: findings never change the outcome.
   * **D's report counts only checks covering sessions up to D,** so a later check never erases
     a missed day.
   * **The start date is the session the first check covers** (a Saturday first check covers
     Friday, so Friday's report counts it); a report for a day before it reads "not tracked",
     not a warning.
   * The threshold and the start date live in `config/monitors.yaml` (project choices, #029
     item 1).

6. **Where the log lives** (option c). **Committed append-only CSVs are the record**:
   `docs/circulars/checks.csv` and `docs/circulars/logged.csv`, read through a loader that
   validates them. Each run stores their checksums in `run_log`, as it does for `rules.yaml`.
   * **Rejected, a:** the store alone. It lives in `data/`, which is gitignored, so a fresh
     store (which the supersede work may need) would lose every check.

7. **What counts as relevant.** A circular is logged if it touches any of: position limits;
   MWPL; the ban period; entity limits; delta or FutEq OI; penalties (`SPEC.md` row 12); trading
   holidays and special sessions; expiry days; F&O inclusions and exclusions (which the
   monitors' parked expiry-day gap needs, #029 item 7); or the formats of the files the engine
   reads. Lot sizes stay parked (#029).

**Outcome.** Accepted 18 Nov 2026, before any code.

### #031 addendum: the build plan's five points, 18 Nov 2026
<!-- Authorship. Approved by me on 18 Nov, before any code; the five points are Claude's,
     raised with the build plan. -->

1. **Resolutions go in a third append-only file, `docs/circulars/resolved.csv`.** Amends item 6:
   resolving a circular inside `logged.csv` would edit a row, and the log is append-only. So the
   record is three committed CSVs (checks, logged, resolved), and each run stores all three
   checksums, with `docs/READING.md`'s, since acceptance reads it.
2. **The report header always carries a circulars line,** "checked for this session" included,
   so a missing line never reads as "fine" (#015's lesson: an absence says nothing).
3. **`under_review` is computed at run time,** like `assumed` and `unverified`: what the run
   actually used. The staleness line stays as of D (item 5).
4. **An unreadable check log never blocks a run** (item 5). The run goes ahead, the report
   header says the log is unreadable and why, and `run_log` records `under_review` as
   `["circular_log_unreadable"]`, because an empty list would say "nothing under review".
5. **A circular's number is written exactly as `docs/READING.md` writes it** (for example
   `SURV70553`, `SEBI/HO/MRD/TPD-1/P/CIR/2025/79`), because acceptance (item 4) is a
   whole-token match on it.

**Noted, the honest limit:** a committed CSV can be edited by hand. The loader's time-order check
stops casual backdating; the git history is the audit trail.

**Outcome.** Accepted 18 Nov 2026, before any code.

### #031 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: `staleness()` and `review_state()` in `circulars.py` were drafted by
Claude in chat and reviewed and committed by me; the decisions behind them, listed above, are
mine. The fix to `staleness()`'s count after review, so that the sessions before
`tracked_from` no longer count as missed, is mine (`progress.md`, 18-19 Nov).

## #032: The synthetic prop book (Week 4 D5), 19 Nov 2026
<!-- Authorship. The eight decisions and the time-box are mine, given on 19 Nov before any
     code; the options for each, the Contract_Delta constraint, the reset candidates and the
     exact-limit search were Claude's, set out before I answered. I design the positions and
     the expected breaches; Claude writes the files, the plumbing and the tests, first. -->

Row 7 is built and wired (#016, #022) but has had no book to run on. This puts one in
`data/book/`, designed so that row 7 fires on purpose on known days, and so that every
outcome row 7 can give is seen at least once on real NSE files.

**Time-box: 1 day, my decision** (as #025 item 4). If it runs over, I stop, record what is
left, and move it to Week 6. Nothing new: anything new found on the way is parked with the
data it would need.

**The constraint that shaped it** (Claude's finding, checked against the code and the files):
* Row 7 refuses on any day without that day's `Contract_Delta`, even for a futures-only book
  (`_entity_limit_stage()` step 2). On disk there were two: 30 Oct and 3 Nov 2026.
* No stock's MWPL changed from 29 to 30 Oct or from 2 to 3 Nov 2026 (all 218 compared). In
  the window MWPL falls only at the quarterly resets; every single-stock change between them is
  a rise (`dq_measure_17nov.txt`, section 6). So a passive breach from an MWPL cut needs a
  reset day's `Contract_Delta`.
* The unknown-account refusal stops the whole stage, so it needs a day to itself.

1. **The window, and the start date moves to 30 Sep 2026.** This amends #016 addendum 2's
   declared date (1 Oct 2025). That date was chosen so the book would start where the replay
   does, but row 7 cannot run on 1 Oct 2025 without a `Contract_Delta` for it, so a book
   starting there would show nothing on its first day. Every day before 30 Sep 2026 now
   refuses row 7 as "before the book's start date", which says so plainly.

   | Day | What it shows |
   |---|---|
   | Wed 30 Sep 2026 | the declared start: any breach has cause UNKNOWN (`NoPriorDay`) |
   | Thu 1 Oct 2026 | the quarterly reset: a passive breach, holdings unchanged, MWPL cut |
   | Fri 30 Oct 2026 | an active breach: a trade over the 29 Oct book takes a holder over |
   | Tue 3 Nov 2026 | a clean day, with a position exactly at each of the three limits |
   | Wed 4 Nov 2026 | a position in an account missing from `accounts.csv`: row 7 refused, run COMPLETED |

   I download `Contract_Delta` for 30 Sep, 1 Oct and 4 Nov 2026 by hand (#010 addendum).
   The book also holds 29 Oct and 2 Nov, as the day before 30 Oct and 3 Nov. On every other
   day row 7 refuses as "missing: Contract_Delta_...", which is expected, not a failure.

2. **The entities:** one synthetic trading member (a member code that is plainly not a real
   NSE one) with one proprietary account; two clients with one UCC each; a third client with
   two UCCs, one long and one short, so the gross-add across UCCs is seen (#016 decision 2);
   and one UCC that is not in `accounts.csv`.
   * **In scope**, of `rules.yaml`'s seven `entity_limits`: `client_nri` (10%),
     `tm_proprietary` (20%) and `tm_prop_plus_client` (30%).
   * **Out of scope:** `fpi_cat_1`, `mutual_fund`, `fpi_cat_2_other` and
     `fpi_cat_2_individual_family_corporate`. The engine and its tests cover them (#016
     decision 1 and addendum 1a); the book does not hold them.

3. **The stocks.** BANDHANBNK, MANAPPURAM and LICHSGFIN for the breaches, the three most
   utilised stocks on 30 Oct and 3 Nov outside the ban list (all in the 80-95% band). CDSL for
   exactly at the limit: on 3 Nov its 10%, 20% and 30% of MWPL are whole numbers of lots
   exactly (only CDSL and BOSCHLTD allow that on those days). For the passive
   case, a stock whose MWPL fell at the 1 Oct 2026 reset, chosen from the candidates below.
   SAIL and KAYNES are kept out: banned on every book day.

4. **Futures plus one option on one breach stock.** The at-limit case stays futures-only, so
   its G is a whole number of shares that can equal the limit exactly.

5. **Plausibility: each holder's gross FutEq is at most about 25% of NSE's published FutEq OI
   for that stock that day.** The at-limit case is exempt and flagged as a boundary case: CDSL
   is lightly utilised on 3 Nov, so a client exactly at 10% holds more than the 25% cap of the
   market and the member at 30% most of it.

6. **Parked to Week 6: the passive reason text for futures.** When the holdings did not add
   and MWPL is unchanged, `_passive_mechanism()` says "delta factors moved". For a futures
   position already over the day before, that is false: a future's factor is always 1, so it is
   a continuing breach. The book's passive case is an MWPL cut, so it does not hit this. Needs:
   no data; my change to the reason text, with a test.

7. **`data/book/` stays out of git,** with the expected cases in `data/book/expected.csv`. A
   size exactly at a limit gives away the real MWPL, and the public repository must hold no
   NSE values. The run already records the book's checksums (#022 item 3).

8. **The position reader's short and long rows, fixed first, in one commit, test first.** A
   row shorter than the header crashes `load_books()` with an AttributeError (`.strip()` on
   None); a row longer than the header is read with its extra fields silently dropped. Both are
   a broken file, so both raise BookError (#027 item 8). The `Contract_Delta` reader's long-row
   case stays parked, as recorded on 17 Nov.

**The reset candidates** (Claude's, from `combineoi` 30 Sep and 1 Oct 2026). 67 stocks' MWPL
fell. These eight pass decision 5 for a holder just over 10% of the new MWPL on both days,
are not banned, and leave room to be permitted on 30 Sep. Largest cut first: GLENMARK,
APLAPOLLO, YESBANK, IDEA, AMBUJACEM, INDUSINDBK, PNB, WIPRO. (Their ratios and utilisations
were a table here; removed on 11 Dec under #037 item 5.)

**Settled the same day, my answers to the three points left open:**
* **GLENMARK carries the passive case,** the largest cut of the eight.
* **BANDHANBNK is held only from 29 Oct.** It is on the ban list for 1 Oct 2026, and with
  `Contract_Delta` for 30 Sep and 1 Oct on disk row 6 runs on 1 Oct (and on 4 Nov, with 3 and
  4 Nov). Holding it from 29 Oct keeps row 6 out of 1 Oct; no book stock is banned on 4 Nov.
* **Lot sizes for the October 2026 contracts** come from the F&O bhavcopies for 30 Sep and
  1 Oct 2026, which I download by hand with the three `Contract_Delta` files. The 30 Oct and
  3 Nov bhavcopies do not carry them: the October contracts expired on 27 Oct.

**Item 8's fix (`62415b5`) and what it left, parked to Week 6 with my direction.** A broken
`positions.csv` still fails the whole run, now as a BookError naming the line, because rows 6
and 7 do not catch a BookError from the book; a broken `accounts.csv` or `holders.csv` only
refuses row 7 ("reference data could not be loaded"). The two book inputs disagree. **My
direction: both refuse**, per #027 item 8, a broken file refuses its stages and never fails
the run. Needs: no data; a test-first change to rows 6 and 7 in the runner.

**The positions, my design, 19 Nov 2026.** One synthetic member `SYNTM` with `PROP`; clients
`C1` and `C2`; client `C3` with `C3A` (long) and `C3B` (short); `X9` on 4 Nov only, not in
`accounts.csv`. October futures (expiry 27 Oct) on 30 Sep and 1 Oct, November futures (23 Nov)
from 29 Oct, and one November LICHSGFIN call held by C2 from 29 Oct. (The sizes in lots were
in the table below; removed on 11 Dec under #037 item 5, since a size near a limit gives away
the MWPL, as item 7 says. They are in `data/book/`.)

| Day | What I designed | Expected |
|---|---|---|
| 30 Sep | C1 LICHSGFIN just over its 10%; PROP MANAPPURAM just over its 20%; C2 GLENMARK and PROP CDSL under their limits | C1 10% and PROP 20% breached, cause UNKNOWN; the rest permitted |
| 1 Oct | GLENMARK unchanged; LICHSGFIN and MANAPPURAM cut back under their limits, so no breach continues | C2 GLENMARK 10% breached, PASSIVE, "MWPL cut from ... to ..." |
| 29 Oct | yesterday's book for 30 Oct | row 7 refused: no Contract_Delta |
| 30 Oct | C1 BANDHANBNK raised to one lot over its 10%; PROP LICHSGFIN raised | C1 10% breached ACTIVE, one lot over; the member's 30% LICHSGFIN breached ACTIVE, only because C3 counts gross |
| 2 Nov | yesterday's book for 3 Nov | row 7 refused: no Contract_Delta |
| 3 Nov | CDSL exactly at 10%, 20% and 30% | everything permitted; the 30% case is also the test of the float guard in `Threshold.compare()` (0.30 as a float is below 0.3) |
| 4 Nov | as 3 Nov, plus a small X9 MANAPPURAM position | row 7 refused as a whole stage; the run COMPLETED |

Checked by Claude against the files before they were written: every contract is in its day's
`Contract_Delta`; the October lot sizes match the 30 Sep and 1 Oct bhavcopies; every size is
under decision 5's cap on its own day but the exempt CDSL pair (above it on 3 and 4 Nov);
combined LICHSGFIN stays under its cap on 29 Oct and 3 Nov at the call's real delta.
Corrected: a dropped digit in BANDHANBNK's 10% limit as first written.

**Parked to Week 6: decision 5 measures against the stock, not the contract.** The nearest
strike to the money on 30 Oct had almost no open interest in the whole market, so the planned
size in it would have been many times the market; the 25% rule passed it, because it
compares a holder with the stock's total FutEq OI. A strike with more open interest was
used instead. Needs: no new data; each contract's open interest is in that day's
F&O bhavcopy.

**Outcome.** Accepted 19 Nov 2026, before any code. `config/book.yaml`'s start date changes
with the book's files.

**Result, 19 Nov 2026: row 7 found every case as designed.**
* `tests/test_book_local.py` (Claude's, written before the first run; local only, it skips
  without `data/book/expected.csv`) runs the seven book days in order into a temporary store:
  47 tests, every day COMPLETED, exactly the designed checks on each checked day (none
  missing, none extra, nothing not checked), each check's verdict, cause, gross, limit, excess
  and reason, and the three whole-stage refusals.
* **Positive control first:** a copy of `expected.csv` with the 3 Nov CDSL 30% case marked
  breached failed exactly that one test, 1 of 47; then the real file passed 47 of 47.
* `expected.csv`'s figures were worked out by plain arithmetic, not by the engine, from my
  lots, NSE's MWPL and NSE's factors; the script also derived each cause and would have
  stopped on any disagreement with my design. None disagreed.
* Seen on the way, not designed: row 6 ran (CHECKED) on 1 Oct and 4 Nov, where both days'
  `Contract_Delta` are on disk, and refused on the other five days; the book holds no banned
  stock on any day, as decided above.
* Full suite: 1,940 pass.
* The five files downloaded by hand for it, sha256:
  `Contract_Delta_30092026.csv` 6,727,195 bytes `8b681984c8c874ba7d273fafdffe8db87833b900a4313043a5321f931c383509`;
  `Contract_Delta_01102026.csv` 6,506,174 bytes `0e4692887ac68f1334218b7b8d13b033d49bc1a4ffddfa9faa1931fcbe13b45c`;
  `Contract_Delta_04112026.csv` 6,927,468 bytes `83d95242fc16874cc23b9ec3870d8e3d5a8d30a560f4bb15a3fa76aa8f6ca012`;
  `BhavCopy_NSE_FO_0_0_0_20260930_F_0000.csv.zip` 1,066,681 bytes `874f28a682ab426c6bed57ecb9ddaa3c81500e909a6ae675a699d52010d788bc`;
  `BhavCopy_NSE_FO_0_0_0_20261001_F_0000.csv.zip` 1,048,928 bytes `d44a052b79a3961910f74783960ebbd5043696dbed39e7fb86ec84929fd60338`.
  NSE's reports page redirected nseindia.com to nseindia.in and served these from
  `nsearchives.nseindia.in`; earlier downloads are recorded as `nsearchives.nseindia.com`.
* **Time-box:** inside its 1 day (19 Nov), so nothing moves to Week 6 but the three parked
  items above.

## #033: The penalty calculator and the Telegram alerts (Week 5 D1), 19 Nov 2026
<!-- Authorship. The decisions are mine, given on 19 Nov before any code; the options for each, and the FAQ findings (FAQ 11's figures, the clearing member,
     the circulars not on disk, FAQ 10's 2 PM delta), were Claude's, set out before I answered.
     I write the penalty formula, the one-per-entity rule and the alert conditions; Claude
     writes the loader checks, the CM reader change, the store, the stage wiring, the report,
     the sender, the alert log, the CLI and the tests, first. -->

Pulled forward from Thu 26 Nov (PLAN Week 5 D1), because we are about a week ahead of plan.

**Time-box: 1 day, my decision.** Started 18:20 on 19 Nov. A day is 5 hours (PLAN's daily
rhythm), so it ends about 23:20. Claude does not stop on its own: it tells me when about 2 hours
remain (about 21:20) and again when the time-box ends, and I decide then whether to stop or go
on. If I stop, Part 1 is finished first, and what is left of Part 2 moves to Week 6 with what it
needs. Nothing new: anything found on the way is parked with the data it would need.

**The source, read 19 Nov 2026:** `data/nse_clearing_faq.pdf`, updated 13 Oct 2025, sha256 as
in `docs/READING.md`.
* **FAQ 16 (page 7), entity limits.** Charged to the clearing member, for every day of
  violation, on the excess quantity over the allowed quantity, valued at the close in the normal
  market of the CM segment: 1% of that value or Rs 1 lakh per entity per stock, whichever is
  lower, with a minimum of Rs 5,000 per entity per stock. The answer cites no circular.
* **FAQ 11 (page 6), the ban period.** Almost the same words and the same figures. It also opens
  with "violation of position limits", so it is not proven to be the same rule as FAQ 16
  (#016 decision 5 stands). The ban-period rate moves from "not found" to "FAQ only". The
  circulars behind it, NCL/CMPT/70085 and 70555, are not on disk; nor are FAQ 17's 70271, 70316
  and 70585.
* **FAQ 10 (page 5).** The ban period values Day 2's end-of-day positions at Day 2's 2 PM delta
  (SPAN `i04`). Row 6 uses the end-of-day `Contract_Delta`, so its excess is not exactly NSE's.
* **FAQ 14 (page 6).** On expiry day, a rise in a banned stock's FutEq caused by near-month
  contracts expiring is passive and not penalised. That is the ban period on expiry day only;
  `docs/doubts.md` entry 9 (an entity limit after an MWPL cut) stays open.

**The CM bhavcopies, downloaded by hand 19 Nov,** read with `parse_cm_bhavcopy()`: one CSV in
each, the trade date the filename's, no unreadable close, and an EQ close for all five book
stocks on each day. These are the book's only breach days (3 Nov has none; 4 Nov is refused).
* `BhavCopy_NSE_CM_0_0_0_20260930_F_0000.csv.zip` 206,815 bytes, 2,669 EQ rows,
  `0ece4833d287f504885258a40edc21fd6368632849b87add88d288f1ef0d4a59`
* `BhavCopy_NSE_CM_0_0_0_20261001_F_0000.csv.zip` 208,712 bytes, 2,662 EQ rows,
  `ccc5fb27872716bbcc99d2d87e522ab304f6620e11c3a5045c30e1ff25cbfb73`
* `BhavCopy_NSE_CM_0_0_0_20261030_F_0000.csv.zip` (already on disk) 203,326 bytes, 2,703 EQ
  rows, `ce2b0e6615bbc48990bb32ab081f85568451bb6f16fc54bff7d786faa7d2ca44`

### Part 1: the penalty calculator

1. **What is priced: row 7 only** (option c). Row 6 shows its base, the increase in shares and
   its value at D's close, with no rupee amount. Two reasons beside the rate: row 6 is per
   (tm, ucc) and the penalty is per entity (doubts entry 7), so an entity with two UCCs would
   pay the Rs 5,000 minimum twice; and row 6 uses end-of-day factors, not FAQ 10's 2 PM ones.
2. **The figures are assumed, not verified** (option b). A new block,
   `single_stock.entity_limits_penalty`, with `rate`, `cap_rupees`, `floor_rupees`,
   `price_basis` and `charged_per`, each with `verified: null` and a source beginning
   "ASSUMPTION: NSE Clearing FAQ Q16, page 7; circular not on disk". The loader tags them
   assumed and every report footer names them. I write the values and citations by hand.
3. **The formula:** penalty = max(min(rate x excess x close, cap), floor), only where the
   excess is above zero. Exact decimals in the store, paise in the report; no rounding the
   source does not state. A tiny excess still costs the Rs 5,000 minimum, with a test.
4. **One penalty per (entity, stock, day), on the larger of the excesses.** FAQ 16 says per
   entity per stock, and a trading member is one entity, so its 20% and 30% breaches on one
   stock on one day are one penalty, on the larger excess. Both checks are still shown. **The
   choice of the larger excess is an ASSUMPTION:** the FAQ does not say how two limits of one
   entity combine. Each penalty is attributed to the holder whose limit it is (the TM for 20%
   and 30%, the client for 10%), with a note that NCL collects from the clearing member. A
   client's 10% and its TM's 30% on the same stock are two entities, so two penalties. The book
   has no day with both of a TM's limits breached on one stock, so this is a unit test.
5. **The price: day D's CM close** (EQ series `ClsPric`), because the penalty is for every day
   of violation. The excess is already in FutEq shares, so it is valued as excess x close; not
   at option premiums, and not as lots x lot size. A CM file is needed only on a day with a
   breach. A breach with no close is refused with its reason, never priced at 0.
6. **Passive breaches: every breach is priced** (option a), with separate totals for active,
   passive (exemption open, doubts entry 9) and unknown. There is never one total that hides
   which part is open.
7. **The result goes in the store and the report** (option b), with its own `stage_ran` marker,
   `penalty`, so a missing CM file can never touch row 7's verdicts.

### Part 2: the Telegram alerts

8. **What alerts:** changes to the forecast ban list (new entries and exits); any disagreement
   with NSE's ban list; row 6 and row 7 breaches, row 7 with its cause and penalty; any
   whole-stage refusal; monitor ALERTs and REFUSEs (NOTICEs counted only); a run REFUSED,
   FAILED or ABANDONED; and a stale circular check.
   * **Dropped on purpose: "breaks older than 2 days".** The break workflow (automation 8) is
     not built, so nothing ages a break.
   * **Dropped on purpose: "late files".** There is no file watcher and no scheduled run (#010
     addendum, #020); a missing file is already a refusal ("missing: ...") and alerts as one.
9. **The message: one plain-text summary per run,** with the date, outcome, counts and the worst
   items, cut before Telegram's 4,096 characters with "see the report". Plain text, so a symbol
   like `M&M` cannot break the send.
   * **No duplicates:** an `alert_sent` record outside the day's transaction, like `run_log`,
     keyed on the day and the message's hash. The same results give the same hash and nothing
     is sent again.
   * **At-least-once:** send, then record. For a risk alert, a duplicate is better than a lost
     one.
   * **When:** the runner calls it after the run's outcome is written, wrapped so it can never
     fail the run; `python -m sentinel.alerts DATE` resends by hand.
10. **The token and chat id: `dotenv_values(".env")`** (option a), never `os.environ`. If either
    is missing, nothing is sent and the footer says "alerts: not configured". The token is
    scrubbed from every error message before it is stored or printed (the API URL contains it),
    with a test.
11. **A failed send: one try with a timeout** (option a), recorded as "not sent: <scrubbed
    reason>"; resent with the command. It never changes or fails the run (#030 item 4).
12. **Tests: an injected transport** (option a), plus a fixture that makes any real network
    connection fail, so a test that reaches the network breaks.

**Parked, each with what it needs:** the NCL circulars behind FAQ 11 and 16 (70085, 70555,
70271, 70316, 70585: a download by hand and a read); clearing-member reference data (a
`clearing_member` column on accounts); row 6 at the entity level (doubts entry 7); row 6 at the
2 PM delta (the SPAN `i04` file or `Contract_Delta_..._i04.csv`, member-side).

### Plumbing (Claude's, for my approval)

* **The CM reader keeps each EQ row's ISIN** and refuses a blank one, so the close joins row 7
  on ISIN, never on a symbol, and a rename day cannot misprice.
* **Store:** `penalty` (one row per holder, stock and day: the limits considered, the one used,
  excess, close, value, the 1% figure, the penalty, whether the floor or cap applied, and the
  cause); `row6_base` (per tm, ucc and stock: increase, close, value); `'penalty'` in the
  `refusal` and `stage_ran` CHECKs, whole-stage ("row 7 refused", "missing:
  BhavCopy_NSE_CM_...") and per stock ("no EQ close for ..."); an older store is refused at
  open, the usual remedy. A day where row 7 checked and found no breach is CHECKED with nothing
  priced, and needs no CM file. The CM file's checksum goes in `input_checksums` when read.
* **`alert_sent`:** day, message hash, status (sent, failed, not configured), scrubbed reason,
  time. Only a sent row stops a send.
* **The message is built from the store alone,** with no times or run ids in it, so its hash is
  the same for the same results. A changed message for a day already sent starts "Updated:
  replaces the earlier alert for D".
* **The report:** section 3 gains row 6's base; section 4 gains each penalty, the limit used,
  floor or cap, and the totals by cause; the footer gains the alert line.
* **Project thresholds in `config/monitors.yaml`:** the two timeouts and the message limit.
* **`python -m sentinel.alerts chat-id`** prints the chat id from `.env`'s bot, never the token,
  for me to run in my own terminal.
* **The book:** `data/book/expected.csv` gains the penalties for 30 Sep, 1 Oct and 30 Oct, worked
  out by plain arithmetic, not the engine, with a planted control first.

### The three points left open, settled by me the same day

* **A. The ban-period `penalty_rate` becomes assumed,** citing FAQ 11 (page 6), with a source
  beginning "ASSUMPTION", and leaves `meta.unverified`. Nothing evaluates it under item 1; row
  6's rupee amount is withheld for item 1's two reasons, the per-UCC unit and the 2 PM delta,
  not for the rate. I edit `rules.yaml` by hand.
* **B. A combined penalty's cause takes the precedence ACTIVE, then UNKNOWN, then PASSIVE,**
  so an active breach is never filed under the passive total. Recorded with item 4's larger
  excess as part of the same assumption.
* **C. Every run sends a message,** "nothing to alert" included, so silence never reads as
  "all clear".

**A correction to my FAQ 10 reading, accepted:** Day 1's positions are the base only on a ban's
first day. FAQ 8 (page 4) has the end-of-day base file cover stocks "placed in ban or remain in
ban on the next day", adjusted for corporate actions, so in a continuing ban the base rolls
forward to each previous day's end of day, as row 6's baseline (yesterday's live holdings)
already does. The differences from NSE are the 2 PM delta and the per-UCC unit.

**Outcome.** Accepted 19 Nov 2026, before any code, with the plumbing list approved.

### #033 addendum: row 6's base when a position crosses zero, 19 Nov 2026
<!-- Authorship. Mine, answered on 19 Nov to Claude's question and three options, before row
     6's base was built. -->

Row 6's base (item 1) is **the distance from today's FutEq delta to the permitted range between
0 and the baseline** (option a). Baseline +2,000, today -1,000: not permitted, magnitude fell,
base 1,000. On the same side it is |today| - |baseline|; for a fresh position (baseline 0) it is
|today|. This matches FAQ 11's "excess over the allowed quantity": closing out to 0 was allowed,
so only the part beyond 0 is in excess. The baseline is yesterday's live holdings at today's
factors, so the passive move is already outside the base.
* **Rejected, b:** |today| - |baseline| floored at 0, which gives a breach a base of 0.
* **Rejected, c:** |today - baseline|, 3,000 here, which also counts the reduction to 0.

### #033 addendum 2: the penalty stage's rule, 19 Nov 2026
<!-- Authorship. Mine, approved on 19 Nov from Claude's proposal, before the stage was built. -->

| Row 7 | Row 6 | The `penalty` stage |
|---|---|---|
| refused, or not run | any | REFUSED, "row 7 not checked; nothing priced"; no row 6 base |
| checked or flat, no breach | no breach | CHECKED, nothing priced; no CM file needed |
| a breach in either | | CM file missing or unreadable: REFUSED with the reason; otherwise CHECKED, with one refusal per ISIN that has no close, saying how many penalties and bases it stopped |

* **The cost, recorded:** on a day row 7 refuses but row 6 has a breach, row 6's base is not
  shown. Row 6's breach itself still shows in section 3.
* **The config check:** the stage refuses when `price_basis` or `charged_per` is not what the
  code implements, or when `floor_rupees` is above `cap_rupees` (with them reversed, `> cap`
  wins and a penalty below the floor comes out with no error). Test first.
* **Mutation check on my three functions:** 30 of 30 killed, after Claude fixed three gaps in
  its own tests (a tie tested in one order only, which the key order made pass by luck; and two
  error tests whose match also hit another message).

### #033 addendum 3: the alerts, E1 to E8 and the plumbing as built, 19 Nov 2026
<!-- Authorship. E1 to E8 are mine, accepted on 19 Nov from Claude's defaults before any alert
     code; alert_conditions() is mine. The plumbing choices below are Claude's, made while
     building the approved list, and recorded here for my review. -->

* **E1 to E8, mine:** no official state for D gives one "not judged" line naming every forecast
  ban (E1); NSE disagreement is both yesterday's scored forecast and section 2's flag (E2);
  per-stock refusals and NOTICEs are counted, never listed (E3); the order is run, NSE, row 7,
  row 6, stage refusals, monitor REFUSE then ALERT, forecast changes, stale circulars (E4); a
  run that did not complete says only its outcome and the circulars (E5); an ABANDONED run for
  D is always said (E6); one row 7 line names holder, stock, limits, excess, cause and penalty
  (E7); only STALE sources alert, in the header's own words (E8).
* **Mutation check on `alert_conditions()`:** 28 of 28 killed, after Claude added the test its
  first run lacked (a TM whose two breaches differ in cause, the passive one first).
* **Plumbing, Claude's:**
  * one row 7 line per (holder, stock), not per limit, since FAQ 16 charges once per entity
    and stock;
  * `RunPaths.env_file` is None unless `RunPaths.default()` sets it, so no test can read the
    real `.env`; the two tests built on the default paths set it to None; and `conftest.py`
    refuses every socket connection and DNS lookup, failing any test that tries one;
  * the run's alert is sent after its outcome is written, on COMPLETED, REFUSED and FAILED
    alike; a run refused by the lock, or failing before its run-log row, has no finished run,
    so there is nothing to send ("not run");
  * an unreadable or unjudgeable circular log is one STALE state with the header's line, so it
    alerts rather than reading as fine;
  * the message keeps room for "Updated:" every time, so its hash never depends on whether the
    prefix is used; a failed attempt never stops a later send, only a `sent` row does;
  * the timeouts (5 s connect, 10 s read) and the 4,096-character cut live in
    `config/monitors.yaml`'s `alerts` section, checked by its loader (at least 1 s; 200 to
    4,096 characters);
  * `python -m sentinel.alerts DATE` resends; `python -m sentinel.alerts chat-id` prints the
    chat ids the bot has seen from `.env`'s token, and never the token.
* **The bot, by hand, mine (19 Nov 2026):** created with BotFather, `/setjoingroups` disabled;
  the token and chat id pasted into `.env` by me, and nowhere else. Claude never read `.env`.
* **The one live test message, with my yes at the time (19 Nov 2026):** a fixed line sent
  through `send_telegram()` by a scratch script that printed neither the token nor the chat
  id, and wrote nothing to the store. Telegram answered HTTP 200, `ok` true, and the message
  arrived in my chat. No other live message was sent.

### #033 correction: authorship, 3 Dec 2026

Correction, 3 Dec 2026: `entity_limit_penalty()`, `price_entity_limit_breaches()` and
`ban_period_excess()` in `penalty.py`, `alert_conditions()` in `alerts.py`, and the
`entity_limits_penalty` block in `config/rules.yaml` were drafted by Claude in chat and reviewed
and committed by me; the decisions behind them, listed above, are mine.

### #033 correction 2: the base does not roll, and the penalty is verified, 7 Dec 2026
<!-- Authorship. The decisions are mine, given on 7 Dec after reading the circulars. The reading
     of 70085 against row 6, and the wrong correction it replaces, are Claude's. -->

**The correction of 19 Nov was wrong.** "A correction to my FAQ 10 reading, accepted" (above)
said the base rolls forward to each previous day's end of day, as row 6's baseline does. That
correction was Claude's, from FAQ 8's base file, and I accepted it. The circular says otherwise.
NCL/CMPT/70085 (8 Sep 2025), Annexure 1, read 7 Dec 2026 in `data/CMPT70085.zip` (sha256 in
`docs/READING.md`):
* **2.2.2 (p3):** the positions on the day a stock enters the ban are "stored as base position
  (This day is referred as Day 1)".
* **2.2.6 (p3):** the base is updated at the end of day only if the entity's trades decreased its
  FutEq OI, or left it unchanged but changed the positions; a passive change does not count, nor
  an increase from trades, which is a violation.
* **2.2.7 (p4):** "In the rest of the cases, the base position shall remain the same as previous
  day base positions", adjusted for corporate actions.
* **2.5 (p4):** a violation "does not result in to change in base position", and the penalty
  continues while the violated quantity is above zero and the stock stays in ban.

So the base starts on Day 1 and only goes down; it is a ratchet. My 19 Nov reading, Day 1's
positions as the base, was closer. 2.2.3 and 2.2.4 confirm FAQ 10's 2 PM SPAN delta, and 2.5's
violated quantity on a change of sign (the whole end-of-day figure) matches the #033 addendum's
option a.

**What it means for row 6.** `check_ban_period_reduction()` compares today with yesterday's
holdings at today's factors. When an entity breaches on one day and holds the higher position
the next, row 6 sees no increase on the second day, so it stops counting a violation after its
first day. NSE keeps the Day 1 base and penalises every day the excess stays. Row 6
under-reports continuing violations. Row 6 prices nothing (item 1), so no rupee figure is wrong;
its breach list is short.

**Decisions, 7 Dec 2026:**
1. **Release v1.0 with the limitation stated,** in the README's "What it can't do" and the
   technical note: row 6 rolls the base to yesterday's holdings; NSE's rule (70085 para 2.2.6)
   keeps the Day 1 base and only lowers it on reducing trades; the fix is next.
2. **The ratchet fix is the first Week 6 item, test first.** It needs the base stored per entity
   and stock from Day 1 of each ban, lowered only on a reducing trade, and a test where a breach
   held for two days is counted on both.
3. **The penalty keys are verified.** `single_stock.ban.penalty_rate` against 70085 para 2.5, in
   force for the ban period from 6 Dec 2025 by NCL/CMPT/71501 (after the interim procedure of
   70555); the five `entity_limits_penalty` keys against NCL/CMPT/70271 Section B (p2). Item 2's
   and A's "assumed" are superseded; the values did not change. Item 4 (one penalty on the
   larger excess) and B (the cause precedence) stay assumed: 70271 does not say how two limits
   of one entity combine.
4. **The report's ASSUMED marks stay until Week 6,** when they are read from the rules' status.
   The footer's assumed-rules line already follows the rules, so it now names only
   `mechanics.delta.expiry_day_end_time_stock`.
5. **Doubts entry 11 is closed by 70271 A.6** (p2): a client trading through different members,
   NRIs and schemes of mutual funds at 10%. I write the answer in `docs/doubts.md` myself. The
   per-scheme check in `check_entity_limit()` is parked to Week 6, test first.
6. **70085's "entity" leaves the PAN or UCC question open** (doubts entry 7).

**Parked to Week 6, each with what it needs:** the ratchet (item 2); the per-scheme 10% (item 5);
the report's marks from the rules' status (item 4); 70085 para 1.1.1's "[in terms of quantity]"
for MWPL (doubts entry 2); NCL/CMPT/70585's `oi_cli_limit_DD-MMM_YYYY.lst` as a lead for lot
flooring.

**Outcome.** The rules, tests, golden reports and docs are changed in one commit on 7 Dec 2026.
The full suite and the scan are run before it.

## #034: The evening report as HTML (Week 5 D2), 20 Nov 2026
<!-- Authorship. Decisions 1 to 7 and the time-box are mine, given on 20 Nov before any code;
     the options for each were Claude's, set out first. The SOP reading in item 4 is mine, from
     SURV70553 page 3. Item 8 is Claude's plumbing, approved by me. Claude writes the
     renderer, the template and the tests, first. -->

Pulled forward from Fri 27 Nov (PLAN Week 5 D2). The circular check for 19 Nov is done
(`cecc0e9`); the check and run for 20 Nov happen this evening, as usual.

**No time-box, my decision.** We have ample time, so D2 has none: it is finished properly, and
Claude gives no time-box warnings for it. Anything new found on the way is still parked with the
data it would need.

**What it is:** the report for day D as a self-contained HTML page beside the Markdown, rendered
from the same store and run log, never from memory and reading no NSE file in `data/` (#019 item
8). A missing result never reads as "fine" (#015).

**Facts found before the choices (Claude, 20 Nov):**
* `row7_check` keeps one row per holder, stock and limit (gross FutEq, limit, excess, cause); no
  contract's long quantity, short quantity or delta is stored.
* The samples in `docs/sample_reports/` were rendered at 00:17 on 19 Nov, before `03b9a3d` and
  `5bd5e4b`: their footer still names `single_stock.ban.penalty_rate` as unverified and refused,
  and they have no penalty stage or alert line.
* The synthetic window (`tests/fixtures/synthetic/window/`) has no book, F&O bhavcopy,
  `Contract_Delta` or CM file, so a sample can show sections 3, 4 and 8 and the penalties only
  as refused.
* The report is not a function of the store alone: the circulars header reads
  `docs/circulars/` and the footer compares `rules.yaml` at render time. The same store, rules
  and check log give the same bytes; a re-run of the day gives a new run id and new times.
  Recorded for Week 5 D4's byte-reproducibility check.
* On this laptop: Jinja2 (already a declared dependency), Edge and Chrome; no WeasyPrint,
  wkhtmltopdf or pandoc.

1. **HTML only, with a print stylesheet** (option a). A PDF, when wanted, is the browser's own
   "Save as PDF". No new dependency, nothing to install, nothing that cannot be tested.
   * Rejected: Edge headless `--print-to-pdf` (depends on an installed browser, 2 to 5 s and a
     few hundred MB per report, a PDF that embeds its creation date, and tests that skip in CI);
     WeasyPrint (a new dependency with GTK/Pango native libraries on Windows); ReportLab (a
     second layout in code that can drift from the HTML).
   * **Parked to Week 6:** the Edge PDF, as a `--pdf` flag, if still wanted.
2. **One self-contained file, kept beside the Markdown.** Inline CSS only, system fonts, no
   JavaScript, no images, black and white with no colour, UTF-8, `\n` newlines, no render-time
   timestamp. Opens anywhere, prints cleanly, and stays byte-reproducible for D4 on the terms
   above. The Markdown stays: the samples stay diffable and the existing tests keep guarding it.
3. **Today's order (#019), plus a one-screen summary at the top** (option b). The summary gives
   the run outcome, the circulars line, tomorrow's ban, breach counts and penalty totals by
   cause, refusals, and monitor REFUSE and ALERT. Every item carries a state word, never a bare
   0. The numbered sections, their order and their numbers do not change, so daily routine step
   2 ("read section 9 first") stands.
   * Rejected, c: the desk's view first, which puts a refusal below the "None" it qualifies.
4. **NSE's SOP column layout: parked** (option c). My reading of SURV70553 Annexure 1 para
   3.15.1: the unit is a PAN, the instrument is index options, and the time is an intraday
   snapshot with a 15-minute cure. Its limits are in Rs crore (FutEq quantity x the underlying's
   price at the snapshot); row 7's are shares, as a share of MWPL. NET tests the net limit, Gross
   LONG (long CE + short PE) and Gross SHORT (long PE + short CE) the gross limits; row 7 has none
   of them, only one gross position per entity. No file I hold has the underlying's price at a
   snapshot.
   * **Parked, with the data it needs:** intraday snapshots (the underlying's price at each) and
     index-option positions per PAN. Both belong to SPEC rows 9 and 10, cut by #020. PLAN's
     checklist item "NSE-format daily report" stays unticked, with this reason.
5. **How a missing result looks: all four** (options a to d).
   * (a) The Markdown's own words, "Refused:", "Not run:", "Inconsistent:", "not priced: …",
     in a boxed block; never an empty table and never a blank cell.
   * (b) A contents list giving each section's state: shown, nothing found, refused, not run or
     inconsistent.
   * (c) An ASSUMED mark beside every penalty figure, tied to the footer's list of assumed rules.
   * (d) The stale-circulars line boxed at the very top, above the summary.
6. **Written to `reports/D.html`,** beside `reports/D.md`, gitignored by the existing
   `reports/*`. **The Telegram alert is unchanged** (option a): daily routine step 2 already
   renders the report.
   * Rejected, b: a "Report:" line, which changes the message's hash, so every old day re-sends
     as "Updated:", and names a file that does not exist yet when the alert is sent.
   * Rejected, c: the runner writing the report before the alert, which couples the run to the
     report.
   * **Parked:** sending the page itself with Telegram's `sendDocument`.
7. **The samples: both synthetic days re-rendered as `.md` and `.html`** (option a), from the
   synthetic window only, never `data/book/` or any real NSE value (the `298b628` lesson). They go
   through `check_public_history.py` before any public rebuild.
   * **Parked, with what it needs:** a sample that shows breaches and penalties: a made-up book,
     F&O bhavcopy, `Contract_Delta` and CM file in the synthetic window, with made-up ISINs.
8. **The plumbing (Claude's, approved): one document structure, two writers.** The report builds
   one structure (headings, paragraphs, tables, lists, boxed states), and a Markdown writer and an
   HTML writer turn it into text, so "Refused" and "Not run" are decided in one place. Jinja2
   gives the HTML page its frame. **First, before any code changes:** a test that the Markdown is
   byte-identical to today's, on the synthetic days and on the stage states the existing tests
   build.
   * Rejected: a Jinja template per section, which duplicates the state logic and lets the two
     formats drift.

**Outcome.** Accepted 20 Nov 2026, before any code.

### #034 addendum: the summary's content, and the HTML as built, 20 Nov 2026
<!-- Authorship. Items 1 to 4 are mine, answered on 20 Nov to Claude's four questions, before
     any HTML code; the leans were Claude's. The plumbing below is Claude's, for my review. -->

**The byte-identity check, done before this addendum (`83e61b0`):** 16 golden files and a
planted control that failed exactly its one file; a one-off capture of all 79 `render()` calls
in 206 tests, identical before and after the refactor and between two runs before it.

1. **The summary and the contents list are in the HTML only.** The Markdown stays as it was, and
   no golden file was re-recorded.
2. **The box at the top holds the stale circulars lines and "Under review in this run:
   unknown".** "Stale" is exactly what the alert treats as STALE (#033 E8), including an
   unreadable or unjudgeable check log, from the same `_circular_states()`.
3. **"Nothing held" is a sixth state word,** for a flat book in rows 6 and 7: a flat book is not
   a check that found nothing.
4. **The summary has an NSE line:** "agreed: a; not compared: c", or "n disagreement(s); agreed:
   a; not compared: c". The not-compared count always stands beside "agreed", so a skipped
   comparison never reads as agreement.

**Plumbing, as built (Claude's):**
* **Each section's builder sets its state and its one-line detail together,** and the summary
  rows are those two fields read back, never a count of their own. Planted control: with every
  summary state forced to "shown", my row 6 "none" / row 7 "refused" test failed, as did the NSE
  and "nothing held" tests.
* **Summary rows, in order:** Run, Circulars, NSE's ban list, Tomorrow's ban, Row 6 breaches, Row 7
  breaches, Penalties, Refusals, Data-quality monitors. On a refused run, every row the run did
  not reach says "not run: the run was refused". A summary row with no state, or a state that
  starts with a digit, is refused.
* **A table with no rows, or with a blank cell, is refused** in both formats (#015). No golden
  case built one.
* **Missing kinds** boxed in HTML: refused, not run, inconsistent, not priced, not valued, not
  compared, not forecast, not checked, not computed, stale, unknown.
* **ASSUMED** beside each penalty cell, the totals line and the summary's penalties row, each
  linking to the footer's "assumed rules" line.
* **Text** is escaped for `&`, `<` and `>`; only `**bold**` and `` `code` `` become markup, and a
  table cell takes none. Jinja2 gives the frame, with the title escaped.
* **`write_report()` writes `reports/D.md` and `reports/D.html`;** the command prints both
  paths. The HTML is written as bytes, so Windows never adds a CR.
* **Looked at in the browser pane** on four synthetic days (a breach priced, a stale log, a
  refused run, an ordinary day): the contents list's numbers were doubled, so it became an
  unnumbered list.

**Outcome.** Items 1 to 4 accepted 20 Nov 2026, before the HTML code.

## #035: The README, `sentinel replay` and the reproducibility check (Week 5 D4), 20 Nov 2026
<!-- Authorship. Every choice below and the time-box are mine, given on 20 Nov before any code.
     The options and the leans were Claude's, set out first with the facts under "Found first";
     I took every lean. Claude writes the command, the check, their tests (first) and the
     README's technical sections; I write the README's headline, results summary and limits. -->

Pulled forward from Mon 30 Nov (PLAN Week 5 D4). The circular check and run for 20 Nov happen
this evening, as usual.

**No time-box, my decision.** D4 is finished properly, and Claude gives no time-box warnings for
it. Anything new found on the way is parked with the data it would need.

**Found first (Claude, 20 Nov):**
* There is no `sentinel` command: `pyproject.toml` has no `[project.scripts]`, and every command
  is `python -m sentinel.<module>`.
* `data/` holds 273 sessions, 1 Oct 2025 to 9 Nov 2026, and nothing later; `data/store/` is
  empty.
* **Cost,** measured into a scratch store with alerts off: `parse_mwpl_file()` about 10 ms a
  file; `seen_before()` for 9 Nov 2026, 2.7 s; across the year 37,128 parses, about 6.5 minutes.
  Whole days: 1 Oct 2025 0.5 s, 6 Nov 2026 3.3 s, 3 and 4 Nov 2026 14 s and 17 s (the days with
  `Contract_Delta`, the F&O bhavcopy and the book). The year is estimated at 10 to 12 minutes
  plus the reports. Not measured yet: a whole day's peak memory.
* `data/book/` starts 30 Sep 2026, so a replay with the default paths runs row 7 on the five real
  days with a `Contract_Delta`: 30 Sep, 1 Oct, 30 Oct, 3 Nov and 4 Nov 2026.
* With no `.env` path, `send_for_day()` already records `not_configured` and sends nothing.
* Every replay day is before `circulars.tracked_from`, so its circulars header is NOT_TRACKED,
  judged as of that day. "Under review in this run" is read at run time (#031 addendum item 3),
  so it depends on the checkout, not the day.
* **What changes from run to run:** the run id on every result row, the run log's start and
  finish times, the write time on `ban_state` rows, the alert row's time, and the code version
  and dirty flag.
* **56,997 and 56,972:** 25 times a scrip left F&O overnight. `score_bans.py` scores it against
  the next list (absent, so not banned, so it agrees); the store has no next-day row to pair it
  with (`docs/READING.md`). So the replay's store gives 56,972 and `score_bans.py` gives 56,997.
  Whether the store also counts 90 transitions is checked on the replay.
* **TRENT, 3 Jun 2026, belongs to the headroom check** (56,786 of 56,787 rows), not the ban
  forecast.
* The current README quotes single real NSE values for SAIL.

**The README**

1. **The headline names only 90 of 90 transitions** (45 entries, 45 releases) (R1 c), and says
   it scores the ban rule on NSE's published FutEq OI and MWPL, not my FutEq calculation. The
   results table gives both scrip-day counts, 56,997 from `score_bans.py` and 56,972 from the
   replay's store, each with the command that produces it and why they differ, with the 99.25%
   "never banned" baseline beside them. **TRENT goes on the line just under the headline,** named
   as the headroom check, so it never reads as a missed ban (R1 b).
2. **Order (R2 a):** headline, results table, baseline and TRENT, what it can't see, reproduce it
   (replay, score, check), how it works with the diagram, running a day, layout, where the
   reasoning is written down. An interviewer sees the claim, the evidence and the limits before
   any code. Rejected: how it works before the limits; a summary and contents list on top.
3. **What it can't see, as plain bullets** (R3 a), stated as plainly as the results. Rejected: a
   two-column table.
4. **One Mermaid flowchart** (R4 a): files, parsers, the runner's stages, the store, the report
   and the alert. Text, diffable, rendered by GitHub. Rejected: an image (a binary in the repo
   that goes stale unseen); no diagram.
5. **The README is public: no real NSE value beyond the aggregate results** (R5 a). The single
   SAIL values, in "What it reproduces" and the boundary bullet, are cut to dates and words.
   Replay output stays in the gitignored `data/`; `check_public_history.py --worktree` runs
   before each commit; the next public rebuild still filters blob `298b628`.
6. **Who writes what (R6):** I write the headline, the summary of results and what it can't see,
   in my own words. Claude drafts the structure, the commands and the technical sections for me
   to edit, and leaves my sections as placeholders.

**The replay**

7. **The command (P1 a):** a `sentinel` console script in `pyproject.toml` with one subcommand,
   `replay`; `python -m sentinel.replay` runs the same `main()`. The package is reinstalled
   editable (Claude's plumbing).
8. **What it does:** `sentinel replay --from DATE [--to DATE]` runs every session from the
   calendar in that range, in order, through the same `run_day()` the daily run uses, then
   writes each day's report. `--to` defaults to the newest `combineoi` on disk. **It continues
   past a REFUSED or FAILED day** (P2 c), lists each with its reason at the end, and exits
   non-zero if there is any. A day after a failed one has no D-1 forecast to score, and its report
   says so. Rejected: stopping at the first refusal or failure; stopping at failures only.
9. **It never sends an alert** (P3 a). Its `env_file` is None, so each day records
   `not_configured` through the existing path; a test proves no network call is made. Rejected:
   an `--alerts` flag; sending the last day only.
10. **The design is unchanged** (P4 a): `seen_before()` as it is, so the replay runs exactly what
    the daily run runs. Rejected: a running seen-set inside the replay; an in-memory parse cache.
    Before the year: one month end to end, its time and peak memory recorded here.
11. **The store (P5 b):** `data/replay/<from>_<to>/` by default (gitignored), `--out DIR` to
    override; the store, its lock and `reports/` inside it. It refuses a folder that exists and
    is not empty, and any path that is or is inside `data/store/`. A fresh store each time also
    keeps the replay clear of the unfixed supersede gap (#022 correction, Week 5 D3).
12. **The synthetic book is included** (P6 a), as in the daily run. Its results on real days stay
    out of the public repo.

**The reproducibility check**

13. **What has to match (C1 a and b):**
    * The stored results: every table, rows sorted by key, without the run id and time columns;
      the run log on every field except `run_id`, `started_at` and `finished_at`.
    * The reports' Markdown and HTML bytes, after each run's exact stored run id and times are
      replaced by placeholders (the #034 golden-file method: exact values, never a pattern that
      could hide a real difference).
    * Must be equal, and checked: the code version, `dirty` false, and the input, rules and
      calendar checksums.
    * Never compared: the SQLite file's bytes, whose page layout can differ.
    * Rejected (C1 c): a fixed clock and seeded run ids, which would thread a clock through the
      store and the runner for the sake of a test.
14. **Two replays in two processes, with different `PYTHONHASHSEED` values** (C2 b), so an output
    that depends on set or dict order fails the check. Rejected: one process, which would hide it.
15. **Both a test and a script** (C3 c): a test on the synthetic window, in CI; a script on the
    real year, run locally. Each has a planted control that must fail, naming the table and row,
    or the report and line.
16. **A dirty working tree:** the real-year script refuses (C4 a), because README results come
    only from clean runs (#019 item 7). The synthetic test runs either way.

**Outcome.** Accepted 20 Nov 2026, before any code. My explain-back of what each choice protects
against comes next.

* **Item 10's month, measured 20 Nov** (Claude), before the year: `sentinel replay --from
  2026-10-01 --to 2026-10-30` into a scratch folder, at the replay's uncommitted code. 20
  sessions, every one COMPLETED and every report written; 100 s wall; peak working set 219 MB;
  store 2.5 MB; reports 0.3 MB. The year, 273 sessions, is estimated at about 15 to 20 minutes
  (`seen_before()` alone about 6.5), with memory per day rather than growing, so the design stays
  as decided.
* **Items 13 to 16, the real year, run 20 Nov** (Claude): `scripts/check_reproducible.py --from
  2025-10-01 --to 2026-11-19` at `d1ad992`, clean. Replay a (PYTHONHASHSEED 1) 1,030 s and
  replay b (2) 1,261 s, each 280 of 280 sessions COMPLETED with every report written. Planted
  control: the changed stored value and the changed report line were both found, and nothing
  else. Result: 18 tables, 122,118 rows and 560 report files the same; only run ids and times
  differ.
* **The replay store's own score** (`scored_forecasts()`, on replay a): for answers up to 9 Nov
  2026, 56,972 of 56,972 scored stock-days agree and 90 of 90 transitions (45 entries, 45 exits)
  are forecast correctly, as the README states; to 19 Nov 2026, 58,498 of 58,498 and 92 of 92
  (46 and 46). No scored stock-day lacked the previous session's official state.

## #036: The technical note (Week 5 D5), 21 Nov 2026
<!-- Authorship. Every choice below and "no time-box" are mine, given on 21 Nov before any
     writing. The options and the leans were Claude's, set out first with the facts under
     "Found first"; I took every lean. I write the abstract, section 2's explanation of the rule,
     the key judgements, "What it can't see" and the conclusion; Claude drafts the structure, the
     technical sections and the regulatory table for me to edit, and checks every number. -->

Pulled forward from Tue 1 Dec (PLAN Week 5 D5): a technical note of about 3,000 to 5,000 words
on what the engine does, how it was validated, and what it cannot see.

**No time-box, my decision.** The note is finished properly, and Claude gives no time-box
warnings for it. **Nothing new:** no new analysis, code or rule; the note reports what the record
holds, and anything found on the way is parked with the data it would need.

**Found first (Claude, 21 Nov):**
* The 16 SEBI, NSE and NSE Clearing documents in `data/` match their sha256 in
  `docs/READING.md`, checked 21 Nov 2026.
* Not on disk: the NCL circulars behind FAQ 11 and FAQ 16 (NCL/CMPT/70085, 70555, 70271, 70316,
  70585). So every penalty figure stays assumed.
* **Two read dates for the same paragraphs.** Ban entry (2025/79 paras 5.2.6 and 5.3.1) and the
  entity limits (para 5.8.1): `READING.md` says read 31 Oct 2026; `rules.yaml` and `SPEC.md` say
  2 Nov 2026.
* **Three stale rows in `READING.md`'s "Facts to verify" table:** the penalty ("not found yet";
  now FAQ 11 and 16, assumed, #033), `Contract_Delta` being public ("unknown"; closed 4 Nov in
  `SPEC.md`), and the delta convention for single stocks ("unverified"; SURV71090 read 13 Nov,
  #024).
* The record uses five status words, not two: verified, assumed, unverified, observed (the reset
  months; the end-of-day `Contract_Delta` file's vol day, column and 15:40 valuation; `Limit for
  Next Day` = 0.95 x MWPL - FutEq OI) and inferred (net within a UCC and gross across an entity's
  UCCs, #016 decision 2; FPIs and MFs as their own holders, #016 addendum 1a).
* `SPEC.md` row 5 and #011 quote two stocks' utilisations in the hysteresis example, so the note
  can use that example in words only.

1. **The reader: both** (option c). The abstract is written for a technical interviewer at a
   prop or HFT firm: the hard part was state, not arithmetic; it was tested where it matters (90
   of 90 transitions and 1,130 in-band scrip-days, against a 99.25% "never banned" baseline);
   and it ran on NSE's own FutEq OI and MWPL, not mine. One paragraph on page 1 is for a risk or
   compliance head: the count of rules by status, and that the engine refuses rather than
   guesses. Rejected: one reader only, since Week 5 D6 sends it to prop firms and middle-office
   roles read it too.
2. **Markdown at `docs/technical_note.md`** (option a). It renders on GitHub with Mermaid, it
   diffs, and `check_public_history.py` can scan it. A PDF, if wanted, is GitHub's rendered page
   printed from the browser; page breaks are not controlled. Rejected: a generated HTML page
   (a renderer to build, no Mermaid without scripts under #034, two outputs to keep in step); a
   Word or Google document (not diffable, not scannable).
3. **About 4,000 words, the regulatory table in the body as section 4** (option a): 1, abstract
   and results table (about 250); 2, the problem: FutEq OI, MWPL, the ban rule and what changed
   on 1 Oct 2025 (350); 3, what it does (1,000); 4, the regulatory table (450); 5, how it was
   validated (1,100); 6, key judgements (450); 7, what it can't see (350); 8, conclusion (150);
   an appendix, reproduce it. The table sits in the body because every check in section 3
   points to a row. Rejected: validation first at about 4,500 words; a short 3,000-word note.
4. **The table lists what the engine runs, each row with its status** (option a): FutEq OI
   (2025/79 paras 5.1.1 and 5.1.2); ban entry (5.2.6, 5.3.1; Master Circular Ch 5 cl
   3.3.2.1.2.1); ban exit (Master Circular cl 3.3.2.1.2.3); the ban-period reduction (5.3.2,
   Table 2 in 5.3.3); the five entity-limit categories (5.8.1.1 to 5.8.1.5); the delta method
   (SURV70553 Annexure 2, SURV71090 Annexure 2, SURV75524); the penalty structure (Master
   Circular cl 3.3.2.1.2.2) and rates (FAQ 11 and 16, assumed); the effective dates (para 6).
   The MWPL formula and quarterly reset (5.2.3, 5.2.4) are "cited, not computed"; observations
   are their own status. The cut rules (SPEC rows 8, 9, 10, 13 to 16, and 15) get one line each
   with their citation and "not implemented (#020)". The open questions (`doubts.md` entries 7,
   9, 11 and 12, and ISIN stability) go in "What it can't see". Rejected: every rule in one
   table; the core rows only.
5. **I re-read each cited paragraph on 21 Nov, in the PDFs on disk** (option a). Each row carries
   its first-read date from the record and 21 Nov 2026, so a row is verified by a reading, not
   by an earlier claim. Claude gives me the page of each paragraph. **All five status words:**
   verified, assumed, unverified, observed, inferred. Rejected: the record's dates alone, which
   would carry the two-date conflict and the stale rows into the note.
6. **Figures** (option a): the README's Mermaid pipeline, reused, and one small Mermaid state
   diagram of the ban rule (two states; entry above 95%, strict; exit at 80% or below,
   inclusive; yesterday's state as the switch). Results in tables. It draws the existing rule;
   it is not new analysis. Rejected: the README's diagram only; an aggregate chart, which needs a
   script and an image in the repo (#035 item 4).
7. **The public repo** (option a): aggregates and decisions only; stock names and dates allowed,
   no per-stock figures, no NSE content (#010 addendum). Beyond `check_public_history.py
   --worktree` before the commit, a hand check of the draft for derived figures, which the
   scanner cannot see (#035, `PLAN.md` Week 6): any number in a sentence that names a stock.
   SEBI's wording is quoted only as its operative words ("exceeds", "80% or below"). The note
   links to `SPEC.md` and `DECISIONS.md` but quotes nothing from their older per-stock passages;
   cleaning those stays the parked public-rebuild item. Rejected: linking only to the README and
   `SPEC.md`.
8. **Who writes what** (option b): as in the authorship note above. I also write section 2's
   explanation of the rule, in my own words, since it is the paragraph an interviewer tests
   most and tutor mode gives me the rules. Claude's drafts are for me to edit.
9. **The numbers** (option a). Re-run only the light checks: `scripts/score_bans.py`, and
   `scripts/score_store.py --to 2026-11-09` on the read-only `data/replay/repro_2025-10-01_2026-11-19`
   store. Everything else is cited to its entry: the reproducibility check (#035), the delta runs
   (#024), the bound (#026), the book and penalties (#032, #033). No replay is re-run, to keep the
   laptop light. **The window is 1 Oct 2025 to 9 Nov 2026,** as the README's, with the store's
   92 of 92 to 19 Nov 2026 as one labelled line. Rejected: re-running everything; citing the
   record only; extending to 19 Nov, which `score_bans.py` has no recorded run for.
10. **The record's stale rows** (option a). I correct `READING.md`'s three stale rows today, as
    corrections, not new work, so the note and the record agree; the tests that read
    `READING.md` run before the commit. `rules.yaml` and `SPEC.md` are not touched today.
    **Parked to Week 6:** their read dates for 2025/79 paras 5.2.6, 5.3.1 and 5.8.1 (2 Nov)
    against `READING.md`'s (31 Oct), settled by today's re-read. Rejected: leaving all of it to
    Week 6.

**Outcome.** Accepted 21 Nov 2026, before any writing. My explain-back of what each choice
protects against comes next.

### #036 addendum: found while writing, 21 Nov 2026
<!-- Authorship. The four decisions are mine, given on 21 Nov; the findings and the leans were
     Claude's, from the re-runs, the store queries and my re-read. -->

* **The date rule, settled with the re-read.** A row's first-read date is the date the record
  first shows that reading: `READING.md`'s where it records one, otherwise `SPEC.md`,
  `DECISIONS.md` or `rules.yaml`. So ban entry is 31 Oct; the five entity categories 2 Nov,
  because `READING.md`'s 31 Oct row lists three; every row also carries 21 Nov.
* **Item 10's park, widened.** The same 31 Oct / 2 Nov conflict holds for 2025/79 paras 5.3.2
  and Table 2, 5.4.1, the 5.5 index rows, 2025/122 and SURV70553 Annexure 1: `READING.md` says
  31 Oct, `rules.yaml` and `SPEC.md` 2 Nov. `READING.md`'s date stands in the note; the config
  and SPEC dates are Week 6's.
* **Four statuses corrected on the re-read** (Claude's check, accepted by me): FAQ 15 is
  contradicted by 2025/79 paras 5.8.1.4 and 5.8.1.5 and not used; the end-of-day file's day D
  vol, column N and 15:40 valuation are observed (#024 items 10 and 12), not inferred; the 15:40
  expiry-day end for stocks is assumed (`expiry_day_end_time_stock`); FAQ 8's member-only files
  are context for "What it can't see". The rule: observed = matched NSE's own files; inferred = a
  reading of texts that don't say it outright; assumed = a value no primary source on disk states.
* **`score_bans.py` scores every file in `data/`.** On 21 Nov, with files to 20 Nov on disk, it
  gives 58,741 of 58,741 and 92 of 92; its rows for answers up to 9 Nov give the README's 56,997
  and 90 of 90. The README now says so (my lean 1). **Parked to Week 6:** a `--to` flag, test
  first.
* **The README's FutEq OI line said four days;** with 20 Nov (`data/replay/check_20nov/`) it is
  five. Corrected in my words (my lean 2).
* **`READING.md`'s "Facts to verify":** three stale rows corrected in my words, and the last row
  ("not found yet") folded into the penalty row, whose third column now names the NCL circulars
  to find.
* **Parked to Week 6, with the MWPL work:** NSE Clearing FAQ 5 (p3) gives 65 × ADDV "[in terms of
  quantity]", which bears on `doubts.md` entry 2 (which price converts ADDV to shares). FAQ only,
  and MWPL is not computed, so nothing changes now.
* **Length** (my lean 4): the table stays; Claude trims sections 3 and 5 by about 250 words each
  once I have read them.

## #037: Releasing v1.0 without per-stock figures, 2 Dec 2026
<!-- Authorship. The seven decisions are mine, given on 2 Dec; the findings they answer were a
     logged-out look at the public repo, checked by Claude against it and the record. -->

**Found, 2 Dec 2026.** The public repository (`futeq-sentinel-public`, last rebuilt 13 Nov,
`6444bab`) still says "Status: v0.1", and its README quotes per-stock figures from before my
20 Nov rule: one stock's closes in its walk out of a ban, its session and episode counts, a
utilisation to four decimals, the shares past the line and its MWPL in round millions. The
filter that builds the public history (`make_public_filter.py`) replaces only values
`check_public_history.py` flags, which are copied from NSE's files; derived figures pass
through it, so that utilisation sits in 4 public commits and in 3 files at the public HEAD. And the
private tree, which a rebuild publishes, still holds about 120 lines naming a real stock beside
a figure, across `DECISIONS.md`, `progress.md`, `LEARNING.md`, `docs/READING.md`, the tests,
`config/monitors.yaml` and code comments.

1. **The release moves to Thu 3 Dec, Fri 4 Dec the fallback.** A day late rather than publish
   NSE-derived figures or squeeze a scan.
2. **The public repo goes private today,** by me, until the rebuild replaces it.
3. **A fresh public history** (route i): one commit holding the clean v1.0 tree, in a public
   repo deleted and recreated under the same name, `futeq-sentinel-public`, so links in past
   applications still resolve. Rejected: force-pushing over the old repo (GitHub can keep
   serving old commits by hash); keeping the history with a hand-made list of derived strings
   (route ii), which no scanner can show is complete. The private repository stays the full
   record, history included.
4. **`CLAUDE.md` stays out of the public tree.** The README gains a short "How this was built"
   section in my words: I designed the rules and made the decisions; Claude wrote much of the
   plumbing and tests under my direction; `DECISIONS.md` records who did what.
5. **What counts:** the public tree carries no real symbol next to a figure: shares,
   percentages, MWPL, open interest, counts of sessions or episodes for a named stock, derived
   or copied. Dates and names alone are fine. Tests and config that need real values must keep
   running locally from `data/` without publishing them; the way is proposed per file group.
   The cleanup is made in the private tree, reviewed by me in batches, one commit per group,
   so the record follows the rule my 20 Nov entry set for every tracked doc.
6. **The process files stay in the root for v1.0;** moving them is revisited after it, in
   private first.
7. **README fixes:** "What it can't see" says `Contract_Delta` is on disk "only on the days I
   downloaded it, since 30 Sep 2026"; after the rebuild, the repository's description says
   "reproduces", not "forecasts", set with `gh repo edit` on my yes.

**Found in batch 1, the round-number trap.** `check_public_history.py` skips any number with two
significant digits or fewer, because such numbers say nothing about a row and collide with
synthetic test values. So a copied NSE value that happens to be round can never be flagged: its
own docstring quoted one stock's open interest on one day, an exact round number, as the example.
The hand check covers what the scanner cannot, and that example is gone from the docstring.

**Changing #035 item 2, 4 Dec 2026, my decision:** the README keeps "Reproduce it" and its
command block in the same place, but the four explanations (`score_bans.py`, `sentinel replay`,
`score_store.py`, `check_reproducible.py` with its 20 Nov result) move to `docs/reproduce.md`,
linked from it, so the first screen stays the claim and the evidence.

**Outcome.** Accepted 2 Dec 2026.

### #037 addendum: the public repository's name, 11 Dec 2026
<!-- Authorship. The decision is mine, given on 11 Dec; the finding and the order of steps were
     checked by Claude against GitHub (`gh repo list`) and the local clone. -->

**Found, 11 Dec 2026.** `futeq-sentinel-public` is still public. Item 2 said it would go private
on 2 Dec; it did not. Its history still holds the 13 Nov figures #037 describes. My resume
links `github.com/Negotiator-10/futeq-sentinel`, which is the private repository, so a recruiter
who follows it gets a 404.

**Changing item 3, my decision:**
1. **The public repository is `futeq-sentinel`,** the address on my resume. It holds one commit,
   the clean v1.0 tree, as item 3 set out.
2. **The private repository is renamed `futeq-sentinel-dev`** and stays private. It stays the
   full record, history included.
3. **`futeq-sentinel-public` is deleted, not archived,** so only one public copy exists. An
   archived repository still serves its whole history. Links to it in past applications will
   stop working; that is the cost.

**Two safeguards for the switch:**
- This clone's `origin` is repointed to `futeq-sentinel-dev` straight after the rename and
  checked, before `futeq-sentinel` is created again. Otherwise a push from here would send the
  full private history to the public address.
- The public commit is pushed only from its scratch build, never from this clone. The new
  repository is created private, checked on GitHub, and made public last.

**Outcome.** Accepted 11 Dec 2026. The steps run after the cleanup batches and the final checks.

### #037 batch 4: per-stock figures removed from this file in place, 11 Dec 2026
<!-- Authorship. Drafted by Claude from my direction of 11 Dec; the edits were proposed by Claude
     and reviewed by me. -->

This file is append only, but #037 item 5 covers it too. So on 11 Dec I had the figures next to
a real stock removed in place from #011, #012, #024, #026, #029 and #032, and nothing else
changed: the wording, dates, decisions and whole-market counts stay. Words replace the figures
("inside the band", "a hair past the 95% line", "well below the x1.9 split line"), and #032's
two tables lost their per-stock columns and lot sizes. The figures as first written stay in this
private repository's history before this commit, and can be recomputed from `data/`; the
public copy has only this text.
