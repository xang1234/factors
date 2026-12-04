"""Bank of Japan uncollateralized overnight call rate (TONA), the yen risk-free rate.

From the BOJ time-series API, series FM01 STRDCLUCON, percent a year, one row per calendar
day with null on non-business days. Stored under its download date, like the benchmarks.
"""

import csv
import io

import pandas as pd
import requests

from factors.cache import VINTAGES, dated, until, write_copy

URL = ("https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=csv&lang=en&db=FM01"
       "&code=STRDCLUCON&startDate=201901&endDate={end:%Y%m}")


def call_rate(asof: pd.Timestamp | None = None) -> pd.Series:
    """Percent a year, business days only, dated by `asof` (see cache.dated)."""
    path = dated(VINTAGES / "boj", "STRDCLUCON.csv", asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        r = requests.get(URL.format(end=pd.Timestamp.now()), timeout=120)
        r.raise_for_status()
        write_copy(path, r.content)
    rows = [r for r in csv.reader(io.StringIO(path.read_text())) if r and r[0] == "STRDCLUCON"]
    rate = pd.Series([float(r[-1]) if r[-1] != "null" else None for r in rows],
                     index=pd.to_datetime([r[-2] for r in rows], format="%Y%m%d"), dtype=float)
    return until(rate.dropna(), asof)


def accrue(rate: pd.Series, days: pd.DatetimeIndex) -> pd.Series:
    """Decimal return on each trading day of an overnight loan rolled from the previous trading
    day: the rate (percent a year) in force at that day's close, the latest published on or
    before it, times the calendar days held over 365, so a Friday-to-Monday hold earns three
    days. Yen (TONA), Hong Kong dollar (HIBOR), Singapore dollar (SORA), won and Taiwan dollar
    money markets all count actual days over 365. A day the bank published nothing, and every day
    past its last rate, carries the rate, never the return; attrs["through"] is the last rate's date."""
    rate = rate.dropna().sort_index()
    held = days.to_series().diff().dt.days
    known = rate.reindex(rate.index.union(days)).ffill().reindex(days)
    out = (known.shift(1) * held / 365 / 100).rename("RF")
    out.attrs["through"] = rate.index.max()
    return out


def daily_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    return accrue(call_rate(asof), days)
