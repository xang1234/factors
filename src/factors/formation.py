"""Formation: each sort's signal on a formation date, NYSE-breakpoint 2x3 buckets, BAB betas.

The output is a Membership frame, one row per (formation, sort, symbol):
size (S/B), bucket (L/M/H, or L/H legs for BAB), signal, and `me`, the value weight the holding
period starts from (vwc caps it at the day's cap when returns are computed, returns.capped).
"""

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from factors.markets import Market
from factors.panel import Panel, june_year as panel_june_year

COLUMNS = ["formation", "sort", "symbol", "firm", "exchange", "size", "bucket", "signal", "me"]
CAP_PERCENTILE = 0.8  # vwc caps weights at this percentile of NYSE ME (JKP)
BAB_SHRINK = 0.6  # Frazzini-Pedersen: beta = 0.6 * time-series beta + 0.4 * 1
BAB_VOL_DAYS, BAB_VOL_MIN = 252, 120
BAB_CORR_DAYS, BAB_CORR_MIN = 1260, 750


@dataclass
class Inputs:
    panel: Panel
    fund: dict[int, pd.DataFrame]  # June year -> its statements vintage, index (symbol, fy): be, minority_interest, revenue, ...
    tri: pd.DataFrame  # total return index, NaN outside listed span
    log: dict = field(default_factory=dict)  # name -> {formation: [symbols]}, what each formation left out and why
    # June year -> share class -> firm, where a firm has several, from that year's statements vintage
    firm: dict[int, pd.Series] = field(default_factory=dict)
    rf: pd.Series | None = None  # daily risk-free return of the formation's currency, for BAB's excess returns
    mixed: dict[int, list] = field(default_factory=dict)  # June year -> symbols whose statements Yahoo serves under two names
    formed: list = field(default_factory=list)  # (formation, sort) of every formation form() made, empty ones too
    revenue: pd.DataFrame | None = None  # point-in-time monthly revenue (twrev's shape), where the market has it
    calendar: pd.DatetimeIndex | None = None  # the market's sessions, to the one after the last day formed: June's last session

    def june_of(self, f: pd.Timestamp) -> int:
        """The June formation in force on f, from the market's calendar."""
        return int(panel_june_year(pd.DatetimeIndex([f]), self.calendar)[0])

    def month_end(self, date: pd.Timestamp) -> pd.Timestamp:
        """Last trading day in date's month."""
        days = self.panel.ret.index
        return days[days <= date + pd.offsets.MonthEnd(0)][-1]

    def firm_of(self, symbols: pd.Index, f: pd.Timestamp) -> pd.Series:
        firm = self.firm.get(self.june_of(f), pd.Series(dtype=object))
        return firm.reindex(symbols).fillna(pd.Series(symbols, index=symbols))

    def firm_me(self, me: pd.Series, f: pd.Timestamp) -> pd.Series:
        """Each class's firm ME: the sum over the firm's classes (WRDS's replication of the FF
        factors sums ME over a company's share classes, PERMCO, for size and B/M). The panel
        already counts a firm once, under one class, so this is that class's ME."""
        firm = self.firm_of(me.index, f)
        return firm.map(me.groupby(firm).sum(min_count=1))

    def company_me(self, day: pd.Timestamp, f: pd.Timestamp) -> pd.Series:
        """The firm's ME on `day` with every line counted, the price of B/M: an H share's ME scaled
        up by its company's A shares, which trade elsewhere and are outside the universe, at the
        ratio the panel holds for that day. A firm with several lines in the universe (Swire
        Pacific A and B) sums them instead."""
        me = self.panel.me.loc[day]
        scale = self.panel.company.reindex(index=[day], columns=me.index).iloc[0].fillna(1.0)
        return self.firm_me(me * scale.where(~me.index.isin(self.firm.get(self.june_of(f), pd.Series(dtype=object)).index), 1.0), f)

    def fy(self, year: int, june: int) -> pd.DataFrame:
        """Fiscal year `year` as the June `june` formation's statements vintage has it."""
        return self.fy_of(self.fund[june], year)

    @staticmethod
    def fy_of(fund: pd.DataFrame, year: int) -> pd.DataFrame:
        return fund.xs(year, level="fy") if year in fund.index.get_level_values("fy") else fund.iloc[:0].droplevel("fy")


# Each signal returns a frame indexed by symbol with `signal` and `me` (the ME that sets size
# and starts the weights), holding only stocks eligible for the sort.

def _doubted(x: Inputs, since: pd.Series, f: pd.Timestamp, why: str) -> pd.Index:
    """Symbols whose share count jumped unexplained between their `since` date (less a month for
    the share median's window) and f: a jump puts in doubt that one security is behind the
    prices, the shares and the statements. A jump after f is not known on f, so it never
    counts, though a statements vintage fetched later can be the next holder's."""
    j = x.panel.share_jumps
    start = since.reindex(j["symbol"]).to_numpy() - pd.Timedelta(days=31)
    out = pd.Index(sorted(set(j.loc[(j["date"].to_numpy() > start) & (j["date"] <= f).to_numpy(), "symbol"])))
    x.log.setdefault(why, {})[f] = list(out)
    return out


def _june(x: Inputs, f: pd.Timestamp) -> pd.DataFrame:
    """Fiscal year t-1 data with the rules every June sort shares: ME in December t-1 and June
    t (KF's factor file asks it of SMB, HML, RMW and CMA alike), and one security behind the ME
    and the statements from the fiscal year end on."""
    me_dec = x.company_me(x.month_end(pd.Timestamp(f.year - 1, 12, 1)), f)
    d = x.fy(f.year - 1, f.year).assign(me_dec=me_dec, me=x.panel.me.loc[f])
    d = d.drop(_doubted(x, d["fye"], f, "identity in doubt, out of the June sorts"), errors="ignore")
    d = d.drop(x.mixed.get(f.year, []), errors="ignore")
    return d[(d["me"] > 0) & (d["me_dec"] > 0)]


def bm(x: Inputs, f) -> pd.DataFrame:
    d = _june(x, f)
    d = d[d["be"] > 0]
    return d.assign(signal=d["be"] / d["me_dec"])


def op(x: Inputs, f) -> pd.DataFrame:
    d = _june(x, f)
    # KF's eligibility: revenue and at least one of COGS, SG&A, interest
    d = d[(d["be"] > 0) & d["revenue"].notna() & d[["cogs", "sga", "interest"]].notna().any(axis=1)]
    # KF: "divided by the sum of book equity and minority interest", which must be positive
    # (FBIO, MAX and PXED had negative minority interest that flipped the sign)
    denom = d["be"] + d["minority_interest"].fillna(0)
    d = d[denom > 0]
    return d.assign(signal=d["op_profit"] / denom[denom > 0])


def inv(x: Inputs, f) -> pd.DataFrame:
    d = _june(x, f)
    d = d.assign(ta_prev=x.fy(f.year - 2, f.year)["total_assets"])
    d = d[(d["total_assets"] > 0) & (d["ta_prev"] > 0)]
    return d.assign(signal=d["total_assets"] / d["ta_prev"] - 1)


def _dated(x: Inputs, f, signal: pd.Series) -> pd.DataFrame:
    d = pd.DataFrame({"signal": signal, "me": x.panel.me.loc[f]})
    return d[(d["me"] > 0) & d["signal"].notna()]


def devil(x: Inputs, f) -> pd.DataFrame:
    """BE from the latest June formation over the current month-end ME (Asness-Frazzini)."""
    june = x.june_of(f)
    fy = x.fy(june - 1, june)
    be = fy["be"].drop(_doubted(x, fy["fye"], f, "identity in doubt, out of HML_DEVIL"), errors="ignore")
    be = be.drop(x.mixed.get(june, []), errors="ignore")
    return _dated(x, f, (be / x.company_me(f, f).reindex(be.index)).where(be > 0))


def _back(x: Inputs, f, k: int) -> pd.Series:
    """The total return index k trading days before f; nothing when the data starts later
    (a negative position would wrap around to the last days)."""
    i = x.tri.index.get_loc(f) - k
    return x.tri.iloc[i] if i >= 0 else pd.Series(np.nan, index=x.tri.columns)


def prior(x: Inputs, f) -> pd.DataFrame:
    """Ken French's daily Mom: return from day -250 to -21 before the holding day."""
    return _dated(x, f, _back(x, f, 20) / _back(x, f, 250) - 1)


def strev(x: Inputs, f) -> pd.DataFrame:
    """Ken French's daily ST_Rev: return from day -20 to -1 before the holding day."""
    return _dated(x, f, x.tri.loc[f] / _back(x, f, 20) - 1)


MIN_BASE = 1_000  # TWD thousand: a prior-year month under TWD 1 million is too small a base to grow from


def revmom(x: Inputs, f) -> pd.DataFrame:
    """Year-on-year revenue growth of the month due by f, the month before f's: its latest
    figure published before f's day over the prior-year figure the same report gives, so both
    are on one basis when a company recasts its comparatives (Chen, Chen, Hsin and Lee 2014)."""
    r = x.revenue
    r = r[(r["revenue_month"] == (f.to_period("M") - 1).to_timestamp()) & (r["published_on"] < f)]
    r = r.sort_values("published_on", kind="stable").drop_duplicates("yahoo_symbol", keep="last").set_index("yahoo_symbol")
    base = r["revenue_prior_year_month"].astype(float)
    return _dated(x, f, (r["revenue"] / base - 1).where(base >= MIN_BASE))


@dataclass(frozen=True)
class Sort:
    signal: Callable[[Inputs, pd.Timestamp], pd.DataFrame]
    rebalance: str  # "june", "monthly", "daily" or "revenue" (once the month's revenue is out, see revenue_ready)
    statements: bool = False  # reads the June's statements vintage, so waits for it
    june_size: bool = False  # size by the cut the latest June set, not the formation day's
    revenue: bool = False  # reads the market's monthly revenue, so only a market that has it forms the sort


SORTS = {
    "BM": Sort(bm, "june", statements=True),
    "OP": Sort(op, "june", statements=True),
    "INV": Sort(inv, "june", statements=True),
    "PRIOR": Sort(prior, "daily"),  # as KF's daily Mom and ST_Rev; formed monthly they track KF poorly
    "STREV": Sort(strev, "daily"),
    "DEVIL": Sort(devil, "monthly", statements=True),
    # Taiwan's companies file monthly revenue by the 10th
    "REVMOM": Sort(revmom, "revenue", june_size=True, revenue=True),
}


def sort_2x3(d: pd.DataFrame, market: Market, everyone: pd.DataFrame | None = None) -> pd.DataFrame:
    """Size halves and 30/40/30 signal buckets with the market's breakpoint stocks.
    `d` (the sort's eligible stocks) and `everyone` (all stocks with ME that day, which set the
    size cut, as KF's one NYSE median does) are indexed by symbol with me and exchange; `d`
    also has signal. Where they also have firm and firm_me, size is the firm's and each firm
    counts once in the breakpoints, so a firm's classes share its buckets."""
    # np.select would put a missing signal in M. Rounded so stocks whose signals tie (one price
    # path) land alike in every build: a replay's returns can differ from the full build's in
    # the 12th decimal, which put 2728.HK on either side of a STREV breakpoint it tied
    d = d[d["signal"].notna()].assign(signal=lambda x: x["signal"].round(12))
    d = d.assign(firm=d.get("firm", d.index.to_series()), firm_me=d.get("firm_me", d["me"]))
    everyone = d if everyone is None else everyone
    everyone = everyone.assign(me=everyone.get("firm_me", everyone["me"]))
    if "firm" in everyone:
        everyone = everyone.drop_duplicates("firm")
    d = d.assign(size=np.where(d["firm_me"] <= market.size_cut(everyone), "S", "B"))
    firms = d.drop_duplicates("firm")
    # rounded like the signals: with 331 firms the 70th percentile is the 231st's own value, but
    # 0.7 * 330 is 230.99999999999997 in floats, which put it one ulp below SK Hynix's
    lo, hi = firms.loc[market.char_breakpoint_stocks(firms), "signal"].quantile([0.3, 0.7]).round(12)
    bucket = np.select([d["signal"] <= lo, d["signal"] > hi], ["L", "H"], "M")
    return d.assign(bucket=bucket).drop(columns=["firm", "firm_me"])


def _windows(frame: pd.DataFrame, f, days: int) -> pd.DataFrame:
    return frame.loc[:f].iloc[-days:]


def _corr(a: np.ndarray, b: np.ndarray, min_obs: int) -> np.ndarray:
    """Column-wise correlation of a (T x n) with b (T), pairwise-complete."""
    ok = ~np.isnan(a) & ~np.isnan(b)[:, None]
    n = ok.sum(0)
    a0, b0 = np.where(ok, a, 0.0), np.where(ok, b[:, None], 0.0)
    ma, mb = a0.sum(0) / n, b0.sum(0) / n
    cov = (a0 * b0).sum(0) / n - ma * mb
    va, vb = (a0**2).sum(0) / n - ma**2, (b0**2).sum(0) / n - mb**2
    return np.where(n >= min_obs, cov / np.sqrt(va * vb), np.nan)


def bab_betas(lr: pd.DataFrame, mkt_lr: pd.Series, f) -> pd.Series:
    """Frazzini-Pedersen beta at f: 1-year daily vol ratio times 5-year correlation of
    overlapping 3-day log returns, shrunk toward 1."""
    v = _windows(lr, f, BAB_VOL_DAYS)
    vm = mkt_lr.reindex(v.index)
    sd = v.std().where(v.notna().sum() >= BAB_VOL_MIN) / vm.std()
    c = _windows(lr, f, BAB_CORR_DAYS + 2)
    c3 = c.rolling(3).sum().iloc[2:]  # NaN wherever any of the 3 days is missing
    m3 = mkt_lr.reindex(c.index).rolling(3).sum().iloc[2:]
    rho = pd.Series(_corr(c3.to_numpy(), m3.to_numpy(), BAB_CORR_MIN), index=lr.columns)
    return (BAB_SHRINK * rho * sd + (1 - BAB_SHRINK)).dropna()


def bab(x: Inputs, f, mkt: pd.Series, listed: pd.Index | None = None) -> pd.DataFrame:
    """Rank weights: stocks above the median beta rank go to H, below to L, each leg sums to 1.
    Betas are of excess returns, as Frazzini and Pedersen estimate them. A stock needs a trade
    and ME on the formation day, and a listing by then where `listed` is given."""
    rf = 0.0 if x.rf is None else x.rf.reindex(x.panel.ret.index)
    lr = np.log1p(x.panel.ret.sub(rf, axis=0))
    beta = bab_betas(lr, np.log1p(mkt - rf), f)
    ok = x.panel.ret.loc[f].notna() & (x.panel.me.loc[f] > 0)
    if listed is not None:
        ok &= ok.index.isin(listed)
    beta = beta[ok.reindex(beta.index, fill_value=False)]
    z = beta.rank()
    w = z - z.mean()
    leg = np.where(w > 0, "H", "L")
    weight = w.abs() / w.abs().groupby(leg).transform("sum")
    return pd.DataFrame({"signal": beta, "bucket": leg, "me": weight, "size": ""})


READY = 0.9  # a month's revenue is out once this many companies have published it per company that published the months before
BASE = 3  # months before whose largest count of companies publishing, by then, is the base


def revenue_ready(revenue: pd.DataFrame) -> pd.Series:
    """revenue_month -> the day its revenue is out: the first by which READY as many companies
    have published a figure for it as had published one for any of the BASE months before, by
    then, so a month missing from the archive (one company's echo in a new table) cannot lower
    the bar. Taiwan's deadline is the 10th, but the exchange's table can come days later
    (October 2026's on 11-17)."""
    first = revenue.groupby(["revenue_month", "yahoo_symbol"])["published_on"].min()
    by_month = {m: g.droplevel(0).sort_values().to_numpy() for m, g in first.groupby(level="revenue_month")}
    out = {}
    for m, dates in by_month.items():
        before = [by_month.get(m - pd.DateOffset(months=k), dates[:0]) for k in range(1, BASE + 1)]
        ok = [d for i, d in enumerate(dates) if i + 1 >= READY * max(np.searchsorted(b, d, side="right") for b in before)]
        out[m] = pd.Timestamp(ok[0]) if ok else None
    return pd.Series(out, dtype="datetime64[ns]").dropna()


def formation_dates(calendar: pd.DatetimeIndex, start: pd.Timestamp, rebalance: str, ready: pd.Series | None = None) -> list[pd.Timestamp]:
    """A sort's formation days in the calendar from `start`, before its last session (the data's
    last month is still open). A revenue sort forms on the first session on or after the 11th
    and after the previous month's revenue is out (`ready`, revenue_ready), within that month:
    a month whose revenue is not out by its end never forms, and the sort before it holds."""
    if rebalance == "daily":
        return list(calendar[(calendar >= start) & (calendar < calendar[-1])])
    if rebalance == "revenue":
        days = [calendar[(calendar >= m + pd.DateOffset(months=1, days=10)) & (calendar > r) & (calendar <= m + pd.DateOffset(months=2, days=-1))]
                for m, r in ready.items()]
        return [d[0] for d in days if len(d) and start <= d[0] < calendar[-1]]
    ends = pd.Series(calendar, index=calendar).groupby(calendar.to_period("M")).max()
    ends = ends[(ends >= start) & (ends < calendar[-1])]  # the data's last month is still open
    return [d for d in ends if rebalance == "monthly" or d.month == 6]


def sorts_of(market: Market) -> list[str]:
    """The sorts a market forms: all of them and BAB, less any that reads a revenue the market lacks."""
    return [n for n, s in SORTS.items() if market.revenue or not s.revenue] + ["BAB"]


def due(calendar: pd.DatetimeIndex, start: pd.Timestamp, sorts: list[str], ready: pd.Series | None = None) -> list[tuple[pd.Timestamp, str]]:
    """(formation, sort) for every formation the calendar makes due from `start`, a revenue sort's
    once its month is out (`ready`). The calendar runs to the session after the last day formed,
    which closes its month (BAB forms monthly)."""
    rebalance = {name: SORTS[name].rebalance if name in SORTS else "monthly" for name in sorts}
    return [(f, name) for name, r in rebalance.items() for f in formation_dates(calendar, start, r, ready)]


def form(market: Market, x: Inputs, keys: list[tuple[pd.Timestamp, str]], mkt: pd.Series) -> pd.DataFrame:
    """Membership for each (formation, sort) in `keys`, each from the data up to its date."""
    exchange = market.exchange_at
    out = []

    def listed_me(day):
        ex = exchange(x.panel.exchange, day)  # only stocks some snapshot lists by day
        me = x.panel.me.loc[day]
        firm = pd.DataFrame({"firm": x.firm_of(me.index, day), "firm_me": x.firm_me(me, day)})
        return ex, firm, pd.DataFrame({"me": me, "exchange": ex}).join(firm).dropna()

    for f, name in keys:
        if name == "BAB":
            b = bab(x, f, mkt, exchange(x.panel.exchange, f).index)
            out.append(b.assign(formation=f, sort="BAB", exchange="", firm=x.firm_of(b.index, f)))
        else:
            ex, firm, everyone = listed_me(f)
            if SORTS[name].june_size:
                everyone = listed_me(x.month_end(pd.Timestamp(f.year if f.month >= 7 else f.year - 1, 6, 1)))[2]
            d = SORTS[name].signal(x, f)[["signal", "me"]].assign(exchange=ex).join(firm).dropna(subset=["exchange"])
            out.append(sort_2x3(d, market, everyone).assign(formation=f, sort=name, firm=d["firm"]))
        x.formed.append((f, name))
    if not out:
        return pd.DataFrame(columns=COLUMNS)
    m = pd.concat(out).rename_axis("symbol").reset_index()
    return m[COLUMNS]
