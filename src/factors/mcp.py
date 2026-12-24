"""factors-mcp: the published factor returns, and the betas, return attribution and portfolio betas
of any fund on them, as MCP tools over stdio (uvx fama-french-factors)."""

import contextlib
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from factors.betas import FF6, fetch, fit, fit_attribution, fit_portfolio, load, load_extended

Market = Literal["US", "JP", "HK", "SG", "KR", "TW"]
ROWS = 500

server = MCPServer("factors", instructions=(
    "Daily Fama-French style factor returns for the US, Japan, Hong Kong, Singapore, South Korea and Taiwan, "
    "built nightly from free data, in percent, from July 2025; for the US and Japan, factor_returns(extend=True) "
    "puts Ken French's official history before them. On a sample this short betas are reliable; "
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
                   end: str | None = None, frequency: Literal["daily", "monthly"] = "daily", extend: bool = False) -> str:
    """A market's factor returns, in percent per period (simple returns, not log), from July 2025
    to the last night's build. Columns: Mkt-RF, SMB, HML, RMW, CMA, UMD, STR, HML_DEVIL, BAB
    (Taiwan adds TW_REVMOM), and RF, the risk-free rate. Factors other than RF are long-short or
    excess returns. currency is USD (over the US T-bill) or the market's own (JPY, HKD, SGD, KRW,
    TWD, over a local overnight rate). weighting vw is value weights, vwc caps them as in JKP.
    extend=True (US or JP, vw, USD) puts Ken French's official daily factors before ours: the US
    from July 1963, Japan from July 1990, with a source column (kf or factors); KF has no
    HML_DEVIL or BAB (nor STR for Japan), so those are empty on its rows. start and end are dates
    (YYYY-MM-DD) and bound the rows. monthly compounds the daily returns; the latest month is
    month to date. At most 500 rows come back, the latest; narrow start and end, or ask monthly,
    for more. A year and a half of data says little about a factor's premium.
    Returns CSV text, one row per date, after # lines of notes."""
    with told():
        if extend and currency.upper() != "USD":
            raise ValueError("extend splices Ken French's factors, which are in USD; ask currency USD")
        f = load_extended(market, weighting, frequency, start, end) if extend else load(market, weighting, currency, frequency, start, end)
    notes = [f"{market} {weighting} {currency} {frequency} factor returns, percent per period, simple returns"]
    if extend:
        notes.append("source kf is Ken French's official factors, factors this project's; kf+factors is a month of both")
    if frequency == "monthly":
        f.index = f.index.strftime("%Y-%m")
        notes.append("months compound the days between start and end; the latest month is month to date")
    if len(f) > ROWS:
        notes.append(f"{len(f)} rows; returned the latest {ROWS}, narrow start and end for earlier ones")
        f = f.tail(ROWS)
    return "".join(f"# {n}\n" for n in notes) + f.round(4).to_csv(index_label="date", date_format="%Y-%m-%d")


@server.tool()
def factor_betas(market: Market, tickers: list[str] | None = None, returns: dict[str, dict[str, float]] | None = None,
                 factors: list[str] | None = None, weighting: Literal["vw", "vwc"] = "vw", currency: str | None = None,
                 lag: bool = False, start: str | None = None, end: str | None = None) -> list[dict]:
    """Factor betas of assets: OLS of each asset's daily return over RF on the market's factors,
    with an intercept. tickers are Yahoo symbols (SPY, EWJ, 7203.T), priced at call time, at
    most 50 assets a call. currency defaults to the tickers' own as Yahoo quotes them (USD for SPY,
    JPY for 7203.T), so each meets factors in its own currency; a call mixes no currencies, and a
    ticker quoted in a currency the market does not offer gets an error saying so. returns are
    your own series, such as a private portfolio or a fund's NAV, as {asset: {"YYYY-MM-DD": daily
    simple return in percent, 1.0 is 1%}}, in that currency (USD without tickers). factors default
    to Mkt-RF, SMB, HML, RMW, CMA, UMD; add BAB, STR or HML_DEVIL by name. lag=True adds the next
    session's factor returns and sums the two betas, for an asset that trades after the market
    closes (a US-listed Japan or Taiwan ETF against JP or TW factors). start and end are dates
    (YYYY-MM-DD) and bound the days fitted. Each result: asset, n days, first, last, r2, adj_r2,
    alpha_ann_pct (percent a year), alpha_t, betas {factor: {beta, t}}, and notes. Read the notes:
    with data from July 2025 only, betas are reliable while alpha and premia are not, and a low r2
    means the factors miss most of the asset."""
    with told():
        return fit(market, tickers, returns, factors or FF6, weighting, currency, lag, start, end)


@server.tool()
def factor_attribution(market: Market, tickers: list[str] | None = None, returns: dict[str, dict[str, float]] | None = None,
                       factors: list[str] | None = None, weighting: Literal["vw", "vwc"] = "vw", currency: str | None = None,
                       lag: bool = False, start: str | None = None, end: str | None = None) -> list[dict]:
    """Where each asset's return came from: factor_betas (same arguments), each result adding
    total_return_pct, the asset's return compounded over its first to last day, and
    contributions_pct, the percentage points of it from rf (the risk-free rate), each factor (its
    beta times the factor's returns) and alpha_and_residual (the rest), which sum to
    total_return_pct. The daily parts are Carino-linked, so the sum is exact under compounding;
    method says so. Read the notes: on a short sample the alpha_and_residual part is mostly noise."""
    with told():
        return fit_attribution(market, tickers, returns, factors or FF6, weighting, currency, lag, start, end)


@server.tool()
def portfolio_betas(market: Market, weights: dict[str, float], factors: list[str] | None = None,
                    weighting: Literal["vw", "vwc"] = "vw", currency: str | None = None, lag: bool = False,
                    start: str | None = None, end: str | None = None, rebalance: Literal["daily", "none"] = "daily") -> dict:
    """Factor betas and return attribution of a portfolio of Yahoo tickers: weights are {ticker:
    weight}, at most 50, scaled to sum to 1 (weight_sum says what they summed to). rebalance daily
    holds the weights every day; none buys them on the first day and lets them drift. The
    portfolio runs over the days every ticker has prices, from start through end (YYYY-MM-DD).
    The tickers must share one currency the market offers (currency defaults to theirs). Other
    arguments as factor_betas. Returns factor_attribution's result for the asset "portfolio", plus
    weights, weight_sum, rebalance and currency."""
    with told():
        return fit_portfolio(market, weights, factors or FF6, weighting, currency, lag, start, end, rebalance)


@server.tool(structured_output=False)
def factor_quality(market: Market) -> str:
    """How closely a market's factors track the published benchmarks (Ken French, AQR, JKP): the
    night's validation report as Markdown, one row per factor with daily and monthly correlation,
    tracking error and mean difference (annualized, percent), for vw and vwc. HK and SG track
    loosely; check here before leaning on a factor there."""
    with told():
        return fetch(market, f"{market}_validation.md")


def main():
    server.run()
