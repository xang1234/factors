# HK coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 2858
- symbols with prices: 2745
- board days Yahoo has for under half the board's usual stocks, dropped: 0
- prices unchanged for 10 sessions or more, repeats unknown: 183660 stock-days in 1144 symbols
- bad ticks masked: 35
- bars on an old split basis, rebased by a split recorded within 30 days: 3
- rises over 10x no recorded split explains, that day's return unknown: 2
- falls over 90% kept as returns: 22
- days adj_close and close disagree over 2x, smaller move kept: 12
- lines whose company has shares beyond them (A or unlisted domestic shares): ME on this line's count from the latest quote snapshot, the first for days before it; B/M on the company's: 483, company over line shares median 3.48, max 33.6, snapshots 2026-11-30, 2026-12-01
- share reports that jumped 2.5x with no price move to explain it: 153 in 109 symbols
- symbols with prices and shares: 2732
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 586; 0
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 3
- recycled tickers, each later issuer another from the copy that first lists it: 7
- ledger on the night of 2026-12-01: 1846 days sealed, through 2026-11-27; 266246 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 1608, CNY 1420, USD 108, SGD 44, MYR 17, MOP 6, JPY 4, AUD 3, EUR 3, CAD 2, THB 1
- HKD risk-free rate: the HKMA's overnight HIBOR, accrued per calendar day, last value 2026-11-30, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): none
- published values restated tonight (HK_factors_vw_daily.csv): 2029
- days a factor is missing because a leg is empty (HKD vw): none
- published values restated tonight (HK_factors_vw_daily_HKD.csv): 2031
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (HK_factors_vwc_daily.csv): 2047
- days a factor is missing because a leg is empty (HKD vwc): none
- published values restated tonight (HK_factors_vwc_daily_HKD.csv): 2045
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 1
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 0
- identity in doubt, out of the June sorts: 2025-06 14; 2026-06 17
- identity in doubt, out of HML_DEVIL: 2025-06 14; 2025-08 18; 2025-09 19; 2025-10 20; 2025-11 22; 2026-01 23; 2026-02 27; 2026-03 30; 2026-04 32; 2026-06 17; 2026-07 22; 2026-08 23; 2026-09 26; 2026-10 28

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 2614 | 2433 | 2444 | 2346 | 2328 | 2498 | 2496 | 2175 | 2167 | 2319 | 278 | 95 |
| 2026-06 | 2647 | 2450 | 2462 | 2434 | 2236 | 2411 | 2395 | 2147 | 2141 | 2283 | 279 | 71 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 268 | 520 | 1109 | 84 | 110 | 84 |
| BM | 2026-06 | 288 | 507 | 1073 | 84 | 111 | 84 |
| DEVIL | fewest of 17 | 253 | 431 | 1072 | 77 | 102 | 77 |
| INV | 2025-06 | 1211 | 438 | 391 | 84 | 111 | 84 |
| INV | 2026-06 | 1226 | 445 | 335 | 83 | 111 | 83 |
| OP | 2025-06 | 1188 | 455 | 246 | 84 | 110 | 84 |
| OP | 2026-06 | 1161 | 481 | 220 | 84 | 111 | 84 |
| PRIOR | fewest of 351 | 821 | 382 | 291 | 78 | 104 | 78 |
| STREV | fewest of 351 | 417 | 261 | 242 | 78 | 104 | 78 |
