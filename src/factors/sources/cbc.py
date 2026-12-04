"""Taiwan dollar overnight rate: the central bank's (CBC) weighted average interbank overnight
call-loan rate (金融業隔夜拆款利率), percent a year, one row per business day.

Two free CBC sources, each stored under its download date like the benchmarks. WebF2.csv is
the open-data file, Big5 text from May 2002, which CBC last updated in March 2026. The English
key-indicator table gives the same rate, newest first, 60 rows a page, so the days after the
file's last come from its first few pages.
"""

import io
import re

import pandas as pd
import requests

from factors.cache import BROWSER, VINTAGES, dated, until, write_copy
from factors.sources import boj

CSV = "https://www.cbc.gov.tw/public/data/OpenData/WebF2.csv"
PAGE = "https://www.cbc.gov.tw/en/lp-696-2-{page}-60.html"
ROW = re.compile(r'data-th="Date"><span>(\d{4}/\d{1,2}/\d{1,2})</span>.*?data-th="Rate"><span>([\d.]+)</span>', re.S)


def _get(url: str, name: str, asof: pd.Timestamp | None = None) -> bytes:
    path = dated(VINTAGES / "cbc", name, asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        r = requests.get(url, headers=BROWSER, timeout=120)
        r.raise_for_status()
        write_copy(path, r.content)
    return path.read_bytes()


def parse_csv(raw: bytes) -> pd.Series:
    df = pd.read_csv(io.StringIO(raw.decode("big5")), header=0, names=["date", "rate"])
    return pd.Series(df["rate"].to_numpy(float), index=pd.to_datetime(df["date"], format="%Y/%m/%d"))


def parse_page(html: bytes) -> pd.Series:
    rows = ROW.findall(html.decode("utf-8"))
    return pd.Series([float(r) for _, r in rows], index=pd.to_datetime([d for d, _ in rows], format="%Y/%m/%d"), dtype=float)


def call_rate(asof: pd.Timestamp | None = None) -> pd.Series:
    """Percent a year, business days only, dated by `asof` (see cache.dated): the CSV, then table
    pages back to its last day."""
    parts = [parse_csv(_get(CSV, "WebF2.csv", asof))]
    last = parts[0].index.max()
    page = 1
    while (p := parse_page(_get(PAGE.format(page=page), f"lp-696-2-{page}-60.html", asof))).index.min() > last:
        parts.append(p)
        page += 1
    parts.append(p)
    rate = pd.concat(parts).sort_index(kind="stable")
    return until(rate[~rate.index.duplicated(keep="last")], asof)


def daily_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    return boj.accrue(call_rate(asof), days)
