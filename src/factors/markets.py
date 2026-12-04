"""MARKETS: everything that differs between markets, so engine code never branches on a name.

Breakpoint rules take the formation cross-section (indexed by symbol, with me, exchange and,
for char breakpoints, size).
"""

from dataclasses import dataclass, field
from functools import partial
from typing import Callable

import pandas as pd

from factors.schedule import SESSIONS
from factors.sources import boj, bok, cbc, hkex, hkma, jpx, kf, krx, listings, mas, quotes, sgx, twrev, twse, universe

Rows = pd.DataFrame


@dataclass(frozen=True)
class Market:
    name: str
    currency: str  # of prices, ME and fundamentals
    # (replayed night's run or None) -> listings: symbol, exchange, asof, source (the file each snapshot is a
    # copy of); a live night downloads today's copies first, a replay reads only those kept
    universe: Callable[[pd.Timestamp | None], Rows]
    exchange_at: Callable[[Rows, pd.Timestamp], pd.Series]  # symbol -> exchange on a date
    size_cut: Callable[[Rows], float]  # ME at or below which a stock is small
    char_breakpoint_stocks: Callable[[Rows], pd.Series]  # mask: stocks that set 30/70 cuts
    local_rf: Callable[[pd.DatetimeIndex, pd.Timestamp | None], pd.Series]  # (days, replayed night) -> daily RF in `currency`, decimal
    local_rf_source: str  # for the CSV preamble
    benchmarks: list[tuple[str, str, str]]  # (our factor, source, file:column), all USD
    me_check: Callable[[pd.DataFrame, Rows, list], str]  # (ME panel, listings, Junes) -> coverage.md lines
    # (time zone, local close): its nights are dated by its own calendar, and a fetch keeps a
    # day's bars only once its session closed (yf.settled)
    session: tuple[str, str]
    kf_breakpoints: dict[str, tuple[str, int]] = field(default_factory=dict)  # sort -> (KF file, divisor into our units)
    convert_statements: bool = True  # statements in another currency: convert at the fiscal year-end rate, or drop
    # mask: stocks whose 80th percentile ME, in USD, caps vwc weights in every market (JKP's
    # NYSE p80). Only the US has them; its build writes the daily cap for the others.
    cap_stocks: Callable[[Rows], pd.Series] | None = None
    validation_note: str = ""  # what a reader of validation.md needs to know about a gap, Markdown
    # (symbols, asof) -> quote snapshots fetched by asof (asof, symbol, listed, company) of lines
    # whose company may have shares beyond them, which Yahoo's share series counts (an H share's
    # A shares): weights on the line's, B/M on the company's
    other_lines: Callable[[list[str], pd.Timestamp | None], pd.DataFrame] | None = None
    revenue: Callable[[pd.Timestamp | None], pd.DataFrame] | None = None  # point-in-time monthly revenue (twrev's shape), for TW_REVMOM; a replay downloads nothing


def _nyse(d: Rows) -> pd.Series:
    return d["exchange"].eq("NYSE")


def top90_cut(d: Rows) -> float:
    """Fama-French international size rule: big stocks hold the top 90% of the market's ME, so
    the cut is the largest ME among the smallest stocks that together hold 10%."""
    me = d["me"].sort_values()
    return me[me.cumsum() <= 0.1 * me.sum()].max()


def _big(d: Rows) -> pd.Series:
    return d["size"].eq("B")


def _aqr(country: str) -> list[tuple[str, str, str]]:
    return [(f, "aqr", f"{a}:{country}") for f, a in (
        ("Mkt-RF", "MKT"), ("SMB", "SMB"), ("HML", "HML_FF"), ("UMD", "UMD"), ("HML_DEVIL", "HML_DEVIL"), ("BAB", "BAB"))]


def _hk_sg(asof: pd.Timestamp | None = None) -> Rows:
    """Hong Kong's and Singapore's listings, each line with its home market, whose sessions clean it (panel.build)."""
    return pd.concat([hkex.load_hk(asof).assign(home="HK"), sgx.load_sg(asof).assign(home="SG")], ignore_index=True)


_FF5 = "F-F_Research_Data_5_Factors_2x3_daily"
_JP5 = "Japan_5_Factors_Daily"
_APXJ5 = "Asia_Pacific_ex_Japan_5_Factors_Daily"


def _jkp(country: str) -> list[tuple[str, str, str]]:
    """JKP's nearest factor to each of ours (PLAN.md). be_me divides by the latest month-end ME,
    as HML_DEVIL does, so it serves HML and HML_DEVIL."""
    pairs = [("Mkt-RF", "mkt"), ("SMB", "market_equity"), ("HML", "be_me"), ("RMW", "ope_be"), ("CMA", "at_gr1"),
             ("UMD", "ret_12_1"), ("STR", "ret_1_0"), ("HML_DEVIL", "be_me"), ("BAB", "betabab_1260d")]
    return [(f, "jkp", f"{country}:{j}") for f, j in pairs]


# Ken French's Emerging Markets factors, monthly only, pool 24 countries: a loose check
_EMERGING = [*((f, "kf", f"Emerging_5_Factors:{f}") for f in ("Mkt-RF", "SMB", "HML", "RMW", "CMA")),
             ("UMD", "kf", "Emerging_MOM_Factor:WML")]

MARKETS = {
    "US": Market(
        name="US",
        session=SESSIONS["US"],
        currency="USD",
        universe=universe.load_us,
        exchange_at=universe.exchange_at,
        size_cut=lambda d: d.loc[_nyse(d), "me"].median(),
        char_breakpoint_stocks=_nyse,
        cap_stocks=_nyse,
        # a US listing that reports in another currency is a foreign filer (Canada Goose, Birkenstock),
        # outside CRSP share codes 10 and 11; the screener's blank country lets 49 of them in
        convert_statements=False,
        local_rf=kf.us_rf,
        local_rf_source="Ken French's daily RF",
        benchmarks=[
            *((f, "kf", f"{_FF5}:{f}") for f in ("Mkt-RF", "SMB", "HML", "RMW", "CMA")),
            ("UMD", "kf", "F-F_Momentum_Factor_daily:Mom"),
            ("STR", "kf", "F-F_ST_Reversal_Factor_daily:ST_Rev"),
            ("HML_DEVIL", "aqr", "HML_DEVIL:USA"),
            ("BAB", "aqr", "BAB:USA"),
        ],
        me_check=universe.me_check,
        kf_breakpoints={
            "BM": ("BE-ME_Breakpoints", 1),
            "OP": ("OP_Breakpoints", 100),
            "INV": ("INV_Breakpoints", 100),
            "PRIOR": ("Prior_2-12_Breakpoints", 100),
        },
    ),
    "JP": Market(
        name="JP",
        session=SESSIONS["JP"],
        currency="JPY",
        universe=jpx.load_jp,
        exchange_at=universe.exchange_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=boj.daily_rf,
        local_rf_source="the Bank of Japan's uncollateralized overnight call rate, accrued per calendar day",
        benchmarks=[
            *((f, "kf", f"{_JP5}:{f}") for f in ("Mkt-RF", "SMB", "HML", "RMW", "CMA")),
            ("UMD", "kf", "Japan_Mom_Factor_Daily:WML"),
            ("Mkt-RF", "aqr", "MKT:JPN"),
            ("SMB", "aqr", "SMB:JPN"),
            ("HML", "aqr", "HML_FF:JPN"),
            ("UMD", "aqr", "UMD:JPN"),
            ("HML_DEVIL", "aqr", "HML_DEVIL:JPN"),
            ("BAB", "aqr", "BAB:JPN"),
        ],
        me_check=jpx.me_check,
        validation_note=(
            "Kioxia (285A.T) explains almost all of HML's gap to KF. Yahoo's book equity for its fiscal year to "
            "March 2024, the year before its December 2024 IPO, puts it in big value in June 2025, and it "
            "multiplied many times over from July 2025 to September 2026. KF's "
            "HML behaves as if Worldscope's figures put it elsewhere. Without it, HML's mean gap is +0.22% a year "
            "instead of +9.30%, its daily correlation 0.982 instead of 0.948, and CMA's 0.828 instead of 0.750 "
            "(measured on the frozen formations, dropping its rows). It stays in: its book equity is its filing's, "
            "and leaving a stock out to match a benchmark would fit the benchmark, not the rule."),
    ),
    "HK": Market(
        name="HK",
        session=SESSIONS["HK"],
        currency="HKD",
        universe=hkex.load_hk,
        exchange_at=universe.exchange_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=hkma.daily_rf,
        local_rf_source="the HKMA's overnight HIBOR, accrued per calendar day",
        benchmarks=_aqr("HKG"),
        me_check=partial(quotes.me_check, currency="HKD", market="HK"),
        other_lines=partial(quotes.other_lines, market="HK"),
    ),
    "SG": Market(
        name="SG",
        session=SESSIONS["SG"],
        currency="SGD",
        universe=sgx.load_sg,
        exchange_at=universe.exchange_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=mas.daily_rf,
        local_rf_source="MAS's SORA, accrued per calendar day",
        benchmarks=_aqr("SGP"),
        me_check=partial(quotes.me_check, currency="SGD", market="SG"),
        other_lines=partial(quotes.other_lines, market="SG"),
    ),
    # A loose check of HK and SG pooled, one set of breakpoints in USD, against Ken French's
    # Asia Pacific ex Japan, which also holds Australia and New Zealand.
    "HKSG": Market(
        name="HKSG",
        session=SESSIONS["HKSG"],
        currency="USD",
        universe=_hk_sg,
        exchange_at=universe.exchange_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=kf.us_rf,
        local_rf_source="Ken French's daily RF",
        benchmarks=[
            *((f, "kf", f"{_APXJ5}:{f}") for f in ("Mkt-RF", "SMB", "HML", "RMW", "CMA")),
            ("UMD", "kf", "Asia_Pacific_ex_Japan_Mom_Factor_Daily:WML"),
        ],
        me_check=partial(quotes.me_check, currency="USD", market="HKSG"),
        other_lines=partial(quotes.other_lines, market="HKSG"),
    ),
    "KR": Market(
        name="KR",
        session=SESSIONS["KR"],
        currency="KRW",
        universe=krx.load_kr,
        exchange_at=listings.listed_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=bok.daily_rf,
        local_rf_source=bok.SOURCE,
        benchmarks=[*_jkp("kor"), *_EMERGING],
        me_check=krx.me_check,
    ),
    "TW": Market(
        name="TW",
        session=SESSIONS["TW"],
        currency="TWD",
        universe=twse.load_tw,
        exchange_at=listings.listed_at,
        size_cut=top90_cut,
        char_breakpoint_stocks=_big,
        local_rf=cbc.daily_rf,
        local_rf_source="the central bank's weighted average interbank overnight call-loan rate, accrued per calendar day",
        benchmarks=[*_jkp("twn"), *_EMERGING],
        me_check=twse.me_check,
        revenue=twrev.history,
    ),
}
