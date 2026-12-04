# HKSG coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 3466
- symbols with prices: 3273
- board days Yahoo has for under half the board's usual stocks, dropped: 1
- symbols priced in another currency, converted at each day's rate: 3460
- prices unchanged for 10 sessions or more, repeats unknown (HK): 183660 stock-days in 1144 symbols
- bad ticks masked (HK): 35
- bars on an old split basis, rebased by a split recorded within 30 days (HK): 3
- rises over 10x no recorded split explains, that day's return unknown (HK): 2
- falls over 90% kept as returns (HK): 23
- days adj_close and close disagree over 2x, smaller move kept (HK): 12
- prices unchanged for 10 sessions or more, repeats unknown (SG): 92900 stock-days in 320 symbols
- bad ticks masked (SG): 844
- bars on an old split basis, rebased by a split recorded within 30 days (SG): 0
- rises over 10x no recorded split explains, that day's return unknown (SG): 5
- falls over 90% kept as returns (SG): 4
- days adj_close and close disagree over 2x, smaller move kept (SG): 25
- lines whose company has shares beyond them (A or unlisted domestic shares): ME on this line's count from the latest quote snapshot, the first for days before it; B/M on the company's: 486, company over line shares median 3.48, max 33.6, snapshots 2026-11-30, 2026-12-01
- share reports that jumped 2.5x with no price move to explain it: 178 in 125 symbols
- symbols with prices and shares: 3255
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 619; 0
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 3
- recycled tickers, each later issuer another from the copy that first lists it: 7
- ledger on the night of 2026-12-01: 1919 days sealed, through 2026-11-27; 488663 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 3090, CNY 1450, HKD 1154, SGD 414, MYR 43, MOP 6, AUD 5, JPY 4, THB 4, EUR 3, IDR 3, CAD 2, TWD 1, PHP 1
- USD risk-free rate: Ken French's daily RF, last value 2026-09-30, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): UMD 2, STR 1
- published values restated tonight (HKSG_factors_vw_daily.csv): 2123
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (HKSG_factors_vwc_daily.csv): 2152
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 11
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 6
- identity in doubt, out of the June sorts: 2025-06 15; 2026-06 18
- identity in doubt, out of HML_DEVIL: 2025-06 15; 2025-08 20; 2025-09 22; 2025-10 23; 2025-11 26; 2025-12 27; 2026-01 28; 2026-02 32; 2026-03 35; 2026-04 37; 2026-06 18; 2026-07 23; 2026-08 25; 2026-09 28; 2026-10 30

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 3181 | 2874 | 2884 | 2767 | 2797 | 2983 | 2978 | 2574 | 2564 | 2728 | 318 | 172 |
| 2026-06 | 3204 | 2915 | 2929 | 2874 | 2703 | 2897 | 2883 | 2548 | 2539 | 2703 | 325 | 120 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 338 | 623 | 1295 | 96 | 126 | 96 |
| BM | 2026-06 | 347 | 582 | 1294 | 98 | 129 | 98 |
| DEVIL | fewest of 17 | 300 | 534 | 1271 | 89 | 118 | 89 |
| INV | 2025-06 | 1390 | 547 | 472 | 96 | 127 | 96 |
| INV | 2026-06 | 1400 | 553 | 427 | 97 | 129 | 97 |
| OP | 2025-06 | 1364 | 556 | 326 | 96 | 126 | 96 |
| OP | 2026-06 | 1341 | 576 | 297 | 98 | 129 | 98 |
| PRIOR | fewest of 364 | 1019 | 511 | 351 | 90 | 120 | 90 |
| STREV | fewest of 364 | 500 | 392 | 273 | 90 | 120 | 90 |
