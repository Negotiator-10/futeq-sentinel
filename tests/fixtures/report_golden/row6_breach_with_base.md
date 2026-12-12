# FutEq Sentinel report: 2026-10-13

Run `<run-1>` COMPLETED, forecast for 2026-10-14.

Circulars: not tracked for this date (the check log begins on 2026-11-19).

Under review in this run: nothing.

## 1. Refusals

- **futeq** refused: inputs missing: F&O bhavcopy

## 2. Flag disagreements with NSE

None.
7 agreed; 0 not compared.

## 3. Row 6 breaches

| account | scrip | baseline | today | reason |
|---|---|---|---|---|
| TMA/C1 | HOLDCO | 5000.00000000 | 10000.00000000 | increased by 5000 from 5000 |

1 of 1 check(s) breached.

Base, valued at D's CM close (not a penalty: row 6 is per UCC and uses end-of-day factors, #033):

| account | scrip | base (shares) | close | value |
|---|---|---|---|---|
| TMA/C1 | HOLDCO | 5000 | Rs 50.00 | Rs 2,50,000.00 |

## 4. Row 7: entity limits

None: 2 check(s), every one permitted.

## 5. Tomorrow's ban

Forecast for 2026-10-14: ENTRYCO, STICKYCO.

## 6. Watchlist: the 80-95% band

| scrip | utilisation | state | distance |
|---|---|---|---|
| EDGECO | 94.00% | free | 1.00 pts below the entry; headroom 10,000 shares (NSE: 10,000, within [0, 1)) |
| ENTRYCO | 93.00% | banned | 13.00 pts above the exit; must fall by 130,000 shares |
| FREECO | 91.00% | free | 4.00 pts below the entry; headroom 40,000 shares (NSE: 40,000, within [0, 1)) |
| RELEASECO | 85.00% | free | 10.00 pts below the entry; headroom 100,000 shares (NSE: 100,000, within [0, 1)) |

## 7. Checks passed

Reconciliation against NSE's published headroom: passed.
- 7 rows; 5 headroom residual(s) checked in [0, 1); 2 barred row(s), 2 held above the exit.

## 8. FutEq OI from public data

Refused: inputs missing: F&O bhavcopy.

## 9. Data-quality monitors

Findings: refuse 0, alert 2, notice 0.

**Alert**

| monitor | stock | reason |
|---|---|---|
| item 2, FutEq OI jump | HOLDCO | FutEq OI moved -18.00 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |
| item 2, FutEq OI jump | STICKYCO | FutEq OI moved 15.9900 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |

---

### Audit

- run `<run-1>`, COMPLETED; trade date 2026-10-13; forecast date 2026-10-14
- started <started-1>, finished <finished-1>
- code `c0dec0dec0dec0dec0dec0dec0dec0dec0dec0de`, clean
- rules `<rules-sha256>`
- calendar `<calendar-sha256>`
- assumed rules, used without a citation: mechanics.delta.expiry_day_end_time_stock
- unverified rules, refused: single_stock.intraday_mwpl.asm_trigger
- rules under review, a logged circular open: none
- alert: not configured (no bot token or chat id in .env)
- inputs:
  - `BhavCopy_NSE_CM_0_0_0_20261013_F_0000.csv.zip` `<sha256>`
  - `Contract_Delta_12102026.csv` `<sha256>`
  - `Contract_Delta_13102026.csv` `<sha256>`
  - `READING.md` `<sha256>`
  - `accounts.csv` `<sha256>`
  - `book.yaml` `<sha256>`
  - `checks.csv` `<sha256>`
  - `combineoi_12102026.zip` `<sha256>`
  - `combineoi_13102026.zip` `<sha256>`
  - `combineoi_history` `<sha256>`
  - `expiries.csv` `<sha256>`
  - `fo_secban_13102026.csv` `<sha256>`
  - `holders.csv` `<sha256>`
  - `logged.csv` `<sha256>`
  - `monitors.yaml` `<sha256>`
  - `positions.csv` `<sha256>`
  - `resolved.csv` `<sha256>`
