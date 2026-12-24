<!-- mcp-name: io.github.xang1234/factors -->
# factors 🇺🇸 🇯🇵 🇭🇰 🇸🇬 🇰🇷 🇹🇼

**Fama-French factor returns built from free data, updated every night, about two months before Ken French's own files**

Nine factors for the **US, Japan, Hong Kong, Singapore, South Korea and Taiwan**, in Ken French's daily CSV layout, so anything that reads his files reads these.

**Ask an agent what's inside any fund:** an [MCP server](#whats-inside-a-fund-ask-an-agent) turns these factors into betas for any ETF, stock or portfolio.

<p align="center">
  <img src="https://raw.githubusercontent.com/xang1234/factors/main/docs/hero.gif" width="90%" alt="Dashboard tour: the US factors, switching through Japan, Hong Kong, Singapore, South Korea and Taiwan with the flag buttons, dragging across a chart to zoom every chart to that span, the single-column layout, and the Table tab with summary statistics and monthly returns">
</p>

*The dashboard: six markets → drag to zoom → single column → Table tab with summary statistics and monthly returns*

## Use it

Live dashboard on GitHub Pages, updated after each night's run:
**[xang1234.github.io/factors](https://xang1234.github.io/factors/)**

The dashboard shows each market in USD or in its own currency. Its **Fund X-Ray** tab shows precomputed factor betas for common ETFs. It also fits the betas of a portfolio you load as a CSV, in the browser.

### From Python

```python
# pip install fama-french-factors
import factors

df = factors.load("US")                                  # nightly daily factors, in percent
full = factors.load_extended("US")                       # Ken French history since July 1963 + our nightly tail (JP since July 1990)
res = factors.betas("US", ["SPY", "MTUM", "IWM"])        # FF6 betas, t-stats, R2
attr = factors.attribution("US", ["MTUM"])               # return decomposition by factor
port = factors.portfolio_betas("US", {"SPY": 0.6, "IWM": 0.4})
```

Without the package, read a release file with `urllib` and pandas:

```python
import io, urllib.request
import pandas as pd

url = "https://github.com/xang1234/factors/releases/latest/download/US_factors_vw_daily.csv"
text = urllib.request.urlopen(url).read().decode()
table = text[text.index("\n,") + 1:].split("\n\n")[0]  # the rows between the notes above and below
df = pd.read_csv(io.StringIO(table), index_col=0, na_values=["-99.99", "-999"])  # -99.99 is a missing value, as in Ken French's files
df.index = pd.to_datetime(df.index.astype(str), format="%Y%m%d")  # returns in percent, as Ken French's
```

### Release files

Every night's CSVs are in the releases: [`latest-daily`](https://github.com/xang1234/factors/releases/tag/latest-daily) always holds the newest, and a dated `daily-YYYY-MM-DD` release keeps each day's copy. A file's stable link is `https://github.com/xang1234/factors/releases/latest/download/<file>`:

| file | what |
|---|---|
| `<M>_factors_vw_daily.csv` | value weights, USD, over the US one-month T-bill |
| `<M>_factors_vwc_daily.csv` | value weights capped at the NYSE 80th percentile (as in JKP), USD |
| `<M>_factors_vw_daily_<CCY>.csv`, `..._vwc_...` | the same portfolios in local currency over a local overnight rate (outside the US) |
| `<M>_corrections.csv` | later values for published days; a published row never changes |
| `<M>_validation.md`, `<M>_coverage.md` | the night's benchmark check and data coverage |

`<M>` is `US`, `JP`, `HK`, `SG`, `KR` or `TW`.

## What's inside a fund? Ask an agent

Any ETF, stock or portfolio, broken into factor exposures: market, size, value, profitability, investment, momentum. Ask *"what's driving MTUM?"* and the agent fits it; these are US ETFs on the US factors, daily from July 2025:

| fund | market | size | value | profit. | invest. | momentum | R² |
|---|---|---|---|---|---|---|---|
| SPY (S&P 500) | **0.99** | -0.09 | 0.02 | 0.03 | 0.03 | 0.01 | 0.99 |
| IWM (Russell 2000) | 0.97 | **0.87** | 0.14 | -0.22 | 0.08 | 0.11 | 0.97 |
| IWD (Russell 1000 Value) | 0.84 | 0.11 | **0.19** | 0.03 | **0.37** | -0.01 | 0.88 |
| MTUM (momentum) | 1.15 | -0.39 | 0.23 | **-0.62** | 0.01 | **0.45** | 0.87 |

One line adds it to Claude Code:

```sh
claude mcp add factors -- uvx fama-french-factors
```

<details>
<summary>Claude Desktop, Cursor, Codex CLI and VS Code</summary>

Claude Desktop, in `claude_desktop_config.json`, and Cursor, in `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "factors": { "command": "uvx", "args": ["fama-french-factors"] }
  }
}
```

Codex CLI:

```sh
codex mcp add factors -- uvx fama-french-factors
```

VS Code, in `.vscode/mcp.json`:

```json
{
  "servers": {
    "factors": { "type": "stdio", "command": "uvx", "args": ["fama-french-factors"] }
  }
}
```

</details>

The server reads the release files above, cached for 12 hours, and gives the agent five tools:

| tool | what |
|---|---|
| `factor_returns` | a market's daily or monthly factor returns as CSV, in percent, USD or local currency; `extend=True` for `US` (since July 1963) or `JP` (since July 1990) prepends Ken French's history |
| `factor_betas` | OLS betas, t-stats, R², adj. R² and alpha of Yahoo tickers or of your own daily returns (a portfolio, a fund's NAV), against factors in the tickers' own currency (JPY for `7203.T`); `start` and `end` bound the window; `lag` for a US-listed ETF of an Asian market |
| `factor_attribution` | splits an asset's compounded return (`total_return_pct`) into Carino-linked contributions from `rf`, each factor, and `alpha_and_residual` |
| `portfolio_betas` | betas and attribution of a `{ticker: weight}` portfolio |
| `factor_quality` | the market's validation report: correlation and tracking error against Ken French, AQR and JKP |

Prompts to try:

- *Compare the value loadings of VTV, AVUV and IWD on the US factors. Which one is the most value?*
- *Fit MTUM's betas for the first half of 2026 and for the second half. Did its exposures drift?*
- *How much of ARKK's return since January 2026 came from each factor, and how much is left over?*
- *X-ray a portfolio of 40% SPY, 30% EWJ, 20% IWM and 10% MTUM. Which factors does it load on?*

The data start in July 2025: betas are reliable, premia and alphas are not, and each result says so in its notes.

### From the command line

`pip install fama-french-factors` also installs a `factors` command. Without installing, run it with `uvx --from fama-french-factors factors`.

```sh
factors betas US SPY IWM MTUM                  # betas, t-stats and R² as a table
factors attribution US MTUM --start 2026-01-01 # cumulative return by factor
factors returns US --extend --monthly          # Ken French's history, then ours
```

`--vwc` uses capped weights, `--bab` adds BAB, and `--lag` adds the next session's factors for an asset that trades after the market closes. `--csv portfolio.csv` reads daily returns in percent (`date` plus one column per asset; a lone `return` column takes the file's name). `--json` and `--md` change the output format.

## The factors

| factor | what it buys | formed |
|---|---|---|
| **MKT-RF** | the market over the risk-free rate | daily |
| **SMB** | small minus big | each June |
| **HML** | value minus growth (book-to-market) | each June |
| **RMW** | robust minus weak profitability | each June |
| **CMA** | conservative minus aggressive investment | each June |
| **UMD** | momentum, day -250 to -21 | daily, as Ken French's Mom |
| **STR** | short-term reversal, day -20 to -1 | daily, as Ken French's ST_Rev |
| **HML_DEVIL** | value on current market equity (Asness and Frazzini) | each month end |
| **BAB** | betting against beta (Frazzini and Pedersen) | each month end |

Taiwan adds **TW_REVMOM**, revenue momentum from monthly revenue filings ([notes](docs/NOTES.md#taiwan-revenue-momentum-tw_revmom)).

## How closely it tracks the benchmarks

The tables below are from the 2026-12-01 backfill, with benchmark files downloaded that day. Each night's numbers are in that night's `<M>_validation.md`, linked at the end of this section.

Against Ken French and AQR, July 2025 to September 2026, daily (and monthly) correlations of the USD series with value weights:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| US | 1.000 (0.999) | 0.990 (0.985) | 0.978 (0.983) | 0.971 (0.990) | 0.981 (0.988) | 0.996 (0.996) | 0.992 (0.990) | 0.950 (0.976) | 0.931 (0.968) |
| JP | 0.982 (0.993) | 0.997 (0.997) | 0.947 (0.957) | 0.912 (0.846) | 0.749 (0.263) | 0.995 (0.990) | no benchmark | 0.970 (0.989) | 0.966 (0.988) |
| HK | 0.990 (0.991) | 0.666 (0.733) | 0.749 (0.704) | no benchmark | no benchmark | 0.880 (0.976) | no benchmark | 0.836 (0.864) | 0.916 (0.952) |
| SG | 0.963 (0.992) | 0.623 (0.901) | 0.590 (0.550) | no benchmark | no benchmark | 0.788 (0.808) | no benchmark | 0.587 (0.514) | 0.434 (0.456) |

Tracking error, the annualized volatility of our series minus the benchmark's, in percent. Correlation says the two move together; tracking error says how far apart they drift. At 0.95 correlation it is still about a third of the factor's own volatility, often as large as the premium:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| US | 0.5 | 1.4 | 2.4 | 3.0 | 1.8 | 1.8 | 2.2 | 4.6 | 4.7 |
| JP | 3.8 | 0.7 | 3.5 | 3.9 | 4.5 | 2.7 | no benchmark | 4.0 | 4.2 |
| HK | 2.4 | 8.2 | 9.2 | no benchmark | no benchmark | 6.9 | no benchmark | 8.6 | 5.1 |
| SG | 2.9 | 8.5 | 9.0 | no benchmark | no benchmark | 8.2 | no benchmark | 9.0 | 21.8 |

Korea and Taiwan have no Ken French or AQR file of their own. They are checked against JKP's daily factors, whose files end in December 2025, so the overlap is July to December 2025: 123 trading days in Korea and 126 in Taiwan, 6 whole months. JKP sorts terciles each month with value weights capped at the NYSE 80th percentile, so the table compares our capped series (`vwc`). Daily (and monthly) correlations:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| KR | 0.983 (0.997) | 0.942 (0.968) | 0.855 (0.859) | 0.861 (0.682) | 0.800 (0.950) | 0.933 (0.861) | 0.528 (0.912) | 0.910 (0.896) | 0.786 (0.909) |
| TW | 0.970 (0.984) | 0.936 (0.981) | 0.928 (0.698) | 0.890 (0.885) | 0.911 (0.880) | 0.915 (0.828) | 0.709 (0.917) | 0.968 (0.880) | 0.818 (0.503) |

Tracking error against JKP, annualized, in percent:

| market | MKT-RF | SMB | HML | RMW | CMA | UMD | STR | HML_DEVIL | BAB |
|---|---|---|---|---|---|---|---|---|---|
| KR | 3.8 | 3.7 | 10.8 | 7.7 | 6.7 | 7.5 | 16.7 | 8.4 | 14.7 |
| TW | 3.5 | 2.5 | 6.2 | 5.2 | 5.4 | 5.5 | 10.0 | 4.0 | 13.4 |

Which to rely on:

| market | reliable | use with care |
|---|---|---|
| US | all nine | |
| JP | MKT-RF, SMB, UMD, HML_DEVIL, BAB | HML (Kioxia), RMW and CMA (big-stock portfolios); STR has no benchmark |
| HK | MKT-RF, UMD, BAB | SMB, HML, HML_DEVIL (AQR's H-share construction); H-share counts in the backfill are the 2026-11-30 quote's |
| SG | MKT-RF, SMB monthly | every other factor rests on a handful of big names; BAB has fewer stocks since suspended prices are unknown; Great Eastern's bonus issue (2025-07-14) and STC.SI's consolidation (2025-12-31) stay returns |
| KR | `vwc` MKT-RF, SMB, UMD, HML_DEVIL | the local RF is FRED's monthly call rate without an ECOS key; JKP's check covers July to December 2025 only |
| TW | `vwc` MKT-RF, SMB, HML, CMA, UMD, HML_DEVIL; TW_REVMOM (no benchmark) | |

For the US and Japan, Ken French is the benchmark for MKT-RF to STR and AQR for HML_DEVIL and BAB. Ken French has no Hong Kong or Singapore file, so their rows are against AQR's HKG and SGP columns. Full tables, from the latest night, are in each market's validation report ([US](https://github.com/xang1234/factors/releases/latest/download/US_validation.md), [JP](https://github.com/xang1234/factors/releases/latest/download/JP_validation.md), [HK](https://github.com/xang1234/factors/releases/latest/download/HK_validation.md), [SG](https://github.com/xang1234/factors/releases/latest/download/SG_validation.md), [KR](https://github.com/xang1234/factors/releases/latest/download/KR_validation.md), [TW](https://github.com/xang1234/factors/releases/latest/download/TW_validation.md)). **Why each market falls short where it does is in [docs/NOTES.md](docs/NOTES.md).**

## Point-in-time, and why it matters

- **A published row never changes.** Each night seals the days its data has settled and appends their rows. When a later night computes a different value for a published day (Yahoo revises a price, a share count arrives late, Ken French publishes the RF for a day we filled from the T-bill rate), the row stays and `corrections.csv` logs the new value with the night it was found.
- **Each formation sees only what was known that day:** the listings as they stood, the June statements fetched by June 30, and prices as each night first held them.
- **The backfill is labelled.** Rows through November 2026 are a research backfill built on 2026-12-01, each day as its own night would have seen it; each file's header gives the date and the last backfill row. Nights from then on are live.

**Currencies.** `output/<market>/<market>_factors_<vw|vwc>_daily.csv` is in USD over the US one-month T-bill, like Ken French's international files. The USD RF is Ken French's daily RF. Past his last published date it is FRED's `DTB4WK`, the 4-week T-bill rate, so USD Mkt-RF and BAB stay current between Ken French releases. Markets outside the US also publish `_<currency>.csv` in their own currency over a local overnight rate (Japan: the Bank of Japan's uncollateralized call rate; Hong Kong: the HKMA's overnight HIBOR; Singapore: MAS's SORA; Korea: the Bank of Korea's call rate, or FRED's monthly OECD call money rate unless `ECOS_API_KEY` holds a free ECOS key; Taiwan: the central bank's interbank overnight call-loan rate; all accrued on actual days over 365). Both come from the same portfolios. `HKSG` is Hong Kong and Singapore pooled in USD, a check against Ken French's regional file rather than a product, and the nightly job does not publish it.

## Run it yourself

```sh
git clone https://github.com/xang1234/factors.git && cd factors
uv sync
uv run python -m factors fetch-prices US        # or JP, HK, SG, HKSG, KR, TW
uv run python -m factors fetch-shares US        # share counts over 30 days old, and from June 26 the rest of each open June statements vintage
uv run python -m factors build US
uv run python -m factors validate US
uv run pytest
```

The first run fetches about 5,000 US or 3,900 Japanese symbols from Yahoo and takes over an hour; later runs refetch only the last couple of weeks. A nightly job in a private repo runs these steps for each market after its close and publishes the CSVs here. How a run seals, fetches and guards against a short night is in [docs/NOTES.md](docs/NOTES.md#how-a-run-works), and the full method in [PLAN.md](PLAN.md).

## Limits, in short

- **Forward-only.** Yahoo drops delisted stocks (about 8.5% of US and 4.7% of Japanese stocks listed in June 2025 have no prices), so the series starts in July 2025 rather than reaching back decades.
- **Restated statements.** Yahoo's statements carry no filing dates; each June reads those fetched by June 30, and June 2025 reads November 2026's, one reason the backfill is research rather than point-in-time.
- **Small markets are noisy.** Singapore's big portfolios hold 13 to 19 stocks; trust its MKT-RF and monthly SMB, not the rest on their own.

The full list is in [docs/NOTES.md](docs/NOTES.md#limits).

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

## License

The code is [MIT](LICENSE); the data terms above cover the factor files.
