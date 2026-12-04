# HKSG validation

Our USD factors (`HKSG_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Mkt-RF | 321 | 2025-07-01 | 2026-09-30 | 0.718 | 0.831 | 15 | 10.844 | -3.581 | 6.648 | 10.229 | 1.325 |
| SMB | KF SMB | 321 | 2025-07-01 | 2026-09-30 | 0.412 | 0.380 | 15 | 9.103 | -4.009 | -0.013 | 3.996 | 1.093 |
| HML | KF HML | 321 | 2025-07-01 | 2026-09-30 | 0.447 | 0.480 | 15 | 11.647 | 3.068 | 20.881 | 17.813 | 1.326 |
| RMW | KF RMW | 321 | 2025-07-01 | 2026-09-30 | 0.285 | 0.136 | 15 | 8.873 | -3.752 | 0.896 | 4.647 | 1.248 |
| CMA | KF CMA | 321 | 2025-07-01 | 2026-09-30 | 0.327 | 0.328 | 15 | 9.022 | 12.539 | 11.738 | -0.801 | 0.951 |
| UMD | KF WML | 321 | 2025-07-01 | 2026-09-30 | 0.483 | 0.648 | 15 | 13.960 | 10.792 | 27.365 | 16.572 | 1.093 |

## vw, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| STR | 362 | -10.97 | 14.49 | -0.91 | -0.186 | -0.155 | -0.305 | -0.146 |
| HML_DEVIL | 363 | 19.34 | 14.35 | 1.62 | -0.280 | -0.580 | 0.897 | 0.856 |
| BAB | 363 | 53.03 | 12.23 | 5.20 | -0.040 | 0.270 | 0.280 | -0.085 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Mkt-RF | 254 | 2025-07-01 | 2026-06-29 | 0.761 | 0.886 | 12 | 10.046 | -5.445 | 4.010 | 9.455 | 1.243 |
| SMB | KF SMB | 254 | 2025-07-01 | 2026-06-29 | 0.386 | 0.349 | 12 | 8.417 | -4.785 | 2.021 | 6.806 | 0.859 |
| HML | KF HML | 254 | 2025-07-01 | 2026-06-29 | 0.387 | 0.284 | 12 | 11.035 | -0.329 | 17.192 | 17.521 | 1.166 |
| RMW | KF RMW | 254 | 2025-07-01 | 2026-06-29 | 0.286 | -0.097 | 12 | 8.876 | -2.309 | -0.205 | 2.103 | 1.163 |
| CMA | KF CMA | 254 | 2025-07-01 | 2026-06-29 | 0.450 | 0.555 | 12 | 7.523 | 6.124 | 7.027 | 0.903 | 0.872 |
| UMD | KF WML | 254 | 2025-07-01 | 2026-06-29 | 0.520 | 0.465 | 12 | 13.244 | 13.737 | 29.918 | 16.182 | 1.036 |

## vwc, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| STR | 254 | -26.18 | 12.64 | -2.08 | -0.214 | 0.088 | -0.055 | 0.090 |
| HML_DEVIL | 254 | 8.66 | 13.38 | 0.65 | -0.721 | -0.608 | 0.867 | 0.892 |
| BAB | 254 | 67.41 | 12.70 | 5.33 | -0.327 | 0.086 | 0.235 | 0.007 |

## Portfolios of the factors without a benchmark

| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |
|---|---|---|---|---|
| DEVIL | B/H | 17 | 99 (89 to 105) | 7.4% |
| DEVIL | B/L | 17 | 99 (89 to 105) | 9.0% |
| DEVIL | B/M | 17 | 131 (118 to 139) | 8.0% |
| DEVIL | S/H | 17 | 1375 (1271 to 1427) | 10.4% |
| DEVIL | S/L | 17 | 353 (300 to 411) | 19.4% |
| DEVIL | S/M | 17 | 613 (534 to 668) | 17.6% |
| STREV | B/H | 384 | 99 (12 to 108) | 19.6% |
| STREV | B/L | 384 | 99 (13 to 109) | 20.5% |
| STREV | B/M | 384 | 132 (16 to 144) | 22.9% |
| STREV | S/H | 384 | 707 (147 to 1234) | 18.5% |
| STREV | S/L | 384 | 1002 (83 to 1927) | 17.3% |
| STREV | S/M | 384 | 832 (132 to 1199) | 26.0% |

