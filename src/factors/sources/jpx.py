"""Japan common-stock universe from JPX's listed company file (data_j), every copy downloaded
so far plus the Wayback copies JPX dated each June end, so stocks delisted since are still
counted. Each copy is dated by JPX's own date column.

Kept: domestic stocks on Prime, Standard and Growth. Dropped: ETFs and ETNs, REITs and
infrastructure funds, foreign stocks, PRO Market, investment securities (出資証券), and
preferred or bond-type class shares, which carry 5-digit codes (Itoen 25935, SoftBank 94346).
"""

import pandas as pd

from factors.cache import download
from factors.sources import listings as dated, universe

URL = "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xlsx"
JIKA = "https://www.jpx.co.jp/english/markets/statistics-equities/misc/tvdivq0000001w3y-att/historical-jika.xlsx"
WAYBACK = "http://web.archive.org/web/{ts}id_/https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls"
SNAPSHOTS = ["20250722024810", "20260727061153"]  # the files JPX dated 2025-06-30 and 2026-06-30
SEGMENTS = {"プライム（内国株式）": "Prime", "スタンダード（内国株式）": "Standard", "グロース（内国株式）": "Growth"}


def _parse(path) -> pd.DataFrame:
    d = pd.read_excel(path, dtype=str, engine="calamine")
    d = d[d["市場・商品区分"].isin(SEGMENTS) & d["コード"].str.len().eq(4)]
    return pd.DataFrame({
        "symbol": d["コード"] + ".T",
        "name": d["銘柄名"],
        "exchange": d["市場・商品区分"].map(SEGMENTS),
        "asof": pd.to_datetime(d["日付"], format="%Y%m%d"),
        "source": "data_j",
    })


def load_jp(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per (symbol, snapshot). Columns: symbol, name, exchange (market segment), asof. A
    replay (`asof`) reads only the copies kept."""
    if asof is None:
        dated.download(URL, "data_j.xlsx")
    frames = [_parse(path) for _, path in dated.history("data_j.xlsx")]
    frames += [_parse(download(WAYBACK.format(ts=ts), f"data_j-{ts}.xls", offline=asof is not None)) for ts in SNAPSHOTS]
    return pd.concat(frames, ignore_index=True)


def me_check(me: pd.DataFrame, listings: pd.DataFrame, junes: list[pd.Timestamp]) -> str:
    """Our ME per segment against JPX's month-end market capitalization, which counts every
    listed share (treasury stock included) of every stock on the segment, at each June and
    JPX's latest month."""
    dated.download(JIKA, "historical-jika.xlsx")
    jika = pd.read_excel(dated.history("historical-jika.xlsx")[-1][1], header=None, skiprows=3, usecols=range(4), engine="calamine")
    jika = jika.set_axis(["date", "Prime", "Standard", "Growth"], axis=1).dropna().set_index("date") * 1e6
    dates = sorted({d for d in [*junes, jika.index[jika.index <= me.index[-1]][-1]] if d in me.index and d in jika.index})
    lines = ["", "ME against JPX's month-end market capitalization per segment, yen trillion (ours / JPX, ratio):", "",
             "| month end | " + " | ".join(jika.columns) + " |", "|---|" + "---|" * len(jika.columns)]
    for d in dates:
        seg = universe.exchange_at(listings, d).reindex(me.columns)
        ours = me.loc[d].groupby(seg).sum()
        lines.append(f"| {d:%Y-%m-%d} | " + " | ".join(
            f"{ours[s] / 1e12:,.1f} / {jika.loc[d, s] / 1e12:,.1f} ({ours[s] / jika.loc[d, s]:.3f})" for s in jika.columns) + " |")
    return "\n".join(lines) + "\n"
