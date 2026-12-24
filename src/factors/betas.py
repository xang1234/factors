"""Factor betas of any asset on the published factor returns. load_factors reads a market's
release CSV, load and load_extended (Ken French's history spliced before ours) cut and compound it,
prices turns Yahoo's adjusted closes into daily returns, and regress fits one asset; fit,
fit_attribution and fit_portfolio run them for the library (factors), the CLIs (factors, python -m
factors betas) and the MCP server (factors.mcp).

Every return is a simple return in percent per day, as in the CSVs. yfinance loads only when a
ticker is priced, so reading factors never imports it."""

import io
import os
import tempfile
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

RELEASE = "https://github.com/xang1234/factors/releases/latest/download/"
KF = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{}_CSV.zip"
# Ken French's daily files that load_extended splices before a market's own, the first setting the
# days, each with its columns renamed to ours
KF_FILES = {"US": {"F-F_Research_Data_5_Factors_2x3_daily": {}, "F-F_Momentum_Factor_daily": {"Mom": "UMD"},
                   "F-F_ST_Reversal_Factor_daily": {"ST_Rev": "STR"}},
            "JP": {"Japan_5_Factors_Daily": {}, "Japan_Mom_Factor_Daily": {"WML": "UMD"}}}
CURRENCY = {"US": "USD", "JP": "JPY", "HK": "HKD", "SG": "SGD", "KR": "KRW", "TW": "TWD"}  # the release's markets, local currency
FF6 = ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD"]
# Yahoo exchange suffix -> quote currency, for when Yahoo is out of reach; no suffix is USD
SUFFIX = {".T": "JPY", ".HK": "HKD", ".SI": "SGD", ".KS": "KRW", ".KQ": "KRW", ".TW": "TWD", ".TWO": "TWD",
          ".L": "GBP", ".DE": "EUR", ".PA": "EUR", ".AS": "EUR", ".MI": "EUR", ".MC": "EUR", ".HE": "EUR",
          ".TO": "CAD", ".AX": "AUD", ".SW": "CHF", ".ST": "SEK", ".OL": "NOK", ".CO": "DKK", ".NZ": "NZD",
          ".NS": "INR", ".BO": "INR", ".SS": "CNY", ".SZ": "CNY"}
USD_SI = {"J36.SI", "H78.SI", "D01.SI"}  # SGX boards quoted in USD (Jardine Matheson, Hongkong Land, DFI Retail)
MAX_ASSETS = 50
SHORT = 756  # three years of sessions
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "factors"


def cached(url: str, name: str, valid) -> Path:
    """CACHE/name, downloaded from url when missing or over 12 hours old; a body valid rejects is
    never kept."""
    p = CACHE / name
    if not p.exists() or time.time() - p.stat().st_mtime > 12 * 3600:
        CACHE.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r:
            body = r.read()
        if not valid(body):
            raise OSError(f"{url} did not return the file it names")
        with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as tmp:  # unique per call, so parallel refreshes never share one
            tmp.write(body)
        Path(tmp.name).replace(p)
    return p


def fetch(market: str, name: str) -> str:
    """A release file's text, from the latest release, kept 12 hours under CACHE; with
    FACTORS_OUTPUT set (a checkout's output/), from <FACTORS_OUTPUT>/<market>/ instead."""
    if local := os.environ.get("FACTORS_OUTPUT"):
        p = Path(local, market, name)
        return (p if p.exists() else p.with_name(name.removeprefix(f"{market}_"))).read_text()  # output/<M>/validation.md
    # a factor CSV has its header row, a report its tables
    return cached(RELEASE + name, name, lambda body: (b"\n," if name.endswith(".csv") else b"|") in body).read_text()


def table(text: str) -> pd.DataFrame:
    """The rows between a factor file's notes, in percent, on a DatetimeIndex: the first line that
    opens with a comma heads them, a blank line or the end closes them. The release CSVs and Ken
    French's daily files share this layout; -99.99 and -999 mark a missing value."""
    text = "\n" + text.replace("\r\n", "\n")
    f = pd.read_csv(io.StringIO(text[text.index("\n,") + 1:].split("\n\n")[0]), index_col=0, na_values=["-99.99", "-999"])
    f.index = pd.to_datetime(f.index.astype(str).str.strip(), format="%Y%m%d")
    return f.rename(columns=str.strip)


def load_factors(market: str, weighting: str = "vw", currency: str | None = None) -> pd.DataFrame:
    """Daily factor returns and RF in percent, on a DatetimeIndex: USD over the US T-bill, or with
    currency the market's own, over its local overnight rate."""
    market, currency = market.upper(), (currency or "USD").upper()
    if market not in CURRENCY or weighting not in ("vw", "vwc") or currency not in ("USD", CURRENCY[market]):
        raise ValueError(f"market is one of {', '.join(CURRENCY)}; weighting vw or vwc; currency USD or the market's own, got {market} {weighting} {currency}")
    return table(fetch(market, f"{market}_factors_{weighting}_daily{'' if currency == 'USD' else '_' + currency}.csv"))


def kf(name: str) -> pd.DataFrame:
    """A Ken French daily factor file, in percent, as KF names its columns, kept 12 hours under CACHE."""
    with zipfile.ZipFile(cached(KF.format(name), f"kf_{name}.zip", lambda body: body[:2] == b"PK")) as z:
        return table(z.read(z.namelist()[0]).decode("latin-1"))


def span(frame, start: str | None = None, end: str | None = None):
    """frame's rows from start through end (dates, YYYY-MM-DD), either open."""
    return frame.loc[pd.Timestamp(start) if start else None:pd.Timestamp(end) if end else None]


def window(f: pd.DataFrame, freq: str = "D", start: str | None = None, end: str | None = None) -> pd.DataFrame:
    """f's rows from start through end: daily (D), or monthly (M), compounded to month-end dates; a
    column missing a day of a month is empty in that month, and a source column joins the month's
    sources (kf+factors)."""
    f = span(f, start, end)
    if freq.upper() in ("D", "DAILY"):
        return f
    if freq.upper() not in ("M", "MONTHLY"):
        raise ValueError(f"freq is D (daily) or M (monthly), got {freq}")
    x = f.drop(columns="source", errors="ignore")
    m = ((x / 100 + 1).resample("ME").prod(min_count=1) - 1).mul(100).where(x.isna().resample("ME").sum() == 0)
    if "source" in f:
        m["source"] = f["source"].resample("ME").agg(lambda s: "+".join(dict.fromkeys(s)))
    return m


def load(market: str, weighting: str = "vw", currency: str = "USD", freq: str = "D",
         start: str | None = None, end: str | None = None) -> pd.DataFrame:
    """A market's factor returns and RF in percent, from July 2025 to the last night's build:
    daily (freq D) on a DatetimeIndex, or monthly (M) compounded from the days, on month-end
    dates, the latest month to date. currency USD is over the US T-bill, the market's own (JPY,
    HKD, SGD, KRW, TWD) over its local overnight rate; weighting vw is value weights, vwc caps them.
    start and end (YYYY-MM-DD) bound the days."""
    return window(load_factors(market, weighting, currency), freq, start, end)


def load_extended(market: str, weighting: str = "vw", freq: str = "D", start: str | None = None,
                  end: str | None = None, include_source: bool = True) -> pd.DataFrame:
    """load's USD vw factors with Ken French's official ones before them: the US from July 1963
    (KF's five factors and RF; its UMD, from November 1926, and STR join on those days), Japan
    from July 1990 (UMD from November 1990). KF's rows run through its last date and ours follow
    strictly after it; include_source adds source, kf or factors. Columns KF lacks (HML_DEVIL and
    BAB, and STR for Japan) are empty on its rows. KF's files come straight from its library,
    kept 12 hours under CACHE."""
    market = market.upper()
    if market not in KF_FILES or weighting != "vw":
        raise ValueError(f"extended history is Ken French's, for US or JP at weighting vw in USD; got {market} {weighting}")
    first, *rest = (kf(name).rename(columns=names) for name, names in KF_FILES[market].items())
    old, ours = first.join(rest), load_factors(market)
    f = pd.concat([old.assign(source="kf"), ours[ours.index > old.index.max()].assign(source="factors")])
    f = window(f.reindex(columns=[*ours.columns, "source"]), freq, start, end)
    return f if include_source else f.drop(columns="source")


def prices(tickers: list[str], start) -> dict[str, pd.Series]:
    """Each ticker's daily returns in percent from Yahoo's adjusted closes; empty if Yahoo has none."""
    if not tickers:
        return {}
    import yfinance as yf
    close = yf.download(tickers, start=start, auto_adjust=True, progress=False)["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(tickers[0])
    # each on its own trading days, so another ticker's holiday costs it no day
    return {t: close[t].dropna().pct_change().mul(100).dropna() if t in close else pd.Series(dtype=float) for t in tickers}


def currency_of(ticker: str) -> str | None:
    """A Yahoo ticker's quote currency: Yahoo's own (J36.SI trades in USD), or with Yahoo out of
    reach its exchange suffix's (7203.T: JPY), USD with none; None for a suffix outside SUFFIX."""
    try:
        import yfinance as yf
        if c := yf.Ticker(ticker).fast_info["currency"]:
            return c.upper()  # GBp, pence, is GBP
    except Exception:  # no answer from Yahoo: the suffix decides
        pass
    t = ticker.upper()
    _, dot, suffix = t.rpartition(".")
    return "USD" if t in USD_SI or not dot else SUFFIX.get("." + suffix)


def symbols(tickers) -> list[str]:
    """tickers as distinct upper-case Yahoo symbols; one may come as a string."""
    return list(dict.fromkeys(t.strip().upper() for t in ([tickers] if isinstance(tickers, str) else tickers or [])))


def series(returns) -> dict[str, pd.Series]:
    """returns as {asset: Series on a DatetimeIndex of dates}: a named Series, a DataFrame with a
    column per asset, or a dict of Series or of {"YYYY-MM-DD": return}."""
    if isinstance(returns, pd.Series):
        returns = {returns.name if returns.name is not None else "returns": returns}
    out = {}
    for a, r in dict(returns.items() if isinstance(returns, pd.DataFrame) else returns or {}).items():
        s = pd.Series(r, dtype=float)
        d = s.index if isinstance(s.index, pd.DatetimeIndex) else pd.to_datetime(s.index.astype(str))
        out[str(a)] = s.set_axis((d.tz_localize(None) if d.tz else d).normalize())  # Yahoo's history() dates in the exchange's zone
    return out


def carino(x):
    """ln(1+x)/x, 1 at 0: the factor that turns a simple return's arithmetic parts into parts of
    its log return (Carino 1999)."""
    x = np.asarray(x, dtype=float)
    return np.divide(np.log1p(x), x, out=np.ones_like(x), where=x != 0)


def regress(returns: pd.Series, factors: pd.DataFrame, cols: list[str], lag: bool = False, start: str | None = None,
            end: str | None = None, attribution: bool = False) -> dict:
    """OLS of returns over RF on factors[cols], with an intercept, on the days from start through
    end. lag adds each factor's next session: an asset priced after the market closes (a
    US-listed Japan ETF) moves on news that the market's factors show a session later. Each beta
    is then the sum of the two, and standard errors are Newey-West with one lag, since that overlap
    leaves neighbouring residuals correlated. Days are paired as they fall: a return spanning a
    holiday in one market is matched to one session of the other's (a few days a year).

    attribution splits the return compounded over those days, total_return_pct, into percentage
    points from rf, each factor (its beta times its returns, the next session's too under lag) and
    alpha_and_residual, the rest. Each day's parts sum to its return; Carino's linking scales them
    by ln(1+r)/r over ln(1+R)/R, so the parts sum exactly to the compounded total R."""
    cols = list(dict.fromkeys(cols))
    X = factors[cols]
    if lag:
        X = X.join(X.shift(-1).add_suffix(" next"))
    returns = returns.replace([np.inf, -np.inf], np.nan).sort_index()
    if returns.index.has_duplicates:
        raise ValueError(f"{returns.name}: a date appears twice")
    d = span(pd.concat([returns.rename("asset"), factors["RF"], X], axis=1, join="inner").dropna(), start, end)
    n, k, m = len(d), X.shape[1] + 1, len(cols)
    if n <= k + 2:
        raise ValueError(f"{returns.name}: {n} days in common with the factors, too few to fit")
    y, A = (d["asset"] - d["RF"]).to_numpy(), np.column_stack([np.ones(n), d[X.columns]])
    if np.linalg.matrix_rank(A) < k or y.std() == 0:
        raise ValueError(f"{returns.name}: the factors are collinear over these days, or the asset's excess return never moves")
    b, *_ = np.linalg.lstsq(A, y, rcond=None)
    e = y - A @ b
    u, inv = A * e[:, None], np.linalg.inv(A.T @ A)
    white = inv @ (u.T @ u) @ inv * n / (n - k)  # White (HC1)
    cov = white + (inv @ (0.5 * (u[1:].T @ u[:-1] + u[:-1].T @ u[1:])) @ inv * n / (n - k) if lag else 0)  # Newey-West (Bartlett, 1 lag)
    W = np.eye(k)[1:1 + m] + (np.eye(k)[1 + m:] if lag else 0)  # picks each beta, plus its next session's
    P = np.vstack([np.eye(k)[:1], W])  # alpha, then each beta
    var = np.diag(P @ cov @ P.T)
    # Bartlett weights keep Newey-West's variances positive; round-off can still tip one to zero or below, where White's stands in
    se = np.sqrt(np.where(var > 0, var, np.diag(P @ white @ P.T)))
    beta, alpha_t = W @ b, b[0] / se[0]
    r2 = 1 - e @ e / ((y - y.mean()) @ (y - y.mean()))
    notes = [note for note, hit in [(f"R2 {r2:.2f} below 0.7: the factors explain little of this asset; alpha not meaningful", r2 < 0.7),
                                    (f"only {n} days: too few for stable betas", n < 60),
                                    ("short sample (<3 years): betas are reliable, alpha and factor premia are not", n < SHORT),
                                    ("alpha not significant (|t| below 2)", abs(alpha_t) < 2),
                                    ("the asset moves under 0.1% a day: returns must be percent (1.0 is 1%), not fractions", y.std() < 0.1)] if hit]
    res = {"asset": returns.name, "n": n, "first": f"{d.index[0]:%Y-%m-%d}", "last": f"{d.index[-1]:%Y-%m-%d}",
           "r2": round(float(r2), 3), "adj_r2": round(float(1 - (1 - r2) * (n - 1) / (n - k)), 3),
           "alpha_ann_pct": round(float(b[0] * 252), 2), "alpha_t": round(float(alpha_t), 2),
           "betas": {c: {"beta": round(float(x), 3), "t": round(float(x / s), 2)} for c, x, s in zip(cols, beta, se[1:])},
           "notes": notes}
    if attribution:
        r = d["asset"].to_numpy() / 100
        if (r <= -1).any():
            raise ValueError(f"{returns.name}: a daily return at or below -100%")
        parts = np.column_stack([d["RF"], (A * b) @ W.T])  # each day's rf and beta x factor, in percent
        total = np.expm1(np.log1p(r).sum())
        contributions = dict(zip(["rf", *cols], np.round((carino(r) / carino(total)) @ parts, 4).tolist()))
        total_pct = round(float(total * 100), 4)
        res |= {"total_return_pct": total_pct,
                # alpha and residual are the rest of each day, so linked they are the rest of the total
                "contributions_pct": contributions | {"alpha_and_residual": round(total_pct - sum(contributions.values()), 4)},
                "method": "Carino-linked: each day's rf, beta x factor and alpha+residual parts, scaled by ln(1+r)/r over ln(1+R)/R, sum exactly to the compounded total R"}
    return res


def market_notes(market: str, weighting: str, currency: str, lag: bool) -> list[str]:
    """What a fit on this market's factors should say whatever the asset."""
    m = market.upper()
    return [note for note, hit in [
        (f"{m} is a use-with-care market: its factors track the benchmarks loosely, see factor_quality ({m}_validation.md)", m in ("HK", "SG")),
        (f"{m} vw factors lean on one or two semiconductor names; weighting vwc caps them and is recommended", m in ("KR", "TW") and weighting == "vw"),
        (f"{m} factors in USD without lag: an asset that trades in US hours (a US-listed {m} fund) meets {m}'s news a session late; refit with lag=True",
         m != "US" and currency == "USD" and not lag)] if hit]


def mismatch(market: str, quoted: str | None, currency: str) -> str:
    """Why a ticker quoted in one currency cannot meet factors in another."""
    offered = list(dict.fromkeys(["USD", CURRENCY[market.upper()]]))
    if quoted is None:
        return "its quote currency is unknown: Yahoo did not answer and its exchange suffix is not in betas.SUFFIX"
    if quoted in offered:
        return f"quoted in {quoted}, factors in {currency}; ask currency {quoted} for it"
    return f"quoted in {quoted}; {market.upper()} factors come in {' or '.join(offered)} only, so convert its returns to one and pass them as returns"


def setup(market: str, tickers: list[str], cols: list[str], weighting: str, currency: str | None):
    """(the factors a call fits on, their currency, each ticker's quote currency): currency defaults
    to the tickers' own when the market offers it, else USD."""
    with ThreadPoolExecutor(8) as pool:
        quoted = dict(zip(tickers, pool.map(currency_of, tickers)))
    if currency is None:  # the tickers' own currency, so a JPY stock meets JPY factors
        known = set(quoted.values()) - {None}
        if len(known) > 1:
            raise ValueError(f"tickers are quoted in {sorted(known)}; ask one currency per call")
        currency = next(iter(known), "USD")
        if currency not in ("USD", CURRENCY.get(market.upper())):
            currency = "USD"  # its tickers then say why they cannot be fitted
    f = load_factors(market, weighting, currency)
    if unknown := set(cols) - set(f.columns.drop("RF")):
        raise ValueError(f"unknown factors {sorted(unknown)}; {market.upper()} has {', '.join(f.columns.drop('RF'))}")
    return f, (currency or "USD").upper(), quoted


def since(f: pd.DataFrame, start: str | None):
    """The day to price tickers from: ten days before the first one fitted."""
    return max(f.index[0], pd.Timestamp(start) if start else f.index[0]) - pd.Timedelta(days=10)


def fit(market: str, tickers=(), returns=None, cols: list[str] = FF6, weighting: str = "vw", currency: str | None = None,
        lag: bool = False, start: str | None = None, end: str | None = None, attribution: bool = False) -> list[dict]:
    """regress each ticker (Yahoo, at call time) and each of returns (see series) on the market's
    factors from start through end, with its return attribution if asked; an asset that cannot
    be fitted gets {asset, error}."""
    tickers, returns = symbols(tickers), series(returns)
    if len(tickers) + len(returns) > MAX_ASSETS:
        raise ValueError(f"at most {MAX_ASSETS} assets a call")
    f, currency, quoted = setup(market, tickers, cols, weighting, currency)
    priced = prices([t for t in tickers if quoted[t] == currency], since(f, start))
    out = []
    for name, r in ({t: priced.get(t) for t in tickers} | returns).items():
        try:
            if r is None:
                raise ValueError(mismatch(market, quoted[name], currency))
            if r.empty:
                raise ValueError("no returns" + (" from Yahoo: check the symbol (7203.T, not 7203)" if name in priced else ""))
            res = regress(r.rename(name), f, cols, lag, start, end, attribution)
        except ValueError as e:
            out.append({"asset": name, "error": str(e).removeprefix(f"{name}: ")})
            continue
        res["notes"] += market_notes(market, weighting, currency, lag)
        out.append(res)
    return out


def fit_attribution(market: str, tickers=(), returns=None, cols: list[str] = FF6, weighting: str = "vw",
                    currency: str | None = None, lag: bool = False, start: str | None = None, end: str | None = None) -> list[dict]:
    """fit, each result with its return attribution (regress)."""
    return fit(market, tickers, returns, cols, weighting, currency, lag, start, end, attribution=True)


def fit_portfolio(market: str, weights: dict[str, float], cols: list[str] = FF6, weighting: str = "vw",
                  currency: str | None = None, lag: bool = False, start: str | None = None, end: str | None = None,
                  rebalance: str = "daily") -> dict:
    """regress, with the return attribution, of a portfolio of Yahoo tickers at weights ({ticker:
    weight}, scaled to sum to 1; weight_sum is what they summed to), rebalanced to them each day
    (daily) or bought at the first day and held (none), over the days every ticker has prices."""
    w = pd.Series(list(dict(weights).values()), [t.strip().upper() for t in dict(weights)], dtype=float)
    if w.empty or w.index.has_duplicates or not np.isfinite(w).all() or w.sum() <= 0:
        raise ValueError("weights are {ticker: weight}, one per ticker, finite, summing above 0")
    if rebalance not in ("daily", "none"):
        raise ValueError(f"rebalance is daily or none, got {rebalance}")
    if len(w) > MAX_ASSETS:
        raise ValueError(f"at most {MAX_ASSETS} assets a call")
    tickers = list(w.index)
    f, currency, quoted = setup(market, tickers, cols, weighting, currency)
    if bad := [f"{t}: {mismatch(market, c, currency)}" for t, c in quoted.items() if c != currency]:
        raise ValueError("; ".join(bad))
    r = pd.DataFrame(prices(tickers, since(f, start)), columns=tickers)
    if missing := [t for t in tickers if r[t].dropna().empty]:
        raise ValueError(f"Yahoo has no prices for {', '.join(missing)}")
    # the days all of them trade through, clamped to the factors' span so buy-and-hold never drifts before day 0
    lo = max(r.apply(pd.Series.first_valid_index).max(), f.index[0])
    hi = min(r.apply(pd.Series.last_valid_index).min(), f.index[-1])
    r = span(r.loc[lo:hi], start, end).fillna(0) / 100
    held = w / w.sum()
    if rebalance == "daily":
        p = r @ held
    else:
        value = (1 + r).cumprod() @ held
        p = value / value.shift(fill_value=1.0) - 1
    res = regress((100 * p).rename("portfolio"), f, cols, lag, attribution=True)
    res["notes"] += market_notes(market, weighting, currency, lag)
    if abs(w.sum() - 1) > 1e-9:
        res["notes"].append(f"weights summed to {w.sum():g}; scaled to sum to 1")
    return res | {"weights": held.round(6).to_dict(), "weight_sum": round(float(w.sum()), 6), "rebalance": rebalance, "currency": currency}
