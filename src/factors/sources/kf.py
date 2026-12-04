"""Ken French data library: daily factor files and NYSE breakpoint files, cached by day."""

import io
import itertools
import zipfile

import pandas as pd
import requests

from factors.cache import VINTAGES, dated, until, write_copy

URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}_CSV.zip"


def text(name: str, asof: pd.Timestamp | None = None) -> str:
    path = dated(VINTAGES / "kf", f"{name}.csv", asof)
    if not path.exists():  # a live night's; a replay reads a kept one (dated)
        r = requests.get(URL.format(name=name), timeout=120)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            write_copy(path, z.read(z.namelist()[0]))
    return path.read_text(encoding="latin-1")


def daily(name: str, asof: pd.Timestamp | None = None) -> pd.DataFrame:
    return parse(text(name, asof))


US_RF = "F-F_Research_Data_5_Factors_2x3_daily"


def us_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    """KF's daily RF (the US one-month T-bill) on `days`, NaN past its last date, dated by `asof`
    (see cache.dated)."""
    return until(daily(US_RF, asof)["RF"], asof).reindex(days)


def parse(csv_text: str) -> pd.DataFrame:
    """First data block of a KF file, in decimal returns, columns as KF names them. A daily
    file's rows are dated YYYYMMDD; a monthly file's YYYYMM rows get a monthly PeriodIndex."""
    lines = iter(csv_text.splitlines())
    header = next(line for line in lines if line.startswith(","))
    rows = [line.split(",") for line in itertools.takewhile(str.strip, lines)]
    dates = [r[0].strip() for r in rows]
    index = (pd.to_datetime(dates, format="%Y%m").to_period("M") if len(dates[0]) == 6
             else pd.to_datetime(dates, format="%Y%m%d"))
    df = pd.DataFrame([[float(c) for c in r[1:]] for r in rows], index=index,
                      columns=[c.strip() for c in header.split(",")[1:]])
    return df.mask(df.isin([-99.99, -999.0])) / 100


def breakpoints(name: str) -> pd.DataFrame:
    """A KF breakpoint file: rows keyed by YYYY or YYYYMM, first column(s) are counts, then
    every 5th NYSE percentile (5, 10, ..., 100). `n` is the last count column, which for B/M
    counts the positive-BE firms that set the breakpoints."""
    rows = []
    for line in text(name).splitlines():
        cells = [c.strip() for c in line.split(",")]
        if cells and cells[0].isdigit() and len(cells) > 20:
            rows.append(cells)
    df = pd.DataFrame(rows).set_index(0).replace("", None).astype(float)
    pct = df.iloc[:, -20:]
    pct.columns = range(5, 101, 5)
    return pct.assign(n=df.iloc[:, -21])
