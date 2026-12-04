"""Hong Kong ordinary shares from HKEX's daily List of Securities.

Same file and Category filter as stock-screener (`fetch_hk_snapshot`, `parse_hk_rows` in
backend/app/services/official_market_universe_source_service.py). REITs, ETPs, warrants, CBBCs
and debt are other Categories. Within Equity this also drops investment companies (Chapter 21
closed-end funds), trading-only foreign stocks, depositary receipts, the RMB dual counters
(a second line for a stock already listed in HKD) and secondary listings, whose primary
market is elsewhere. The file gives no shares or market cap.
"""

import io

import pandas as pd

from factors.cache import download
from factors.sources import listings as dated

URL = "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"
WAYBACK = "http://web.archive.org/web/{ts}id_/" + URL
SNAPSHOTS = ["20250611165221", "20251112093328"]  # the files HKEX dated 2025-06-12 and 2025-11-12
BOARDS = {"Equity Securities (Main Board)": "Main Board", "Equity Securities (GEM)": "GEM"}
SECONDARY = r"-SW?$"  # HKEX stock short name markers: -S secondary listing, -SW secondary with WVR


def parse(raw: bytes) -> pd.DataFrame:
    df = pd.read_excel(io.BytesIO(raw), header=2, dtype=str, engine="calamine")
    name = df["Name of Securities"].str.strip()
    keep = (
        df["Category"].eq("Equity")
        & df["Sub-Category"].isin(BOARDS)
        & df["Trading Currency"].eq("HKD")
        & ~name.str.contains(SECONDARY)
    )
    df, name = df[keep], name[keep]
    return pd.DataFrame({
        "symbol": df["Stock Code"].astype(int).astype(str).str.zfill(4) + ".HK",
        "name": name,
        "local_code": df["Stock Code"],
        "board": df["Sub-Category"].map(BOARDS),
        "currency": "HKD",
        "isin": df["ISIN"],  # CNE prefix marks PRC-incorporated H shares, which report in CNY
    }).reset_index(drop=True)


def _asof(raw: bytes) -> pd.Timestamp:
    """The file's own date, from its second line, 'Updated as at dd/mm/yyyy'."""
    line = pd.read_excel(io.BytesIO(raw), header=None, nrows=2, dtype=str, engine="calamine").iloc[1, 0]
    return pd.to_datetime(line.split()[-1], format="%d/%m/%Y")


def universe() -> pd.DataFrame:
    return parse(dated.download(URL, "hkex.xlsx"))


def load_hk(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per (symbol, snapshot): every copy downloaded so far plus the Wayback copies, each
    dated by HKEX's own date. Columns as parse(), plus exchange (the board), asof and source. A
    replay (`asof`) downloads nothing."""
    if asof is None:
        dated.download(URL, "hkex.xlsx")
    raws = [p.read_bytes() for _, p in dated.history("hkex.xlsx")]
    raws += [download(WAYBACK.format(ts=ts), f"hkex-{ts}.xlsx", offline=asof is not None).read_bytes() for ts in SNAPSHOTS]
    return pd.concat([parse(r).assign(exchange=lambda d: d["board"], asof=_asof(r), source="hkex") for r in raws],
                     ignore_index=True)
