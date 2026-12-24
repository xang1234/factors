"""The Yahoo fetch cache: what a nightly or yearly run fetches, and which vintage a build reads."""

import time

import numpy as np
import pandas as pd
import pytest

from factors.sources import yf


def _statement(value: float) -> pd.DataFrame:
    return pd.DataFrame({"item": ["TotalAssets"], "fye": pd.to_datetime(["2026-03-31"]), "currency": ["USD"], "value": [value]})


def test_statements_fetched_each_july_start_a_new_vintage(monkeypatch, tmp_path):
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(100.0))
    yf.fetch_statements(["A"], kinds=(yf.statements_kind(pd.Timestamp("2026-11-30"), "US"),))
    # a June 2027 run must not find last year's vintage cached and skip the fetch
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(200.0))
    yf.fetch_statements(["A"], kinds=(yf.statements_kind(pd.Timestamp("2027-07-01"), "US"),), now=pd.Timestamp("2027-07-01"))
    assert yf.load_statements(["A"], 2027, "US")["value"].tolist() == [200.0]
    assert yf.load_statements(["A"], 2026, "US")["value"].tolist() == [100.0]  # June 2026 keeps its vintage
    # a formation older than every vintage reads the earliest one, restated
    assert yf.load_statements(["A"], 2025, "US")["value"].tolist() == [100.0]


def _bars(days, close, adj):
    return pd.DataFrame({"date": days, "close": close, "adj_close": adj, "splits": 0.0, "volume": 1000.0})


def _yahoo(frames: dict) -> pd.DataFrame:
    """What yf.download(group_by='ticker') answers: a column block per symbol."""
    blocks = {s: f.set_index("date").rename(columns={"close": "Close", "adj_close": "Adj Close", "splits": "Stock Splits", "volume": "Volume"})
              for s, f in frames.items()}
    return pd.concat(blocks, axis=1, sort=True)


def _fetch(monkeypatch, tmp_path, cached: dict, answer, age_days: dict | None = None, through=pd.Timestamp("2099-12-31"), current=None):
    """Run fetch_prices on a cache holding `cached` bars (files `age_days` old), with Yahoo
    answering answer(symbol, start) from that start, keeping bars dated by `through`, tonight's
    listing naming `current` (None: every symbol)."""
    import os
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    for s, bars in cached.items():
        write_atomic(tmp_path / "prices" / f"{s}.parquet", bars)
        t = time.time() - (age_days or {}).get(s, 0) * 86400
        os.utime(tmp_path / "prices" / f"{s}.parquet", (t, t))
    asked = []

    def download(symbols, start, **kw):
        start = pd.Timestamp(start)
        asked.append((tuple(symbols), start))
        bars = {s: f[f["date"] >= start] for s in symbols if not (f := answer(s, start)).empty}
        return _yahoo(bars) if bars else pd.DataFrame()

    monkeypatch.setattr(yf.yf, "download", download)
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)
    yf.fetch_prices(list(cached), through=through, current=current)
    return asked, {s: pd.read_parquet(tmp_path / "prices" / f"{s}.parquet").set_index("date") for s in cached}


def test_a_cached_symbol_is_refetched_from_before_its_last_day_and_spliced(monkeypatch, tmp_path):
    days = pd.bdate_range("2026-11-02", "2026-11-27")
    cached = _bars(days, [100.0 + i for i in range(len(days))], [90.0 + i for i in range(len(days))])
    # Yahoo now: a dividend has rescaled adj_close by 0.98, one overlap close was revised, two new days
    fresh = cached.set_index("date").reindex(pd.bdate_range("2026-11-02", "2026-12-01")).reset_index(names="date")
    fresh["adj_close"] *= 0.98
    fresh.loc[fresh["date"] == "2026-11-20", "close"] += 5.0
    fresh.loc[fresh["date"] > "2026-11-27", ["close", "adj_close", "splits"]] = [[130.0, 120.0, 0.0], [131.0, 121.0, 0.0]]
    asked, got = _fetch(monkeypatch, tmp_path, {"A": cached}, lambda s, start: fresh)
    assert asked[0][1] <= pd.Timestamp("2026-11-13")  # about ten trading days back
    got = got["A"]
    assert len(got) == len(days) + 2
    assert got.loc["2026-11-02", "adj_close"] == pytest.approx(90.0 * 0.98)  # old history on Yahoo's new basis
    assert got.loc["2026-11-20", "close"] == 119.0  # Yahoo's newest answer; the ledger keeps what was published


def test_a_split_inside_the_overlap_carries_the_cached_history_onto_its_basis(monkeypatch, tmp_path):
    # the cache was fetched the day of a 2-for-1 split that Yahoo had not yet applied to the
    # bars before it; now it has
    days = pd.bdate_range("2026-11-02", "2026-11-27")
    real = pd.Series(100.0, index=days).where(days < "2026-11-20", 50.0)
    cached = _bars(days[days <= "2026-11-20"], real[:"2026-11-20"].to_numpy(), real[:"2026-11-20"].to_numpy())
    now = real.where(days >= "2026-11-20", real / 2)
    fresh = _bars(days, now.to_numpy(), now.to_numpy()).assign(splits=np.where(days == "2026-11-20", 2.0, 0.0))
    _, got = _fetch(monkeypatch, tmp_path, {"A": cached}, lambda s, start: fresh)
    assert got["A"]["close"].pct_change().abs().max() == 0.0  # no false 2x move anywhere


def test_a_bad_print_on_the_first_shared_day_does_not_rescale_the_history(monkeypatch, tmp_path):
    days = pd.bdate_range("2026-11-02", "2026-11-27")
    cached = _bars(days, [100.0 + i for i in range(len(days))], [100.0 + i for i in range(len(days))])
    fresh = cached.copy()
    first = days[days >= pd.Timestamp("2026-11-27") - yf.OVERLAP][0]
    cached.loc[cached["date"] == first, ["close", "adj_close"]] *= 3  # the cache caught a bad print Yahoo has since fixed
    _, got = _fetch(monkeypatch, tmp_path, {"A": cached}, lambda s, start: fresh)
    assert got["A"].loc["2026-11-02", "close"] == 100.0


def test_an_answer_that_shares_no_day_with_the_cache_is_refetched_in_full(monkeypatch, tmp_path):
    days = pd.bdate_range("2026-09-01", "2026-11-27")
    cached = {"A": _bars(days[:40], np.full(40, 10.0), np.full(40, 10.0)),  # last bar 2026-10-26
              "B": _bars(days, np.full(len(days), 3.0), np.full(len(days), 3.0))}
    # Yahoo's history for A now: a 1-for-2 split since, and nothing between Oct 26 and Nov 16
    a_now = _bars(days, np.full(len(days), 5.0), np.full(len(days), 5.0))
    a_now = a_now[(a_now["date"] <= "2026-10-26") | (a_now["date"] >= "2026-11-16")]
    answer = lambda s, start: cached["B"] if s == "B" else a_now if start <= pd.Timestamp(yf.PRICE_START) else a_now[a_now["date"] >= "2026-11-16"]
    _, got = _fetch(monkeypatch, tmp_path, cached, answer)
    assert got["A"]["close"].tolist() == [5.0] * len(a_now)  # Yahoo's full history, no synthetic -50%


def test_a_symbol_that_stopped_trading_is_refetched_in_full_about_monthly(monkeypatch, tmp_path):
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    live = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    halted = _bars(days[:40], np.full(40, 7.0), np.full(40, 7.0))  # no bar since July
    resumed = _bars(days, np.full(len(days), 7.0), np.full(len(days), 7.0))
    asked, got = _fetch(monkeypatch, tmp_path, {"A": live, "H": halted, "J": halted},
                        lambda s, start: live if s == "A" else resumed if s == "H" else pd.DataFrame(),
                        age_days={"H": 40, "J": 40}, current=["A"])
    assert len(got["H"]) == len(days)
    assert len(got["J"]) == 40  # still gone: kept, and asked again in a month
    assert time.time() - (tmp_path / "prices" / "J.parquet").stat().st_mtime < 60


def test_share_counts_refresh_about_monthly_and_keep_their_history(monkeypatch, tmp_path):
    import os
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    old = pd.DataFrame({"date": pd.to_datetime(["2026-09-01", "2026-10-01"]), "shares": [100.0, 101.0]})
    for s, age_days in [("STALE", 40), ("FRESH", 5)]:
        write_atomic(tmp_path / "shares" / f"{s}.parquet", old)
        t = time.time() - age_days * 86400
        os.utime(tmp_path / "shares" / f"{s}.parquet", (t, t))
    # Yahoo now restates the September count and adds November's
    now = pd.DataFrame({"date": pd.to_datetime(["2026-09-01", "2026-10-01", "2026-11-01"]), "shares": [999.0, 101.0, 102.0]})
    fetched = []
    monkeypatch.setattr(yf, "_shares", lambda s, data, throttle: fetched.append(s) or now)
    yf.fetch_statements(["STALE", "FRESH"], kinds=("shares",))
    assert fetched == ["STALE"]
    assert pd.read_parquet(tmp_path / "shares" / "STALE.parquet")["shares"].tolist() == [100.0, 101.0, 102.0]


def test_a_june_formation_never_reads_the_year_before_once_vintages_exist(monkeypatch, tmp_path):
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(100.0))
    # the June job fetches on June 26 into the folder its June 30 formation reads
    assert yf.statements_kind(pd.Timestamp("2027-06-26"), "US") == "fundamentals/US/2027"
    yf.fetch_statements(["A"], kinds=(yf.statements_kind(pd.Timestamp("2026-11-30"), "US"),))
    assert yf.vintage(2025, "US") == 2026  # older than the first fetch: the backfill reads the earliest
    assert yf.vintage(2027, "US") is None  # an early-July run without June 2027's vintage waits for it
    assert yf.load_statements(["A"], 2027, "US").empty
    assert yf.vintage(2027, "US", exact=False) == 2026  # firm maps may use the latest before


def test_fetching_one_markets_statements_never_completes_another_markets_vintage(monkeypatch, tmp_path):
    """Each market's statements vintage is its own folder, complete once that market's symbols
    were all answered: the US fetch completing June 2027 leaves Japan's to wait for its own."""
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(100.0))
    june = pd.Timestamp("2027-06-30")
    yf.fetch_statements(["A"], kinds=(yf.statements_kind(june, "US"),), now=june)
    assert yf.vintage(2027, "US") == 2027
    assert yf.vintage(2027, "JP") is None
    yf.fetch_statements(["7203.T"], kinds=(yf.statements_kind(june, "JP"),), now=june)  # fetches, not skips
    assert yf.load_statements(["7203.T"], 2027, "JP")["value"].tolist() == [100.0]
    assert yf.vintage(2027, "JP") == 2027
    assert yf.load_statements(["7203.T"], 2027, "US").empty


def test_a_vintage_counts_only_once_every_symbol_was_answered_and_never_changes_after(monkeypatch, tmp_path):
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    june = pd.Timestamp("2027-06-30")
    kind = yf.statements_kind(june, "US")
    # throttled midway: B gets no answer, so the June 2027 formation waits
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: None if s == "B" else _statement(100.0))
    yf.fetch_statements(["A", "B", "C"], kinds=(kind,), now=june)
    assert yf.vintage(2027, "US") is None
    # the next run asks B again, and Yahoo has nothing for it, which is an answer too
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(100.0).iloc[:0])
    yf.fetch_statements(["A", "B", "C"], kinds=(kind,), now=june)
    assert yf.vintage(2027, "US") == 2027
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(300.0))
    yf.fetch_statements(["A", "B", "C", "D"], kinds=(kind,), now=june)
    assert yf.load_statements(["A", "B", "C", "D"], 2027, "US").groupby("symbol")["value"].sum().to_dict() == {"A": 100.0, "C": 100.0}


def test_a_symbol_with_no_share_counts_is_asked_again_monthly_not_nightly(monkeypatch, tmp_path):
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    asked = []
    monkeypatch.setattr(yf, "_shares", lambda s, data, throttle: asked.append(s) or pd.DataFrame({"date": pd.to_datetime([]), "shares": []}))
    yf.fetch_statements(["GONE"], kinds=("shares",))
    yf.fetch_statements(["GONE"], kinds=("shares",))  # the next night
    assert asked == ["GONE"] and yf.load_shares(["GONE"]).empty


def test_fetch_prices_refreshes_every_currency_a_build_waits_for(monkeypatch):
    """A day seals once every currency the market's listings quote in has an FX bar after it
    (pipeline.build), so the nightly fetch refreshes each of them, not only the market's own: a
    JPY line in an archived SGX copy left SG waiting on a JPY=X nothing refreshed."""
    import dataclasses
    from factors import __main__
    from factors.markets import MARKETS
    listings = pd.DataFrame({"symbol": ["D05.SI", "PJX.SI"], "currency": ["SGD", "JPY"], "exchange": "Mainboard",
                             "asof": pd.Timestamp("2025-01-30"), "source": "sgx"})
    monkeypatch.setitem(MARKETS, "SG", dataclasses.replace(MARKETS["SG"], universe=lambda asof=None: listings))
    asked = []
    monkeypatch.setattr(yf, "fetch_prices", lambda symbols, through, current=None, **kw: asked.extend(symbols))
    __main__.main(["fetch-prices", "SG"])
    assert {"SGD=X", "JPY=X"} <= set(asked)


def test_a_cached_symbol_without_volume_is_refetched_in_full_once(monkeypatch, tmp_path):
    """The stale-price rule needs each day's volume, which the cache did not keep at first."""
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    old = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0)).drop(columns="volume")
    now = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    live = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    asked, got = _fetch(monkeypatch, tmp_path, {"A": old, "G": old, "L": live}, lambda s, start: now if s in ("A", "L") else pd.DataFrame())
    assert got["A"]["volume"].eq(1000.0).all() and len(got["A"]) == len(days)
    # Yahoo has nothing for G tonight: its bars stay as they were, without volume rather than NaN
    # volume that would make every bar look untraded, and it is asked in full again the next night
    assert len(got["G"]) == len(days) and "volume" not in got["G"]
    asked.clear()
    yf.fetch_prices(["G", "L"], through=pd.Timestamp("2099-12-31"))
    assert ("G", "L") in [(*sorted(a),) for a, start in asked if start == pd.Timestamp(yf.PRICE_START)]  # L, the canary, rides along


def test_fetch_prices_refreshes_every_fx_pair_the_cache_holds(monkeypatch, tmp_path):
    """A pair fetched once to convert statements (CNY for an HK stock reporting in yuan) is
    refreshed each night too, or a later June converts at a rate frozen when it was first read."""
    import dataclasses
    from factors import __main__
    from factors.cache import write_atomic
    from factors.markets import MARKETS
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    write_atomic(tmp_path / "prices" / "CNY=X.parquet", _bars(pd.bdate_range("2026-11-02", periods=3), 7.1, 7.1))
    listings = pd.DataFrame({"symbol": ["0700.HK"], "currency": ["HKD"], "exchange": "Main", "asof": pd.Timestamp("2026-11-30"), "source": "hkex"})
    monkeypatch.setitem(MARKETS, "HK", dataclasses.replace(MARKETS["HK"], universe=lambda asof=None: listings))
    asked = []
    monkeypatch.setattr(yf, "fetch_prices", lambda symbols, through, current=None, **kw: asked.extend(symbols))
    __main__.main(["fetch-prices", "HK"])
    assert {"HKD=X", "CNY=X"} <= set(asked)


def test_a_scheduled_night_with_no_new_session_is_not_due(monkeypatch, tmp_path, capsys):
    """`factors due` tells market.yml whether tonight's job has a session to keep: Yahoo holds a
    bar, by the day tonight settles, for one of the market's probes (schedule.PROBES) on the
    weekday before tonight or since. With Monday December 7 a holiday, Tuesday's night is not due,
    its own session still forming counting nothing; Monday's night is (Friday's session), and so is
    a night Yahoo answers nothing for a probe (throttled: the night's guard judges it) or whose
    newest bar is over STALE weekdays old (a feed gone quiet: the build holds and fails, loud).
    A skipped night is a night missed, which a store already survives (seeded = empty)."""
    from factors import __main__

    def due(days, now, probes=slice(None)):
        _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days, 10.0, 10.0) for s in symbols[probes]})
        __main__.main(["due", "TW"], now=pd.Timestamp(now))
        return capsys.readouterr().out.splitlines()[-1]

    fri = pd.bdate_range("2026-11-02", "2026-12-04")
    holiday = fri.append(pd.DatetimeIndex(["2026-12-08"]))  # no Monday bar; Tuesday's is forming at 18:30
    assert due(holiday, "2026-12-08 18:30") == "run=0"
    assert due(fri.append(pd.DatetimeIndex(["2026-12-07"])), "2026-12-08 18:30") == "run=1"
    assert due(fri, "2026-12-07 18:30") == "run=1"
    assert due(holiday, "2026-12-08 18:30", probes=slice(1, None)) == "run=1"
    assert due(pd.bdate_range("2026-11-02", "2026-11-13"), "2026-12-08 18:30") == "run=1"


def test_a_scheduled_job_github_starts_late_is_its_scheduled_nights(monkeypatch, tmp_path, capsys):
    """GitHub started asia.yml's 10:30 UTC run of December 23, 2026 at 17:29 UTC, past midnight in
    Asia, when Yahoo held no bar of the 23rd's session yet (it fills a session's bars over its
    night): that job is the 23rd's night, which keeps the 22nd's session, so it is due and its fetch
    keeps through the 22nd. So are the 21st's at 19:54 UTC, when Yahoo's newest JP bar was Friday's,
    and the US's 22:30 UTC run of the 15th at 09:55 UTC on the 16th. A holiday stays one: with
    Taiwan's Monday the 7th closed, Tuesday's night started at 17:29 UTC has no session to keep."""
    import dataclasses
    from factors import __main__
    from factors.markets import MARKETS
    local = lambda m, utc: pd.Timestamp(utc, tz="UTC").tz_convert(MARKETS[m].session[0]).tz_localize(None)

    def due(m, days, utc):
        _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days, 10.0, 10.0) for s in symbols})
        __main__.main(["due", m], now=local(m, utc))
        return capsys.readouterr().out.splitlines()[-1]

    for m in ("JP", "HK", "SG", "KR", "TW"):
        assert due(m, pd.bdate_range("2026-11-02", "2026-12-22"), "2026-12-23 17:29") == "run=1", m
    for m in ("JP", "KR"):
        assert due(m, pd.bdate_range("2026-11-02", "2026-12-18"), "2026-12-21 19:54") == "run=1", m
    assert due("US", pd.bdate_range("2026-11-02", "2026-12-14"), "2026-12-16 09:55") == "run=1"
    holiday = pd.bdate_range("2026-11-02", "2026-12-04").append(pd.DatetimeIndex(["2026-12-08"]))
    assert due("TW", holiday, "2026-12-08 17:29") == "run=0"

    kept = []
    listings = pd.DataFrame({"symbol": ["7203.T"], "currency": "JPY", "exchange": "Prime", "asof": pd.Timestamp("2026-12-01"), "source": "jpx"})
    monkeypatch.setitem(MARKETS, "JP", dataclasses.replace(MARKETS["JP"], universe=lambda asof=None: listings))
    monkeypatch.setattr(yf, "fetch_prices", lambda symbols, through, **kw: kept.append(through))
    __main__.main(["fetch-prices", "JP"], now=local("JP", "2026-12-23 17:29"))
    assert kept[0] == pd.Timestamp("2026-12-22")


def test_a_batch_yahoo_throttles_is_asked_again_and_a_fetch_it_keeps_failing_fails(monkeypatch, tmp_path):
    """yf.download reports a throttled ticker as empty. A night must not seal fewer stocks
    because a batch came back empty: the batch is asked again, and a fetch Yahoo keeps
    answering with nothing fails."""
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    bars = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    now = pd.concat([bars, _bars(pd.bdate_range("2026-11-30", periods=1), 10.5, 10.5)], ignore_index=True)
    batch = {f"S{i}": bars for i in range(10)}
    calls = []
    asked, got = _fetch(monkeypatch, tmp_path, batch, lambda s, start: calls.append(s) or (now if len(calls) > len(batch) else pd.DataFrame()))
    assert {len(b) for b in got.values()} == {len(days) + 1}
    with pytest.raises(RuntimeError):
        _fetch(monkeypatch, tmp_path / "throttled", batch, lambda s, start: pd.DataFrame())
    # a cache lost whole, refetched while Yahoo throttles, fails too rather than build on nothing
    monkeypatch.setattr(yf, "CACHE", tmp_path / "lost")
    with pytest.raises(RuntimeError):
        yf.fetch_prices(["A", "B"], through=pd.Timestamp("2099-12-31"))


def test_a_batch_yahoo_answers_in_part_is_asked_again_for_the_rest_and_fails_if_they_stay_missing(monkeypatch, tmp_path, capsys):
    """Yahoo answering 1 of 10 symbols that traded on the last session is throttling too: the 9
    are asked again, and a fetch that still lacks them fails, after keeping what it got, and
    says how many it refreshed (GPT final P0-1). A symbol tonight's listing no longer names, which
    Yahoo has dropped (a moved ticker), is named, not fatal."""
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    bars = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    now = pd.concat([bars, _bars(pd.bdate_range("2026-11-30", periods=1), 10.5, 10.5)], ignore_index=True)
    batch = {f"S{i}": bars for i in range(10)}
    asks = []

    def later(s, start):
        asks.append(s)
        return now if s == "S0" or asks.count(s) > 1 else pd.DataFrame()

    asked, got = _fetch(monkeypatch, tmp_path, batch, later)
    assert {len(b) for b in got.values()} == {len(days) + 1}
    assert sorted(asked[1][0]) == [f"S{i}" for i in range(1, 10)]  # only the missing are asked again
    assert "refreshed 9 of 9 asked, again 9/9" in capsys.readouterr().out
    with pytest.raises(RuntimeError, match="S1"):
        _fetch(monkeypatch, tmp_path / "partial", batch, lambda s, start: now if s == "S0" else pd.DataFrame())
    assert "refreshed 1 of 10" in capsys.readouterr().out
    assert pd.read_parquet(tmp_path / "partial" / "prices" / "S0.parquet")["date"].max() == pd.Timestamp("2026-11-30")
    # H stopped trading a week before the last session, no listing names it tonight, and Yahoo has nothing for it now
    _, got = _fetch(monkeypatch, tmp_path / "halted", {**batch, "H": bars[:-5]}, lambda s, start: pd.DataFrame() if s == "H" else now,
                    current=list(batch))
    assert len(got["H"]) == len(days) - 5 and "H" in capsys.readouterr().out


def test_a_vintage_is_dated_by_its_completion_not_its_files(monkeypatch, tmp_path):
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    write_atomic(tmp_path / "fundamentals" / "US" / "2026" / "A.parquet", _statement(1.0))  # a file written today
    write_atomic(tmp_path / "fundamentals" / "US" / "2026" / yf.COMPLETE, b"1 symbols answered, completed 2026-07-01 09:00\n")
    assert yf.vintage_date(2026, "US") == pd.Timestamp("2026-07-01")


def test_a_replay_before_the_first_vintage_completed_maps_firms_and_moves_from_it(monkeypatch, tmp_path):
    """The first vintage is the research backfill's for everything before it was completed: a
    replay of a night before then waits for its June's sorts, but maps classes and ticker moves
    from it as the full build does, rather than from nothing."""
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    write_atomic(tmp_path / "fundamentals" / "US" / "2026" / "A.parquet", _statement(1.0))
    write_atomic(tmp_path / "fundamentals" / "US" / "2026" / yf.COMPLETE, b"1 symbols answered, completed 2026-12-01 09:00\n")
    night = pd.Timestamp("2026-11-27")
    assert yf.vintage(2026, "US", asof=night) is None  # June 2026's sorts wait for it
    assert yf.vintage(2026, "US", exact=False, asof=night) == 2026
    assert yf.vintage(2025, "US", asof=night) == 2026


def test_a_bar_for_a_session_still_forming_is_never_cached(monkeypatch, tmp_path):
    """A fetch while a market trades, or before Yahoo has settled its close, gets a bar for the
    day so far: it is dropped, and a later fetch replaces one an earlier fetch kept."""
    days = pd.bdate_range("2026-11-02", "2026-11-30")
    cached = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    intraday = pd.concat([cached, _bars(pd.DatetimeIndex(["2026-12-01"]), 9.0, 9.0)], ignore_index=True)
    _, got = _fetch(monkeypatch, tmp_path, {"A": cached}, lambda s, start: intraday, through=pd.Timestamp("2026-11-30"))
    assert got["A"].index.max() == pd.Timestamp("2026-11-30")
    # an earlier fetch kept December 1 intraday; tonight's, after the close, has the full session
    full = pd.concat([cached, _bars(pd.DatetimeIndex(["2026-12-01"]), 9.5, 9.5)], ignore_index=True)
    _, got = _fetch(monkeypatch, tmp_path / "kept", {"A": intraday}, lambda s, start: full, through=pd.Timestamp("2026-12-01"))
    assert got["A"].loc["2026-12-01", "close"] == 9.5
    _, got = _fetch(monkeypatch, tmp_path / "early", {"A": intraday}, lambda s, start: intraday, through=pd.Timestamp("2026-11-30"))
    assert got["A"].index.max() == pd.Timestamp("2026-11-30")


def test_a_session_settles_an_hour_after_its_close_and_counts_from_the_next_run():
    """A session's bars are final an hour after its close, but Yahoo fills them over its night, so a
    run keeps them from the run after its own date; an FX bar once its UTC day is over."""
    from factors.markets import MARKETS
    at = lambda t: pd.Timestamp(t, tz="UTC")
    us, jp = MARKETS["US"].session, MARKETS["JP"].session
    assert yf.settled(us, at("2026-12-01 20:30")) == pd.Timestamp("2026-11-30")  # New York still trading
    assert yf.settled(us, at("2026-12-01 22:30")) == pd.Timestamp("2026-11-30")  # the run of the 1st keeps the 30th's
    assert yf.settled(us, at("2026-12-02 01:00")) == pd.Timestamp("2026-11-30")  # past UTC midnight, still December 1 there
    assert yf.settled(us, at("2026-12-02 22:30")) == pd.Timestamp("2026-12-01")
    assert yf.settled(jp, at("2026-12-01 01:00")) == pd.Timestamp("2026-11-30")  # Tokyo open
    assert yf.settled(jp, at("2026-12-01 10:00")) == pd.Timestamp("2026-11-30")
    assert yf.settled(jp, at("2026-12-02 10:00")) == pd.Timestamp("2026-12-01")
    assert yf.settled(yf.FX_SESSION, at("2026-12-01 10:00")) == pd.Timestamp("2026-11-30")  # today's FX bar moves with the quote
    assert yf.settled(yf.FX_SESSION, at("2026-12-02 00:30")) == pd.Timestamp("2026-12-01")


def test_a_market_runs_on_its_own_date_whatever_the_runner_clock(monkeypatch):
    """The night, the listing copies, quote snapshots and statements markers are dated by the
    market's own calendar: a US run past midnight UTC is still that New York evening's night."""
    import os
    from factors import __main__, pipeline
    seen = []
    monkeypatch.setattr(pipeline, "build", lambda m: seen.append((pd.Timestamp.now(), pd.Timestamp.now(tz=m.session[0]).tz_localize(None))))
    for m in ("US", "JP"):  # conftest restores the time zone after
        os.environ["TZ"] = "UTC"
        time.tzset()
        __main__.main(["build", m])
    assert len(seen) == 2 and all(abs(a - b) < pd.Timedelta(seconds=5) for a, b in seen)


def test_a_dated_copy_that_repeats_the_one_before_is_stored_once(tmp_path):
    """Listing copies and rate and benchmark downloads are kept under their download date. One
    byte for byte the latest earlier copy is a hard link to it, so a store snapshot, which keeps
    hard links, holds each distinct copy once."""
    from factors.cache import write_copy
    for day, data in [("20261130", b"a"), ("20261201", b"a"), ("20261202", b"b"), ("20261203", b"a")]:
        write_copy(tmp_path / "listings" / day / "kind.html", data)
        write_copy(tmp_path / "openapi" / f"sii_{day}.json", data)
    ino = lambda p: (tmp_path / p).stat().st_ino
    assert ino("listings/20261130/kind.html") == ino("listings/20261201/kind.html") != ino("listings/20261202/kind.html")
    assert ino("listings/20261203/kind.html") != ino("listings/20261201/kind.html")  # only the latest earlier copy counts
    assert ino("openapi/sii_20261130.json") == ino("openapi/sii_20261201.json")
    assert [(tmp_path / "listings" / d / "kind.html").read_bytes() for d in ("20261201", "20261202", "20261203")] == [b"a", b"b", b"a"]


def test_an_aqr_download_keeps_only_the_sheets_the_engine_reads(monkeypatch, tmp_path):
    """AQR's daily file is about 55 MB of xlsx, revised monthly; its vintage keeps the factor
    sheets validation reads, every country, as parquet."""
    import io
    from factors.sources import aqr
    days = pd.bdate_range("2026-10-01", periods=3)
    book = io.BytesIO()
    with pd.ExcelWriter(book, engine="openpyxl") as w:
        for sheet in ("BAB Factors", "MKT", "SMB", "HML FF", "UMD", "Definition"):
            pd.DataFrame({"DATE": days.strftime("%m/%d/%Y"), "USA": [0.01, 0.02, 0.03], "JPN": [0.1, 0.2, 0.3]}).to_excel(w, sheet_name=sheet, startrow=18, index=False)
    monkeypatch.setattr(aqr, "VINTAGES", tmp_path)
    monkeypatch.setattr(aqr.requests, "get", lambda *a, **k: type("R", (), {"content": book.getvalue(), "raise_for_status": lambda self: None})())
    assert aqr.daily("UMD", "JPN").tolist() == [0.1, 0.2, 0.3]
    kept = list(tmp_path.rglob("*.*"))
    assert [p.suffix for p in kept] == [".parquet"]
    monkeypatch.setattr(aqr.requests, "get", None)  # read from the vintage now
    assert aqr.daily("BAB", "USA").index.tolist() == list(days)


def test_a_quote_batch_yahoo_throttles_is_asked_again_the_same_day(monkeypatch, tmp_path):
    """Yahoo answers an empty result while it throttles. A batch that stays empty is not kept as
    symbols without quotes for the day: a rerun asks again (Gemini P2-C). A symbol missing from a
    batch Yahoo answered is one it dropped, kept empty so it is not asked again that day."""
    from factors.sources import quotes
    monkeypatch.setattr(quotes, "CACHE", tmp_path)
    monkeypatch.setattr(quotes.time, "sleep", lambda s: None)
    answer = {"throttled": True}
    quote = lambda s: {"symbol": s, "currency": "HKD", "sharesOutstanding": 1e9, "impliedSharesOutstanding": 1e9}
    def get_json(data, url, throttle):
        asked = url.split("symbols=")[1].split(",")
        return {"quoteResponse": {"result": [] if answer["throttled"] else [quote(s) for s in asked if s != "GONE.HK"]}}
    monkeypatch.setattr(quotes.yf, "_get_json", get_json)
    assert quotes.quotes(["0001.HK", "GONE.HK"]).empty
    answer["throttled"] = False
    got = quotes.quotes(["0001.HK", "GONE.HK"])
    assert list(got.index) == ["0001.HK"]
    answer["throttled"] = True  # GONE.HK is not asked again today
    assert list(quotes.quotes(["0001.HK", "GONE.HK"]).index) == ["0001.HK"]


def _june(monkeypatch, root, never: set[str]):
    """A US cache of 20 priced symbols for June 2027's statements: those in `never` Yahoo never
    answers, S01 to S05 it answers with none, the rest with statements. Returns the asks made and
    a night's fetch-shares."""
    import dataclasses
    from factors import __main__
    from factors.cache import write_atomic
    from factors.markets import MARKETS
    monkeypatch.setattr(yf, "CACHE", root)
    symbols = [f"S{i:02d}" for i in range(20)]
    for s in symbols:
        write_atomic(root / "prices" / f"{s}.parquet", _bars(pd.bdate_range("2027-06-01", periods=5), 10.0, 10.0))
    listings = pd.DataFrame({"symbol": symbols, "exchange": "NYSE", "asof": pd.Timestamp("2027-06-01"), "source": "x"})
    monkeypatch.setitem(MARKETS, "US", dataclasses.replace(MARKETS["US"], universe=lambda asof=None: listings))
    monkeypatch.setattr(yf, "_shares", lambda s, data, throttle: pd.DataFrame({"date": pd.to_datetime([]), "shares": []}))
    asked = []
    empty = {"S01", "S02", "S03", "S04", "S05"}
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: asked.append(s) or (
        None if s in never else _statement(1.0).iloc[:0] if s in empty else _statement(1.0)))
    return asked, lambda day: __main__.main(["fetch-shares", "US"], now=pd.Timestamp(day))


def test_a_june_vintage_is_asked_nightly_and_completes_at_the_bound_with_what_yahoo_answered(monkeypatch, tmp_path):
    """From the June day (June 26) each night's fetch-shares asks for the rest of that June's
    vintage, once a night: a symbol Yahoo answers with no statements is answered and never asked
    again. One it never answers holds the vintage open, until the first run from July 15: then,
    with 95% answered, the vintage completes with what answered and its record names the rest, so
    a replay reaches the same decision from the folder (GPT 6e P0.1, Gemini 6e P0-2, P1-1). Under
    95% it stays open, past the next June's rollover too, and each night's build says so."""
    asked, night = _june(monkeypatch, tmp_path, never={"S00"})
    night("2027-06-25 18:30")
    assert asked == []  # before the June day
    night("2027-06-26 18:30")
    assert len(asked) == 20 and yf.vintage(2027, "US") is None
    asked.clear()
    night("2027-06-29 18:30")
    assert asked == ["S00"]
    night("2027-07-14 18:30")
    assert yf.vintage(2027, "US") is None
    night("2027-07-15 18:30")
    assert yf.vintage(2027, "US") == 2027 and yf.completed(2027, "US") == pd.Timestamp("2027-07-15")
    assert "S00" in (tmp_path / "fundamentals" / "US" / "2027" / yf.COMPLETE).read_text()
    asked.clear()
    night("2027-07-16 18:30")
    assert asked == []
    asked, night = _june(monkeypatch, tmp_path / "short", never={"S00", "S06"})  # 18 of 20, under 95%
    for day in ("2027-06-26", "2027-07-15", "2027-12-01"):
        night(f"{day} 18:30")
    assert yf.vintage(2027, "US") is None
    asked.clear()
    night("2028-06-01 18:30")
    assert sorted(asked) == ["S00", "S06"]  # June 2027's still asked after June 2028 begins


def test_a_night_stops_asking_for_statements_once_its_time_is_spent(monkeypatch, tmp_path):
    """Yahoo stalls on every statements request. A night asks until its time is spent, keeps the
    answers it got, and leaves the rest to the next night, so the job ends in time to save the
    store and publish (Gemini 6e P1-1)."""
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    clock = [0.0]
    monkeypatch.setattr(yf.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: clock.__setitem__(0, clock[0] + 100) or _statement(1.0))
    kind, symbols = "fundamentals/US/2027", [f"S{i}" for i in range(10)]
    june = pd.Timestamp("2027-06-30")
    yf.fetch_statements(symbols, kinds=(kind,), workers=1, budget=250, now=june)
    assert len(list((tmp_path / kind).glob("*.parquet"))) == 3 and yf.vintage(2027, "US") is None
    yf.fetch_statements(symbols, kinds=(kind,), workers=1, budget=10_000, now=june)
    assert yf.vintage(2027, "US") == 2027


def test_each_market_keeps_its_own_quote_snapshots_and_a_pooled_market_reads_both(monkeypatch, tmp_path):
    """Hong Kong's and Singapore's runs each keep the day's quotes in their own folder, so neither
    market's store snapshot carries the other's (GPT final P2); HKSG, pooling both, reads both."""
    from factors.sources import quotes
    monkeypatch.setattr(quotes, "CACHE", tmp_path)
    quote = lambda s: {"symbol": s, "currency": "HKD", "sharesOutstanding": 1e9, "impliedSharesOutstanding": 3e9}
    monkeypatch.setattr(quotes.yf, "_get_json", lambda data, url, throttle: {"quoteResponse": {"result": [quote(s) for s in url.split("symbols=")[1].split(",")]}})
    quotes.quotes(["0001.HK"], market="HK")
    quotes.quotes(["D05.SI"], market="SG")
    today = f"{pd.Timestamp.now():%Y%m%d}.parquet"
    assert sorted(p.relative_to(tmp_path / "quotes").as_posix() for p in (tmp_path / "quotes").rglob("*.parquet")) == [f"HK/{today}", f"SG/{today}"]
    assert set(quotes.other_lines(["0001.HK", "D05.SI"], asof=pd.Timestamp.now())["symbol"]) == {"0001.HK", "D05.SI"}


def test_a_replay_reads_the_kept_listing_copies_and_revenue_tables_and_never_downloads(monkeypatch, tmp_path):
    """A replay of a night reads the listing copies and Taiwan's revenue tables already kept: it
    never downloads tonight's into the cache it replays from, whatever the clock (Gemini final
    P1-6). A live night still downloads them."""
    import json
    from pathlib import Path

    import requests
    from factors.cache import write_atomic
    from factors.sources import listings, twrev, twse
    monkeypatch.setattr(listings, "CACHE", tmp_path)
    monkeypatch.setattr(twrev, "DIR", tmp_path / "twrev")
    company = lambda code: {"公司代號": code, "公司簡稱": "Co", "產業別": "01", "已發行普通股數或TDR原股發行股數": "1,000", "外國企業註冊地國": "－",
                            "上市日期": "20100104"}
    otc = lambda code: {"SecuritiesCompanyCode": code, "CompanyAbbreviation": "Otc", "SecuritiesIndustryCode": "02", "IssueShares": "500",
                        "Registration": "－", "DateOfListing": "20120102"}
    write_atomic(tmp_path / "listings" / "20261130" / "twse.json", json.dumps([company("1101")]).encode())
    write_atomic(tmp_path / "listings" / "20261130" / "tpex.json", json.dumps([otc("6101")]).encode())
    write_atomic(tmp_path / "twrev" / "openapi" / "sii_20261130.json", (Path(__file__).parent / "fixtures" / "twrev" / "t187ap05_L.json").read_bytes())
    monkeypatch.setattr(listings, "_today", lambda: pd.Timestamp("2026-12-02"))
    monkeypatch.setattr(twrev, "START", pd.Timestamp("2026-10-01"))  # MOPS pages from October 2026, none kept

    def offline(*a, **k):
        raise AssertionError("a replay asked the network")

    monkeypatch.setattr(requests, "get", offline)
    monkeypatch.setattr(twrev.SESSION, "get", offline)
    kept = lambda: sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    before = kept()
    night = pd.Timestamp("2026-12-02 10:30")
    assert set(twse.load_tw(night)["asof"]) == {pd.Timestamp("2026-11-30")}
    assert set(twrev.history(night)["revenue_month"]) == {pd.Timestamp("2026-09-01"), pd.Timestamp("2026-10-01")}
    assert kept() == before


def test_symbols_that_may_rightly_answer_nothing_are_judged_by_a_canary_and_never_lose_their_volume(monkeypatch, tmp_path):
    """Symbols refetched in full (stopped trading, or cached before volume) and symbols never cached
    may rightly come back empty, so Yahoo's silence about them says nothing; a canary that traded on
    the last session, asked along with each batch, says whether Yahoo is throttling. While it
    answers nothing the batch is asked again, and a fetch it keeps throttling fails; a symbol Yahoo
    has nothing for keeps its file as it was, never with NaN volume over its bars (Gemini final P1-4)."""
    import os
    from factors.cache import write_atomic
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    live = _bars(days, np.full(len(days), 10.0), np.full(len(days), 10.0))
    now = pd.concat([live, _bars(pd.bdate_range("2026-11-30", periods=1), 10.5, 10.5)], ignore_index=True)
    halted = live.iloc[:40]
    yahoo = {"A": now, "H": live.assign(close=7.0, adj_close=7.0), "NEW": now}  # G: Yahoo has nothing

    def run(root, throttled):
        monkeypatch.setattr(yf, "CACHE", root)
        for s, bars, age in (("A", live, 0), ("H", halted, 40), ("G", live.drop(columns="volume"), 0)):
            write_atomic(root / "prices" / f"{s}.parquet", bars)
            os.utime(root / "prices" / f"{s}.parquet", (time.time() - age * 86400,) * 2)
        stamp = {s: (root / "prices" / f"{s}.parquet").stat().st_mtime for s in "AHG"}
        calls = []

        def download(symbols, start, **kw):
            calls.append(tuple(symbols))
            if throttled(len(calls)):
                return pd.DataFrame()
            bars = {s: f[f["date"] >= pd.Timestamp(start)] for s in symbols if not (f := yahoo.get(s, pd.DataFrame())).empty}
            return _yahoo(bars) if bars else pd.DataFrame()

        monkeypatch.setattr(yf.yf, "download", download)
        monkeypatch.setattr(yf.time, "sleep", lambda s: None)
        yf.fetch_prices(["A", "H", "G", "NEW"], through=pd.Timestamp("2099-12-31"), current=["A", "NEW"])
        return calls, stamp

    # Yahoo throttles the batch refetched in full once, then answers
    calls, stamp = run(tmp_path / "once", lambda n: n == 2)
    got = lambda root, s: pd.read_parquet(root / "prices" / f"{s}.parquet")
    assert len(got(tmp_path / "once", "H")) == len(days) and len(got(tmp_path / "once", "NEW")) == len(now)
    assert "volume" not in got(tmp_path / "once", "G") and (tmp_path / "once" / "prices" / "G.parquet").stat().st_mtime == stamp["G"]
    assert all("A" in c for c in calls[1:])  # the canary rides along
    # it keeps throttling after the live batch: the fetch fails, and no file is marked as asked
    with pytest.raises(RuntimeError, match="throttled"):
        run(tmp_path / "always", lambda n: n > 1)
    assert "volume" not in got(tmp_path / "always", "G")
    assert (tmp_path / "always" / "prices" / "H.parquet").stat().st_mtime < time.time() - 39 * 86400


_RATES = {  # source -> {file: text} of a download it reads, and the call a replay makes
    "kf": {"F-F_Research_Data_5_Factors_2x3_daily.csv": "kf\n,Mkt-RF,SMB,HML,RMW,CMA,RF\n20261102,0.1,0.1,0.1,0.1,0.1,0.02\n\n"},
    "boj": {"STRDCLUCON.csv": "STRDCLUCON,x,20261102,0.477\n"},
    "hkma": {"hibor_overnight.csv": "end_of_date,hibor_overnight\n2026-11-02,3.1\n"},
    "mas": {"sora.csv": "SORA Value Date,,,Publication Date,SORA\n2026,Nov,02,03 Nov 2026,1.5\n"},
    "bok": {"IRSTCI01KRM156N.csv": "observation_date,IRSTCI01KRM156N\n2026-10-01,2.5\n"},
    "cbc": {"WebF2.csv": "date,rate\n2026/11/02,1.5\n",
            "lp-696-2-1-60.html": '<td data-th="Date"><span>2026/11/02</span></td><td data-th="Rate"><span>1.5</span></td>'},
}


def _offline(monkeypatch):
    import requests

    def offline(*a, **k):
        raise AssertionError("a replay asked the network")

    for name in ("get", "post"):
        monkeypatch.setattr(requests, name, offline)
        monkeypatch.setattr(requests.Session, name, offline)


@pytest.mark.parametrize("source", sorted(_RATES))
def test_a_replay_reads_the_latest_kept_copy_of_its_rate_file_and_never_downloads(source, monkeypatch, tmp_path):
    """A rate download dated after a complete one may hold only some files (validate's, or one
    cut short): a replay reads the latest copy of the file it needs dated by its night, else the
    latest kept, and with none kept stops with a clear error. It never downloads (GPT 6e P1.4,
    Gemini 6e P2-1)."""
    import importlib
    mod = importlib.import_module(f"factors.sources.{source}")
    monkeypatch.setattr(mod, "VINTAGES", tmp_path)
    if source == "bok":
        monkeypatch.setattr(mod, "KEY", None)
    _offline(monkeypatch)
    days, night = pd.bdate_range("2026-11-02", periods=5), pd.Timestamp("2026-11-20 10:30")
    rf = mod.us_rf if source == "kf" else mod.daily_rf
    with pytest.raises(FileNotFoundError, match="never downloads"):
        rf(days, night)
    for name, text in _RATES[source].items():
        path = tmp_path / source / "20261101" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("big5" if source == "cbc" else "utf-8"))
    (tmp_path / source / "20261115").mkdir()
    (tmp_path / source / "20261115" / "ME_Breakpoints.csv").write_text("another file")
    assert rf(days, night).notna().any()


def test_a_replay_with_an_archived_listing_missing_stops_and_never_downloads(monkeypatch, tmp_path):
    """The Wayback copies a listing reads are kept in the cache like the daily ones: a replay
    whose cache lacks one stops with a clear error rather than fetch it (GPT 6e P1.4)."""
    from factors import cache
    from factors.sources import listings, sgx
    monkeypatch.setattr(cache, "CACHE", tmp_path)
    monkeypatch.setattr(listings, "CACHE", tmp_path)
    _offline(monkeypatch)
    with pytest.raises(FileNotFoundError, match="never downloads"):
        sgx.load_sg(pd.Timestamp("2026-07-06 10:30"))


def _yahoo_answers(monkeypatch, root, answer):
    """yf.download answered by answer(symbols, start) -> {symbol: bars}; the calls made, in order."""
    monkeypatch.setattr(yf, "CACHE", root)
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)
    calls = []

    def download(symbols, start, **kw):
        calls.append(tuple(symbols))
        bars = {s: f[f["date"] >= pd.Timestamp(start)] for s, f in answer(list(symbols), start).items() if s in symbols and not f.empty}
        return _yahoo(bars) if bars else pd.DataFrame()

    monkeypatch.setattr(yf.yf, "download", download)
    return calls


def test_a_cold_cache_is_judged_by_what_each_pass_cached_so_a_never_priced_symbol_fails_nothing(monkeypatch, tmp_path):
    """The price cache is lost (an Actions cache evicted) and the store is seeded. The first pass
    caches every live symbol; the old listing copies' never-priced symbols answer nothing in the
    next. The fetch is judged by the cache as it stands after each pass, not as it was at entry,
    so it succeeds, and the passes after the first ask with a canary from what is cached (GPT 6e
    P0.2, Gemini 6e P0-1). Yahoo answering nothing at all still fails."""
    days = pd.bdate_range("2026-11-16", "2026-11-27")
    live = _bars(days, 10.0, 10.0)
    yahoo = {f"LIVE{i}": live for i in range(5)}
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: yahoo[s] for s in symbols if s in yahoo})
    yf.fetch_prices([*yahoo, "DELISTED"], through=days[-1], current=list(yahoo))
    assert set(yf.load_prices([*yahoo, "DELISTED"])["symbol"]) == set(yahoo)
    assert len(calls) == 2 and "DELISTED" in calls[1] and set(calls[1]) & set(yahoo)  # asked again, with a canary
    _yahoo_answers(monkeypatch, tmp_path / "throttled", lambda symbols, start: {})
    with pytest.raises(RuntimeError, match="throttled"):
        yf.fetch_prices([*yahoo, "DELISTED"], through=days[-1], current=list(yahoo))


def test_an_answer_that_omits_a_kept_bar_never_deletes_it_and_fails_the_night(monkeypatch, tmp_path):
    """Both A and B were cached through Friday. Yahoo answers B through Friday and A through
    Thursday only: A is asked again, once, on its own after the batch (unit 7c), and still short it
    fails the night, like a symbol Yahoo left out, after caching the rest; A's Friday bar stays (GPT
    6e P0.3)."""
    days = pd.bdate_range("2026-11-23", "2026-11-27")
    rows = _bars(days, 10.0, 10.0)
    for s in ("A", "B"):
        from factors.cache import write_atomic
        write_atomic(tmp_path / "prices" / f"{s}.parquet", rows)
    now = pd.concat([rows, _bars(pd.DatetimeIndex(["2026-11-30"]), 11.0, 11.0)], ignore_index=True)
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": rows.iloc[:-1], "B": now})
    with pytest.raises(RuntimeError, match="A"):
        yf.fetch_prices(["A", "B"], through=pd.Timestamp("2026-11-30"))
    got = yf.load_prices(["A", "B"]).groupby("symbol")["date"].max()
    assert got["A"] == days[-1] and got["B"] == pd.Timestamp("2026-11-30")
    assert calls == [("A", "B"), ("A",)]


def test_a_listed_symbol_yahoo_leaves_out_of_a_batch_is_asked_again(monkeypatch, tmp_path):
    """A canary that answers says Yahoo is not throttling the batch, but a listed symbol never
    cached (an IPO) it left out may still answer on its own: it is asked again, without failing
    the night if it never does (GPT 6e P0.3)."""
    days = pd.bdate_range("2026-11-23", "2026-11-27")
    rows = _bars(days, 10.0, 10.0)
    from factors.cache import write_atomic
    write_atomic(tmp_path / "prices" / "LIVE.parquet", rows)
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"IPO": rows.tail(1)} if symbols == ["IPO"] else {"LIVE": rows})
    yf.fetch_prices(["LIVE", "IPO"], through=days[-1], current=["LIVE", "IPO"])
    assert ("IPO",) in calls and not yf._todo("prices", ["IPO"])
    _yahoo_answers(monkeypatch, tmp_path / "never", lambda symbols, start: {"LIVE": rows})
    write_atomic(tmp_path / "never" / "prices" / "LIVE.parquet", rows)
    yf.fetch_prices(["LIVE", "IPO"], through=days[-1], current=["LIVE", "IPO"])  # an IPO yet to trade fails nothing


@pytest.mark.parametrize("dropped", ["A", "Z"])
def test_a_symbol_yahoo_dropped_fails_each_session_night_its_listing_names_it_and_is_never_the_canary(dropped, monkeypatch, tmp_path):
    """Two symbols last traded on Friday May 1, 2026, before JPX's Golden Week; Yahoo drops one of
    them (a move or a purge). The holiday nights pass: neither lacks a session the market had. From
    the night the market trades again the dropped one lacks its session, one of two, beyond what a
    night may lack, so every such night fails, and the store's log never stops it, since no night
    passes; once the listing drops it, the night passes. The canary for symbols that may rightly
    answer nothing (NEW, never cached) is one Yahoo answered tonight, never the dropped one,
    alphabetically first or not (GPT 6e P2, Gemini 6e P1-2, GPT 6f P0.2, Gemini 6f P0-2, Gemini 6g P0-4)."""
    from factors.cache import write_atomic
    days = pd.bdate_range("2026-04-20", "2026-05-01")
    sessions = days.append(pd.bdate_range("2026-05-07", "2026-05-12"))
    kept = ({"A", "Z"} - {dropped}).pop()
    for s in ("A", "Z"):
        write_atomic(tmp_path / "prices" / f"{s}.parquet", _bars(days, 10.0, 10.0))
    clock = {}
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(sessions[sessions <= clock["through"]], 10.0, 10.0)
                                                                          for s in symbols if s == kept})
    log = yf.behind("JP")
    for n, listed, fails in (("2026-05-04", ["A", "Z"], False), ("2026-05-06", ["A", "Z"], False), ("2026-05-07", ["A", "Z"], False),
                             ("2026-05-08", ["A", "Z"], True), ("2026-05-11", ["A", "Z"], True), ("2026-05-12", ["A", "Z"], True),
                             ("2026-05-13", [kept], False)):
        clock["through"] = pd.Timestamp(n) - pd.Timedelta(days=1)
        fetch = lambda: yf.fetch_prices(["A", "Z", "NEW"], through=clock["through"], current=listed, night=pd.Timestamp(n), log=log)
        if fails:
            with pytest.raises(RuntimeError, match=dropped):
                fetch()
        else:
            fetch()
    assert all(kept in c for c in calls if "NEW" in c) and not any(dropped in c for c in calls if "NEW" in c)
    assert yf.load_prices([dropped])["date"].max() == days[-1]


def test_a_bar_counts_from_the_night_the_cache_first_held_it(monkeypatch, tmp_path):
    """Each cached bar records the night a fetch first added it to a symbol's file, so a replay
    reads only the bars that night's run had: one that arrives two nights late is not read by a
    replay of the night before (GPT 6e P1.1). A symbol fetched whole has all its bars first held
    that night (Gemini 6f P0-1)."""
    from factors.cache import write_atomic
    days = pd.bdate_range("2026-11-02", "2026-11-25")
    rows = _bars(days, 10.0, 10.0)
    write_atomic(tmp_path / "prices" / "A.parquet", rows[rows["date"] != "2026-11-24"])  # the 24th missing on its night
    full = _bars(pd.bdate_range("2026-11-02", "2026-11-26"), 10.0, 10.0)
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: full for s in symbols})
    yf.fetch_prices(["A", "NEW"], through=pd.Timestamp("2026-11-26"), night=pd.Timestamp("2026-11-27"))
    a = pd.read_parquet(tmp_path / "prices" / "A.parquet").set_index("date")["seen"]
    assert a["2026-11-24"] == a["2026-11-26"] == pd.Timestamp("2026-11-27") and a[:"2026-11-23"].isna().all()
    assert (pd.read_parquet(tmp_path / "prices" / "NEW.parquet")["seen"] == pd.Timestamp("2026-11-27")).all()
    before = yf.load_prices(["A"], pd.Timestamp("2026-11-26 22:30"))
    assert pd.Timestamp("2026-11-24") not in set(before["date"])
    assert pd.Timestamp("2026-11-24") in set(yf.load_prices(["A"], pd.Timestamp("2026-11-27 22:30"))["date"])


def test_a_file_yahoo_answers_with_another_history_is_kept_aside_not_lost(monkeypatch, tmp_path):
    """Yahoo serves a history under a cached ticker that no shared day ties to the cache (a later
    issuer took the ticker, or a basis it rescaled past recognition): the fetch keeps the file as
    it stood under prices/replaced/<ticker>@<night>, so no bar the cache held is lost, and a replay
    of an earlier night reads the file the cache held that night."""
    from factors.cache import write_atomic
    days = pd.bdate_range("2026-11-02", "2026-11-27")
    write_atomic(tmp_path / "prices" / "A.parquet", _bars(days, 10.0, 10.0))
    later = pd.bdate_range("2026-11-02", "2026-11-30")
    walk = 50.0 * (1 + 0.1 * (np.arange(len(later)) % 3))  # no constant ratio to the cache: another security
    other = _bars(later, walk, walk)
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": other})
    yf.fetch_prices(["A"], through=pd.Timestamp("2026-11-30"), night=pd.Timestamp("2026-12-01"))
    assert (pd.read_parquet(tmp_path / "prices" / yf.REPLACED / "A@20261201.parquet")["close"] == 10.0).all()
    assert (pd.read_parquet(tmp_path / "prices" / "A.parquet")["close"] >= 50.0).all()
    assert (yf.load_prices(["A"], pd.Timestamp("2026-11-30 22:30"))["close"] == 10.0).all()
    assert (yf.load_prices(["A"], pd.Timestamp("2026-12-01 22:30"))["close"] >= 50.0).all()


def _cache(root, frames: dict) -> None:
    from factors.cache import write_atomic
    for s, bars in frames.items():
        write_atomic(root / "prices" / f"{s}.parquet", bars)


def test_a_symbol_short_of_the_session_the_rest_answered_is_asked_again_and_fails_the_night(monkeypatch, tmp_path):
    """Five symbols traded through Thursday August 7. Yahoo answers all five through that day but
    only three through Friday's session: the two are asked again on their own, and still short of
    the session the market has, they fail the night rather than seal a day without them (GPT 6f
    P0.2: one request, and the fetch passed)."""
    days = pd.bdate_range("2025-08-01", periods=5)
    rows = _bars(days, np.arange(10.0, 15.0), np.arange(10.0, 15.0))
    _cache(tmp_path, {s: rows.iloc[:-1] for s in "ABCDE"})
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: rows if s in "ABC" else rows.iloc[:-1] for s in symbols})
    with pytest.raises(RuntimeError, match="D, E"):
        yf.fetch_prices(list("ABCDE"), days[-1], pause=0, night=pd.Timestamp("2025-08-11"))
    assert ("D", "E") in calls  # asked again on their own
    assert yf.load_prices(list("ABC"))["date"].max() == days[-1]


def test_a_symbol_yahoo_answers_short_only_of_the_session_is_asked_once_more_not_through_every_pause(monkeypatch, tmp_path):
    """A hundred symbols traded through Thursday August 7; Yahoo answers 99 through Friday and Q,
    a line it has not filled tonight, through Thursday, all it had: an answer, not a throttle, so Q
    is asked once more, never through the TRIES pauses (10, 20 and 40 seconds a batch, every
    night, before unit 7a). One of a hundred lacking passes the night."""
    days = pd.bdate_range("2025-08-01", periods=5)
    rows = _bars(days, np.arange(10.0, 15.0), np.arange(10.0, 15.0))
    syms = [f"S{i:02d}" for i in range(99)] + ["Q"]
    _cache(tmp_path, {s: rows.iloc[:-1] for s in syms})
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: rows.iloc[:-1] if s == "Q" else rows for s in symbols})
    slept = []
    monkeypatch.setattr(yf.time, "sleep", slept.append)
    yf.fetch_prices(syms, days[-1], night=pd.Timestamp("2025-08-11"))
    assert calls.count(("Q",)) == 1 and sum(slept) <= 3 * 5.0, (calls[1:], slept)  # the batch's pause and one wait


def test_a_listed_symbol_yahoo_has_never_had_is_asked_once_more_each_night_not_through_every_pause(monkeypatch, tmp_path):
    """HKEX lists 2965.HK, a counter Yahoo has never had ('no timezone found'): never cached, it is
    asked each night with a canary, which answers, so Yahoo is not throttling the batch, and it is
    asked once more on its own, never through the TRIES pauses (70 seconds every night before unit
    7a). It fails nothing, as an IPO yet to trade does."""
    days = pd.bdate_range("2026-11-23", "2026-11-27")
    _cache(tmp_path, {"LIVE": _bars(days, 10.0, 10.0)})
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"LIVE": _bars(days, 10.0, 10.0)})
    slept = []
    monkeypatch.setattr(yf.time, "sleep", slept.append)
    yf.fetch_prices(["LIVE", "2965.HK"], through=days[-1], current=["LIVE", "2965.HK"], night=pd.Timestamp("2026-11-30"))
    assert calls.count(("2965.HK",)) == 1 and sum(slept) <= 4 * 5.0, (calls, slept)  # two batches' pauses and one wait


def test_the_symbols_each_batch_left_out_are_asked_again_together_after_the_last_with_one_wait(monkeypatch, tmp_path):
    """Three hundred symbols traded through Thursday August 7, 2025, three batches. Yahoo leaves
    out L0, in the first, and L1, in the third, each time it is asked (a throttle, or lines it
    dropped). Before unit 7c each batch asked its own again through every pause, 10, 20 and 40
    seconds a batch; now the two are asked once more after the last batch, together, after one
    wait. Two of three hundred lacking the session pass the night. FACTORS_PAUSE (factors-ops's
    trial of 2 seconds on JP) changes only the pause after each batch, not that wait."""
    days = pd.bdate_range("2025-08-01", periods=5)
    rows = _bars(days, np.arange(10.0, 15.0), np.arange(10.0, 15.0))
    syms = [f"S{i:03d}" for i in range(298)]
    syms = ["L0", *syms[:249], "L1", *syms[249:]]
    _cache(tmp_path, {s: rows.iloc[:-1] for s in syms})
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: rows for s in symbols if s not in ("L0", "L1")})
    slept = []
    monkeypatch.setattr(yf.time, "sleep", slept.append)
    yf.fetch_prices(syms, days[-1], night=pd.Timestamp("2025-08-11"))
    assert len(calls) == 4 and calls[-1] == ("L0", "L1") and slept == [5.0] * 5, (calls[3:], slept)  # three batches' pauses, one wait, one more pause
    assert yf.load_prices(["L0", "S000"]).groupby("symbol")["date"].max().to_dict() == {"L0": days[-2], "S000": days[-1]}
    _cache(tmp_path / "two", {s: rows.iloc[:-1] for s in syms})
    calls = _yahoo_answers(monkeypatch, tmp_path / "two", lambda symbols, start: {s: rows for s in symbols if s not in ("L0", "L1")})
    monkeypatch.setattr(yf.time, "sleep", slept.append)
    monkeypatch.setenv("FACTORS_PAUSE", "2")
    slept.clear()
    yf.fetch_prices(syms, days[-1], night=pd.Timestamp("2025-08-11"))
    assert len(calls) == 4 and slept == [2.0, 2.0, 2.0, 5.0, 2.0], slept


def test_an_old_listing_copys_symbol_yahoo_has_never_priced_is_asked_weekly_not_nightly(monkeypatch, tmp_path):
    """The old listing copies name about 1,070 symbols Yahoo has never priced (US 696, JP 178, HK
    108, SG 81, KR 6), a pass of about 11 minutes a night on Actions (unit 7b). The nightly fetch
    asks them only on Wednesday's night (yf.WEEKLY): never cached, none is judged, so no night
    passes or fails on them. A listed symbol never cached (an IPO) is still asked every night, and
    one Yahoo prices on its Wednesday is refreshed every night after."""
    days = pd.bdate_range("2026-11-16", "2026-12-03")
    _cache(tmp_path, {"LIVE": _bars(days[days <= "2026-11-27"], 10.0, 10.0)})
    clock = {}
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days[days <= clock["through"]], 10.0, 10.0)
                                                                          for s in symbols if s in ("LIVE", "OLD")})
    listings = pd.DataFrame({"symbol": ["OLD", "LIVE", "IPO"], "exchange": "NYSE", "source": "x",
                             "asof": pd.to_datetime(["2026-11-02", "2026-11-30", "2026-11-30"])})
    fetch, asked = _night(monkeypatch, "US", listings, clock), []
    for n in ("2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"):  # Monday to Thursday
        clock.update(night=pd.Timestamp(n), through=pd.Timestamp(n) - pd.offsets.BDay(1))
        calls.clear()
        fetch()
        asked.append(("OLD" in {s for c in calls for s in c}, "IPO" in {s for c in calls for s in c}))
    assert asked == [(False, True), (False, True), (True, True), (True, True)]
    assert yf.load_prices(["OLD"])["date"].max() == pd.Timestamp("2026-12-02")
    # a cache holding no price at all (a store's first night) asks every symbol, any night
    calls = _yahoo_answers(monkeypatch, tmp_path / "cold", lambda symbols, start: {s: _bars(days[days <= clock["through"]], 10.0, 10.0)
                                                                                   for s in symbols if s in ("LIVE", "OLD")})
    clock.update(night=pd.Timestamp("2026-11-30"), through=pd.Timestamp("2026-11-27"))
    fetch()
    assert any("OLD" in c for c in calls)


def test_a_symbol_yahoo_throttles_fails_every_night_it_stays_throttled(monkeypatch, tmp_path):
    """A failed fetch keeps what it got, and the Actions cache saves it. A rerun the same night, or
    the next night while Yahoo still throttles, fails again: a symbol that traded on the market's
    last session and that Yahoo answers with nothing fails the fetch on every night, however the
    cache moved on, until Yahoo answers it (GPT 6f P0.2, Gemini 6f P0-2: the second try passed)."""
    days = pd.bdate_range("2026-11-20", periods=5)
    rows = _bars(days, 10.0, 10.0)
    syms = [f"L{i:02d}" for i in range(20)]
    more = _bars(pd.bdate_range("2026-11-20", periods=6), 10.5, 10.5)
    night, through = pd.Timestamp("2026-11-30"), pd.Timestamp("2026-11-27")
    # half the market throttled, twice the same night, then the next night
    _cache(tmp_path, {s: rows for s in syms})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: more for s in symbols if s in syms[10:]})
    for n in (night, night, night + pd.offsets.BDay(1)):
        with pytest.raises(RuntimeError, match="L00"):
            yf.fetch_prices(syms, through, pause=0, night=n)
    assert not list((tmp_path / "prices").glob("*.missed"))
    # Yahoo answers nothing at all, then two symbols of twenty
    _cache(tmp_path / "total", {s: rows for s in syms})
    _yahoo_answers(monkeypatch, tmp_path / "total", lambda symbols, start: {})
    with pytest.raises(RuntimeError):
        yf.fetch_prices(syms, through, pause=0, night=night)
    with pytest.raises(RuntimeError):
        yf.fetch_prices(syms, through + pd.offsets.BDay(1), pause=0, night=night + pd.offsets.BDay(1))
    _yahoo_answers(monkeypatch, tmp_path / "total", lambda symbols, start: {s: more for s in symbols if s in syms[:2]})
    with pytest.raises(RuntimeError, match="L19"):
        yf.fetch_prices(syms, through, pause=0, night=night)


def test_a_bar_for_a_session_still_forming_never_hides_a_kept_bar_the_answer_omits(monkeypatch, tmp_path):
    """A was cached through Friday the 27th. Yahoo's first answer omits Friday and carries Monday's
    bar, a session still forming that the fetch never keeps: A is short of the bars the cache
    holds, so it is asked again, and the second answer has Friday (Gemini 6f P2-1)."""
    days = pd.bdate_range("2026-11-23", periods=5)
    _cache(tmp_path, {"A": _bars(days, 10.0, 10.0)})
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": _bars(
        pd.DatetimeIndex([*days[:-1], pd.Timestamp("2026-11-30")]), 10.0, 10.0) if len(calls) == 1 else _bars(days, 10.0, 10.0)})
    yf.fetch_prices(["A"], through=days[-1], pause=0, night=pd.Timestamp("2026-11-30"))
    assert len(calls) == 2


def test_a_kept_bar_after_a_split_the_answer_cannot_tie_is_never_dropped(monkeypatch, tmp_path):
    """Yahoo records a 2-for-1 on A's third cached day, omits the fourth, and has no adjusted
    closes after the split, so nothing ties the cache's post-split bars to its basis. The kept
    fourth bar is never dropped: the file goes aside whole, as one an answer cannot tie does
    (GPT 6f P1.5: the bar went and no copy was kept)."""
    dates = pd.bdate_range("2025-08-04", periods=6)
    old = pd.DataFrame({"date": dates, "close": 10.0, "adj_close": 10.0, "splits": 0.0, "volume": 100.0})
    _cache(tmp_path, {"A": old})
    fresh = old.drop(index=3).copy()
    fresh.loc[2:, "adj_close"] = np.nan
    fresh.loc[2, "splits"] = 2.0
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": fresh})
    yf.fetch_prices(["A"], dates[-1], pause=0, night=pd.Timestamp("2025-08-12"))
    held = pd.concat([pd.read_parquet(tmp_path / "prices" / "A.parquet"),
                      *(pd.read_parquet(p) for p in (tmp_path / "prices").glob("*/A@*.parquet"))])
    assert dates[3] in set(held["date"])


def test_a_listed_symbol_whose_file_is_months_old_is_asked_every_night(monkeypatch, tmp_path):
    """FOO's issuer delisted in June; a monthly refetch found nothing and touched its file. In
    October another issuer lists FOO: tonight's listing names it, so tonight's fetch asks for it,
    whatever its file's age, and keeps the earlier issuer's file aside when Yahoo answers another
    history (Gemini 6f P0-3: FOO was not asked for up to 30 days)."""
    old = _bars(pd.bdate_range("2025-05-01", "2025-06-02"), 50.0, 50.0)
    live = _bars(pd.bdate_range("2025-05-01", "2025-10-07"), 10.0, 10.0)
    _cache(tmp_path, {"FOO": old, "LIVE": live})
    new = _bars(pd.bdate_range("2025-10-08", "2025-10-10"), 25.0, 25.0)
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"LIVE": _bars(pd.bdate_range("2025-09-20", "2025-10-10"), 10.5, 10.5),
                                                                          "FOO": new})
    yf.fetch_prices(["FOO", "LIVE"], through=pd.Timestamp("2025-10-10"), pause=0, current=["FOO", "LIVE"], night=pd.Timestamp("2025-10-13"))
    assert any("FOO" in c for c in calls)
    assert pd.read_parquet(tmp_path / "prices" / "FOO.parquet")["date"].max() == pd.Timestamp("2025-10-10")
    assert (pd.read_parquet(tmp_path / "prices" / yf.REPLACED / "FOO@20251013.parquet")["close"] == 50.0).all()


def test_a_lost_price_file_keeps_the_nights_its_bars_were_first_held(monkeypatch, tmp_path):
    """Each market's store keeps the night every cached bar was first held (yf.stamps), so a price
    file the Actions cache lost is refetched with its bars' nights, not as new tonight: A's bar of
    the 24th came two nights late and stays dated then, and a bar new to the refetch is tonight's
    (GPT 6f P1.4: the late bar became on time)."""
    days = pd.bdate_range("2026-11-02", "2026-11-26")
    rows = _bars(days, 10.0, 10.0).assign(seen=pd.NaT)
    rows.loc[rows["date"] == "2026-11-24", "seen"] = pd.Timestamp("2026-11-27")
    rows["seen"] = rows["seen"].astype("datetime64[ns]")
    _cache(tmp_path, {"A": rows, "B": rows})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("US", ["A", "B"])
    (tmp_path / "prices" / "A.parquet").unlink()
    more = _bars(pd.bdate_range("2026-11-02", "2026-11-27"), 10.0, 10.0)
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: more for s in symbols})
    yf.fetch_prices(["A", "B"], through=pd.Timestamp("2026-11-27"), pause=0, night=pd.Timestamp("2026-11-30"), market="US")
    a = pd.read_parquet(tmp_path / "prices" / "A.parquet").set_index("date")["seen"]
    assert a["2026-11-24"] == pd.Timestamp("2026-11-27") and a["2026-11-27"] == pd.Timestamp("2026-11-30")
    assert a[:"2026-11-23"].isna().all()
    assert yf.stamps("US").exists()


def test_a_refill_of_a_lost_cache_that_yahoo_answers_in_part_fails_the_night(monkeypatch, tmp_path):
    """The Actions cache is lost while a June vintage holds the market; the store knows each
    symbol's bars (yf.stamps). Yahoo answers ten of seventeen: the seven it left out traded on the
    last session, so the fetch fails rather than let the night seal and freeze June without them
    (GPT 6f P0.1: the refill passed and June formed on ten stocks)."""
    days = pd.bdate_range("2026-06-01", "2026-07-09")
    rows = _bars(days, 10.0, 10.0)
    syms = [f"N{i}" for i in range(1, 18)]
    _cache(tmp_path, {s: rows for s in syms})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("US", syms)
    for s in syms:
        (tmp_path / "prices" / f"{s}.parquet").unlink()
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: rows for s in symbols if s in syms[:10]})
    with pytest.raises(RuntimeError, match="N11"):
        yf.fetch_prices(syms, through=days[-1], pause=0, current=syms, night=pd.Timestamp("2026-07-10"), market="US")
    assert len(yf.load_prices(syms)["symbol"].unique()) == 10


def test_a_new_symbols_bars_are_first_held_the_night_it_is_first_fetched(monkeypatch, tmp_path):
    """A symbol first fetched tonight (an IPO, a moved ticker's new file, a symbol Yahoo first
    priced) has every bar first held tonight, history included, and so has a file Yahoo answers
    with another history: no bar of a new file counts as on time (Gemini 6f P0-1, P2-4)."""
    days = pd.bdate_range("2026-11-02", "2026-11-26")
    _cache(tmp_path, {"A": _bars(days[5:], 10.0, 10.0).assign(seen=pd.NaT)})
    walk = 50.0 * (1 + 0.1 * (np.arange(len(days)) % 3))
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": _bars(days, walk, walk), "NEW": _bars(days, 10.0, 10.0)})
    yf.fetch_prices(["A", "NEW"], through=days[-1], pause=0, night=pd.Timestamp("2026-11-27"))
    for s in ("A", "NEW"):
        assert (pd.read_parquet(tmp_path / "prices" / f"{s}.parquet")["seen"] == pd.Timestamp("2026-11-27")).all(), s
    assert (tmp_path / "prices" / yf.REPLACED / "A@20261127.parquet").exists()


def test_a_run_on_a_weekend_fetches_as_mondays_night(monkeypatch, tmp_path):
    """A run by hand on Saturday June 26, 2027 is Monday's night, as its build is: its price fetch
    dates the bars it first holds Monday, and its statements fetch opens and dates June's vintage
    as Monday's (GPT 6f P2, Gemini 6f P2-2)."""
    import dataclasses
    from factors import __main__
    from factors.markets import MARKETS
    days = pd.bdate_range("2027-06-21", "2027-06-25")
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": _bars(days, 10.0, 10.0)})
    yf.fetch_prices(["A"], through=days[-1], pause=0, night=pd.Timestamp("2027-06-26"))
    assert (pd.read_parquet(tmp_path / "prices" / "A.parquet")["seen"] == pd.Timestamp("2027-06-28")).all()
    listings = pd.DataFrame({"symbol": ["A"], "exchange": "NYSE", "asof": pd.Timestamp("2027-06-01"), "source": "x"})
    monkeypatch.setitem(MARKETS, "US", dataclasses.replace(MARKETS["US"], universe=lambda asof=None: listings))
    monkeypatch.setattr(yf, "_statements", lambda s, data, throttle: _statement(1.0))
    monkeypatch.setattr(yf, "_shares", lambda *a: None)
    __main__.main(["fetch-shares", "US"], now=pd.Timestamp("2027-06-26 12:00"))
    import json
    import pyarrow.parquet as pq
    attrs = json.loads(pq.read_schema(tmp_path / "fundamentals" / "US" / "2027" / "A.parquet").metadata[b"PANDAS_ATTRS"])
    assert attrs["fetched"] == "2027-06-28"


def test_a_vendor_error_is_never_kept_as_a_symbol_without_statements(monkeypatch, tmp_path):
    """Yahoo answers A with HTTP 401 (a bad crumb) and B with 503 on June 26. Neither is an answer:
    no file is kept for either, so the vintage stays open, and when Yahoo recovers both are asked
    and kept with their statements (GPT 6f P0.1: the 401 was kept as a symbol with none)."""
    from types import SimpleNamespace
    requests, ok = [], [False]

    def get(**kw):
        symbol = "A" if "/timeseries/A?" in kw["url"] else "B"
        requests.append(symbol)
        if ok[0]:
            return SimpleNamespace(status_code=200, json=lambda: {"timeseries": {"result": [{"meta": {"type": ["annualTotalAssets"]},
                                   "annualTotalAssets": [{"asOfDate": "2025-12-31", "currencyCode": "USD", "reportedValue": {"raw": 1e9}}]}]}})
        return SimpleNamespace(status_code=401 if symbol == "A" else 503,
                               json=lambda: {"finance": {"error": {"code": "Unauthorized", "description": "Invalid Crumb"}}})

    monkeypatch.setattr(yf, "CACHE", tmp_path)
    monkeypatch.setattr(yf, "YfData", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(yf._Throttle, "wait", lambda self: None)
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)
    kind = "fundamentals/US/2026"
    yf.fetch_statements(["A", "B"], [kind], now=pd.Timestamp("2026-06-26"), workers=1)
    assert not list((tmp_path / kind).glob("*.parquet")) and yf.vintage(2026, "US") is None
    ok[0] = True
    requests.clear()
    yf.fetch_statements(["A", "B"], [kind], now=pd.Timestamp("2026-06-30"), workers=1)
    assert sorted(requests) == ["A", "B"]
    assert "2 symbols answered, 0 with no statements" in (tmp_path / kind / yf.COMPLETE).read_text()


def test_a_june_vintage_counts_the_symbols_listed_that_june_not_those_the_price_cache_holds(monkeypatch, tmp_path):
    """The price cache was lost and Yahoo has priced only N1 again when June's statements are asked:
    the vintage still needs an answer for every symbol listed on June 30, so it cannot complete on
    N1 alone (GPT 6f P0.1: 1 of 1 answered, complete)."""
    asked, night = _june(monkeypatch, tmp_path, never=set())
    for p in (tmp_path / "prices").glob("*.parquet"):
        if p.stem != "S00":
            p.unlink()
    night("2027-06-30 18:30")
    assert len(asked) == 20
    assert "20 symbols answered" in (tmp_path / "fundamentals" / "US" / "2027" / yf.COMPLETE).read_text()


def test_every_june_vintage_left_incomplete_is_asked_until_it_completes(monkeypatch, tmp_path):
    """June 2026's vintage completed; Yahoo answered nothing at all for June 2027's, so no file was
    ever kept for it. In June 2028 both 2027's and 2028's are asked: a June never drops off because
    a later one began, however little of it was fetched (Gemini 6f P1-2, GPT 6f P0.3)."""
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    write_atomic(tmp_path / "fundamentals" / "US" / "2026" / yf.COMPLETE, b"completed 2026-06-29\n")
    assert yf.outstanding("US", pd.Timestamp("2028-06-26")) == ["fundamentals/US/2027", "fundamentals/US/2028"]
    assert yf.outstanding("US", pd.Timestamp("2028-06-01")) == ["fundamentals/US/2027"]
    write_atomic(tmp_path / "fundamentals" / "US" / "2028" / yf.COMPLETE, b"completed 2028-06-29\n")
    assert yf.outstanding("US", pd.Timestamp("2029-06-26")) == ["fundamentals/US/2027", "fundamentals/US/2029"]


def _night(monkeypatch, market: str, listings: pd.DataFrame, clock: dict):
    """python -m factors fetch-prices for `market` with `listings`, the night and settled day in
    `clock` (night, through), no pause."""
    import dataclasses
    from factors import __main__
    from factors.markets import MARKETS
    monkeypatch.setitem(MARKETS, market, dataclasses.replace(MARKETS[market], universe=lambda asof=None: listings))
    monkeypatch.setattr(yf, "settled", lambda session, now=None: clock["through"])
    fetch = yf.fetch_prices
    monkeypatch.setattr(yf, "fetch_prices", lambda *a, **k: fetch(*a, **{**k, "night": clock["night"], "pause": 0}))
    return lambda: __main__.main(["fetch-prices", market])


def test_an_fx_pair_the_build_does_not_require_never_fails_the_night(monkeypatch, tmp_path):
    """Singapore's lines, SGD=X (the pair its build waits on), JPY=X and HKD=X reach Friday
    November 8, 2019; CNY=X and MYR=X, cached for statements in yuan and ringgit, still end on
    Thursday. Only the market's own currencies (pipeline.currencies) judge the night, so the fetch
    passes and the build runs (GPT 6g P0: every cached pair was judged, and the night stopped)."""
    days = pd.bdate_range("2019-10-01", "2019-11-08")
    stocks = ["D05.SI", "O39.SI", "U11.SI"]
    tapes = {s: _bars(days, 10.0 + i, 10.0 + i) for i, s in enumerate([*stocks, "SGD=X", "JPY=X", "HKD=X"])}
    tapes |= {s: _bars(days[:-1], 7.0, 7.0) for s in ("CNY=X", "MYR=X")}
    _cache(tmp_path, {s: t[t["date"] < days[-1]] for s, t in tapes.items()})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: tapes[s] for s in symbols if s in tapes})
    listings = pd.DataFrame({"symbol": stocks, "name": stocks, "exchange": "Mainboard", "asof": pd.Timestamp("2019-11-11"), "source": "sgx",
                             "currency": "SGD"})
    _night(monkeypatch, "SG", listings, {"night": pd.Timestamp("2019-11-11"), "through": days[-1]})()
    assert all(yf.load_prices([s])["date"].max() == days[-1] for s in [*stocks, "SGD=X"])


def test_symbols_a_failed_night_left_behind_still_fail_the_nights_after(monkeypatch, tmp_path):
    """Twenty symbols traded through Wednesday August 6, 2025. On Friday's night Yahoo answers
    twelve through Thursday and eight still through Wednesday: the night fails, and the Actions
    cache keeps what it got. On Monday's night the twelve reach Friday and the eight still end on
    Wednesday. They lack the market's session as they did on Friday, so the night fails again, and
    so does every night they stay so, rather than seal Thursday without 40% of the market (Gemini
    6g P0-3: Monday's fetch passed, the eight no longer counted as having had the session before).
    With the store's log, which keeps the session of the last night that passed, a night never
    passes while they stay behind; without it (the store's first night) the eight still count for
    two sessions."""
    syms = [f"S{i:02d}" for i in range(20)]
    stuck = set(syms[12:])
    clock = {}

    def answer(symbols, start):
        return {s: _bars(pd.bdate_range("2025-08-01", "2025-08-06" if s in stuck else clock["through"]), 10.0, 10.0) for s in symbols}

    for root, log in ((tmp_path / "first", None), (tmp_path / "logged", True)):
        _cache(root, {s: _bars(pd.bdate_range("2025-08-01", "2025-08-05"), 10.0, 10.0) for s in syms})
        _yahoo_answers(monkeypatch, root, answer)
        kw = {"pause": 0, "current": syms, "market": "US"} | ({"log": yf.behind("US")} if log else {})
        nights = ["2025-08-07", "2025-08-08", "2025-08-11"] + (["2025-08-12", "2025-08-13", "2025-08-14"] if log else [])
        for n in nights:
            clock["through"] = pd.Timestamp(n) - pd.offsets.BDay(1)
            if n == "2025-08-07":  # Wednesday's session, all twenty answered: the night passes
                yf.fetch_prices(syms, clock["through"], night=pd.Timestamp(n), **kw)
                continue
            with pytest.raises(RuntimeError, match="S12"):
                yf.fetch_prices(syms, clock["through"], night=pd.Timestamp(n), **kw)
        assert {s: yf.load_prices([s])["date"].max() for s in stuck} == {s: pd.Timestamp("2025-08-06") for s in stuck}


def test_a_symbol_the_listing_still_names_after_yahoo_stopped_serving_it_never_fails_the_night(monkeypatch, tmp_path):
    """JPX publishes its list monthly: on December 2 and 3, 2026 it still names 7523.T, which last
    traded on November 12 and which Yahoo no longer answers. The store's log (seeded with the store,
    then each night's) has the session of November 30, which 7523.T lacked before it began, so it is
    never judged and fails neither night (Gemini 6g P0-4: one such symbol failed every JP night until
    JPX's next list, up to 35 days; SGX keeps suspended lines for months)."""
    import json
    from factors.cache import write_atomic
    active = [f"{1000 + i}.T" for i in range(50)]
    _cache(tmp_path, {s: _bars(pd.bdate_range("2026-10-01", "2026-11-30"), 1000.0, 1000.0) for s in active})
    _cache(tmp_path, {"7523.T": _bars(pd.bdate_range("2026-10-01", "2026-11-12"), 500.0, 500.0)})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(pd.bdate_range("2026-10-01", "2026-12-02"), 1010.0, 1010.0)
                                                                  for s in symbols if s != "7523.T"})
    write_atomic(yf.behind("JP"), json.dumps({"session": {"": "2026-11-30"}, "behind": {}}).encode())
    for night in ("2026-12-02", "2026-12-03"):
        through = pd.Timestamp(night) - pd.offsets.BDay(1)
        yf.fetch_prices([*active, "7523.T"], through=through, pause=0, current=[*active, "7523.T"], night=pd.Timestamp(night),
                        market="JP", log=yf.behind("JP"))


def test_a_listed_symbol_lacking_the_market_session_three_runs_running_is_stopped_and_asked_weekly(monkeypatch, tmp_path):
    """S007 of 150 listed symbols stops trading after Friday November 27, 2026, and Yahoo answers
    it nothing more; the rest trade on. One symbol in 150 is within the 1% a night may lack (a
    halt), so the nights pass. Once it has lacked the market's session on three runs that passed it
    is stopped: the store's log names it, no night retries it, and it is asked once a week, until it
    trades again and leaves the log."""
    import json
    syms = [f"S{i:03d}" for i in range(150)]
    _cache(tmp_path, {s: _bars(pd.bdate_range("2026-11-02", "2026-11-27"), 10.0, 10.0) for s in syms})
    clock = {}
    calls = _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {
        s: _bars(pd.bdate_range("2026-11-02", clock["through"]), 10.0, 10.0) for s in symbols
        if s != "S007" or clock["night"] >= pd.Timestamp("2026-12-10")})
    log = yf.behind("US")
    asked = {}
    for night in pd.bdate_range("2026-11-30", "2026-12-10"):
        clock |= {"night": night, "through": night - pd.offsets.BDay(1)}
        calls.clear()
        yf.fetch_prices(syms, clock["through"], pause=0, current=syms, night=night, market="US", log=log)
        asked[night] = sum("S007" in c for c in calls)
        if night == pd.Timestamp("2026-12-09"):
            assert json.loads(log.read_text())["behind"]["S007"]["runs"] >= 3
    assert all(asked[pd.Timestamp(n)] > 1 for n in ("2026-12-01", "2026-12-02"))  # behind, retried on its own
    assert all(asked[n] == 0 for n in pd.bdate_range("2026-12-04", "2026-12-09"))  # stopped: not asked
    assert asked[pd.Timestamp("2026-12-10")] == 1  # a week after it stopped: asked once, not retried
    assert "S007" not in json.loads(log.read_text())["behind"]  # it trades again
    assert yf.load_prices(["S007"])["date"].max() == pd.Timestamp("2026-12-09")


def test_a_cold_cache_fetches_every_fx_pair_the_statements_need_with_the_nights_the_store_knows(monkeypatch, tmp_path):
    """Hong Kong's store knows 0700.HK, HKD=X and CNY=X (statements in yuan) as the research cache
    held them, every bar on time. The Actions cache is lost. The first night's fetch-prices refetches
    CNY=X with the nights the store knows, as it does the market's own pair; the build never fetches
    or stamps a pair (a pair missing fails it); the next night's stamps still hold those bars on time,
    and a replay of an earlier night reads CNY=X (Gemini 6g P0-2: the build fetched CNY=X without the
    store's stamps, dating every bar that night, the next fetch wrote that into the store, and a
    replay crashed)."""
    from factors.cache import write_atomic
    days = pd.bdate_range("2019-06-03", "2026-12-02")
    level = {"0700.HK": 400.0, "HKD=X": 7.8, "CNY=X": 7.2}
    _cache(tmp_path, {s: _bars(days[:-2], v, v) for s, v in level.items()})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("HK", list(level))
    write_atomic(tmp_path / "fundamentals" / "HK" / "2026" / "0700.HK.parquet",
                 pd.DataFrame({"item": ["TotalAssets"], "fye": [pd.Timestamp("2025-12-31")], "currency": ["CNY"], "value": [1e9]}))
    write_atomic(tmp_path / "fundamentals" / "HK" / "2026" / yf.COMPLETE, b"completed 2026-07-01 12:00\n")
    for p in (tmp_path / "prices").glob("*.parquet"):
        p.unlink()
    clock = {"night": days[-1], "through": days[-2]}
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days[days <= clock["through"]], level[s], level[s])
                                                                  for s in symbols if s in level})
    listings = pd.DataFrame({"symbol": ["0700.HK"], "name": ["Tencent"], "exchange": ["Main Board"], "currency": ["HKD"],
                             "asof": pd.Timestamp("2026-12-01"), "source": "hkex"})
    night = _night(monkeypatch, "HK", listings, clock)
    night()
    cny = pd.read_parquet(tmp_path / "prices" / "CNY=X.parquet").set_index("date")["seen"]
    assert cny[: days[-3]].isna().all() and cny[days[-2]] == days[-1]
    monkeypatch.setattr(yf.yf, "download", lambda symbols, start, **kw: pytest.fail(f"the build fetched {symbols}"))
    assert yf.usd_per_unit("CNY", pd.DatetimeIndex(["2025-12-31"])).iloc[0] == pytest.approx(1 / 7.2)
    with pytest.raises(RuntimeError, match="fetch-prices"):
        yf.usd_per_unit("EUR", pd.DatetimeIndex(["2025-12-31"]))
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days[days <= clock["through"]], level[s], level[s])
                                                                  for s in symbols if s in level})
    clock |= {"night": days[-1] + pd.offsets.BDay(1), "through": days[-1]}
    night()
    stamps = pd.read_parquet(yf.stamps("HK")).query("symbol == 'CNY=X'").set_index("date")["seen"]
    assert stamps[: days[-3]].isna().all()
    assert yf.usd_per_unit("CNY", pd.DatetimeIndex(["2025-12-31"]), asof=pd.Timestamp("2026-07-02 10:30")).iloc[0] == pytest.approx(1 / 7.2)


def test_a_file_set_aside_is_never_overwritten_by_a_second_try_the_same_night(monkeypatch, tmp_path):
    """On August 12, 2025 Yahoo records a 2-for-1 on A's third day, omits the fourth and has no
    adjusted closes after the split: A's file goes aside, and the night fails on B. The rerun that
    night gets yet another history for A, which goes aside too. The first file set aside, the one
    the cache held before that night, is never overwritten, so a replay of August 11 still reads it,
    the omitted bar included (Gemini 6g P1-2: the rerun wrote over it)."""
    dates = pd.bdate_range("2025-08-04", periods=6)
    old = _bars(dates, 50.0, 50.0)
    _cache(tmp_path, {"A": old, "B": _bars(dates[:-1], 20.0, 20.0)})
    first = old.drop(index=3).assign(close=25.0)
    first.loc[2:, "adj_close"] = np.nan
    first.loc[2, "splits"] = 2.0
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": first})
    with pytest.raises(RuntimeError, match="B"):
        yf.fetch_prices(["A", "B"], dates[-1], pause=0, current=["A", "B"], night=pd.Timestamp("2025-08-12"))
    second = _bars(dates.delete(3), [10.0, 12.0, 8.0, 15.0, 9.0], [10.0, 12.0, 8.0, 15.0, 9.0])
    second.loc[2, "splits"] = 2.0
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"A": second, "B": _bars(dates, 20.0, 20.0)})
    yf.fetch_prices(["A", "B"], dates[-1], pause=0, current=["A", "B"], night=pd.Timestamp("2025-08-12"))
    replay = yf.load_prices(["A"], pd.Timestamp("2025-08-11 22:30"))
    assert dates[3] in set(replay["date"]) and (replay["close"] == 50.0).all()
    assert len(list((tmp_path / "prices").glob("*/A@20250812*.parquet"))) == 2


def test_a_june_vintage_cannot_complete_before_its_june_30_listing_exists(monkeypatch, tmp_path):
    """On June 28, 2027 Yahoo answers every symbol listed then. The June 30 copy adds NEW: the vintage
    counts the symbols listed on June 30, so it cannot complete before that copy exists, and June 30's
    night asks NEW and completes it (GPT 6g P1.1: June 28 completed it on what was listed then, and
    NEW was never asked)."""
    asked, night = _june(monkeypatch, tmp_path, never=set())
    import dataclasses
    from factors.markets import MARKETS
    base = MARKETS["US"].universe()
    june30 = pd.concat([base, base.iloc[[0]].assign(symbol="NEW")]).assign(asof=pd.Timestamp("2027-06-30"))
    lists = pd.concat([base, june30], ignore_index=True)
    today = {}
    monkeypatch.setitem(MARKETS, "US", dataclasses.replace(MARKETS["US"], universe=lambda asof=None: lists[lists["asof"] <= today["day"]]))
    for day in ("2027-06-28", "2027-06-29"):
        today["day"] = pd.Timestamp(day)
        night(f"{day} 18:30")
        assert yf.vintage(2027, "US") is None, day
    today["day"] = pd.Timestamp("2027-06-30")
    night("2027-06-30 18:30")
    assert "NEW" in asked and yf.vintage(2027, "US") == 2027
    assert "21 symbols answered" in (tmp_path / "fundamentals" / "US" / "2027" / yf.COMPLETE).read_text()


def test_symbols_yahoo_answers_stale_while_the_rest_get_nothing_still_fail_the_night(monkeypatch, tmp_path):
    """Twenty symbols traded through Wednesday August 6, 2025, the session of the night the store's
    log last passed. On Friday's and Monday's nights twelve reach the session and eight stay on
    Wednesday: both fail, and the price cache keeps the twelve's new bars. On Tuesday's night Yahoo
    answers the twelve nothing and the eight their Wednesday histories. Most of the cache holds Friday,
    so Friday is the session at least, and the eight lack it: the night fails (GPT 6h P0-1: the session
    was the newest date most of tonight's answers reached, Wednesday, so the night passed and the build
    sealed Thursday with 12 of 20 returns)."""
    import json
    syms = [f"S{i:02d}" for i in range(20)]
    stuck = set(syms[12:])
    clock = {}
    _cache(tmp_path, {s: _bars(pd.bdate_range("2025-08-01", "2025-08-05"), 10.0, 10.0) for s in syms})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {
        s: _bars(pd.bdate_range("2025-08-01", "2025-08-06" if s in stuck else clock["through"]), 10.0, 10.0) for s in symbols if s in clock["answer"]})
    log = yf.behind("US")

    def night(n, answer=syms):
        clock.update(through=pd.Timestamp(n) - pd.offsets.BDay(1), answer=set(answer))
        yf.fetch_prices(syms, clock["through"], pause=0, current=syms, night=pd.Timestamp(n), market="US", log=log)

    night("2025-08-07")  # Wednesday's session, all twenty: passes
    passed = log.read_text()
    for n in ("2025-08-08", "2025-08-11"):
        with pytest.raises(RuntimeError, match="8 of the 20"):
            night(n)
    with pytest.raises(RuntimeError, match="8 of the 20"):
        night("2025-08-12", answer=stuck)
    assert log.read_text() == passed
    assert json.dumps(json.loads(passed)).count("2025-08-06")


def test_without_a_log_no_symbol_a_failing_night_left_behind_ever_ages_out(monkeypatch, tmp_path):
    """A store's first nights, with no log yet: twelve of twenty symbols reach each session from
    Thursday August 7, 2025 and eight stay on Wednesday. Every night fails, however many: no symbol
    ages out of the judging on nights that failed, and no log is written until one passes (GPT 6h P0-1,
    Gemini 6h P0-3: the third failing night passed, the eight no longer judged)."""
    syms = [f"S{i:02d}" for i in range(20)]
    stuck = set(syms[12:])
    clock = {}
    _cache(tmp_path, {s: _bars(pd.bdate_range("2025-08-01", "2025-08-06"), 10.0, 10.0) for s in syms})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {
        s: _bars(pd.bdate_range("2025-08-01", "2025-08-06" if s in stuck else clock["through"]), 10.5, 10.5) for s in symbols})
    log = yf.behind("US")
    for n in ("2025-08-08", "2025-08-11", "2025-08-12", "2025-08-13", "2025-08-14"):
        clock["through"] = pd.Timestamp(n) - pd.offsets.BDay(1)
        with pytest.raises(RuntimeError, match="8 of the 20"):
            yf.fetch_prices(syms, clock["through"], pause=0, current=syms, night=pd.Timestamp(n), market="US", log=log)
        assert not log.exists()
    assert yf.load_prices(sorted(stuck))["date"].max() == pd.Timestamp("2025-08-06")


def test_an_fx_pair_a_build_needs_is_judged_on_its_own_answer_never_the_optional_pairs(monkeypatch, tmp_path):
    """Singapore's build needs SGD=X; CNY=X and JPY=X are cached for statements. Whatever the
    optional pairs answer (their Thursday histories or Friday's), the night's verdict on SGD=X is the
    same: Yahoo answering it nothing fails the night, and its Thursday history passes it, since only
    the pairs a build needs count toward the session, and a build waits for the FX bar after each day
    it seals (GPT 6h P0-1: two stale optional answers passed an empty SGD=X, two advanced ones failed
    the same SGD=X history)."""
    day, night = pd.to_datetime(["2025-08-08", "2025-08-11"])
    sessions = pd.bdate_range("2025-07-24", day)
    for k, optional in enumerate((sessions[:-1], sessions)):
        for sgd, fails in ((None, True), (sessions[:-1], False)):
            root = tmp_path / f"{k}{fails}"
            _cache(root, {s: _bars(sessions[:-1], 7.0, 7.0) for s in ("SGD=X", "CNY=X", "JPY=X")})
            reply = {s: _bars(optional, 7.0, 7.0) for s in ("CNY=X", "JPY=X")} | ({} if sgd is None else {"SGD=X": _bars(sgd, 7.0, 7.0)})
            _yahoo_answers(monkeypatch, root, lambda symbols, start, reply=reply: {s: reply[s] for s in symbols if s in reply})
            fetch = lambda: yf.fetch_prices(["CNY=X", "JPY=X", "SGD=X"], day, current=["SGD=X"], pause=0, night=night, market="SG")
            if fails:
                with pytest.raises(RuntimeError, match="nothing"):
                    fetch()
            else:
                fetch()


def test_a_board_yahoo_answers_stale_fails_the_night_whatever_its_share_of_the_market(monkeypatch, tmp_path):
    """Nine NYSE and sixteen NASDAQ lines traded through Wednesday August 6, 2025, and the night of
    August 7 passed. On Friday's and Monday's nights NYSE reaches each session and Yahoo answers all
    of NASDAQ, most of the market, its Wednesday histories. A board's session is the market's: NYSE
    holds Thursday, so NASDAQ lacks it, and both nights fail (Gemini 6h P0-2: the session was the
    newest date most answers reached, Wednesday, both nights passed and the build sealed and published
    Thursday with no NASDAQ line)."""
    nyse, nasdaq = [f"N{i:02d}" for i in range(9)], [f"Q{i:02d}" for i in range(16)]
    listings = pd.DataFrame({"symbol": nyse + nasdaq, "name": nyse + nasdaq, "exchange": ["NYSE"] * 9 + ["NASDAQ"] * 16,
                             "asof": pd.Timestamp("2025-08-01"), "source": "nasdaqlisted"})
    clock = {}
    _cache(tmp_path, {s: _bars(pd.bdate_range("2025-07-01", "2025-08-05"), 10.0, 10.0) for s in nyse + nasdaq})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {
        s: _bars(pd.bdate_range("2025-07-01", clock["through"] if s in nyse or clock["night"] < pd.Timestamp("2025-08-08") else "2025-08-06"), 10.0, 10.0)
        for s in symbols})
    fetch = _night(monkeypatch, "US", listings, clock)
    clock.update(night=pd.Timestamp("2025-08-07"), through=pd.Timestamp("2025-08-06"))
    fetch()
    for n in ("2025-08-08", "2025-08-11"):
        clock.update(night=pd.Timestamp(n), through=pd.Timestamp(n) - pd.offsets.BDay(1))
        with pytest.raises(RuntimeError, match="16 of the 16"):
            fetch()


def test_the_fx_pair_a_market_needs_fails_every_night_yahoo_answers_it_nothing(monkeypatch, tmp_path):
    """Japan's build needs JPY=X; fourteen other pairs are cached. Yahoo answers every pair but
    JPY=X each night from August 8, 2025. The FX fetch keeps the market's log as the lines' does,
    and every such night fails, never aging JPY=X out on the third (Gemini 6h P0-3: the FX fetch had
    no log, so the third night passed with JPY=X still on August 6)."""
    import json
    from factors import __main__
    pairs = ["JPY=X", "AUD=X", "CAD=X", "CNY=X", "EUR=X", "GBP=X", "HKD=X", "IDR=X", "KRW=X", "MOP=X", "MYR=X", "PHP=X", "SGD=X", "THB=X", "TWD=X"]
    clock = {}
    _cache(tmp_path, {s: _bars(pd.bdate_range("2025-07-01", "2025-08-06"), 150.0, 150.0) for s in pairs})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {
        s: _bars(pd.bdate_range("2025-07-01", clock["through"]), 150.0, 150.0) for s in symbols if s != "JPY=X" or clock["night"] < pd.Timestamp("2025-08-08")})
    listings = pd.DataFrame({"symbol": ["7203.T"], "name": ["Toyota"], "exchange": ["Prime"], "currency": ["JPY"], "asof": pd.Timestamp("2025-08-01"),
                             "source": "data_j"})
    _night(monkeypatch, "JP", listings, clock)
    fetch = lambda: __main__.main(["fetch-prices", "JP"])
    clock.update(night=pd.Timestamp("2025-08-07"), through=pd.Timestamp("2025-08-06"))
    fetch()
    assert yf.behind("JP").exists()
    for n in ("2025-08-08", "2025-08-11", "2025-08-12", "2025-08-13"):
        clock.update(night=pd.Timestamp(n), through=pd.Timestamp(n) - pd.offsets.BDay(1))
        with pytest.raises(RuntimeError, match="JPY=X"):
            fetch()
    assert "2025-08-06" in json.dumps(json.loads(yf.behind("JP").read_text()))


def test_a_holiday_night_counts_no_run_toward_stopping_a_symbol(monkeypatch, tmp_path):
    """S000 of 101 symbols misses Tuesday December 30, 2025, the last session before New Year. The
    nights of December 31, January 1 and January 2 bring no new session: they pass, and a night with
    no new session counts no run, so S000 is one run behind, not stopped, when the market trades again
    (Gemini 6h P2: each holiday night counted, and S000 was stopped before the market reopened)."""
    import json
    days = pd.bdate_range("2025-12-22", "2026-01-05")
    syms = [f"S{i:03d}" for i in range(101)]
    _cache(tmp_path, {s: _bars(days[days <= "2025-12-29"], 10.0, 10.0) for s in syms})
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days[days <= ("2025-12-29" if s == "S000" else "2025-12-30")], 10.0, 10.0)
                                                                  for s in symbols})
    for night in ("2025-12-31", "2026-01-01", "2026-01-02"):
        yf.fetch_prices(syms, pd.Timestamp(night) - pd.offsets.BDay(1), pause=0, current=syms, night=pd.Timestamp(night), market="US", log=yf.behind("US"))
    assert json.loads(yf.behind("US").read_text())["behind"]["S000"]["runs"] == 1


def test_a_stopped_symbol_whose_file_the_cache_lost_is_refetched_that_night(monkeypatch, tmp_path):
    """S000 stopped trading in November 2026: the store's log has it stopped and asked the night
    before. The Actions cache is lost. S000's bars are the store's (its stamps), so the night refetches
    its file in full with them, stopped or not, as it does every file the cache lost (Gemini 6h P2:
    a stopped symbol asked within the week was skipped, its file missing for up to a week)."""
    import json
    from factors.cache import write_atomic
    days = pd.bdate_range("2026-10-01", "2026-12-04")
    syms = [f"S{i:03d}" for i in range(20)]
    _cache(tmp_path, {s: _bars(days[days <= ("2026-11-20" if s == "S000" else "2026-12-03")], 10.0, 10.0) for s in syms})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("US", syms)
    write_atomic(yf.behind("US"), json.dumps({"session": "2026-12-03", "behind": {"S000": {"runs": 3, "last": "2026-11-20", "asked": "2026-12-03"}}}).encode())
    for p in (tmp_path / "prices").glob("*.parquet"):
        p.unlink()
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: _bars(days[days <= ("2026-11-20" if s == "S000" else "2026-12-04")], 10.0, 10.0)
                                                                  for s in symbols})
    yf.fetch_prices(syms, days[-1], pause=0, current=syms, night=pd.Timestamp("2026-12-07"), market="US", log=yf.behind("US"))
    assert (tmp_path / "prices" / "S000.parquet").exists()


def test_a_retry_after_a_failed_night_never_gives_a_successor_its_predecessors_stamps(monkeypatch, tmp_path):
    """A's and B's bars were held on time. On August 12, 2025 Yahoo answers A another history: A's
    file goes aside and its new bars are first held that night; then the night fails on B, so the
    store keeps its stamps as they were while the price cache keeps the new file. The retry stamps
    A's bars with the nights the cache first held its file's (whether a file went aside lives on disk,
    prices/replaced), and once the cache loses A's file, its refill keeps them (GPT 6h P1-3: the retry
    stamped the successor's bars on time, the predecessor's nights)."""
    dates = pd.bdate_range("2025-08-04", "2025-08-12")
    first, second = pd.to_datetime(["2025-08-12", "2025-08-13"])
    old_dates = dates[:5]
    old = _bars(old_dates, 50.0, 50.0).assign(seen=pd.NaT)
    new = _bars(dates[:6], [10.0, 13.0, 9.0, 15.0, 7.0, 12.0], [10.0, 13.0, 9.0, 15.0, 7.0, 12.0])
    _cache(tmp_path, {"A": old, "B": old})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("US", ["A", "B"])
    prior = yf.stamps("US").read_bytes()
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: new for s in symbols if s == "A"})
    with pytest.raises(RuntimeError, match="1 of the 2"):
        yf.fetch_prices(["A", "B"], dates[5], current=["A", "B"], pause=0, night=first, market="US")
    assert (tmp_path / "prices" / "replaced" / "A@20250812.parquet").is_file()
    from factors.cache import write_atomic
    write_atomic(yf.stamps("US"), prior)  # the store as the last night that passed saved it
    tapes = {"A": pd.concat([new, _bars(dates[6:], 11.0, 11.0)]), "B": _bars(dates, 50.0, 50.0)}
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {s: tapes[s] for s in symbols})
    yf.fetch_prices(["A", "B"], dates[-1], current=["A", "B"], pause=0, night=second, market="US")
    stored = pd.read_parquet(yf.stamps("US")).query("symbol == 'A'").set_index("date")["seen"]
    assert (stored.loc[old_dates] == first).all()
    (tmp_path / "prices" / "A.parquet").unlink()
    yf.fetch_prices(["A", "B"], dates[-1], current=["A", "B"], pause=0, night=second + pd.offsets.BDay(1), market="US")
    assert (yf.load_prices(["A"]).set_index("date")["seen"].loc[old_dates] == first).all()


def test_a_failed_night_that_set_a_file_aside_never_leaves_the_successor_the_predecessors_stamps(monkeypatch, tmp_path):
    """FOO's and B's bars were held on time. On October 15, 2025 Yahoo serves another company's
    history under FOO, from October 8, and answers B nothing: the night fails, the price cache keeps
    FOO's new file and its set-aside, and the store keeps the stamps it had. The next night FOO's file
    is already the new one; its stamps still drop the predecessor's bars and take the new file's nights,
    so a refill after the cache is lost dates October 8 on October 15, never on time (Gemini 6h P1-3;
    its probe's new history, a flat 25 against a flat 100, tied to the old file at a quarter and went
    aside nowhere, so its NaT was right: this one cannot be tied)."""
    d_old = pd.bdate_range("2025-07-01", "2025-10-10")
    _cache(tmp_path, {"FOO": _bars(d_old, 100.0, 100.0).assign(seen=pd.NaT), "B": _bars(d_old, 50.0, 50.0).assign(seen=pd.NaT)})
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    yf.stamp("US", ["FOO", "B"])
    prior = yf.stamps("US").read_bytes()
    newco = lambda through: (d := pd.bdate_range("2025-10-08", through), _bars(d, 25.0 + 3 * (np.arange(len(d)) % 3), 25.0 + 3 * (np.arange(len(d)) % 3)))[1]
    _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start: {"FOO": newco("2025-10-14")})
    with pytest.raises(RuntimeError):
        yf.fetch_prices(["FOO", "B"], pd.Timestamp("2025-10-14"), pause=0, current=["FOO", "B"], night=pd.Timestamp("2025-10-15"), market="US")
    assert (tmp_path / "prices" / "replaced" / "FOO@20251015.parquet").is_file()
    from factors.cache import write_atomic
    write_atomic(yf.stamps("US"), prior)
    for n, through in (("2025-10-16", "2025-10-15"), ("2025-10-17", "2025-10-16")):
        if n == "2025-10-17":
            (tmp_path / "prices" / "FOO.parquet").unlink()
        tapes = {"FOO": newco(through), "B": _bars(pd.bdate_range("2025-07-01", through), 50.0, 50.0)}
        _yahoo_answers(monkeypatch, tmp_path, lambda symbols, start, tapes=tapes: {s: tapes[s] for s in symbols})
        yf.fetch_prices(["FOO", "B"], pd.Timestamp(through), pause=0, current=["FOO", "B"], night=pd.Timestamp(n), market="US")
        foo = pd.read_parquet(yf.stamps("US")).query("symbol == 'FOO'").set_index("date")["seen"]
        assert foo.index.min() == pd.Timestamp("2025-10-08") and foo[pd.Timestamp("2025-10-08")] == pd.Timestamp("2025-10-15"), n
    assert pd.read_parquet(tmp_path / "prices" / "FOO.parquet").set_index("date")["seen"][pd.Timestamp("2025-10-08")] == pd.Timestamp("2025-10-15")


def test_a_run_by_hand_on_a_weekend_never_completes_june_before_its_june_30_listing(monkeypatch, tmp_path):
    """A run by hand on Saturday June 28, 2025 is Monday June 30's night, but the June 30 listing
    copy does not exist yet: Yahoo answers every symbol listed Saturday and the vintage stays open.
    The night of June 30 has the copy, which adds NEW: it asks NEW and completes the vintage (GPT 6h,
    open since 6g: Saturday completed June on Saturday's list, and NEW was never asked)."""
    import dataclasses
    from factors import __main__
    from factors.cache import write_atomic
    from factors.markets import MARKETS
    root = tmp_path
    monkeypatch.setattr(yf, "CACHE", root)
    symbols = [f"S{i:02d}" for i in range(17)]
    for s in symbols:
        write_atomic(root / "prices" / f"{s}.parquet", _bars(pd.bdate_range("2025-06-02", periods=5), 10.0, 10.0))
    saturday = pd.DataFrame({"symbol": symbols, "exchange": "NYSE", "asof": pd.Timestamp("2025-06-28"), "source": "x"})
    june30 = pd.concat([saturday, saturday.iloc[[0]].assign(symbol="NEW")]).assign(asof=pd.Timestamp("2025-06-30"))
    lists = pd.concat([saturday, june30], ignore_index=True)
    wall = {}
    monkeypatch.setitem(MARKETS, "US", dataclasses.replace(MARKETS["US"], universe=lambda asof=None: lists[lists["asof"] <= wall["t"].normalize()]))
    asked = []
    monkeypatch.setattr(yf, "_statements", lambda s, *a: asked.append(s) or _statement(1.0))
    monkeypatch.setattr(yf, "_shares", lambda *a: None)
    wall["t"] = pd.Timestamp("2025-06-28 18:30")
    __main__.main(["fetch-shares", "US"], now=wall["t"])
    assert not (root / "fundamentals" / "US" / "2025" / yf.COMPLETE).exists()
    wall["t"] = pd.Timestamp("2025-06-30 18:30")
    __main__.main(["fetch-shares", "US"], now=wall["t"])
    assert "NEW" in asked and "18 symbols answered" in (root / "fundamentals" / "US" / "2025" / yf.COMPLETE).read_text()
