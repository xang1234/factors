# JP coverage

Counts of symbols. A June t formation uses ME for December t-1 and June t, BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.

- symbols in universe: 3884
- symbols with prices: 3706
- board days Yahoo has for under half the board's usual stocks, dropped: 0
- prices unchanged for 10 sessions or more, repeats unknown: 5902 stock-days in 53 symbols
- bad ticks masked: 7
- bars on an old split basis, rebased by a split recorded within 30 days: 0
- rises over 10x no recorded split explains, that day's return unknown: 1
- falls over 90% kept as returns: 0
- days adj_close and close disagree over 2x, smaller move kept: 3
- share reports that jumped 2.5x with no price move to explain it: 30 in 26 symbols
- symbols with prices and shares: 3706
- split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return: 1134; 0
- tickers Yahoo moved with their history, the issuer keeping its first ticker's id: 2
- recycled tickers, each later issuer another from the copy that first lists it: 0
- ledger on the night of 2026-12-01: 1828 days sealed, through 2026-11-27; 4420 restated values logged
- symbols with statements converted from another currency at the fiscal year-end rate: 1, USD 1
- JPY risk-free rate: the Bank of Japan's uncollateralized overnight call rate, accrued per calendar day, last value 2026-11-26, carried forward after
- factor rows published through: 2026-11-27, capped ones through 2026-06-29
- days a factor is missing because a leg is empty (USD vw): none
- published values restated tonight (JP_factors_vw_daily.csv): 79
- days a factor is missing because a leg is empty (JPY vw): none
- published values restated tonight (JP_factors_vw_daily_JPY.csv): 80
- days a factor is missing because a leg is empty (USD vwc): none
- published values restated tonight (JP_factors_vwc_daily.csv): 79
- days a factor is missing because a leg is empty (JPY vwc): none
- published values restated tonight (JP_factors_vwc_daily_JPY.csv): 83
- firms under several symbols (same statements and name), counted once, under the first class alphabetically with a price that day: 0
- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: 0
- identity in doubt, out of the June sorts: 2025-06 2; 2026-06 5
- identity in doubt, out of HML_DEVIL: 2025-06 2; 2025-08 3; 2025-09 4; 2025-12 5; 2026-04 6; 2026-06 5; 2026-07 6; 2026-10 9

| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2025-06 | 3803 | 3602 | 3602 | 3577 | 3605 | 3611 | 3604 | 3556 | 3552 | 3555 | 541 | 178 |
| 2026-06 | 3709 | 3665 | 3666 | 3639 | 3540 | 3536 | 3533 | 3493 | 3482 | 3485 | 476 | 21 |

Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one formation holding a day of the output does.

| sort | formation | S/L | S/M | S/H | B/L | B/M | B/H |
|---|---|---|---|---|---|---|---|
| BM | 2025-06 | 763 | 932 | 1320 | 163 | 216 | 162 |
| BM | 2026-06 | 788 | 872 | 1357 | 143 | 190 | 143 |
| DEVIL | fewest of 17 | 569 | 874 | 1256 | 143 | 190 | 143 |
| INV | 2025-06 | 1360 | 798 | 858 | 162 | 215 | 162 |
| INV | 2026-06 | 1051 | 861 | 1097 | 143 | 190 | 143 |
| OP | 2025-06 | 1450 | 798 | 763 | 163 | 216 | 162 |
| OP | 2026-06 | 1433 | 783 | 790 | 143 | 190 | 143 |
| PRIOR | fewest of 344 | 860 | 875 | 262 | 138 | 184 | 138 |
| STREV | fewest of 344 | 396 | 849 | 210 | 138 | 184 | 138 |
