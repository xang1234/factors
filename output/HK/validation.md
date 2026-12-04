# HK validation

Our USD factors (`HK_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | AQR MKT HKG | 310 | 2025-07-02 | 2026-09-30 | 0.990 | 0.991 | 15 | 2.401 | 3.095 | 1.631 | -1.465 | 0.983 |
| SMB | AQR SMB HKG | 310 | 2025-07-02 | 2026-09-30 | 0.666 | 0.735 | 15 | 8.154 | -3.707 | -3.138 | 0.568 | 0.930 |
| HML | AQR HML_FF HKG | 310 | 2025-07-02 | 2026-09-30 | 0.749 | 0.702 | 15 | 9.188 | -1.494 | 24.932 | 26.427 | 1.140 |
| UMD | AQR UMD HKG | 310 | 2025-07-02 | 2026-09-30 | 0.879 | 0.977 | 15 | 6.862 | -0.586 | 16.695 | 17.281 | 1.105 |
| HML_DEVIL | AQR HML_DEVIL HKG | 288 | 2025-07-02 | 2026-08-31 | 0.837 | 0.866 | 14 | 8.626 | 0.985 | 17.754 | 16.769 | 1.098 |
| BAB | AQR BAB HKG | 310 | 2025-07-02 | 2026-09-30 | 0.915 | 0.953 | 15 | 5.142 | 1.043 | 67.865 | 66.822 | 0.997 |

## vw, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| RMW | 350 | -1.73 | 8.84 | -0.23 | -0.302 | -0.593 | 0.073 | -0.108 |
| CMA | 350 | 18.21 | 8.75 | 2.45 | 0.166 | -0.037 | 0.508 | 0.677 |
| STR | 350 | -14.15 | 16.03 | -1.04 | -0.232 | -0.301 | -0.349 | -0.120 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | AQR MKT HKG | 244 | 2025-07-02 | 2026-06-29 | 0.957 | 0.958 | 12 | 5.109 | 3.213 | -2.471 | -5.684 | 0.952 |
| SMB | AQR SMB HKG | 244 | 2025-07-02 | 2026-06-29 | 0.642 | 0.442 | 12 | 7.584 | -8.864 | -2.992 | 5.872 | 0.794 |
| HML | AQR HML_FF HKG | 244 | 2025-07-02 | 2026-06-29 | 0.681 | 0.651 | 12 | 9.247 | -9.246 | 22.639 | 31.885 | 1.037 |
| UMD | AQR UMD HKG | 244 | 2025-07-02 | 2026-06-29 | 0.843 | 0.888 | 12 | 7.616 | 1.120 | 21.091 | 19.971 | 1.193 |
| HML_DEVIL | AQR HML_DEVIL HKG | 244 | 2025-07-02 | 2026-06-29 | 0.745 | 0.751 | 12 | 9.995 | -2.658 | 13.826 | 16.484 | 1.153 |
| BAB | AQR BAB HKG | 244 | 2025-07-02 | 2026-06-29 | 0.913 | 0.940 | 12 | 5.344 | 1.028 | 72.526 | 71.498 | 1.020 |

## vwc, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| RMW | 244 | -6.51 | 8.80 | -0.73 | -0.213 | -0.377 | 0.279 | 0.049 |
| CMA | 244 | 11.15 | 7.21 | 1.52 | -0.269 | -0.389 | 0.377 | 0.723 |
| STR | 244 | -31.59 | 13.80 | -2.25 | -0.237 | 0.070 | -0.082 | 0.120 |

## Portfolios of the factors without a benchmark

| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |
|---|---|---|---|---|
| INV | B/H | 2 | 84 (83 to 84) | 45.6% |
| INV | B/L | 2 | 84 (83 to 84) | 44.0% |
| INV | B/M | 2 | 111 (111 to 111) | 50.7% |
| INV | S/H | 2 | 363 (335 to 391) | 77.6% |
| INV | S/L | 2 | 1218 (1211 to 1226) | 57.0% |
| INV | S/M | 2 | 442 (438 to 445) | 64.6% |
| OP | B/H | 2 | 84 (84 to 84) | 17.7% |
| OP | B/L | 2 | 84 (84 to 84) | 45.9% |
| OP | B/M | 2 | 110 (110 to 111) | 23.3% |
| OP | S/H | 2 | 233 (220 to 246) | 47.8% |
| OP | S/L | 2 | 1174 (1161 to 1188) | 44.8% |
| OP | S/M | 2 | 468 (455 to 481) | 43.5% |
| STREV | B/H | 363 | 88 (78 to 95) | 19.9% |
| STREV | B/L | 363 | 88 (78 to 95) | 20.0% |
| STREV | B/M | 363 | 117 (104 to 126) | 22.5% |
| STREV | S/H | 363 | 605 (242 to 1073) | 18.6% |
| STREV | S/L | 363 | 866 (417 to 1659) | 16.9% |
| STREV | S/M | 363 | 698 (261 to 995) | 26.4% |

