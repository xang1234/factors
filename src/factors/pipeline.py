"""build(market): fetch cache -> panel -> ledger -> frozen formations -> appended Ken French CSVs.

Each run is one night. It seals into the ledger the days the cache now settles (every day up to
the one before the latest), freezes the formations those days make due, and appends the factor
rows they complete. Nothing it published before changes: a later value for a published day goes
to corrections.csv. The first run, on an empty store, is the research backfill.
"""

import functools
import re
from pathlib import Path

import numpy as np
import pandas as pd

from factors import cache, formation, ledger, output, panel as panels, returns, schedule
from factors.cache import ROOT, write_atomic
from factors.issuers import Issuers, copy as _copy, issuers, stem as _stem
from factors.markets import Market
from factors.sources import kf, yf

FIRST_FORMATION = pd.Timestamp("2025-06-01")
# weekdays from the newest day a night settles to the night beyond which the prices are stale: the
# longest a market's sessions paused from 2019 to 2026 was 9 weekdays (Taiwan's Lunar New Year of
# 2023), and a night settles the day before its latest session
STALE = 12
FIRST_DAY = pd.Timestamp("2025-07-01")
HISTORY_YEAR = 2019  # the first June year the price history reaches (yf.PRICE_START)


def run_at(market: str, nights):
    """The UTC time (naive) of the market's scheduled run on each night, its own date: what a
    replay of the night may see (schedule)."""
    return nights.normalize() + pd.Timedelta(f"{schedule.RUNS[market]}:00")


def _next_night(dates) -> pd.DatetimeIndex:
    """The first scheduled night after each date (schedule.WEEKDAYS, Monday to Friday): a session's
    bars count from it (yf.settled)."""
    return pd.DatetimeIndex(dates) + pd.offsets.BDay(1)


def _kept(market: str, bars: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The first scheduled night whose run keeps each FX bar: once its UTC day is over (yf.settled)."""
    out = pd.Series(pd.NaT, index=bars, dtype="datetime64[ns]")
    for k in range(7, -1, -1):  # the nearest night wins
        n = bars + pd.Timedelta(days=k)
        ok = n.day_of_week.isin(schedule.WEEKDAYS) & (yf.settled(yf.FX_SESSION, run_at(market, n).tz_localize("UTC")) >= bars)
        out[ok] = n[ok]
    return pd.DatetimeIndex(out.to_numpy())


def vwc_path(root: Path) -> Path:
    return root / "data" / "vwc_cap_usd.csv"  # written by the US build, read by every market


def _stems(rows: pd.DataFrame) -> pd.Series:
    return rows.groupby("symbol")["name"].agg(lambda n: {_stem(x) for x in n})


def _keys(symbols: list[str], june: int, market: str, asof: pd.Timestamp | None = None, ids: Issuers | None = None) -> pd.Series:
    """symbol -> its total assets by fiscal year end in the market's June statements vintage, or
    the latest before it: two symbols with one key have the same statements. An issuer's are in
    the file of the ticker it held when the vintage was completed (issuers.Issuers.statements)."""
    tickers = ids.statements(symbols, yf.captured(june, market, asof, exact=False)) if ids is not None else {s: [s] for s in symbols}
    st = yf.by_issuer(yf.load_statements(sorted({t for ts in tickers.values() for t in ts}), june, market, exact=False, asof=asof), tickers)
    ta = st[st["item"] == "TotalAssets"].pivot_table(index="symbol", columns="fye", values="value")
    key = ta.apply(lambda r: "|".join(f"{d:%Y%m%d}:{v:.0f}" for d, v in r.dropna().items()), axis=1) if len(ta) else pd.Series(dtype=str)
    return key[key != ""]


def firm_groups(market: Market, june: int, listings: pd.DataFrame, asof: pd.Timestamp | None = None, ids: Issuers | None = None
                ) -> tuple[pd.Series, list[str]]:
    """symbol -> firm for the classes of one company, and the symbols whose statements Yahoo
    serves under another company's ticker too, among the stocks listed on June 30 of `june`.
    Classes share statements and a listed name's first word (GOOG/GOOGL, FOX/FOXA) in the copies
    up to then. Identical statements under two names are Yahoo's mix-up: they are the company's
    whose ticker kept its name until the statements were fetched (Southern Co's, also under
    Sonnet's SONN), and no other ticker's can be trusted (a recycled PARA, Paramount's in June 2025,
    later Banzai's). Read from the June's statements vintage, or the latest before it."""
    day = pd.Timestamp(june, 6, 30)
    listed = sorted(market.exchange_at(_copy(listings, day).assign(asof=day), day).index)
    key = _keys(listed, june, market.name, asof, ids)
    key = key[key.duplicated(keep=False)]
    first = listings["asof"] == listings.groupby("source")["asof"].transform("min")
    stems = _stems(listings[(listings["asof"] <= day) | first])
    fetched = yf.vintage_date(june, market.name, asof)
    at_fetch = _stems(_copy(listings, fetched)) if fetched is not None else pd.Series(dtype=object)
    firms, mixed = {}, []
    for _, g in key.groupby(key):
        syms = sorted(g.index)
        if set.intersection(*(stems.get(s, set()) for s in syms)):
            firms |= {s: syms[0] for s in syms}
        else:
            keep = [s for s in syms if stems.get(s, set()) & at_fetch.get(s, set())]
            mixed += [s for s in syms if keep != [s]]
    return pd.Series(firms, dtype=object, name="firm"), sorted(mixed)


def _left_out(log: dict, market: Market, listings: pd.DataFrame) -> list[str]:
    """What formation left out and why, among the stocks listed that day: up to 30 names per
    formation, a monthly sort's formations listed only when the set changes."""
    lines = []
    for why, by_f in log.items():
        shown, prev = [], None
        for f, s in sorted(by_f.items()):
            s = [x for x in s if x in market.exchange_at(listings, f).index]
            if s != prev:
                shown.append(f"{f:%Y-%m} {len(s)} ({', '.join(s[:30])}{', ...' if len(s) > 30 else ''})")
            prev = s
        lines.append(f"- {why}: " + "; ".join(shown))
    return lines


def _coverage(market: Market, listings, panel, fund, membership, firms: pd.Series, mixed: list, left_out: dict) -> str:
    lines = [f"# {market.name} coverage", "", "Counts of symbols. A June t formation uses ME for December t-1 and June t, "
             "BE and OP inputs for fiscal year t-1, and total assets for t-1 and t-2.", ""]
    lines += [f"- {k}: {v}" for k, v in panel.log.items()]
    groups = ["/".join(sorted(g.index)) for _, g in firms.groupby(firms)]
    lines += [f"- firms under several symbols (same statements and name), counted once, under the first class "
              f"alphabetically with a price that day: {len(groups)} ({', '.join(groups)})",
              f"- symbols sharing statements with another company's ticker, out of the June sorts and HML_DEVIL: "
              f"{len(mixed)} ({', '.join(mixed)})"]
    lines += _left_out(left_out, market, listings) + [""]
    lines += ["| formation | listed by June | with price | with price and shares | ME Dec & Jun | BE>0 | OP inputs | assets t-1,t-2 | BM | OP | INV | BM breakpoint stocks | listed, never priced by Yahoo |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in formation.formation_dates(panel.ret.index, FIRST_FORMATION, "june"):
        if f.year not in fund:
            continue
        snap = market.exchange_at(listings, f).index  # every count is among the stocks listed that day
        dec = panel.me.index[panel.me.index <= pd.Timestamp(f.year - 1, 12, 31)][-1]
        cols = panel.me.columns.intersection(snap)
        has_price = cols[panel.ret.loc[f, cols].notna()]
        has_shares = cols[panel.me.loc[f, cols].notna()]
        me_ok = cols[(panel.me.loc[f, cols] > 0) & (panel.me.loc[dec, cols] > 0)]
        fy1, fy2 = formation.Inputs.fy_of(fund[f.year], f.year - 1), formation.Inputs.fy_of(fund[f.year], f.year - 2)
        fy1 = fy1[fy1.index.isin(snap)]
        be = fy1.index[fy1["be"] > 0]
        op_in = fy1.index[fy1["revenue"].notna() & fy1[["cogs", "sga", "interest"]].notna().any(axis=1)]
        ta = fy1.index[(fy1["total_assets"] > 0) & (fy2["total_assets"].reindex(fy1.index) > 0)]
        m = membership[membership["formation"] == f]
        n = m.groupby("sort")["symbol"].nunique()
        bm = m[m["sort"] == "BM"]
        setters = bm.loc[market.char_breakpoint_stocks(bm).to_numpy(), "firm"].nunique()
        missing = [s for s in snap if s not in panel.ret.columns]  # Yahoo never priced it: delisted and dropped
        lines.append(f"| {f:%Y-%m} | {len(snap)} | {len(has_price)} | {len(has_shares)} | {len(me_ok)} | {len(be)} | "
                     f"{len(op_in)} | {len(ta)} | {n.get('BM', 0)} | {n.get('OP', 0)} | {n.get('INV', 0)} | {setters} | {len(missing)} |")
    return "\n".join(lines) + "\n"


def _stocks_per_portfolio(membership: pd.DataFrame) -> list[str]:
    """Stocks in each of a sort's six portfolios: every June formation, and the fewest any one
    formation of a monthly or daily sort holds, among those whose holding days are in the output.
    A portfolio of a few stocks is one stock's return."""
    m = membership[membership["sort"] != "BAB"]
    m = m[m["formation"] >= m.loc[m["formation"] < FIRST_DAY, "formation"].max()]
    n = m.groupby(["sort", "formation", "size", "bucket"]).size().unstack(["size", "bucket"]).fillna(0)
    cols = [(s, b) for s in "SB" for b in "LMH"]
    lines = ["", "Stocks per portfolio: each June formation, and for a sort formed monthly or daily the fewest any one "
             "formation holding a day of the output does.", "", "| sort | formation | " + " | ".join(f"{s}/{b}" for s, b in cols) + " |",
             "|---|---|" + "---|" * len(cols)]
    for sort, g in n.groupby(level="sort"):
        g = g.droplevel("sort").reindex(columns=cols, fill_value=0)
        rows = [(f"{f:%Y-%m}", r) for f, r in g.iterrows()] if formation.SORTS[sort].rebalance == "june" else [
            (f"fewest of {len(g)}", g.min())]
        lines += [f"| {sort} | {label} | " + " | ".join(f"{v:.0f}" for v in r) + " |" for label, r in rows]
    return lines + [""]


def price_fx(market: Market, listings: pd.DataFrame, asof: pd.Timestamp | None) -> pd.DataFrame:
    """Date x symbol: units of the market's currency per unit of the currency each line trades in,
    for lines the exchange quotes in another (Jardine Matheson in USD on SGX; every line of a
    market pooled in USD), at the end of each day as the FX cache stood on `asof`."""
    if "currency" not in listings:
        return pd.DataFrame()
    cur = listings.sort_values("asof").groupby("symbol")["currency"].last()
    cur = cur[cur.ne(market.currency)]
    days = pd.bdate_range(yf.PRICE_START, asof or pd.Timestamp.now())
    rate = {c: yf.usd_per_unit(c, days, asof) / yf.usd_per_unit(market.currency, days, asof) for c in cur.unique()}
    return pd.DataFrame({s: rate[c] for s, c in cur.items()}, index=days)


def currencies(market: Market, listings: pd.DataFrame) -> set[str]:
    """Every currency the market's lines are quoted in, in any listing copy, and its own: a day
    seals once each has an FX bar after it (build), so the nightly fetch refreshes each."""
    return {market.currency, *(listings["currency"].dropna() if "currency" in listings else [])}


def exchanges(market: Market, listings: pd.DataFrame, days: pd.DatetimeIndex) -> pd.DataFrame:
    """market.exchange_at for every day: date x symbol, NaN where that day's listing lacks the
    symbol. Each day takes the latest snapshot of each source file on or before it, whole: a
    symbol a snapshot drops is out from that snapshot on, and one it adds joins only then. A list
    that dates each stock's listing (KIND, TWSE, TPEx) also changes on those dates. Before a
    file's first copy the first stands, since only the history behind the first formations
    reaches back that far (NASDAQ Trader's archive starts on 2024-06-16 for otherlisted and
    2024-06-24 for nasdaqlisted, JPX's on 2025-06-30): its symbols for the market's weights and
    BAB's betas, which need five years."""
    first = listings[listings["asof"] == listings.groupby("source")["asof"].transform("min")]
    listings = pd.concat([first.assign(asof=listings["asof"].min() - pd.Timedelta(days=1)), listings], ignore_index=True)
    cuts = set(listings["asof"]) | (set(listings["listed"].dropna()) if "listed" in listings else set())
    frame = pd.DataFrame({d: market.exchange_at(listings, d) for d in sorted(cuts)}).T
    return frame.iloc[frame.index.get_indexer(days, method="ffill").clip(min=0)].set_axis(days)


def vwc_cap(market: Market, me: pd.DataFrame, listings: pd.DataFrame) -> pd.Series:
    """JKP's vwc cap: each day's 80th percentile ME of the market's cap stocks (NYSE), in USD,
    taking each stock's exchange from that day's listing."""
    days = me.index[me.index >= FIRST_FORMATION]
    ex = exchanges(market, listings, days).reindex(columns=me.columns)
    cap = me.loc[days].where(ex.apply(lambda col: market.cap_stocks(pd.DataFrame({"exchange": col}))))
    return cap.quantile(formation.CAP_PERCENTILE, axis=1).rename_axis("date").rename("cap_usd")


def _firms(market: Market, listings: pd.DataFrame, last_year: int, asof: pd.Timestamp | None = None, ids: Issuers | None = None
           ) -> dict[int, tuple[pd.Series, list[str]]]:
    """firm_groups for every June year the history covers; the years before the first copies
    share one, unless the lists date each listing (KIND, TWSE, TPEx)."""
    memo, out = {}, {}
    dated = "listed" in listings
    for y in range(HISTORY_YEAR, last_year + 1):
        key = (yf.vintage(y, market.name, exact=False, asof=asof), tuple(sorted(set(listings.loc[listings["asof"] <= pd.Timestamp(y, 6, 30), "asof"]))), dated and y)
        if key not in memo:
            memo[key] = firm_groups(market, y, listings, asof, ids)
        out[y] = memo[key]
    return out


def _lopsided(membership: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """Formations from `start` whose size cut put one firm big, or none, where the sort's formation
    before put several: one ME suddenly outweighing the market's (3676.T's on 2026-12-10, a data
    error) leaves the big legs empty. A cut that always put one firm big (the Taiwan test's, its
    USD line most of the market) is no such change. Columns formation, sort, big, before (firms)."""
    n = membership.groupby(["sort", "formation", "size"])["firm"].nunique().unstack(fill_value=0).reindex(columns=["B"], fill_value=0)["B"]
    before = n.groupby(level="sort").shift()
    hit = (n <= 1) & (before > 1) & (pd.DatetimeIndex(n.index.get_level_values("formation")) >= start)
    return pd.DataFrame({"big": n[hit], "before": before[hit].astype(int)}).reset_index()


def _counts(membership: pd.DataFrame, root: Path, market: str) -> None:
    """data/membership/<market>-<june year>-counts.csv: stocks, ME and weighted signal per bucket,
    for the June and monthly formations (the daily ones would add ~250 a year)."""
    mdir = root / "data" / "membership"
    mdir.mkdir(parents=True, exist_ok=True)
    daily = [name for name, s in formation.SORTS.items() if s.rebalance == "daily"]
    m = membership[~membership["sort"].isin(daily)]
    year = m["formation"].dt.year.where(m["formation"].dt.month >= 6, m["formation"].dt.year - 1)
    for y, m in m.groupby(year):
        # signal_wavg is the weight-averaged signal: a BAB leg's beta, a B/M bucket's B/M
        m = m.assign(me_bn=m["me"].where(m["sort"] != "BAB") / 1e9, ws=m["me"] * m["signal"])
        counts = m.groupby(["formation", "sort", "size", "bucket"]).agg(stocks=("symbol", "size"), me_bn=("me_bn", lambda s: s.sum(min_count=1)), ws=("ws", "sum"), w=("me", "sum"))
        counts = counts.assign(signal_wavg=counts.pop("ws") / counts.pop("w"))
        counts.round(4).to_csv(mdir / f"{market}-{y}-counts.csv")


def _preamble(market: Market, cur: str, weighting: str, rf_source: str, rf_last: pd.Timestamp, vintage: pd.Timestamp,
              backfill_end: pd.Timestamp, first_quote: pd.Timestamp | None) -> str:
    return (f"{market.name} daily factor returns in {cur} ({weighting}: "
            + ("value weights" if weighting == "vw" else "value weights capped at the NYSE 80th percentile of ME in USD")
            + ") in percent.\nFF5 sorts form each June; HML_DEVIL and BAB form each month end. "
            "UMD and STR re-form daily on day -250 to -21 and day -20 to -1 returns,\n"
            "the way Ken French builds his daily Mom and ST_Rev. "
            f"RF is {rf_source}, carried forward past its last date ({rf_last:%Y%m%d}).\n"
            "BAB is rank weighted, so it is the same in vw and vwc.\n"
            + ("TW_REVMOM forms on the first trading day on or after the 11th once 90% as many companies have published the month before's revenue\n"
               "as had published any of the three months before it, on revenue published before it, sized by the latest June's cut.\n" if market.revenue else "") +
            f"Rows through {backfill_end:%Y%m%d} are a research backfill, vintage {vintage:%Y-%m-%d}: built that day from Yahoo data as it stood then,\n"
            "each day as its own night would have seen it, and what later nights learned in corrections.csv.\n"
            + (f"An H share's count is the latest Yahoo quote snapshot on or before each day; days before the first ({first_quote:%Y-%m-%d}) take it.\n"
               if first_quote is not None else "") +
            "Later rows are appended each night from data fetched by then, and a published row never changes;\n"
            "later values for published days are in corrections.csv beside this file.")


def _backfill_end(path: Path, through: pd.Timestamp) -> pd.Timestamp:
    """The last row the first night published: as its file says, or tonight's for a new file."""
    m = re.search(r"Rows through (\d{8}) are a research backfill", path.read_text()) if path.exists() else None
    return pd.Timestamp(m.group(1)) if m else through


def _frames(market: Market, listings: pd.DataFrame, firms: dict, asof: pd.Timestamp | None, lines: pd.DataFrame | None,
            listed: pd.DataFrame, ids: Issuers, calendar: dict | None = None, holes: pd.MultiIndex | None = None
            ) -> tuple[panels.Panel, dict]:
    """The panel and what a night seals from it (ret and ret_usd, me, flags), from the cache as it
    stood on `asof`."""
    panel = panels.build(listings, firms, asof=asof, price_fx=price_fx(market, listings, asof), lines=lines,
                         calendar=calendar, holes=holes, listed=listed, issuers=ids)
    usd = yf.usd_per_unit(market.currency, panel.ret.index, asof)
    return panel, {"ret": panel.ret, "ret_usd": returns.to_usd(panel.ret, usd, panel.priced), "me": panel.me, "flags": panel.flags,
                   "priced": panel.priced}


def _own(market: Market, listings: pd.DataFrame, firms: dict, listed: pd.DataFrame, ids: Issuers, panel: panels.Panel, frames: dict,
         days: pd.DatetimeIndex, own: pd.Series, night: pd.Timestamp, sealed: pd.DatetimeIndex | None = None, since: pd.Timestamp | None = None
         ) -> tuple[dict | None, pd.DataFrame | None]:
    """What a run each night would have sealed and logged, where a night after a day's own one
    learned more about it: a split recorded, a break rebased by an earlier split, a stale run
    (panel.events), a file a fetch set aside (_events). Such a run seals each day as its own night (`own`) saw it and logs what each
    later night computed as a restatement that night. This does the same for nights the store
    did not run, from the cache as it stood the night before each event: for `days`, sealed
    tonight, from their own nights on, and for `sealed`, the days sealed before, from the night
    the store last ran (`since`) on. An event of one class is its firm's, since one_class picks
    the class that carries the firm's ME. Returns the frames to seal and those restatements, or
    (None, None)."""
    cal = panel.ret.index
    start = own.reindex(days)
    if since is not None and sealed is not None and len(sealed):
        start = pd.concat([start, pd.Series(since, index=sealed[sealed.isin(cal)])])
    start = start.sort_index()
    ev = _events(panel, ids, night)
    ev = ev[ev["night"] > start.min()] if len(start) else ev.iloc[:0]
    if ev.empty:
        return None, None
    firm = pd.concat(list(firms.values())) if firms else pd.Series(dtype=object)
    group_of = lambda s: tuple(sorted({s, *firm.index[firm.isin(firm[firm.index == s].unique())]}))
    patches, members, later = {k: [] for k in frames}, set(), []  # each group's cells, written once per field below
    at = start.index
    for group, dates in ev.groupby(ev["symbol"].map(group_of))["night"]:
        nights = sorted(set(dates))
        sub = listings[listings["symbol"].isin(group)]
        before = [run_at(market.name, n - pd.offsets.BDay(1)) for n in nights]  # the run of the night before each event's
        steps = [_frames(market, sub, firms, b, _quotes(market, ids, list(group), b), listed, ids, panel.sessions, panel.holes)[1]
                 for b in before] + [frames]
        # a member a step lacks has no bar there: priced False, no flags
        cell = lambda step, f, d: step[f].reindex(index=d, columns=list(group), fill_value=False if f == "priced" else 0 if f == "flags" else np.nan)
        # the first event after each day's start: a day sealed tonight takes the panel before it
        first = np.searchsorted(np.array(nights, dtype="datetime64[ns]"), start.to_numpy(), side="right")
        new = at.isin(days)
        members |= set(group)
        for i in np.unique(first[new & (first < len(nights))]):
            d = at[new & (first == i)]
            for f in frames:
                patches[f].append(cell(steps[i], f, d))
        # each event's night restates what it changed among the days it found sealed
        for j in range(len(nights)):
            d = at[first <= j]
            if len(d):
                was = {f: cell(steps[j], f, d) for f in ledger.NUMERIC} | {"flags": ledger.letters(cell(steps[j], "flags", d))}
                later.append(ledger.changes(was, {f: cell(steps[j + 1], f, d) for f in frames}, d).assign(detected_on=nights[j]))
    out = {}
    for f, frame in frames.items():  # the groups' cells, in their order, over tonight's
        fill, kind = (False, bool) if f == "priced" else (0, "int64") if f == "flags" else (np.nan, float)
        full = frame.reindex(columns=frame.columns.union(pd.Index(sorted(members))), fill_value=fill).astype(kind)
        values = full.to_numpy(copy=True)
        for cells in patches[f]:
            values[np.ix_(full.index.get_indexer(cells.index), full.columns.get_indexer(cells.columns))] = cells.astype(kind).to_numpy()
        out[f] = pd.DataFrame(values, index=full.index, columns=full.columns)
    # a return of tonight's that spans a bar a day sealed from its own night holds and tonight lacks
    # (a file set aside without it) keeps only the move after it, as the night that sealed it did (ledger.seal)
    patched = pd.DataFrame(False, index=out["ret"].index, columns=out["ret"].columns)
    for cells in patches["ret"]:
        patched.loc[cells.index, cells.columns] = True
    now = {f: frames[f].reindex(columns=patched.columns, fill_value=False if f == "priced" else 0 if f == "flags" else np.nan) for f in ("ret", "priced", "flags")}
    spans, carry = ledger.spanned({f: out[f].where(patched) for f in ("ret", "ret_usd")}, now)
    for f, c in carry.items():
        out[f] = out[f].where(~spans | patched, np.expm1(np.log1p(out[f]) - c))
    later = pd.concat(later, ignore_index=True).sort_values("detected_on", kind="stable") if later else None
    return out, later


def _events(panel: panels.Panel, ids: Issuers, night: pd.Timestamp) -> pd.DataFrame:
    """(symbol, date, night) of what makes a later night compute earlier days differently: each of
    panel.events, known the night after the bar that shows it, or the night that bar reached the
    cache if later; each bar that reached the cache after its session did, from that night; and
    each night by `night` a fetch set a ticker's file aside, for every issuer of the ticker, since
    the nights before it read that file (Gemini 6h P1-1, P1-2: a store built empty read the next one)."""
    ev = panel.events.assign(night=_next_night(panel.events["date"]))
    if panel.seen is not None and len(ev):
        at = panel.seen.stack().reindex(pd.MultiIndex.from_arrays([ev["date"], ev["symbol"]])).to_numpy()
        ev = ev.assign(night=pd.concat([ev["night"], pd.Series(at, index=ev.index, dtype="datetime64[ns]")], axis=1).max(axis=1))
    aside = pd.DataFrame([(t, n) for t, ns in yf.archives().items() for n in ns if n <= night], columns=["ticker", "night"])
    aside = aside.merge(ids.segments[["ticker", "issuer"]], on="ticker").rename(columns={"issuer": "symbol"}).assign(date=lambda d: d["night"])
    parts = [e for e in (ev, panel.late, aside[["symbol", "date", "night"]]) if len(e)]
    return pd.concat(parts, ignore_index=True) if parts else ev


def _quotes(market: Market, ids: Issuers, symbols: list[str], asof: pd.Timestamp | None) -> pd.DataFrame | None:
    """The quote snapshots of the issuers in `symbols` (Market.other_lines), each snapshot's ticker
    the issuer it held that day."""
    if not market.other_lines:
        return None
    tickers = sorted(set(ids.segments.loc[ids.segments["issuer"].isin(set(symbols)), "ticker"]))
    q = market.other_lines(tickers, asof)
    q = q.assign(symbol=ids.of(q["symbol"], q["asof"]))
    return q[q["symbol"].isin(set(symbols))].reset_index(drop=True)


def _cap(market: Market, root: Path, me: pd.DataFrame, days: pd.DatetimeIndex, listings: pd.DataFrame, night: pd.Timestamp,
         asof: pd.Timestamp | None, own: pd.Series | None = None) -> pd.Series:
    """The daily vwc cap in USD, append-only: the US build adds the days it seals tonight, from
    the ME it seals (`me`), each with the night it counts from: tonight, or on the US's first
    night, its research backfill (`own` given), each day's own night, as a run each night would
    have computed it, the June hold included. Other markets read it as the US build left it when
    their run started (`asof`, its UTC time): replaying a night, the rows US runs that started
    before it computed."""
    path = vwc_path(root)
    cap = pd.read_csv(path, parse_dates=["date"]) if path.exists() else pd.DataFrame(columns=["date", "cap_usd", "fetched_at"])
    if market.cap_stocks is not None:
        new = vwc_cap(market, me.loc[days[~days.isin(cap["date"])]], listings).reset_index()
        if len(new):
            at = pd.DatetimeIndex(own.reindex(new["date"]).to_numpy()).strftime("%Y-%m-%d") if own is not None else f"{night:%Y-%m-%d}"
            cap = pd.concat([cap, new.assign(fetched_at=at)], ignore_index=True).sort_values("date")
            path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(path, cap.to_csv(index=False, date_format="%Y-%m-%d").encode())
    elif asof is not None and len(cap):
        cap = cap[run_at("US", pd.DatetimeIndex(pd.to_datetime(cap["fetched_at"]))) < asof]
    return cap.set_index("date")["cap_usd"].astype(float)


def _vintage_nights(market: str, years: np.ndarray, night: pd.Timestamp, asof: pd.Timestamp | None) -> np.ndarray:
    """For each day's June year, the night every statements vintage up to its own was completed
    by, or `night` while one is not, which a day from that June's last session waits for (a later
    June never releases an earlier one's hold); none for a June older than the first vintage,
    which reads it whenever completed (the research backfill)."""
    first, out, upto = yf.first_vintage(market), {}, pd.NaT
    for y in range(min(years, default=0), max(years, default=-1) + 1):
        if first is not None and y >= first:
            upto = max(x for x in (upto, yf.completed(y, market) if yf.vintage(y, market, asof=asof) == y else night) if pd.notna(x))
        out[y] = upto
    return pd.DatetimeIndex([out[y] for y in years]).to_numpy()


def build(market: Market, asof: pd.Timestamp | None = None, root: Path = ROOT) -> None:
    """One night's run, writing under `root`; `asof` replays the night of that day from the
    fetch cache as its scheduled run found it (run_at, yf.load_prices)."""
    # a run on a weekend is Monday's night: a bar it holds that Friday's run did not is Friday's, which Monday's run keeps
    night = pd.offsets.BDay().rollforward((asof or pd.Timestamp.now()).normalize())
    asof = None if asof is None else run_at(market.name, night)
    raw = market.universe(asof)
    ids = issuers(raw, market.name, asof)  # every panel, ledger row and formation is keyed by issuer
    listings = ids.listings
    symbols = sorted(listings["symbol"].unique())
    groups = _firms(market, listings, int(panels.june_year(pd.DatetimeIndex([night]))[0]), asof, ids)
    firms = {y: g[0] for y, g in groups.items()}
    lines = _quotes(market, ids, symbols, asof)
    on = exchanges(market, listings, pd.bdate_range(yf.PRICE_START, night)).notna()  # each day's listing, for one_class
    panel, frames = _frames(market, listings, firms, asof, lines, on, ids)
    panel.log["tickers Yahoo moved with their history, the issuer keeping its first ticker's id"] = (
        f"{len(ids.moved)} ({', '.join(f'{a} to {b}' for a, b in sorted(ids.moved.items()))})")
    panel.log["recycled tickers, each later issuer another from the copy that first lists it"] = (
        f"{len(ids.recycled)} ({', '.join(f'{s} from ' + ', '.join(f'{d:%Y-%m-%d}' for d in ds) for s, ds in sorted(ids.recycled.items()))})")
    cal = panel.ret.index
    # each day's own night, the first that can seal it: the night after its next session's, whose
    # bars a run keeps from then (yf.settled), once a run has fetched an FX bar after it, which dates
    # its end-of-day rate, in every currency (see below)
    own = pd.Series(_next_night(cal[1:]).append(pd.DatetimeIndex([night])), index=cal)
    if panel.arrived is not None:  # a session the cache first held late: nor it nor the day before seals sooner
        came = panel.arrived.reindex(cal)
        own = pd.concat([own, came, came.shift(-1)], axis=1).max(axis=1)
    for c in currencies(market, listings) - {"USD"}:
        fx = yf.load_prices([yf.fx_symbol(c)], asof).sort_values("date")
        bars = pd.DatetimeIndex(fx["date"])
        # the night a run kept each FX bar: once its UTC day is over, or the night the cache first held it if later
        kept, came = _kept(market.name, bars).to_numpy(), fx["seen"].to_numpy() if "seen" in fx else np.full(len(fx), np.datetime64("NaT", "ns"))
        kept = pd.DatetimeIndex(np.where(came > kept, came, kept))
        i = bars.searchsorted(cal, side="right")
        seen = pd.Series(kept[np.minimum(i, len(bars) - 1)], index=cal).where(i < len(bars), night)
        own = pd.concat([own, seen], axis=1).max(axis=1)
    # a pooled market's day waits for each home market's next session too, which judges its lines'
    # prints (HKSG: a Hong Kong holiday Singapore trades)
    for sessions in panel.sessions.values():
        i = sessions.searchsorted(cal, side="right")
        home = pd.Series(sessions[np.minimum(i, len(sessions) - 1)], index=cal).where(i < len(sessions))
        own = pd.concat([own, pd.Series(_next_night(home), index=cal).fillna(night)], axis=1).max(axis=1)
    # a June's days from its last session wait for that June's statements vintage (below): their
    # own night is the one it was completed by, or tonight while it is not
    own = pd.concat([own, pd.Series(_vintage_nights(market.name, panels.june_year(cal), night, asof), index=cal)], axis=1).max(axis=1)
    own = own.clip(upper=night)
    # the latest day waits a night: a bad print shows the next session, and so does its USD close.
    # So does each day's FX rate: a day waits for the FX bar that dates its end (usd_per_unit)
    fx_last = min(yf.fx_last(c, asof) for c in currencies(market, listings))
    through = min(cal[-2], cal[cal < fx_last][-1], *(cal[cal < s[-1]][-1] for s in panel.sessions.values()))
    # the prices stop gaining sessions (Yahoo answers, but nothing new): the job fails each night
    # after it saved and published, so the owner hears of it (held.txt, below)
    settles = through
    stale = np.busday_count(through.date(), night.date()) > STALE
    # a June's classes (one_class counts a firm's ME once by its map) and every formation from its
    # last session on, daily ones too, need that June's statements vintage: while one is not
    # complete by tonight, nothing from that June's last session on seals, so nothing forms on an
    # earlier June's map, and a later June's vintage releases nothing
    latest = int(panels.june_year(pd.DatetimeIndex([night]))[0])
    first = yf.first_vintage(market.name)
    june = next((y for y in range(latest if first is None else first, latest + 1) if yf.vintage(y, market.name, asof=asof) is None), None)
    held = june is not None and (cal[panels.june_year(cal) >= june] <= through).any()
    if held:
        through = cal[cal < cal[panels.june_year(cal) >= june][0]][-1]
    prior = ledger.read(root, market.name)
    before = pd.DatetimeIndex(prior.rows["date"].unique()) if prior else pd.DatetimeIndex([])
    new_days = cal[(cal <= through) & ~cal.isin(before)]
    # the night the store last ran: what nights since learned about days it had sealed is dated then
    since = max(prior.rows["fetched_at"].max(), prior.rs["detected_on"].max() if len(prior.rs) else pd.Timestamp.min) if prior else None
    sealed_frames, later = _own(market, listings, firms, on, ids, panel, frames, new_days, own, night, before, since)
    sealed = ledger.seal(root, market.name, frames, through, night, own=sealed_frames, later=later)
    led = ledger.read(root, market.name)
    view = led.view()
    days = view.ret.index
    panel.log[f"ledger on the night of {night:%Y-%m-%d}"] = (
        f"{sealed['days sealed']} days sealed, through {days[-1]:%Y-%m-%d}; {sealed['restatements']} restated values logged")

    cap_usd = _cap(market, root, (sealed_frames or frames)["me"], new_days, listings, night, asof, own if prior is None else None)
    formable = days
    # the session after the last formable day closes its month: a month-end formation freezes the
    # night its day seals, and a June's last session is known on a June 30 holiday
    calendar = formable.append(cal[cal > formable[-1]][:1])
    junes = formation.formation_dates(calendar, FIRST_FORMATION, "june")
    fund = {f.year: yf.fundamentals(symbols, market.currency, market.convert_statements, f.year, market.name, asof,
                                    ids.statements(symbols, yf.captured(f.year, market.name, asof)))
            for f in junes if yf.vintage(f.year, market.name, asof=asof) is not None}
    if fund:
        latest = fund[max(fund)]
        converted = latest.loc[latest["reported"] != market.currency, "reported"].groupby(level="symbol").first()
        by = ", ".join(f"{c} {n}" for c, n in converted.value_counts().items())
        panel.log["symbols with statements converted from another currency at the fiscal year-end rate"] = (
            f"{len(converted)}{f', {by}' if len(converted) else ''} ({', '.join(f'{s} {c}' for s, c in list(converted.items())[:30])}"
            f"{', ...' if len(converted) > 30 else ''})")

    usd = yf.usd_per_unit(market.currency, days, asof)
    cap = cap_usd.reindex(days, method="ffill") / usd
    # every USD series is over the US T-bill; each source's last rate is carried forward
    rf_raw = {"USD": kf.us_rf(days, asof), market.currency: market.local_rf(days, asof)}
    rf = {c: r.ffill() for c, r in rf_raw.items()}

    @functools.cache
    def rates(n: pd.Timestamp) -> dict[str, pd.Series]:
        """RF as the run of night n read it, carried forward (GPT final P1-5): tonight's, or the
        downloads dated by then."""
        if n >= night:
            return rf
        at = run_at(market.name, n)
        return {"USD": kf.us_rf(days, at).ffill(), market.currency: market.local_rf(days, at).ffill()}

    downloads = sorted({pd.Timestamp(p.name) for p in cache.VINTAGES.glob("*/[0-9]*") if re.fullmatch(r"\d{8}", p.name)})

    def rf_of(nights: pd.Series) -> dict[str, pd.Series]:
        """Each day's RF as its night's run read it (`nights`: day -> night). Rates read from the
        same downloads agree on every day up to the night, so the nights between two downloads
        share one read, the latest night's."""
        last = {n: str(max((d for d in downloads if d <= run_at(market.name, n)), default="")) for n in nights.unique()}
        out = {c: pd.Series(np.nan, index=nights.index) for c in rf}
        for _, g in nights.groupby(nights.map(last)):
            for c, r in rates(g.max()).items():
                out[c][g.index] = r.reindex(g.index).to_numpy()
        return out
    rf_last = {c: r.attrs.get("through", r.last_valid_index()) for c, r in rf_raw.items()}
    rf_source = {"USD": kf.SOURCE, market.currency: market.local_rf_source}
    rf_source = {c: rf_raw[c].attrs.get("source", s) for c, s in rf_source.items()}  # KF's, or with FRED's past its last month
    panel.log[f"{market.currency} risk-free rate"] = (
        f"{rf_source[market.currency]}, last value {rf_last[market.currency]:%Y-%m-%d}, carried forward after")
    listed = exchanges(market, listings, days).reindex(columns=view.me.columns).notna()

    # Each formation is frozen from the ledger as its own night knew it: restatements detected
    # later are left out, so a formation frozen a night late (its June vintage came late, the US
    # cap a night after it) is the one its night would have made.
    sorts = formation.sorts_of(market)
    stored = ledger.formed(root, market.name)
    stored = set(zip(stored["formation"], stored["sort"]))
    june_of = lambda f: int(panels.june_year(pd.DatetimeIndex([f]), calendar)[0])
    # the formations tonight's calendar makes due: a session that appeared late can move a month
    # end, and the formation frozen on the day before it then holds nothing (it is no longer due)
    # a revenue sort is due once its month's revenue is out by tonight
    revenue = market.revenue(asof).loc[lambda r: r["published_on"] <= night] if market.revenue else None
    if revenue is not None:  # each figure the issuer's whose ticker it was filed under that day
        revenue = revenue.assign(yahoo_symbol=ids.of(revenue["yahoo_symbol"], revenue["published_on"])).dropna(subset=["yahoo_symbol"])
    active = formation.due(calendar, FIRST_FORMATION, sorts, formation.revenue_ready(revenue) if revenue is not None else None)
    due = [k for k in active if k not in stored]
    # a formation whose statement sorts wait for their June's vintage waits whole, so all its sorts
    # freeze together with one firm map, not the price sorts with last June's classes first
    waits = {f for f, s in due if s in formation.SORTS and formation.SORTS[s].statements and june_of(f) not in fund}
    ready = [(f, s) for f, s in due if f not in waits]
    nights = own.reindex([f for f, _ in ready]).fillna(night)
    formed, keys, left_out, v, at = [], [], {}, None, None
    for n in sorted(set(nights)):
        if v is None:
            v = led.view(by=n)
        elif len(rs := led.rs[(led.rs["detected_on"] > at) & (led.rs["detected_on"] <= n)]):
            ledger.patch(v, rs)
        at = n
        group = [k for k, kn in zip(ready, nights) if kn == n]
        bab = any(s == "BAB" for _, s in group)  # its betas, of returns over the RF its night read
        fv = v
        r = fv.ret_usd.reindex(formable)
        tri = (1 + r.fillna(0)).cumprod().where(r.ffill().notna())
        x = formation.Inputs(panels.Panel(r, fv.me.reindex(formable), listings, share_jumps=fv.share_jumps, company=panel.company), fund, tri,
                             firm=firms, rf=rates(n)["USD"] if bab else None, mixed={y: g[1] for y, g in groups.items()}, revenue=revenue, calendar=calendar)
        mkt = returns.market(fv.ret_usd, fv.me, None, listed) if bab else None
        formed.append(formation.form(market, x, group, mkt))
        keys += x.formed
        for why, by_f in x.log.items():
            left_out.setdefault(why, {}).update(by_f)
    vintage = {(f, s): str(yf.vintage(june_of(f), market.name, asof=asof)) for f, s in keys if s in formation.SORTS and formation.SORTS[s].statements}
    ledger.freeze(root, market.name, pd.concat(formed) if formed else pd.DataFrame(columns=formation.COLUMNS), keys, vintage, night)
    stored |= set(keys)
    membership, index = ledger.memberships(root, market.name), ledger.formed(root, market.name)
    if membership is None:  # nothing frozen yet (a replay of a night before the first formation)
        membership = pd.DataFrame(columns=[*formation.COLUMNS, "fetched_at"]).astype({"formation": "datetime64[ns]", "me": float, "signal": float})
    active = pd.MultiIndex.from_tuples(active, names=["formation", "sort"])
    membership = membership[pd.MultiIndex.from_frame(membership[["formation", "sort"]]).isin(active)]
    index = index[pd.MultiIndex.from_frame(index[["formation", "sort"]]).isin(active)]
    _counts(membership, root, market.name)
    # a factor row needs every formation before its day: publishing stops at the first missing one,
    # and at the first whose size cut one ME took over (_lopsided), whose empty big legs would
    # publish -99.99 (JP's UMD and STR of 2026-12-11, 14 and 15): the night is held until mended
    waiting = min((f for f, s in due if (f, s) not in stored), default=None)
    lopsided = _lopsided(membership, max(days[days < FIRST_DAY], default=FIRST_DAY))
    through = min(x for x in (formable[-1], waiting, lopsided["formation"].min() if len(lopsided) else None) if x is not None)
    # a capped row also needs the US's cap through its day
    through_vwc = min(through, cap_usd.index[-1]) if len(cap_usd) else FIRST_DAY - pd.Timedelta(days=1)
    bare = "; ".join(f"the {r.sort} formation of {r.formation:%Y-%m-%d} holds {r.big} firm big, the one before {r.before}"
                     for r in lopsided[lopsided["formation"] == lopsided["formation"].min()].itertuples())
    panel.log["factor rows published through"] = (f"{through:%Y-%m-%d}" + ("" if waiting is None else f" (waiting for the formation of {waiting:%Y-%m-%d})")
                                                  + (f" ({bare})" if bare else "") + f", capped ones through {through_vwc:%Y-%m-%d}")
    membership = returns.capped(membership, cap)

    # Rows are published as each row's own night computed them: its day's returns as sealed, the
    # weights its previous close set as known that night, and holdings grown by the returns that
    # night knew. A night that runs on time publishes its one new row with what it knows; rows a
    # run each night would have published earlier (the backfill's, a night after an outage) are
    # the same rows. Where a later night learned more, tonight's values go to corrections.csv.
    out = root / "output" / market.name
    ret = {"USD": view.ret_usd, market.currency: view.ret}  # the local entry last, so the US keeps its returns
    vw_path = out / f"{market.name}_factors_vw_daily.csv"
    files = [out / f"{market.name}_factors_{w}_daily{'' if c == 'USD' else f'_{c}'}.csv" for w in returns.WEIGHTS for c in ret]
    published = set.intersection(*(set(output._rows(f)[1]) for f in files))
    first_new = next((d for d in days[(days >= FIRST_DAY) & (days <= through)] if f"{d:%Y%m%d}" not in published), through + pd.Timedelta(days=1))
    pub = led.view(by=own)
    weights = led.view(by=own.shift(-1).fillna(night)).me  # a close's ME as the next row's night knew it
    later = led.rs[pd.DatetimeIndex(led.rs["detected_on"]) > own.reindex(pd.DatetimeIndex(led.rs["date"])).fillna(pd.Timestamp.max).to_numpy()]
    later = later.sort_values("detected_on", kind="stable")
    restated = {f: later.loc[later["field"] == f, ["date", "symbol", "value", "detected_on"]] for f in ("ret", "ret_usd")}
    pub_ret = {"USD": (pub.ret_usd, restated["ret_usd"]), market.currency: (pub.ret, restated["ret"])}
    rf_pub = rf_of(own.reindex(days).fillna(night))  # each row's RF as its own night read it
    backfill_end = _backfill_end(vw_path, through)
    for weighting in returns.WEIGHTS:
        for cur in ret:
            def rows(r, me, rf, restated=None, since=None):
                p = returns.portfolios(r, membership, weighting, index, restated, own.reindex(days).fillna(night), since)
                return pd.DataFrame({
                    "Mkt-RF": returns.market(r, me, cap if weighting == "vwc" else None, listed) - rf[cur],
                    **{name: f(p) for name, f in returns.FACTORS.items() if f.long[0][0] in sorts},
                    "BAB": returns.bab(p, membership, rf[cur]),
                    "RF": rf[cur],
                }).loc[FIRST_DAY:through if weighting == "vw" else through_vwc]
            now = rows(ret[cur], view.me, rf)
            df = rows(*pub_ret[cur][:1], weights, rf_pub, pub_ret[cur][1], first_new)
            gaps = now.drop(columns="RF").isna().sum()
            panel.log[f"days a factor is missing because a leg is empty ({cur} {weighting})"] = (
                ", ".join(f"{k} {v}" for k, v in gaps[gaps > 0].items()) or "none")
            suffix = "" if cur == "USD" else f"_{cur}"
            path = out / f"{market.name}_factors_{weighting}_daily{suffix}.csv"
            found = output.write_kf_csv(df, path, _preamble(market, cur, weighting, rf_source[cur], rf_last[cur], view.fetched_at.min(),
                                                            backfill_end, lines["asof"].min() if lines is not None and len(lines) else None), now)
            n = output.log_corrections(out / "corrections.csv", path.name, found, night)
            panel.log[f"published values restated tonight ({path.name})"] = n
    report = (_coverage(market, listings, panel, fund, membership, *groups[max(groups)], left_out) + "\n".join(_stocks_per_portfolio(membership))
              + (_me_check(market, _by_ticker(panel.me, ids), raw, junes) if asof is None else ""))  # me_check reads today's quotes
    write_atomic(ledger.store(root, market.name) / "coverage.md", report.encode())
    write_atomic(out / "coverage.md", public(report).encode())
    print(report)
    # the job reads this after it saved the store and published, and fails the run (GPT 6e P0.1)
    hold = ledger.store(root, market.name) / "held.txt"
    why = ([f"{market.name}: June {june}'s statements vintage is incomplete, so tonight sealed through {through:%Y-%m-%d} "
            f"and factor rows wait at the day before June {june}'s last session. Each night's fetch-shares asks for the "
            f"rest; from {pd.Timestamp(june, *schedule.BOUND):%Y-%m-%d} the vintage completes once Yahoo has answered "
            f"for {yf.ENOUGH:.0%} of the symbols.\n"] if held else []) + (
           [f"{market.name}: the prices are stale: the newest day they settle is {settles:%Y-%m-%d}, more than {STALE} weekdays "
            f"before tonight, so Yahoo is answering without new sessions.\n"] if stale else []) + (
           [f"{market.name}: {bare}, one ME outweighing the market's, a data error, so factor rows stop at {through:%Y-%m-%d} rather "
            f"than publish -99.99 after it. A frozen formation never changes: the store needs mending, from a snapshot before it froze or built empty.\n"] if bare else [])
    if why:
        write_atomic(hold, "".join(why).encode())
    else:
        hold.unlink(missing_ok=True)


def _by_ticker(me: pd.DataFrame, ids: Issuers) -> pd.DataFrame:
    """ME under each ticker of the issuer that holds it tonight, one column per ticker: a recycled
    ticker's earlier issuer is no quote's (Gemini 6f P1-3, 2959.HK)."""
    holder = ids.segments[ids.segments["end"].isna()].sort_values("first").groupby("ticker")["issuer"].last()
    names = {i: t for i, t in ids.tickers.items() if holder.get(t) == i}
    return me[[c for c in me.columns if c in names]].rename(columns=names)


def _me_check(market: Market, me: pd.DataFrame, listings: pd.DataFrame, junes: list) -> str:
    """The market's ME check against live quotes, which only reports: one that fails (Naver rate
    limiting Korea's) is noted, never fatal before the store is saved and published."""
    try:
        return market.me_check(me, listings, junes)
    except Exception as e:  # noqa: BLE001 - a report line, like validate
        return f"\nME check failed: {e!r}\n"


def public(report: str) -> str:
    """A coverage report without its per-stock details, which Yahoo's terms keep private: the
    names after a count, and the stocks an ME check lists. The store keeps the whole report."""
    report = re.sub(r"(\d)\s\((?:[^()]|\([^()]*\))*\)", r"\1", report)
    return re.sub(r"(largest by (?:our )?ME|with no Yahoo prices): [^\n]*", r"\1: named in the private store's copy.", report)


def check(market: Market, root: Path | None = None) -> tuple[list[str], list[str]]:
    """The store under `root` against the market built empty as of the store's last night (the one
    its coverage.md names) from the cache, which a replay only reads: the first difference in each
    part, and warnings. The cache keeps only a bar's latest value, so where Yahoo revised a bar after
    the night that sealed it, the store holds that night's value and a restatement, and a replay seals
    the new one. So each part compares what stands: the ledger with its restatements, within the
    tolerances a restatement needs, and the published lines with their corrections. A formation
    frozen before such a revision holds what its night knew, which the cache no longer has: one dated
    on or after a day only the store restated, frozen before that night, may differ in a member's
    place or weight, and it and the lines it holds are warnings. Its members, and every other
    formation, must match. A store run night after night holds what one built empty holds, so this is
    the net behind every rule that keeps it so (factors-ops' check.yml)."""
    import shutil
    import tempfile
    root = root or ROOT
    night = pd.Timestamp(re.search(r"ledger on the night of (\d{4}-\d{2}-\d{2})", (ledger.store(root, market.name) / "coverage.md").read_text()).group(1))
    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp)
        # the cap as each night computed it, the US's too: like a formation, a revision after its night moves it
        if vwc_path(root).exists():
            vwc_path(empty).parent.mkdir(parents=True)
            shutil.copy(vwc_path(root), vwc_path(empty))
        build(market, asof=night, root=empty)
        return _compare(root, empty, market.name)


def _standing(root: Path, market: str) -> dict[str, dict[str, dict[str, str]]]:
    """Each published file's lines as they stand: YYYYMMDD -> factor -> value, the last correction in place."""
    out = root / "output" / market
    fixes = pd.read_csv(out / "corrections.csv", dtype=str) if (out / "corrections.csv").exists() else pd.DataFrame(columns=output.CORRECTIONS)
    lines = {}
    for p in sorted(out.glob("*_daily*.csv")):
        cols, rows = output._rows(p)
        lines[p.name] = {d: dict(zip(cols, (c.strip() for c in line.split(",")[1:]))) for d, line in rows.items()}
        for d, c, v in fixes.loc[fixes["file"] == p.name, ["date", "factor", "restated"]].itertuples(index=False):
            lines[p.name][d][c] = v
    return lines


def _compare(store: Path, empty: Path, market: str) -> tuple[list[str], list[str]]:
    """What differs between a store and one built empty, as each stands, and the warnings (check)."""
    out, warn = [], []
    a, b = ledger.read(store, market), ledger.read(empty, market)
    va, vb = a.view(), b.view()
    for f in ledger.NUMERIC:
        x, y = getattr(va, f).align(getattr(vb, f))
        bad = ((x.isna() != y.isna()) | ((x - y).abs() > (ledger.ME_TOL * x.abs() if f == "me" else ledger.RET_TOL))).to_numpy()
        if bad.any():
            i, j = np.argwhere(bad)[0]
            out.append(f"ledger: {f} {x.index[i]:%Y-%m-%d} {x.columns[j]}: store {x.iat[i, j]}, empty {y.iat[i, j]} ({bad.sum()} cells)")
    x, y = va.flags.align(vb.flags, fill_value="")
    if (bad := x != y).any():
        d, s = bad.idxmax()
        out.append(f"ledger: flags {d:%Y-%m-%d} {s}: store {x[d, s]!r}, empty {y[d, s]!r} ({bad.sum()} cells)")

    ns = lambda d, cols: d.astype({c: "datetime64[ns]" for c in cols})
    # a formation's keys and vintage; its rows are its members, compared below
    index = [ns(ledger.formed(r, market).drop(columns=["fetched_at", "rows"]), ["formation"]).sort_values(["formation", "sort"]).reset_index(drop=True)
             for r in (store, empty)]
    try:
        pd.testing.assert_frame_equal(*index, check_dtype=False)
    except AssertionError as e:
        out.append("formations: " + " ".join(str(e).split())[:400])
    key = ["formation", "sort", "symbol"]
    members = lambda r: ns(rows.drop(columns="fetched_at") if (rows := ledger.memberships(r, market)) is not None else pd.DataFrame(columns=formation.COLUMNS), ["formation"])
    m = members(store).merge(members(empty), on=key, how="outer", suffixes=("", "_empty"), indicator=True)
    both = m["_merge"] == "both"
    same = lambda c: m[c].fillna("").astype(str).eq(m[f"{c}_empty"].fillna("").astype(str))
    near = lambda c: np.isclose(m[c].astype(float), m[f"{c}_empty"].astype(float), rtol=ledger.ME_TOL, atol=ledger.RET_TOL, equal_nan=True)
    if (who := both & ~(same("firm") & same("exchange"))).any():
        r = m[who].iloc[0]
        out.append(f"memberships: {r['formation']:%Y-%m-%d} {r['sort']} {r['symbol']}: store firm {r['firm']} on {r['exchange']}, empty "
                   f"{r['firm_empty']} on {r['exchange_empty']} ({who.sum()} rows)")
    moved = m[~both | ~(same("size") & same("bucket") & near("signal") & near("me"))]
    # each day's latest night that restated a value on or before it, among the values only the store
    # restated: Yahoo revised them after the night that sealed them and the cache holds only the new
    # value, or the replay missed the event that restated them. A revision moves a member's place and
    # weight, and through its flags (a stale run broken, a print found bad) who is a member
    on = ["date", "symbol", "field", "detected_on"]
    rs = ns(a.rs, ["date", "detected_on"]).merge(ns(b.rs[on], ["date", "detected_on"]).drop_duplicates(), on=on, how="left", indicator=True)
    alone = rs[rs["_merge"] == "left_only"]
    upto = alone.groupby("date")["detected_on"].max().sort_index().cummax()
    known = moved["formation"].to_numpy() < upto.reindex(pd.DatetimeIndex(moved["formation"]), method="ffill").to_numpy()
    hard = moved[~known]
    for rows in (hard[hard["_merge"] != "both"], hard[hard["_merge"] == "both"]):  # who, then place and weight
        if len(rows):
            r = rows.iloc[0]
            out.append(f"memberships: {r['formation']:%Y-%m-%d} {r['sort']} {r['symbol']} " + (
                f"in the {'store' if r['_merge'] == 'left_only' else 'empty build'} only" if r["_merge"] != "both" else
                f"store {r['size']}/{r['bucket']} signal {r['signal']} ME {r['me']}, empty {r['size_empty']}/{r['bucket_empty']} "
                f"signal {r['signal_empty']} ME {r['me_empty']}") + f" ({len(rows)} rows, {rows.groupby(['formation', 'sort']).ngroups} formations)")
    held = set(zip(moved.loc[known, "formation"], moved.loc[known, "sort"]))
    if held:
        f, s = min(held)
        warn.append(f"formations: {len(held)} differ in who is a member or a member's place or weight, each frozen before the store restated "
                    f"a value on or before its day that the empty build never restated, a revision the cache overwrote or an event the replay "
                    f"missed (the first {f:%Y-%m-%d} {s}; {len(alone)} such values)")

    # a line differs where a formation it holds does, warned of above
    spans = [(f, n) for s, fs in index[0].groupby("sort")["formation"] for f, n in zip(sorted(fs), [*sorted(fs)[1:], pd.Timestamp.max]) if (f, s) in held]
    la, lb = _standing(store, market), _standing(empty, market)
    for name in sorted(set(la) | set(lb)):
        x, y = la.get(name, {}), lb.get(name, {})
        days = sorted(d for d in set(x) | set(y) if x.get(d) != y.get(d))
        soft = [d for d in days if d in x and d in y and any(f < pd.Timestamp(d) <= n for f, n in spans)]
        if hard := [d for d in days if d not in soft]:
            out.append(f"published lines: {name} {hard[0]}: store {x.get(hard[0])}, empty {y.get(hard[0])} ({len(hard)} days)")
        if soft:
            warn.append(f"published lines: {name}: {len(soft)} days those formations hold differ (the first {soft[0]})")
    return out, warn
