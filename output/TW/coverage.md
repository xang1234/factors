# TW coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 1987
- symbols with prices: 1987
- board days Yahoo has for under half the board's usual stocks, dropped: 1
- prices unchanged for 10 sessions or more, repeats unknown: 15451 stock-days in 175 symbols
- bad ticks masked: 1
- bars on an old split basis, rebased by a split recorded within 30 days: 1
- rises over 10x no recorded split explains, that day's return unknown: 4
- falls over 90% kept as returns: 1
- days adj_close and close disagree over 2x, smaller move kept: 0
- share reports that jumped 2.5x with no price move to explain it: 43 in 29 symbols
- symbols with prices and shares: 1980
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 1407; 2
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 0
- recycled tickers, each later issuer another from the copy that first lists it: 0
- ledger on the night of 2026-12-01: 1821 days sealed, through 2026-11-27; 11807 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 0
- TWD risk-free rate: the central bank's weighted average interbank overnight call-loan rate, accrued per calendar day, last value 2026-11-30, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): none
- published values restated tonight (TW_factors_vw_daily.csv): 442
- days a factor is missing because a leg is empty (TWD vw): none
- published values restated tonight (TW_factors_vw_daily_TWD.csv): 437
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (TW_factors_vwc_daily.csv): 461
- days a factor is missing because a leg is empty (TWD vwc): none
- published values restated tonight (TW_factors_vwc_daily_TWD.csv): 448
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 0
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 0
- identity in doubt, out of the June sorts: 2025-06 2; 2026-06 4
- identity in doubt, out of HML_DEVIL: 2025-06 2; 2025-07 2; 2025-08 1; 2025-09 2; 2025-12 3; 2026-05 5; 2026-06 4; 2026-07 6; 2026-08 7; 2026-09 11

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 1879 | 1876 | 1876 | 1861 | 1878 | 1877 | 1878 | 1859 | 1858 | 1859 | 337 | 0 |
| 2026-06 | 1963 | 1959 | 1955 | 1936 | 1946 | 1940 | 1945 | 1919 | 1913 | 1918 | 203 | 0 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 158 | 808 | 556 | 101 | 135 | 101 |
| BM | 2026-06 | 90 | 799 | 827 | 61 | 81 | 61 |
| DEVIL | fewest of 17 | 44 | 435 | 667 | 55 | 72 | 54 |
| INV | 2025-06 | 766 | 461 | 295 | 101 | 135 | 101 |
| INV | 2026-06 | 921 | 540 | 254 | 61 | 81 | 61 |
| OP | 2025-06 | 912 | 448 | 161 | 101 | 135 | 101 |
| OP | 2026-06 | 1060 | 510 | 140 | 61 | 81 | 61 |
| PRIOR | fewest of 346 | 610 | 256 | 52 | 54 | 71 | 54 |
| REVMOM | fewest of 16 | 558 | 444 | 232 | 58 | 76 | 57 |
| STREV | fewest of 346 | 142 | 448 | 129 | 54 | 71 | 54 |
