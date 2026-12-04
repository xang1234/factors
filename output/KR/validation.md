# KR validation

Our USD factors (`KR_factors_<weighting>_daily.csv`, read back from the CSV) against the benchmark named per row, on the days both have. TE and mean difference are annualized (daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. Benchmark files downloaded 2026-12-01, kept under data/vintages/.

JKP (jkpfactors.com, CC BY-NC 4.0: downloaded for validation only, never re-hosted) sorts stocks into terciles each month with value weights capped at the NYSE 80th percentile, not 2x3 portfolios, so lower correlations are expected than against Ken French. Its daily files end in December 2025, so the overlap is July to December 2025, about 125 trading days and 6 months. Its returns are already signed by each factor's direction (small minus big, low minus high asset growth, losers minus winners, low minus high beta). Its be_me divides by the latest month-end ME, so it serves HML_DEVIL as well as HML.

## vw

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | JKP kor mkt | 123 | 2025-07-01 | 2025-12-30 | 0.927 | 0.991 | 6 | 8.472 | 25.350 | 48.842 | 23.492 | 1.104 |
| SMB | JKP kor market_equity | 123 | 2025-07-01 | 2025-12-30 | 0.874 | 0.979 | 6 | 6.260 | -18.410 | -42.538 | -24.128 | 1.157 |
| HML | JKP kor be_me | 123 | 2025-07-01 | 2025-12-30 | 0.840 | 0.874 | 6 | 11.287 | -4.219 | -13.142 | -8.923 | 0.729 |
| RMW | JKP kor ope_be | 123 | 2025-07-01 | 2025-12-30 | 0.749 | 0.595 | 6 | 9.906 | 29.033 | 22.500 | -6.533 | 0.923 |
| CMA | JKP kor at_gr1 | 123 | 2025-07-01 | 2025-12-30 | 0.741 | 0.840 | 6 | 8.064 | -15.972 | -36.739 | -20.766 | 1.011 |
| UMD | JKP kor ret_12_1 | 123 | 2025-07-01 | 2025-12-30 | 0.871 | 0.743 | 6 | 10.688 | 10.111 | 13.418 | 3.306 | 1.017 |
| STR | JKP kor ret_1_0 | 123 | 2025-07-01 | 2025-12-30 | 0.524 | 0.887 | 6 | 17.722 | -35.307 | -6.876 | 28.431 | 0.922 |
| HML_DEVIL | JKP kor be_me | 123 | 2025-07-01 | 2025-12-30 | 0.887 | 0.847 | 6 | 9.442 | -16.621 | -25.545 | -8.923 | 0.929 |
| BAB | JKP kor betabab_1260d | 123 | 2025-07-01 | 2025-12-30 | 0.786 | 0.909 | 6 | 14.738 | 26.575 | -17.905 | -44.480 | 0.523 |

## vw, monthly-only benchmarks

Our daily returns compounded to whole months. TE and mean difference annualized as monthly x 12 and std x sqrt 12.

| factor | benchmark | months | first | last | monthly corr | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Emerging_5_Factors Mkt-RF | 15 | 2025-07 | 2026-09 | 0.939 | 32.781 | 47.404 | 70.492 | 23.088 | 2.464 |
| SMB | KF Emerging_5_Factors SMB | 15 | 2025-07 | 2026-09 | 0.817 | 26.144 | -33.888 | -49.408 | -15.520 | 3.184 |
| HML | KF Emerging_5_Factors HML | 15 | 2025-07 | 2026-09 | 0.633 | 20.763 | 20.882 | 24.338 | 3.456 | 2.742 |
| RMW | KF Emerging_5_Factors RMW | 15 | 2025-07 | 2026-09 | 0.873 | 24.531 | 39.031 | 50.695 | 11.664 | 4.843 |
| CMA | KF Emerging_5_Factors CMA | 15 | 2025-07 | 2026-09 | 0.811 | 14.255 | -24.672 | -30.888 | -6.216 | 2.224 |
| UMD | KF Emerging_MOM_Factor WML | 15 | 2025-07 | 2026-09 | 0.906 | 24.794 | 21.713 | 50.945 | 29.232 | 1.830 |

## vwc

| factor | benchmark | days | first | last | daily corr | monthly corr | months | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | JKP kor mkt | 123 | 2025-07-01 | 2025-12-30 | 0.983 | 0.997 | 6 | 3.791 | -2.072 | 21.420 | 23.492 | 0.973 |
| SMB | JKP kor market_equity | 123 | 2025-07-01 | 2025-12-30 | 0.942 | 0.968 | 6 | 3.733 | 3.240 | -20.888 | -24.128 | 0.938 |
| HML | JKP kor be_me | 123 | 2025-07-01 | 2025-12-30 | 0.855 | 0.859 | 6 | 10.821 | -5.800 | -14.723 | -8.923 | 0.737 |
| RMW | JKP kor ope_be | 123 | 2025-07-01 | 2025-12-30 | 0.861 | 0.682 | 6 | 7.699 | 11.033 | 4.500 | -6.533 | 0.703 |
| CMA | JKP kor at_gr1 | 123 | 2025-07-01 | 2025-12-30 | 0.800 | 0.950 | 6 | 6.714 | -1.399 | -22.165 | -20.766 | 0.742 |
| UMD | JKP kor ret_12_1 | 123 | 2025-07-01 | 2025-12-30 | 0.933 | 0.862 | 6 | 7.543 | -3.896 | -0.589 | 3.306 | 0.897 |
| STR | JKP kor ret_1_0 | 123 | 2025-07-01 | 2025-12-30 | 0.528 | 0.912 | 6 | 16.669 | -25.156 | 3.275 | 28.431 | 0.776 |
| HML_DEVIL | JKP kor be_me | 123 | 2025-07-01 | 2025-12-30 | 0.910 | 0.896 | 6 | 8.442 | -11.228 | -20.151 | -8.923 | 0.904 |
| BAB | JKP kor betabab_1260d | 123 | 2025-07-01 | 2025-12-30 | 0.786 | 0.909 | 6 | 14.738 | 26.575 | -17.905 | -44.480 | 0.523 |

## vwc, monthly-only benchmarks

Our daily returns compounded to whole months. TE and mean difference annualized as monthly x 12 and std x sqrt 12.

| factor | benchmark | months | first | last | monthly corr | TE % ann | mean diff % ann | ours % ann | theirs % ann | vol ratio |
|---|---|---|---|---|---|---|---|---|---|---|
| Mkt-RF | KF Emerging_5_Factors Mkt-RF | 11 | 2025-07 | 2026-05 | 0.868 | 23.732 | 14.688 | 49.782 | 35.095 | 1.786 |
| SMB | KF Emerging_5_Factors SMB | 11 | 2025-07 | 2026-05 | 0.842 | 19.472 | -19.147 | -43.245 | -24.098 | 2.649 |
| HML | KF Emerging_5_Factors HML | 11 | 2025-07 | 2026-05 | 0.313 | 19.404 | 14.615 | 12.891 | -1.724 | 2.879 |
| RMW | KF Emerging_5_Factors RMW | 11 | 2025-07 | 2026-05 | 0.762 | 12.474 | 12.332 | 28.347 | 16.015 | 2.847 |
| CMA | KF Emerging_5_Factors CMA | 11 | 2025-07 | 2026-05 | 0.300 | 9.556 | -12.674 | -25.121 | -12.447 | 1.416 |
| UMD | KF Emerging_MOM_Factor WML | 11 | 2025-07 | 2026-05 | 0.933 | 10.433 | 2.462 | 45.095 | 42.633 | 1.399 |

