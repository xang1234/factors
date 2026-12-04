"""Yahoo's batch quote: share counts per line and per company, in a few requests, kept one
snapshot per day.

A Hong Kong H share (ICBC 1398.HK) is one line of a company whose A shares trade in Shanghai.
Yahoo's sharesOutstanding counts the H shares alone (HKEX's issued H shares, checked on 17 A+H
names); impliedSharesOutstanding and the shares-outstanding series the engine reads count A and
H together, and for A+H names that series' history tracks the A/H price premium, not a count.
So where implied over listed exceeds 1.01, size and weights use the listed count and B/M the
company's, both at this line's price, from the latest snapshot on or before each day. A quote is
a count as of the day it is fetched and Yahoo keeps no history of it, so the snapshots are kept
like the statements vintages, and every build fetches the night's, into its market's folder
(quotes/<market>/<date>.parquet), so a market's store keeps only its own. Days before the first
snapshot (2026-11-30) take it: a known limit of the research backfill.
"""

import time

import numpy as np
import pandas as pd
from yfinance.data import YfData

from factors.cache import CACHE, write_atomic
from factors.sources import yf

URL = ("https://query1.finance.yahoo.com/v7/finance/quote?fields=currency,financialCurrency,sharesOutstanding,"
       "impliedSharesOutstanding,marketCap,regularMarketPrice&symbols=")
COLUMNS = ["symbol", "currency", "financialCurrency", "sharesOutstanding", "impliedSharesOutstanding", "marketCap",
           "regularMarketPrice"]
OTHER_LINES = 1.01  # company shares over this line's above this: the company has lines listed elsewhere
# ponytail: lines whose quote sharesOutstanding Yahoo left stale, so the ratio is not other lines.
# Great Eastern has one line; its 503M predates the 1-for-1 bonus issue of July 2025 (close 25.80
# -> 12.90 on 2025-07-15, the series 473M -> 947M). Recheck when the quote count moves.
STALE = {"G07.SI"}


def quotes(symbols, market: str = "") -> pd.DataFrame:
    """Today's quote per symbol, indexed by symbol, asked once a day into data/cache/quotes/<market>/.
    A symbol missing from a batch Yahoo answered is one it has dropped, kept with empty fields so
    it is not asked again that day. A batch that stays empty is throttled (or wholly dropped), and
    is not kept, so a rerun asks it again."""
    path = CACHE / "quotes" / market / f"{pd.Timestamp.now():%Y%m%d}.parquet"
    have = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=COLUMNS)
    todo = sorted(set(symbols) - set(have["symbol"]))
    data, throttle, rows, answered = YfData(), yf._Throttle(1.0), [], []
    for i in range(0, len(todo), 100):
        for attempt in range(3):  # Yahoo answers an empty result while it throttles, and for a chunk it has dropped
            got = ((yf._get_json(data, URL + ",".join(todo[i : i + 100]), throttle) or {}).get("quoteResponse") or {}).get("result")
            if got:
                rows += got
                answered += todo[i : i + 100]
                break
            time.sleep(10 * 2**attempt)
    if answered:
        got = pd.DataFrame(rows).reindex(columns=COLUMNS)
        asked = pd.DataFrame({"symbol": answered}).merge(got, on="symbol", how="left")
        have = pd.concat([have, asked], ignore_index=True).drop_duplicates("symbol", keep="last")
        write_atomic(path, have)
    return have.set_index("symbol").reindex(sorted(set(symbols))).dropna(how="all", subset=COLUMNS[1:])


def other_lines(symbols, asof: pd.Timestamp | None = None, market: str = "") -> pd.DataFrame:
    """The snapshots stored by `asof`, or the first one when none was (the backfill), or on a
    live night every one, tonight's fetched first into `market`'s folder; every market's folder
    is read, so a pooled market sees its homes': asof (the day it was fetched), symbol, listed
    (this line's shares) and company (all lines' shares where the company has shares beyond this
    line, A shares or unlisted domestic shares behind an H share; else listed)."""
    if asof is None:
        quotes(symbols, market)
    q = pd.concat([pd.read_parquet(p).assign(asof=pd.Timestamp(p.stem)) for p in sorted((CACHE / "quotes").rglob("[0-9]*.parquet"))])
    q = q.drop_duplicates(["asof", "symbol"], keep="last")
    q = q[q["symbol"].isin(set(symbols)) & (q["asof"] <= max(asof or q["asof"].max(), q["asof"].min()))]
    listed, implied = q["sharesOutstanding"].astype(float), q["impliedSharesOutstanding"].astype(float)
    other = (implied / listed).gt(OTHER_LINES) & ~q["symbol"].isin(STALE)
    out = pd.DataFrame({"asof": q["asof"], "symbol": q["symbol"], "listed": listed, "company": implied.where(other, listed)})
    return out[out["listed"] > 0].reset_index(drop=True)


def me_check(me: pd.DataFrame, listings: pd.DataFrame, junes: list[pd.Timestamp], currency: str, market: str = "") -> str:
    """Our latest ME per stock, in `currency` and scaled to the company where it has other lines,
    against Yahoo's quote marketCap (all lines at this line's price) converted at the day's rate:
    a split, share-class or currency error shows as a ratio far from 1."""
    q = quotes(list(me.columns), market)
    lines = other_lines(list(me.columns), market=market).sort_values("asof").drop_duplicates("symbol", keep="last").set_index("symbol")
    scale = (lines["company"] / lines["listed"]).reindex(me.columns).fillna(1.0)
    day = me.index[-1:]
    last = me.ffill(limit=5).iloc[-1] * scale
    rate = {c: (yf.usd_per_unit(c, day) / yf.usd_per_unit(currency, day)).iloc[0] for c in q["currency"].dropna().unique()}
    cap = q["marketCap"].astype(float) * q["currency"].map(rate)
    ratio = (last / cap.reindex(last.index)).replace([np.inf, 0], np.nan).dropna()
    weight = last.reindex(ratio.index)
    within = ratio.between(0.8, 1.25)
    return "\n".join([
        "", f"ME check on {day[0]:%Y-%m-%d} against Yahoo's quote marketCap, ours scaled to the company where it has "
        f"other lines: {within.sum()} of {len(ratio)} stocks within 0.8-1.25x, holding {weight[within].sum() / weight.sum():.1%} "
        "of our ME. Outside, largest by our ME: "
        + ", ".join(f"{s} {ratio[s]:.2f}x" for s in weight[~within].sort_values().index[-10:]), ""])
