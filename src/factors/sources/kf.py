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
SOURCE = "Ken French's daily RF"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB4WK"  # FRED's CDN blocks a browser user agent


def _bill(raw: bytes) -> pd.Series:
    df = pd.read_csv(io.BytesIO(raw), index_col=0, na_values=".")
    if df.shape[1] < 1:
        raise ValueError("FRED DTB4WK: no rate column")
    idx = pd.to_datetime(df.index, errors="coerce")
    vals = pd.to_numeric(df.iloc[:, 0], errors="coerce")
    rate = pd.Series(vals.to_numpy(float), index=idx).loc[idx.notna()].dropna().sort_index()
    if rate.empty:
        raise ValueError("FRED DTB4WK: no rates")
    return rate


def bill(asof: pd.Timestamp | None = None) -> pd.Series | None:
    """FRED's 4-week Treasury bill rate (DTB4WK, discount basis, percent a year), dated by `asof`
    (see cache.dated). A live night whose download fails reads the latest copy kept, as a replay
    of it does; None with no copy at all."""
    try:
        path = dated(VINTAGES / "fred", "DTB4WK.csv", asof)
        if not path.exists():  # a live night's; a replay reads a kept one (dated)
            try:
                r = requests.get(FRED, timeout=120)
                r.raise_for_status()
                _bill(r.content)
                write_copy(path, r.content)
            except (requests.RequestException, ValueError) as e:
                print(f"FRED DTB4WK not downloaded ({e!r}): the latest copy kept serves", flush=True)
                path = dated(VINTAGES / "fred", "DTB4WK.csv", pd.Timestamp.now())
    except FileNotFoundError:
        return None
    return until(_bill(path.read_bytes()), asof)


def us_rf(days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    """KF's daily RF (the US one-month T-bill) on `days`, dated by `asof` (see cache.dated). KF
    publishes a month or two late, so each month after its last is built as KF builds its own
    from the month's one-month bill return, from FRED's 4-week rate the day before the month
    began (bill): that rate over the month's calendar days on 360, as the simple daily rate that
    compounds to it over the month's weekdays, to KF's 0.01%. That was KF's value in 95% of months
    2019-2026 (98% counting its trading days, which a month in progress does not know yet). Without
    a FRED copy those days are NaN, the caller carrying KF's last rate. attrs: "through", the
    last day a rate covers, and "source"."""
    kf = until(daily(US_RF, asof)["RF"], asof)
    out = kf.reindex(days)
    out.attrs |= {"through": kf.index.max(), "source": SOURCE}
    after = days[days.to_period("M") > kf.index.max().to_period("M")]
    rate = bill(asof) if len(after) else None
    for m in [] if rate is None else after.to_period("M").unique():
        before = rate[rate.index < m.start_time]
        if len(before) and before.index[-1].to_period("M") == m - 1:
            month = before.iloc[-1] / 100 * m.days_in_month / 360
            out[after[after.to_period("M") == m]] = round((1 + month) ** (1 / len(pd.bdate_range(m.start_time, m.end_time))) - 1, 4)
    if out[after].notna().any():
        out.attrs |= {"through": out[after].last_valid_index(), "source": (
            f"{SOURCE} through {kf.index.max():%Y%m%d}, then FRED's 4-week Treasury bill rate (DTB4WK) the day before each month, "
            "over its calendar days on 360, compounded over its weekdays to 0.01% as Ken French spreads his month")}
    return out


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
