"""Korean won overnight rate.

With ECOS_API_KEY set, the Bank of Korea's daily 1-day call rate, all trades (ECOS stat 817Y002,
item 010101000). ECOS needs a free key. Without one, FRED's IRSTCI01KRM156N, the OECD's monthly
average call money rate for Korea, each month's average dated the first day after its month,
when it can first be known (FRED publishes it about a month later still). Percent a year. Each download is stored under its date, like the
benchmarks.
"""

import io
import json
import os

import pandas as pd
import requests

from factors.cache import VINTAGES, dated, until, write_copy
from factors.sources import boj

ECOS = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/en/1/100000/817Y002/D/20190101/{end:%Y%m%d}/010101000"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=IRSTCI01KRM156N"  # FRED's CDN blocks a browser user agent
KEY = os.environ.get("ECOS_API_KEY")
SOURCE = ("the Bank of Korea's daily 1-day call rate (ECOS 817Y002), accrued per calendar day" if KEY else
          "the OECD's monthly average Korean call money rate (FRED IRSTCI01KRM156N), each month's average accrued "
          "per calendar day, since no ECOS_API_KEY was set for the Bank of Korea's daily call rate")


def _get(url: str, name: str, asof: pd.Timestamp | None) -> bytes:
    path = dated(VINTAGES / "bok", name, asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        write_copy(path, r.content)
    return path.read_bytes()


def parse_ecos(raw: bytes) -> pd.Series:
    j = json.loads(raw)
    if "StatisticSearch" not in j:  # a bad key or an empty range answers {"RESULT": {"CODE", "MESSAGE"}}
        raise ValueError(f"ECOS: {j}")
    rows = j["StatisticSearch"]["row"]
    return pd.Series([float(r["DATA_VALUE"]) for r in rows], index=pd.to_datetime([r["TIME"] for r in rows], format="%Y%m%d"))


def call_rate(asof: pd.Timestamp | None = None) -> pd.Series:
    """Percent a year, dated by `asof` (see cache.dated): daily from ECOS, else monthly from FRED,
    each month's average dated the first day after the month."""
    if KEY:
        path = dated(VINTAGES / "bok", "817Y002.json", asof)
        if not path.exists():  # the URL holds the key, so the request is made here, not logged by name
            r = requests.get(ECOS.format(key=KEY, end=pd.Timestamp.now()), timeout=120)
            r.raise_for_status()
            parse_ecos(r.content)
            write_copy(path, r.content)
        return until(parse_ecos(path.read_bytes()), asof)
    df = pd.read_csv(io.BytesIO(_get(FRED, "IRSTCI01KRM156N.csv", asof)), index_col=0, parse_dates=True, na_values=".")
    rate = df.iloc[:, 0].dropna()
    return until(rate.set_axis(rate.index + pd.offsets.MonthBegin(1)), asof)


def daily_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    return boj.accrue(call_rate(asof), days)
