"""Taiwan ordinary shares from the TWSE and TPEx open data company lists.

stock-screener scrapes the ISIN pages instead (isin.twse.com.tw strMode=2 and 4, in
backend/app/config/settings.py). The open data lists hold one row per listed company, so
ETFs, ETNs, warrants and preferred shares are never in them, and they carry issued common
shares. TWSE's industry 91 is TDRs, which this drops. KY companies, foreign-incorporated but
primary listed here, stay.
"""

import json

import pandas as pd

from factors.sources import yf
from factors.sources.listings import download, history, share_check

TWSE = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
TPEX = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O"
TDR = "91"


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")


def _date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.astype(str).str.strip(), format="%Y%m%d", errors="coerce")


def parse(twse: bytes, tpex: bytes) -> pd.DataFrame:
    a = pd.DataFrame(json.loads(twse))
    a = a[a["產業別"].ne(TDR)]
    b = pd.DataFrame(json.loads(tpex))
    frames = [
        pd.DataFrame({
            "local_code": a["公司代號"].str.strip(), "name": a["公司簡稱"], "board": "TWSE", "suffix": ".TW",
            "industry": a["產業別"], "shares": _num(a["已發行普通股數或TDR原股發行股數"]),
            "domicile": a["外國企業註冊地國"].str.strip("－ "), "listed": _date(a["上市日期"]),
        }),
        pd.DataFrame({
            "local_code": b["SecuritiesCompanyCode"].str.strip(), "name": b["CompanyAbbreviation"], "board": "TPEx",
            "suffix": ".TWO", "industry": b["SecuritiesIndustryCode"], "shares": _num(b["IssueShares"]),
            "domicile": b["Registration"].str.strip("－ "), "listed": _date(b["DateOfListing"]),
        }),
    ]
    df = pd.concat(frames, ignore_index=True)
    df.insert(0, "symbol", df.pop("local_code") + df.pop("suffix"))
    df.insert(2, "local_code", df["symbol"].str.split(".").str[0])
    df.insert(4, "currency", "TWD")
    return df.sort_values("symbol").reset_index(drop=True)


def universe() -> pd.DataFrame:
    return parse(download(TWSE, "twse.json"), download(TPEX, "tpex.json"))


def load_tw(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """Every pair of TWSE and TPEx copies downloaded the same day, one row per (symbol, day),
    with exchange (the board), asof, source and listed (the listing date on the current board). A
    replay (`asof`) downloads nothing."""
    if asof is None:
        universe()
    tpex = dict(history("tpex.json"))
    return pd.concat([parse(path.read_bytes(), tpex[day].read_bytes()).assign(exchange=lambda d: d["board"], asof=day, source="twse")
                      for day, path in history("twse.json") if day in tpex], ignore_index=True)


def me_check(me: pd.DataFrame, listings: pd.DataFrame, junes: list) -> str:
    """Yahoo's latest share count against the issued common shares in the latest exchange lists."""
    ref = listings[listings["asof"] == listings["asof"].max()].set_index("symbol")["shares"]
    raw = yf.load_shares(ref.index).sort_values("date").groupby("symbol")["shares"].last()
    return "\n".join(share_check(raw, ref, me.ffill(limit=5).iloc[-1], "the issued common shares in the "
                                  f"TWSE and TPEx lists of {listings['asof'].max():%Y-%m-%d}")) + "\n"
