# TW validation

Our USD factors (`TW_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

JKP (jkpfactors.com, CC BY-NC 4.0: downloaded for validation only, never re-hosted) sorts stocks into terciles each month with value weights capped at the NYSE 80th percentile, not 2x3 portfolios, so lower correlations are expected than against Ken French. Its daily files end in December 2025, so the overlap is July to December 2025, about 125 trading days and 6 months. Its returns are already signed by each factor's direction (small minus big, low minus high asset growth, losers minus winners, low minus high beta). Its be_me divides by the latest month-end ME, so it serves HML_DEVIL as well as HML.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | JKP twn mkt | 126 | 2025-07-01 | 2025-12-31 | 0.887 | 0.910 | 6 | 8.385 | 17.612 | 36.932 | 19.320 | 1.253 |
| SMB | JKP twn market_equity | 126 | 2025-07-01 | 2025-12-31 | 0.835 | 0.940 | 6 | 5.147 | -4.052 | -31.474 | -27.422 | 1.285 |
| HML | JKP twn be_me | 126 | 2025-07-01 | 2025-12-31 | 0.845 | 0.299 | 6 | 8.396 | 9.652 | -14.277 | -23.929 | 0.867 |
| RMW | JKP twn ope_be | 126 | 2025-07-01 | 2025-12-31 | 0.773 | 0.817 | 6 | 7.117 | -10.879 | 4.928 | 15.806 | 0.970 |
| CMA | JKP twn at_gr1 | 126 | 2025-07-01 | 2025-12-31 | 0.796 | 0.621 | 6 | 7.643 | 2.567 | -23.982 | -26.548 | 0.911 |
| UMD | JKP twn ret_12_1 | 126 | 2025-07-01 | 2025-12-31 | 0.827 | 0.864 | 6 | 7.830 | 6.782 | 30.742 | 23.960 | 0.967 |
| STR | JKP twn ret_1_0 | 126 | 2025-07-01 | 2025-12-31 | 0.645 | 0.819 | 6 | 11.194 | -17.117 | -36.775 | -19.658 | 0.889 |
| HML_DEVIL | JKP twn be_me | 126 | 2025-07-01 | 2025-12-31 | 0.881 | 0.621 | 6 | 7.509 | 4.827 | -19.102 | -23.929 | 0.945 |
| BAB | JKP twn betabab_1260d | 126 | 2025-07-01 | 2025-12-31 | 0.818 | 0.503 | 6 | 13.402 | 30.381 | -55.112 | -85.493 | 0.673 |

## vw, monthly-only benchmarks

Our daily returns compounded to whole months. TE and mean difference annualized as monthly x 12 and std x sqrt 12.

| factor | benchmark | months | first | last | monthly corr | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Emerging_5_Factors Mkt-RF | 15 | 2025-07 | 2026-09 | 0.945 | 13.152 | 33.296 | 56.384 | 23.088 | 1.480 |
| SMB | KF Emerging_5_Factors SMB | 15 | 2025-07 | 2026-09 | 0.723 | 10.266 | -22.780 | -38.300 | -15.520 | 1.386 |
| HML | KF Emerging_5_Factors HML | 15 | 2025-07 | 2026-09 | 0.703 | 15.993 | -2.761 | 0.695 | 3.456 | 2.281 |
| RMW | KF Emerging_5_Factors RMW | 15 | 2025-07 | 2026-09 | 0.220 | 12.196 | -18.318 | -6.654 | 11.664 | 1.953 |
| CMA | KF Emerging_5_Factors CMA | 15 | 2025-07 | 2026-09 | 0.055 | 15.409 | 3.904 | -2.312 | -6.216 | 1.372 |
| UMD | KF Emerging_MOM_Factor WML | 15 | 2025-07 | 2026-09 | 0.901 | 22.485 | 21.450 | 50.682 | 29.232 | 1.715 |

## vw, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| TW_REVMOM | 345 | 23.52 | 15.38 | 1.79 | 0.698 | 0.771 | -0.672 | -0.811 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | JKP twn mkt | 126 | 2025-07-01 | 2025-12-31 | 0.970 | 0.984 | 6 | 3.493 | 1.551 | 20.871 | 19.320 | 1.003 |
| SMB | JKP twn market_equity | 126 | 2025-07-01 | 2025-12-31 | 0.936 | 0.981 | 6 | 2.545 | 4.266 | -23.156 | -27.422 | 0.951 |
| HML | JKP twn be_me | 126 | 2025-07-01 | 2025-12-31 | 0.928 | 0.698 | 6 | 6.176 | 17.948 | -5.981 | -23.929 | 0.802 |
| RMW | JKP twn ope_be | 126 | 2025-07-01 | 2025-12-31 | 0.890 | 0.885 | 6 | 5.164 | -22.018 | -6.211 | 15.806 | 0.733 |
| CMA | JKP twn at_gr1 | 126 | 2025-07-01 | 2025-12-31 | 0.911 | 0.880 | 6 | 5.424 | 14.970 | -11.579 | -26.548 | 0.768 |
| UMD | JKP twn ret_12_1 | 126 | 2025-07-01 | 2025-12-31 | 0.915 | 0.828 | 6 | 5.505 | 6.105 | 30.065 | 23.960 | 0.963 |
| STR | JKP twn ret_1_0 | 126 | 2025-07-01 | 2025-12-31 | 0.709 | 0.917 | 6 | 10.041 | -18.239 | -37.897 | -19.658 | 0.853 |
| HML_DEVIL | JKP twn be_me | 126 | 2025-07-01 | 2025-12-31 | 0.968 | 0.880 | 6 | 3.987 | 8.937 | -14.992 | -23.929 | 0.929 |
| BAB | JKP twn betabab_1260d | 126 | 2025-07-01 | 2025-12-31 | 0.818 | 0.503 | 6 | 13.402 | 30.381 | -55.112 | -85.493 | 0.673 |

## vwc, monthly-only benchmarks

Our daily returns compounded to whole months. TE and mean difference annualized as monthly x 12 and std x sqrt 12.

| factor | benchmark | months | first | last | monthly corr | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Emerging_5_Factors Mkt-RF | 11 | 2025-07 | 2026-05 | 0.914 | 12.122 | 20.627 | 55.722 | 35.095 | 1.260 |
| SMB | KF Emerging_5_Factors SMB | 11 | 2025-07 | 2026-05 | 0.773 | 8.781 | -10.361 | -34.459 | -24.098 | 1.339 |
| HML | KF Emerging_5_Factors HML | 11 | 2025-07 | 2026-05 | 0.736 | 17.474 | -15.618 | -17.342 | -1.724 | 3.105 |
| RMW | KF Emerging_5_Factors RMW | 11 | 2025-07 | 2026-05 | -0.098 | 12.916 | -19.184 | -3.170 | 16.015 | 1.932 |
| CMA | KF Emerging_5_Factors CMA | 11 | 2025-07 | 2026-05 | 0.242 | 14.366 | 5.215 | -7.233 | -12.447 | 2.224 |
| UMD | KF Emerging_MOM_Factor WML | 11 | 2025-07 | 2026-05 | 0.788 | 18.893 | 33.544 | 76.176 | 42.633 | 1.659 |

## vwc, factors without a benchmark

Annualized mean and volatility in percent; t is the mean over its standard error. Correlations are with our own UMD and HML, daily and over whole months.

| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |
|---|---|---|---|---|---|---|---|---|
| TW_REVMOM | 241 | 52.92 | 12.34 | 4.20 | 0.813 | 0.880 | -0.645 | -0.645 |

## Portfolios of the factors without a benchmark

| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |
|---|---|---|---|---|
| REVMOM | B/H | 17 | 100 (57 to 128) | 41.7% |
| REVMOM | B/L | 17 | 100 (58 to 128) | 40.1% |
| REVMOM | B/M | 17 | 133 (76 to 170) | 46.4% |
| REVMOM | S/H | 17 | 302 (232 to 425) | 49.1% |
| REVMOM | S/L | 17 | 750 (558 to 986) | 37.9% |
| REVMOM | S/M | 17 | 504 (444 to 610) | 49.2% |

