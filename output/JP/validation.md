# JP validation

Our USD factors (`JP_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Mkt-RF | 304 | 2025-07-01 | 2026-09-30 | 0.982 | 0.993 | 15 | 3.847 | -1.497 | 22.907 | 24.404 | 1.033 |
| SMB | KF SMB | 304 | 2025-07-01 | 2026-09-30 | 0.997 | 0.997 | 15 | 0.681 | 0.294 | -6.520 | -6.814 | 1.006 |
| HML | KF HML | 304 | 2025-07-01 | 2026-09-30 | 0.947 | 0.957 | 15 | 3.495 | 9.410 | 37.420 | 28.010 | 1.020 |
| RMW | KF RMW | 304 | 2025-07-01 | 2026-09-30 | 0.912 | 0.846 | 15 | 3.857 | -0.639 | -25.317 | -24.678 | 0.939 |
| CMA | KF CMA | 304 | 2025-07-01 | 2026-09-30 | 0.749 | 0.263 | 15 | 4.534 | -6.181 | 8.740 | 14.921 | 0.974 |
| UMD | KF WML | 304 | 2025-07-01 | 2026-09-30 | 0.995 | 0.990 | 15 | 2.714 | -3.652 | 13.905 | 17.557 | 1.009 |
| Mkt-RF | AQR MKT JPN | 304 | 2025-07-01 | 2026-09-30 | 0.956 | 0.989 | 15 | 5.906 | -1.165 | 22.907 | 24.072 | 1.031 |
| SMB | AQR SMB JPN | 304 | 2025-07-01 | 2026-09-30 | 0.822 | 0.891 | 15 | 5.394 | -0.364 | -6.520 | -6.156 | 1.120 |
| HML | AQR HML_FF JPN | 304 | 2025-07-01 | 2026-09-30 | 0.901 | 0.900 | 15 | 4.726 | 14.955 | 37.420 | 22.465 | 1.140 |
| UMD | AQR UMD JPN | 304 | 2025-07-01 | 2026-09-30 | 0.988 | 0.992 | 15 | 6.346 | 3.655 | 13.905 | 10.249 | 1.243 |
| HML_DEVIL | AQR HML_DEVIL JPN | 285 | 2025-07-01 | 2026-08-31 | 0.970 | 0.989 | 14 | 3.967 | 6.803 | 25.811 | 19.008 | 1.102 |
| BAB | AQR BAB JPN | 304 | 2025-07-01 | 2026-09-30 | 0.966 | 0.988 | 15 | 4.151 | -3.294 | -15.949 | -12.654 | 1.071 |

## vw, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| STR | 343 | -9.16 | 23.02 | -0.46 | 0.238 | -0.416 | -0.213 | -0.184 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Mkt-RF | 242 | 2025-07-01 | 2026-06-29 | 0.962 | 0.963 | 12 | 5.378 | -4.173 | 20.142 | 24.315 | 0.947 |
| SMB | KF SMB | 242 | 2025-07-01 | 2026-06-29 | 0.968 | 0.974 | 12 | 2.479 | -0.859 | -14.000 | -13.141 | 0.879 |
| HML | KF HML | 242 | 2025-07-01 | 2026-06-29 | 0.902 | 0.936 | 12 | 4.534 | 13.279 | 41.645 | 28.366 | 0.984 |
| RMW | KF RMW | 242 | 2025-07-01 | 2026-06-29 | 0.923 | 0.743 | 12 | 3.667 | -0.629 | -25.444 | -24.815 | 0.812 |
| CMA | KF CMA | 242 | 2025-07-01 | 2026-06-29 | 0.569 | 0.235 | 12 | 5.149 | -12.372 | 3.487 | 15.859 | 0.886 |
| UMD | KF WML | 242 | 2025-07-01 | 2026-06-29 | 0.983 | 0.985 | 12 | 4.048 | -7.957 | 26.583 | 34.541 | 0.921 |
| Mkt-RF | AQR MKT JPN | 242 | 2025-07-01 | 2026-06-29 | 0.936 | 0.959 | 12 | 6.931 | -3.463 | 20.142 | 23.606 | 0.943 |
| SMB | AQR SMB JPN | 242 | 2025-07-01 | 2026-06-29 | 0.906 | 0.914 | 12 | 3.660 | -3.853 | -14.000 | -10.147 | 0.962 |
| HML | AQR HML_FF JPN | 242 | 2025-07-01 | 2026-06-29 | 0.866 | 0.868 | 12 | 5.084 | 17.575 | 41.645 | 24.070 | 1.106 |
| UMD | AQR UMD JPN | 242 | 2025-07-01 | 2026-06-29 | 0.973 | 0.975 | 12 | 4.859 | 2.348 | 26.583 | 24.235 | 1.144 |
| HML_DEVIL | AQR HML_DEVIL JPN | 242 | 2025-07-01 | 2026-06-29 | 0.937 | 0.994 | 12 | 4.427 | 10.723 | 22.994 | 12.271 | 0.962 |
| BAB | AQR BAB JPN | 242 | 2025-07-01 | 2026-06-29 | 0.963 | 0.984 | 12 | 4.090 | -4.578 | -23.954 | -19.376 | 1.081 |

## vwc, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| STR | 242 | -21.64 | 14.65 | -1.45 | -0.478 | -0.537 | -0.237 | -0.138 |

## Portfolios of the factors without a benchmark

| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |
|---|---|---|---|---|
| STREV | B/H | 344 | 154 (138 to 167) | 16.7% |
| STREV | B/L | 344 | 154 (138 to 167) | 17.7% |
| STREV | B/M | 344 | 205 (184 to 223) | 26.2% |
| STREV | S/H | 344 | 648 (210 to 1364) | 19.1% |
| STREV | S/L | 344 | 1099 (396 to 1789) | 19.1% |
| STREV | S/M | 344 | 1362 (849 to 2105) | 21.0% |

## Notes

Kioxia (285A.T) explains almost all of HML's gap to KF. Yahoo's book equity for its fiscal year to March 2024, the year before its December 2024 IPO, puts it in big value in June 2025, and it multiplied many times over from July 2025 to September 2026. KF's HML behaves as if Worldscope's figures put it elsewhere. Without it, HML's mean gap is +0.22% a year instead of +9.30%, its daily correlation 0.982 instead of 0.948, and CMA's 0.828 instead of 0.750 (measured on the frozen formations, dropping its rows). It stays in: its book equity is its filing's, and leaving a stock out to match a benchmark would fit the benchmark, not the rule.

