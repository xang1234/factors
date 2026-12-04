"""Yahoo coverage probe for a new market: `python -m factors.probe HK SG KR TW`.

Yahoo's batch quote gives every listed symbol's market cap and statement currency in a few
requests. Then 50 symbols spread across market-cap ranks go through the engine's own price and
statement fetchers, at about 1 request a second, and data/probes/<market>.md (private) reports what
Yahoo has for them.
"""

import sys
import time

import numpy as np
import pandas as pd
from yfinance.data import YfData

from factors.cache import CACHE, ROOT, write_atomic
from factors.sources import hkex, krx, sgx, twse, yf

MARKETS = {"HK": (hkex, "HKD"), "SG": (sgx, "SGD"), "KR": (krx, "KRW"), "TW": (twse, "TWD")}
QUOTE = "https://query1.finance.yahoo.com/v7/finance/quote?fields=marketCap,currency,financialCurrency,sharesOutstanding,quoteType,regularMarketPrice&symbols="
FIELDS = [
    "StockholdersEquity", "CommonStockEquity", "TotalAssets", "TotalRevenue", "CostOfRevenue",
    "SellingGeneralAndAdministration", "InterestExpense", "InterestExpenseNonOperating",
    "NormalizedEBITDA", "EBITDA", "PretaxIncome",
]
SAMPLE = 50
FY = 2025  # the June 2026 formation reads fiscal years ending in 2025, and 2024 for investment


def quotes(market: str, symbols: list[str]) -> pd.DataFrame:
    path = CACHE / "quotes" / f"{market}-{pd.Timestamp.now():%Y%m%d}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    data, throttle, rows = YfData(), yf._Throttle(1.0), []
    for i in range(0, len(symbols), 100):
        chunk = symbols[i : i + 100]
        for attempt in range(4):  # Yahoo answers an empty result while it throttles
            j = yf._get_json(data, QUOTE + ",".join(chunk), throttle)
            got = ((j or {}).get("quoteResponse") or {}).get("result") or []
            if got:
                break
            time.sleep(30 * 2**attempt)
        rows += got
        print(f"{market} quotes: {min(i + 100, len(symbols))}/{len(symbols)}", flush=True)
    cols = ["symbol", "quoteType", "currency", "financialCurrency", "marketCap", "sharesOutstanding", "regularMarketPrice"]
    df = pd.DataFrame(rows).reindex(columns=cols)
    write_atomic(path, df)
    return df


def fx_to(local: str, currencies) -> dict[str, float]:
    """Spot rate from each currency to `local`, for adding up market caps quoted in other currencies."""
    pairs = [f"{c}{local}=X" for c in set(currencies) - {local, None} if isinstance(c, str)]
    rates = {local: 1.0}
    if pairs:
        q = quotes(f"fx-{local}", pairs)
        rates |= {s[:3]: p for s, p in zip(q["symbol"], q["regularMarketPrice"])}
    return rates


def _table(df: pd.DataFrame) -> str:
    head = "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns) + "\n"
    return head + "".join("| " + " | ".join(map(str, r)) + " |\n" for r in df.itertuples(index=False))


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d:.0%})" if d else "0/0"


def probe(market: str) -> None:
    module, local = MARKETS[market]
    u = module.universe()
    q = quotes(market, u["symbol"].tolist()).drop_duplicates("symbol")
    u = u.merge(q, on="symbol", how="left", suffixes=("", "_yahoo"))
    rates = fx_to(local, u["currency_yahoo"].dropna())
    u["me"] = u["marketCap"] * u["currency_yahoo"].map(rates)
    total_me = u["me"].sum()

    ranked = u[u["me"] > 0].sort_values("me", ascending=False).reset_index(drop=True)
    picks = np.unique(np.linspace(0, len(ranked) - 1, SAMPLE).round().astype(int))
    sample = ranked.loc[picks].reset_index(drop=True)
    sample["rank"] = picks + 1
    syms = sample["symbol"].tolist()

    yf.fetch_prices(syms, through=yf.settled(yf.FX_SESSION), batch=5, pause=5.0)  # bars through yesterday, UTC
    yf.fetch_statements(syms, ("shares", kind := yf.statements_kind(pd.Timestamp.now(), market)), workers=1, per_second=1.0)
    prices = yf.load_prices(syms).groupby("symbol")["date"].agg(["min", "count"])
    shares = yf.load_shares(syms).groupby("symbol")["date"].agg(["min", "count"])
    st = yf._load(kind, syms, ["item", "fye", "currency", "value"])  # what was fetched, complete or not
    st["fy"] = st["fye"].dt.year
    n = len(syms)

    by_board = u.groupby("board").agg(
        listed=("symbol", "size"),
        on_yahoo=("quoteType", lambda s: s.eq("EQUITY").sum()),
        with_market_cap=("me", lambda s: (s > 0).sum()),
        me_share=("me", lambda s: f"{s.sum() / total_me:.1%}"),
    ).reset_index()

    since_2020 = prices["min"].le("2020-01-31")
    listed_later = sample.set_index("symbol")["listed"].gt("2020-01-31") if "listed" in sample else None
    coverage = [
        ("daily prices, any", _pct(len(prices), n)),
        ("daily prices from January 2020", _pct(int(since_2020.sum()), n)),
        ("shares outstanding series", _pct(len(shares), n)),
        ("shares series from 2020", _pct(int(shares["min"].le("2020-12-31").sum()), n)),
        ("annual statements, any year", _pct(st["symbol"].nunique(), n)),
    ]
    if listed_later is not None:
        coverage.insert(2, ("listed after January 2020, per exchange", _pct(int(listed_later.sum()), n)))
    for fy in range(FY - 5, FY + 1):
        coverage.append((f"statements for FY{fy}", _pct(st.loc[st["fy"].eq(fy), "symbol"].nunique(), n)))
    for f in FIELDS:
        for fy in (FY, FY - 1):
            has = st[st["item"].eq(f) & st["fy"].eq(fy)]["symbol"].nunique()
            coverage.append((f"{f} FY{fy}", _pct(has, n)))

    # Statement currency: per symbol, the currency of its latest TotalAssets row
    ta = st[st["item"].eq("TotalAssets")].sort_values("fye").drop_duplicates("symbol", keep="last")
    sample = sample.merge(ta[["symbol", "currency"]].rename(columns={"currency": "statement_currency"}), on="symbol", how="left")
    sample["me_share"] = (sample["me"] / total_me).map("{:.2%}".format)

    mism = u[u["financialCurrency"].notna() & u["financialCurrency"].ne(u["currency_yahoo"])]
    mism_by_cur = mism.groupby("financialCurrency").agg(stocks=("symbol", "size"), me_share=("me", lambda s: f"{s.sum() / total_me:.1%}")).reset_index()
    mism_top = mism.sort_values("me", ascending=False).head(25)
    no_fin_cur = int((u["quoteType"].eq("EQUITY") & u["financialCurrency"].isna()).sum())

    gaps = []
    for s in syms:
        have = set(st.loc[st["symbol"].eq(s) & st["fy"].eq(FY), "item"])
        miss = [f for f in ("StockholdersEquity", "TotalAssets", "TotalRevenue", "NormalizedEBITDA") if f not in have]
        if miss:
            gaps.append((s, sample.set_index("symbol").loc[s, "name"], ", ".join(miss)))

    lines = [
        f"# {market} Yahoo coverage probe",
        "",
        f"Run {pd.Timestamp.now():%Y-%m-%d} by `python -m factors.probe {market}`. Universe from `{module.__name__}`; "
        f"market caps, currencies and Yahoo presence from Yahoo's batch quote for every listed symbol. "
        f"ME here is Yahoo's current market cap in {local}.",
        "",
        "## Listed ordinary shares by board",
        "",
        _table(by_board),
        f"Total: {len(u)} listed, {int(u['quoteType'].eq('EQUITY').sum())} on Yahoo as equities, "
        f"{int((u['me'] > 0).sum())} with a market cap. Total ME {total_me:,.0f} {local}.",
        "",
        "## Sample",
        "",
        f"{n} stocks at evenly spaced market-cap ranks among {len(ranked)}, so the sample spans the size range. "
        f"They hold {sample['me'].sum() / total_me:.1%} of the market's ME.",
        "",
        "## Coverage in the sample",
        "",
        _table(pd.DataFrame(coverage, columns=["item", "stocks"])),
        f"Median first price date: {prices['min'].median():%Y-%m-%d}. Median shares-series points: {shares['count'].median():.0f}.",
        "",
        "## Currencies",
        "",
        f"Across all listed stocks, Yahoo's statement currency differs from the price currency for {len(mism)} stocks "
        f"holding {mism['me'].sum() / total_me:.1%} of ME. {no_fin_cur} equities have no statement currency on Yahoo.",
        "",
        _table(mism_by_cur) if len(mism) else "None.\n",
        "Largest by ME:",
        "",
        _table(mism_top[["symbol", "name", "currency_yahoo", "financialCurrency"]].assign(me_share=(mism_top["me"] / total_me).map("{:.2%}".format))) if len(mism) else "None.\n",
        "Sample, price currency against the currency of the latest TotalAssets row:",
        "",
        _table(sample[["rank", "symbol", "name", "board", "me_share", "currency_yahoo", "statement_currency"]]),
        f"## Sample stocks missing a core FY{FY} item",
        "",
        _table(pd.DataFrame(gaps, columns=["symbol", "name", "missing"])) if gaps else "None.\n",
    ]
    if "shares" in u:
        r = (sample.set_index("symbol")["sharesOutstanding"] / u.set_index("symbol")["shares"]).dropna()
        r = r[np.isfinite(r) & (r > 0)]
        lines += [
            "## Exchange shares against Yahoo shares",
            "",
            f"Yahoo sharesOutstanding over the exchange's issued common shares, in the sample: median {r.median():.3f}, "
            f"{int(((r - 1).abs() < 0.02).sum())} of {len(r)} within 2%.",
            "",
        ]
    out = ROOT / "data" / "probes" / f"{market}.md"  # names stocks with Yahoo's figures: never published
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines))
    print(f"wrote {out}", flush=True)


if __name__ == "__main__":
    for m in sys.argv[1:] or MARKETS:
        probe(m)
