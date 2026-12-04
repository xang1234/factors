# SG validation

Our USD factors (`SG_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | AQR MKT SGP | 317 | 2025-07-01 | 2026-09-30 | 0.963 | 0.992 | 15 | 2.917 | 2.007 | 27.428 | 25.422 | 0.986 |
| SMB | AQR SMB SGP | 317 | 2025-07-01 | 2026-09-30 | 0.623 | 0.901 | 15 | 8.504 | -11.944 | -3.332 | 8.612 | 1.078 |
| HML | AQR HML_FF SGP | 317 | 2025-07-01 | 2026-09-30 | 0.590 | 0.551 | 15 | 9.023 | -4.455 | -6.862 | -2.407 | 0.877 |
| UMD | AQR UMD SGP | 317 | 2025-07-01 | 2026-09-30 | 0.788 | 0.799 | 15 | 8.165 | -14.810 | 6.506 | 21.316 | 1.203 |
| HML_DEVIL | AQR HML_DEVIL SGP | 295 | 2025-07-01 | 2026-08-31 | 0.587 | 0.513 | 14 | 9.012 | -14.999 | -12.557 | 2.443 | 0.905 |
| BAB | AQR BAB SGP | 317 | 2025-07-01 | 2026-09-30 | 0.405 | 0.456 | 15 | 21.804 | 7.360 | 14.600 | 7.241 | 1.092 |

## vw, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| RMW | 357 | 12.59 | 9.15 | 1.64 | 0.182 | -0.103 | -0.470 | -0.773 |
| CMA | 357 | -6.72 | 9.20 | -0.87 | -0.190 | -0.408 | 0.288 | 0.309 |
| STR | 357 | 13.83 | 10.64 | 1.55 | 0.096 | -0.341 | -0.076 | -0.002 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | AQR MKT SGP | 251 | 2025-07-01 | 2026-06-29 | 0.937 | 0.936 | 12 | 3.929 | -1.295 | 23.569 | 24.865 | 0.980 |
| SMB | AQR SMB SGP | 251 | 2025-07-01 | 2026-06-29 | 0.636 | 0.883 | 12 | 8.222 | -7.043 | 7.663 | 14.706 | 1.050 |
| HML | AQR HML_FF SGP | 251 | 2025-07-01 | 2026-06-29 | 0.598 | 0.630 | 12 | 9.033 | -5.326 | -5.275 | 0.051 | 0.880 |
| UMD | AQR UMD SGP | 251 | 2025-07-01 | 2026-06-29 | 0.804 | 0.891 | 12 | 7.993 | -15.345 | 1.511 | 16.856 | 1.183 |
| HML_DEVIL | AQR HML_DEVIL SGP | 251 | 2025-07-01 | 2026-06-29 | 0.625 | 0.684 | 12 | 8.559 | -12.063 | -9.687 | 2.376 | 0.892 |
| BAB | AQR BAB SGP | 251 | 2025-07-01 | 2026-06-29 | 0.439 | 0.287 | 12 | 21.370 | 12.219 | 18.456 | 6.237 | 1.141 |

## vwc, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| RMW | 251 | 18.39 | 9.51 | 1.93 | 0.140 | -0.436 | -0.416 | -0.793 |
| CMA | 251 | -8.39 | 8.45 | -0.99 | -0.037 | 0.010 | 0.259 | 0.411 |
| STR | 251 | 14.01 | 9.24 | 1.51 | -0.080 | -0.396 | -0.044 | 0.180 |

## Portfolios of the factors without a benchmark

| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |
|---|---|---|---|---|
| INV | B/H | 2 | 14 (13 to 14) | 47.8% |
| INV | B/L | 2 | 14 (13 to 14) | 55.8% |
| INV | B/M | 2 | 18 (17 to 18) | 74.9% |
| INV | S/H | 2 | 109 (90 to 128) | 67.1% |
| INV | S/L | 2 | 191 (176 to 206) | 65.0% |
| INV | S/M | 2 | 84 (83 to 84) | 69.5% |
| OP | B/H | 2 | 14 (13 to 14) | 35.4% |
| OP | B/L | 2 | 14 (13 to 14) | 32.6% |
| OP | B/M | 2 | 18 (17 to 18) | 23.3% |
| OP | S/H | 2 | 85 (82 to 88) | 42.2% |
| OP | S/L | 2 | 181 (168 to 194) | 35.7% |
| OP | S/M | 2 | 100 (84 to 117) | 48.4% |
| STREV | B/H | 378 | 14 (12 to 16) | 20.1% |
| STREV | B/L | 378 | 14 (13 to 18) | 23.5% |
| STREV | B/M | 378 | 18 (16 to 20) | 28.1% |
| STREV | S/H | 378 | 123 (30 to 231) | 22.5% |
| STREV | S/L | 378 | 177 (72 to 311) | 23.6% |
| STREV | S/M | 378 | 121 (45 to 221) | 33.5% |

