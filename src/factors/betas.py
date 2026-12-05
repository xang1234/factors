"""Factor betas of any asset on the published factor returns. load_factors reads a market's
release CSV, prices turns Yahoo's adjusted closes into daily returns, regress fits one asset, and
fit runs the three for the CLI (python -m factors betas) and the MCP server (factors.mcp).

Every return is a simple return in percent per day, as in the CSVs."""

import io
import os
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

RELEASE = "https://github.com/xang1234/factors/releases/latest/download/"
CURRENCY = {"US": "USD", "JP": "JPY", "HK": "HKD", "SG": "SGD", "KR": "KRW", "TW": "TWD"}  # the release's markets, local currency
FF6 = ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD"]
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "factors"


def fetch(market: str, name: str) -> str:
    """A release file's text, from the latest release, kept 12 hours under CACHE; with
    FACTORS_OUTPUT set (a checkout's output/), from <FACTORS_OUTPUT>/<market>/ instead."""
    if local := os.environ.get("FACTORS_OUTPUT"):
        p = Path(local, market, name)
        return (p if p.exists() else p.with_name(name.removeprefix(f"{market}_"))).read_text()  # output/<M>/validation.md
    p = CACHE / name
    if not p.exists() or time.time() - p.stat().st_mtime > 12 * 3600:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{name}.{os.getpid()}")
        with urllib.request.urlopen(RELEASE + name, timeout=60) as r:
            tmp.write_bytes(r.read())
        tmp.replace(p)
    return p.read_text()


def load_factors(market: str, weighting: str = "vw", currency: str | None = None) -> pd.DataFrame:
    """Daily factor returns and RF in percent, on a DatetimeIndex: USD over the US T-bill, or with
    currency the market's own, over its local overnight rate."""
    market, currency = market.upper(), (currency or "USD").upper()
    if market not in CURRENCY or weighting not in ("vw", "vwc") or currency not in ("USD", CURRENCY[market]):
        raise ValueError(f"market is one of {', '.join(CURRENCY)}; weighting vw or vwc; currency USD or the market's own, got {market} {weighting} {currency}")
    text = fetch(market, f"{market}_factors_{weighting}_daily{'' if currency == 'USD' else '_' + currency}.csv")
    f = pd.read_csv(io.StringIO(text[text.index("\n,") + 1:].split("\n\n")[0]), index_col=0)  # the rows between the notes above and below
    f.index = pd.to_datetime(f.index.astype(str), format="%Y%m%d")
    return f


def prices(tickers: list[str], start) -> dict[str, pd.Series]:
    """Each ticker's daily returns in percent from Yahoo's adjusted closes; empty if Yahoo has none."""
    if not tickers:
        return {}
    close = yf.download(tickers, start=start, auto_adjust=True, progress=False)["Close"]
    # each on its own trading days, so another ticker's holiday costs it no day
    return {t: close[t].dropna().pct_change().mul(100).dropna() if t in close else pd.Series(dtype=float) for t in tickers}


def regress(returns: pd.Series, factors: pd.DataFrame, cols: list[str], lag: bool = False) -> dict:
    """OLS of returns over RF on factors[cols], with an intercept. lag adds each factor's next
    session: an asset priced after the market closes (a US-listed Japan ETF) moves on news that
    the market's factors show a session later. Each beta is then the sum of the two."""
    X = factors[cols]
    if lag:
        X = X.join(X.shift(-1).add_suffix(" next"))
    d = pd.concat([returns.rename("asset"), factors["RF"], X], axis=1, join="inner").dropna()
    n, k, m = len(d), X.shape[1] + 1, len(cols)
    if n <= k + 2:
        raise ValueError(f"{returns.name}: {n} days in common with the factors, too few to fit")
    y, A = (d["asset"] - d["RF"]).to_numpy(), np.column_stack([np.ones(n), d[X.columns]])
    b, *_ = np.linalg.lstsq(A, y, rcond=None)
    e = y - A @ b
    cov = np.linalg.pinv(A.T @ A) * (e @ e) / (n - k)
    W = np.eye(k)[1:1 + m] + (np.eye(k)[1 + m:] if lag else 0)  # picks each beta, plus its next session's
    beta, se = W @ b, np.sqrt(np.diag(W @ cov @ W.T))
    r2, alpha_t = 1 - e @ e / ((y - y.mean()) @ (y - y.mean())), b[0] / np.sqrt(cov[0, 0])
    notes = [note for note, hit in [(f"R2 {r2:.2f} below 0.7: the factors explain little of this asset; alpha not meaningful", r2 < 0.7),
                                    (f"only {n} days: too few for stable betas", n < 60),
                                    ("alpha not significant (|t| below 2)", abs(alpha_t) < 2)] if hit]
    return {"asset": returns.name, "n": n, "first": f"{d.index[0]:%Y-%m-%d}", "last": f"{d.index[-1]:%Y-%m-%d}",
            "r2": round(float(r2), 3), "alpha_ann_pct": round(float(b[0] * 252), 2), "alpha_t": round(float(alpha_t), 2),
            "betas": {c: {"beta": round(float(x), 3), "t": round(float(x / s), 2)} for c, x, s in zip(cols, beta, se)},
            "notes": notes}


def fit(market: str, tickers=(), returns: dict[str, pd.Series] | None = None, cols: list[str] = FF6,
        weighting: str = "vw", currency: str | None = None, lag: bool = False) -> list[dict]:
    """regress each ticker (Yahoo, at call time) and each of returns on the market's factors; an
    asset that cannot be fitted gets {asset, error}."""
    f = load_factors(market, weighting, currency)
    if unknown := set(cols) - set(f.columns.drop("RF")):
        raise ValueError(f"unknown factors {sorted(unknown)}; {market} has {', '.join(f.columns.drop('RF'))}")
    out = []
    for name, r in {**prices(list(tickers), f.index[0] - pd.Timedelta(days=10)), **(returns or {})}.items():
        try:
            res = regress(r.rename(name), f, cols, lag)
        except ValueError as e:
            out.append({"asset": name, "error": str(e)})
            continue
        if market.upper() in ("HK", "SG"):
            res["notes"].append(f"{market.upper()} is a use-with-care market: its factors track the benchmarks loosely, see factor_quality ({market.upper()}_validation.md)")
        out.append(res)
    return out
