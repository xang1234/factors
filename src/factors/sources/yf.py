"""Yahoo Finance fetchers with a resumable per-symbol parquet cache.

A symbol's file exists only after a fetch that Yahoo answered. A rerun fetches new symbols in
full, refetches each cached symbol's last ten trading days or so and adds what is new, each bar
with the night the cache first held it (`seen`, kept in the market's store too), judges the night
on the market's session (judge),
refreshes share counts about monthly, and fetches statements once per June vintage. A cache
file from before bars kept their volume is refetched in full once.
"""

import json
import math
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import yfinance as yf
from yfinance.data import YfData

from factors import schedule
from factors.cache import CACHE, write_atomic

PRICE_START = "2019-06-01"  # BAB's 5-year correlations for the June 2025 formation reach back to mid 2020
TIMESERIES = "https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{s}?symbol={s}"
ANNUAL = [
    "TotalAssets", "StockholdersEquity", "CommonStockEquity", "PreferredStockEquity",
    "TotalRevenue", "CostOfRevenue",
    "SellingGeneralAndAdministration", "ResearchAndDevelopment", "InterestExpense",
    "InterestExpenseNonOperating", "OrdinarySharesNumber",
    # Compustat's COGS and XSGA exclude D&A, so FF's OP numerator is close to OIBDP - XINT
    "EBITDA", "NormalizedEBITDA", "ReconciledDepreciation",
    "PretaxIncome",  # banks: Yahoo's revenue is already net of interest expense
    "MinorityInterest",  # KF's OP divides by book equity plus minority interest
]
FUNDAMENTALS = "fundamentals"  # cache dir, fundamentals/<market>/<year>: one folder per market and June formation's vintage


def _path(kind: str, symbol: str):
    return CACHE / kind / f"{symbol}.parquet"


def _todo(kind: str, symbols) -> list[str]:
    # ponytail: Yahoo answers empty while it throttles, so an empty answer is never cached and
    # each rerun retries the few hundred delisted names once more.
    return [s for s in symbols if not ((p := _path(kind, s)).exists() and pq.read_metadata(p).num_rows > 0)]


OVERLAP = pd.Timedelta(days=15)  # about ten trading days refetched before a symbol's last cached one
DELISTED = pd.Timedelta(days=60)  # no bar this long before the newest cached one: Yahoo has dropped it
SHARES_REFRESH = pd.Timedelta(days=30)  # share counts, and symbols that stopped trading, are refetched this often


SETTLE = pd.Timedelta(minutes=schedule.SETTLE)  # a session's bars are final this long after its close
FX_SESSION = ("UTC", "23:00")  # a Yahoo FX bar is dated by its UTC day; the day's own bar moves with the quote until it ends


def settled(session: tuple[str, str], now: pd.Timestamp | None = None) -> pd.Timestamp:
    """The latest day whose session, (time zone, local close), closed SETTLE ago by `now`, and
    before `now`'s own date there: a bar dated after it is the day so far, which a cache must never
    keep as that day's close, and Yahoo fills a session's bars over its night (an untraded line's
    zero-volume bar, which SGX and HKEX lines lacked at the 10:30 UTC run of 2026-12-01; half the
    US's 2026-11-30 bars at 01:40 UTC), so a run keeps a session's bars from the run after it."""
    tz, close = session
    local = (now if now is not None else pd.Timestamp.now(tz="UTC")).tz_convert(tz)
    closed = (local - SETTLE - pd.Timedelta(f"{close}:00")).tz_localize(None).normalize()
    before = local.tz_localize(None).normalize() - pd.Timedelta(days=1)
    return closed.where(closed <= before, before) if isinstance(closed, pd.DatetimeIndex) else min(closed, before)


def last_kept(asof: pd.Timestamp) -> pd.Timestamp:
    """The latest session whose bars a run at `asof` (a night's run time, pipeline.run_at) kept: the
    one before its own date (settled)."""
    return pd.Timestamp(asof).normalize() - pd.Timedelta(days=1)


WEEKLY = 2  # Wednesday: the night a weekly fetch asks the old listing copies' symbols Yahoo has never priced


def fetch_prices(symbols, through: pd.Timestamp, batch: int = 100, pause: float | None = None, current=None, night: pd.Timestamp | None = None,
                 market: str | None = None, log=None, boards: dict | None = None, weekly: bool = False) -> None:
    """Uncached symbols in full, in passes until one recovers nothing: download() reports a
    throttled ticker as empty, and V and XOM were lost that way. Cached ones that traded lately,
    or that tonight's listing names (`current`; None: every symbol), from their last day less
    OVERLAP, chained on at the first shared day (see _splice); an answer sharing no day with the
    cache, and a symbol that stopped trading over a month ago (it may have resumed), are
    refetched in full, and so is a file without volume, once, and one the cache lost whose bars
    the market's store knows (`market`, stamps). Only bars dated by `through` (settled) are kept: a
    later one is a session still forming, and the overlap of the next fetch replaces one an
    earlier fetch kept. No answer deletes a kept bar. Each batch is followed by `pause` seconds,
    by default FACTORS_PAUSE's, else 5 (factors-ops tries 2 on JP, unit 7c).

    The night is judged once the rest is fetched (judge), each board of tonight's listing
    (`boards`, symbol -> board) on its own: it fails when more than HALTED of a board's listed
    symbols judged lack tonight's session, on every night they stay so, and when Yahoo answers
    nothing for any symbol judged. With the store's `log` (behind), a listed symbol that lacked
    a new session on STOP nights that passed is stopped: logged, never fatal, never asked again
    within a night, and asked once every RETRY, its file refilled the night the cache lost it.
    Symbols that may rightly answer nothing (refetched in full, never cached) ride with a canary
    Yahoo answered tonight. Each symbol a batch's answer left out or gave short (_ask), a listed
    one never cached (an IPO) among them, is asked once more after its phase's last batch, with
    the phase's others, on their own (_rounds). With `weekly`
    (the nightly listing fetch), a symbol tonight's listing does not name that the cache has never
    priced (an old copy's line Yahoo never had: about 1,070 over the six markets, unit 7b) is
    asked only on WEEKLY's night, or while the cache holds no price at all: never cached, it is
    never judged, so asking it less fails or passes no night, and one Yahoo prices is cached, then
    refreshed nightly, as any new file is. With no cached
    bar at all, a fetch fails only while Yahoo answers nothing. Each bar records the night the
    cache first held it (`seen`): `night`, the run's date (a weekend run is Monday's, as its build
    is), for every bar of a file new tonight, as the store's stamps have it for a bar a lost file
    held."""
    night = pd.offsets.BDay().rollforward((night if night is not None else pd.Timestamp.now()).normalize())
    pause = float(os.environ.get("FACTORS_PAUSE") or 5.0) if pause is None else pause
    listed = set(symbols if current is None else current)
    known = _known(market)
    book = json.loads(log.read_text()) if log is not None and log.exists() else None
    stopped = {s: pd.Timestamp(b["asked"]) for s, b in (book or {}).get("behind", {}).items() if b["runs"] >= STOP}
    resting = {s for s, a in stopped.items() if night - a < RETRY}  # stopped and asked within the week: not tonight
    dates = {s: pd.DatetimeIndex(pd.read_parquet(p, columns=["date"])["date"]) for s in symbols
             if (p := _path("prices", s)).exists() and pq.read_metadata(p).num_rows > 0}
    lost = {s for s in symbols if s not in dates and s in known}  # the store knows its bars, the cache lost its file
    dates |= {s: pd.DatetimeIndex(known[s].index) for s in lost}
    last = {s: d.max() for s, d in dates.items()}
    newest = max(last.values(), default=pd.Timestamp.min)
    recent = {s for s, d in last.items() if d >= newest - DELISTED}
    novolume = {s for s in last if s not in lost and "volume" not in pq.read_schema(_path("prices", s)).names}
    live = sorted((s for s in last if (s in recent or s in listed) and s not in novolume and s not in lost and s not in resting), key=last.get)
    full = [s for s in sorted(last) if s not in live and (s in lost or s not in resting and (s in novolume or _older(_path("prices", s), SHARES_REFRESH)))]
    asked = set(live) | set(full)
    due = {s: min(last[s], through) for s in recent if s not in stopped}  # an answer short of this is asked again: a kept bar after `through` was a session forming
    answered, again = {}, []  # symbol -> its last bar tonight; those a batch's answer left out or gave short
    for chunk, first, done in _rounds(live, batch, again):
        df, short = _ask(chunk, min(last[s] for s in chunk) - OVERLAP, want={s: due[s] for s in chunk if s in due and first}, through=through)
        nothing = []
        for s in chunk:
            if (fresh := _bars(df, s, through)).empty:
                nothing.append(s)
                continue
            answered[s] = fresh["date"].max()
            merged = _splice(pd.read_parquet(_path("prices", s)), fresh, night, through, known.get(s))
            if isinstance(merged, str):
                full.append(s)
            else:
                write_atomic(_path("prices", s), merged)
        again += [s for s in short if s not in full]  # one refetched in full is asked there
        print(f"prices: refreshed {len(chunk) - len(nothing)} of {len(chunk)} asked, {done}"
              + (f"; nothing for {', '.join(nothing[:30])}{', ...' if len(nothing) > 30 else ''}" if nothing else ""), flush=True)
        time.sleep(pause)
    canary, again = _canary(answered), []  # traded on the last session: Yahoo answers it unless throttling
    for chunk, first, done in _rounds(full, batch, again):
        df, short = _ask(chunk, PRICE_START, canary if first else None, want={s: due[s] for s in chunk if s in lost and s in due and first}, through=through)
        again += short
        for s in chunk:
            if not (fresh := _bars(df, s, through)).empty:
                answered[s] = fresh["date"].max()
                if _todo("prices", [s]):  # no file: the cache lost it, its bars keep the store's nights; asked again, spliced on
                    write_atomic(_path("prices", s), fresh.assign(seen=_seen(None, fresh, night, known.get(s))))
                elif not isinstance(merged := _splice(old := pd.read_parquet(_path("prices", s)), fresh, night, through, known.get(s)), str):
                    write_atomic(_path("prices", s), merged)
                else:  # the file as it stood goes aside, never lost or overwritten
                    _aside(s, night, old, merged)
                    if merged == REPLACED:  # another security's history: every bar of it is first held tonight
                        write_atomic(_path("prices", s), fresh.assign(seen=_seen(None, fresh, night)))
                    else:  # the same security's: a date the old file had keeps its night
                        write_atomic(_path("prices", s), fresh.assign(seen=_seen(old, fresh, night, known.get(s))))
            elif s not in lost and "volume" in pq.read_schema(_path("prices", s)).names:  # still gone: ask again in a month
                os.utime(_path("prices", s))
            # a file from before volume stays as it is, never NaN volume over its bars, and is asked again
        print(f"prices: refetched in full {done}", flush=True)
        time.sleep(pause)
    todo = [s for s in symbols if s not in last and (not weekly or s in listed or night.weekday() == WEEKLY or not last)]
    while todo:
        answered |= _price_pass(todo, through, batch, pause, canary, {s for s in todo if s in listed}, night)
        left = _todo("prices", todo)
        print(f"prices: pass recovered {len(todo) - len(left)}, {len(left)} still without prices", flush=True)
        if len(left) == len(todo):
            if len(_todo("prices", symbols)) == len(set(symbols)):  # the cache holds nothing: throttled, not a market without prices
                raise RuntimeError(f"Yahoo answered nothing for {len(todo)} symbols and the cache holds none: throttled")
            break
        todo, canary = left, canary or _canary(answered)
    if market is not None:
        stamp(market, symbols)
    if not recent:
        return
    after = {s: _last(s) for s in last}
    tonight, judged, lacking = judge(last, after, listed, boards or {}, book, asked - set(answered))
    if (asked_judged := sorted(s for ss in judged.values() for s in ss if s in asked)) and not any(s in answered for s in asked_judged):
        raise RuntimeError(f"Yahoo answered nothing for the {len(asked_judged)} listed symbols judged that it was asked "
                           f"({', '.join(asked_judged[:30])}{', ...' if len(asked_judged) > 30 else ''}): throttled")
    for b, ss in lacking.items():
        if len(ss) > HALTED * len(judged[b]):
            raise RuntimeError(f"Yahoo answered none of tonight's session ({tonight:%Y-%m-%d}) for {len(ss)} of the {len(judged[b])} listed symbols "
                               f"judged{f' on {b}' if b else ''}, asked again ({', '.join(ss[:30])}{', ...' if len(ss) > 30 else ''}): throttled")
        if ss:
            print(f"prices: {len(ss)} of {len(judged[b])} listed{f' on {b}' if b else ''} lack tonight's session ({', '.join(ss)}): halted", flush=True)
    if log is not None and tonight is not None:
        book = logged(book, tonight, judged, lacking, after, listed, night, asked, boards or {}, set(symbols))
        write_atomic(log, json.dumps(book, indent=1, sort_keys=True).encode())
        if out := sorted(s for s, b in book["behind"].items() if b["runs"] >= STOP and s in set(symbols)):
            print(f"prices: {len(out)} listed stopped, lacking the market's session on {STOP} nights or more, asked weekly ({', '.join(out)})", flush=True)


HALF = 0.5  # tonight's session is the newest day at least this share of a board's judged symbols hold (panel.GAP_DAY)
HALTED = 0.01  # of a board's listed symbols judged, more than this share lacking tonight's session fails the night
STOP = 3  # a listed symbol lacking a new session of the market's on this many nights that passed is stopped
RETRY = pd.Timedelta(days=7)  # a stopped symbol is asked this often


def behind(market: str):
    """The fetch guard's log, a file of the market's store, for its lines and its FX pairs: each
    board's session on the last night that passed (session), and each listed symbol judged that
    lacked it (runs: nights that passed with a new session since; stopped from STOP; last: its last
    bar; asked: the night it was last asked)."""
    return CACHE / "seen" / f"{market}-behind.json"


def judge(before: dict, after: dict, listed: set, boards: dict, book: dict | None, mute=frozenset()) -> tuple:
    """The fetch guard's verdict on a night: (tonight's session, board -> its symbols judged, board
    -> those of them lacking it). `before`, `after`: each cached symbol's last bar before and after
    tonight's fetch (Timestamp.min: no file); `boards`: symbol -> its board ("" without); `book`:
    the log of the last night that passed (behind), or None; `mute`: the symbols Yahoo answered
    nothing for, asked again.

    Tonight's session is the newest day at least HALF of some board's judged symbols hold once
    tonight's fetch is in the cache, a day no board holds being a holiday, and never older than the
    log's session for those boards: the cache only gains bars and every fetch keeps those the run time
    settles (fetch_prices), so neither a stale answer nor one missing can pull it back, and one stale
    board lacks the session the others hold (GPT 6h P0-1, Gemini 6h P0-2). On a holiday Yahoo
    answers, with the bars it has, and no symbol holds the day; so a symbol it answered nothing for
    lacks the session if it lacks the newest day any symbol judged holds, and silence never passes
    for a holiday (GPT final P0-1).

    Judged are the listed symbols that had their board's session of the last night that passed, or
    have lacked it on fewer than STOP nights that passed since; for a board the log has no session
    for (a store's first night), every listed symbol that traded within DELISTED, so none ages out on
    nights that failed (Gemini 6h P0-3). A symbol stopped long ago (a purge JPX's monthly list or
    SGX's suspended lines still name) is never judged (Gemini 6g P0-4)."""
    sessions, marks = _sessions(book, boards), (book or {}).get("behind", {})
    newest = max(before.values(), default=pd.Timestamp.min)
    judged = {}
    for s in sorted(before):
        b = boards.get(s, "")
        if s in listed and marks.get(s, {}).get("runs", 0) < STOP and (
                before[s] >= newest - DELISTED if b not in sessions else before[s] >= sessions[b] or s in marks):
            judged.setdefault(b, []).append(s)
    tonight = max([_session([after[s] for s in ss]) for ss in judged.values()] + [sessions[b] for b in judged if b in sessions], default=None)
    if tonight is None:
        return None, {}, {}
    held = max(after[s] for ss in judged.values() for s in ss)
    return tonight, judged, {b: [s for s in ss if after[s] < tonight or s in mute and after[s] < held] for b, ss in judged.items()}


def logged(book: dict | None, tonight: pd.Timestamp, judged: dict, lacking: dict, after: dict, listed: set, night: pd.Timestamp,
           asked: set, boards: dict, symbols: set) -> dict:
    """The log a night that passed leaves (behind): tonight's session for each board judged, each
    symbol judged that lacks it one run further behind where the session is new (a holiday counts no
    run), each stopped one still listed and behind as it was (asked tonight or not), and the rest of
    the log (the other fetch's symbols and boards) as it was."""
    sessions, marks = _sessions(book, boards), (book or {}).get("behind", {})
    day = lambda d: None if d == pd.Timestamp.min else f"{d:%Y-%m-%d}"
    out = {s: b for s, b in marks.items() if s not in symbols}
    for b, ss in lacking.items():
        new = b not in sessions or tonight > sessions[b]
        for s in ss:
            out[s] = {"runs": marks.get(s, {}).get("runs", 0) + new, "last": day(after[s]),
                      "asked": f"{night:%Y-%m-%d}" if s in asked else marks.get(s, {}).get("asked", f"{night:%Y-%m-%d}")}
    for s, b in marks.items():
        if s in symbols and b["runs"] >= STOP and s in listed and after.get(s, pd.Timestamp.min) < tonight:
            out[s] = b | {"last": day(after.get(s, pd.Timestamp.min))} | ({"asked": f"{night:%Y-%m-%d}"} if s in asked else {})
    return {"session": {b: f"{d:%Y-%m-%d}" for b, d in sessions.items()} | {b: f"{tonight:%Y-%m-%d}" for b in judged}, "behind": out}


def _sessions(book: dict | None, boards: dict) -> dict:
    """board -> its session in the log (behind)."""
    at = (book or {}).get("session") or {}
    if isinstance(at, str):  # ponytail: a 6h log, one session for every board
        at = dict.fromkeys({*boards.values(), ""}, at)
    return {b: pd.Timestamp(d) for b, d in at.items()}


def _last(s: str) -> pd.Timestamp:
    """s's last cached bar, Timestamp.min without a file."""
    p = _path("prices", s)
    return pd.read_parquet(p, columns=["date"])["date"].max() if p.exists() and pq.read_metadata(p).num_rows else pd.Timestamp.min


def _session(lasts) -> pd.Timestamp:
    """The newest date at least HALF of the last bars reach."""
    return pd.Timestamp(np.sort(np.asarray(lasts, dtype="datetime64[ns]"))[::-1][math.ceil(HALF * len(lasts)) - 1])


TRIES = 4  # a batch whose canary Yahoo answers nothing for is asked this often, pausing longer each time
WAIT = 5.0  # seconds: such a batch is asked again after 2, 4 and 8 of these; a phase's short answers after one more than its last pause
# a price file as it stood until a fetch that night set it aside, <symbol>@<YYYYMMDD>.parquet, a second
# one the same night <symbol>@<YYYYMMDD>-2.parquet (never overwritten), for one of two reasons:
REPLACED = "replaced"  # prices/replaced: Yahoo answered another history, another security took the ticker (issuers.py)
UNTIED = "untied"  # prices/untied: the answer's bars after a split could not be tied to it, the same security kept whole


def _asides(kinds=(REPLACED, UNTIED)):
    """(symbol, night, first of its night?, path) of every file set aside of `kinds`, by name."""
    out = []
    for kind in kinds:
        for p in sorted((CACHE / "prices" / kind).glob("[!.]*@*.parquet")):
            s, day = p.stem.rsplit("@", 1)
            out.append((s, pd.Timestamp(day[:8]), len(day) == 8, p))
    return out


def archives() -> dict[str, list[pd.Timestamp]]:
    """symbol -> the nights a fetch set its price file aside, for either reason, oldest first; the
    first file of a night is the one the cache held before it (load_replaced)."""
    out = {}
    for s, day, first, _ in _asides():
        if first:
            out.setdefault(s, []).append(day)
    return {s: sorted(v) for s, v in out.items()}


def replaced() -> dict[str, list[pd.Timestamp]]:
    """symbol -> the nights a fetch found another security's history under it (prices/replaced),
    oldest first: what tells issuers.py a ticker changed hands. A file set aside for safety
    (prices/untied) is no such evidence (GPT 6g P1.3, Gemini 6g P1-1)."""
    out = {}
    for s, day, _, _ in _asides((REPLACED,)):
        out.setdefault(s, set()).add(day)
    return {s: sorted(v) for s, v in out.items()}


def _aside(symbol: str, night: pd.Timestamp, frame: pd.DataFrame, kind: str) -> None:
    """Keep a price file as it stood before tonight's fetch replaced it, under prices/<kind>: never
    over a file set aside before, so a second try the same night keeps the first (Gemini 6g P1-2)."""
    stem, n = f"{symbol}@{night:%Y%m%d}", 1
    name = lambda n: f"{stem}{'' if n == 1 else f'-{n}'}.parquet"
    while any((CACHE / "prices" / k / name(n)).exists() for k in (REPLACED, UNTIED)):
        n += 1
    write_atomic(CACHE / "prices" / kind / name(n), frame)


def kept_at(symbol: str, night: pd.Timestamp | None, have: dict | None = None) -> pd.Timestamp | None:
    """Which file held a symbol's bars on `night`: the first one a fetch replaced after it (its
    night), or None, the current file (also with no night: tonight)."""
    if night is None:
        return None
    return next((a for a in (archives() if have is None else have).get(symbol, []) if a > night), None)


def load_replaced(symbol: str, at: pd.Timestamp) -> pd.DataFrame:
    """The bars of a symbol's file a fetch first set aside on night `at`."""
    path = next(p for k in (REPLACED, UNTIED) if (p := CACHE / "prices" / k / f"{symbol}@{at:%Y%m%d}.parquet").exists())
    return pd.read_parquet(path).assign(symbol=symbol)


def stamps(market: str):
    """The night the cache first held each bar of a market's symbols (symbol, date, seen; NaT: the
    research cache's, on time), a file of the market's store: the Actions price cache can be lost,
    this cannot, so a file refetched after a loss keeps its bars' nights (fetch_prices)."""
    return CACHE / "seen" / f"{market}.parquet"


def stamp(market: str, symbols) -> None:
    """Record in the market's stamps each of `symbols`' bars as its price file holds them, merged
    with the stamps it had: a date keeps the earliest night either gives (NaT, on time, first), so
    a refill that omits a bar or a pair fetched without the stamps never erases or delays one (GPT
    6g P1.2, Gemini 6g P0-2). The stamps a symbol had from before the latest night a fetch found
    another history under it went aside with the earlier file (_current)."""
    path = stamps(market)
    old = _current(pd.read_parquet(path)) if path.exists() else pd.DataFrame({"symbol": pd.Series(dtype=object), "date": pd.Series(dtype="datetime64[ns]"),
                                                                               "seen": pd.Series(dtype="datetime64[ns]")})
    files = []
    for s in symbols:
        if (p := _path("prices", s)).exists():
            files.append(pd.read_parquet(p, columns=[c for c in ("date", "seen") if c in pq.read_schema(p).names]).assign(symbol=s))
    new = pd.concat([old, *files], ignore_index=True)
    new = new.assign(seen=new["seen"] if "seen" in new else pd.NaT).astype({"date": "datetime64[ns]", "seen": "datetime64[ns]"})
    new = new.sort_values("seen", na_position="first", kind="stable").drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    write_atomic(path, new[["symbol", "date", "seen"]].reset_index(drop=True))


def _current(st: pd.DataFrame) -> pd.DataFrame:
    """The stamps of each symbol's current file: none first held before the latest night a fetch
    found another security's history under it (prices/replaced, on disk), whose bars are all held
    from that night; the earlier ones are the predecessor's, which went aside with its file, so a
    retry after a night that failed never gives them to the successor (GPT 6h P1-3, Gemini 6h P1-3)."""
    since = pd.to_datetime(st["symbol"].map({s: v[-1] for s, v in replaced().items()}))
    return st[since.isna() | (st["seen"] >= since)]


def _known(market: str | None) -> dict:
    """symbol -> its bars' first nights (date -> seen) as the market's stamps hold them (_current)."""
    if market is None or not (path := stamps(market)).exists():
        return {}
    return {s: g.set_index("date")["seen"] for s, g in _current(pd.read_parquet(path)).groupby("symbol")}


def _canary(answered: dict) -> str | None:
    """The symbol Yahoo answered tonight with the latest bar, the first alphabetically on a tie."""
    return max(sorted(answered), key=answered.get) if answered else None


def _short(df: pd.DataFrame, s: str, want: pd.Timestamp, through: pd.Timestamp | None = None) -> bool:
    """Is s's answer, those of its bars dated by `through`, empty or short of `want`?"""
    bars = _bars(df, s, through)
    return bars.empty or bars["date"].max() < want


def _ask(symbols: list[str], start, canary: str | None = None, want: dict | None = None,
         through: pd.Timestamp | None = None) -> tuple[pd.DataFrame, list[str]]:
    """yf.download of symbols, asked again while Yahoo throttles: with `canary`, a symbol it
    answered tonight, asked along, the whole batch while it answers nothing for the canary (TRIES
    times, pausing longer each time), and a fetch it keeps throttling fails. Without a canary (a
    cache lost whole) the batch is asked once, and fetch_prices fails if that recovers nothing.
    Returns the answer and the symbols in `want` (symbol -> the last bar its answer must reach, of
    those dated by `through`: its cached last, or, never cached, Timestamp.min) it left out or gave
    short: short of its cached last bar, of the session most of the batch reach (_session), or, never
    cached, of any bar. fetch_prices asks those once more after its phase's last batch, together
    (_rounds), and the guard judges each as it then stands: asking again only adds bars, so it
    can fail a night, never pass one. Before unit 7c each was asked again within its batch, a cached
    one still short of its cached bars up to TRIES times, 70 seconds a batch."""
    for attempt in range(TRIES):
        got = _download([*symbols, canary] if canary is not None and canary not in symbols else symbols, start)
        if canary is None or not _bars(got, canary).empty:
            break
        if attempt == TRIES - 1:
            raise RuntimeError(f"Yahoo answered nothing for {len(symbols)} symbols ({symbols[0]} to {symbols[-1]}) nor for {canary}, "
                               f"which it answered tonight, asked {TRIES} times: throttled")
        print(f"prices: asking {len(symbols)} again in {WAIT * 2 ** (attempt + 1):g}s ({', '.join(symbols[:5])}{', ...' if len(symbols) > 5 else ''})", flush=True)
        time.sleep(WAIT * 2 ** (attempt + 1))
    if len(got.columns):
        got = got.loc[:, got.columns.get_level_values(0).isin(symbols)]
    want = want or {}
    lasts = [b["date"].max() for s, w in want.items() if w > pd.Timestamp.min and not (b := _bars(got, s, through)).empty]
    session = _session(lasts) if lasts else pd.Timestamp.min
    return got, [s for s in symbols if s in want and _short(got, s, want[s] if want[s] == pd.Timestamp.min else max(want[s], session), through)]


def _rounds(symbols: list[str], batch: int, again: list[str]):
    """(batch, first round?, progress) over `symbols`, then, once its last batch is done, over
    those of them a batch's answer left out or gave short, which the caller adds to `again` as it
    goes: asked once more, together, after one more WAIT, so a phase pays one wait for them all,
    not one a batch."""
    for i in range(0, len(symbols), batch):
        yield symbols[i : i + batch], True, f"{min(i + batch, len(symbols))}/{len(symbols)}"
    if again:
        print(f"prices: asking {len(again)} again in {WAIT:g}s ({', '.join(again[:5])}{', ...' if len(again) > 5 else ''})", flush=True)
        time.sleep(WAIT)
        for i in range(0, len(again), batch):
            yield again[i : i + batch], False, f"again {min(i + batch, len(again))}/{len(again)}"


def _download(symbols: list[str], start) -> pd.DataFrame:
    return yf.download(symbols, start=f"{pd.Timestamp(start):%Y-%m-%d}", auto_adjust=False, actions=True,
                       group_by="ticker", threads=True, progress=False)


def _bars(df: pd.DataFrame, s: str, through: pd.Timestamp | None = None) -> pd.DataFrame:
    """Yahoo's bars for s, those dated by `through` where given."""
    one = df[s].dropna(subset=["Close"]) if s in df.columns.get_level_values(0) else pd.DataFrame()
    if through is not None and not one.empty:
        one = one[pd.to_datetime(one.index).tz_localize(None) <= through]
    if one.empty:
        return pd.DataFrame()
    return pd.DataFrame({
        "date": pd.to_datetime(one.index).tz_localize(None),
        "close": one["Close"].to_numpy(float),
        "adj_close": one["Adj Close"].to_numpy(float),
        "splits": one["Stock Splits"].to_numpy(float),
        "volume": one["Volume"].to_numpy(float) if "Volume" in one else np.nan,
    })


AGREE = 0.01  # shared days whose ratio is within this of the median tie the cache to the answer


def _seen(old: pd.DataFrame | None, new: pd.DataFrame, night: pd.Timestamp, known: pd.Series | None = None) -> np.ndarray:
    """The night the cache first held each of `new`'s bars: a date the old file had keeps its
    night, one a file the cache lost had keeps the night the store's stamps give it (`known`), and
    every other is first held tonight, history before the old file's first date included: a new
    file's bars never count as on time (NaT is the research cache's)."""
    dates = pd.DatetimeIndex(new["date"])
    out = pd.Series(night, index=dates, dtype="datetime64[ns]")
    was = [] if old is None else [pd.Series(old["seen"].to_numpy() if "seen" in old else pd.NaT, index=pd.DatetimeIndex(old["date"]), dtype="datetime64[ns]")]
    for o in ([] if known is None else [known]) + was:  # the old file's last: it wins
        have = dates.isin(o.index)
        out[have] = o.reindex(dates[have]).to_numpy()
    return out.to_numpy()


def _splice(old: pd.DataFrame, new: pd.DataFrame, night: pd.Timestamp | None = None, through: pd.Timestamp | None = None,
            known: pd.Series | None = None) -> pd.DataFrame | str:
    """Yahoo's new answer, with every cached bar it lacks (before it, a day it omits, after it,
    up to `through`: one after was a session still forming) carried onto its basis by each column's median ratio over the shared days on that side of
    any split the answer records there (the cache may hold those after it on the new basis
    already): no answer deletes a bar the cache kept. Yahoo rescales its whole history at each
    dividend (adj_close) and split (close), sometimes days after the ex-date, so over the
    overlap the new answer wins. When nothing ties the two bases together on a side of the split
    (no shared day there, or fewer than half of them within 1% of the median: one bad print in
    either moves only its own day's ratio), why, so the symbol is refetched in full and a kept bar
    is never dropped (fetch_prices then sets the file aside whole): REPLACED where the side before
    any split fails, another history; UNTIED where only the side after it does, with a bar the
    answer omits there. Each bar keeps the night the cache first held it (_seen)."""
    o, n = old.set_index("date"), new.set_index("date")
    both = o.index.intersection(n.index)
    split = n.loc[both, "splits"].where(lambda q: (q > 0) & (q != 1)).first_valid_index()
    omitted = o[~o.index.isin(n.index) & ((o.index <= through) if through is not None else True)].copy()
    sides = [(both if split is None else both[both < split], omitted.index if split is None else omitted.index[omitted.index < split])]
    if split is not None:
        sides.append((both[both >= split], omitted.index[omitted.index >= split]))
    keep = pd.Series(False, index=omitted.index)
    for k, (tie, dates) in enumerate(sides):
        scale = {}
        for c in ("close", "adj_close"):
            ratio = (n.loc[tie, c] / o.loc[tie, c]).dropna()
            agree = ratio[(ratio / ratio.median() - 1).abs() <= AGREE]
            if ratio.empty or 2 * len(agree) < len(ratio):
                if k == 0 or len(dates):
                    return REPLACED if k == 0 else UNTIED
                break
            scale[c] = agree.median()
        else:
            for c, q in scale.items():
                omitted.loc[dates, c] *= q
            keep[dates] = True
    seen = _seen(old, new, night, known) if night is not None else (o["seen"].reindex(n.index).to_numpy() if "seen" in o else pd.NaT)
    out = pd.concat([omitted[keep], n.assign(seen=seen)]).sort_index()
    return out.assign(seen=out["seen"] if "seen" in out else pd.NaT).astype({"seen": "datetime64[ns]"}).reset_index()


def _price_pass(todo: list[str], through: pd.Timestamp, batch: int, pause: float, canary: str | None = None, current=frozenset(),
                night: pd.Timestamp | None = None) -> dict:
    """One pass over symbols never cached: each batch with the canary, a listed one Yahoo leaves
    out asked again after the last batch, on its own (_rounds), every bar first held tonight
    (`night`). Returns what it cached, symbol -> its last bar."""
    got, again = {}, []
    for chunk, first, done in _rounds(todo, batch, again):
        df, short = _ask(chunk, PRICE_START, canary if first else None, want={s: pd.Timestamp.min for s in chunk if s in current and first}, through=through)
        again += short
        for s in chunk:
            if not (one := _bars(df, s, through)).empty:
                write_atomic(_path("prices", s), one.assign(seen=pd.Series(night, index=one.index, dtype="datetime64[ns]")))
                got[s] = one["date"].max()
        print(f"prices: {done}", flush=True)
        time.sleep(pause)
    return got


class _Throttle:
    def __init__(self, per_second: float):
        self.gap, self.lock, self.next = 1 / per_second, threading.Lock(), 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            self.next = max(self.next, now) + self.gap
            delay = self.next - self.gap - now
        if delay > 0:
            time.sleep(delay)


def june_of(day: pd.Timestamp) -> int:
    """The latest June formation on `day`: from July of year y to June of y+1, y."""
    return day.year if day.month >= 7 else day.year - 1


def statements_kind(day: pd.Timestamp, market: str) -> str:
    """Cache folder for a market's statements fetched on `day`: the June formation of that year
    once June has begun, so the June job fetches into the folder its formation reads, by June 30."""
    return f"{FUNDAMENTALS}/{market}/{day.year if day.month >= 6 else day.year - 1}"


COMPLETE = "complete.txt"  # written in a vintage's folder once every symbol asked was answered


def completed(june: int, market: str) -> pd.Timestamp:
    """The day a market's June vintage was completed: the last date its complete.txt states,
    else the file's own date."""
    path = CACHE / FUNDAMENTALS / market / str(june) / COMPLETE
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", path.read_text())
    return pd.Timestamp(dates[-1]) if dates else pd.Timestamp(path.stat().st_mtime, unit="s").normalize()


def vintage(june: int, market: str, exact: bool = True, asof: pd.Timestamp | None = None) -> int | None:
    """The statements vintage a market's June formation reads: its own folder, once the market's
    fetch completed it, by `asof` for a replay of that night. A formation older than the first
    vintage reads the earliest, restated figures (the research backfill), whenever that was
    completed. Otherwise, with `exact`, none, and the formation waits for its own; without (firm
    groups, ticker moves), the latest completed before it, else the first, as the research
    backfill reads it."""
    have = sorted(int(p.parent.name) for p in (CACHE / FUNDAMENTALS / market).glob(f"[0-9]*/{COMPLETE}"))
    if have and june < have[0]:
        return have[0]
    done = [y for y in have if asof is None or completed(y, market) <= asof]
    if june in done:
        return june
    return None if exact or not have else max((y for y in done if y < june), default=have[0])


def vintage_date(june: int, market: str, asof: pd.Timestamp | None = None) -> pd.Timestamp | None:
    """The day the statements a June reads (vintage, not exact) were completed."""
    v = vintage(june, market, exact=False, asof=asof)
    return None if v is None else completed(v, market)


def captured(june: int, market: str, asof: pd.Timestamp | None = None, exact: bool = True) -> pd.Series | None:
    """ticker -> the night each file of the vintage a June reads (vintage) was fetched: what the
    file records (fetch_statements), else the day the vintage was completed (files fetched before
    they recorded it). A file's statements are the issuer's that held the ticker that night
    (issuers.Issuers.statements). None without a vintage."""
    v = vintage(june, market, exact, asof)
    if v is None:
        return None
    done, out = completed(v, market), {}
    for p in sorted((CACHE / FUNDAMENTALS / market / str(v)).glob("[!.]*.parquet")):
        meta = pq.read_schema(p).metadata or {}
        attrs = json.loads(meta.get(b"PANDAS_ATTRS", b"{}"))
        out[p.stem] = pd.Timestamp(attrs["fetched"]) if "fetched" in attrs else done
    return pd.Series(out, dtype="datetime64[ns]")


def _get_json(data: YfData, url: str, throttle: _Throttle, tries: int = 5):
    for attempt in range(tries):
        throttle.wait()
        try:
            r = data.get(url=url, timeout=30)
            if r.status_code != 200:  # a vendor error (401 bad crumb, 403, 429, 5xx) is no answer, never "no statements"
                raise RuntimeError(f"HTTP {r.status_code}")
            return r.json()
        except Exception as e:  # network or rate limit: back off, then give up and leave it uncached
            if attempt == tries - 1:
                print(f"giving up {url[:90]}: {e}", flush=True)
                return None
            time.sleep(10 * 2**attempt)


def _older(path, age: pd.Timedelta) -> bool:
    return time.time() - path.stat().st_mtime > age.total_seconds()


def _period() -> str:
    return f"&period1={int(pd.Timestamp('2016-12-31').timestamp())}&period2={int(time.time()) + 86400}"


def _statements(symbol: str, data, throttle) -> pd.DataFrame | None:
    url = TIMESERIES.format(s=symbol) + "&type=" + ",".join("annual" + k for k in ANNUAL) + _period()
    j = _get_json(data, url, throttle)
    if j is None:
        return None
    rows = []
    for item in (j.get("timeseries") or {}).get("result") or []:
        key = item.get("meta", {}).get("type", [""])[0]
        for v in item.get(key) or []:
            if v:
                rows.append((key.removeprefix("annual"), v["asOfDate"], v.get("currencyCode", ""), v["reportedValue"]["raw"]))
    df = pd.DataFrame(rows, columns=["item", "fye", "currency", "value"])
    return df.assign(fye=pd.to_datetime(df["fye"]), value=df["value"].astype(float))


def _shares(symbol: str, data, throttle) -> pd.DataFrame | None:
    j = _get_json(data, TIMESERIES.format(s=symbol) + _period(), throttle)
    if j is None:
        return None
    res = ((j.get("timeseries") or {}).get("result") or [{}])[0]
    return pd.DataFrame({
        "date": pd.to_datetime(res.get("timestamp", []), unit="s"),
        "shares": pd.Series(res.get("shares_out", []), dtype=float),
    })


ENOUGH = 0.95  # from its bound (schedule.BOUND) a June's vintage completes once Yahoo has answered for this share of its symbols
BUDGET = 2 * 3600  # seconds a night asks for statements and share counts; it leaves the rest to the next night


def fetch_statements(symbols, kinds, workers: int = 10, per_second: float = 3.0, now: pd.Timestamp | None = None,
                     budget: float | None = None, count: dict | None = None) -> dict[str, float]:
    """Annual statement items into a statements vintage (statements_kind), and the raw (not
    split-adjusted) shares-outstanding series ("shares"). Each job rechecks the cache, so two
    processes can split the kinds between them. A symbol Yahoo answers is kept, one with no
    statements as an empty file, and never asked again. A vintage is complete, from its June 30 (the
    listing copy that counts it exists then), once Yahoo has answered for every symbol it counts
    (`count`, kind -> the symbols listed on its June 30; else `symbols`), or, from the first run on or after its June's bound (schedule.BOUND, July 15,
    `now` the run's time), for ENOUGH of them: then its folder says so, naming the symbols never
    answered, so a replay reads the same vintage from it, and it is never fetched into again.
    Under ENOUGH it stays open, however long. Only an HTTP 200 is an answer. Each file records
    the night it was fetched (`fetched`, captured), so its statements are the issuer's that held
    the ticker then; a run on a weekend dates its files and a completion Monday, its night, but
    completes nothing its own day could not, so never before the June 30 copy exists (GPT 6g P1.1,
    6h). A share count Yahoo has nothing for is asked again with the others, about
    monthly. A run stops asking once `budget` seconds are spent, statements first, and leaves
    the rest to the next night. Returns, for each statements vintage asked, the share of the
    symbols it counts Yahoo has answered for."""
    now = now if now is not None else pd.Timestamp.now()
    night = pd.offsets.BDay().rollforward(now)
    kinds = sorted((k for k in kinds if not (CACHE / k / COMPLETE).exists()), key=lambda k: k == "shares")
    data, throttle = YfData(), _Throttle(per_second)
    deadline = time.monotonic() + (budget if budget is not None else float("inf"))

    def due(kind, ss):
        if kind == "shares":
            return [s for s in ss if not (p := _path(kind, s)).exists() or _older(p, SHARES_REFRESH)]
        return [s for s in ss if not _path(kind, s).exists()]

    jobs = [(k, s) for k in kinds for s in due(k, symbols)]
    print(f"{'+'.join(kinds)}: {len(jobs)} to fetch", flush=True)

    def run(job):
        kind, s = job
        if time.monotonic() > deadline or not due(kind, [s]):
            return
        df = (_shares if kind == "shares" else _statements)(s, data, throttle)
        if df is None:  # no answer: asked again the next night
            return
        if kind != "shares":
            df.attrs["fetched"] = f"{night:%Y-%m-%d}"
            write_atomic(_path(kind, s), df)  # with no statements too: Yahoo answered
        elif len(df):
            if not _todo(kind, [s]):  # append-only: cached counts stay as first reported
                old = pd.read_parquet(_path(kind, s))
                df = pd.concat([old, df[df["date"] > old["date"].max()]], ignore_index=True)
            write_atomic(_path(kind, s), df)
        else:  # Yahoo has no counts for it (delisted): ask again in a month, not every night
            write_atomic(_path(kind, s), pd.read_parquet(_path(kind, s)) if _path(kind, s).exists() else df)

    with ThreadPoolExecutor(workers) as pool:
        for n, _ in enumerate(pool.map(run, jobs), 1):
            if n % 250 == 0:
                print(f"{'+'.join(kinds)}: {n}/{len(jobs)}", flush=True)
    if time.monotonic() > deadline:
        print(f"{'+'.join(kinds)}: stopped after {budget:.0f} seconds; the next night asks the rest", flush=True)
    covered = {}
    for kind in kinds:
        if kind == "shares":
            continue
        everyone = sorted(set((count or {}).get(kind, symbols)))
        left = [s for s in everyone if not _path(kind, s).exists()]
        covered[kind] = 1 - len(left) / max(len(everyone), 1)
        empty = sum(pq.read_metadata(_path(kind, s)).num_rows == 0 for s in everyone if s not in left)
        print(f"{kind}: Yahoo answered for {len(everyone) - len(left)} of {len(everyone)} symbols", flush=True)
        june = int(kind.rsplit("/", 1)[1])
        # never before its June 30 listing copy exists, which counts its symbols (GPT 6g P1.1)
        if now >= pd.Timestamp(june, 6, 30) and (not left or (now >= pd.Timestamp(june, *schedule.BOUND) and covered[kind] >= ENOUGH)):
            never = f", {len(left)} never answered by the bound ({', '.join(left)})" if left else ""
            write_atomic(CACHE / kind / COMPLETE, f"{len(everyone)} symbols answered, {empty} with no statements{never}, "
                                                  f"completed {night:%Y-%m-%d %H:%M}\n".encode())
    return covered


def outstanding(market: str, now: pd.Timestamp) -> list[str]:
    """The statements vintages a night asks for: this June's from its June day (schedule.STATEMENTS),
    and every June's since the first complete one (the research backfill's) still incomplete,
    fetched into or not, so neither a rollover nor a later June's completion ever drops one."""
    june = int(statements_kind(now, market).rsplit("/", 1)[1])
    first = first_vintage(market)
    years = range(first + 1, june) if first is not None else [y for y in (june - 1,) if (CACHE / FUNDAMENTALS / market / str(y)).exists()]
    years = [*years, *([june] if now >= pd.Timestamp(june, *schedule.STATEMENTS) else [])]
    return [k for y in years if not (CACHE / (k := f"{FUNDAMENTALS}/{market}/{y}") / COMPLETE).exists()]


def first_vintage(market: str) -> int | None:
    """The first June with a complete vintage: the research backfill's, which every older June reads."""
    have = sorted(int(p.parent.name) for p in (CACHE / FUNDAMENTALS / market).glob(f"[0-9]*/{COMPLETE}"))
    return have[0] if have else None


def _load(kind: str, symbols, columns=()) -> pd.DataFrame:
    frames = [f.assign(symbol=s) for s in symbols if (p := _path(kind, s)).exists() and len(f := pd.read_parquet(p))]
    dtype = lambda c: "datetime64[ns]" if c in ("date", "fye") else object if c in ("item", "currency", "symbol") else float
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame({c: pd.Series(dtype=dtype(c)) for c in [*columns, "symbol"]})


def price_rows(symbols) -> dict[str, int]:
    return {s: pq.read_metadata(p).num_rows if (p := _path("prices", s)).exists() else 0 for s in symbols}


def load_prices(symbols, asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """Cached bars; with `asof`, the UTC time of a night's run (pipeline.run_at), those its fetch
    kept: from the file the cache held that night (kept_at), a session's bars from before its own
    date (last_kept), an FX pair's once their UTC day was over (settled), and those the cache had
    first held by then (held). panel.build also puts them back on that day's split basis."""
    have = archives() if asof is not None else {}
    old = {s: a for s in symbols if (a := kept_at(s, pd.Timestamp(asof).normalize() if asof is not None else None, have))}
    p = _load("prices", [s for s in symbols if s not in old], ["date", "close", "adj_close", "splits", "volume"])
    if old:  # as the cache held them that night
        p = pd.concat([p, *(load_replaced(s, a) for s, a in old.items())], ignore_index=True)
    if asof is None:
        return p
    fx = p["symbol"].str.endswith("=X")
    keep = (p["date"] <= last_kept(asof)) & (~fx | (p["date"] <= settled(FX_SESSION, pd.Timestamp(asof).tz_localize("UTC")))) & held(p, asof)
    return p[keep].reset_index(drop=True)


def held(p: pd.DataFrame, asof: pd.Timestamp) -> pd.Series:
    """Bars the cache held by the run at `asof`: those it first held by that night (`seen`, the
    run's date), or on time (no `seen`: history fetched whole, or cached before bars kept it)."""
    if "seen" not in p:
        return pd.Series(True, index=p.index)
    return p["seen"].isna() | (p["seen"] <= pd.Timestamp(asof).normalize())


def load_statements(symbols, june: int, market: str, exact: bool = True, asof: pd.Timestamp | None = None) -> pd.DataFrame:
    v = vintage(june, market, exact, asof)
    return _load(f"{FUNDAMENTALS}/{market}/{v}", symbols if v else [], ["item", "fye", "currency", "value"])


def load_shares(symbols, asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """Raw share counts as reported; with `asof`, only reports dated by then."""
    s = _load("shares", symbols, ["date", "shares"])
    return s if asof is None else s[s["date"] <= asof].reset_index(drop=True)


def statement_currencies(market: str) -> set[str]:
    """Every currency a market's statements vintages report in: a build converts each at the fiscal
    year-end rate, so fetch-prices fetches its pair."""
    return {c for p in sorted((CACHE / FUNDAMENTALS / market).glob("[0-9]*/[!.]*.parquet"))
            for c in pq.read_table(p, columns=["currency"]).column(0).to_pylist()} - {"", None}


def fx_symbol(currency: str) -> str:
    """Yahoo's units-per-USD pair."""
    return f"{currency}=X"


def usd_per_unit(currency: str, days: pd.DatetimeIndex, asof: pd.Timestamp | None = None) -> pd.Series:
    """USD value of one unit of `currency` at the end of each day, from Yahoo's <currency>=X
    close (units per USD), carried forward over days the FX market had no close.

    Yahoo dates an FX bar by the London day it opens, so the close it dates D is the rate at
    about 23:00 UTC on D-1, before Tokyo opens on D (an hourly check matches it at 0.988). The
    end of day D is the close dated the next trading day. Converted with the same-day close,
    JP Mkt-RF tracks KF at 0.84 daily; with the next day's, 0.98. The last day takes the
    latest quote."""
    if currency == "USD":
        return pd.Series(1.0, index=days)
    symbol = fx_symbol(currency)
    per_usd = load_prices([symbol], asof).set_index("date")["close"].sort_index()
    if per_usd.empty:  # fetch-prices fetches and stamps every pair a build needs; a build never does (Gemini 6g P0-2)
        raise RuntimeError(f"the price cache holds no {symbol}{f' by {asof}' if asof is not None else ''}: fetch-prices fetches every pair the build needs")
    per_usd = per_usd[~per_usd.index.duplicated(keep="last")]
    return 1 / per_usd.shift(-1, fill_value=per_usd.iloc[-1]).reindex(days, method="ffill")


def fx_last(currency: str, asof: pd.Timestamp | None = None) -> pd.Timestamp:
    """The date of the latest <currency>=X bar: every day before it has its end-of-day rate (see
    usd_per_unit), the latest day only a quote."""
    return pd.Timestamp.max if currency == "USD" else load_prices([fx_symbol(currency)], asof)["date"].max()


def by_issuer(frame: pd.DataFrame, tickers: dict) -> pd.DataFrame:
    """Rows of each issuer from the first of its tickers (issuer -> tickers) the frame has rows of,
    under the issuer's id."""
    if not len(frame):
        return frame
    have = set(frame["symbol"])
    pick = {s: next((t for t in ts if t in have), None) for s, ts in tickers.items()}
    rows = pd.DataFrame([(s, t) for s, t in pick.items() if t], columns=["issuer", "symbol"])
    return frame.merge(rows, on="symbol").drop(columns="symbol").rename(columns={"issuer": "symbol"})


def fundamentals(symbols, currency: str, convert: bool, june: int, market: str, asof: pd.Timestamp | None = None,
                 tickers: dict | None = None) -> pd.DataFrame:
    """Annual rows indexed by (symbol, fy), fy the calendar year of the fiscal year end, with
    be, minority_interest, revenue, cogs, sga, interest, op_profit, total_assets in `currency`, and `reported`, the
    currency of the statement. Rows reported in another currency are converted at the fiscal
    year-end rate before any ratio (MODEC reports in USD and trades in yen), or dropped if not
    `convert`. Read from the market's vintage fetched for the June `june` formation, without
    fiscal years ending after its June 30, which a vintage fetched later can hold. With `tickers`
    (issuer -> the tickers whose files are its, issuers.Issuers.statements) the symbols are issuers."""
    if tickers is None:
        st = load_statements(symbols, june, market, asof=asof)
    else:
        st = by_issuer(load_statements(sorted({t for ts in tickers.values() for t in ts}), june, market, asof=asof), tickers)
    st = st[st["fye"] <= pd.Timestamp(june, 6, 30)]
    st = st.assign(currency=st["currency"].replace("", currency))
    if not convert:
        st = st[st["currency"] == currency]
    for c in set(st["currency"]) - {currency}:
        rows = (st["currency"] == c) & (st["item"] != "OrdinarySharesNumber")
        fye = pd.DatetimeIndex(st.loc[rows, "fye"])
        st.loc[rows, "value"] *= (usd_per_unit(c, fye, asof) / usd_per_unit(currency, fye, asof)).to_numpy()
    reported = st.groupby(["symbol", "fye"])["currency"].first()
    wide = st.pivot_table(index=["symbol", "fye"], columns="item", values="value", aggfunc="last")
    wide = wide.reindex(columns=ANNUAL)
    interest = wide["InterestExpense"].fillna(wide["InterestExpenseNonOperating"])
    out = pd.DataFrame({
        # FF book equity is stockholders' equity minus preferred stock, plus deferred taxes. Yahoo's
        # deferred tax item is not Compustat's TXDITC: adding it moves our NYSE B/M 70th percentile
        # for June 2025 to 0.753 from 0.698, against KF's 0.684, so it is left out.
        "be": wide["CommonStockEquity"].fillna(wide["StockholdersEquity"] - wide["PreferredStockEquity"].fillna(0)),
        "minority_interest": wide["MinorityInterest"],
        "revenue": wide["TotalRevenue"],
        "cogs": wide["CostOfRevenue"],
        # cogs, sga and interest only gate OP eligibility, as KF's rule does; Compustat's SG&A has R&D
        "sga": wide[["SellingGeneralAndAdministration", "ResearchAndDevelopment"]].sum(axis=1, min_count=1),
        "interest": interest,
        # FF's OP numerator, REVT - COGS - XSGA - XINT, is Compustat OIBDP - XINT, since Compustat's
        # COGS and XSGA hold neither D&A nor special items. Yahoo's normalized EBITDA less interest
        # is nearest. Banks have no EBITDA and report revenue net of interest expense, so theirs is
        # pre-tax income plus D&A (JPM 2024: 0.26 of BE, not 0.04).
        "op_profit": (wide["NormalizedEBITDA"].fillna(wide["EBITDA"]) - interest.fillna(0))
        .fillna(wide["PretaxIncome"] + wide["ReconciledDepreciation"].fillna(0)),
        "total_assets": wide["TotalAssets"],
        "reported": reported,
    }).reset_index()
    out["fy"] = out["fye"].dt.year
    # A year end moved within a calendar year (VWAV: March to September 2024) leaves two in it.
    # The later is that year's; the earlier fills the year before if nothing else does, else goes.
    out = out.sort_values("fye")
    earlier = out.duplicated(["symbol", "fy"], keep="last")
    taken = pd.MultiIndex.from_frame(out.loc[~earlier, ["symbol", "fy"]])
    free = ~pd.MultiIndex.from_arrays([out["symbol"], out["fy"] - 1]).isin(taken)
    out.loc[earlier & free, "fy"] -= 1
    return out.drop_duplicates(["symbol", "fy"], keep="last").set_index(["symbol", "fy"])
