# FutEq Sentinel report: 2026-10-14

Run `<run-1>` COMPLETED, forecast for 2026-10-15.

Circulars: not tracked for this date (the check log begins on 2026-11-19).

Under review in this run: nothing.

## 1. Refusals

- **official_state** refused: fo_secban_14102026.csv is missing
- **forecast** refused for 5 scrip(s): EDGECO, ENTRYCO, FREECO, RELEASECO, STICKYCO (in-band scrip and D's official state is missing)
- **score** refused: fo_secban_14102026.csv is missing; D-1's forecast unscored
- **row6** refused: D's official ban state is missing
- **row7** refused: missing: positions.csv, holders.csv, accounts.csv, Contract_Delta_14102026.csv
- **futeq** refused: inputs missing: F&O bhavcopy, Contract_Delta
- **penalty** refused: row 7 not checked; nothing priced

## 2. Flag disagreements with NSE

None.
2 agreed; 5 not compared.

- not compared: EDGECO (forecast refused)
- not compared: ENTRYCO (forecast refused)
- not compared: FREECO (forecast refused)
- not compared: RELEASECO (forecast refused)
- not compared: STICKYCO (forecast refused)

## 3. Row 6 breaches

Refused: D's official ban state is missing.

## 4. Row 7: entity limits

Refused: missing: positions.csv, holders.csv, accounts.csv, Contract_Delta_14102026.csv.

## 5. Tomorrow's ban

Forecast for 2026-10-15: no scrip in ban.
Not forecast: EDGECO, ENTRYCO, FREECO, RELEASECO, STICKYCO - in the band with no official state for today.

## 6. Watchlist: the 80-95% band

| scrip | utilisation | state | distance |
|---|---|---|---|
| EDGECO | 93.00% | unknown | 13.00 pts above the exit; must fall by 130,000 shares / 2.00 pts below the entry; headroom 20,000 shares (NSE: 20,000, within [0, 1)) |
| ENTRYCO | 92.00% | unknown | 12.00 pts above the exit; must fall by 120,000 shares / 3.00 pts below the entry; headroom 30,000 shares |
| FREECO | 90.50% | unknown | 10.50 pts above the exit; must fall by 105,000 shares / 4.50 pts below the entry; headroom 45,000 shares (NSE: 45,000, within [0, 1)) |
| RELEASECO | 82.00% | unknown | 2.00 pts above the exit; must fall by 20,000 shares / 13.00 pts below the entry; headroom 130,000 shares (NSE: 130,000, within [0, 1)) |
| STICKYCO | 90.00% | unknown | 10.00 pts above the exit; must fall by 100,000 shares / 5.00 pts below the entry; headroom 50,000 shares |

## 7. Checks passed

Reconciliation against NSE's published headroom: passed.
- 7 rows; 5 headroom residual(s) checked in [0, 1); 2 barred row(s), 2 held above the exit.

## 8. FutEq OI from public data

Refused: inputs missing: F&O bhavcopy, Contract_Delta.

## 9. Data-quality monitors

Findings: refuse 0, alert 0, notice 1.

**Notice**

| monitor | stock | reason |
|---|---|---|
| item 3, spike and revert | STICKYCO | after 15.9900 pts into 2026-10-13, moved back -6.00 pts on 2026-10-14: possible bad print |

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
