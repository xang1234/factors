# KR coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 2558
- symbols with prices: 2552
- board days Yahoo has for under half the board's usual stocks, dropped: 2
- prices unchanged for 10 sessions or more, repeats unknown: 83719 stock-days in 616 symbols
- bad ticks masked: 2
- bars on an old split basis, rebased by a split recorded within 30 days: 8
- rises over 10x no recorded split explains, that day's return unknown: 4
- falls over 90% kept as returns: 3
- days adj_close and close disagree over 2x, smaller move kept: 1
- share reports that jumped 2.5x with no price move to explain it: 94 in 74 symbols
- symbols with prices and shares: 2547
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 573; 1
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 0
- recycled tickers, each later issuer another from the copy that first lists it: 0
- ledger on the night of 2026-12-01: 1836 days sealed, through 2026-11-27; 23082 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 1, CNY 1
- KRW risk-free rate: the OECD's monthly average Korean call money rate (FRED IRSTCI01KRM156N), each month's average accrued per calendar day, since no ECOS_API_KEY was set for the Bank of Korea's daily call rate, last value 2026-11-01, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): none
- published values restated tonight (KR_factors_vw_daily.csv): 1684
- days a factor is missing because a leg is empty (KRW vw): none
- published values restated tonight (KR_factors_vw_daily_KRW.csv): 1675
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (KR_factors_vwc_daily.csv): 1690
- days a factor is missing because a leg is empty (KRW vwc): none
- published values restated tonight (KR_factors_vwc_daily_KRW.csv): 1690
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 0
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 0
- identity in doubt, out of the June sorts: 2025-06 4; 2026-06 15
- identity in doubt, out of HML_DEVIL: 2025-06 4; 2025-09 5; 2025-12 9; 2026-02 10; 2026-04 11; 2026-05 14; 2026-06 15; 2026-07 16; 2026-08 18; 2026-09 22; 2026-10 24

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 2451 | 2401 | 2400 | 2343 | 2435 | 2438 | 2439 | 2340 | 2336 | 2337 | 384 | 6 |
| 2026-06 | 2519 | 2428 | 2432 | 2401 | 2477 | 2483 | 2482 | 2378 | 2373 | 2374 | 120 | 6 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 279 | 936 | 741 | 115 | 154 | 115 |
| BM | 2026-06 | 201 | 943 | 1114 | 36 | 48 | 36 |
| DEVIL | fewest of 17 | 109 | 540 | 873 | 36 | 48 | 36 |
| INV | 2025-06 | 1001 | 563 | 391 | 115 | 152 | 115 |
| INV | 2026-06 | 1299 | 538 | 418 | 36 | 47 | 36 |
| OP | 2025-06 | 1144 | 564 | 245 | 115 | 153 | 115 |
| OP | 2026-06 | 1370 | 654 | 230 | 36 | 47 | 36 |
| PRIOR | fewest of 346 | 899 | 250 | 97 | 33 | 42 | 33 |
| STREV | fewest of 346 | 214 | 326 | 126 | 33 | 43 | 33 |
