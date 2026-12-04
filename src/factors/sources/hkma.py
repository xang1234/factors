"""HKMA overnight HIBOR, the Hong Kong dollar risk-free rate.

From the HKMA open API's daily figures of interbank liquidity, field hibor_overnight, percent a
year, one row per Hong Kong business day since 2002. The API ignores its from and to filters, so
it is read whole in pages of 5,000 rows, oldest first. Stored under its download date, like the
benchmarks.
"""

import pandas as pd
import requests

from factors.cache import VINTAGES, dated, until, write_copy
from factors.sources import boj

URL = ("https://api.hkma.gov.hk/public/market-data-and-statistics/daily-monetary-statistics/"
       "daily-figures-interbank-liquidity?sortby=end_of_date&sortorder=asc&pagesize={n}&offset={offset}")
PAGE = 5000


def hibor(asof: pd.Timestamp | None = None) -> pd.Series:
    """Percent a year, Hong Kong business days, dated by `asof` (see cache.dated)."""
    path = dated(VINTAGES / "hkma", "hibor_overnight.csv", asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        rows, offset = [], 0
        while True:
            r = requests.get(URL.format(n=PAGE, offset=offset), timeout=120)
            r.raise_for_status()
            rows += (got := r.json()["result"]["records"])
            if len(got) < PAGE:
                break
            offset += PAGE
        df = pd.DataFrame(rows)[["end_of_date", "hibor_overnight"]]
        write_copy(path, df.to_csv(index=False).encode())
    df = pd.read_csv(path, parse_dates=["end_of_date"])
    return until(df.set_index("end_of_date")["hibor_overnight"].dropna().sort_index(), asof)


def daily_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    return boj.accrue(hibor(asof), days)
