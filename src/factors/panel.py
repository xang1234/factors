"""Daily date x symbol panels: total returns, split-consistent shares, market equity.

Yahoo is untrusted input, so it is cleaned here and nowhere else. What the cache shows
(US and JP, 2019-2026), and what each case does:
- a single bad tick reverses the next day (ANEB 0.336 -> 0.001 -> 0.33, ENSV 0.05 -> 0.0042 ->
  0.042): masked,
- Yahoo applies a split to only part of the history: the bars on the old basis are rebased by
  a split recorded within 30 days of the break, before or after (2723.HK's 10-for-1 of
  2026-10-06 is dated 10-16). A split recorded after the break's night is known only from its
  own night, which restates the day (pipeline._own). NFE's 1-for-50 of September 2026 reaches
  back to January 2026 only (1.14 -> 55.5 on 2026-01-02, and twelve more stocks break that day);
  a split eight months on cannot explain it, so that day's return is unknown,
- a fall of over 90% is a real crash (ABOS, OST, XHLD; shares unchanged) and stays a return,
- a rise of over 10x that no recorded split explains is an unrecorded reverse split or a new
  security on a recycled ticker (BESS 0.07 -> 5.00), or a squeeze-out's consolidation (3676.T):
  that day's return is unknown, and its ME takes the close before it. Under 10x
  it stays a return: the share report that would tell a split from a rally comes weeks later,
  and the 19 US moves a rule using it flagged were all real dilution crashes,
- a special dividend halves the close while adj_close carries on (VISN, MBI): the total
  return is adj_close's; an adj_close that jumps while the close does not (BGMS) is the error,
- Yahoo has a few days of a board for a handful of its stocks only (KR 2025-09-19: 2 of 2,552;
  TW 2025-08-01: 4 of 1,987; both exchanges traded that day): that board's bars that day are
  dropped, so the next day's return spans both and those few stocks do not make up the day's
  market. Each board is judged against its own last 21 days, so a pooled market keeps the days
  one exchange alone trades (HK and SG pooled, on a Hong Kong holiday).
Each day's values use data dated up to the next session and no later, and a session's bars
count from the night after it (Yahoo fills them overnight, yf.settled), so a day is final the night
after its next session (the ledger seals it then). `build(asof=c)` replays what the run at c kept.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from factors.sources import yf

JUMP = np.log(10)  # a 10x one-day move on an exchange listing is a data break or a crash
TICK = np.log(2)  # a move this big that the next day takes back is a bad print
ADJ_JUMP = np.log(2)  # adj_close and close returns differ by a dividend, rarely half the price
SPLIT_MATCH = np.log(1.5)  # a break within this of a recorded split ratio is that split
SPLIT_LAG = pd.Timedelta(days=30)  # how far a recorded split's date may be from the break it explains
SHARE_WINDOW = 21  # trading days in the rolling median that drops stale share reports
STALE_SHARES = pd.Timedelta(days=730)  # how long a share count stands without a newer one
SHARE_JUMP = np.log(2.5)  # a count that moves this much between reports with no inverse price move
GAP_DAY = 0.5  # a board's day with bars for under this share of its last 21 days' median is a hole in Yahoo's data


# bad print masked, 10x rise unexplained (return unknown), share count jumped, stale price, ME
# counted under another class of the firm (one_class)
FLAGS = {"T": 1, "U": 2, "J": 4, "S": 8, "C": 16}
STALE = 10  # identical closes in a row that make the repeats a stale price, not an illiquid stock's


@dataclass
class Panel:
    ret: pd.DataFrame  # daily total return since the last price; NaN on days without a price and on unknown days
    me: pd.DataFrame  # close x shares on the close's split basis, in the market's currency
    exchange: pd.DataFrame  # listings rows: symbol, exchange, asof
    log: dict = field(default_factory=dict)  # cleaning and coverage counts
    # days (symbol, date) the share count jumped with no price move to explain it: a
    # recycled ticker's new security (BNY), a merger partner's count, or a reporting switch
    share_jumps: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["symbol", "date"]))
    priced: pd.DataFrame | None = None  # days with a price, where each return's interval starts
    flags: pd.DataFrame | None = None  # date x symbol bitmask of FLAGS
    # (symbol, date): a night that tells something about earlier days of the symbol, so a later
    # night can compute those days differently: a split recorded, a break rebased by an earlier one
    events: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["symbol", "date"]))
    holes: pd.MultiIndex | None = None  # (date, board) days dropped as holes in Yahoo's data
    # date x symbol: the night the cache first held a bar (yf._seen); NaT, the research cache's,
    # on time. `arrived`: date -> the night its session's first bar came, among the symbols the
    # cache held before it (NaT on time); `late`: (symbol, date, night) bars that came after their
    # session did
    seen: pd.DataFrame | None = None
    arrived: pd.Series | None = None
    late: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["symbol", "date", "night"]))
    # home market -> its sessions: one, "", except in a pooled market (HKSG), whose lines are
    # cleaned on their home market's sessions
    sessions: dict = field(default_factory=dict)
    # date x symbol: company shares over this line's, where the company has lines listed
    # elsewhere (an H share's A shares). B/M takes the company's ME, size and weights this line's
    company: pd.DataFrame = field(default_factory=pd.DataFrame)


def _step(level: pd.DataFrame) -> pd.DataFrame:
    """Change since each column's previous valid value, on valid days."""
    return level - level.ffill().shift(1)


def _clean(close: pd.DataFrame, adj: pd.DataFrame, splits: pd.DataFrame, log: dict,
           quoted: tuple[pd.DataFrame, pd.DataFrame] | None = None, volume: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, list]:
    """(close on the latest split basis, daily log return, flags, events). Each day's return
    uses data dated up to the next session and no later, so it is final the night after. A break
    rebased by a split, and the STALE-th session of one price, change earlier days from that night
    on: those (symbol, date) are the events. `quoted` is close and adj_close in the currency each
    line is quoted in, where `close` is converted. `volume` is shares traded, where Yahoo gave it."""
    close = close.where(close > 0)
    # A price unchanged for STALE sessions with no trade over the run is no price: a suspension
    # Yahoo repeats (HK, SG), or a series it stopped updating (000300.KS from its first bar). Its
    # repeats are unknown, and the next trade carries the move. A run in which a repeat traded is a
    # thin stock's price (SGX's), whose zero returns stand; volume missing (bars cached before
    # volume was) is no trade. Known on the night of the STALE-th close, which changes the repeats
    # before it, and undone the night a repeat trades: both are events.
    qc, qa = quoted or (close, adj)  # judged as quoted: a repeated USD close moves with FX once converted
    traded = (volume if volume is not None else close * np.nan).reindex(index=close.index, columns=close.columns).gt(0)
    same = (qc == qc.shift(1)) & (qa == qa.shift(1)) & close.notna()
    so_far = lambda x: (c := (same & x).cumsum()) - c.where(~same).ffill().fillna(0)  # in the run, up to each day
    run, trades = so_far(True), so_far(traded)
    whole = lambda x: x.where(same & ~same.shift(-1, fill_value=False)).bfill().where(same)  # over the whole run
    stale = same & (whole(run) >= STALE - 1) & whole(trades).eq(0)
    log[f"prices unchanged for {STALE} sessions or more, repeats unknown"] = f"{int(stale.sum().sum())} stock-days in {int(stale.any().sum())} symbols"
    close = close.mask(stale)
    # The dividend in a return is the step in adj_close / close. Where adj_close is missing or
    # negative (PARA for months, AVZO's first 270 days) the close's return stands, and the ratio's
    # step lands on the day it is next known.
    ratio = np.log(adj.where(adj > 0) / close)

    def log_returns(close):
        # rounded so a move of exactly 2x or 10x is judged alike on any split basis: put back
        # on an older one (yf.load_prices asof), CAPS's 10 -> 20 lands a hair above log(2)
        return (_step(np.log(close)) + ratio.where(close.notna()).ffill().diff().fillna(0.0)).round(12)

    # a bad print: a 10x move the next day reverses, or one over 2x (an exact 2x too, since log 2
    # rounds above TICK) it takes back to within 1.5x (ENSV, SCPX: 144 such pairs in the cache since
    # 2019, 56% under $1). Judged on the price as quoted, so a line converted at a rate that moved
    # (every line of a pooled market in USD) is judged as its home market judges it
    qclose = qc.where(close.notna())
    lr = (_step(np.log(qclose)) + np.log(qa.where(qa > 0) / qclose).where(qclose.notna()).ffill().diff().fillna(0.0)).round(12)
    nxt = lr.shift(-1)  # the next session only: a reversal after a gap could be a real move
    spike = (np.sign(lr) != np.sign(nxt)) & (
        ((lr.abs() > JUMP) & (nxt.abs() > JUMP)) | ((lr.abs() > TICK) & (nxt.abs() > TICK) & ((lr + nxt).abs() < SPLIT_MATCH)))
    log["bad ticks masked"] = int(spike.sum().sum())
    close = close.mask(spike)
    lr, lc = log_returns(close), _step(np.log(close)).round(12)

    rebase = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    unknown = pd.DataFrame(False, index=close.index, columns=close.columns)
    rebased, unexplained, crashes, events = [], [], [], []
    for day, s in lr[lr.abs() > JUMP].stack().dropna().index:
        q = splits[s][(splits[s] > 0) & (splits[s] != 1) & ((splits.index - day).to_series(index=splits.index).abs() <= SPLIT_LAG)] if s in splits else pd.Series()
        miss = (lc.at[day, s] + np.log(q)).abs()
        if len(miss) and miss.min() < SPLIT_MATCH:
            rebase.at[day, s] = -np.log(q[miss.idxmin()])
            rebased.append(f"{s} {day:%Y-%m-%d}")
            events.append((s, day))
        elif lr.at[day, s] > 0:
            unknown.at[day, s] = True
            unexplained.append(f"{s} {day:%Y-%m-%d}")
        else:
            crashes.append(s)
    log["bars on an old split basis, rebased by a split recorded within 30 days"] = f"{len(rebased)} ({', '.join(rebased[:12])})"
    log["rises over 10x no recorded split explains, that day's return unknown"] = f"{len(unexplained)} ({', '.join(unexplained[:12])})"
    log["falls over 90% kept as returns"] = f"{len(crashes)} ({', '.join(sorted(set(crashes))[:12])})"
    close = close * np.exp(rebase[::-1].cumsum()[::-1].shift(-1, fill_value=0.0))
    lr, lc = log_returns(close), _step(np.log(close)).round(12)
    # when the two disagree by over 2x, the smaller move is the return: a special dividend's
    # adj_close, or the close when adj_close alone jumps
    split = (lr - lc).abs() > ADJ_JUMP
    log["days adj_close and close disagree over 2x, smaller move kept"] = int(split.sum().sum())
    lr = lr.where(~split | (lr.abs() <= lc.abs()), lc)
    flags = spike.astype("int8") * FLAGS["T"] + unknown.astype("int8") * FLAGS["U"] + stale.astype("int8") * FLAGS["S"]
    looked = same & run.eq(STALE - 1) & trades.eq(0)  # the night the run looked stale
    cleared = same & traded & trades.eq(1) & run.ge(STALE)  # the night a trade showed it was not
    events += list((looked | cleared).stack().loc[lambda x: x].index.swaplevel())
    return close, lr.mask(unknown), flags, events


def _split_factor(splits: pd.DataFrame, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Product of split ratios with ex-date after each date: multiply a raw share count dated
    d by this to put it on today's split-adjusted price basis."""
    ratio = splits.where(splits > 0).fillna(1.0)
    after = np.exp(np.log(ratio)[::-1].cumsum()[::-1].shift(-1, fill_value=0.0))
    # a report dated on a weekend takes the prior session's factor, so Monday's split counts; one
    # dated before the first session takes every split since (the first session's)
    return after.reindex(dates, method="ffill").fillna(after.iloc[0] if len(after) else 1.0).fillna(1.0)


SNAP = np.log(1.05)  # a report within 5% of a split's old or new count is on that basis
SNAP_BEFORE, SNAP_AFTER = pd.Timedelta(days=45), pd.Timedelta(days=120)


def _snap(rows: pd.DataFrame, splits: pd.DataFrame) -> pd.DataFrame:
    """Reports (date, symbol, shares, adjusted) with those Yahoo misdates around a recorded split
    put on its basis. The split is known on its ex-date, which restates the days before it
    (pipeline._own). `old` is the last count reported over 45 days before the ex-date.
    - A report in those 45 days that already shows the new count (8053.T, 2026-06-26 for 06-29;
      6919.TW, 2025-06-10 for 07-14) stands for the old count until the ex-date, where a copy on
      the new basis is added.
    - A report after the ex-date back at the old count, once one has shown the new count, is
      stale (8766.T, 8035.T, 4471.T and 7282.T in October 2026) and is put on the new basis.
    Other reports stand: a spin-off Yahoo books as a split (CTVA, DD) never shows the new count,
    and an offering after a reverse split (SBET) lands nowhere near the old one."""
    q = splits.where(splits > 0)
    events = q.where(np.log(q).abs() > np.log(1.5)).stack().dropna()
    rows = rows.sort_values("date", kind="stable").reset_index(drop=True)
    added = []
    for (day, s), q in events.items():
        mine = rows[rows["symbol"] == s]
        before = mine[mine["date"] < day - SNAP_BEFORE]
        if before.empty:
            continue
        old, old_adjusted = before["shares"].iloc[-1], before["adjusted"].iloc[-1]
        near = mine[(mine["date"] >= day - SNAP_BEFORE) & (mine["date"] <= day + SNAP_AFTER)]
        seen_new = False
        for i, r in near.iterrows():
            is_new = abs(np.log(r["shares"] / (old * q))) < SNAP
            if is_new and r["date"] < day:
                added.append({"date": day, "symbol": s, "shares": r["shares"], "adjusted": r["adjusted"] / q})
                rows.at[i, "adjusted"] = old_adjusted
            elif r["date"] >= day and seen_new and abs(np.log(r["shares"] / old)) < SNAP:
                rows.at[i, "adjusted"] = r["adjusted"] * q
            seen_new |= is_new
    return pd.concat([rows, pd.DataFrame(added, columns=rows.columns)], ignore_index=True)


def _shares(raw: pd.DataFrame, splits: pd.DataFrame, close: pd.DataFrame, calendar: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily shares on the price's split basis, and the days that count jumped unexplained.
    Raw Yahoo counts are as reported, so a count dated before a split is multiplied up; the
    rolling median drops the stale pre-split reports Yahoo keeps posting for a few days after
    an ex-date. A day takes only reports dated on or before it."""
    raw = raw.assign(date=raw["date"].dt.normalize())
    raw = raw[raw["shares"] > 0]
    splits = splits.reindex(columns=sorted(raw["symbol"].unique()))
    factor = _split_factor(splits, pd.DatetimeIndex(raw["date"].unique()).sort_values()).stack()
    raw = raw.assign(adjusted=raw["shares"].to_numpy() * factor.reindex(pd.MultiIndex.from_frame(raw[["date", "symbol"]])).fillna(1.0).to_numpy())
    adjusted = _snap(raw, splits).groupby(["date", "symbol"])["adjusted"].median().unstack()
    # Yahoo's reports can pause for a year (CVNA has none from 2024-09 to 2025-09). Once splits
    # are folded in, a count up to two years old beats a missing one.
    days = adjusted.index.union(calendar)
    full = adjusted.reindex(days)
    seen = pd.DataFrame(np.where(full.notna(), days.to_numpy()[:, None], np.datetime64("NaT", "ns")), index=days, columns=full.columns).ffill()
    daily = full.ffill().where(seen.rsub(days.to_series(), axis=0) <= STALE_SHARES).reindex(calendar)
    daily = daily.rolling(SHARE_WINDOW, min_periods=1).median()
    # The median steps once when a count really changes. A dilution or an unrecorded split moves
    # the close the other way within two windows, leaving ME whole; anything else that moves the
    # count 2.5x is another security's count or a reporting switch.
    step = np.log(daily).diff().round(12)
    px = np.log(close.reindex(columns=daily.columns).ffill())
    big = step.abs() > SHARE_JUMP
    offset = (step + px - px.shift(2 * SHARE_WINDOW)).abs() <= SHARE_JUMP
    jumps = (big & ~offset).stack().loc[lambda s: s].index.to_frame(index=False, name=["date", "symbol"])
    return daily, jumps[~_lags_a_split(jumps, step, splits, calendar)][["symbol", "date"]]


def _lags_a_split(jumps: pd.DataFrame, step: pd.DataFrame, splits: pd.DataFrame, calendar: pd.DatetimeIndex) -> np.ndarray:
    """Jumps that are a recorded split's reporting lag: a step by the split's ratio while
    reports around it are still on the old basis (7011.T in April 2024: the old count again on
    the ex-date, the new one two weeks later). The split must be recorded by the jump's next
    session, and the jump fall within the window _snap watches plus the median's lag."""
    q = splits.where(splits > 0)
    events = q.where(np.log(q).abs() > np.log(1.5)).stack().dropna()
    nxt = pd.Series(calendar[1:].append(calendar[-1:]), index=calendar)
    out = np.zeros(len(jumps), dtype=bool)
    for i, (d, s) in enumerate(zip(jumps["date"], jumps["symbol"])):
        e = events[events.index.get_level_values(1) == s]
        ex = e.index.get_level_values(0)
        near = (ex <= nxt[d]) & (ex >= d - SNAP_AFTER - pd.Timedelta(days=31))
        out[i] = bool(near.any() and (abs(abs(step.at[d, s]) - np.log(e[near]).abs()) < SPLIT_MATCH).any())
    return out


def june_year(days: pd.DatetimeIndex, calendar: pd.DatetimeIndex | None = None) -> np.ndarray:
    """The June formation in force on each day: year y from June's last session to the day
    before the next one's. A day's next session comes from `calendar` (the market's sessions,
    `days` by default), and past its end is the next business day."""
    days = pd.DatetimeIndex(days)
    cal = pd.DatetimeIndex(days if calendar is None else calendar).sort_values()
    pos = cal.searchsorted(days, side="right")
    nxt = pd.DatetimeIndex(np.where(pos < len(cal), cal.to_numpy()[np.minimum(pos, len(cal) - 1)], (days + pd.offsets.BDay(1)).to_numpy()))
    last_june_day = (days.month == 6) & (nxt.month != 6)
    return np.where((days.month > 6) | last_june_day, days.year, days.year - 1)


def one_class(me: pd.DataFrame, firms: dict[int, pd.Series], listed: pd.DataFrame | None = None) -> pd.DataFrame:
    """ME with each multi-class company counted once. Yahoo gives every class the company's total
    count (33 of 33 active US dual-class firms), so each class's ME is the firm's. Each day keeps
    the first class alphabetically that has ME and is listed that day (`listed`, date x symbol),
    whatever the classes' prices or report dates do: a ticker Yahoo still prices after the
    listing dropped it never takes the place of the one listed. A day none is listed keeps the
    first with ME. `firms` maps a June year (see june_year) to symbol -> firm from that year's vintage;
    days before the first June's take its map (the price history starts weeks before June 2019's)."""
    me = me.copy()
    year = np.maximum(june_year(me.index), min(firms, default=0))
    on = None if listed is None else listed.reindex(index=me.index, method="ffill").reindex(columns=me.columns).astype(float).fillna(0).astype(bool)
    first = lambda has: has & has.cumsum(axis=1).eq(1)
    for june, firm in firms.items():
        rows = year == june
        for _, g in firm.groupby(firm):
            cols = sorted(c for c in g.index if c in me.columns)
            if len(cols) > 1 and rows.any():
                m = me.loc[rows, cols]
                has = m.notna() if on is None else m.notna() & on.loc[rows, cols]
                keep = first(has) | (first(m.notna()) & ~has.any(axis=1).to_numpy()[:, None])
                me.loc[rows, cols] = m.where(keep)
    return me


def as_of(p: pd.DataFrame, asof: pd.Timestamp) -> tuple[pd.DataFrame, pd.Series]:
    """Cached bars (date, symbol, close, adj_close, splits) as Yahoo served them to the run at
    `asof`, and per symbol the factor multiplied back into them: none dated after the last session
    it kept (yf.last_kept), and closes put back on
    that day's split basis. Yahoo divides every bar before a
    split by its ratio once it applies the split, so a later split's ratio is multiplied back,
    unless the bars still break by it where _clean would rebase them (a move over 10x within
    SPLIT_MATCH of the ratio, within SPLIT_LAG of its date): Yahoo has not applied it yet
    (JAGX's 1-for-15 of 2026-09-17, SPWR's 1-for-35 of 2026-11-18, 2723.HK's 10-for-1 dated ten
    days after its break), and they stand as they were."""
    p = p.sort_values(["symbol", "date"])
    lc = np.log(p["close"]).groupby(p["symbol"]).diff()
    kept = (p["date"] <= yf.last_kept(asof)) & yf.held(p, asof)  # and only the bars the cache held then
    later = p[~kept & (p["splits"] > 0) & (p["splits"] != 1)]
    undo = pd.Series(1.0, index=p["symbol"].unique())
    for s, d, q in later[["symbol", "date", "splits"]].itertuples(index=False):
        near = (p["symbol"] == s) & (p["date"] >= d - SPLIT_LAG) & (p["date"] <= d + SPLIT_LAG)
        if not ((lc[near].abs() > JUMP) & ((lc[near] + np.log(q)).abs() < SPLIT_MATCH)).any():
            undo[s] *= q
    f = p["symbol"].map(undo)
    p = p.assign(close=p["close"] * f, adj_close=p["adj_close"] * f)
    return p[kept].reset_index(drop=True), undo


def _lines(lines: pd.DataFrame, calendar: pd.DatetimeIndex, splits: pd.DataFrame, undo: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(this line's shares, company over line shares) per day, for lines whose company has
    shares beyond them, from the latest quote snapshot dated on or before each day. A snapshot
    that did not quote a symbol keeps the one before. Days before the first snapshot take the
    first: the research backfill's known limit, since a quote is a count as of its fetch.
    A snapshot's count is on its own day's split basis, so like a share report it is put on the
    prices' basis: times the splits recorded after it (`splits`, the whole cache), over those
    a replay multiplied back into the prices (`undo`, see as_of)."""
    f = _split_factor(splits.reindex(columns=lines["symbol"].unique()), pd.DatetimeIndex(sorted(lines["asof"].unique()))).stack()
    f = f.reindex(pd.MultiIndex.from_frame(lines[["asof", "symbol"]])).fillna(1.0).to_numpy() / lines["symbol"].map(undo).fillna(1.0).to_numpy()
    w = lines.assign(listed=lines["listed"] * f, company=lines["company"] * f).pivot_table(index="asof", columns="symbol", values=["listed", "company"])
    first = w.index[0]
    w = w.reindex(w.index.union(calendar)).ffill()
    w.loc[w.index < first] = w.loc[first].to_numpy()
    w = w.reindex(calendar)
    on = w["company"] > w["listed"]
    return w["listed"].where(on), (w["company"] / w["listed"]).where(on)


def _counts(symbols: list[str], asof: pd.Timestamp | None, sources: pd.DataFrame | None = None) -> pd.DataFrame:
    """Share reports of each issuer in `symbols`: each of its tickers' within its span of it
    (`sources`, issuers.Issuers.shares: symbol, ticker, start, end, rank), a later ticker's
    replacing an earlier one's from its first report. A recycled ticker's reports before its later
    issuer listed are the earlier issuer's (PARA's, Paramount's), so the later issuer's own, under
    the ticker it moved from (BNZI), stand for it. Without sources each symbol is its own ticker."""
    src = sources[sources["symbol"].isin(set(symbols))] if sources is not None else pd.DataFrame(
        {"symbol": symbols, "ticker": symbols, "start": pd.NaT, "end": pd.NaT, "rank": 0})
    raw = yf.load_shares(sorted(set(src["ticker"])), asof).rename(columns={"symbol": "ticker"})
    m = raw.merge(src, on="ticker")
    m = m[(m["start"].isna() | (m["date"] >= m["start"])) & (m["end"].isna() | (m["date"] < m["end"]))]
    # each report stands until a later-ranked ticker of its issuer has one of its own
    first = m.groupby(["symbol", "rank"])["date"].min().rename("first").reset_index().sort_values(["symbol", "rank"], ascending=[True, False])
    until = first.assign(until=first.groupby("symbol")["first"].shift())
    until["until"] = pd.to_datetime(until.groupby("symbol")["until"].cummin())
    m = m.merge(until[["symbol", "rank", "until"]], on=["symbol", "rank"])
    return m.loc[m["until"].isna() | (m["date"] < m["until"]), ["date", "symbol", "shares"]].reset_index(drop=True)


def _sourced(src: pd.DataFrame, asof: pd.Timestamp | None, whole: bool) -> tuple[pd.DataFrame, pd.DataFrame | None, pd.Series]:
    """Each issuer's bars from its sources (symbol, ticker, version, start, end:
    issuers.Issuers.prices): (bars as the run at `asof` kept them, see as_of; the whole cache's,
    where `whole`; the split factor multiplied back, per issuer), each file put back on its basis
    before the window is cut, since Yahoo applies a split to the whole file."""
    have = yf.archives() if src["version"].notna().any() else {}
    src = src.assign(file=[yf.kept_at(t, v if pd.notna(v) else None, have) for t, v in zip(src["ticker"], src["version"])])
    # object even with no source (an issuer with no bars to replay that night, Gemini 6g P0-1)
    src = src.assign(key=pd.Series([t if pd.isna(f) else f"{t}@{f:%Y%m%d}" for t, f in zip(src["ticker"], src["file"])], index=src.index, dtype=object))
    old = src.loc[src["file"].notna(), ["ticker", "file", "key"]].drop_duplicates("key")
    raw = pd.concat([yf.load_prices(sorted(set(src.loc[src["file"].isna(), "ticker"]))),
                     *(yf.load_replaced(t, f).assign(symbol=k) for t, f, k in old.itertuples(index=False))], ignore_index=True)
    p, undo = (raw, pd.Series(dtype=float)) if asof is None else as_of(raw, asof)

    def cut(bars):
        m = bars.merge(src[["key", "symbol", "start", "end"]], left_on="symbol", right_on="key", suffixes=("_key", ""))
        m = m[(m["start"].isna() | (m["date"] >= m["start"])) & (m["end"].isna() | (m["date"] < m["end"]))]
        return m.drop(columns=["symbol_key", "key", "start", "end"]).reset_index(drop=True)

    by = src.drop_duplicates("symbol").set_index("symbol")["key"]
    return cut(p), cut(raw) if whole else None, undo.reindex(by.to_numpy()).set_axis(by.index).fillna(1.0)


def build(listings: pd.DataFrame, firms: dict[int, pd.Series] | None = None, asof: pd.Timestamp | None = None,
          price_fx: pd.DataFrame | None = None, lines: pd.DataFrame | None = None,
          calendar: dict[str, pd.DatetimeIndex] | None = None, holes: pd.MultiIndex | None = None, listed: pd.DataFrame | None = None,
          issuers=None) -> Panel:
    """The panel from the fetch cache, or from what it held on `asof` (see as_of). `price_fx`
    (date x symbol) converts the prices of lines quoted in another currency into the market's.
    `lines` (asof, symbol, listed, company: quote snapshots, see quotes.other_lines) gives the
    counts of lines whose company has lines listed elsewhere: Yahoo's series for them counts
    every line, so ME takes this line's count. A panel of a few of the market's symbols takes
    the market's `calendar` and board `holes`, so each day's next session is the market's.
    `listed` (date x symbol) is each day's listing, which picks a firm's class (one_class).
    `issuers` (issuers.Issuers) says where each issuer's bars and share reports are, the
    listings' symbols being issuers; without it each symbol is a ticker.
    A pooled market's listings
    name each line's `home` market, and each home's lines are cleaned on its own sessions (`calendar`,
    home -> sessions, as the full panel's `sessions` has them), so a stale run or a bad print's
    reversal is judged session to session, not across the other market's holidays."""
    symbols = sorted(listings["symbol"].unique())
    log: dict = {"symbols in universe": len(symbols)}
    src = (issuers.prices(None if asof is None else pd.Timestamp(asof).normalize(), symbols) if issuers is not None else
           pd.DataFrame({"symbol": symbols, "ticker": symbols, "version": pd.NaT, "start": pd.NaT, "end": pd.NaT}))
    p, cached, undo = _sourced(src[src["symbol"].isin(set(symbols))], asof, lines is not None and len(lines) > 0)
    log["symbols with prices"] = p["symbol"].nunique()
    board = p["symbol"].map(listings.drop_duplicates("symbol", keep="last").set_index("symbol")["exchange"])
    if holes is None:
        bars = p.groupby(["date", board]).size().unstack(fill_value=0)
        holes = ((bars > 0) & (bars < GAP_DAY * bars.rolling(21, min_periods=1).median())).stack()
        holes = holes[holes].index
        log["board days Yahoo has for under half the board's usual stocks, dropped"] = (
            f"{len(holes)} ({', '.join(f'{d:%Y-%m-%d} {b} {bars.at[d, b]}' for d, b in holes[-12:])})")
    p = p[~pd.MultiIndex.from_arrays([p["date"], board]).isin(holes)]
    p = p.assign(volume=p["volume"] if "volume" in p else np.nan)
    home = p["symbol"].map(listings.drop_duplicates("symbol", keep="last").set_index("symbol")["home"]) if "home" in listings else pd.Series("", index=p.index)
    if calendar is None:
        calendar = {h: pd.DatetimeIndex(sorted(set(d))) for h, d in p["date"].groupby(home.to_numpy())}
    calendar = {h: d[d <= (d[-1] if asof is None else yf.last_kept(asof))] for h, d in calendar.items() if len(d)}
    days = pd.DatetimeIndex(sorted(set().union(*calendar.values()))) if calendar else pd.DatetimeIndex([])
    wide = {k: p.pivot(index="date", columns="symbol", values=k).reindex(days) for k in ("close", "adj_close", "splits", "volume")}
    seen, arrived, late = _arrivals(p, days)
    quoted = wide["close"].where(wide["close"] > 0), wide["adj_close"]
    if price_fx is not None and len(price_fx.columns):
        # a day without a rate has no price in the market's currency
        fx = price_fx.reindex(wide["close"].index, method="ffill").reindex(columns=wide["close"].columns, fill_value=1.0)
        wide["close"], wide["adj_close"] = wide["close"] * fx, wide["adj_close"] * fx
        log["symbols priced in another currency, converted at each day's rate"] = (
            f"{len(price_fx.columns)} ({', '.join(price_fx.columns[:30])})")
    of = pd.Series(home.to_numpy(), index=p["symbol"].to_numpy()).groupby(level=0).first().reindex(wide["close"].columns)
    parts, rebased = [], []
    for h, sessions in calendar.items():
        at = lambda x, h=h, sessions=sessions: x.loc[sessions, of.index[of == h]]
        sub = log if len(calendar) == 1 else {}
        c, r, f, e = _clean(at(wide["close"]), at(wide["adj_close"]), at(wide["splits"]), sub, (at(quoted[0]), at(quoted[1])), at(wide["volume"]))
        log |= {f"{k} ({h})": v for k, v in sub.items()} if sub is not log else {}
        parts.append((c, r, f))
        rebased += e
    whole = lambda i: pd.concat([part[i].reindex(days) for part in parts], axis=1).reindex(columns=wide["close"].columns)
    close, lr, flags = whole(0), whole(1), whole(2).fillna(0).astype("int8")
    recorded = wide["splits"].where(lambda q: (q > 0) & (q != 1)).stack().dropna().index.swaplevel()
    events = pd.DataFrame([*recorded, *rebased], columns=["symbol", "date"]).drop_duplicates()
    # a day without a price is unknown, not a zero return: the next trade carries the move
    ret = np.expm1(lr)
    shares, jumps = _shares(_counts(symbols, asof, issuers.shares() if issuers is not None else None), wide["splits"], close, close.index)
    # a count that jumps before the ticker has any price is no evidence about the stock it later
    # names (LIFE: cached prices from 2026, the old holder's counts from 2019)
    priced = close.notna().cummax()
    jumps = jumps[jumps["symbol"].isin(close.columns)]
    jumps = jumps[np.asarray(priced.to_numpy()[priced.index.get_indexer(jumps["date"]), priced.columns.get_indexer(jumps["symbol"])], dtype=bool)]
    company = pd.DataFrame(index=close.index)
    if lines is not None and len(lines):
        line_shares, company = _lines(lines, close.index, cached.pivot(index="date", columns="symbol", values="splits"), undo)
        on = line_shares.notna()
        shares = shares.reindex(columns=shares.columns.union(on.columns))
        shares = shares.mask(on.reindex(columns=shares.columns, fill_value=False), line_shares.reindex(columns=shares.columns))
        # the series Yahoo gives such a line tracks the A/H premium, so its steps say nothing
        hit = jumps["symbol"].isin(on.columns)
        on_day = np.zeros(len(jumps), dtype=bool)
        on_day[hit.to_numpy()] = on.to_numpy()[on.index.get_indexer(jumps.loc[hit, "date"]), on.columns.get_indexer(jumps.loc[hit, "symbol"])]
        jumps = jumps[~on_day]
        ratio = company.stack()
        log["lines whose company has shares beyond them (A or unlisted domestic shares): ME on this line's count "
            "from the latest quote snapshot, the first for days before it; B/M on the company's"] = (
            f"{on.any().sum()}, company over line shares median {ratio.median():.2f}, max {ratio.max():.1f}, "
            f"snapshots {', '.join(f'{d:%Y-%m-%d}' for d in sorted(set(lines['asof'])))}")
    log["share reports that jumped 2.5x with no price move to explain it"] = f"{len(jumps)} in {jumps['symbol'].nunique()} symbols"
    log["symbols with prices and shares"] = int(shares.reindex(columns=close.columns).notna().any().sum())
    # the last close stands for up to five sessions without a trade. A rise no split explains (U)
    # may be a price on a basis the count is not (3676.T's squeeze-out close of 2026-12-10, its
    # consolidation's 3 million times the day before, on no trade): ME takes the close before it
    unknown = (flags & FLAGS["U"]).astype(bool)
    basis = close.mask(unknown, close.mask(unknown).ffill(limit=5).shift(1))
    me = (basis.ffill(limit=5) * shares.reindex(columns=close.columns)).where(lambda x: x > 0)
    if firms:
        whole = me
        me = one_class(me, firms, listed)
        flags = flags.reindex(index=me.index, columns=me.columns, fill_value=0) | (whole.notna() & me.isna()).astype("int8") * FLAGS["C"]
    log["split ex-dates since 2020 with ME both sides; ME moved >1.5x beyond the day's return"] = _split_check(wide["splits"], me, ret)
    bits = flags.to_numpy(dtype="int8").copy()
    bits[flags.index.get_indexer(jumps["date"]), flags.columns.get_indexer(jumps["symbol"])] |= FLAGS["J"]
    flags = pd.DataFrame(bits, index=flags.index, columns=flags.columns)
    return Panel(ret=ret, me=me, exchange=listings, log=log, share_jumps=jumps, priced=close.notna(), flags=flags, company=company,
                 events=events, holes=holes, sessions=calendar, seen=seen, arrived=arrived, late=late)


def _arrivals(p: pd.DataFrame, days: pd.DatetimeIndex) -> tuple[pd.DataFrame | None, pd.Series | None, pd.DataFrame]:
    """When each bar reached the cache (yf._seen; NaT: the research cache's, on time), date x
    symbol; when each session did, its first bar's night among the symbols the cache held before
    that day (a symbol's first night is its earliest bar's; NaT if any is the research cache's), or
    among all its bars where none was (NaT if any came on time); and the bars that came after their
    session (symbol, date, night). A session late as a whole moves the nights that seal the days
    around it (pipeline); a bar later than its session's is an event on its own, so a new file's
    history is one, and never moves when the rest of the market arrived."""
    late = pd.DataFrame(columns=["symbol", "date", "night"])
    if "seen" not in p or not p["seen"].notna().any():
        return None, None, late
    seen = p.pivot(index="date", columns="symbol", values="seen").reindex(days).astype("datetime64[ns]")
    bar = p.pivot(index="date", columns="symbol", values="close").reindex(index=days, columns=seen.columns).notna()
    born = seen.where(bar).min().where(~(seen.isna() & bar).any())  # each symbol's first night, NaT: held since the research cache
    existed = pd.DataFrame(born.isna().to_numpy() | (born.to_numpy()[None, :] <= days.to_numpy()[:, None]), index=days, columns=seen.columns)
    first = lambda held: seen.where(held).fillna(pd.Timestamp.min).where(held).min(axis=1)
    came = first(bar & existed).fillna(first(bar))
    arrived = came.where(came > pd.Timestamp.min)
    after = seen.notna() & (seen.gt(arrived, axis=0) | arrived.isna().to_numpy()[:, None])
    cells = after.stack()
    cells = cells[cells].index  # (date, symbol)
    late = pd.DataFrame({"symbol": cells.get_level_values(1), "date": cells.get_level_values(0),
                         "night": seen.stack().reindex(cells).to_numpy()})
    return seen, arrived, late


def _split_check(splits: pd.DataFrame, me: pd.DataFrame, ret: pd.DataFrame) -> str:
    """If shares and prices disagree on split basis, ME jumps by the split ratio on the ex-date."""
    events = splits.loc["2020":].stack()
    events = events[(events > 0) & (events != 1)]
    gap = (np.log(me / me.shift(1)) - np.log1p(ret)).stack().reindex(events.index).dropna()
    bad = gap[gap.abs() > np.log(1.5)]
    return f"{len(gap)}; {len(bad)}" + (f" ({', '.join(f'{s} {d:%Y-%m-%d}' for d, s in bad.index[:8])})" if len(bad) else "")
