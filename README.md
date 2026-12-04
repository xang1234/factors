# factors

Fama-French style factor returns built from free data. They are published about two months before Ken French's own files, and later per country for Japan, Hong Kong, Singapore, South Korea and Taiwan.

The output is a CSV in Ken French's daily layout, so tools that read his files can read ours. Factors: MKT-RF, SMB, HML, RMW, CMA, UMD, STR, HML_DEVIL and BAB, each with plain value weights (`vw`) and capped value weights (`vwc`).

## Status

US, Japan, Hong Kong, Singapore, South Korea and Taiwan are done, all on the point-in-time engine (see Output). Against Ken French and AQR, July 2025 to September 2026, daily (and monthly) correlations of the USD series with value weights are:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| US | 1.000 (0.999) | 0.990 (0.985) | 0.978 (0.983) | 0.971 (0.990) | 0.981 (0.988) | 0.996 (0.996) | 0.992 (0.990) | 0.950 (0.976) | 0.931 (0.968) |
| JP | 0.982 (0.993) | 0.997 (0.997) | 0.947 (0.957) | 0.912 (0.846) | 0.749 (0.263) | 0.995 (0.990) | no benchmark | 0.970 (0.989) | 0.966 (0.988) |
| HK | 0.990 (0.991) | 0.666 (0.733) | 0.749 (0.704) | no benchmark | no benchmark | 0.880 (0.976) | no benchmark | 0.836 (0.864) | 0.916 (0.952) |
| SG | 0.963 (0.992) | 0.623 (0.901) | 0.590 (0.550) | no benchmark | no benchmark | 0.788 (0.808) | no benchmark | 0.587 (0.514) | 0.434 (0.456) |

Which to rely on:

| market | reliable | use with care |
|---|---|---|
| US | all nine | |
| JP | MKT-RF, SMB, UMD, HML_DEVIL, BAB | HML (Kioxia), RMW and CMA (big-stock portfolios); STR has no benchmark |
| HK | MKT-RF, UMD, BAB | SMB, HML, HML_DEVIL (AQR's H-share construction); H-share counts in the backfill are the 2026-11-30 quote's |
| SG | MKT-RF, SMB monthly | every other factor rests on a handful of big names; BAB has fewer stocks since suspended prices are unknown; Great Eastern's bonus issue (2025-07-14) and STC.SI's consolidation (2025-12-31) stay returns |
| KR | `vwc` MKT-RF, SMB, UMD, HML_DEVIL | the local RF is FRED's monthly call rate without an ECOS key; JKP's check covers July to December 2025 only |
| TW | `vwc` MKT-RF, SMB, HML, CMA, UMD, HML_DEVIL; TW_REVMOM (no benchmark) | |

For the US and Japan, Ken French is the benchmark for MKT-RF to STR and AQR for HML_DEVIL and BAB. Ken French has no Hong Kong or Singapore file, so their rows are against AQR's HKG and SGP columns throughout. Full tables are in each market's `validation.md` ([US](output/US/validation.md), [JP](output/JP/validation.md), [HK](output/HK/validation.md), [SG](output/SG/validation.md)), and data coverage in its `coverage.md`. The method, market rules and roadmap are in [PLAN.md](PLAN.md).

What limits Japan:

- MKT-RF is at the floor set by the benchmarks themselves: KF's and AQR's Japan markets correlate 0.977 daily with each other, likely because each converts yen at a different hour. FX timing is most of the gap: with Yahoo's same-day FX close, which is taken before Tokyo opens, our correlation was 0.84.
- Kioxia (285A.T) explains almost all of HML's gap. Yahoo's book equity for its fiscal year before its December 2024 IPO puts it in big value in June 2025, and it multiplied many times over by September 2026. Without it, HML's mean gap is +0.22% a year instead of +9.30% and its daily correlation 0.982. It stays in; see [output/JP/validation.md](output/JP/validation.md).
- RMW and CMA lose in the big-stock portfolios, not the small ones. Our small portfolios track KF's six at 0.97 to 0.98 daily and 0.98 to 0.99 monthly. The big ones hold 140 to 220 stocks led by ¥10T banks and trading houses, several near a 30/70 cut (Mizuho's June 2025 B/M sits a hair above its cut), and they drift by up to 18 points a year (big low-investment -18.1, big value +14.9). Our guess is a few such companies that Bloomberg's figures put in the next bucket.
- Momentum tracks well (0.995). Hanauer (2014) finds Japan's momentum premium weak, which is a statement about its return, not about how well it can be replicated.

What limits Hong Kong:

- Yahoo's share series for an H share counts its company's A shares (or unlisted domestic shares) too, and for A+H names its history tracks the A/H price premium. For the 483 lines whose quote shows more company shares than listed ones, ME takes the quote's listed count and B/M the company's ME. Against AQR's market this is right: with company ME for size and weights, MKT-RF falls to 0.973; with Yahoo's series as it comes, to 0.970. Yahoo keeps no history of a quote, so each build stores the night's snapshot and each day takes the latest one on or before it, on the prices' split basis. The first snapshot is from 2026-11-30, so the backfill carries it back to 2019: a line whose H count changed in the window (H-share full circulation) has today's count throughout. That is the backfill's known limit; nights from go-live read their own snapshots.
- HKEX's file has copies dated 2025-06-12, 2025-11-12 and 2026-11-30 and nothing between. A stock enters the sorts and the market only from the first copy that lists it, so stocks that listed in 2026, and NetEase and Baidu, which HKEX lists as secondary listings until then, are left out of both until 2026-11-30: 3% to 7% of the ME Yahoo prices in 2026. This costs MKT-RF about 0.004 of correlation against AQR, whose market has them.
- A split Yahoo records days after the break is not known the night the break is sealed. 2723.HK's 10-for-1 took effect on 2026-10-06 and Yahoo dates it 2026-10-16, so the ledger seals that day as the fall its night saw and the night of the 16th restates it. HKEX's copies do not list 2723.HK until 2026-11-30, so it moves no published factor.
- AQR appears to divide company book equity by the H-share ME alone (inferred): built that way, our HML rises to 0.796 and HML_DEVIL to 0.853. We keep company ME, since book equity belongs to every share, and an H-share ME would put CATL's B/M at 21 times its value.
- SMB stays between 0.58 and 0.67 under every H-share treatment we tried. In Japan our SMB matched Ken French at 0.997 but AQR at 0.822, so part of this is AQR's own construction (a guess for Hong Kong, where Ken French has no file).
- HSBC's `CommonStockEquity` on Yahoo is its total shareholders' equity, its AT1 capital included, so its B/M is too high.

What limits Singapore:

- It is small. About 45 big stocks set the breakpoints, so each big portfolio holds 13 to 19 stocks and its top three hold 50% to 82% of its ME. Mkt-RF (0.963 daily, 0.992 monthly) and SMB monthly (0.901) are usable. HML, HML_DEVIL, RMW, CMA, UMD and STR rest on a handful of big names and should not be trusted on their own; BAB (0.434) differs from AQR's by 10.8 points a year. Many Singapore stocks repeat one price for weeks: 320 have runs of ten sessions or more with no trade over the run, whose repeats are unknown, so fewer stocks have the five years of returns BAB's betas need. A run in which shares traded at that price is a thin stock's real price and stays (BAB 0.434 daily either way; with no stale rule at all, 0.547).
- SMB's daily correlation (0.623) is far below its monthly (0.901): many small Singapore stocks trade rarely, so their daily returns arrive late.
- Two share changes Yahoo records as neither split nor dividend stay returns, since the new count arrives a week after the night that seals the day: Great Eastern's 1-for-1 bonus issue halves its price on 2025-07-14, a week before its new count is first reported, and STC.SI's consolidation doubles it on 2025-12-31. Great Eastern costs MKT-RF 0.9 points and STR 1.8 that day; STC.SI moves HML_DEVIL by 3.9 points and UMD by 2.7.
- Lines SGX quotes in another currency are converted to SGD at each day's rate: seven across the listing copies, four of them in today's (Jardine Matheson, Hongkong Land, DFI Retail and TJ DaRenTang, all in USD).

Hong Kong and Singapore pooled in USD, with one set of breakpoints ([output/HKSG/validation.md](output/HKSG/validation.md)), track Ken French's Asia Pacific ex Japan loosely: MKT-RF 0.718 daily (0.831 monthly), SMB 0.408, HML 0.446, UMD 0.483. It is a research build, not published nightly. That region also holds Australia and New Zealand. Its market correlates 0.912 with AQR's Australian market, and Australia with our pooled market explains 0.89 of its daily variance against 0.52 for ours alone.

Korea and Taiwan have no Ken French or AQR file of their own. They are checked against JKP's daily factors, whose files end in December 2025, so the overlap is July to December 2025: 123 trading days in Korea and 126 in Taiwan, 6 whole months. JKP sorts terciles each month with value weights capped at the NYSE 80th percentile, so the table compares our capped series (`vwc`). Daily (and monthly) correlations:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| KR | 0.983 (0.997) | 0.942 (0.968) | 0.855 (0.859) | 0.861 (0.682) | 0.800 (0.950) | 0.933 (0.861) | 0.528 (0.912) | 0.910 (0.896) | 0.786 (0.909) |
| TW | 0.970 (0.984) | 0.936 (0.981) | 0.928 (0.698) | 0.890 (0.885) | 0.911 (0.880) | 0.915 (0.828) | 0.709 (0.917) | 0.968 (0.880) | 0.818 (0.503) |

JKP's benchmark per factor is mkt, market_equity, be_me, ope_be, at_gr1, ret_12_1, ret_1_0, be_me and betabab_1260d. Ken French's Emerging Markets files, monthly only and pooling 24 countries, are a looser check in [output/KR/validation.md](output/KR/validation.md) and [output/TW/validation.md](output/TW/validation.md).

What limits Korea and Taiwan:

- STR: JKP forms it monthly on the past month's return, and ours re-forms daily on the past 20 days, as Ken French's ST_Rev does. Formed monthly from the same data, ours tracks JKP's at 0.930 in Korea and 0.932 in Taiwan. Momentum moves the same way, to 0.952 and 0.930.
- BAB: JKP's betabab_1260d is a tercile spread on the same beta, not a beta-neutral levered one, so its volatility is about 1.5 to 2 times ours.
- HML: JKP's be_me divides by the latest month-end ME, as HML_DEVIL does, which is why HML_DEVIL tracks it better than June-formed HML.
- Concentration: two firms held over half of Korea's ME in June 2026 and one over a third of Taiwan's, so the top 90% of ME is 121 Korean and 200 Taiwanese firms, against 387 and 334 a year before. Uncapped (`vw`) factors are mostly a bet on those few names, and vw MKT-RF tracks JKP's capped market at only 0.927 and 0.890.
- Yahoo keeps repeating the last price of a suspended stock, and some Korean series stop updating altogether: 000300.KS has had one price since its first bar on 2026-07-20, which with its count would make it Korea's largest company many times over. A price unchanged for ten sessions is no price: its repeats are unknown, and the next trade carries the move. The rule is known on the tenth session, so the nine repeats before it are sealed as their nights saw them and restated that night. It takes 000300.KS out of the market entirely, and catches 616 Korean symbols since 2019, most of them suspensions. 025560.KS's count after its 1-for-16 reverse split of June 2025 reverts to the old basis for weeks in the autumn, so its ME is many times too high in October 2025, which makes it a big firm in the momentum sorts.
- Taiwan: Yahoo reported 6919.TW's count after its 10-for-1 split of 2025-07-14 34 days early, on 06-10. A count that already shows the new basis within 45 days before a split stands for the old one until the ex-date, so its ME is right throughout; each day's own night did not know the split, and the split's night restates them.
- Taiwan's MKT-RF is limited by the hour each side converts the dollar. With Yahoo's same-day FX close instead of the next day's, it would be 0.847, so the convention is right, and the days left over (2025-11-14 and 11-17) are FX moves that the two sides book on different days.

Taiwan also publishes TW_REVMOM, revenue momentum, which has no benchmark. Taiwanese companies file monthly revenue by the 10th, so it forms on the first trading day on or after the 11th, from what was published before that day. The signal is the month before's revenue over the prior-year figure the same report gives, less one, so a company that recast its comparatives is compared on one basis. A prior-year month under TWD 1 million is too small a base and is left out (34 of 1,990 companies in September 2026). Size uses the latest June's top-90% cut. From July 2025 to 2026-11-25, 343 days:

| weighting | % a year | volatility % a year | t | corr. with UMD, daily (monthly) | corr. with HML, daily (monthly) |
|---|---|---|---|---|---|
| vw | 21.4 | 15.8 | 1.58 | 0.713 (0.774) | -0.681 (-0.808) |
| vwc | 28.8 | 16.9 | 1.99 | 0.881 (0.928) | -0.797 (-0.801) |

In this sample the firms whose revenue grew are the ones whose prices rose, the AI hardware makers, so it is mostly momentum and growth. Each portfolio replaces 37% to 49% of its weight a month. Small stocks crowd into the low bucket, 767 a month against 303 in the high one, because the breakpoints come from big stocks, whose median growth was 0.37 in September 2026 against 0.13 for small ones. MOPS rebuilds its history from today's companies, and every revenue figure before the first daily download is dated by the 10th-of-the-month deadline, so real filing dates need the nightly job to fetch the latest month each day.

## Output

`output/<market>/<market>_factors_<vw|vwc>_daily.csv` is in USD over the US one-month T-bill, like Ken French's international files. Markets outside the US also publish `_<currency>.csv` in their own currency over a local overnight rate (Japan: the Bank of Japan's uncollateralized call rate; Hong Kong: the HKMA's overnight HIBOR; Singapore: MAS's SORA; Korea: the Bank of Korea's call rate, or FRED's monthly OECD call money rate unless `ECOS_API_KEY` holds a free ECOS key; Taiwan: the central bank's interbank overnight call-loan rate; all accrued on actual days over 365). Both come from the same portfolios. `HKSG` is Hong Kong and Singapore pooled in USD, a check against Ken French's regional file rather than a product, and the nightly job does not publish it.

A published row never changes. Rows through November 2026 are a research backfill, built in one pass on 2026-12-01 from the Yahoo cache as it stood then, each day as its own night would have sealed and published it; each file's header gives the date and the last backfill row. What later nights learned about those days (a split Yahoo recorded late, a price found stale) is in `corrections.csv` from the start, dated the backfill's night; the changes are small (median 0.0002 points in the US and Japan, 0.0007 in Korea). Later rows are appended night by night, each from data fetched by the night after its date and once the FX bar that dates its end exists. When a later night computes a different value for a published day (Yahoo revises a price, a share count arrives dated weeks back, Ken French publishes the RF we carried forward), the row stays and `output/<market>/corrections.csv` logs the new value with the night it was found. A symbol or a bar missing on a night changes nothing. How this works is in PLAN.md, Storage.

## Run

```sh
uv sync
uv run python -m factors fetch-prices US        # or JP, HK, SG, HKSG, KR, TW
uv run python -m factors fetch-shares US        # share counts over 30 days old, and from June 26 the rest of each open June statements vintage
uv run python -m factors build US
uv run python -m factors validate US
uv run pytest
```

The first run fetches about 5,000 US or 3,900 Japanese symbols from Yahoo and takes over an hour, because Yahoo throttles to about 3 requests a second. After that, `fetch-prices` refetches each cached symbol's last ten trading days or so and takes Yahoo's newest bars, and refetches in full a symbol whose bars no longer line up or that stopped trading over a month ago. No answer deletes a bar the cache holds, and a file Yahoo answers with a history nothing ties goes aside, never overwritten: under `data/cache/prices/replaced/` when another security took the ticker, under `prices/untied/` when only a split could not be tied. Each bar records the night the cache first held it, and `data/cache/seen/<market>.parquet` keeps those nights for the store, merged, so a lost price file is refetched with them. A fetch fails, after caching what it got, every night more than 1% of the listed symbols that had the market's last session lack tonight's, the newest date most of Yahoo's answers reach; a listed symbol that lacks it three nights running (a purge the listing has not caught up with, a suspension) is stopped, logged in `data/cache/seen/<market>-behind.json` and asked weekly. Only the market's own currencies judge a night; the FX pairs its statements need are fetched too, and a build never fetches one. From June 26 each night's `fetch-shares` asks for the rest of each open June's statements, into its folder, for at most two hours, until Yahoo has answered for every symbol listed on its June 30 (never before that copy exists) or, from July 15, for 95% of them; a June formation never reads another year's.

In Hong Kong and Singapore, `build` also keeps the night's Yahoo quote snapshot (`data/cache/quotes/<date>.parquet`), and in Taiwan it fetches the night's revenue from the TWSE and TPEx open APIs (`data/cache/twrev/`). Neither can be fetched again later, nor can the dated listing and screener copies or a statements vintage, so the nightly job keeps them all in the store. Korea's local RF is the Bank of Korea's daily call rate when `ECOS_API_KEY` holds a free ECOS key, and FRED's monthly average otherwise. Each local rate is carried over a day without one, and past its last date, and accrued over the days held.

`build` is one night. It seals into the private ledger (`data/store/<market>/`) every day up to the one before the cache's latest, freezes the formations those days make due, and appends the factor rows they complete. On an empty store it builds the research backfill, rebuilding each stock with a split or a stale price as of the night before each such event: about 8 minutes for the US, 5 for Japan, Korea and Taiwan, 10 for Singapore and 19 for Hong Kong (thousands of suspensions). A later night only seals its own day. To rebuild the backfill before go-live, delete `data/store/<market>`, the market's factor CSVs and `corrections.csv`, then build.

The US build writes the daily vwc cap, `data/vwc_cap_usd.csv`, that every other market reads. It only gains rows, each with the night the US computed it. It is committed, so another market can build without the US cache, but build the US first to extend it: another market's `vwc` rows run only through the cap's last day, so a Japanese session on a US holiday waits a night there; its `vw` rows do not wait.

## Limits

- Yahoo drops delisted stocks, so about 8.5% of US and 4.7% of Japanese stocks listed in June 2025 have no prices. The series is forward-only for this reason.
- Yahoo's statements are restated figures with no filing dates. Each June reads the statements fetched for it by June 30; June 2025, before the first fetch, reads those fetched in November 2026, which is one reason the backfill is research rather than point-in-time.
- Each formation sees the listings as they stood that day. NASDAQ Trader's NYSE and AMEX file has no archived copy between June 2024 and October 2025, so June 2025 uses NYSE labels a year old: a year of new NYSE listings is missing (1,107 NYSE stocks with ME against KF's 1,136), and stocks that left NYSE American in that time count as listed until October 2025 (ENSV and SCPX, whose OTC prints cost US BAB about 0.01 of daily correlation).
- A stock whose share count jumps with no price move to explain it between its fiscal year end and the formation date (a recycled ticker such as BNY, a switch between a share class and all units) is left out of the June sorts and HML_DEVIL, since Yahoo's statements are whoever holds the ticker now. A jump after the formation date is not known on it and does not count. The private store's coverage report names them: 37 US stocks in June 2025 and 77 in June 2026, 2 and 5 in Japan.
- Yahoo gives every share class of a US company the company's total count, so a firm with several classes (GOOG/GOOGL, FOX/FOXA, HEI/HEI-A) is counted once, under its first class alphabetically that is listed that day. Classes are one firm when they are listed on June 30, Yahoo serves them identical statements, and their listed names share a first word. Identical statements under two companies' tickers are Yahoo's mix-up: the ticker listed under the same name when the statements were fetched keeps them (Southern Co, whose statements Yahoo also serves under Sonnet's SONN), and the others are left out of the statement sorts.
- Yahoo moves a renamed stock's whole history to its new ticker and keeps next to none under the old. A ticker one listing copy drops and the next adds, under the same statements, is one issuer, keyed by its first ticker (PLAN.md, Storage): 24 in the US at first (FGNX to FGC, ISSC to IA, ACHV to QUIT, PSKY to SKYD, BKH to HZN, MSGS to MSGK) and 2 in Japan (Kyushu Electric's 9508.T to its holding company's 642A.T, 9223.T to 640A.T), which were otherwise out of the market and the sorts on their old codes' days.
- A rise under 10x that is really an unrecorded reverse split stays a return: the share count that would tell it from a rally arrives weeks later. A split Yahoo records within 30 days of the break it explains rebases it from the night it is recorded (2723.HK); one recorded months later (NFE, and twelve more stocks on 2026-01-02) never does, so a rise of over 10x is unknown that day and a fall of over 90% stays a return.
- A spin-off Yahoo books as a split (CTVA on 2026-10-01, DD) inflates ME by the ratio until the next share report enters the 21-day median, about two weeks.
- Yahoo has no exact match for Compustat's operating income, so RMW uses normalized EBITDA.
- Yahoo's Japanese share counts leave out treasury stock, so our Prime ME is 0.97 of JPX's published market cap, which counts every listed share.
- HKEX's file has Wayback copies dated 2025-06-12 and 2025-11-12 and SGX's 2025-01-30 and 2025-12-05, so a stock listed between the last copy and a day counts, in the sorts and the market alike, only from the next copy.
- An H share's count comes from Yahoo's quote, which has no history: each build keeps the night's snapshot and each day uses the latest one on or before it. The first is from 2026-11-30, so the backfill uses it for every earlier day.
- Yahoo's Korean share count is the company's market value over its common share's price, so a company with listed preferred shares carries them too. 61 companies, 34% of Korea's ME, have a count more than 2% above Yahoo's own quoted common count, and each of the 15 largest has listed preferred shares. That is the whole company's ME, which suits size and B/M, since Yahoo's book equity covers the preferred as well. But it overweights them in `vw`; most sit above the `vwc` cap. Like Japan's, Yahoo's Korean counts leave out treasury stock, which KRX's listed count includes.
- KIND and the TWSE and TPEx lists hold only listed companies, with their listing dates, so a formation takes the stocks listed by its date and stocks delisted before the first download are missing. Yahoo carries a Taiwanese stock's emerging-board trades and a Korean stock's KONEX trades from before its listing. They feed its momentum and beta, but the market and the sorts take a stock only from its listing date. A stock that moved from TPEx to TWSE is left out of the sorts before its move.
- Yahoo lacks a few days of a board (Korea 2025-09-19, Taiwan 2025-08-01). A board's day with under half its usual bars is dropped, and the next day's return spans both.

## Further reading and related projects

### Papers

- Fama and French (1993), [Common risk factors in the returns on stocks and bonds](https://doi.org/10.1016/0304-405X(93)90023-5). SMB and HML.
- Fama and French (2015), [A five-factor asset pricing model](https://doi.org/10.1016/j.jfineco.2014.10.010). RMW and CMA.
- Fama and French (2017), [International tests of a five-factor asset pricing model](https://doi.org/10.1016/j.jfineco.2016.11.004). The international size and breakpoint rules.
- Carhart (1997), [On persistence in mutual fund performance](https://doi.org/10.1111/j.1540-6261.1997.tb03808.x). Momentum.
- Asness and Frazzini (2013), [The devil in HML's details](https://doi.org/10.3905/jpm.2013.39.4.049). HML_DEVIL.
- Frazzini and Pedersen (2014), [Betting against beta](https://doi.org/10.1016/j.jfineco.2013.10.005). BAB.
- Jensen, Kelly and Pedersen (2023), [Is there a replication crisis in finance?](https://doi.org/10.1111/jofi.13249) Global factors across 93 countries, and the capped value weights.
- Chen, Chen, Hsin and Lee (2014), [Does revenue momentum drive or ride earnings or price momentum?](https://doi.org/10.1016/j.jbankfin.2013.09.021) The basis for a Taiwan revenue momentum factor.
- Akey, Robertson and Simutin, [Noisy factors](https://doi.org/10.2139/ssrn.3930228). Ken French's factors change retroactively.
- Hanauer (2014), [Is Japan different? Evidence on momentum and market dynamics](https://doi.org/10.1111/irfi.12024).
- Landis and Skouras (2021), [Guidelines for asset pricing research using international equity data](https://doi.org/10.1016/j.jbankfin.2021.106128).
- Liu, Stambaugh and Yuan (2019), [Size and value in China](https://doi.org/10.1016/j.jfineco.2019.03.008).

### Datasets

- [Ken French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html). US and regional factors, daily and monthly.
- [AQR datasets](https://www.aqr.com/Insights/Datasets). BAB, HML Devil and quality factors, daily, for 24 developed countries.
- [JKP Global Factor Data](https://jkpfactors.com). 153 factors in 93 countries, daily and monthly, CC BY-NC 4.0.
- [global-q](https://global-q.org/factors.html). Hou, Xue and Zhang q-factors, US.
- [Open Source Asset Pricing](https://www.openassetpricing.com). Chen and Zimmermann's US signals and portfolios.

### Code

- [bkelly-lab/jkp-data](https://github.com/bkelly-lab/jkp-data). The JKP pipeline in Python, MIT, needs WRDS.
- [OpenSourceAP/CrossSection](https://github.com/OpenSourceAP/CrossSection). Code for 200+ US signals, needs WRDS.
- [tidy-finance/factor-library](https://github.com/tidy-finance/factor-library). Millions of US sort variants.
- [x512/getfactormodels](https://github.com/x512/getfactormodels). Downloads published factor files from several sources, AGPL.

### Tutorials

- Tidy Finance, [Replicating Fama-French factors](https://www.tidy-finance.org/chapters/replicating-fama-and-french-factors.html), in R and Python.

## Data terms

This repo publishes aggregate factor returns only. It does not re-host per-stock Yahoo data, JKP data or AQR data.
