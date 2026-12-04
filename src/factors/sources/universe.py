"""US common-stock universe from the NASDAQ Trader symbol directory.

Every copy downloaded so far, each under its download date, plus Wayback snapshots about
monthly since June 2024, so stocks delisted since are still counted (they mostly have no
Yahoo data, which is the point of counting them) and each date can be given the listing as
it stood then. The NASDAQ screener adds HQ country and industry, used to approximate CRSP
share codes 10/11 (drop foreign companies and REITs).
"""

import io
import json
import re

import numpy as np
import pandas as pd

from factors.cache import download
from factors.sources import kf, listings as dated

TRADER = "https://www.nasdaqtrader.com/dynamic/SymDir/{name}.txt"
WAYBACK = "http://web.archive.org/web/{ts}id_/https://www.nasdaqtrader.com/dynamic/SymDir/{name}.txt"
SCREENER = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"

# Wayback snapshots, about one a month where the CDX listing has one. NYSE's file has none
# between June 2024 and October 2025, so June 2025 reads NYSE labels a year old.
SNAPSHOTS = {
    "nasdaqlisted": ["20240624095840", "20250327064351", "20250821114518", "20251016061202", "20251128165223",
                     "20260211020916", "20260414212652", "20260611001021", "20260916174142", "20261118120356"],
    "otherlisted": ["20240616074635", "20251007085648", "20260211020916", "20260414212652", "20260916174142",
                    "20261118120356"],
}

# CRSP exchange codes 1-3: NYSE, NYSE American, NASDAQ. NYSE Arca, Cboe and IEX are out.
EXCHANGES = {"N": "NYSE", "A": "AMEX"}

NOT_COMMON = re.compile(
    r"warrant|\brights?\b|\bunits?\b|preferred|preference|\bpfd\b|depositar|depositor|\bADS\b|\bADRs?\b"
    r"|\bnotes?\b|debenture|\bfund\b|\bETF\b|\bETN\b|exchange[- ]traded|partnership|\bL\.?P\.?\b"
    r"|\bacquisitions?\b|\bSPAC\b|registry shares|when[- ]issued"
    # closed-end funds, BDCs, royalty and REIT trusts (CRSP shrcd 14, 18, 7x), structured products:
    # "Trust" as the entity's own type, not a bank's name (Northern Trust Corporation stays)
    r"|\bBDC\b|municipal|tax[- ]free|\bSTRATS\b|\bCorTS\b|synthetic fixed|structured products|capital trust"
    r"|mortgage bonds|\bREIT\b|real estate investment trust|beneficial interest"
    r"|\btrust\b,?(?: inc\.?)?(?: \(the\))?(?: -)?(?: common (?:stock|shares).*)?(?: \(DE\))?$",
    re.I,
)
# Where the screener gives no country (blank, or the symbol has left it), the security's name
# can tell a foreign issuer: "Ordinary Shares", a plc, N.V., S.A. (not U.S.A., SKX), AG, Ltd and
# voting-share classes are foreign (BAM, FTI, ONON). "Common Shares" decides nothing: most such
# names are Canadian, but US filers use it too (ACHV, EFSH).
FOREIGN_NAME = re.compile(
    r"ordinary share|\bplc\b|\bN\.?V\.?\b|(?<![.\w])S\.A\.?|\bAG\b|\bSE\b|\bLtd\.?|\bLimited\b|voting shares",
    re.I,
)


def _get(url: str, dest: str, offline: bool = False) -> str:
    return download(url, dest, offline).read_text()


def _parse(text: str, name: str, asof: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), sep="|", dtype=str, keep_default_na=False)
    df = df[~df.iloc[:, 0].str.startswith("File Creation Time")]
    if name == "nasdaqlisted":
        df = df.rename(columns={"Symbol": "raw"}).assign(exchange="NASDAQ")
    else:
        df = df.rename(columns={"ACT Symbol": "raw"})
        df = df[df["Exchange"].isin(EXCHANGES)].assign(exchange=lambda d: d["Exchange"].map(EXCHANGES))
    df = df[(df["ETF"] == "N") & (df["Test Issue"] == "N")]
    df = df[df["raw"].str.fullmatch(r"[A-Z]+(\.[A-Z])?") & ~df["Security Name"].str.contains(NOT_COMMON)]
    return pd.DataFrame({
        "symbol": df["raw"].str.replace(".", "-"),  # Yahoo spells BRK.B as BRK-B
        "name": df["Security Name"],
        "exchange": df["exchange"],
        "asof": pd.Timestamp(asof[:8]),
        "source": name,
    })


def _screener_rows() -> list[dict]:
    dated.download(SCREENER, "screener.json")
    return json.loads(dated.history("screener.json")[-1][1].read_text())["data"]["rows"]


def _screener(path) -> pd.DataFrame:
    df = pd.DataFrame(json.loads(path.read_text())["data"]["rows"])[["symbol", "country", "industry", "marketCap"]]
    df["symbol"] = df["symbol"].str.strip().str.replace("/", "-").str.replace(".", "-")
    df["marketCap"] = pd.to_numeric(df["marketCap"], errors="coerce")
    return df.drop_duplicates("symbol")


def _common(d: pd.DataFrame) -> pd.Series:
    """Rows that approximate CRSP share codes 10/11, from today's screener country, industry and
    market cap where it has the symbol, else from the security's name."""
    known = d["country"].fillna("").ne("")
    # ponytail: HQ country stands in for country of incorporation (CRSP shrcd 12)
    foreign = (known & d["country"].ne("United States")) | (~known & d["name"].str.contains(FOREIGN_NAME))
    reit = d["industry"].eq("Real Estate Investment Trusts")  # CRSP shrcd 18
    trust = d["industry"].eq("Trusts Except Educational Religious and Charitable")  # closed-end funds
    # SPACs (SIC 6770): pre-IPO total assets of a few thousand dollars send asset growth to 10^6
    # (CEPF). The screener files them as Blank Checks, or, before it classifies them, like
    # closed-end funds, gives them no industry and a market cap of exactly 0 (CEPV, ALOV, PDCC).
    # A company with an industry keeps its place whatever its market cap (VESI).
    spac = d["industry"].eq("Blank Checks") | (d["marketCap"].eq(0) & d["industry"].fillna("").eq(""))
    return ~foreign & ~reit & ~trust & ~spac


def _with_screener(listings: pd.DataFrame, copies: list) -> pd.DataFrame:
    """The common stocks of each snapshot, judged by the screener copy dated on or before it, or
    by the first copy for a snapshot older than every copy: what a snapshot keeps never changes
    when a later screener reclassifies a stock."""
    days = pd.DatetimeIndex([d for d, _ in copies])
    pick = listings["asof"].map(lambda a: days[days <= a].max() if (days <= a).any() else days[0])
    path = dict(copies)
    out = pd.concat([rows.merge(_screener(path[day]), on="symbol", how="left") for day, rows in listings.groupby(pick)], ignore_index=True)
    out = out[_common(out)].drop(columns="marketCap").sort_values(["asof", "source"], kind="stable")
    return out.fillna({"country": "", "industry": ""}).reset_index(drop=True)


def load_us(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per (symbol, snapshot). Columns: symbol, name, exchange, asof, source, country, industry.
    A live night downloads today's copies first; a replay (`asof`) reads only those kept."""
    frames = []
    for name in ("nasdaqlisted", "otherlisted"):
        if asof is None:
            dated.download(TRADER.format(name=name), f"{name}.txt")
        frames += [_parse(path.read_text(), name, f"{day:%Y%m%d}") for day, path in dated.history(f"{name}.txt")]
        for ts in SNAPSHOTS[name]:
            frames.append(_parse(_get(WAYBACK.format(ts=ts, name=name), f"{name}-{ts}.txt", asof is not None), name, ts))
    if asof is None:
        dated.download(SCREENER, "screener.json")
    return _with_screener(pd.concat(frames, ignore_index=True), dated.history("screener.json"))


def screener_note(listings: pd.DataFrame) -> str:
    """Which screener copies judge which snapshots."""
    days = [d for d, _ in dated.history("screener.json")]
    return (f"Country, industry and SPAC flags come from the NASDAQ screener copy dated on or before each snapshot: "
            f"{len(days)} copies, {days[0]:%Y-%m-%d} to {days[-1]:%Y-%m-%d}; snapshots before {days[0]:%Y-%m-%d} (back to "
            f"{listings['asof'].min():%Y-%m-%d}) take the first. A symbol a copy lacks is judged by its security name.")


def exchange_at(listings: pd.DataFrame, date: pd.Timestamp) -> pd.Series:
    """The listing as it stood on `date`: the symbols in each source file's latest snapshot
    dated on or before it, with their exchange (a symbol in two files takes the later one)."""
    known = listings[listings["asof"] <= date]
    latest = known["asof"] == known.groupby("source")["asof"].transform("max")
    rows = known[latest].sort_values("asof", kind="stable").drop_duplicates("symbol", keep="last")
    return rows.set_index("symbol")["exchange"].sort_index()


def me_check(me: pd.DataFrame, listings: pd.DataFrame, junes: list[pd.Timestamp]) -> str:
    """Our ME against outside numbers: today's NASDAQ screener market cap per stock (a split
    or share-class error shows as a ratio far from 1), big listed names Yahoo never priced
    (V and XOM were once lost to throttling), and KF's NYSE ME percentiles each June."""
    rows = _screener_rows()
    cap = pd.Series({r["symbol"].strip().replace("/", "-"): float(r["marketCap"] or "nan") for r in rows})
    last = me.ffill(limit=5).iloc[-1]
    ratio = (last / cap.reindex(last.index)).replace([np.inf, 0], np.nan).dropna()
    weight = last.reindex(ratio.index)
    within = ratio.between(0.8, 1.25)
    unpriced = cap.reindex(sorted(set(listings["symbol"]) - set(me.columns))).dropna().sort_values()
    lines = ["", screener_note(listings), f"\nME check on {me.index[-1]:%Y-%m-%d} against the NASDAQ screener market cap: "
             f"{within.sum()} of {len(ratio)} stocks within 0.8-1.25x, holding {weight[within].sum() / weight.sum():.1%} "
             f"of our ME. Outside, largest by our ME: "
             + ", ".join(f"{s} {ratio[s]:.2f}x" for s in weight[~within].sort_values().index[-8:]),
             "", "Listed today above $10B with no Yahoo prices: "
             + (", ".join(f"{s} ${v / 1e9:.0f}B" for s, v in unpriced[unpriced > 1e10].items()) or "none"), "",
             "| June | NYSE stocks with ME, ours / KF | 30th $M | median $M | 70th $M | 80th $M (vwc cap) |", "|---|---|---|---|---|---|"]
    kfme = kf.breakpoints("ME_Breakpoints")
    for f in junes:
        nyse = me.loc[f].dropna()
        nyse = nyse[exchange_at(listings, f).reindex(nyse.index).eq("NYSE").to_numpy()]
        k = kfme.loc[f"{f:%Y%m}"]
        lines.append(f"| {f:%Y} | {len(nyse)} / {k['n']:.0f} | " + " | ".join(
            f"{nyse.quantile(q / 100) / 1e6:,.0f} / {k[q]:,.0f}" for q in (30, 50, 70, 80)) + " |")
    return "\n".join(lines) + "\n"
