# FutEq Sentinel report: 2026-10-14

Run `<run-1>` COMPLETED, forecast for 2026-10-15.

Circulars: not tracked for this date (the check log begins on 2026-11-19).

Under review in this run: nothing.

## 1. Refusals

- **official_state** refused: fo_secban_14102026.csv is missing
- **score** refused: fo_secban_14102026.csv is missing; D-1's forecast unscored
- **row6** refused: D's official ban state is missing
- **row7** refused: missing: positions.csv, holders.csv, accounts.csv, Contract_Delta_14102026.csv
- **futeq** refused: inputs missing: F&O bhavcopy, Contract_Delta
- **penalty** refused: row 7 not checked; nothing priced

## 2. Flag disagreements with NSE

None.
6 agreed; 0 not compared.

## 3. Row 6 breaches

Refused: D's official ban state is missing.

## 4. Row 7: entity limits

Refused: missing: positions.csv, holders.csv, accounts.csv, Contract_Delta_14102026.csv.

## 5. Tomorrow's ban

Forecast for 2026-10-15: no scrip in ban.

## 6. Watchlist: the 80-95% band

No scrip in the band.

## 7. Checks passed

Reconciliation against NSE's published headroom: passed.
- 6 rows; 6 headroom residual(s) checked in [0, 1); 0 barred row(s), 0 held above the exit.

## 8. FutEq OI from public data

Refused: inputs missing: F&O bhavcopy, Contract_Delta.

## 9. Data-quality monitors

Findings: refuse 0, alert 4, notice 2.

**Alert**

| monitor | stock | reason |
|---|---|---|
| item 2, FutEq OI jump | S000 | FutEq OI moved 15.00 utilisation points from 2026-10-13 to 2026-10-14 (on a normal pair), above 12 |
| item 2, FutEq OI jump | S001 | FutEq OI moved -30.0 utilisation points from 2026-10-13 to 2026-10-14 (on a normal pair), above 12 |
| item 7, F&O list | NEW001 | NEW001 added on 2026-10-14, which is not the session after an expiry |
| item 8, impossible value | S001 | a zero on 2026-10-14 (Open Interest 0, FutEq OI 0): not an exiting stock |

**Notice**

| monitor | stock | reason |
|---|---|---|
| item 3, spike and revert | S003 | after 15.00 pts into 2026-10-13, moved back -5.00 pts on 2026-10-14: possible bad print |
| item 6, MWPL on another day | S002 | MWPL changed on 2026-10-14, not a reset day: check for a corporate action (10000000 -> 20000000) |

---

### Audit

- run `<run-1>`, COMPLETED; trade date 2026-10-14; forecast date 2026-10-15
- started <started-1>, finished <finished-1>
- code `c0dec0dec0dec0dec0dec0dec0dec0dec0dec0de`, clean
- rules `<rules-sha256>`
- calendar `<calendar-sha256>`
- assumed rules, used without a citation: mechanics.delta.expiry_day_end_time_stock
- unverified rules, refused: single_stock.intraday_mwpl.asm_trigger
- rules under review, a logged circular open: none
- alert: not configured (no bot token or chat id in .env)
- inputs:
  - `READING.md` `<sha256>`
  - `book.yaml` `<sha256>`
  - `checks.csv` `<sha256>`
  - `combineoi_12102026.zip` `<sha256>`
  - `combineoi_13102026.zip` `<sha256>`
  - `combineoi_14102026.zip` `<sha256>`
  - `combineoi_history` `<sha256>`
  - `expiries.csv` `<sha256>`
  - `logged.csv` `<sha256>`
  - `monitors.yaml` `<sha256>`
  - `resolved.csv` `<sha256>`
