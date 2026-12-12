# FutEq Sentinel report: 2026-10-13

Run `<run-1>` REFUSED, nothing forecast.

Circulars: not tracked for this date (the check log begins on 2026-11-19).

Under review in this run: nothing.

**The run for 2026-10-13 was refused:** combineoi refused by the data-quality monitors

Nothing else was computed or stored for this date.

## 9. Data-quality monitors

Findings: refuse 1, alert 17, notice 0.

**Refuse**

| monitor | stock | reason |
|---|---|---|
| item 4, row count | the file | combineoi for 2026-10-13 has 7 rows, 15 fewer than 2026-10-12: above 10, so the file is treated as cut short |

**Alert**

| monitor | stock | reason |
|---|---|---|
| item 2, FutEq OI jump | HOLDCO | FutEq OI moved -18.00 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |
| item 2, FutEq OI jump | STICKYCO | FutEq OI moved 15.9900 utilisation points from 2026-10-12 to 2026-10-13 (on a normal pair), above 12 |
| item 7, F&O list | S200 | S200 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S201 | S201 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S202 | S202 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S203 | S203 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S204 | S204 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S205 | S205 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S206 | S206 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S207 | S207 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S208 | S208 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S209 | S209 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S210 | S210 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S211 | S211 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S212 | S212 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S213 | S213 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |
| item 7, F&O list | S214 | S214 vanished on 2026-10-13, not an expiry day, after only 0 session(s) at zero open interest: a dropped row or an unannounced exit |


---

### Audit

- run `<run-1>`, REFUSED; trade date 2026-10-13; forecast date none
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
  - `combineoi_history` `<sha256>`
  - `expiries.csv` `<sha256>`
  - `fo_secban_13102026.csv` `<sha256>`
  - `logged.csv` `<sha256>`
  - `monitors.yaml` `<sha256>`
  - `resolved.csv` `<sha256>`
