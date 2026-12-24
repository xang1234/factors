"""Daily Fama-French factor returns for the US, Japan, Hong Kong, Singapore, Korea and Taiwan, and
the factor betas of any fund on them.

    import factors
    factors.load("JP", freq="M")                       # Japan's factors, monthly, in USD
    factors.load_extended("US")                        # Ken French's from 1963, then ours
    factors.betas("JP", ["EWJ", "DXJ"], lag=True)      # US-listed Japan ETFs on Japan's factors
    factors.attribution("US", "SPY")                   # where SPY's return came from
    factors.portfolio_betas("US", {"SPY": 0.6, "IWM": 0.4})

Every return is a simple return in percent (1.0 is 1%). factors.betas is the function; the module
behind it is imported by name (from factors.betas import fit)."""

from factors import betas as _b
from factors.betas import load, load_extended

__all__ = ["load", "load_extended", "betas", "attribution", "portfolio_betas", "quality"]


def betas(market: str, tickers=(), returns=None, factors: list[str] | None = None, weighting: str = "vw",
          currency: str | None = None, lag: bool = False, start: str | None = None, end: str | None = None) -> list[dict]:
    """Factor betas of each asset: OLS of its daily return over RF on market's factors, with an
    intercept. tickers are Yahoo symbols (SPY, 7203.T; one may be a string), priced at call time;
    returns are your own daily returns in percent: a named Series, a DataFrame with a column per
    asset, or {asset: Series}. currency defaults to the tickers' own (USD, or JPY for 7203.T);
    factors to Mkt-RF, SMB, HML, RMW, CMA, UMD (add BAB, STR or HML_DEVIL by name). lag adds the
    next session's factors, for an asset that trades after the market closes (a US-listed Japan
    ETF). start and end (YYYY-MM-DD) bound the days. Each result: asset, n, first, last, r2,
    adj_r2, alpha_ann_pct, alpha_t, betas {factor: {beta, t}} and notes, or {asset, error}."""
    return _b.fit(market, tickers, returns, factors or _b.FF6, weighting, currency, lag, start, end)


def attribution(market: str, tickers=(), returns=None, factors: list[str] | None = None, weighting: str = "vw",
                currency: str | None = None, lag: bool = False, start: str | None = None, end: str | None = None) -> list[dict]:
    """betas, each result adding where the asset's return came from: total_return_pct, compounded
    over its days, and contributions_pct, the percentage points from rf, each factor and
    alpha_and_residual, which sum to it (Carino-linked; see method)."""
    return _b.fit_attribution(market, tickers, returns, factors or _b.FF6, weighting, currency, lag, start, end)


def portfolio_betas(market: str, weights: dict[str, float], factors: list[str] | None = None, weighting: str = "vw",
                    currency: str | None = None, lag: bool = False, start: str | None = None, end: str | None = None,
                    rebalance: str = "daily") -> dict:
    """attribution of a portfolio of Yahoo tickers at weights ({ticker: weight}, scaled to sum to 1;
    weight_sum says what they summed to), rebalanced to them daily, or with rebalance "none"
    bought at the first day and held."""
    return _b.fit_portfolio(market, weights, factors or _b.FF6, weighting, currency, lag, start, end, rebalance)


def quality(market: str) -> str:
    """How closely market's factors track the published benchmarks (Ken French, AQR, JKP): the
    night's validation report, Markdown."""
    market = market.upper()
    if market not in _b.CURRENCY:
        raise ValueError(f"market is one of {', '.join(_b.CURRENCY)}, got {market}")
    return _b.fetch(market, f"{market}_validation.md")
