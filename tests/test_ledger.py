"""The point-in-time contract, end to end on small synthetic US and Taiwan-like markets:
- a build as of day c, from the cache as it stood on c, gives the same ledger rows, formations
  and published rows for every day it seals as the full build holds (the cutoff replay);
- nights run one after another never change a sealed row, a frozen formation or a published
  line; later values go to restatements and corrections.csv; a rerun of a night changes nothing."""

import dataclasses

import numpy as np
import pandas as pd
import pytest

from factors import ledger, output, pipeline
from factors.cache import write_atomic
from factors.markets import MARKETS
from factors.sources import kf, quotes, yf

DAYS = pd.bdate_range("2019-06-03", "2026-01-30")
ITEMS = ["TotalAssets", "CommonStockEquity", "TotalRevenue", "CostOfRevenue", "NormalizedEBITDA", "InterestExpense"]


def _bars(real, splits=None):
    """Yahoo's bars today for a real close path: every bar before a split divided by its ratio."""
    splits = np.zeros(len(DAYS)) if splits is None else splits
    after = np.exp(np.cumsum(np.log(np.where(splits > 0, splits, 1.0))[::-1])[::-1] - np.log(np.where(splits > 0, splits, 1.0)))
    close = real / after
    return pd.DataFrame({"date": DAYS, "close": close, "adj_close": close, "splits": splits}).dropna(subset=["close"])


def _shares(*reports):
    """The reports given, plus the first one's count posted again each January (a count stands
    two years at most)."""
    yearly = [(f"{y}-01-15", reports[0][1]) for y in range(2020, 2026) if pd.Timestamp(f"{y}-01-15") < pd.Timestamp(reports[-1][0]) or len(reports) == 1]
    reports = sorted([*reports, *yearly])
    return pd.DataFrame({"date": pd.to_datetime([d for d, _ in reports]), "shares": [float(n) for _, n in reports]})


def _statements(rng, size):
    rows = []
    for year in (2022, 2023, 2024, 2025):
        ta = size * rng.uniform(0.8, 1.6) * (1 + 0.05 * (year - 2022))
        be = ta * rng.uniform(0.2, 0.7)
        rev = ta * rng.uniform(0.3, 1.0)
        rows += [(item, pd.Timestamp(year, 12, 31), "USD", v) for item, v in zip(
            ITEMS, [ta, be, rev, rev * rng.uniform(0.4, 0.8), rev * rng.uniform(0.05, 0.3), ta * 0.01])]
    return pd.DataFrame(rows, columns=["item", "fye", "currency", "value"])


@pytest.fixture
def market(tmp_path, monkeypatch):
    """A cache with 14 stocks and the traps the reviews found, and the US rules over it."""
    rng = np.random.default_rng(11)
    walk = lambda start: start * np.exp(np.cumsum(rng.normal(0.0003, 0.02, len(DAYS))))
    at = lambda d: DAYS.get_indexer([pd.Timestamp(d)], method="bfill")[0]
    cache = tmp_path / "cache"
    monkeypatch.setattr(yf, "CACHE", cache)
    names, prices, shares, statements = {}, {}, {}, {}
    for i in range(1, 11):
        s = f"N{i}"
        names[s], prices[s] = f"Company{i} Inc. Common Stock", _bars(walk(10.0 + 5 * i))
        shares[s] = _shares(("2019-06-03", 1e8 * i), ("2025-03-03", 1.02e8 * i))
        statements[s] = _statements(rng, 1e9 * i)
    # two classes of one company, each given the company's total count
    goog = walk(100.0)
    names |= {"GOOG": "Alphabet Inc. - Class C Capital Stock", "GOOGL": "Alphabet Inc. - Class A Common Stock"}
    prices |= {"GOOG": _bars(goog), "GOOGL": _bars(goog * 1.01)}
    shares |= {"GOOG": _shares(("2019-06-03", 1.2e9)), "GOOGL": _shares(("2019-06-03", 1.2e9))}
    statements |= {"GOOG": (st := _statements(rng, 5e10)), "GOOGL": st}
    # the count triples on a flat price in August 2025, after the June formation
    jump = walk(20.0)
    jump[at("2025-08-15"):] = jump[at("2025-08-15")] * (1 + 0.001 * (np.arange(len(DAYS) - at("2025-08-15")) % 2))  # a tick apart
    names["JUMP"], prices["JUMP"] = "Jump Corp. Common Stock", _bars(jump)
    shares["JUMP"] = _shares(("2019-06-03", 5e7), ("2025-08-20", 1.5e8))
    statements["JUMP"] = _statements(rng, 2e9)
    # a 2-for-1 split in November 2025, with a bad print and its reversal in October
    split = np.where(np.arange(len(DAYS)) == at("2025-11-03"), 2.0, 0.0)
    real = walk(80.0) * np.where(np.arange(len(DAYS)) >= at("2025-11-03"), 0.5, 1.0)
    real[at("2025-10-08")] *= 0.3
    names["SPLT"], prices["SPLT"] = "Split Corp. Common Stock", _bars(real, split)
    shares["SPLT"] = _shares(("2019-06-03", 3e7), ("2025-11-10", 6e7))
    statements["SPLT"] = _statements(rng, 3e9)
    # trades over the counter until NASDAQ lists it in September 2025; and one that stops in October
    names["LATE"], prices["LATE"], shares["LATE"] = "Late Corp. Common Stock", _bars(walk(15.0)), _shares(("2019-06-03", 4e7))
    gone = walk(25.0)
    gone[at("2025-10-15"):] = np.nan
    names["GONE"], prices["GONE"], shares["GONE"] = "Gone Corp. Common Stock", _bars(gone), _shares(("2019-06-03", 6e7))
    statements |= {"LATE": _statements(rng, 1e9), "GONE": _statements(rng, 1.5e9)}
    # JAGX in September 2026: a 1-for-15 recorded on 2025-09-10 with every bar already on its
    # basis, then a 13x jump on 09-15 that its ratio seems to explain, and a fall the day after
    lags = walk(5.0) * 15
    lags[at("2025-09-15")] *= 13
    lags[at("2025-09-16"):] *= 3
    names["LAGS"] = "Lags Corp. Common Stock"
    prices["LAGS"] = _bars(lags).assign(splits=lambda d: np.where(d["date"] == "2025-09-10", 1 / 15, 0.0))
    shares["LAGS"] = _shares(("2019-06-03", 6e7), ("2025-09-11", 4e6))
    statements["LAGS"] = _statements(rng, 5e8)
    for s in names:
        write_atomic(cache / "prices" / f"{s}.parquet", prices[s])
        write_atomic(cache / "shares" / f"{s}.parquet", shares[s])
        if s in statements:
            write_atomic(cache / "fundamentals" / "US" / "2026" / f"{s}.parquet", statements[s])
    write_atomic(cache / "fundamentals" / "US" / "2026" / yf.COMPLETE, b"fetched whole")
    exchange = {s: "NASDAQ" if s in ("GOOG", "GOOGL", "LATE") else "NYSE" for s in names}
    snapshots = [(pd.Timestamp("2024-06-01"), [s for s in names if s != "LATE"]), (pd.Timestamp("2025-09-01"), list(names))]
    listings = pd.concat([pd.DataFrame({"symbol": syms, "name": [names[s] for s in syms], "exchange": [exchange[s] for s in syms],
                                        "asof": d, "source": "file"}) for d, syms in snapshots], ignore_index=True)
    rf = lambda days, asof=None: pd.Series(0.0001, index=days)
    monkeypatch.setattr(kf, "us_rf", rf)
    return dataclasses.replace(MARKETS["US"], universe=lambda asof=None: listings, local_rf=rf, me_check=lambda *a: "")


def _held(root, name: str = "US") -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """(ledger rows, formation index, formation rows, published lines per file) under root."""
    rows = pd.concat([pd.read_parquet(f) for f in sorted((ledger.store(root, name) / "ledger").glob("*.parquet"))])
    rows = rows.drop(columns="fetched_at").sort_values(["date", "symbol"]).reset_index(drop=True)
    index = ledger.formed(root, name).drop(columns="fetched_at")
    members = ledger.memberships(root, name).drop(columns="fetched_at").sort_values(["formation", "sort", "symbol"]).reset_index(drop=True)
    lines = {p.name: output._rows(p)[1] for p in sorted((root / "output" / name).glob("*.csv")) if p.name != "corrections.csv"}
    return rows, index, members, lines


def _replays_match(market, tmp_path, cutoffs, setup=lambda root: None) -> tuple:
    """Build in full, then as of each cutoff, and check each replay against the full build:
    the same ledger rows for every day it seals, formations and published lines. Returns the
    full build's holdings and the last replay's."""
    setup(tmp_path / "full")
    pipeline.build(market, root=tmp_path / "full")
    full = _held(tmp_path / "full", market.name)
    for c in pd.to_datetime(cutoffs):
        setup(tmp_path / f"{c:%Y%m%d}")
        pipeline.build(market, asof=c, root=tmp_path / f"{c:%Y%m%d}")
        rows, index, members, lines = _held(tmp_path / f"{c:%Y%m%d}", market.name)
        assert rows["date"].max() < c
        pd.testing.assert_frame_equal(rows, full[0][full[0]["date"] <= rows["date"].max()].reset_index(drop=True), obj=f"ledger as of {c:%Y-%m-%d}")
        keys = pd.MultiIndex.from_frame(index[["formation", "sort"]])
        assert keys.isin(pd.MultiIndex.from_frame(full[1][["formation", "sort"]])).all()
        pd.testing.assert_frame_equal(index.reset_index(drop=True), full[1][pd.MultiIndex.from_frame(full[1][["formation", "sort"]]).isin(keys)].reset_index(drop=True))
        want = full[2][pd.MultiIndex.from_frame(full[2][["formation", "sort"]]).isin(keys)].reset_index(drop=True)
        pd.testing.assert_frame_equal(members, want, obj=f"formations as of {c:%Y-%m-%d}")
        for name, got in lines.items():
            assert got == {d: full[3][name][d] for d in got}, f"{name} as of {c:%Y-%m-%d}"
    return full, (rows, index, members, lines)


def test_a_build_as_of_any_day_holds_what_the_full_build_holds_for_that_day(market, tmp_path):
    _, (_, _, members, lines) = _replays_match(market, tmp_path, ["2025-08-14", "2025-09-12", "2025-10-01", "2025-12-31"])
    assert len(lines["US_factors_vw_daily.csv"]) > 20
    assert {"BM", "OP", "INV", "PRIOR", "STREV", "DEVIL", "BAB"} <= set(members["sort"])
    assert "REVMOM" not in set(members["sort"])  # a market without monthly revenue forms none


def test_nights_never_change_what_they_published(market, tmp_path):
    root = tmp_path / "store"
    first = pd.Timestamp("2025-10-01")
    pipeline.build(market, asof=first, root=root)
    before = _held(root)
    # Yahoo then posts a count dated in September and revises an August close
    sh = pd.read_parquet(yf.CACHE / "shares" / "N3.parquet")
    write_atomic(yf.CACHE / "shares" / "N3.parquet", pd.concat([sh, _shares(("2025-09-10", 4e8))]).sort_values("date"))
    px = pd.read_parquet(yf.CACHE / "prices" / "N5.parquet")
    day = px["date"] == pd.Timestamp("2025-08-12")
    px["close"], px["adj_close"] = px["close"].where(~day, px["close"] * 1.5), px["adj_close"].where(~day, px["adj_close"] * 1.5)
    write_atomic(yf.CACHE / "prices" / "N5.parquet", px)
    second = pd.Timestamp("2025-10-15")
    pipeline.build(market, asof=second, root=root)
    after = _held(root)
    pd.testing.assert_frame_equal(after[0][after[0]["date"] <= before[0]["date"].max()], before[0])
    pd.testing.assert_frame_equal(after[2][after[2]["formation"] <= before[2]["formation"].max()].reset_index(drop=True), before[2])
    for name, got in before[3].items():
        assert {d: after[3][name][d] for d in got} == got
        assert max(after[3][name]) > max(got)
    rs = ledger.restatements(root, "US")
    # the first night logged what LAGS's later nights learned, each dated that night
    assert set(rs.loc[rs["detected_on"] < first, "symbol"]) == {"LAGS"}
    assert set(rs.loc[rs["detected_on"] == second, "symbol"]) >= {"N3", "N5"}
    assert rs["detected_on"].isin([second]).sum() + (rs["detected_on"] < first).sum() == len(rs)
    corrections = pd.read_csv(root / "output" / "US" / "corrections.csv", dtype=str)
    # the first night published LAGS's September rows as their own nights saw them, and logged
    # what it knew since; the second logs what it fetched
    first_night = corrections[corrections["detected_on"] == "2025-10-01"]
    assert set(first_night["date"]) == {"20250909", "20250910", "20250911"}
    assert (corrections["detected_on"] == "2025-10-15").sum() == len(corrections) - len(first_night) > 0
    # a rerun of the same night changes no store or published file (coverage.md reports the run)
    held = lambda: {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and p.name != "coverage.md"}
    files = held()
    pipeline.build(market, asof=second, root=root)
    assert held() == files


def _frames(ret: dict, me: dict, flags: dict | None = None, days=pd.bdate_range("2025-07-01", periods=5)) -> dict:
    ret, me = pd.DataFrame(ret, index=days), pd.DataFrame(me, index=days)
    bits = pd.DataFrame(0, index=days, columns=ret.columns).add(pd.DataFrame(flags or {}, index=days), fill_value=0)
    return {"ret": ret, "ret_usd": ret, "me": me, "flags": bits.astype("int8")}


def test_only_a_value_fetched_tonight_restates_a_sealed_day(tmp_path):
    nan = np.nan
    days = pd.bdate_range("2025-07-01", periods=5)
    ledger.seal(tmp_path, "US", _frames({"A": [0.01, 0.02, 0.03, nan, nan], "B": [0.01, -0.02, 0.03, nan, nan], "C": [0.01] * 3 + [nan] * 2},
                                        {"A": [100.0, 102, 105, nan, nan], "B": [50.0, 49, 50.5, nan, nan], "C": [20.0] * 3 + [nan] * 2}),
                days[2], days[3])
    # tonight Yahoo has no B at all (reclassified, or the cache was lost), drops A's bar of day 1,
    # revises A's ME of day 0, and finds C's day-2 return was a bad print
    ledger.seal(tmp_path, "US", _frames({"A": [0.01, nan, 0.03, 0.04, nan], "C": [0.01, 0.01, nan, 0.02, nan]},
                                        {"A": [101.0, 102, 105, 109, nan], "C": [20.0] * 4 + [nan]}, {"C": [0, 0, 1, 0, 0]}),
                days[3], days[4])
    rs = ledger.restatements(tmp_path, "US")
    assert sorted(zip(rs["symbol"], rs["date"], rs["field"])) == [
        ("A", days[0], "me"), ("C", days[2], "flags"), ("C", days[2], "ret"), ("C", days[2], "ret_usd")]
    view = ledger.load(tmp_path, "US")
    assert view.ret.loc[days[:3], "B"].tolist() == [0.01, -0.02, 0.03] and view.me.loc[days[2], "B"] == 50.5
    assert view.ret.loc[days[1], "A"] == 0.02 and view.me.loc[days[0], "A"] == 101.0
    assert np.isnan(view.ret.loc[days[2], "C"])


def test_a_session_yahoo_lacked_on_its_night_is_sealed_when_it_appears(tmp_path):
    days = pd.bdate_range("2025-07-01", periods=5)
    full = _frames({"A": [0.01, 0.02, 0.03, 0.04, 0.05]}, {"A": [100.0, 102, 105, 109, 114]})
    ledger.seal(tmp_path, "US", {k: v.drop(days[1]) for k, v in full.items()}, days[2], days[3])
    ledger.seal(tmp_path, "US", full, days[3], days[4])
    view = ledger.load(tmp_path, "US")
    assert list(view.fetched_at.index) == list(days[:4]) and view.fetched_at[days[1]] == days[4]
    assert view.ret.loc[days[1], "A"] == 0.02 and ledger.restatements(tmp_path, "US").empty


def test_a_published_file_gains_a_late_session_and_keeps_its_corrections_on_a_shorter_night(tmp_path):
    path, log = tmp_path / "f.csv", tmp_path / "corrections.csv"
    days = pd.bdate_range("2025-07-01", periods=4)
    df = pd.DataFrame({"Mkt-RF": [0.01, 0.02, 0.03, 0.04]}, index=days)
    output.write_kf_csv(df.drop(days[1]), path, "first night")
    lines = output._rows(path)[1]
    found = output.write_kf_csv(df.assign(**{"Mkt-RF": [0.01, 0.02, 0.031, 0.04]}), path, "second night")
    assert output.log_corrections(log, "f.csv", found, days[3]) == 1
    rows = output._rows(path)[1]
    assert list(rows) == [f"{d:%Y%m%d}" for d in days] and all(rows[d] == line for d, line in lines.items())
    # a night whose recompute stops before day 2 has said nothing new about it
    found = output.write_kf_csv(df.iloc[:2], path, "third night")
    assert output.log_corrections(log, "f.csv", found, days[3] + pd.Timedelta(days=1)) == 0
    assert output._rows(path)[1] == rows
    # nor does a value that rounds to minus zero
    output.write_kf_csv(pd.DataFrame({"Mkt-RF": [-0.0000001]}, index=pd.DatetimeIndex(["2025-08-01"])), path, "x")
    assert output._rows(path)[1]["20250801"] == "20250801,    0.0000"


def _fx(rng):
    """Yahoo's TWD=X bars, units per USD, on every weekday."""
    rate = 32.0 * np.exp(np.cumsum(rng.normal(0, 0.003, len(DAYS))))
    return pd.DataFrame({"date": DAYS, "close": rate, "adj_close": rate, "splits": 0.0})


@pytest.fixture
def taiwan(tmp_path, monkeypatch, market):
    """A Taiwan-like market on the same cache: prices in TWD converted at the next day's FX close,
    a calendar without some US sessions, KIND-style listing dates, a line quoted in USD, an H
    share whose count comes from dated quote snapshots, and monthly revenue for TW_REVMOM."""
    rng = np.random.default_rng(23)
    walk = lambda start: start * np.exp(np.cumsum(rng.normal(0.0003, 0.02, len(DAYS))))
    holidays = pd.to_datetime(["2025-06-19", "2025-09-29", "2025-10-06", "2025-10-10"])
    cache = yf.CACHE
    # no TWD=X bar dated 2025-11-27 or on Christmas, both sessions here (Japan trades on the 25th):
    # the rate at the end of the day before comes a day late
    write_atomic(cache / "prices" / "TWD=X.parquet", _fx(rng).loc[lambda d: ~d["date"].isin(pd.to_datetime(["2025-11-27", "2025-12-25"]))])
    names = {f"{i}.TW": f"Company{i}" for i in range(1101, 1111)} | {f"{i}.TWO": f"Otc{i}" for i in range(6101, 6105)}
    names |= {"9988.TW": "Usd Line", "2601.TW": "H Line"}
    listed = {s: pd.Timestamp("2010-01-04") for s in names} | {"6104.TWO": pd.Timestamp("2025-09-15")}  # emerging-board trades before
    for i, s in enumerate(names):
        # the H line splits 2-for-1 on 2025-07-25, after the first cutoff and before the first quote
        bars = _bars(walk(20.0 + 7 * i), np.where(DAYS == "2025-07-25", 2.0, 0.0) if s == "2601.TW" else None)
        write_atomic(cache / "prices" / f"{s}.parquet", bars[~bars["date"].isin(holidays)])
        write_atomic(cache / "shares" / f"{s}.parquet", _shares(("2019-06-03", 5e7 * (i + 1)), ("2025-03-03", 5.1e7 * (i + 1))))
        st = _statements(rng, 2e10 * (i + 1))
        write_atomic(cache / "fundamentals" / "TW" / "2026" / f"{s}.parquet", st.assign(currency="USD" if s == "9988.TW" else "TWD"))
    write_atomic(cache / "fundamentals" / "TW" / "2026" / yf.COMPLETE, b"fetched whole")
    board = lambda s: "TPEx" if s.endswith(".TWO") else "TWSE"
    copies = [pd.Timestamp("2025-05-01"), pd.Timestamp("2025-11-03")]
    listings = pd.concat([pd.DataFrame({"symbol": list(names), "name": list(names.values()), "exchange": [board(s) for s in names],
                                        "currency": ["USD" if s == "9988.TW" else "TWD" for s in names],
                                        "listed": [listed[s] for s in names], "asof": d, "source": "twse"}) for d in copies],
                         ignore_index=True)
    # the quote says the H line is 2e8 of a 6e8-share company until November, then 2.2e8 of 6.2e8,
    # both after its split
    monkeypatch.setattr(quotes, "CACHE", cache)
    monkeypatch.setattr(quotes, "quotes", lambda symbols, market="": None)  # tonight's fetch
    for day, listed, company in [("20250801", 2e8, 6e8), ("20251114", 2.2e8, 6.2e8)]:
        write_atomic(cache / "quotes" / f"{day}.parquet", pd.DataFrame(
            {"symbol": ["2601.TW", "1101.TW"], "sharesOutstanding": [listed, 5e7], "impliedSharesOutstanding": [company, 5e7]}))
    months = pd.date_range("2024-05-01", "2025-12-01", freq="MS")
    rev = pd.DataFrame([(s, m, 1e6 * (i + 1) * (1 + 0.1 * rng.normal()), 1e6 * (i + 1), m + pd.DateOffset(months=1, days=rng.integers(4, 10)))
                        for i, s in enumerate(names) for m in months],
                       columns=["yahoo_symbol", "revenue_month", "revenue", "revenue_prior_year_month", "published_on"])
    # a restatement of August published after the 10-01 cutoff: September's formation never sees it
    rev = pd.concat([rev, rev[rev["revenue_month"] == "2025-08-01"].assign(revenue=lambda d: d["revenue"] * 3, published_on=pd.Timestamp("2025-10-05"))])
    # October's figures come out only in the exchange's table of 11-17, a week after the deadline
    rev.loc[rev["revenue_month"] == "2025-10-01", "published_on"] = pd.Timestamp("2025-11-17")
    rf = lambda days, asof=None: pd.Series(0.00005, index=days)
    return dataclasses.replace(MARKETS["TW"], universe=lambda asof=None: listings, local_rf=rf, me_check=lambda *a: "",
                               other_lines=quotes.other_lines, revenue=lambda asof=None: rev)


def _cap(root, days=DAYS, fetched_at=DAYS[-1]):
    """The US build's vwc cap, which every other market reads, as a US backfill run on `fetched_at` left it."""
    write_atomic(pipeline.vwc_path(root), pd.DataFrame({"date": days, "cap_usd": 5e9, "fetched_at": f"{fetched_at:%Y-%m-%d}"}).to_csv(index=False).encode())


def test_a_taiwan_replay_holds_what_the_full_build_holds(taiwan, market, tmp_path):
    nights = ["2025-07-21", "2025-08-14", "2025-10-01", "2025-11-14", "2025-11-27", "2025-12-25", "2025-12-31"]
    full, (rows, _, members, _) = _replays_match(taiwan, tmp_path, nights, _cap)
    days = full[0]["date"].unique()
    assert not set(pd.to_datetime(["2025-10-06", "2025-10-10"])) & set(days)  # the market's own calendar
    revmom = sorted(full[2].loc[full[2]["sort"] == "REVMOM", "formation"].unique())
    # the first session on or after the 11th once the month's revenue is out: October's on 11-17
    assert pd.Timestamp("2025-10-13") in revmom and pd.Timestamp("2025-11-18") in revmom and pd.Timestamp("2025-11-11") not in revmom
    vw = output._rows(tmp_path / "full" / "output" / "TW" / "TW_factors_vw_daily.csv")
    at = vw[0].index("TW_REVMOM") + 1
    held = {d: line.split(",")[at].strip() for d, line in vw[1].items() if "20251112" <= d <= "20251128"}
    assert held and "-99.99" not in held.values()  # September's sort holds until October's forms
    fx = full[0].dropna(subset=["ret", "ret_usd"])
    assert (fx["ret"] - fx["ret_usd"]).abs().max() > 1e-3  # USD returns carry the FX move
    me = full[0].set_index(["date", "symbol"])["me"]
    close = pd.read_parquet(yf.CACHE / "prices" / "2601.TW.parquet").set_index("date")["close"]
    assert me[(pd.Timestamp("2025-12-01"), "2601.TW")] == pytest.approx(close["2025-12-01"] * 2.2e8)  # the later snapshot
    assert me[(pd.Timestamp("2025-09-01"), "2601.TW")] == pytest.approx(close["2025-09-01"] * 2e8)
    usd_line = me.xs("9988.TW", level="symbol") / pd.read_parquet(yf.CACHE / "prices" / "9988.TW.parquet").set_index("date")["close"]
    assert (usd_line.dropna() / 7.5e8).between(25, 40).all()  # priced in USD, its ME in TWD at about 32 a dollar


def test_nights_survive_a_missing_symbol_a_lost_cache_a_failed_publish_and_a_late_vintage(market, tmp_path, monkeypatch):
    root, cache, JUNE30 = tmp_path / "store", yf.CACHE, pd.Timestamp("2025-06-30")
    # the June 2025 vintage comes late: only 2024's exists at first
    (cache / "fundamentals" / "US" / "2026" / yf.COMPLETE).rename(cache / "fundamentals" / "US" / "2026" / "held")
    (cache / "fundamentals" / "US" / "2026").rename(cache / "fundamentals" / "US" / "2024")
    (cache / "fundamentals" / "US" / "2024" / "held").unlink()
    write_atomic(cache / "fundamentals" / "US" / "2024" / yf.COMPLETE, b"14 symbols answered, completed 2024-07-01 09:00\n")  # done by then
    listings = market.universe()
    night = lambda day, m=market: pipeline.build(m, asof=pd.Timestamp(day), root=root)
    files = lambda: {p.name: output._rows(p)[1] for p in (root / "output" / "US").glob("*_daily*.csv")}

    night("2025-07-03")  # June 30 waits for its June's vintage: nothing from it on seals or forms
    assert not files()["US_factors_vw_daily.csv"]
    assert ledger.load(root, "US").fetched_at.index.max() == pd.Timestamp("2025-06-27")
    assert JUNE30 not in set(ledger.formed(root, "US")["formation"])
    # Yahoo then revises N4's June 30 close, and the vintage arrives: June 30 seals as revised
    px = pd.read_parquet(cache / "prices" / "N4.parquet")
    px.loc[px["date"] == "2025-06-30", ["close", "adj_close"]] *= 1.2
    write_atomic(cache / "prices" / "N4.parquet", px)
    import shutil
    shutil.copytree(cache / "fundamentals" / "US" / "2024", cache / "fundamentals" / "US" / "2025")
    write_atomic(cache / "fundamentals" / "US" / "2025" / yf.COMPLETE, b"14 symbols answered, completed 2025-07-08 09:00\n")
    night("2025-07-08")
    m = ledger.memberships(root, "US")
    bm = m[(m["formation"] == JUNE30) & (m["sort"] == "BM")].set_index("symbol")
    assert bm.loc["N4", "me"] == pytest.approx(ledger.load(root, "US").me.loc["2025-06-30", "N4"])
    assert set(ledger.formed(root, "US").loc[lambda d: d["formation"] == JUNE30, "fetched_at"]) == {pd.Timestamp("2025-07-08")}
    before = files()
    assert len(before["US_factors_vw_daily.csv"]) >= 4

    # a night the screener drops N7, and N2's cache files are lost (a delisted name refetched empty)
    for kind in ("prices", "shares"):
        (cache / kind / "N2.parquet").unlink()
    night("2025-07-15", dataclasses.replace(market, universe=lambda asof=None: listings[listings["symbol"] != "N7"]))
    rs = ledger.restatements(root, "US")
    assert rs[rs["symbol"].isin(["N2", "N7"])].empty
    assert ledger.load(root, "US").ret.loc["2025-07-01":"2025-07-04", ["N2", "N7"]].notna().all().all()  # sealed before, kept

    # the next night fails after writing one file; its rerun finishes the job
    write = output.write_kf_csv

    def fail_on_vwc(df, path, *a, **k):
        if "vwc" in path.name:
            raise OSError("disk full")
        return write(df, path, *a, **k)

    monkeypatch.setattr(output, "write_kf_csv", fail_on_vwc)
    with pytest.raises(OSError):
        night("2025-07-22")
    monkeypatch.setattr(output, "write_kf_csv", write)
    night("2025-07-22")
    after = files()
    assert set(after["US_factors_vw_daily.csv"]) == set(after["US_factors_vwc_daily.csv"])
    for name, lines in before.items():
        assert {d: after[name][d] for d in lines} == lines
    assert max(after["US_factors_vw_daily.csv"]) == "20250718"  # the 21st's bars count from the night of the 22nd


def test_a_session_that_appears_late_moves_the_month_end_it_closes(market, tmp_path):
    """Yahoo lacks July 31 on the night of August 1, so July 30 looks like July's last session and
    its monthly formations freeze. When July 31 appears, it is July's month end: the formations of
    July 30 hold nothing, and every row is the one a store that never missed the day publishes."""
    files = sorted((yf.CACHE / "prices").glob("*.parquet"))
    kept = {p: pd.read_parquet(p) for p in files}
    for p, bars in kept.items():
        write_atomic(p, bars[bars["date"] != pd.Timestamp("2025-07-31")])
    pipeline.build(market, asof=pd.Timestamp("2025-08-01"), root=tmp_path / "missed")
    for p, bars in kept.items():
        write_atomic(p, bars)
    pipeline.build(market, asof=pd.Timestamp("2025-08-04"), root=tmp_path / "missed")
    pipeline.build(market, asof=pd.Timestamp("2025-08-04"), root=tmp_path / "clean")
    missed, clean = _held(tmp_path / "missed"), _held(tmp_path / "clean")
    assert "20250731" in clean[3]["US_factors_vw_daily.csv"]
    assert missed[3] == clean[3]


def test_a_return_spanning_a_bar_tonight_lacks_restates_nothing(tmp_path):
    """Tonight's cache lost day 1's bar (a refetch Yahoo answered without it), so its day-2 return
    runs from day 0 and holds day 1's move, which the ledger already has: taking it would count
    day 1 twice (+33% for +21%)."""
    nan = np.nan
    days = pd.bdate_range("2025-07-01", periods=5)
    ledger.seal(tmp_path, "US", _frames({"A": [nan, 0.1, 0.1, nan, nan]}, {"A": [100.0, 110, 121, nan, nan]}), days[2], days[3])
    ledger.seal(tmp_path, "US", _frames({"A": [nan, nan, 0.21, 0.1, nan]}, {"A": [100.0, 110, 121, 133.1, nan]}), days[3], days[4])
    view = ledger.load(tmp_path, "US")
    assert view.ret.loc[days[1]:days[3], "A"].tolist() == [0.1, 0.1, 0.1]
    assert ledger.restatements(tmp_path, "US").empty


def test_a_return_spanning_a_sealed_bar_never_counts_its_move_twice(tmp_path):
    """The ledger holds A's +10% on day 1. Tonight day 1's bar is gone, from A alone or from the
    whole panel, so tonight's next return runs from day 0 and holds day 1's +10% again (+21%).
    Sealed new, it keeps only the move after the bar the ledger holds (+10%); restating a sealed
    day, it says nothing new. Either way A's days compound to +21%, never +33.1% (GPT final P0-1)."""
    nan = np.nan
    days = pd.bdate_range("2025-07-01", periods=5)
    total = lambda root: float(np.prod(1 + ledger.load(root, "US").ret["A"].dropna()) - 1)
    # day 2 newly sealed, after day 1's bar left A
    ledger.seal(tmp_path / "a", "US", _frames({"A": [nan, 0.1, nan, nan, nan]}, {"A": [100.0, 110, nan, nan, nan]}), days[1], days[2])
    ledger.seal(tmp_path / "a", "US", _frames({"A": [nan, nan, 0.21, nan, nan]}, {"A": [100.0, nan, 121, nan, nan]}), days[2], days[3])
    assert total(tmp_path / "a") == pytest.approx(0.21)
    # day 1 gone from tonight's whole calendar: day 2 newly sealed
    gone = lambda f: {k: v.drop(days[1]) for k, v in f.items()}
    ledger.seal(tmp_path / "b", "US", _frames({"A": [nan, 0.1, nan, nan, nan]}, {"A": [100.0, 110, nan, nan, nan]}), days[1], days[2])
    ledger.seal(tmp_path / "b", "US", gone(_frames({"A": [nan, nan, 0.21, nan, nan]}, {"A": [100.0, nan, 121, nan, nan]})), days[2], days[3])
    assert total(tmp_path / "b") == pytest.approx(0.21)
    assert ledger.load(tmp_path / "b", "US").ret.loc[days[2], "A"] == pytest.approx(0.1)
    # day 1 gone from tonight's whole calendar: day 2 sealed before, so tonight restates nothing
    ledger.seal(tmp_path / "c", "US", _frames({"A": [nan, 0.1, 0.1, nan, nan]}, {"A": [100.0, 110, 121, nan, nan]}), days[2], days[3])
    ledger.seal(tmp_path / "c", "US", gone(_frames({"A": [nan, nan, 0.21, 0.1, nan]}, {"A": [100.0, nan, 121, 133.1, nan]})), days[3], days[4])
    assert total(tmp_path / "c") == pytest.approx(0.331)
    assert ledger.restatements(tmp_path / "c", "US").empty


def test_a_priced_bar_with_no_return_ends_the_span_of_a_missing_one(tmp_path):
    """Tonight lacks day 1's bar, which the ledger sealed at +10%. Day 2 is priced but its return
    is unknown: a 10x rise no split explains (U), or the first bar tonight's history holds. Day 3's
    return then runs from day 2's close, not from before day 1, so it holds no move the ledger has
    and is sealed whole, +10%, not netted to 0 (Gemini 6e P1-4)."""
    nan, U = np.nan, ledger.FLAGS["U"]
    days = pd.bdate_range("2025-07-01", periods=5)
    priced = lambda col: pd.DataFrame({"A": col}, index=days)
    for name, tonight in {
        "unexplained": _frames({"A": [nan, nan, nan, 0.10, nan]}, {"A": [100.0, nan, 1100, 1210, nan]}, {"A": [0, 0, U, 0, 0]})
        | {"priced": priced([True, False, True, True, False])},
        "first bar": _frames({"A": [nan, nan, 0.10, nan, nan]}, {"A": [nan, 110, 121, nan, nan]})
        | {"priced": priced([False, True, True, False, False])},
    }.items():
        root = tmp_path / name
        ledger.seal(root, "US", _frames({"A": [nan, 0.10, nan, nan, nan]}, {"A": [100.0, 110, nan, nan, nan]}), days[1], days[2])
        sealed = days[3] if name == "unexplained" else days[2]
        ledger.seal(root, "US", tonight, sealed, days[4])
        assert ledger.load(root, "US").ret.loc[sealed, "A"] == pytest.approx(0.10), name


def test_a_june_vintage_completed_after_the_night_waits_for_it(market, tmp_path):
    """The June 2025 vintage was completed on July 8: a replay of July 1 knows nothing of it, so
    the June sorts wait, and freeze on July 8."""
    folder = yf.CACHE / "fundamentals" / "US"
    (folder / "2026").rename(folder / "2025")
    write_atomic(folder / "2025" / yf.COMPLETE, b"14 symbols answered, 0 with no statements, completed 2025-07-08 12:00\n")
    root = tmp_path / "store"
    june = lambda: set(ledger.formed(root, "US").loc[lambda d: d["formation"] == pd.Timestamp("2025-06-30"), "sort"])
    pipeline.build(market, asof=pd.Timestamp("2025-07-01"), root=root)
    assert june().isdisjoint({"BM", "OP", "INV", "DEVIL"})
    pipeline.build(market, asof=pd.Timestamp("2025-07-08"), root=root)
    assert {"BM", "OP", "INV", "DEVIL"} <= june()


def test_every_sort_of_a_formation_takes_one_firm_map_when_its_vintage_comes_late(market, tmp_path):
    """June 2025's vintage was completed on July 8, and unlike 2024's it gives GOOG and GOOGL one
    set of statements, so one firm. The June 30 formation's price sorts do not freeze on July 1 with
    2024's two firms while its statement sorts freeze on July 8 with 2025's one: the whole formation
    waits, and every sort of it takes one map (Gemini P1-E)."""
    import shutil
    folder = yf.CACHE / "fundamentals" / "US"
    shutil.copytree(folder / "2026", folder / "2024")
    write_atomic(folder / "2024" / yf.COMPLETE, b"14 symbols answered, completed 2024-07-01 12:00\n")
    googl = pd.read_parquet(folder / "2024" / "GOOGL.parquet")
    write_atomic(folder / "2024" / "GOOGL.parquet", googl.assign(value=googl["value"] * 1.01))
    (folder / "2026").rename(folder / "2025")
    write_atomic(folder / "2025" / yf.COMPLETE, b"14 symbols answered, completed 2025-07-08 12:00\n")
    root, june30 = tmp_path / "store", pd.Timestamp("2025-06-30")
    for night in ("2025-07-01", "2025-07-08"):
        pipeline.build(market, asof=pd.Timestamp(night), root=root)
    index = ledger.formed(root, "US")
    assert index.loc[index["formation"] == june30, "fetched_at"].nunique() == 1
    m = ledger.memberships(root, "US")
    # one firm by June 2025's map, so its ME is counted once, under GOOG, the first class
    held = m[(m["formation"] == june30) & m["symbol"].isin(["GOOG", "GOOGL"])]
    assert set(held["symbol"]) == {"GOOG"} and set(held["firm"]) == {"GOOG"}


def test_a_day_sealed_after_an_fx_holiday_takes_the_fx_bar_its_night_waited_for(taiwan, tmp_path):
    """No TWD=X bar is dated 2025-11-27, a Taiwan session, so November 26 takes the close dated
    the 28th, which a run keeps once its UTC day is over: the 26th seals on Monday, December 1. A
    split recorded on the 28th makes the build reconstruct the 26th as its own night saw it, with
    the 28th's rate, not the 27th's run, which had no end-of-day rate for the 26th yet."""
    path = yf.CACHE / "prices" / "1101.TW.parquet"
    px = pd.read_parquet(path)
    before = px["date"] < pd.Timestamp("2025-11-28")
    px.loc[before, ["close", "adj_close"]] /= 2  # Yahoo's bars after a 2-for-1 on the 28th
    px.loc[px["date"] == pd.Timestamp("2025-11-28"), "splits"] = 2.0
    write_atomic(path, px)
    root = tmp_path / "full"
    _cap(root)
    pipeline.build(taiwan, root=root)
    row = _held(root, "TW")[0].set_index(["date", "symbol"]).loc[(pd.Timestamp("2025-11-26"), "1101.TW")]
    fx = pd.read_parquet(yf.CACHE / "prices" / "TWD=X.parquet").set_index("date")["close"]
    # USD per TWD at the end of the 25th is 1 / the close dated the 26th, at the end of the 26th 1 / the 28th's
    assert row["ret_usd"] == pytest.approx((1 + row["ret"]) * fx["2025-11-26"] / fx["2025-11-28"] - 1, abs=1e-12)


def test_a_cap_the_us_has_not_computed_holds_back_only_the_capped_rows(taiwan, tmp_path):
    """The US left its cap through September 30: Taiwan's value-weighted rows go on through the
    days it seals (through the 13th: at 10:30 UTC on the 15th the 15th's FX bar is not over), and
    only the capped ones wait."""
    root = tmp_path / "store"
    _cap(root, DAYS[DAYS <= "2025-09-30"], pd.Timestamp("2025-10-01"))
    pipeline.build(taiwan, asof=pd.Timestamp("2025-10-15"), root=root)
    lines = _held(root, "TW")[3]
    assert max(lines["TW_factors_vwc_daily.csv"]) == max(lines["TW_factors_vwc_daily_TWD.csv"]) == "20250930"
    assert max(lines["TW_factors_vw_daily.csv"]) == max(lines["TW_factors_vw_daily_TWD.csv"]) == "20251013"


def test_a_replay_sees_only_what_the_scheduled_runs_had_fetched(taiwan, tmp_path):
    """The Asian run of Tuesday 2025-11-18 starts at 10:30 UTC. It has FX bars through Monday's,
    whose UTC day is over, not Tuesday's, so it seals through Friday the 14th; and the US cap for
    the 14th, computed by the US run of the 18th at 22:30 UTC (that week the US missed the 17th),
    comes after it. A replay of the night sees what that run saw, not every bar and cap row dated
    by the 18th (GPT final P1-1: SG 2026-01-20, JP 2025-12-26)."""
    root = tmp_path / "store"
    days = DAYS[DAYS <= "2025-11-14"]
    cap = pd.DataFrame({"date": days, "cap_usd": 5e9, "fetched_at": [f"{d + pd.offsets.BDay(1):%Y-%m-%d}" for d in days]})
    cap.loc[cap["date"] == "2025-11-14", "fetched_at"] = "2025-11-18"
    write_atomic(pipeline.vwc_path(root), cap.to_csv(index=False).encode())
    pipeline.build(taiwan, asof=pd.Timestamp("2025-11-18"), root=root)
    assert ledger.load(root, "TW").fetched_at.index.max() == pd.Timestamp("2025-11-14")
    lines = _held(root, "TW")[3]
    assert max(lines["TW_factors_vw_daily.csv"]) == "20251114"
    assert max(lines["TW_factors_vwc_daily.csv"]) == "20251113"


def _seeded_matches(market, tmp_path, cutoffs, setup=lambda root: None, lead=15, catch_up=5):
    """For each cutoff t: a store built on the night t - `lead` days, run once after missing a
    few nights (to t - `catch_up` sessions) and then night by night to t, holds what an empty
    store built on t holds, which holds what the full build holds for those days: ledger rows,
    restatements, formations and published lines."""
    setup(tmp_path / "full")
    pipeline.build(market, root=tmp_path / "full")
    full = _held(tmp_path / "full", market.name)
    for t in pd.to_datetime(cutoffs):
        empty, seeded = tmp_path / f"empty{t:%Y%m%d}", tmp_path / f"seeded{t:%Y%m%d}"
        setup(empty)
        setup(seeded)
        pipeline.build(market, asof=t, root=empty)
        nights = pd.bdate_range(t - pd.Timedelta(days=lead), t)
        for n in [nights[0], *nights[-catch_up:]]:
            pipeline.build(market, asof=n, root=seeded)
        e, s = _held(empty, market.name), _held(seeded, market.name)
        pd.testing.assert_frame_equal(s[0], e[0], obj=f"seeded ledger as of {t:%Y-%m-%d}")
        restated = lambda root: ledger.restatements(root, market.name).sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
        pd.testing.assert_frame_equal(restated(seeded), restated(empty), obj=f"seeded restatements as of {t:%Y-%m-%d}")
        pd.testing.assert_frame_equal(s[1].reset_index(drop=True), e[1].reset_index(drop=True), obj=f"seeded formations as of {t:%Y-%m-%d}")
        pd.testing.assert_frame_equal(s[2], e[2], obj=f"seeded memberships as of {t:%Y-%m-%d}")
        assert s[3] == e[3], f"seeded lines as of {t:%Y-%m-%d}"
        pd.testing.assert_frame_equal(e[0], full[0][full[0]["date"] <= e[0]["date"].max()].reset_index(drop=True), obj=f"ledger as of {t:%Y-%m-%d}")
        for name, got in e[3].items():
            assert got == {d: full[3][name][d] for d in got}, f"{name} as of {t:%Y-%m-%d}"


def test_a_store_run_night_by_night_holds_what_an_empty_store_and_the_full_build_hold(market, tmp_path):
    # LAGS's split is recorded on 2025-09-10 and its break follows on the 15th; SPLT splits on
    # 2025-11-03 after October's bad print; JUMP's count triples in August
    _seeded_matches(market, tmp_path, ["2025-08-29", "2025-09-19", "2025-11-07"])


def test_a_taiwan_store_run_night_by_night_holds_what_an_empty_store_holds(taiwan, market, tmp_path):
    # TWD=X has no bar dated 2025-11-27 or 2025-12-25; the H line's quote changes on 2025-11-14
    _seeded_matches(taiwan, tmp_path, ["2025-12-01", "2025-12-31"], _cap)


@pytest.mark.parametrize("move", ["2025-07-08", "2025-10-08"])
def test_frozen_holdings_follow_a_ticker_moved_after_they_froze(market, tmp_path, move):
    """Yahoo moves N3's history to N3B, and the listing copy of `move` is the first to show it: a
    store run each night froze June 30 (and, for October, September's month ends) under N3 before
    it knew. From the night it knows, its frozen holdings follow the issuer to N3B, and the days
    it sealed under N3 read as N3B's, so it publishes what a store built empty that night does,
    which formed under N3B; so does one that missed the nights across the move (GPT final P1-3)."""
    move = pd.Timestamp(move)
    for kind in ("prices", "shares"):
        bars = pd.read_parquet(yf.CACHE / kind / "N3.parquet")
        write_atomic(yf.CACHE / kind / "N3B.parquet", bars)
        write_atomic(yf.CACHE / kind / "N3.parquet", bars[bars["date"] < move])
    folder = yf.CACHE / "fundamentals" / "US" / "2026"
    write_atomic(folder / "N3B.parquet", pd.read_parquet(folder / "N3.parquet"))
    full = market.universe()
    base = full[full["asof"] == full.loc[full["asof"] < move, "asof"].max()]  # the copy before, with N3 now N3B
    copies = pd.concat([full, base.assign(asof=move, symbol=base["symbol"].replace({"N3": "N3B"}))], ignore_index=True)
    copies["symbol"] = copies["symbol"].where((copies["asof"] < move) | (copies["symbol"] != "N3"), "N3B")
    today = {"night": None}
    m = dataclasses.replace(market, universe=lambda asof=None: copies[copies["asof"] <= today["night"]])
    night = lambda root, n: today.update(night=pd.Timestamp(n)) or pipeline.build(m, asof=pd.Timestamp(n), root=root)
    last = move + pd.offsets.BDay(2)
    for n in pd.bdate_range(move - pd.Timedelta(days=15), last):
        night(tmp_path / "daily", n)
    for n in (move - pd.Timedelta(days=15), last - pd.offsets.BDay(1), last):
        night(tmp_path / "gap", n)
    night(tmp_path / "empty", last)
    empty = _held(tmp_path / "empty")
    assert "N3" in set(empty[2]["symbol"]) and "N3B" not in set(empty[2]["symbol"])  # the issuer keeps its id
    for name in ("daily", "gap"):
        _same(tmp_path, name, "empty")


def test_each_row_takes_the_rf_its_own_night_read(market, tmp_path, monkeypatch):
    """Ken French's file downloaded on July 8 revises RF from 0.01% to 0.02% a day. A store run on
    July 7 published July 3's row with 0.01%, from July 1's download; a store built empty on July 8
    publishes July 3's row as its own night computed it, with that night's RF, not tonight's, so
    both stores hold one line, and tonight's RF goes to corrections.csv (GPT final P1-5)."""
    from factors import cache
    monkeypatch.setattr(cache, "VINTAGES", tmp_path / "vintages")
    for day in ("20250701", "20250708"):
        (tmp_path / "vintages" / "kf" / day).mkdir(parents=True)
        (tmp_path / "vintages" / "kf" / day / "rf.csv").write_text(day)
    rf = lambda days, asof=None: pd.Series(0.0002 if cache.dated(cache.VINTAGES / "kf", "rf.csv", asof).parent.name >= "20250708" else 0.0001, index=days)
    monkeypatch.setattr(kf, "us_rf", rf)
    m = dataclasses.replace(market, local_rf=rf)
    for night in ("2025-07-07", "2025-07-08"):
        pipeline.build(m, asof=pd.Timestamp(night), root=tmp_path / "seeded")
    pipeline.build(m, asof=pd.Timestamp("2025-07-08"), root=tmp_path / "empty")
    seeded, empty = _held(tmp_path / "seeded")[3], _held(tmp_path / "empty")[3]
    assert seeded == empty
    vw = empty["US_factors_vw_daily.csv"]
    assert vw["20250703"].endswith("0.0100") and vw["20250704"].endswith("0.0200")  # the 4th's own night is the 8th
    fixes = pd.read_csv(tmp_path / "empty" / "output" / "US" / "corrections.csv", dtype=str)
    assert "20250703" in set(fixes.loc[fixes["factor"] == "RF", "date"])


def test_a_bar_yahoo_adds_only_overnight_is_used_from_the_night_after_its_session(market, tmp_path):
    """Yahoo leaves a session's untraded (zero-volume) bars out of the run on its own night and adds
    them overnight, as it did with SGX's and HKEX's on 2026-12-01 (and half the US's 11-30 bars a
    few hours after the close). THIN's close repeats ten sessions with no trade, the tenth on July 8:
    a store run each night sees that bar from July 9, and so must a store built empty later, so a
    session's bars count from the run after its own (Gemini final P0-3)."""
    days = DAYS[(DAYS >= "2025-05-01") & (DAYS <= "2025-08-29")]
    close = 30.0 * np.exp(np.cumsum(np.random.default_rng(5).normal(0, 0.02, len(days))))
    run = (days >= "2025-06-25") & (days <= "2025-07-08")
    close[run] = close[np.argmax(run)]  # ten identical closes, June 25 to July 8
    full = pd.DataFrame({"date": days, "close": close, "adj_close": close, "splits": 0.0, "volume": np.where(run, 0.0, 5e5)})
    write_atomic(yf.CACHE / "shares" / "THIN.parquet", _shares(("2019-06-03", 2e9)))
    write_atomic(yf.CACHE / "fundamentals" / "US" / "2026" / "THIN.parquet", _statements(np.random.default_rng(6), 6e10))
    listings = market.universe()
    listings = pd.concat([listings, listings[listings["symbol"] == "N1"].assign(symbol="THIN", name="Thin Corp. Common Stock")])
    m = dataclasses.replace(market, universe=lambda asof=None: listings)

    def night(root, n, late=True):  # what the run of night n fetched: its own session's untraded bars come later
        n = pd.Timestamp(n)
        write_atomic(yf.CACHE / "prices" / "THIN.parquet", full[~(late & (full["date"] == n) & (full["volume"] == 0))])
        pipeline.build(m, asof=n, root=root)

    for n in pd.bdate_range("2025-06-23", "2025-07-15"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-07-15", late=False)
    e, s = _held(tmp_path / "empty"), _held(tmp_path / "seeded")
    pd.testing.assert_frame_equal(s[0], e[0])
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / "seeded"), restated(tmp_path / "empty"))
    pd.testing.assert_frame_equal(s[2], e[2])
    assert s[3] == e[3]
    rs = restated(tmp_path / "empty")
    assert set(rs.loc[rs["symbol"] == "THIN", "detected_on"]) == {pd.Timestamp("2025-07-09")}


def test_a_pooled_line_seals_only_once_its_home_market_has_its_next_session(market, tmp_path):
    """A pooled market (HKSG) holds lines of two homes. Home A is shut on Wednesday 2025-07-09
    while home B trades. N2, an A line, prints 3x on Tuesday the 8th and is back on Thursday the
    10th, its home's next session: a bad print, masked. A store run each night must not seal the
    8th once the pooled calendar's next session (B's 9th) is known but A's is not, or it seals the
    print and restates it the night after, which a store built empty later never does (Gemini
    final P1-2, 5OQ.SI 2024-06-14, 1707.HK 2021-02-11)."""
    a = ["N1", "N2", "N3", "N4", "N5", "GOOG", "GOOGL"]
    for sym in [*a, "N6"]:
        path = yf.CACHE / "prices" / f"{sym}.parquet"
        bars = pd.read_parquet(path)
        if sym == "N2":
            bars.loc[bars["date"] == pd.Timestamp("2025-07-08"), ["close", "adj_close"]] *= 3
        write_atomic(path, bars[~(bars["date"] == pd.Timestamp("2025-07-09"))] if sym in a else bars)
    listings = market.universe().assign(home=lambda d: np.where(d["symbol"].isin(a), "A", "B"))
    m = dataclasses.replace(market, universe=lambda asof=None: listings)
    for n in pd.bdate_range("2025-06-30", "2025-07-18"):
        pipeline.build(m, asof=n, root=tmp_path / "seeded")
    pipeline.build(m, asof=pd.Timestamp("2025-07-18"), root=tmp_path / "empty")
    e, s = _held(tmp_path / "empty"), _held(tmp_path / "seeded")
    pd.testing.assert_frame_equal(s[0], e[0])
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / "seeded"), restated(tmp_path / "empty"))
    assert s[3] == e[3]
    n2 = e[0].set_index(["date", "symbol"]).loc[(pd.Timestamp("2025-07-08"), "N2")]
    assert "T" in n2["flags"] and np.isnan(n2["ret"])


def test_nothing_from_a_junes_last_session_seals_or_forms_before_its_vintage_completes(market, tmp_path):
    """June 2025's vintage completes on July 8 and, unlike 2024's, gives GOOG and GOOGL one set of
    statements, so one firm. A store run each night must not seal June 30 on, whose ME counts a
    firm once by June 2025's classes, nor freeze any formation of those days, daily PRIOR and STREV
    included, with 2024's map before then: it holds them until the vintage completes, as a store
    built empty after it does (Gemini final P1-1, GPT P1-E)."""
    import shutil
    folder = yf.CACHE / "fundamentals" / "US"
    shutil.copytree(folder / "2026", folder / "2024")
    write_atomic(folder / "2024" / yf.COMPLETE, b"14 symbols answered, completed 2024-07-01 12:00\n")
    googl = pd.read_parquet(folder / "2024" / "GOOGL.parquet")
    write_atomic(folder / "2024" / "GOOGL.parquet", googl.assign(value=googl["value"] * 1.01))
    (folder / "2026").rename(folder / "2025")
    write_atomic(folder / "2025" / yf.COMPLETE, b"14 symbols answered, completed 2025-07-08 12:00\n")
    for n in pd.bdate_range("2025-06-23", "2025-07-10"):
        pipeline.build(market, asof=n, root=tmp_path / "seeded")
        if n == pd.Timestamp("2025-07-07"):
            assert ledger.load(tmp_path / "seeded", "US").fetched_at.index.max() == pd.Timestamp("2025-06-27")
    pipeline.build(market, asof=pd.Timestamp("2025-07-10"), root=tmp_path / "empty")
    e, s = _held(tmp_path / "empty"), _held(tmp_path / "seeded")
    pd.testing.assert_frame_equal(s[0], e[0])
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / "seeded"), restated(tmp_path / "empty"))
    pd.testing.assert_frame_equal(s[1].reset_index(drop=True), e[1].reset_index(drop=True))
    pd.testing.assert_frame_equal(s[2], e[2])
    assert s[3] == e[3]


def test_a_bar_two_nights_late_restates_the_day_before_it_alike_in_a_seeded_and_an_empty_store(market, tmp_path):
    """N3 prints 3x on August 4, 2025, and its August 5 bar, which takes the print back, is missing
    from the fetch of August 6, the night that seals August 4; the fetch of August 7 adds it and the
    cache dates it then (yf.fetch_prices). A store run each night publishes August 4 with the print
    and logs the mask on the 7th; one built empty on the 7th reads only what each night's run had,
    so it holds the same ledger, restatements, formations and published lines, corrections too
    (GPT 6e P1.1: 3.9997% against 0.5808%)."""
    path = yf.CACHE / "prices" / "N3.parquet"
    bars = pd.read_parquet(path).assign(seen=pd.NaT)
    d, late = pd.Timestamp("2025-08-04"), pd.Timestamp("2025-08-05")
    bars.loc[bars["date"] == d, ["close", "adj_close"]] *= 3
    bars.loc[bars["date"] == late, "seen"] = pd.Timestamp("2025-08-07")
    write_atomic(path, bars[bars["date"] != late])
    pipeline.build(market, asof=pd.Timestamp("2025-08-06"), root=tmp_path / "seeded")
    write_atomic(path, bars)
    for name in ("seeded", "empty"):
        pipeline.build(market, asof=pd.Timestamp("2025-08-07"), root=tmp_path / name)
    e, s = _held(tmp_path / "empty"), _held(tmp_path / "seeded")
    pd.testing.assert_frame_equal(s[0], e[0])
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / "seeded"), restated(tmp_path / "empty"))
    pd.testing.assert_frame_equal(s[2], e[2])
    assert s[3] == e[3]
    fixes = lambda root: pd.read_csv(root / "output" / "US" / "corrections.csv", dtype=str)
    pd.testing.assert_frame_equal(fixes(tmp_path / "seeded"), fixes(tmp_path / "empty"))
    rs = restated(tmp_path / "empty")
    assert ((rs["symbol"] == "N3") & (rs["date"] == d) & (rs["detected_on"] == pd.Timestamp("2025-08-07"))).any()


def test_a_session_whose_bars_came_late_is_sealed_from_the_night_they_came(market, tmp_path, monkeypatch):
    """Yahoo's July 31 bars reached the cache only on August 4 (the fetch dates them then): July 30
    could not seal before August 4, so that is its own night, and its row reads the RF August 4's
    run read, not August 1's."""
    from factors import cache
    monkeypatch.setattr(cache, "VINTAGES", tmp_path / "vintages")
    for day in ("20250801", "20250804"):
        (tmp_path / "vintages" / "kf" / day).mkdir(parents=True)
        (tmp_path / "vintages" / "kf" / day / "rf.csv").write_text(day)
    rf = lambda days, asof=None: pd.Series(0.0002 if cache.dated(cache.VINTAGES / "kf", "rf.csv", asof).parent.name >= "20250804" else 0.0001, index=days)
    monkeypatch.setattr(kf, "us_rf", rf)
    for p in sorted((yf.CACHE / "prices").glob("*.parquet")):
        bars = pd.read_parquet(p).assign(seen=pd.NaT)
        bars.loc[bars["date"] == pd.Timestamp("2025-07-31"), "seen"] = pd.Timestamp("2025-08-04")
        write_atomic(p, bars)
    pipeline.build(dataclasses.replace(market, local_rf=rf), asof=pd.Timestamp("2025-08-05"), root=tmp_path)
    assert _held(tmp_path)[3]["US_factors_vw_daily.csv"]["20250730"].endswith("0.0200")


def _june2025(completed: str = "2025-07-08") -> None:
    """June 2025's statements vintage, the first, completed on `completed`."""
    folder = yf.CACHE / "fundamentals" / "US"
    (folder / "2026").rename(folder / "2025")
    write_atomic(folder / "2025" / yf.COMPLETE, f"14 symbols answered, completed {completed} 12:00\n".encode())


def test_a_night_held_by_an_incomplete_june_vintage_says_so_once_its_work_is_saved(market, tmp_path):
    """While June 2025's vintage is incomplete, a night seals and publishes what it can and leaves
    held.txt in the store, which the job reads after it saved the store and published, to fail the
    run each night the market is held, so the owner hears of it (GPT 6e P0.1, Gemini 6e P0-2)."""
    _june2025()
    root = tmp_path / "store"
    pipeline.build(market, asof=pd.Timestamp("2025-07-03"), root=root)
    held = ledger.store(root, "US") / "held.txt"
    assert held.exists() and "2025" in held.read_text()
    pipeline.build(market, asof=pd.Timestamp("2025-07-08"), root=root)
    assert not held.exists()


def test_another_market_reads_no_us_cap_row_the_us_june_hold_kept_back(market, tmp_path):
    """The US built its first night on July 10, 2025, with June 2025's vintage completed on July 8:
    its days from June 30 were held until then, so July 8 is their own night, and their cap rows'.
    Another market's run before the US run of July 8 reads the US cap only through June 27, and the
    one after reads June 30's too (GPT 6e P1.3)."""
    _june2025()
    root = tmp_path / "store"
    pipeline.build(market, asof=pd.Timestamp("2025-07-10"), root=root)
    cap = pd.read_csv(pipeline.vwc_path(root), index_col="date")["fetched_at"]
    assert cap["2025-06-27"] == "2025-07-01" and cap["2025-06-30"] == cap["2025-07-03"] == "2025-07-08" and cap["2025-07-07"] == "2025-07-09"
    read = lambda night: pipeline._cap(MARKETS["JP"], root, None, None, None, night, pipeline.run_at("JP", night)).index.max()
    assert read(pd.Timestamp("2025-07-08")) == pd.Timestamp("2025-06-27")
    assert read(pd.Timestamp("2025-07-09")) >= pd.Timestamp("2025-06-30")


def test_a_run_on_a_weekend_is_the_next_weekdays_night(market, tmp_path):
    """June 26 is a Saturday in 2027. A run on a weekend keeps Friday's bars, as Monday's run does,
    so it is Monday's night: an event on Friday's bar (THIN's tenth stale close) is known on its
    own night, never dated after it, and a store run on Friday, Saturday and Monday holds what one
    built empty on Monday holds (Gemini 6e P1-3)."""
    days = DAYS[(DAYS >= "2025-05-01") & (DAYS <= "2025-08-29")]
    close = 30.0 * np.exp(np.cumsum(np.random.default_rng(9).normal(0, 0.02, len(days))))
    run = (days >= "2025-06-30") & (days <= "2025-07-11")  # ten sessions, the tenth on Friday the 11th
    close[run] = close[np.argmax(run)]
    write_atomic(yf.CACHE / "prices" / "THIN.parquet", pd.DataFrame({"date": days, "close": close, "adj_close": close, "splits": 0.0,
                                                                     "volume": np.where(run, 0.0, 5e5)}))
    write_atomic(yf.CACHE / "shares" / "THIN.parquet", _shares(("2019-06-03", 2e9)))
    write_atomic(yf.CACHE / "fundamentals" / "US" / "2026" / "THIN.parquet", _statements(np.random.default_rng(10), 6e10))
    listings = market.universe()
    m = dataclasses.replace(market, universe=lambda asof=None: pd.concat(
        [listings, listings[listings["symbol"] == "N1"].assign(symbol="THIN", name="Thin Corp. Common Stock")]))
    for n in ("2025-07-11", "2025-07-12", "2025-07-14"):
        pipeline.build(m, asof=pd.Timestamp(n), root=tmp_path / "seeded")
        rs = ledger.restatements(tmp_path / "seeded", "US")
        assert (rs["detected_on"] <= pd.offsets.BDay().rollforward(pd.Timestamp(n))).all()
    pipeline.build(m, asof=pd.Timestamp("2025-07-14"), root=tmp_path / "empty")
    e, s = _held(tmp_path / "empty"), _held(tmp_path / "seeded")
    pd.testing.assert_frame_equal(s[0], e[0])
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / "seeded"), restated(tmp_path / "empty"))
    pd.testing.assert_frame_equal(s[2], e[2])
    assert s[3] == e[3]


def _same(tmp_path, a="seeded", b="empty"):
    """Two stores hold the same ledger, restatements, formations, published lines and corrections."""
    x, y = _held(tmp_path / a), _held(tmp_path / b)
    pd.testing.assert_frame_equal(x[0], y[0], obj="ledger")
    restated = lambda root: ledger.restatements(root, "US").sort_values(["detected_on", "date", "symbol", "field"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(restated(tmp_path / a), restated(tmp_path / b), obj="restatements")
    pd.testing.assert_frame_equal(x[1].reset_index(drop=True), y[1].reset_index(drop=True), obj="formations")
    pd.testing.assert_frame_equal(x[2], y[2], obj="memberships")
    assert x[3] == y[3]
    # the corrections standing on each published cell (a store that ran earlier logged some sooner)
    fixes = lambda root: (pd.read_csv(p, dtype=str).drop_duplicates(["file", "date", "factor"], keep="last").drop(columns="detected_on")
                          .sort_values(["file", "date", "factor"]).reset_index(drop=True)
                          if (p := root / "output" / "US" / "corrections.csv").exists() else None)
    assert (fixes(tmp_path / a) is None) == (fixes(tmp_path / b) is None)
    if fixes(tmp_path / a) is not None:
        pd.testing.assert_frame_equal(fixes(tmp_path / a), fixes(tmp_path / b), obj="corrections")
    return x


def _live(market, copies):
    """The market with the listing copies a night's run has: those dated by it."""
    today = {"night": None}
    m = dataclasses.replace(market, universe=lambda asof=None: copies[copies["asof"] <= today["night"]])
    return lambda root, n: today.update(night=pd.Timestamp(n)) or pipeline.build(m, asof=pd.Timestamp(n), root=root)


def _takeover(ticker, bars, night):
    """What the fetch of `night` does when Yahoo serves another history under a cached ticker:
    the file as it stood goes aside, and the ticker holds Yahoo's bars (yf.fetch_prices)."""
    path = yf.CACHE / "prices" / f"{ticker}.parquet"
    write_atomic(yf.CACHE / "prices" / yf.REPLACED / f"{ticker}@{pd.Timestamp(night):%Y%m%d}.parquet", pd.read_parquet(path))
    write_atomic(path, bars)


def _no_twice(members):
    assert not members.duplicated(["formation", "sort", "symbol"]).any()


def test_a_successor_moving_onto_a_vacated_ticker_never_takes_the_earlier_issuers_holdings(market, tmp_path):
    """N3 delists on July 8, 2025, and N4's issuer moves onto the vacated N3 on July 21: Yahoo
    serves N4's history under N3. The earlier issuer keeps its id and its sealed days and leaves
    its frozen June portfolios as a delisting does; the successor keeps N4's id, so its returns
    reach only its own holdings, and a store run each night holds what one built empty after
    holds (GPT 6e P1.2: HML 0.1755% against 1.0713%)."""
    _june2025("2025-07-01")  # June 2025's vintage, fetched while N3 was the earlier issuer's
    full = market.universe()
    base = full[full["asof"] == full["asof"].min()]
    gone = base[base["symbol"] != "N3"].assign(asof=pd.Timestamp("2025-07-08"))
    moved = gone[gone["symbol"] != "N4"].pipe(lambda d: pd.concat([d, base[base["symbol"] == "N4"].assign(symbol="N3")])).assign(asof=pd.Timestamp("2025-07-21"))
    night = _live(market, pd.concat([base, gone, moved], ignore_index=True))
    n3, n4 = (pd.read_parquet(yf.CACHE / "prices" / f"{s}.parquet") for s in ("N3", "N4"))
    write_atomic(yf.CACHE / "prices" / "N3.parquet", n3[n3["date"] < "2025-07-08"])  # the earlier issuer's last bars
    for n in ("2025-07-07", "2025-07-09"):
        night(tmp_path / "seeded", n)
    _takeover("N3", n4, "2025-07-21")
    sh = pd.read_parquet(yf.CACHE / "shares" / "N3.parquet")
    write_atomic(yf.CACHE / "shares" / "N3.parquet", pd.concat([sh, _shares(("2025-07-22", 4.08e8)).tail(1)]))  # its reports, append-only
    for n in ("2025-07-22", "2025-07-24"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-07-24")
    held = _same(tmp_path)
    _no_twice(held[2])
    rows = held[0].set_index(["date", "symbol"])
    assert rows.xs("N3", level="symbol")["ret"].last_valid_index() < pd.Timestamp("2025-07-08")  # the earlier issuer retires
    assert rows.loc[(pd.Timestamp("2025-07-22"), "N4"), "ret"] == pytest.approx(n4.set_index("date")["adj_close"].pct_change()["2025-07-22"])


def _recycle(market, tmp_path, *, move: bool, gap: bool = True):
    """N2's issuer delists on August 15, 2025 (a copy of August 18 drops it), and on October 8 N2
    lists another issuer: N3's, which moves onto it with N3's name (`move`), or an IPO under a new
    name. Without a gap the copies list N2 throughout and only its name changes. Yahoo serves the
    later issuer's history under N2 from that night; N3's own file keeps its bars."""
    _june2025("2025-07-01")
    full = market.universe()
    base = full[full["asof"] == full["asof"].min()]
    copies = [base]
    if gap:
        copies.append(base[base["symbol"] != "N2"].assign(asof=pd.Timestamp("2025-08-18")))
    later = base[~base["symbol"].isin(["N2", "N3"] if move else ["N2"])]
    takes = base[base["symbol"] == ("N3" if move else "N2")].assign(symbol="N2")
    if not move:
        takes = takes.assign(name="Brand New Holdings Inc. Common Stock")
    copies.append(pd.concat([later, takes]).assign(asof=pd.Timestamp("2025-10-08")))
    night = _live(market, pd.concat(copies, ignore_index=True))
    n2, n3 = (pd.read_parquet(yf.CACHE / "prices" / f"{s}.parquet") for s in ("N2", "N3"))
    if move:
        (yf.CACHE / "fundamentals" / "US" / "2025" / "N3.parquet").unlink()  # no statements: the exact name ties the move
        newco = n3.assign(close=n3["close"].where(n3["date"] < "2025-10-09", n3["close"] * 1.5),
                          adj_close=n3["adj_close"].where(n3["date"] < "2025-10-09", n3["adj_close"] * 1.5))
        write_atomic(yf.CACHE / "prices" / "N3.parquet", newco[newco["date"] < "2025-10-08"])
    else:
        newco = n2[n2["date"] >= "2025-10-08"].assign(close=20.0, adj_close=20.0)
        newco.loc[newco["date"] >= "2025-10-09", ["close", "adj_close"]] = 30.0
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] <= "2025-08-15"])
    for n in ("2025-07-03", "2025-08-25", "2025-10-07"):
        night(tmp_path / "seeded", n)
    _takeover("N2", newco, "2025-10-08")
    sh = pd.read_parquet(yf.CACHE / "shares" / "N2.parquet")
    write_atomic(yf.CACHE / "shares" / "N2.parquet", pd.concat([sh, pd.DataFrame({"date": [pd.Timestamp("2025-10-08")], "shares": [1e7]})]))
    for n in ("2025-10-08", "2025-10-13"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-10-13")
    return _same(tmp_path)


def test_a_move_onto_a_recycled_ticker_restates_nothing_of_the_earlier_issuer(market, tmp_path):
    """N3's issuer moves onto N2, recycled after N2's issuer delisted: Yahoo replaces N2's history
    with N3's. The earlier issuer's sealed days are not restated to the successor's returns, no
    correction rewrites its published rows, no frozen formation holds N2 twice, its June slot does
    not take the successor's +50% day, and a store run each night holds what one built empty after
    holds (Gemini 6e P0-4: 4,858 restatements, 362 corrections, HML -2.62% against +0.46%)."""
    held = _recycle(market, tmp_path, move=True)
    _no_twice(held[2])
    rs = ledger.restatements(tmp_path / "seeded", "US")
    assert rs[(rs["symbol"] == "N2") & (rs["date"] <= "2025-08-15")].empty
    rows = held[0].set_index(["date", "symbol"])
    assert rows.xs("N2", level="symbol")["ret"].last_valid_index() <= pd.Timestamp("2025-08-15")  # the earlier issuer retires
    assert rows.loc[(pd.Timestamp("2025-10-09"), "N3"), "ret"] == pytest.approx(0.5, abs=0.1)  # the successor's day, under its own id


@pytest.mark.parametrize("gap", [True, False])
def test_an_ipo_onto_a_recycled_ticker_is_another_issuer(market, tmp_path, gap):
    """A new issuer lists under N2 on October 8 after N2's issuer delisted, after a gap or with only
    its name changed between two copies, and Yahoo's N2 history is its own from then. It is a new
    issuer: it inherits neither the earlier one's returns (no momentum on its second day) nor its
    share counts nor its frozen holdings, and a store run each night holds what one built empty
    after holds (Gemini 6e P0-4: HML +3.08% against -0.44%)."""
    held = _recycle(market, tmp_path, move=False, gap=gap)
    _no_twice(held[2])
    members = held[2]
    assert not ((members["symbol"] == "N2@20251008") & (members["sort"] == "PRIOR")).any()
    me = held[0].set_index(["date", "symbol"])["me"]
    assert me[(pd.Timestamp("2025-10-09"), "N2@20251008")] == pytest.approx(30.0 * 1e7)


def test_a_mid_year_exact_name_move_keeps_its_statements_and_its_firm(market, tmp_path):
    """N3 moves to N3B on October 8, 2025, under its exact listing name, after June 2025's vintage
    was fetched under N3; GOOGL moves to GOOGX the same way. The issuer keeps its id, finds its
    statements under its earlier ticker, so HML_DEVIL keeps it after the move and GOOG and GOOGL
    stay one firm, and a store run each night holds what one built empty after holds (Gemini 6e
    P0-3)."""
    _june2025("2025-07-01")
    move = pd.Timestamp("2025-10-08")
    full = market.universe()
    base = full[full["asof"] == full["asof"].min()]
    after = base.assign(asof=move, symbol=base["symbol"].replace({"N3": "N3B", "GOOGL": "GOOGX"}))
    for old, new in (("N3", "N3B"), ("GOOGL", "GOOGX")):
        for kind in ("prices", "shares"):
            bars = pd.read_parquet(yf.CACHE / kind / f"{old}.parquet")
            write_atomic(yf.CACHE / kind / f"{new}.parquet", bars)
            write_atomic(yf.CACHE / kind / f"{old}.parquet", bars[bars["date"] < move])
    night = _live(market, pd.concat([base, after], ignore_index=True))
    for n in pd.bdate_range("2025-09-29", "2025-11-05"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-11-05")
    held = _same(tmp_path)
    devil = held[2][(held[2]["sort"] == "DEVIL") & (held[2]["formation"] == "2025-10-31")]
    assert "N3" in set(devil["symbol"])
    goog = held[2][(held[2]["formation"] == "2025-10-31") & held[2]["symbol"].isin(["GOOG", "GOOGL"])]
    assert set(goog["firm"]) == {"GOOG"}


def test_a_moved_ticker_masks_what_the_new_one_masks(market, tmp_path):
    """N3 printed 1.25x on August 4, 2025; Yahoo's history moved to N3B on August 7 has 3x there,
    a bad print it masks. The issuer's day is masked in a store run each night as in one built
    empty, never the earlier ticker's unmasked return under the mask's flag (GPT 6e P1.2)."""
    d, move = pd.Timestamp("2025-08-04"), pd.Timestamp("2025-08-07")
    bars = pd.read_parquet(yf.CACHE / "prices" / "N3.parquet")
    print_, real = bars.copy(), bars.copy()
    print_.loc[print_["date"] == d, ["close", "adj_close"]] *= 1.25
    real.loc[real["date"] == d, ["close", "adj_close"]] *= 3
    write_atomic(yf.CACHE / "prices" / "N3.parquet", print_)
    full = market.universe()
    base = full[full["asof"] == full.loc[full["asof"] < move, "asof"].max()]
    night = _live(market, pd.concat([full[full["asof"] < move], base.assign(asof=move, symbol=base["symbol"].replace({"N3": "N3B"}))], ignore_index=True))
    night(tmp_path / "seeded", "2025-08-06")
    write_atomic(yf.CACHE / "prices" / "N3B.parquet", real)
    for root in ("seeded", "empty"):
        night(tmp_path / root, move)
    for root in ("seeded", "empty"):
        view = ledger.load(tmp_path / root, "US")
        assert view.flags.loc[(d, "N3")] == "T" and np.isnan(view.ret.loc[d, "N3"]), root


def test_an_me_a_later_night_finds_unknown_or_counted_under_another_class_is_restated_to_none(tmp_path):
    """A stale run found on its tenth close makes its repeats' ME unknown, and a firm whose class
    changes leaves the ME on the class that now carries it: the ME sealed before goes, or the
    firm is counted twice. A symbol tonight simply lacks still restates nothing."""
    nan = np.nan
    days = pd.bdate_range("2025-07-01", periods=5)
    ledger.seal(tmp_path, "US", _frames({"S": [0.0] * 3 + [nan] * 2, "A": [0.01] * 3 + [nan] * 2, "B": [0.01] * 3 + [nan] * 2, "G": [0.0] * 3 + [nan] * 2},
                                        {"S": [50.0] * 3 + [nan] * 2, "A": [90.0] * 3 + [nan] * 2, "B": [nan] * 5, "G": [7.0] * 3 + [nan] * 2}, {"B": [16] * 3 + [0] * 2}),
                days[2], days[3])
    ledger.seal(tmp_path, "US", _frames({"S": [0.0, nan, nan, nan, nan], "A": [0.01] * 4 + [nan], "B": [0.01] * 4 + [nan]},
                                        {"S": [50.0] + [nan] * 4, "A": [nan] * 5, "B": [90.0] * 4 + [nan]},
                                        {"S": [0, 8, 8, 8, 0], "A": [16] * 4 + [0]}),
                days[3], days[4])
    view = ledger.load(tmp_path, "US")
    assert view.me.loc[days[:3], "S"].notna().tolist() == [True, False, False]
    assert view.me.loc[days[:3], "A"].isna().all() and (view.me.loc[days[:3], "B"] == 90.0).all()
    assert (view.me.loc[days[:3], "G"] == 7.0).all()


def test_a_failed_me_check_and_a_night_before_the_first_formation_still_build(market, tmp_path):
    """The ME check reads live quotes (Korea's from Naver, unthrottled) and only reports: one that
    fails is noted in coverage.md, not fatal before the store is saved and published. A replay of
    a night before the first formation has nothing frozen and builds (Gemini final P2)."""
    def broken(*a):
        raise ConnectionError("rate limited")
    pipeline.build(dataclasses.replace(market, me_check=broken), root=tmp_path / "full")
    assert "ME check failed" in (ledger.store(tmp_path / "full", "US") / "coverage.md").read_text()
    pipeline.build(market, asof=pd.Timestamp("2024-06-17"), root=tmp_path / "early")
    assert ledger.formed(tmp_path / "early", "US").empty


def test_a_replay_asks_no_live_quote(market, tmp_path):
    """The coverage check against today's quotes runs only on tonight's build: a replay must not
    fetch quotes, or write tonight's snapshot into the cache it replays from (Gemini P1-D)."""
    def live(*a):
        raise AssertionError("a replay asked for live quotes")
    pipeline.build(dataclasses.replace(market, me_check=live), asof=pd.Timestamp("2025-08-14"), root=tmp_path)


def test_the_published_coverage_names_no_stock_and_the_store_keeps_the_details(market, tmp_path):
    """Yahoo's terms forbid redistributing per-stock data: the coverage report published beside
    the CSVs holds counts only, and the private store keeps the one that names stocks."""
    import re
    pipeline.build(market, asof=pd.Timestamp("2025-10-01"), root=tmp_path)
    public = (tmp_path / "output" / "US" / "coverage.md").read_text()
    private = (ledger.store(tmp_path, "US") / "coverage.md").read_text()
    names = set(market.universe()["symbol"])
    assert {w for w in re.findall(r"[A-Z][A-Z0-9.]*", private)} & names >= {"GOOG", "GOOGL"}
    assert not {w for w in re.findall(r"[A-Z][A-Z0-9.]*", public)} & names
    assert "| formation | listed by June |" in public


def _answer(monkeypatch, frames: dict):
    """Yahoo answering yf.download with `frames` (symbol -> bars), no pause."""
    from test_fetch import _yahoo
    monkeypatch.setattr(yf, "_download", lambda symbols, start: _yahoo({s: f[f["date"] >= pd.Timestamp(start)] for s, f in frames.items() if s in symbols})
                        if any(s in frames for s in symbols) else pd.DataFrame())
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)


def _on_time(since: str) -> None:
    """Every cached bar from `since` on first held the night after its session, as a fetch each
    night stamps it."""
    for p in sorted((yf.CACHE / "prices").glob("*.parquet")):
        bars = pd.read_parquet(p)
        later = bars["date"] >= pd.Timestamp(since)
        write_atomic(p, bars.assign(seen=pd.Series(pd.NaT, index=bars.index, dtype="datetime64[ns]").mask(later, bars["date"] + pd.offsets.BDay(1))))


def _listed(market, symbol, name, day):
    """The market with `symbol` listed from the copy of `day` on."""
    listings = market.universe()
    row = listings[listings["symbol"] == "N1"].assign(symbol=symbol, name=name, asof=pd.Timestamp(day))
    return dataclasses.replace(market, universe=lambda asof=None: pd.concat([listings, row], ignore_index=True))


def test_a_new_symbol_never_makes_the_rest_of_the_market_late(market, tmp_path, monkeypatch):
    """Every bar since August 1 reached the cache on its night, except August 5's, which came two
    nights late and takes back N3's 3x print of August 4. On August 11 a fetch first holds an IPO's
    file, its history included. A new file never moves the night a session arrived, so a store run
    each night holds what one built empty holds, and the night replays only the new symbol, not
    every stock of the market (Gemini 6f P0-1: 345 bp apart, and every stock replayed)."""
    _june2025("2025-07-01")
    _on_time("2025-08-01")
    path = yf.CACHE / "prices" / "N3.parquet"
    bars = pd.read_parquet(path)
    bars.loc[bars["date"] == "2025-08-04", ["close", "adj_close"]] *= 3
    write_atomic(path, bars)
    for p in sorted((yf.CACHE / "prices").glob("*.parquet")):
        b = pd.read_parquet(p)
        write_atomic(p, b.assign(seen=b["seen"].mask(b["date"] == "2025-08-05", pd.Timestamp("2025-08-07"))))
    for n in ("2025-08-06", "2025-08-07"):
        pipeline.build(market, asof=pd.Timestamp(n), root=tmp_path / "seeded")
    ipo = pd.read_parquet(yf.CACHE / "prices" / "N1.parquet").drop(columns="seen")
    ipo = ipo[(ipo["date"] >= "2025-07-01") & (ipo["date"] <= "2025-08-08")].assign(close=lambda d: d["close"] * 2, adj_close=lambda d: d["adj_close"] * 2)
    _answer(monkeypatch, {"NEW1": ipo})
    yf.fetch_prices(["NEW1"], through=pd.Timestamp("2025-08-08"), pause=0, night=pd.Timestamp("2025-08-11"))
    write_atomic(yf.CACHE / "shares" / "NEW1.parquet", _shares(("2025-07-01", 1e7)))
    m = _listed(market, "NEW1", "Newone Holdings Inc. Common Stock", "2025-08-11")
    calls = []
    frames = pipeline._frames
    monkeypatch.setattr(pipeline, "_frames", lambda *a, **k: calls.append(sorted(set(a[1]["symbol"]))) or frames(*a, **k))
    pipeline.build(m, asof=pd.Timestamp("2025-08-11"), root=tmp_path / "seeded")
    assert len(calls) <= 2 and all(c == ["NEW1"] for c in calls[1:]), calls
    pipeline.build(m, asof=pd.Timestamp("2025-08-11"), root=tmp_path / "empty")
    _same(tmp_path)
    assert ledger.load(tmp_path / "empty", "US").flags.get((pd.Timestamp("2025-08-04"), "N3")) == "T"


def test_a_price_file_the_cache_lost_changes_no_published_row(market, tmp_path, monkeypatch):
    """N3's August 5 bar, which takes back its 3x print of August 4, first reached the cache on
    August 7. The Actions cache then loses N3's file and the August 8 fetch refetches it whole: the
    store's record of each bar's first night (yf.stamps) keeps August 5 dated the 7th, so a store
    run each night and one built empty hold the same rows (GPT 6f P1.4: 3.9997% against 0.5808%)."""
    path = yf.CACHE / "prices" / "N3.parquet"
    bars = pd.read_parquet(path).assign(volume=100.0)
    d, late = pd.Timestamp("2025-08-04"), pd.Timestamp("2025-08-05")
    bars.loc[bars["date"] == d, ["close", "adj_close"]] *= 3
    write_atomic(path, bars[bars["date"] < late])
    pipeline.build(market, asof=pd.Timestamp("2025-08-06"), root=tmp_path / "seeded")
    _answer(monkeypatch, {"N3": bars[bars["date"] <= "2025-08-06"]})
    yf.fetch_prices(["N3"], pd.Timestamp("2025-08-06"), pause=0, night=pd.Timestamp("2025-08-07"), market="US")
    pipeline.build(market, asof=pd.Timestamp("2025-08-07"), root=tmp_path / "seeded")
    path.unlink()
    _answer(monkeypatch, {"N3": bars[bars["date"] <= "2025-08-07"]})
    yf.fetch_prices(["N3"], pd.Timestamp("2025-08-07"), pause=0, night=pd.Timestamp("2025-08-08"), market="US")
    assert pd.read_parquet(path).set_index("date").loc[late, "seen"] == pd.Timestamp("2025-08-07")
    for root in ("seeded", "empty"):
        pipeline.build(market, asof=pd.Timestamp("2025-08-08"), root=tmp_path / root)
    _same(tmp_path)


def _move(market, day="2025-08-07"):
    """N3 moves to N3X in the copy of `day`."""
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()")
    return _live(market, pd.concat([base, base.assign(asof=pd.Timestamp(day), symbol=base["symbol"].replace({"N3": "N3X"}))], ignore_index=True))


def test_a_move_before_the_new_tickers_file_exists_keeps_reading_the_old_one(market, tmp_path):
    """The copy of August 7 moves N3 to N3X, and the cache has no N3X file yet: the issuer's bars
    are still N3's file, so its August 5 return stands, in a store run each night as in one built
    empty (GPT 6f P1.1: none, and August 4's row 0.6652% against 0.5808%)."""
    night = _move(market)
    bars = pd.read_parquet(yf.CACHE / "prices" / "N3.parquet")
    write_atomic(yf.CACHE / "prices" / "N3.parquet", bars[bars["date"] < "2025-08-07"])
    night(tmp_path / "seeded", "2025-08-06")
    for root in ("seeded", "empty"):
        night(tmp_path / root, "2025-08-07")
    held = _same(tmp_path)
    assert held[0].set_index(["date", "symbol"])["ret"].notna()[(pd.Timestamp("2025-08-05"), "N3")]


def test_a_moved_tickers_first_file_restates_what_the_old_one_sealed(market, tmp_path, monkeypatch):
    """N3 printed 1.25x on August 4; the copy of August 7 moves it to N3X, and that night's fetch
    first holds N3X's file, whose history has 3x there. A replay of an earlier night reads the old
    ticker's file, as that night's run did, and the new file's history restates it from August 7,
    so a store run each night and one built empty agree (GPT 6f P1.1: 1.0820% against 0.5808%)."""
    night = _move(market)
    bars = pd.read_parquet(yf.CACHE / "prices" / "N3.parquet")
    first, revised = bars.copy(), bars.copy()
    first.loc[first["date"] == "2025-08-04", ["close", "adj_close"]] *= 1.25
    revised.loc[revised["date"] == "2025-08-04", ["close", "adj_close"]] *= 3
    write_atomic(yf.CACHE / "prices" / "N3.parquet", first[first["date"] < "2025-08-07"])
    night(tmp_path / "seeded", "2025-08-06")
    _answer(monkeypatch, {"N3X": revised[revised["date"] <= "2025-08-06"].assign(volume=100.0)})
    yf.fetch_prices(["N3X"], pd.Timestamp("2025-08-06"), pause=0, night=pd.Timestamp("2025-08-07"))
    for root in ("seeded", "empty"):
        night(tmp_path / root, "2025-08-07")
    _same(tmp_path)


def test_an_older_june_left_incomplete_holds_the_market_after_a_later_june_completes(market, tmp_path):
    """June 2026's vintage never completed; June 2027's completed on July 2, 2027. The market stays
    held at June 2026: held.txt stays, so the job keeps failing, nothing from June 2026's last
    session seals, and the US cap stops there too (GPT 6f P0.3, Gemini 6f P1-2: the next June
    released the hold, the cap and the ledger while the rows froze)."""
    import shutil
    _june2025("2025-07-01")
    fund = yf.CACHE / "fundamentals" / "US"
    shutil.copytree(fund / "2025", fund / "2026")
    (fund / "2026" / yf.COMPLETE).unlink()
    shutil.copytree(fund / "2025", fund / "2027")
    write_atomic(fund / "2027" / yf.COMPLETE, b"completed 2027-07-02 12:00\n")
    days = pd.bdate_range("2026-02-02", "2027-07-07")
    for p in (yf.CACHE / "prices").glob("*.parquet"):
        old = pd.read_parquet(p)
        if old["date"].max() < pd.Timestamp("2026-01-30"):
            continue
        grow = 1.0007 ** np.arange(1, len(days) + 1)
        end = old.iloc[-1]
        write_atomic(p, pd.concat([old, pd.DataFrame({"date": days, "close": end["close"] * grow, "adj_close": end["adj_close"] * grow,
                                                      "splits": 0.0})], ignore_index=True))
    root = tmp_path / "store"
    for n in ("2027-06-28", "2027-07-06"):
        pipeline.build(market, asof=pd.Timestamp(n), root=root)
        hold = ledger.store(root, "US") / "held.txt"
        assert hold.exists() and "2026" in hold.read_text(), n
        assert ledger.load(root, "US").ret.index.max() < pd.Timestamp("2026-06-30")
        assert pd.read_csv(pipeline.vwc_path(root))["date"].max() < "2026-06-30"


def test_a_late_fx_bar_moves_the_day_it_dates_to_the_night_it_came(taiwan, monkeypatch, tmp_path):
    """TWD=X's bars from July 31 first reached the cache on August 6: July 30, whose end-of-day
    rate is July 31's bar, could not seal before August 6, so that is its own night, and its row
    reads the RF August 6's run read (GPT 6f P1.6: 0.0100%, the RF of August 1)."""
    from factors import cache
    path = yf.CACHE / "prices" / "TWD=X.parquet"
    fx = pd.read_parquet(path).assign(seen=pd.NaT)
    fx.loc[(fx["date"] >= "2025-07-31") & (fx["date"] < "2025-08-06"), "seen"] = pd.Timestamp("2025-08-06")
    write_atomic(path, fx.astype({"seen": "datetime64[ns]"}))
    monkeypatch.setattr(cache, "VINTAGES", tmp_path / "vintages")
    for day in ("20250801", "20250806"):
        write_atomic(cache.VINTAGES / "kf" / day / "rf.csv", day.encode())
    rates = lambda days, asof=None: pd.Series(0.0002 if cache.dated(cache.VINTAGES / "kf", "rf.csv", asof).parent.name == "20250806" else 0.0001, index=days)
    monkeypatch.setattr(kf, "us_rf", rates)
    tw = dataclasses.replace(taiwan, local_rf=rates)
    for n in ("2025-08-05", "2025-08-06"):
        pipeline.build(tw, asof=pd.Timestamp(n), root=tmp_path / "store")
    rows = output._rows(tmp_path / "store" / "output" / "TW" / "TW_factors_vw_daily.csv")[1]
    assert rows["20250730"].endswith("0.0200")


def test_statements_fetched_before_a_ticker_changed_hands_stay_the_earlier_issuers(market, monkeypatch):
    """June 2025's vintage asked for N2 on June 26, when N2 was the earlier issuer's; another issuer
    lists N2 from July 2, and the vintage completes on July 15. N2's file is the earlier issuer's,
    as captured, never the successor's, whatever night the vintage completed (GPT 6f P1.3)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    year = yf.CACHE / "fundamentals" / "US" / "2025"
    (year / yf.COMPLETE).unlink()
    old = pd.read_parquet(year / "N2.parquet")
    for f in year.glob("*.parquet"):
        f.unlink()
    syms = sorted(set(market.universe()["symbol"]))
    monkeypatch.setattr(yf, "_statements", lambda s, *a: old if s == "N2" else None)
    yf.fetch_statements(syms, ["fundamentals/US/2025"], now=pd.Timestamp("2025-06-26"), workers=1)
    assert yf.vintage(2025, "US") is None
    monkeypatch.setattr(yf, "_statements", lambda s, *a: old.assign(value=old["value"] * 2))
    yf.fetch_statements(syms, ["fundamentals/US/2025"], now=pd.Timestamp("2025-07-15"), workers=1)
    base = market.universe().query("asof == asof.min()")
    after = base.assign(asof=pd.Timestamp("2025-07-02"))
    after.loc[after["symbol"] == "N2", "name"] = "Brand New Holdings Inc. Common Stock"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] < "2025-07-01"])
    _takeover("N2", n2[n2["date"] >= "2025-07-02"], "2025-07-02")
    ids = issuers(pd.concat([base, base[base["symbol"] != "N2"].assign(asof=pd.Timestamp("2025-07-01")), after]), "US", pd.Timestamp("2025-07-16"))
    st = yf.fundamentals(["N2", "N2@20250702"], "USD", False, 2025, "US", tickers=ids.statements(["N2", "N2@20250702"], yf.captured(2025, "US")))
    assert set(st.index.get_level_values("symbol")) == {"N2"}
    assert st["total_assets"].max() == pytest.approx(old.loc[old["item"] == "TotalAssets", "value"].max())


def test_a_ticker_relisted_after_a_gap_with_a_new_history_is_another_issuer(market):
    """China Alpha's counter delists in August; in October China Beta lists on it, and Yahoo's file
    for it is new from then (the fetch kept the earlier one aside). The names share a first word,
    but the history says another security: it is another issuer (GPT 6f P1.2)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()").copy()
    base.loc[base["symbol"] == "N2", "name"] = "China Alpha - old temporary counter"
    after = base.assign(asof=pd.Timestamp("2025-10-08"))
    after.loc[after["symbol"] == "N2", "name"] = "China Beta - temporary counter"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] <= "2025-08-15"])
    _takeover("N2", n2[n2["date"] >= "2025-10-08"], "2025-10-08")
    ids = issuers(pd.concat([base, base[base["symbol"] != "N2"].assign(asof=pd.Timestamp("2025-08-18")), after]), "US", pd.Timestamp("2025-10-13"))
    assert ids.of(["N2", "N2"], pd.to_datetime(["2025-08-01", "2025-10-13"])).tolist() == ["N2", "N2@20251008"]


def test_a_recent_ipos_rebrand_is_the_same_issuer(market):
    """N2 lists on July 31 with its first bar that day, and a copy of August 8 shows it rebranded:
    Yahoo's series runs on under the earlier name, so it is one issuer (GPT 6f P1.2)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()").copy()
    old, new = base.assign(asof=pd.Timestamp("2025-07-31")), base.assign(asof=pd.Timestamp("2025-08-08"))
    new.loc[new["symbol"] == "N2", "name"] = "Rebranded Industries"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] >= "2025-07-31"])
    ids = issuers(pd.concat([base[base["symbol"] != "N2"], old, new]), "US", pd.Timestamp("2025-08-12"))
    assert ids.of(["N2", "N2"], pd.to_datetime(["2025-07-31", "2025-08-08"])).tolist() == ["N2", "N2"]


def test_a_spin_off_whose_history_starts_between_two_copies_is_another_issuer_from_the_copy_that_shows_it(market):
    """RNA: Avidity's copy of February 11, Atrium's of April 14, and Yahoo's RNA history starting
    on February 27, the spin-off. Atrium is another issuer (Gemini 6f P2-3), from the copy that
    shows it: every night before April 14 sealed RNA's days as Avidity's, knowing nothing else, so
    no later night moves them (GPT 6g P1.5; 6g split it from its first bar)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()").copy()
    feb, apr = base.assign(asof=pd.Timestamp("2025-02-11")), base.assign(asof=pd.Timestamp("2025-04-14"))
    apr.loc[apr["symbol"] == "N2", "name"] = "Atrium Therapeutics Inc. Common Stock"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] >= "2025-02-27"])
    ids = issuers(pd.concat([feb, apr]), "US", pd.Timestamp("2025-04-15"))
    assert ids.of(["N2"] * 3, pd.to_datetime(["2025-02-26", "2025-04-11", "2025-04-14"])).tolist() == ["N2", "N2", "N2@20250414"]


def test_a_renamed_ticker_whose_history_restarts_months_from_either_copy_is_the_same_issuer(market):
    """6998.HK: GENOR-B in HKEX's copy of 2025-11-12, EDDING GENOR in the next, of 2026-11-30, and
    Yahoo's history restarting on 2026-01-02, 51 days after the first copy and nearly a year before
    the second: nothing dates a new security there, so the renamed company stays one issuer and keeps
    its place in the market between the copies (6g's real-data check)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()").copy()
    old, new = base.assign(asof=pd.Timestamp("2024-11-12")), base.assign(asof=pd.Timestamp("2025-11-30"))
    new.loc[new["symbol"] == "N2", "name"] = "Edding Genor Holdings"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] >= "2025-01-02"])
    ids = issuers(pd.concat([old, new]), "US", pd.Timestamp("2025-12-01"))
    assert ids.of(["N2", "N2"], pd.to_datetime(["2025-06-30", "2025-11-30"])).tolist() == ["N2", "N2"]
    # pooled with another exchange's list, copied on 2024-12-05 (SGX's in HKSG), it is still 51 days
    # after its own list's copy: another source's copy dates nothing about this ticker
    other = pd.DataFrame({"symbol": ["Z9"], "name": ["Zed Pte"], "exchange": "NYSE", "asof": pd.Timestamp("2024-12-05"), "source": "other"})
    ids = issuers(pd.concat([old, new, other]), "US", pd.Timestamp("2025-12-01"))
    assert ids.of(["N2", "N2"], pd.to_datetime(["2025-06-30", "2025-11-30"])).tolist() == ["N2", "N2"]


def _vacate(market, gap: bool):
    """FOO (OldCo, N2's slot) and BAR (NewCo, N3's): BAR's issuer moves onto FOO on October 8,
    2025, after FOO's issuer delisted (`gap`: a copy of September 1 without FOO) or with no copy
    between (FOO's name changes from one copy to the next). NewCo's price jumps 50% on October 9."""
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()")
    base = base.assign(symbol=base["symbol"].replace({"N2": "FOO", "N3": "BAR"}))
    base.loc[base["symbol"] == "FOO", "name"] = "OldCo Inc. Common Stock"
    base.loc[base["symbol"] == "BAR", "name"] = "NewCo Corp. Common Stock"
    move = pd.Timestamp("2025-10-08")
    copies = [base] + ([base[base["symbol"] != "FOO"].assign(asof=pd.Timestamp("2025-09-01"))] if gap else [])
    after = base[base["symbol"] != "BAR"].assign(asof=move)
    after.loc[after["symbol"] == "FOO", "name"] = "NewCo Corp. Common Stock"
    copies.append(after)
    for kind in ("prices", "shares"):
        for old, new in (("N2", "FOO"), ("N3", "BAR")):
            (yf.CACHE / kind / f"{old}.parquet").rename(yf.CACHE / kind / f"{new}.parquet")
    for old, new in (("N2", "FOO"), ("N3", "BAR")):
        (yf.CACHE / "fundamentals" / "US" / "2025" / f"{old}.parquet").rename(yf.CACHE / "fundamentals" / "US" / "2025" / f"{new}.parquet")
    foo, bar = (pd.read_parquet(yf.CACHE / "prices" / f"{s}.parquet") for s in ("FOO", "BAR"))
    newco = bar.assign(close=bar["close"].where(bar["date"] < "2025-10-09", bar["close"] * 1.5),
                       adj_close=bar["adj_close"].where(bar["date"] < "2025-10-09", bar["adj_close"] * 1.5))
    write_atomic(yf.CACHE / "prices" / "FOO.parquet", foo[foo["date"] < ("2025-08-29" if gap else move)])
    write_atomic(yf.CACHE / "prices" / "BAR.parquet", newco[newco["date"] < move])
    return pd.concat(copies, ignore_index=True), newco


def test_a_move_onto_a_ticker_renamed_between_two_copies_is_split_from_its_earlier_issuer(market, tmp_path):
    """BAR's issuer moves onto FOO with no copy between: one copy lists FOO as OldCo, the next as
    NewCo, and that night's fetch keeps OldCo's file aside as Yahoo serves NewCo's history under
    FOO. FOO's later segment is NewCo's, which keeps BAR's id: OldCo's sealed days are not restated
    and NewCo's +50% day is BAR's (Gemini 6f P1-1: 350 restatements, BAR's day lost)."""
    copies, newco = _vacate(market, gap=False)
    night = _live(market, copies)
    night(tmp_path / "seeded", "2025-10-07")
    _takeover("FOO", newco, "2025-10-08")
    for n in ("2025-10-08", "2025-10-14"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-10-14")
    held = _same(tmp_path)
    rs = ledger.restatements(tmp_path / "seeded", "US")
    assert rs[(rs["symbol"] == "FOO") & (rs["date"] < "2025-10-08")].empty
    rows = held[0].set_index(["date", "symbol"])["ret"]
    assert rows[(pd.Timestamp("2025-10-09"), "BAR")] == pytest.approx(0.5, abs=0.1)


def test_a_move_onto_a_recycled_ticker_yahoo_has_not_switched_keeps_reading_the_movers_file(market, tmp_path):
    """BAR's issuer moves onto FOO, vacated since August, but tonight's fetch still finds OldCo's
    history under FOO (Yahoo has not switched, or a stale file was not asked). Until a fetch keeps
    OldCo's file aside, NewCo keeps reading BAR's file and OldCo keeps its own: none of BAR's sealed
    days takes OldCo's prices (Gemini 6f P0-3: 940 restatements)."""
    copies, newco = _vacate(market, gap=True)
    night = _live(market, copies)
    night(tmp_path / "seeded", "2025-10-07")
    for n in ("2025-10-08", "2025-10-10"):
        night(tmp_path / "seeded", n)
    night(tmp_path / "empty", "2025-10-10")
    _same(tmp_path)
    rs = ledger.restatements(tmp_path / "seeded", "US")
    assert rs[rs["symbol"].isin(["BAR", "FOO"]) & (rs["date"] < "2025-10-08")].empty
    rows = _held(tmp_path / "seeded")[0].set_index(["date", "symbol"])["ret"]
    assert rows.xs("FOO", level="symbol").last_valid_index() < pd.Timestamp("2025-08-29")


def test_the_me_check_reads_each_ticker_once(market, tmp_path):
    """A recycled ticker's earlier and later issuers both have ME columns, under one ticker: the
    live ME check reads only the issuer holding each ticker tonight, so it never fails on duplicate
    labels (Gemini 6f P1-3: real HK data, 2959.HK, 2963.HK, 2966.HK)."""
    seen = {}

    def check(me, listings, junes):
        seen["columns"] = list(me.columns)
        me.iloc[-1].reindex(sorted(set(me.columns)))  # raises on duplicate labels
        return ""

    copies, newco = _vacate(market, gap=True)
    _takeover("FOO", newco, "2025-10-08")
    m = dataclasses.replace(market, universe=lambda asof=None: copies, me_check=check)
    pipeline.build(m, root=tmp_path)
    assert seen["columns"].count("FOO") == 1 and "ME check failed" not in (ledger.store(tmp_path, "US") / "coverage.md").read_text()


def test_a_feed_with_no_new_session_for_weeks_fails_the_night_after_it_saved(market, tmp_path):
    """Yahoo answers every symbol but no new session for weeks: no fetch fails, so the build does.
    A night whose newest session the cache settles is more than STALE weekdays old leaves held.txt
    saying so, which fails the job after it saved and published (GPT 6f P0.2)."""
    pipeline.build(market, asof=pd.Timestamp("2026-02-02"), root=tmp_path / "fresh")
    assert not (ledger.store(tmp_path / "fresh", "US") / "held.txt").exists()
    pipeline.build(market, asof=pd.Timestamp("2026-03-02"), root=tmp_path / "stale")
    assert "stale" in (ledger.store(tmp_path / "stale", "US") / "held.txt").read_text()


def test_a_formation_one_me_took_over_holds_the_night_rather_than_publish_its_empty_legs(market, tmp_path):
    """Under a top-90% size cut, one firm whose ME outweighs the rest of the market's together is
    the only big one, and every big leg of the sorts formed on it is empty: JP's UMD and STR were
    published as -99.99 on 2026-12-11, 14 and 15. Here N10's count turns a million times larger on
    2025-10-01 with no move in its price: factor rows stop at the first such formation, the last day
    an earlier one forms, and held.txt says why, so the job fails once its work is saved."""
    from factors.markets import top90_cut
    write_atomic(yf.CACHE / "shares" / "N10.parquet", _shares(("2019-06-03", 1e9), ("2025-10-01", 1e15)))
    pipeline.build(dataclasses.replace(market, size_cut=top90_cut), asof=pd.Timestamp("2025-11-14"), root=tmp_path)
    _, _, members, lines = _held(tmp_path)
    big = members[(members["sort"] == "PRIOR") & (members["size"] == "B")].groupby("formation")["symbol"].agg(frozenset)
    took = big[big == {"N10"}].index.min()
    assert took >= pd.Timestamp("2025-10-01") and (big[big.index < took].map(len) > 1).all()
    assert max(lines["US_factors_vw_daily.csv"]) == f"{took:%Y%m%d}"  # its day is formed on the one before
    assert "PRIOR formation of" in (ledger.store(tmp_path, "US") / "held.txt").read_text()


def test_a_refill_that_omits_a_bar_never_erases_the_night_the_store_first_held_it(market, tmp_path, monkeypatch):
    """N3's August 5 bar, which takes back its 3x print of August 4, first reached the cache on
    August 6. The Actions cache loses N3's file and the August 7 refill's answer omits August 5: the
    store's stamps still date it the 6th, so when the next fetch brings it back it keeps that night,
    and a store run each night holds what one built empty holds (GPT 6g P1.2: the refill rewrote the
    stamps without August 5, which came back dated the 8th; 3.9997% against 0.5808%)."""
    _june2025("2025-07-01")
    path = yf.CACHE / "prices" / "N3.parquet"
    good = pd.read_parquet(path).assign(volume=100.0)
    bad, back = pd.to_datetime(["2025-08-04", "2025-08-05"])
    good.loc[good["date"] == bad, ["close", "adj_close"]] *= 3
    first = good[good["date"] <= back].assign(seen=pd.NaT).astype({"seen": "datetime64[ns]"})
    first.loc[first["date"] == back, "seen"] = pd.Timestamp("2025-08-06")
    write_atomic(path, first)
    yf.stamp("US", ["N3"])
    pipeline.build(market, asof=pd.Timestamp("2025-08-06"), root=tmp_path / "seeded")
    path.unlink()
    _answer(monkeypatch, {"N3": good[(good["date"] != back) & (good["date"] <= "2025-08-06")]})
    yf.fetch_prices(["N3"], pd.Timestamp("2025-08-06"), pause=0, night=pd.Timestamp("2025-08-07"), market="US")
    assert back in set(pd.read_parquet(yf.stamps("US"))["date"])
    _answer(monkeypatch, {"N3": good[good["date"] <= "2025-08-07"]})
    yf.fetch_prices(["N3"], pd.Timestamp("2025-08-07"), pause=0, night=pd.Timestamp("2025-08-08"), market="US")
    assert pd.read_parquet(path).set_index("date").loc[back, "seen"] == pd.Timestamp("2025-08-06")
    for root in ("seeded", "empty"):
        pipeline.build(market, asof=pd.Timestamp("2025-08-08"), root=tmp_path / root)
    _same(tmp_path)


def test_a_file_set_aside_because_a_split_could_not_be_tied_is_no_evidence_of_another_issuer(market, monkeypatch):
    """N2 is renamed between the copies of August 5 and 12, 2025, its history running on. That night
    Yahoo records a 2-for-1 on N2's third day, omits the fourth and has no adjusted closes after the
    split: the file goes aside for safety (prices/untied), not because another security took the
    ticker, so N2 stays one issuer (GPT 6g P1.3: N2@20250812). Nor does such a file a month or five
    months from a rename between sparse copies split it (Gemini 6g P1-1, both subcases)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    sessions = pd.bdate_range("2025-08-04", periods=6)
    old = pd.DataFrame({"date": sessions, "close": 10.0, "adj_close": 10.0, "splits": 0.0, "volume": 100.0})
    write_atomic(yf.CACHE / "prices" / "N2.parquet", old)
    first, later = pd.Timestamp("2025-08-05"), pd.Timestamp("2025-08-12")
    base = market.universe().query("asof == asof.min()").assign(asof=first)
    renamed = base.assign(asof=later)
    renamed.loc[renamed["symbol"] == "N2", "name"] = "Rebranded Industries"
    fresh = old.drop(index=3).copy()
    fresh.loc[2:, "adj_close"] = np.nan
    fresh.loc[2, "splits"] = 2.0
    _answer(monkeypatch, {"N2": fresh})
    yf.fetch_prices(["N2"], sessions[-1], pause=0, night=later, market="US")
    assert sessions[3] in set(pd.read_parquet(yf.CACHE / "prices" / yf.UNTIED / "N2@20250812.parquet")["date"])
    assert issuers(pd.concat([base, renamed], ignore_index=True), "US", later).of(["N2"], [later]).tolist() == ["N2"]
    # JPX-like copies five months apart, the file set aside ten days after the first
    sparse = pd.concat([base.assign(asof=pd.Timestamp("2025-06-30")), renamed.assign(asof=pd.Timestamp("2025-12-31"))], ignore_index=True)
    write_atomic(yf.CACHE / "prices" / "N2.parquet", old.assign(date=pd.bdate_range("2024-06-03", periods=6)))
    write_atomic(yf.CACHE / "prices" / yf.UNTIED / "N2@20250710.parquet", old)
    assert issuers(sparse, "US").of(["N2"], [pd.Timestamp("2025-12-31")]).tolist() == ["N2"]


def test_a_file_set_aside_for_safety_after_a_rebrand_changes_no_issuer_and_no_row(market, tmp_path):
    """N1 rebrands in the copy of August 8, 2025, its history running on, and gains 35% from August
    14. On August 26 a fetch sets N1's file aside because a split could not be tied. That is no
    evidence of another security: N1 stays one issuer, and a store run each night holds what one
    built empty holds (Gemini 6g P1-1: N1 split at the rebrand, the build crashed, and Mkt-RF of
    August 14 was 0.7429% against 0.3510%)."""
    _june2025("2025-07-01")
    base = market.universe().query("asof == asof.min()")
    renamed = base.assign(asof=pd.Timestamp("2025-08-08"))
    renamed.loc[renamed["symbol"] == "N1", "name"] = "Rebranded Platforms Inc. Common Stock"
    path = yf.CACHE / "prices" / "N1.parquet"
    bars = pd.read_parquet(path)
    bars.loc[bars["date"] >= "2025-08-14", ["close", "adj_close"]] *= 1.35
    write_atomic(path, bars)
    night = _live(market, pd.concat([base, renamed], ignore_index=True))
    night(tmp_path / "seeded", "2025-08-25")
    write_atomic(yf.CACHE / "prices" / yf.UNTIED / "N1@20250826.parquet", bars[bars["date"] <= "2025-08-25"])
    for root in ("seeded", "empty"):
        night(tmp_path / root, "2025-08-29")
    held = _same(tmp_path)
    assert not held[0]["symbol"].str.startswith("N1@").any()


def test_a_mover_onto_a_ticker_whose_earlier_issuer_traded_on_the_move_day_keeps_reading_its_own_file(market):
    """BAR's issuer (NewCo) moves onto FOO on October 8, 2025, after OldCo left it; OldCo's FOO file
    has a bar on October 8 itself (its last session, or a suspended close Yahoo repeats) and no
    fetch has set it aside. The file is still OldCo's: NewCo keeps reading BAR's, OldCo keeps FOO's
    (Gemini 6g P1-3: NewCo took OldCo's whole history and OldCo was dropped)."""
    from factors.issuers import issuers
    days = pd.bdate_range("2024-06-03", "2025-10-08")
    for s, close in (("FOO", 50.0), ("BAR", 10.0)):
        write_atomic(yf.CACHE / "prices" / f"{s}.parquet", pd.DataFrame({"date": days, "close": close, "adj_close": close, "splits": 0.0, "volume": 1e3}))
    row = lambda s, name, day: {"symbol": s, "name": name, "exchange": "NYSE", "asof": pd.Timestamp(day), "source": "s"}
    copies = pd.DataFrame([row("FOO", "OldCo Inc", "2025-08-01"), row("BAR", "NewCo Corp", "2025-08-01"),
                           row("BAR", "NewCo Corp", "2025-09-01"), row("FOO", "NewCo Corp", "2025-10-08")])
    px = issuers(copies, "US").prices()
    assert px.set_index("symbol")["ticker"].to_dict() == {"BAR": "BAR", "FOO": "FOO"}


def test_a_split_a_later_listing_copy_reveals_never_moves_a_sealed_day_to_another_issuer(market, tmp_path):
    """Yahoo's N2 history restarts on July 31, 2025, each bar first held the night after its session;
    the copy of August 11 first shows N2 under another name. The night of August 6 sealed August 4
    as N2's, knowing nothing else, so the split takes effect from the night it was known: no later
    night moves a day before it to the later issuer, and a store run each night holds what one built
    empty holds (GPT 6g P1.5: August 4 moved to N2@20250811, Mkt-RF 0.6652% against 0.6833%)."""
    _june2025("2025-07-01")
    before, restart, copy_date, at, day = pd.to_datetime(["2025-07-16", "2025-07-31", "2025-08-11", "2025-08-12", "2025-08-04"])
    original = market.universe().query("asof == asof.min()").assign(asof=before)
    next_copy = original.assign(asof=copy_date)
    next_copy.loc[next_copy["symbol"] == "N2", "name"] = "Successor Therapeutics"
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet")
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] >= restart].assign(seen=lambda p: p["date"] + pd.offsets.BDay(1)))
    night = _live(market, pd.concat([original, next_copy], ignore_index=True))
    night(tmp_path / "seeded", "2025-08-06")
    night(tmp_path / "seeded", at)
    night(tmp_path / "empty", at)
    rows = _same(tmp_path)[0]
    assert rows.loc[(rows["date"] == day) & rows["symbol"].str.startswith("N2"), "symbol"].tolist() == ["N2"]


def test_a_recycled_ticker_yahoo_switches_a_week_after_its_copy_builds_each_night(market, tmp_path, monkeypatch):
    """N2's issuer delists on August 15, 2025; another issuer lists on N2 from the copy of October 8,
    under a new name, and Yahoo switches N2's history only on October 15, when that night's fetch
    sets the earlier file aside and first holds the new issuer's bars from October 8. That night and
    the next build, and a store run each night holds what one built empty holds (Gemini 6g P0-1:
    every build from that night on crashed, merging an issuer with no bars to replay)."""
    _june2025("2025-07-01")
    full = market.universe()
    base = full[full["asof"] == full["asof"].min()]
    takes = base[base["symbol"] == "N2"].assign(name="Brand New Holdings Inc. Common Stock")
    copies = [base, base[base["symbol"] != "N2"].assign(asof=pd.Timestamp("2025-08-18")),
              pd.concat([base[base["symbol"] != "N2"], takes]).assign(asof=pd.Timestamp("2025-10-08"))]
    night = _live(market, pd.concat(copies, ignore_index=True))
    n2 = pd.read_parquet(yf.CACHE / "prices" / "N2.parquet").assign(volume=100.0)
    newco = n2[(n2["date"] >= "2025-10-08") & (n2["date"] <= "2025-10-15")].assign(close=20.0, adj_close=20.0)
    newco.loc[newco["date"] >= "2025-10-09", ["close", "adj_close"]] = 30.0
    write_atomic(yf.CACHE / "prices" / "N2.parquet", n2[n2["date"] <= "2025-08-15"])
    sh = pd.read_parquet(yf.CACHE / "shares" / "N2.parquet")
    write_atomic(yf.CACHE / "shares" / "N2.parquet", pd.concat([sh, pd.DataFrame({"date": [pd.Timestamp("2025-10-08")], "shares": [1e7]})]))
    for n in ("2025-07-03", "2025-08-25", "2025-10-07", "2025-10-08", "2025-10-14"):
        night(tmp_path / "seeded", n)
    for n, through in (("2025-10-15", "2025-10-14"), ("2025-10-16", "2025-10-15")):
        _answer(monkeypatch, {"N2": newco[newco["date"] <= through]})
        yf.fetch_prices(["N2"], pd.Timestamp(through), pause=0, current=["N2"], night=pd.Timestamp(n), market="US")
        night(tmp_path / "seeded", n)
    assert (yf.CACHE / "prices" / yf.REPLACED / "N2@20251015.parquet").exists()
    night(tmp_path / "empty", "2025-10-16")
    held = _same(tmp_path)
    me = held[0].set_index(["date", "symbol"])["me"]
    assert me[(pd.Timestamp("2025-10-14"), "N2@20251008")] == pytest.approx(30.0 * 1e7)


def test_a_statement_currency_fetch_shares_brings_in_is_fetched_before_the_build_each_try(monkeypatch, taiwan, tmp_path):
    """On July 3, 2025 fetch-shares completes June 2025's vintage with 1101.TW's statements in yuan,
    a currency no statement had before, after fetch-prices ran. fetch-shares fetches the pair it
    brought in, so that night's build converts at it; and a retry that starts from the store as it
    stood (without tonight's statements) does the same (GPT 6h P0-2, Gemini 6h P0-1: the build
    stopped on CNY=X every night, the statements lost with the store push)."""
    from factors import __main__ as cli
    day, through = pd.Timestamp("2025-07-03 18:30"), pd.Timestamp("2025-07-02")
    listings = taiwan.universe().query("asof <= @day")
    taiwan = dataclasses.replace(taiwan, universe=lambda *_: listings.copy())
    monkeypatch.setitem(MARKETS, "TW", taiwan)
    monkeypatch.setattr(pd.Timestamp, "now", classmethod(lambda cls, tz=None: day if not tz else day.tz_localize("Asia/Taipei").tz_convert(tz)))
    monkeypatch.setattr(yf, "settled", lambda session, now=None: through)
    fetch = yf.fetch_prices
    monkeypatch.setattr(yf, "fetch_prices", lambda *a, **k: fetch(*a, **{**k, "night": day, "pause": 0}))
    symbols = listings["symbol"].unique()
    files = {s: pd.read_parquet(yf.CACHE / "prices" / f"{s}.parquet") for s in [*symbols, "TWD=X"]}
    files["CNY=X"] = files["TWD=X"].assign(close=7.2, adj_close=7.2)
    for s in [*symbols, "TWD=X"]:
        write_atomic(yf.CACHE / "prices" / f"{s}.parquet", files[s].query("date < @through").assign(volume=1000.0))
    asked = []

    def reply(chunk, start):
        asked.extend(chunk)
        return {s: files[s].loc[files[s]["date"].between(pd.Timestamp(start), through)].assign(volume=1000.0) for s in chunk}

    from test_fetch import _yahoo_answers
    _yahoo_answers(monkeypatch, yf.CACHE, reply)
    base = yf.CACHE / "fundamentals" / "TW"
    for s in symbols:
        if s != "1101.TW":
            write_atomic(base / "2025" / f"{s}.parquet", pd.read_parquet(base / "2026" / f"{s}.parquet"))
    st = pd.read_parquet(base / "2026" / "1101.TW.parquet").assign(currency="CNY")
    monkeypatch.setattr(yf, "_statements", lambda s, *a: st.copy() if s == "1101.TW" else None)
    monkeypatch.setattr(yf, "_shares", lambda *a: None)
    for attempt in (1, 2):
        asked.clear()
        cli.main(["fetch-prices", "TW"], now=day)
        assert attempt == 2 or "CNY=X" not in asked  # the price cache keeps it from the first try
        cli.main(["fetch-shares", "TW"], now=day)
        assert (base / "2025" / yf.COMPLETE).is_file() and "CNY=X" in asked
        _cap(tmp_path / str(attempt))
        pipeline.build(taiwan, root=tmp_path / str(attempt))
        # the retry: the store as the last night that passed saved it, the price cache as tonight left it
        (base / "2025" / yf.COMPLETE).unlink()
        (base / "2025" / "1101.TW.parquet").unlink()


def _env(root, syms, days, market="US", currency="USD", exchanges=None, fx=None):
    """Gemini 6h's market of `syms` on random walks over `days` (a cache under root/cache, rates
    under root/vintages, June 2025's vintage complete) and its listing copy of days[0]."""
    cache, vintages = root / "cache", root / "vintages"
    rng = np.random.default_rng(17)
    for i, s in enumerate(syms):
        px = 100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, len(days))))
        write_atomic(cache / "prices" / f"{s}.parquet", pd.DataFrame({"date": days, "close": px, "adj_close": px, "splits": 0.0, "volume": 1000.0,
                                                                      "seen": pd.Series(pd.NaT, index=range(len(days)), dtype="datetime64[ns]")}))
        write_atomic(cache / "shares" / f"{s}.parquet", pd.DataFrame({"date": [days[0]], "shares": [1e7 * (1 + i % 5)]}))
        write_atomic(cache / "fundamentals" / market / "2025" / f"{s}.parquet", _statement_rows(i, currency, 2024))
    write_atomic(cache / "fundamentals" / market / "2025" / yf.COMPLETE, b"completed 2025-06-30 18:00\n")
    for pair, rate in (fx or {}).items():
        write_atomic(cache / "prices" / f"{pair}.parquet", pd.DataFrame({"date": days, "close": rate, "adj_close": rate, "splits": 0.0, "volume": 0.0}))
    rf = ["header", "", ",Mkt-RF,SMB,HML,RMW,CMA,RF"] + [f"{d:%Y%m%d}, 0.05, 0.01, 0.01, 0.01, 0.01, 0.01" for d in days] + [""]
    write_atomic(vintages / "kf" / f"{days[0]:%Y%m%d}" / f"{kf.US_RF}.csv", "\n".join(rf).encode("latin-1"))
    listings = pd.DataFrame({"symbol": syms, "name": [f"Company{i:02d} Corp" for i in range(len(syms))],
                             "exchange": exchanges or ["NYSE" if i % 2 == 0 else "NASDAQ" for i in range(len(syms))],
                             "currency": currency, "asof": days[0], "source": "nasdaqlisted" if market == "US" else "hkex"})
    return cache, vintages, listings


def _statement_rows(i, currency, year):
    """Gemini 6h's statements: total assets for two years, the rest for the later one."""
    rows = [("TotalAssets", year - 1, 1e9 * (i + 1)), ("TotalAssets", year, 1.1e9 * (i + 1)), ("CommonStockEquity", year, 5e8 * (1 + i % 6)),
            ("TotalRevenue", year, 4e8 * (i + 1)), ("CostOfRevenue", year, 2e8 * (i + 1)), ("NormalizedEBITDA", year, 1e8 * (1 + i % 4))]
    return pd.DataFrame([(item, pd.Timestamp(y, 12, 31), currency, v) for item, y, v in rows], columns=["item", "fye", "currency", "value"])


def test_a_new_statement_currency_on_a_june_vintage_never_stops_the_nights_build(monkeypatch, tmp_path):
    """Hong Kong's June 2026 vintage completes on July 2, 2026 with 0001.HK reporting in francs,
    a currency no statement had before. The night's build forms June at once, and converts at
    CHF=X, which fetch-shares fetched after the statements; a retry from the store as it stood
    before the night does the same (Gemini 6h P0-1: every night's build stopped on CHF=X)."""
    from factors import __main__ as cli
    from test_fetch import _yahoo
    days = pd.bdate_range("2024-06-03", "2026-07-06")
    syms = [f"{i:04d}.HK" for i in range(1, 19)]
    cache, vintages, first = _env(tmp_path, syms, days[:-2], market="HK", currency="HKD", exchanges=["Main Board"] * 18, fx={"HKD=X": 7.8})
    monkeypatch.setattr(yf, "CACHE", cache)
    monkeypatch.setattr(kf, "VINTAGES", vintages)
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)
    yf.stamp("HK", [*syms, "HKD=X"])
    listings = pd.concat([first, first.assign(asof=pd.Timestamp("2026-06-30"))], ignore_index=True)
    hk = dataclasses.replace(MARKETS["HK"], universe=lambda asof=None: listings[listings["asof"] <= (asof or listings["asof"].max())].copy(),
                             local_rf=lambda d, asof=None: pd.Series(0.0001, index=d), other_lines=None, me_check=lambda *a, **k: "")
    monkeypatch.setitem(MARKETS, "HK", hk)
    session, night = pd.Timestamp("2026-07-01"), pd.Timestamp("2026-07-02")
    monkeypatch.setattr(yf, "settled", lambda s, now=None: session)
    monkeypatch.setattr(yf, "_download", lambda chunk, start: _yahoo({s: pd.DataFrame({"date": days[days <= session], "close": 7.8 if s.endswith("=X") else 100.0,
                                                                                        "adj_close": 7.8 if s.endswith("=X") else 100.0, "splits": 0.0,
                                                                                        "volume": 1000.0}) for s in chunk}))
    fetch = yf.fetch_prices
    monkeypatch.setattr(yf, "fetch_prices", lambda *a, **k: fetch(*a, **{**k, "night": night, "pause": 0}))
    monkeypatch.setattr(yf, "_statements", lambda s, *a: _statement_rows(int(s[:4]), "CHF" if s == "0001.HK" else "HKD", 2025))
    monkeypatch.setattr(yf, "_shares", lambda *a: None)
    import shutil
    shutil.copytree(cache / "fundamentals", tmp_path / "store-fundamentals")
    for attempt in (1, 2):
        cli.main(["fetch-prices", "HK"], now=night)
        cli.main(["fetch-shares", "HK"], now=night)
        assert yf.vintage(2026, "HK") == 2026
        pipeline.build(hk, asof=night, root=tmp_path / f"store{attempt}")
        shutil.rmtree(cache / "fundamentals")  # the retry starts from the store as the night before saved it
        shutil.copytree(tmp_path / "store-fundamentals", cache / "fundamentals")


def test_an_older_bar_that_reaches_the_cache_later_never_moves_an_issuers_start(market, tmp_path):
    """Yahoo's N2 history restarts on July 31, 2025, each bar first held from August 12; the copy of
    August 11 shows N2 under another name, so the later issuer starts on August 12, the night its
    history was first held. On August 20 Yahoo adds a bar of July 30, now N2's first. The split stays
    on the night its evidence was first held, so a store run each night and one built empty on August
    22 hold the same (GPT 6h P1-4: the start moved to August 20, the empty store keyed August 14 to the
    earlier issuer, and UMD of August 14 went from -2.19% to -5.41%)."""
    from factors.issuers import issuers
    _june2025("2025-07-01")
    copy_at, known, later = pd.to_datetime(["2025-08-11", "2025-08-12", "2025-08-20"])
    original = market.universe().query("asof == asof.min()").assign(asof=pd.Timestamp("2025-07-16"))
    renamed = original.assign(asof=copy_at)
    renamed.loc[renamed["symbol"] == "N2", "name"] = "Successor Therapeutics"
    lists = pd.concat([original, renamed, renamed.assign(asof=pd.Timestamp("2025-08-13"))], ignore_index=True)
    path = yf.CACHE / "prices" / "N2.parquet"
    full = pd.read_parquet(path).query("date >= '2025-07-30'")
    first = lambda d: (d + pd.offsets.BDay(1)).clip(lower=known)
    write_atomic(path, full.query("date > '2025-07-30'").assign(seen=lambda p: first(p["date"])))
    night = _live(market, lists)
    night(tmp_path / "seeded", "2025-08-18")
    write_atomic(path, full.assign(seen=np.where(full["date"] == "2025-07-30", later, first(full["date"]))))
    for at in ("2025-08-18", "2025-08-22"):
        assert issuers(lists, "US", asof=pd.Timestamp(at)).of(["N2"], [pd.Timestamp("2025-08-14")]).tolist() == ["N2@20250811"], at
    night(tmp_path / "seeded", "2025-08-22")
    night(tmp_path / "empty", "2025-08-22")
    _same(tmp_path)


def _gemini_us(monkeypatch, tmp_path, days, upto):
    """Gemini 6h's US market of 18 symbols, its cache through `upto`: (symbols, full histories, listing copy)."""
    syms = [f"S{i:02d}" for i in range(18)]
    cache, vintages, first = _env(tmp_path, syms, days)
    monkeypatch.setattr(yf, "CACHE", cache)
    monkeypatch.setattr(kf, "VINTAGES", vintages)
    monkeypatch.setattr(yf.time, "sleep", lambda s: None)
    full = {s: pd.read_parquet(cache / "prices" / f"{s}.parquet") for s in syms}
    for s in syms:
        write_atomic(cache / "prices" / f"{s}.parquet", full[s][full[s]["date"] <= upto])
    return syms, full, first


def test_a_file_set_aside_before_the_copy_that_shows_another_issuer_keeps_what_each_night_sealed(monkeypatch, tmp_path):
    """Yahoo switches S00 to another company's history on the night of August 1, 2025, and the fetch
    sets the file as it stood aside; the copy that shows S00 under another name comes on August 11.
    The nights before August 1 sealed S00's days from the earlier file, those after from the file the
    cache held, the new company's: a store run on August 6 and 12 and one built empty on August 12 hold
    the same (Gemini 6h P1-1: the empty store read the set-aside file up to the copy and lost S00's
    return of August 4; Mkt-RF 0.0670% against -0.0708%)."""
    from test_fetch import _yahoo
    days = pd.bdate_range("2024-06-03", "2025-08-14")
    syms, full, first = _gemini_us(monkeypatch, tmp_path, days, "2025-07-30")
    first = first.assign(asof=pd.Timestamp("2025-07-16"))
    renamed = first.assign(asof=pd.Timestamp("2025-08-11"))
    renamed.loc[renamed["symbol"] == "S00", "name"] = "Successor Therapeutics"
    lists = pd.concat([first, renamed], ignore_index=True)
    on = days[days >= "2025-07-31"]
    newco = pd.DataFrame({"date": on, "close": np.where(on >= "2025-08-04", 45.0, 35.0), "adj_close": np.where(on >= "2025-08-04", 45.0, 35.0),
                          "splits": 0.0, "volume": 1000.0})

    def fetch(through, night):
        upto = pd.Timestamp(through)
        monkeypatch.setattr(yf, "_download", lambda chunk, start: _yahoo({s: (f := newco if s == "S00" else full[s])[f["date"] <= upto] for s in chunk}))
        yf.fetch_prices(syms, pd.Timestamp(through), pause=0, current=syms, night=pd.Timestamp(night), market="US")

    fetch("2025-07-31", "2025-08-01")
    assert (yf.CACHE / "prices" / yf.REPLACED / "S00@20250801.parquet").exists()
    fetch("2025-08-05", "2025-08-06")
    us = dataclasses.replace(MARKETS["US"], universe=lambda asof=None: lists[lists["asof"] <= (asof or lists["asof"].max())].copy(), me_check=lambda *a, **k: "")
    pipeline.build(us, asof=pd.Timestamp("2025-08-06"), root=tmp_path / "seeded")
    fetch("2025-08-11", "2025-08-12")
    for root in ("seeded", "empty"):
        pipeline.build(us, asof=pd.Timestamp("2025-08-12"), root=tmp_path / root)
    rows = _same(tmp_path)[0]
    assert rows.loc[(rows["date"] == "2025-08-04") & (rows["symbol"] == "S00"), "ret"].iloc[0] == pytest.approx(45 / 35 - 1)


def test_a_file_set_aside_because_a_split_could_not_be_tied_keeps_the_bars_its_nights_sealed(monkeypatch, tmp_path):
    """S00 gains 15% on August 7, 2025, sealed the night of August 11. On August 12 Yahoo records a
    2-for-1 on August 6, omits August 7 and has no adjusted close after the split, so the fetch sets
    S00's file aside, untied. That night is an event: the days before it keep what their nights read,
    so a store run on August 11 and 12 and one built empty on August 12 hold the same (Gemini 6h P1-2:
    the empty store read the new file, without August 7; Mkt-RF 0.1091% against -0.0726%)."""
    from test_fetch import _yahoo
    days = pd.bdate_range("2024-06-03", "2025-08-13")
    syms, full, first = _gemini_us(monkeypatch, tmp_path, days, "2025-08-08")
    s00 = full["S00"]
    s00.loc[s00["date"] >= "2025-08-07", ["close", "adj_close"]] *= 1.15
    write_atomic(yf.CACHE / "prices" / "S00.parquet", s00[s00["date"] <= "2025-08-08"])
    us = dataclasses.replace(MARKETS["US"], universe=lambda asof=None: first.copy(), me_check=lambda *a, **k: "")
    pipeline.build(us, asof=pd.Timestamp("2025-08-11"), root=tmp_path / "seeded")
    fresh = s00[s00["date"] <= "2025-08-11"].copy()
    fresh.loc[fresh["date"] < "2025-08-06", ["close", "adj_close"]] /= 2.0
    fresh.loc[fresh["date"] == "2025-08-06", "splits"] = 2.0
    fresh.loc[fresh["date"] >= "2025-08-06", "adj_close"] = np.nan
    fresh = fresh[fresh["date"] != "2025-08-07"].drop(columns="seen")
    monkeypatch.setattr(yf, "_download", lambda chunk, start: _yahoo({s: fresh if s == "S00" else full[s].query("date <= '2025-08-11'").drop(columns="seen")
                                                                     for s in chunk}))
    yf.fetch_prices(syms, pd.Timestamp("2025-08-11"), pause=0, current=syms, night=pd.Timestamp("2025-08-12"), market="US")
    assert (yf.CACHE / "prices" / yf.UNTIED / "S00@20250812.parquet").exists()
    for root in ("seeded", "empty"):
        pipeline.build(us, asof=pd.Timestamp("2025-08-12"), root=tmp_path / root)
    rows = _same(tmp_path)[0]
    assert rows.loc[(rows["date"] == "2025-08-07") & (rows["symbol"] == "S00"), "ret"].iloc[0] == pytest.approx(0.15, rel=0.2)


def test_check_replays_a_store_empty_and_reports_every_difference(market, tmp_path, monkeypatch):
    """`factors check` builds the market empty as of the store's last night, from the store's own
    cache with the network blocked, and compares what stands in the ledger, the formations and the
    published lines: a store run night after night passes, and one whose sealed value changed fails,
    naming it."""
    from factors import __main__ as cli
    _june2025("2025-07-01")
    for n in ("2025-07-03", "2025-07-10", "2025-07-11"):
        pipeline.build(market, asof=pd.Timestamp(n), root=tmp_path / "store")
    assert pipeline.check(market, root=tmp_path / "store") == ([], [])
    part = sorted((ledger.store(tmp_path / "store", "US") / "ledger").glob("*.parquet"))[-1]
    rows = pd.read_parquet(part)
    rows.loc[rows.index[-1], "ret"] = 0.5
    write_atomic(part, rows)
    found = pipeline.check(market, root=tmp_path / "store")[0]
    assert found and any("ledger" in f for f in found)
    monkeypatch.setitem(MARKETS, "US", market)
    monkeypatch.setattr(pipeline, "ROOT", tmp_path / "store")
    with pytest.raises(SystemExit) as out:
        cli.main(["check", "US"])
    assert out.value.code == 1


def _revise(symbol: str, day: str, by: float) -> None:
    """Yahoo revises a close after the night that sealed it, and the cache keeps only the new value,
    dated by the night the bar first came (the overlap's new answer wins)."""
    path = yf.CACHE / "prices" / f"{symbol}.parquet"
    bars = pd.read_parquet(path)
    bars.loc[bars["date"] == pd.Timestamp(day), ["close", "adj_close"]] *= by
    write_atomic(path, bars)


def test_check_passes_a_revision_the_store_restated_and_fails_one_its_night_never_logged(market, tmp_path, monkeypatch):
    """Yahoo revises N5's close of 2025-07-08 by 2% after the night of 07-10 sealed it (the SG dry run
    on Actions logged 341 such corrections). The store logs it on 07-11 as a restatement; a build empty
    as of 07-11 seals the new value and logs nothing, and freezes the daily formations of 07-08 from
    the new close, where the store froze them on 07-10 from the old one. So the values first sealed
    and the frozen formations differ, which failed the check, but every value stands the same: the
    check passes, warning of the formations that hold what their night knew. A store whose night of
    07-11 never logged the revision (a bug in its nightly path) fails on the value it holds."""
    import shutil
    _june2025("2025-07-01")
    for n in ("2025-07-03", "2025-07-10"):
        pipeline.build(market, asof=pd.Timestamp(n), root=tmp_path / "store")
    shutil.copytree(tmp_path / "store", tmp_path / "unlogged")
    _revise("N5", "2025-07-08", 1.02)
    pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / "store")
    with monkeypatch.context() as m:
        m.setattr(ledger, "changes", lambda *a, **k: pd.DataFrame(columns=["date", "symbol", "field", "value", "letters"]))
        pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / "unlogged")
    pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / "empty")
    s, e = _held(tmp_path / "store"), _held(tmp_path / "empty")
    # what the check compared before: the value first sealed, and the formations frozen from it
    ret = lambda rows: rows.loc[(rows["date"] == "2025-07-08") & (rows["symbol"] == "N5"), "ret"].iloc[0]
    assert 1 + ret(e[0]) == pytest.approx((1 + ret(s[0])) * 1.02)
    both = s[2].merge(e[2], on=["formation", "sort", "symbol"], suffixes=("", "_empty"))
    moved = both[~np.isclose(both["me"], both["me_empty"], rtol=1e-9)]
    assert set(moved["symbol"]) == {"N5"} and set(moved["formation"]) == {pd.Timestamp("2025-07-08")}
    diffs, warns = pipeline.check(market, root=tmp_path / "store")
    assert diffs == []
    assert any(w.startswith("formations") for w in warns)
    diffs = pipeline.check(market, root=tmp_path / "unlogged")[0]
    assert diffs and diffs[0].startswith("ledger: ret 2025-07-08 N5")


def test_check_fails_a_formation_that_differs_where_no_revision_reaches(market, tmp_path, monkeypatch):
    """The store's first night froze June 2025's BM sort with a member in another bucket and its OP
    sort short a member, which the check caught as membership differences. Yahoo's revision of
    07-08, logged on 07-11, excuses only the formations frozen before it was logged and dated on or
    after the day it revised, so the check still fails on both June formations, and on the lines
    they hold."""
    _june2025("2025-07-01")
    freeze, june = ledger.freeze, pd.Timestamp("2025-06-30")

    def planted(root, name, membership, keys, vintage, night):
        m = membership.reset_index(drop=True)
        bm = m.index[(m["formation"] == june) & (m["sort"] == "BM")][0]
        m.loc[bm, "bucket"] = "L" if m.loc[bm, "bucket"] == "H" else "H"
        freeze(root, name, m.drop(m.index[(m["formation"] == june) & (m["sort"] == "OP")][:1]), keys, vintage, night)
    with monkeypatch.context() as m:
        m.setattr(ledger, "freeze", planted)
        pipeline.build(market, asof=pd.Timestamp("2025-07-03"), root=tmp_path / "store")
    pipeline.build(market, asof=pd.Timestamp("2025-07-10"), root=tmp_path / "store")
    _revise("N5", "2025-07-08", 1.02)
    pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / "store")
    pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / "empty")
    s, e = _held(tmp_path / "store"), _held(tmp_path / "empty")
    june_rows = lambda m: m[m["formation"] == june].reset_index(drop=True)
    assert not june_rows(s[2]).equals(june_rows(e[2]))  # the check before compared these exactly
    diffs = pipeline.check(market, root=tmp_path / "store")[0]
    assert any(d.startswith("memberships: 2025-06-30 OP") for d in diffs)
    assert any(d.startswith("memberships: 2025-06-30 BM") for d in diffs)
    assert any(d.startswith("published lines") for d in diffs)



def test_check_warns_of_a_member_a_revision_moved_into_a_formation(market, tmp_path):
    """N5's close stands still from 2025-06-20 to 07-08, a stale price (panel.STALE), so the store's
    nights leave N5 out of the formations of those days. Yahoo then revises 07-01's close, which
    breaks the run, and the store restates those days on 07-11; a build empty as of 07-11 finds no
    stale price and puts N5 in them. (On SG's real data a revision that broke a stale run of
    5RC.SI's closes moved it into formations: 26 of 341 revised values were flags, and 58 members
    moved.) Who is in a formation frozen before a revision moves as its places do, so the check
    passes, warning of them."""
    path = yf.CACHE / "prices" / "N5.parquet"
    bars = pd.read_parquet(path)
    run = bars["date"].between("2025-06-20", "2025-07-08")
    bars.loc[run, ["close", "adj_close"]] = bars.loc[run, ["close", "adj_close"]].iloc[0].to_numpy()
    write_atomic(path, bars)
    _june2025("2025-07-01")
    for n in ("2025-07-03", "2025-07-10"):
        pipeline.build(market, asof=pd.Timestamp(n), root=tmp_path / "store")
    _revise("N5", "2025-07-01", 1.01)
    for name in ("store", "empty"):
        pipeline.build(market, asof=pd.Timestamp("2025-07-11"), root=tmp_path / name)
    s, e = _held(tmp_path / "store"), _held(tmp_path / "empty")
    into = e[2].merge(s[2], on=["formation", "sort", "symbol"], how="left", indicator=True).query("_merge == 'left_only'")
    assert set(into["symbol"]) == {"N5"}
    diffs, warns = pipeline.check(market, root=tmp_path / "store")
    assert diffs == []
    assert any(w.startswith("formations") for w in warns)
