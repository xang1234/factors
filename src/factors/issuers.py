"""Issuers: whose bars, share counts and statements each Yahoo ticker holds, night by night.

The ledger, frozen formations and every panel are keyed by issuer, not ticker. A ticker's listing
copies split into segments, one per issuer: listed again after a gap under a name sharing no first
word with its earlier ones, or an exact name another ticker carried before, it holds a later issuer
from that copy; under another new name after a gap, or one sharing no first word between two copies,
only where Yahoo's history says another security starts there (its first bar after the copy before,
within NOBAR of either copy, or a fetch found another security's history under the ticker then,
yf.replaced; a file set aside because a split could not be tied is none), since a rename is the same
issuer. The later issuer starts on the night that was known, the copy or the night the cache first
held that evidence if later, so no day a night before it sealed moves to it. A ticker Yahoo moved (one copy drops it, the next
starts a segment under the same statements or, where either has none, the same exact name, one to
one) continues its issuer. An issuer's id is its first segment's ticker, with @YYYYMMDD of that
segment's first copy where it is not the ticker's first. Each segment is decided by the copies up to
it, the statements vintage completed by its copy and the price cache as of then, so a night's ids
hold on every later night, and a store built empty keys each issuer as the store run each night did:
a move is a new ticker for the same id, a recycled ticker a new id.

Prices: Yahoo keeps an issuer's whole history under its latest ticker, which an issuer reads from the
night the cache held that file, its earlier ticker's before. A ticker's later issuer that moved in
from another ticker holds the whole file once a fetch found another history there and set the earlier
issuer's aside (yf.REPLACED), where the whole file is new since the move, or where the research cache
held bars after the move, one whose ticker has bars on days no copy listed it the whole file, an IPO
its bars from its start. The earlier issuer keeps its bars before the later issuer's start, from the
file as the cache held it the night before that start (each night before it read that file), or none
where the later issuer's history replaced it and no copy was kept. Share reports: each ticker's within the
issuer's span of it, a later ticker's replacing an earlier one's from its first report. Statements:
each file is the issuer's that held its ticker the night it was fetched (yf.captured).
"""

import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
import pandas as pd

from factors.panel import june_year
from factors.sources import yf

# a new name whose ticker's first bar comes after the copy before, within this of either copy: its
# history starts anew there (RNA's 16 days after Avidity's last copy; not Edding Genor's 51 days after
# GENOR-B's, HKEX's copies a year apart, where Yahoo only restarted the history)
NOBAR = pd.Timedelta(days=30)


def stem(name: str) -> str:
    """A listed name's first word: alphabet, fox, heico."""
    words = re.sub(r"^the\s+", "", str(name).lower()).split()
    return re.sub(r"[^\w&+-]", "", words[0]) if words else ""


def copy(listings: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    """Each source's rows as of `day`: its latest copy on or before it, or its first before that."""
    first = listings["asof"] == listings.groupby("source")["asof"].transform("min")
    known = listings[(listings["asof"] <= day) | first]
    return known[known["asof"] == known.groupby("source")["asof"].transform("max")]


@dataclass
class Issuers:
    listings: pd.DataFrame  # the copies, symbol the issuer's id and ticker the row's own
    # ticker, k (its segments in order), first (the copy that first lists it), start (NaT for k 0: from
    # the start), end (the next segment's start, NaT: open), issuer, rank (in the issuer's chain),
    # whole (the later issuer holds the ticker's whole file), kept (the night a fetch kept aside the
    # file as the earlier issuer left it, NaT)
    segments: pd.DataFrame
    moved: dict  # old ticker -> the issuer's latest
    recycled: dict  # ticker -> the first copies of its later issuers

    def of(self, tickers, dates) -> np.ndarray:
        """The issuer each ticker held on each date (None for a ticker no copy lists)."""
        q = pd.DataFrame({"ticker": np.asarray(tickers, dtype=object), "date": pd.to_datetime(np.asarray(dates)), "i": np.arange(len(tickers))})
        m = q.merge(self.segments[["ticker", "start", "end", "issuer"]], on="ticker")
        m = m[(m["start"].isna() | (m["date"] >= m["start"])) & (m["end"].isna() | (m["date"] < m["end"]))]
        out = np.full(len(q), None, dtype=object)
        out[m["i"].to_numpy()] = m["issuer"].to_numpy()
        return out

    @property
    def tickers(self) -> dict:
        """issuer -> its latest ticker."""
        return self.segments.sort_values("first").groupby("issuer")["ticker"].last().to_dict()

    def prices(self, at: pd.Timestamp | None = None, symbols=None) -> pd.DataFrame:
        """Where each issuer's bars (those in `symbols`, else all) are on the night `at` (None:
        tonight): symbol (the issuer), ticker, version (read the file as the cache held it that
        night, yf.kept_at; NaT: tonight's), and the window [start, end) of its bars there (NaT: open).
        An issuer with one segment, its ticker's only one, reads that ticker's file whole. One that
        moved reads its latest ticker's file once the cache held it that night, else the ticker's
        before; one that moved onto a recycled ticker, once a fetch found another history there and
        set the earlier issuer's file aside, the whole file is new since the move, or the research
        cache held bars after the move (Yahoo had switched before files were set aside), and the
        earlier issuer keeps the file as the cache held it the night before the later one started."""
        night = pd.NaT if at is None else pd.Timestamp(at)
        seg = self.segments if symbols is None else self.segments[self.segments["issuer"].isin(set(symbols))]
        plain = seg["issuer"].map(seg["issuer"].value_counts()).eq(1) & seg["ticker"].map(self._count).eq(1)
        rows = [(i, t, night, pd.NaT, pd.NaT) for i, t in zip(seg.loc[plain, "issuer"], seg.loc[plain, "ticker"])]
        seg = seg[~plain].sort_values("first")
        nxt = {(t, k): r for t, k, r in zip(self.segments["ticker"], self.segments["k"] - 1, self.segments.itertuples())}
        tickers = sorted(set(seg["ticker"]))
        now = yf.load_prices(tickers)
        held = set(now["symbol"] if pd.isna(night) else yf.load_prices(tickers, night)["symbol"])  # files the cache held that night
        seen = now["seen"] if "seen" in now else pd.Series(pd.NaT, index=now.index, dtype="datetime64[ns]")
        research = now[seen.isna()].groupby("symbol")["date"].max()  # each file's last bar held before stamps existed
        anew = now.assign(seen=seen).groupby("symbol")["seen"].agg(lambda d: d.min() if d.notna().all() else pd.NaT)  # a stamped file's first night
        # a mover's file holds its bars once a fetch set the earlier issuer's aside (from that night,
        # above), where the whole file is new since the move (Yahoo serves the ticker anew), or where
        # the research cache held bars after the move (Yahoo had switched before files were set aside);
        # never for a bar on the move day, nor one a fetch first held into the earlier file (Gemini 6g P1-3)
        switched = lambda r: pd.notna(r.kept) or research.get(r.ticker, pd.Timestamp.min) > r.start or anew.get(r.ticker, pd.NaT) >= r.start
        for issuer, g in seg.groupby("issuer", sort=False):
            chain = list(g.itertuples())
            for j, r in enumerate(reversed(chain)):
                if r.k > 0 and pd.notna(r.kept) and pd.notna(night) and night < r.kept:
                    continue  # that night the ticker's file still held the earlier issuer's bars
                if j < len(chain) - 1 and (r.ticker not in held or (r.k > 0 and r.moved and not switched(r))):
                    continue  # the cache held no file of the new ticker that night, or it was still the earlier issuer's
                lower = pd.NaT if r.k == 0 or r.whole else r.start
                n = nxt.get((r.ticker, r.k))
                if n is None:
                    rows.append((issuer, r.ticker, night, lower, pd.NaT))
                elif pd.notna(n.kept) or not n.whole or (n.moved and not switched(n)):
                    # the file as the cache held it the night before the later issuer started (or
                    # that night, if earlier): each night before the start read the earlier issuer's
                    # days there, a file a fetch set aside before the start too (Gemini 6h P1-1)
                    last = n.start - pd.Timedelta(days=1)
                    rows.append((issuer, r.ticker, last if pd.isna(night) else min(night, last), lower, n.start))
                break  # (a later issuer's history replaced its bars and no copy was kept: none)
        return pd.DataFrame(rows, columns=["symbol", "ticker", "version", "start", "end"]).astype(
            {"version": "datetime64[ns]", "start": "datetime64[ns]", "end": "datetime64[ns]"})

    @property
    def _count(self) -> pd.Series:
        """ticker -> how many segments it has."""
        if not hasattr(self, "_counts"):
            self._counts = self.segments["ticker"].value_counts()
        return self._counts

    def shares(self) -> pd.DataFrame:
        """symbol, ticker, start, end, rank: each ticker's share reports within its issuer's span."""
        return self.segments.rename(columns={"issuer": "symbol"})[["symbol", "ticker", "start", "end", "rank"]]

    def statements(self, symbols, fetched: pd.Series | pd.Timestamp | None) -> dict:
        """issuer -> the tickers whose statements files are its, the one it held then first: a file
        is the issuer's that held its ticker the night it was fetched (`fetched`, ticker -> that
        night, yf.captured; or one night for every file), never a successor's on the ticker (all its
        tickers, latest first, without a date)."""
        seg = self.segments[self.segments["issuer"].isin(set(symbols))].sort_values("first", ascending=False)
        if fetched is not None:
            when = seg["ticker"].map(fetched) if isinstance(fetched, pd.Series) else pd.Series(fetched, index=seg.index)
            seg = seg[(seg["start"].isna() | (seg["start"] <= when)) & (seg["end"].isna() | (when < seg["end"]))]
        out = seg.groupby("issuer", sort=False)["ticker"].agg(list).to_dict()
        return {s: out.get(s, []) for s in symbols}


def issuers(listings: pd.DataFrame, market: str, asof: pd.Timestamp | None = None) -> Issuers:
    """The issuers of a market's listing copies (rows of symbol, name, asof, source), from the
    copies, the statements vintage completed by each copy and the price cache as of `asof`."""
    listings = listings.reset_index(drop=True)
    days = sorted(set(listings["asof"]))
    names = [copy(listings, d).groupby("symbol")["name"].agg(set) for d in days]
    listed, carried = {}, {}  # ticker -> the copies listing it; exact name -> {ticker: the first copy}
    for i, ex in enumerate(names):
        for t, ns in ex.items():
            listed.setdefault(t, []).append(i)
            for n in ns:
                carried.setdefault(n, {}).setdefault(t, i)
    other = lambda t, ns, i: any(u != t and j < i for n in ns for u, j in carried.get(n, {}).items())
    stems = lambda ns: {stem(n) for n in ns}

    def split(t, said):
        """[first copy, gap copy, start] of each of t's segments; `said`: copy -> the day another
        security's history starts under t there, as Yahoo's says (its first bar after the copy before,
        or a fetch setting t's earlier file aside then). Also the copies whose new name asks it."""
        segs, held, ask = [], set(), []
        for j, i in enumerate(listed[t]):
            ns = names[i][t]
            if not segs:
                segs.append([i, None, days[i]])
            elif listed[t][j - 1] != i - 1:  # listed again after a gap
                if not stems(ns) & stems(held) or other(t, ns - held, i):
                    segs.append([i, listed[t][j - 1] + 1, days[i]])
                    held = set()
                elif ns - held:  # a new name with an old first word: the history decides
                    if i in said:
                        segs.append([i, listed[t][j - 1] + 1, said[i]])
                        held = set()
                    else:
                        ask.append(i)
            elif (new := ns - names[i - 1][t]) and not stems(new) & stems(held):
                if i in said:
                    segs.append([i, i, said[i]])
                    held = set()
                else:
                    ask.append(i)
            held |= ns
        return segs, ask

    segs = {t: split(t, {}) for t in listed}
    asks = {t: a for t, (_, a) in segs.items() if a}
    bars = yf.load_prices(sorted(set(asks) | {t for t, (s, _) in segs.items() if len(s) > 1}), asof)
    on = {t: pd.DatetimeIndex(d) for t, d in bars.groupby("symbol")["date"]}
    # each night a ticker's file gained bars (NaT: the research cache's, on time, first), with its first bar as the cache held it then
    firsts = {t: list(g.assign(first=g["date"].cummin()).groupby("seen", dropna=False, sort=False)["first"].last().items())
              for t, g in bars.assign(seen=bars["seen"] if "seen" in bars else pd.NaT).sort_values("seen", na_position="first", kind="stable")
              .groupby("symbol", sort=False)}
    have = lambda t, a, b: t in on and bool(((on[t] >= a) & (on[t] < b)).any())
    kept = {t: [a for a in v if asof is None or a <= pd.Timestamp(asof).normalize()] for t, v in yf.replaced().items()}

    seen_on = listings.groupby("symbol")["asof"].agg(lambda d: sorted(set(d))).to_dict()  # the dates a copy listed each ticker

    def said(t, i):
        """The night another security under t at copy i was known, or None: Yahoo's history under t
        starts after the copy before, near one of the two, or a fetch found another history under t
        then (yf.replaced); known from the copy, or the first night the cache held that evidence if
        later, whatever bars came after it (GPT 6h P1-4: an older bar a later night added moved it). A
        day before it stays the earlier issuer's, as each night before it sealed it (GPT 6g P1.5)."""
        before = max(d for d in seen_on[t] if d < days[i])  # its own list's copy before (a pooled market's other lists date nothing of it)
        for held, first in firsts.get(t, []):
            if before < first <= days[i] + NOBAR and min(first - before, abs(days[i] - first)) <= NOBAR:
                return days[i] if pd.isna(held) else max(days[i], held)
        if a := next((a for a in kept.get(t, []) if before < a <= days[i] + NOBAR), None):
            return max(days[i], a)
        return None

    for t, ask in asks.items():
        segs[t] = split(t, {i: d for i in ask if (d := said(t, i)) is not None})
    segs = {t: s for t, (s, _) in segs.items()}
    starts = {t: [d for _, _, d in s] for t, s in segs.items()}

    def span(t, k, when):  # does t's segment k hold the ticker on `when`
        return (k == 0 or starts[t][k] <= when) and (k + 1 >= len(starts[t]) or when < starts[t][k + 1])

    def segment(t, i):  # t's segment holding copy i
        return max(k for k, (first, _, _) in enumerate(segs[t]) if first <= i)

    # moves, boundary by boundary, keyed by the statements vintage completed by each copy
    boundaries = []
    for i in range(len(days) - 1):
        gone = [(s, segment(s, i)) for s in names[i].index if s not in names[i + 1].index]
        new = [(t, k) for t in names[i + 1].index for k, (first, _, _) in enumerate(segs[t]) if first == i + 1]
        if gone and new:
            june = int(june_year(pd.DatetimeIndex([days[i + 1]]))[0])
            boundaries.append((i, gone, new, june, yf.vintage(june, market, exact=False, asof=days[i + 1])))
    keys = {}
    for v in {b[4] for b in boundaries}:
        group = [b for b in boundaries if b[4] == v]
        tickers = sorted({t for b in group for t, _ in [*b[1], *b[2]]})
        st = yf.load_statements(tickers, group[0][3], market, exact=False, asof=days[group[0][0] + 1])
        ta = st[st["item"] == "TotalAssets"].pivot_table(index="symbol", columns="fye", values="value")
        key = ta.apply(lambda r: "|".join(f"{d:%Y%m%d}:{x:.0f}" for d, x in r.dropna().items()), axis=1) if len(ta) else pd.Series(dtype=str)
        keys[v] = (key[key != ""], yf.captured(group[0][3], market, days[group[0][0] + 1], exact=False))
    issuer = {}
    for t, s in segs.items():
        if segs[t][0][0] == 0:
            issuer[(t, 0)] = t
    moves = {}
    for i, gone, new, _, v in boundaries:
        key, fetched = keys[v]  # fetched: ticker -> the night its file was fetched
        valid = lambda t, k: t in key.index and (fetched is None or t not in fetched.index or span(t, k, fetched[t]))
        cand = {}
        for s, ks in gone:
            by_key = [(t, kt) for t, kt in new if valid(s, ks) and valid(t, kt) and key[t] == key[s]]
            by_name = [(t, kt) for t, kt in new if names[i][s] & names[i + 1][t] and not (valid(s, ks) and valid(t, kt))]
            cand[(s, ks)] = by_key or by_name
        hits = Counter(n for c in cand.values() for n in c)  # one to one: no new segment two old ones tie to
        for (s, ks), c in cand.items():
            if len(c) == 1 and hits[c[0]] == 1:
                moves[c[0]] = (s, ks)
    for i in range(len(days)):  # each segment, in the order of its first copy
        for t in names[i].index:
            for k, (first, _, _) in enumerate(segs[t]):
                if first == i and (t, k) not in issuer:
                    issuer[(t, k)] = issuer[moves[(t, k)]] if (t, k) in moves else (t if k == 0 else f"{t}@{days[i]:%Y%m%d}")
    rows = []
    for t, s in segs.items():
        for k, (first, gap, start) in enumerate(s):
            moved_in = (t, k) in moves
            rows.append({"ticker": t, "k": k, "first": days[first], "start": pd.NaT if k == 0 else start,
                         "end": starts[t][k + 1] if k + 1 < len(s) else pd.NaT, "issuer": issuer[(t, k)], "moved": moved_in,
                         "whole": k > 0 and (moved_in or (gap < first and have(t, days[gap], days[first]))),
                         "kept": next((a for a in kept.get(t, []) if a > days[gap - 1]), pd.NaT) if k > 0 else pd.NaT})
    seg = pd.DataFrame(rows).astype({"first": "datetime64[ns]", "start": "datetime64[ns]", "end": "datetime64[ns]", "kept": "datetime64[ns]"})
    seg = seg.sort_values(["issuer", "first"]).assign(rank=lambda d: d.groupby("issuer").cumcount()).sort_values(["ticker", "k"]).reset_index(drop=True)
    chains = seg.sort_values("first").groupby("issuer")["ticker"].agg(list)
    moved = {t: c[-1] for c in chains if len(set(c)) > 1 for t in c[:-1] if t != c[-1]}
    recycled = {t: list(g.loc[g["k"] > 0, "first"]) for t, g in seg.groupby("ticker") if (g["k"] > 0).any()}
    ids = Issuers(listings, seg, moved, recycled)
    return Issuers(listings.assign(ticker=listings["symbol"], symbol=ids.of(listings["symbol"], listings["asof"])), seg, moved, recycled)

