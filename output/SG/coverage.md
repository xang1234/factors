# SG coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 608
- symbols with prices: 528
- board days Yahoo has for under half the board's usual stocks, dropped: 1
- symbols priced in another currency, converted at each day's rate: 7
- prices unchanged for 10 sessions or more, repeats unknown: 92900 stock-days in 320 symbols
- bad ticks masked: 844
- bars on an old split basis, rebased by a split recorded within 30 days: 0
- rises over 10x no recorded split explains, that day's return unknown: 5
- falls over 90% kept as returns: 4
- days adj_close and close disagree over 2x, smaller move kept: 25
- lines whose company has shares beyond them (A or unlisted domestic shares): ME on this line's count from the latest quote snapshot, the first for days before it; B/M on the company's: 3, company over line shares median 1.03, max 6.5, snapshots 2026-11-30, 2026-12-01
- share reports that jumped 2.5x with no price move to explain it: 18 in 14 symbols
- symbols with prices and shares: 523
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 33; 0
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 0
- recycled tickers, each later issuer another from the copy that first lists it: 0
- ledger on the night of 2026-12-01: 1883 days sealed, through 2026-11-27; 148369 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 160, USD 66, CNY 41, MYR 26, HKD 16, IDR 3, AUD 3, THB 3, TWD 1, PHP 1
- SGD risk-free rate: MAS's SORA, accrued per calendar day, last value 2026-11-27, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): none
- published values restated tonight (SG_factors_vw_daily.csv): 2121
- days a factor is missing because a leg is empty (SGD vw): none
- published values restated tonight (SG_factors_vw_daily_SGD.csv): 2114
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (SG_factors_vwc_daily.csv): 2129
- days a factor is missing because a leg is empty (SGD vwc): none
- published values restated tonight (SG_factors_vwc_daily_SGD.csv): 2128
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 1
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 0
- identity in doubt, out of the June sorts: 2025-06 0; 2026-06 1
- identity in doubt, out of HML_DEVIL: 2025-06 0; 2025-09 1; 2025-12 2; 2026-06 1; 2026-08 2

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 567 | 441 | 444 | 428 | 469 | 485 | 482 | 412 | 410 | 422 | 43 | 77 |
| 2026-06 | 557 | 465 | 472 | 450 | 467 | 486 | 488 | 415 | 412 | 434 | 46 | 49 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 63 | 106 | 200 | 13 | 17 | 13 |
| BM | 2026-06 | 77 | 82 | 210 | 14 | 18 | 14 |
| DEVIL | fewest of 17 | 65 | 82 | 205 | 13 | 16 | 13 |
| INV | 2025-06 | 206 | 83 | 90 | 13 | 17 | 13 |
| INV | 2026-06 | 176 | 84 | 128 | 14 | 18 | 14 |
| OP | 2025-06 | 168 | 117 | 82 | 13 | 17 | 13 |
| OP | 2026-06 | 194 | 84 | 88 | 14 | 18 | 14 |
| PRIOR | fewest of 358 | 163 | 69 | 56 | 13 | 16 | 12 |
| STREV | fewest of 358 | 72 | 45 | 30 | 13 | 16 | 12 |
