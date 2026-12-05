"""factors-mcp: the published factor returns as MCP tools over stdio (pip extra "mcp")."""

import contextlib
from typing import Literal

import pandas as pd
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from factors import betas

Market = Literal["US", "JP", "HK", "SG", "KR", "TW"]
ROWS = 500

server = MCPServer("factors", instructions=(
    "Daily Fama-French style factor returns for the US, Japan, Hong Kong, Singapore, South Korea and Taiwan, "
    "built nightly from free data, in percent, from July 2025. On a sample this short betas are reliable; "
    "factor premia and alphas are not."))


@contextlib.contextmanager
def told():
    """A bad argument, or the release out of reach, reaches the agent as its message; the server
    would otherwise mask it."""
    try:
        yield
    except ToolError:
        raise
    except Exception as e:  # a bad date, ticker or download: the agent needs the reason to retry
        raise ToolError(str(e)) from e


@server.tool(structured_output=False)  # CSV text, sent once
def factor_returns(market: Market, weighting: Literal["vw", "vwc"] = "vw", currency: str = "USD", start: str | None = None,
                   end: str | None = None, frequency: Literal["daily", "monthly"] = "daily") -> str:
    """A market's factor returns, in percent per period (simple returns, not log), from July 2025
    to the last night's build. Columns: Mkt-RF, SMB, HML, RMW, CMA, UMD, STR, HML_DEVIL, BAB
    (Taiwan adds TW_REVMOM), and RF, the risk-free rate. Factors other than RF are long-short or
    excess returns. currency is USD (over the US T-bill) or the market's own (JPY, HKD, SGD, KRW,
    TWD, over a local overnight rate). weighting vw is value weights, vwc caps them as in JKP.
    start and end are dates (YYYY-MM-DD) and bound the rows. monthly compounds the daily returns;
    the latest month is month to date. At most 500 rows come back, the latest; narrow start and
    end, or ask monthly, for more. A year and a half of data says little about a factor's premium.
    Returns CSV text, one row per date, after # lines of notes."""
    with told():
        f = betas.load_factors(market, weighting, currency)
        f = f.loc[pd.Timestamp(start) if start else None:pd.Timestamp(end) if end else None]
    notes = [f"{market} {weighting} {currency} {frequency} factor returns, percent per period, simple returns"]
    if frequency == "monthly":
        f = ((f / 100 + 1).resample("ME").prod(min_count=1) - 1) * 100  # a month without a day stays empty
        f.index = f.index.strftime("%Y-%m")
        notes.append("months compound the days between start and end; the latest month is month to date")
    if len(f) > ROWS:
        notes.append(f"{len(f)} rows; returned the latest {ROWS}, narrow start and end for earlier ones")
        f = f.tail(ROWS)
    return "".join(f"# {n}\n" for n in notes) + f.round(4).to_csv(index_label="date", date_format="%Y-%m-%d")


@server.tool()
def factor_betas(market: Market, tickers: list[str] | None = None, returns: dict[str, dict[str, float]] | None = None,
                 factors: list[str] | None = None, weighting: Literal["vw", "vwc"] = "vw", currency: str | None = None,
                 lag: bool = False) -> list[dict]:
    """Factor betas of assets: OLS of each asset's daily return over RF on the market's factors,
    with an intercept. tickers are Yahoo symbols (SPY, EWJ, 7203.T), priced at call time, at
    most 50 assets a call. currency defaults to the tickers' own (USD for SPY, JPY for 7203.T), so
    each meets factors in its own currency; a call mixes no currencies. returns are your own
    series, such as a private portfolio or a fund's NAV, as {asset: {"YYYY-MM-DD": daily simple
    return in percent, 1.0 is 1%}}, in that currency (USD without tickers). factors default to Mkt-RF, SMB, HML, RMW, CMA, UMD; add BAB, STR or HML_DEVIL by
    name. lag=True adds the next session's factor returns and sums the two betas, for an asset that
    trades after the market closes (a US-listed Japan or Taiwan ETF against JP or TW factors).
    Each result: asset, n days, first, last, r2, alpha_ann_pct (percent a year), alpha_t, betas
    {factor: {beta, t}}, and notes. Read the notes: with data from July 2025 only, betas are
    reliable while alpha and premia are not, and a low r2 means the factors miss most of the asset."""
    with told():
        series = {a: pd.Series(list(v.values()), index=pd.to_datetime(list(v), format="%Y-%m-%d"), dtype=float) for a, v in (returns or {}).items()}
        return betas.fit(market, [t.upper() for t in tickers or []], series, factors or betas.FF6, weighting, currency, lag)


@server.tool(structured_output=False)
def factor_quality(market: Market) -> str:
    """How closely a market's factors track the published benchmarks (Ken French, AQR, JKP): the
    night's validation report as Markdown, one row per factor with daily and monthly correlation,
    tracking error and mean difference (annualized, percent), for vw and vwc. HK and SG track
    loosely; check here before leaning on a factor there."""
    with told():
        return betas.fetch(market, f"{market}_validation.md")


def main():
    server.run()
