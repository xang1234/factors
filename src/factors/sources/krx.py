"""Korean ordinary shares from KRX KIND's listed-company list.

KIND lists companies, not securities, so preferred shares, ETFs, ETNs and ELWs are never in it.
stock-screener reads KRX through pykrx (backend/app/services/kr_market_data_service.py), but
pykrx 1.2 needs a KRX member login (KRX_ID, KRX_PW) for every data.krx.co.kr call, which answers
LOGOUT without one. KIND needs none. It gives no shares or market cap, but does give industry
and the fiscal year-end month.

KOSPI and KOSDAQ only; KONEX is out. Drops SPACs, REITs, and the trust and collective investment
vehicles (infrastructure and ship funds). Foreign companies, whose primary listing is here, stay.
"""

import io
import json
import re

import numpy as np
import pandas as pd

from factors.sources import yf
from factors.sources.listings import download, history, share_check

URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"
NAVER = "https://m.stock.naver.com/api/stock/{code}/{kind}"
BOARDS = {"유가": ("KOSPI", ".KS"), "코스닥": ("KOSDAQ", ".KQ")}
SPAC = r"스팩|기업인수목적"
REIT = r"(?<!메)리츠"  # 메리츠 (Meritz) is a financial group, not a REIT
FUNDS = "신탁업 및 집합투자업"  # REITs, infrastructure and ship investment companies


def parse(raw: bytes) -> pd.DataFrame:
    df = pd.read_html(io.StringIO(raw.decode("cp949")), converters={"종목코드": str})[0]
    keep = (
        df["시장구분"].isin(BOARDS)
        & ~df["회사명"].str.contains(SPAC)
        & ~df["회사명"].str.contains(REIT)
        & df["업종"].ne(FUNDS)
    )
    df = df[keep]
    board = df["시장구분"].map(lambda m: BOARDS[m][0])
    suffix = df["시장구분"].map(lambda m: BOARDS[m][1])
    return pd.DataFrame({
        "symbol": df["종목코드"] + suffix,
        "name": df["회사명"],
        "local_code": df["종목코드"],
        "board": board,
        "currency": "KRW",
        "industry": df["업종"],
        "fye_month": df["결산월"].str[:2].astype(int),
        "region": df["지역"],
        "listed": pd.to_datetime(df["상장일"]),
    }).sort_values("symbol").reset_index(drop=True)


def universe() -> pd.DataFrame:
    return parse(download(URL, "kind.html"))


def load_kr(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """Every KIND copy downloaded so far, one row per (symbol, copy), with exchange (the board),
    asof (the download day), source and listed (KIND's listing date, on the current board). A
    replay (`asof`) downloads nothing."""
    if asof is None:
        universe()
    return pd.concat([parse(path.read_bytes()).assign(exchange=lambda d: d["board"], asof=day, source="kind")
                      for day, path in history("kind.html")], ignore_index=True)


def _won(text: str) -> float:
    """Naver's '1,117조 2,238억' (trillions and hundred millions of won) in won."""
    jo, eok = re.fullmatch(r"(?:([\d,.]+)조)?\s*(?:([\d,.]+)억)?\s*", text).groups()
    return sum(float(v.replace(",", "")) * unit for v, unit in ((jo, 1e12), (eok, 1e8)) if v)


def naver_shares(code: str) -> float:
    """Listed shares by KRX's count, as Naver's market value (listed shares times the price, to
    the nearest 100 million won) over the price it was taken at."""
    info = json.loads(download(NAVER.format(code=code, kind="integration"), f"naver/{code}.json"))
    basic = json.loads(download(NAVER.format(code=code, kind="basic"), f"naver/{code}-basic.json"))
    value = next(x["value"] for x in info["totalInfos"] if x["code"] == "marketValue")
    return _won(value) / float(basic["closePrice"].replace(",", ""))


def me_check(me: pd.DataFrame, listings: pd.DataFrame, junes: list) -> str:
    """Yahoo's share counts against KRX's, on 50 stocks at evenly spaced ranks of our latest ME.
    KRX's own data now needs a member login, so KRX's count comes through Naver."""
    last = me.ffill(limit=5).iloc[-1].dropna().sort_values(ascending=False)
    sample = last.index[np.linspace(0, len(last) - 1, 50).round().astype(int)]
    ref = pd.Series({s: naver_shares(s.split(".")[0]) for s in sample})
    raw = yf.load_shares(sample).sort_values("date").groupby("symbol")["shares"].last()
    return "\n".join(share_check(raw, ref, last, f"KRX's listed shares (Naver market value over price), on {len(sample)} "
                                  "stocks at evenly spaced ranks of our latest ME")) + "\n"
