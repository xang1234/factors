"""Singapore ordinary shares from SGX's public securities API.

The endpoint and headers are stock-screener's (`_fetch_sg_live`, `_parse_sg_api_json` in
backend/app/services/official_market_universe_source_service.py). SGX types each line, so REITs,
business trusts, ETFs, DLCs, ADRs, warrants and preference shares are other types and drop out
without stock-screener's name matching. REITs and business trusts are left out as Ken French
leaves REITs out in the US; SGX's business trusts are mostly stapled REIT-like vehicles.

Main Board and Catalist only. A company with a foreign-currency second counter keeps its SGD
line; a company with only a USD line (Jardine Matheson, Hongkong Land) keeps that, and its
`currency` says so. The API gives last price and volume but no shares or market cap.
"""

import json

import pandas as pd

from factors.cache import download
from factors.sources import listings as dated

URL = "https://api.sgx.com/securities/v1.1"
WAYBACK = "http://web.archive.org/web/{ts}id_/" + URL
SNAPSHOTS = ["20250130141900", "20251205070707"]  # the only copies Wayback has from 2025 on
HEADERS = {"Referer": "https://www.sgx.com/securities/equities", "Accept": "application/json"}
BOARDS = {"MAINBOARD": "Mainboard", "CATALIST": "Catalist"}
COUNTER = r"\s+(?:USD|SGD|HKD|CNY|HK\$)$"  # currency suffix on a dual-counter line's name
OVERSEAS = r"\sOV$"  # SGX's name marker for a secondary listing of an overseas-primary company
# ponytail: secondary listings SGX does not mark, by code: Nomura, Maruwa (Tokyo), Prudential
# (London, Hong Kong), Shangri-La Asia (Hong Kong). Recheck when this list ages.
SECONDARY = {"N33", "M12", "K6S", "S07"}


def parse(raw: bytes) -> pd.DataFrame:
    df = pd.DataFrame(json.loads(raw)["data"]["prices"])
    df = df[df["type"].eq("stocks") & df["m"].isin(BOARDS) & ~df["nc"].isin(SECONDARY) & ~df["n"].str.contains(OVERSEAS)]
    df = df.assign(base=df["n"].str.replace(COUNTER, "", regex=True), foreign=df["cur"].ne("SGD"))
    df = df.sort_values(["foreign", "nc"]).drop_duplicates("base")
    return pd.DataFrame({
        "symbol": df["nc"] + ".SI",
        "name": df["n"],
        "local_code": df["nc"],
        "board": df["m"].map(BOARDS),
        "currency": df["cur"],
        "suspended": df["i"].eq("SUSP"),
    }).sort_values("symbol").reset_index(drop=True)


def _asof(raw: bytes) -> pd.Timestamp:
    """When SGX produced the answer, from its meta.processedTime (epoch milliseconds)."""
    return pd.Timestamp(json.loads(raw)["meta"]["processedTime"], unit="ms").normalize()


def universe() -> pd.DataFrame:
    return parse(dated.download(URL, "sgx.json", HEADERS))


def load_sg(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per (symbol, snapshot), like hkex.load_hk."""
    if asof is None:
        dated.download(URL, "sgx.json", HEADERS)
    raws = [p.read_bytes() for _, p in dated.history("sgx.json")]
    raws += [download(WAYBACK.format(ts=ts), f"sgx-{ts}.json", offline=asof is not None).read_bytes() for ts in SNAPSHOTS]
    return pd.concat([parse(r).assign(exchange=lambda d: d["board"], asof=_asof(r), source="sgx") for r in raws],
                     ignore_index=True)
