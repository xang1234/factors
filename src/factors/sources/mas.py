"""MAS SORA, the Singapore dollar risk-free rate.

From MAS's Domestic Interest Rates page, an ASP.NET form: a GET for its view state, then a POST
that ticks the SORA column (13) and presses Download, which answers a CSV of value date (year,
month, day, each given only when it changes), publication date and SORA in percent a year, then
footnotes. Stored under its download date, like the benchmarks.
"""

import csv
import io
import re

import pandas as pd
import requests

from factors.cache import VINTAGES, dated, until, write_copy
from factors.sources import boj

URL = "https://eservices.mas.gov.sg/statistics/dir/DomesticInterestRates.aspx"
FIELD = "ctl00$ContentPlaceHolder1${}"


def _download(end: pd.Timestamp) -> bytes:
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    page = s.get(URL, timeout=60).text
    form = {k: v for k, v in re.findall(r'<input[^>]+name="([^"]+)"[^>]*value="([^"]*)"', page) if k.startswith("__")}
    dates = {"StartYear": "2019", "StartMonth": "1", "EndYear": str(end.year), "EndMonth": str(end.month)}
    form |= {FIELD.format(f"{k}DropDownList"): v for k, v in dates.items()}
    form |= {FIELD.format("ColumnsCheckBoxList$13"): "on", FIELD.format("Button2"): "Download"}
    r = s.post(URL, data=form, timeout=120)
    r.raise_for_status()
    return r.content


def sora(asof: pd.Timestamp | None = None) -> pd.Series:
    """Percent a year, by value date (Singapore business days), dated by `asof` (see cache.dated)."""
    path = dated(VINTAGES / "mas", "sora.csv", asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        write_copy(path, _download(pd.Timestamp.now()))
    lines = list(csv.reader(io.StringIO(path.read_text())))
    head = next(i for i, r in enumerate(lines) if r and r[0] == "SORA Value Date")
    if lines[head][-1] != "SORA":  # the form ticked another column
        raise ValueError(f"MAS answered {lines[head]}, not SORA")
    rows = [r for r in lines[head + 1:] if len(r) == 5 and r[2] and r[4]]
    df = pd.DataFrame(rows, columns=["year", "month", "day", "published", "sora"]).replace("", None).ffill()
    day = pd.to_datetime(df["year"] + df["month"] + df["day"], format="%Y%b%d")
    return until(pd.Series(df["sora"].astype(float).to_numpy(), index=day).sort_index(), asof)


def daily_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    return boj.accrue(sora(asof), days)
