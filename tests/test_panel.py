"""The daily panel from Yahoo rows: which moves are returns, which are data errors, and what
survives when later prices arrive."""

import numpy as np
import pandas as pd
import pytest

from factors import panel as panels
from factors.sources import yf

DAYS = pd.bdate_range("2025-06-24", periods=6)


def build(monkeypatch, close, adj=None, splits=None, shares=None, days=DAYS):
    monkeypatch.setattr(panels, "STALE", 10**6)  # flat synthetic prices are not a stale series here
    days = days[: len(close)]
    prices = pd.DataFrame({"date": days, "symbol": "A", "close": close, "adj_close": close if adj is None else adj,
                           "splits": 0.0 if splits is None else splits})
    shares = pd.DataFrame({"date": [days[0]], "symbol": ["A"], "shares": [100.0]}) if shares is None else shares
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares)
    p = panels.build(pd.DataFrame({"symbol": ["A"], "exchange": ["NYSE"], "asof": [days[0]]}))
    return p.ret["A"], p.me["A"]


def test_two_breaks_do_not_make_a_return_out_of_the_gap_between_them(monkeypatch):
    ret, _ = build(monkeypatch, [1.0, 1.01, 12.0, 12.2, 150.0])
    assert ret.iloc[1] == pytest.approx(0.01)
    assert ret.iloc[3] == pytest.approx(12.2 / 12 - 1)
    assert np.isnan(ret.iloc[2]) and np.isnan(ret.iloc[4])  # unexplained 10x rises: unknown, not +1150%


def test_a_bad_print_is_judged_on_the_quoted_price_not_the_converted_one(monkeypatch):
    """A penny line quoted in USD goes 0.001 -> 0.002 -> 0.001: an exact 2x round trip, a bad
    print. Converted at a rate that moved that day it is a hair under 2x, but the print is masked
    all the same: prints are judged in the currency they are quoted in, so a pooled market (HKSG,
    every line in USD) masks what each home market masks, and an exact 2x counts."""
    days = pd.bdate_range("2025-06-02", periods=12)
    close = np.full(12, 0.001)
    close[6] = 0.002
    prices = pd.DataFrame({"date": days, "symbol": "P", "close": close, "adj_close": close, "splits": 0.0, "volume": 1e6})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]], "symbol": ["P"], "shares": [1e9]}))
    fx = pd.DataFrame({"P": np.where(np.arange(12) == 6, 1.29, 1.30)}, index=days)
    p = panels.build(pd.DataFrame({"symbol": ["P"], "exchange": ["Catalist"], "asof": [days[0]]}), price_fx=fx)
    assert p.flags.loc[days[6], "P"] & panels.FLAGS["T"]
    assert np.isnan(p.ret.loc[days[6], "P"])


def test_later_prices_do_not_change_earlier_returns(monkeypatch):
    raw = [1.0, 1.01, 1.02, 12.0, 12.2, 150.0]
    full, _ = build(monkeypatch, raw)
    for k in (3, 4, 5):  # a run that ends before each later day
        part, _ = build(monkeypatch, raw[:k])
        pd.testing.assert_series_equal(part.iloc[: k - 1], full.iloc[: k - 1], check_freq=False)


def test_a_squeeze_outs_consolidated_last_close_never_sets_its_me(monkeypatch):
    """3676.T's last bar, on its squeeze-out's 2026-12-10, closes at 3.13 billion yen on no trade,
    three million times the day before: Yahoo's price on the consolidated basis, the count still
    the old one. That day's return is unknown, and its ME takes the close before it, which stands
    five sessions as any close does: never an ME that outweighs the market, which put every other
    stock under top90_cut, so UMD and STR of December 11, 14 and 15 had no big leg (-99.99)."""
    from factors.markets import top90_cut
    monkeypatch.setattr(panels, "STALE", 10**6)
    days = pd.bdate_range("2026-12-01", "2026-12-21")
    others = [f"S{i:02d}" for i in range(12)]
    last = days.get_loc(pd.Timestamp("2026-12-10"))
    close = np.r_[np.full(last, 1055.0), 3.130021e9]
    prices = pd.concat([pd.DataFrame({"date": days.repeat(12), "symbol": others * len(days), "close": 100.0, "adj_close": 100.0, "splits": 0.0, "volume": 1e5}),
                        pd.DataFrame({"date": days[: last + 1], "symbol": "3676.T", "close": close, "adj_close": close, "splits": 0.0,
                                      "volume": np.r_[np.full(last, 1e4), 0.0]})], ignore_index=True)
    shares = pd.DataFrame({"date": days[0], "symbol": [*others, "3676.T"], "shares": [*(1e8 * (i + 1) for i in range(12)), 22298802.0]})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares)
    p = panels.build(pd.DataFrame({"symbol": [*others, "3676.T"], "exchange": "Prime", "asof": days[0]}))
    assert p.flags.at[days[last], "3676.T"] & panels.FLAGS["U"] and np.isnan(p.ret.at[days[last], "3676.T"])
    carried = days[last:last + 6]  # the break, then five sessions with no bar of 3676.T
    assert (p.me.loc[carried, "3676.T"] == 1055.0 * 22298802.0).all() and p.me.loc[days[last + 6]:, "3676.T"].isna().all()
    for d in carried:
        me = p.me.loc[d].dropna()
        assert (me > top90_cut(pd.DataFrame({"me": me}))).sum() > 1, d  # big is the market's largest stocks, not 3676.T alone
    # a >5-session gap before a U-day does not get a second 5-session carry (no 11-session stale carry)
    gapped = pd.concat([prices[prices["symbol"] != "3676.T"], prices[prices["symbol"] == "3676.T"].iloc[[0, last]]], ignore_index=True)
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: gapped)
    pg = panels.build(pd.DataFrame({"symbol": [*others, "3676.T"], "exchange": "Prime", "asof": days[0]}))
    assert pd.isna(pg.me.loc[days[last], "3676.T"])


def test_a_crash_is_a_return_and_keeps_the_history_before_it(monkeypatch):
    ret, me = build(monkeypatch, [10.0, 10.1, 0.5, 0.52])
    assert ret.iloc[2] == pytest.approx(0.5 / 10.1 - 1)
    assert me.iloc[0] == pytest.approx(1000.0)


def test_a_special_dividend_takes_the_total_return_from_adj_close(monkeypatch):
    # a $12 dividend on a $20 stock: the close falls 59%, adj_close carries the 2.5% total return
    ret, me = build(monkeypatch, [20.0, 20.0, 8.2, 8.3], adj=[8.0, 8.0, 8.2, 8.3])
    assert ret.iloc[2] == pytest.approx(8.2 / 8.0 - 1)
    assert me.iloc[0] == pytest.approx(2000.0)


def test_an_adj_close_that_jumps_alone_is_an_error_and_the_close_return_stands(monkeypatch):
    ret, _ = build(monkeypatch, [10.0, 10.1, 10.2], adj=[3.0, 3.03, 10.2])
    assert ret.iloc[2] == pytest.approx(10.2 / 10.1 - 1)


def test_prices_yahoo_left_on_the_old_basis_of_a_split_recorded_by_the_next_session_are_rebased(monkeypatch):
    # a 1-for-50 reverse split recorded on day 3, but Yahoo adjusted only the bars from day 2 on
    split = [0, 0, 0, 0.02, 0]
    shares = pd.DataFrame({"date": [DAYS[0]], "symbol": ["A"], "shares": [5000.0]})  # reported before the split
    ret, me = build(monkeypatch, [1.1, 1.14, 55.5, 56.0, 57.0], splits=split, shares=shares)
    assert ret.iloc[2] == pytest.approx(55.5 / (1.14 * 50) - 1)
    assert me.iloc[1] == pytest.approx(1.14 * 5000)  # the pre-split close on the pre-split count
    assert me.iloc[3] == pytest.approx(56.0 * 100)


def test_a_split_recorded_within_a_month_after_the_break_explains_it_and_one_months_later_does_not(monkeypatch):
    # 2723.HK: a 10-for-1 on 2026-10-06 that Yahoo dates 10-16. What the night after the break
    # sealed (a -90% return) is restated the night the split is recorded (see pipeline._own)
    days = pd.bdate_range("2026-09-01", periods=60)
    close = np.where(np.arange(60) >= 25, 0.946, 10.0) * (1 + 0.001 * (np.arange(60) % 2))  # -90.5%
    ret, _ = build(monkeypatch, close, splits=np.where(np.arange(60) == 33, 10.0, 0.0), days=days)
    assert ret.iloc[25] == pytest.approx(close[25] * 10 / close[24] - 1)
    # NFE: Yahoo's 1-for-50 of September 2026 reaches back to January only: that stays a break
    ret, _ = build(monkeypatch, close, splits=np.where(np.arange(60) == 59, 10.0, 0.0), days=days)
    assert ret.iloc[25] == pytest.approx(close[25] / close[24] - 1)


def test_a_share_count_reported_later_does_not_set_an_earlier_days_me(monkeypatch):
    shares = pd.DataFrame({"date": [DAYS[2]], "symbol": ["A"], "shares": [100.0]})
    _, me = build(monkeypatch, [10.0, 10.0, 10.0, 10.0], shares=shares)
    assert me.iloc[:2].isna().all()
    assert me.iloc[2] == pytest.approx(1000.0)


JUNE = pd.Timestamp("2025-06-30")


def _june_inputs(monkeypatch, shares_by_symbol, close_by_symbol, lines=None):
    """A panel from November 2024 to August 2025 and FY2024 book equity of 50 for each symbol."""
    monkeypatch.setattr(panels, "STALE", 10**6)
    days = pd.bdate_range("2024-11-01", "2025-08-29")
    prices = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": c(days), "adj_close": c(days), "splits": 0.0})
                        for s, c in close_by_symbol.items()])
    shares = pd.concat([pd.DataFrame({"date": pd.to_datetime(list(sh)), "symbol": s, "shares": list(sh.values())})
                        for s, sh in shares_by_symbol.items()])
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares)
    syms = list(close_by_symbol)
    p = panels.build(pd.DataFrame({"symbol": syms, "exchange": "NYSE", "asof": days[0]}), lines=lines)
    fund = pd.DataFrame({"be": 50.0, "fye": pd.Timestamp("2024-12-31")}, index=pd.MultiIndex.from_product([syms, [2024]], names=["symbol", "fy"]))
    from factors.formation import Inputs
    return Inputs(p, {2025: fund}, tri=None)


def test_a_share_count_that_jumps_with_a_flat_price_puts_identity_in_doubt(monkeypatch):
    from factors.formation import bm
    flat = lambda days: np.full(len(days), 10.0)
    # RECYCLED is a muni fund's 24M shares until a bank's 686M take over in May (BNY in 2026);
    # LATER changes hands in August, after the formation, which June cannot know;
    # SPLIT does a 1-for-10 reverse split Yahoo never recorded: the close rises 10x as the count falls
    split_close = lambda days: np.where(days >= "2025-03-03", 100.0, 10.0)
    x = _june_inputs(monkeypatch,
                     {"RECYCLED": {"2024-11-01": 24e6, "2025-05-05": 686e6},
                      "LATER": {"2024-11-01": 600e6, "2025-08-01": 3e6},
                      "SPLIT": {"2024-11-01": 50e6, "2025-03-04": 5e6},
                      "STEADY": {"2024-11-01": 30e6, "2025-05-05": 31e6}},
                     {"RECYCLED": flat, "LATER": flat, "SPLIT": split_close, "STEADY": flat})
    got = bm(x, JUNE)
    assert sorted(got.index) == ["LATER", "SPLIT", "STEADY"]
    assert x.log["identity in doubt, out of the June sorts"][JUNE] == ["RECYCLED"]


def test_an_h_share_weighs_its_own_shares_and_prices_book_to_market_on_the_company(monkeypatch):
    from factors.formation import bm
    flat = lambda days: np.full(len(days), 10.0)
    # Yahoo's series for H counts its A shares too and drifts with the A/H premium; the quotes
    # say 100M H shares of a 400M-share company in March, 120M of 420M from July
    snaps = pd.DataFrame({"asof": pd.to_datetime(["2025-03-03", "2025-03-03", "2025-07-01"]), "symbol": ["H", "ONE", "H"],
                          "listed": [100e6, 30e6, 120e6], "company": [400e6, 30e6, 420e6]})
    x = _june_inputs(monkeypatch, {"H": {"2024-11-01": 380e6, "2025-03-03": 520e6}, "ONE": {"2024-11-01": 30e6}},
                     {"H": flat, "ONE": flat}, lines=snaps)
    me = x.panel.me["H"]
    assert (me[:"2025-06-30"] == 10 * 100e6).all()  # size and weights: the H shares; before March, the first snapshot's
    assert (me["2025-07-01":] == 10 * 120e6).all()  # each day the latest snapshot's, none later
    got = bm(x, JUNE)
    assert got.loc["H", "me"] == 10 * 100e6
    assert got.loc["H", "signal"] == pytest.approx(50 / (10 * 400e6))  # B/M: the whole company in December
    assert got.loc["ONE", "signal"] == pytest.approx(50 / (10 * 30e6))


def test_a_line_quoted_in_another_currency_is_converted_at_each_days_rate(monkeypatch):
    prices = pd.DataFrame({"date": DAYS[:3], "symbol": "J", "close": [10.0, 10.0, 11.0], "adj_close": [10.0, 10.0, 11.0], "splits": 0.0})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [DAYS[0]], "symbol": ["J"], "shares": [100.0]}))
    sgd_per_usd = pd.DataFrame({"J": [1.30, 1.40, 1.40]}, index=DAYS[:3])
    p = panels.build(pd.DataFrame({"symbol": ["J"], "exchange": ["Mainboard"], "asof": [DAYS[0]]}), price_fx=sgd_per_usd)
    assert p.ret["J"].iloc[1] == pytest.approx(1.40 / 1.30 - 1)  # a flat USD price, a stronger dollar
    assert p.me["J"].iloc[2] == pytest.approx(11.0 * 1.40 * 100)


def test_a_day_without_a_price_is_not_a_zero_return(monkeypatch):
    ret, _ = build(monkeypatch, [10.0, np.nan, np.nan, 11.0, 11.5])
    assert ret.iloc[1:3].isna().all()  # unknown, and not an observation for BAB's minimums
    assert ret.iloc[3] == pytest.approx(0.1)  # the next trade carries the move since the last


def test_a_usd_return_after_a_gap_converts_at_the_fx_move_since_the_last_trade():
    from factors.returns import to_usd
    days = pd.bdate_range("2026-06-22", periods=4)
    local = pd.DataFrame({"A": [np.nan, np.nan, np.nan, 0.1], "B": [np.nan, 0.0, 0.0, 0.0]}, index=days)
    usd = pd.Series([1.0, 1.1, 1.2, 1.32], index=days)  # USD per unit of the local currency
    priced = pd.DataFrame({"A": [True, False, False, True], "B": True}, index=days)
    got = to_usd(local, usd, priced)
    assert got.loc[days[3], "A"] == pytest.approx(1.1 * 1.32 / 1.0 - 1)
    assert got["B"].tolist()[1:] == pytest.approx([0.1, 1.2 / 1.1 - 1, 1.32 / 1.2 - 1])


def test_a_dilution_crash_stays_a_return_when_the_new_count_arrives_later(monkeypatch):
    # All 19 "unrecorded splits" the share count once found in the US were real crashes like this:
    # the close falls 60% and a report 20 sessions later shows 2.5x the shares
    days = pd.bdate_range("2025-08-01", periods=100)
    jump = 50
    close = np.where(np.arange(100) >= jump, 0.4, 1.0)
    shares = pd.DataFrame({"date": [days[0], days[jump + 20]], "symbol": "A", "shares": [4e7, 1e8]})
    ret, _ = build(monkeypatch, close, shares=shares, days=days)
    assert ret.iloc[jump] == pytest.approx(-0.6)


def test_an_unrecorded_bonus_issue_whose_count_comes_later_stays_a_return(monkeypatch):
    # Great Eastern: a 1-for-1 bonus issue Yahoo records as neither split nor dividend, the close
    # 25.80 -> 12.90 on 2025-07-14 and the count 473M -> 947M first reported on 07-21. The night
    # that seals 07-14 has no count to tell it from a crash, and a sealed day is never rebased.
    days = pd.bdate_range("2025-06-02", periods=80)
    shares = pd.DataFrame({"date": [days[0], days[35]], "symbol": "A", "shares": [473e6, 947e6]})
    ret, _ = build(monkeypatch, np.where(np.arange(80) >= 30, 12.9, 25.8), shares=shares, days=days)
    assert ret.iloc[30] == pytest.approx(-0.5)


def test_a_rise_with_no_share_change_stays_a_return(monkeypatch):
    days = pd.bdate_range("2025-10-01", periods=60)
    close = np.where(np.arange(60) >= 20, 8.0, 1.0)
    ret, _ = build(monkeypatch, close, days=days)
    assert ret.iloc[20] == pytest.approx(7.0)


def test_a_move_over_2x_the_next_day_takes_back_is_a_bad_print(monkeypatch):
    # ENSV 2025-10-29: 0.05 -> 0.0042 -> 0.042, a fall of 92% and a rise of 900% that net to -16%
    ret, _ = build(monkeypatch, [0.05, 0.05, 0.0042, 0.042, 0.043])
    assert np.isnan(ret.iloc[2])
    assert ret.iloc[3] == pytest.approx(0.042 / 0.05 - 1)


def test_share_reports_on_the_wrong_side_of_a_recorded_split_are_put_on_its_basis(monkeypatch):
    # 8053.T: a 4-for-1 split on day 40; Yahoo posts the new count two days early and a stale old
    # one three weeks after; Yahoo's closes are already on the post-split basis
    days = pd.bdate_range("2026-05-01", periods=80)
    shares = pd.DataFrame({"date": days[[0, 38, 55, 70]], "symbol": "A", "shares": [1190.0, 4760.0, 1190.0, 4760.0]})
    split = np.where(np.arange(80) == 40, 4.0, 0.0)
    ret, me = build(monkeypatch, np.full(80, 10.0), splits=split, shares=shares, days=days)
    assert me.dropna().round(6).unique().tolist() == [47600.0]  # one company, one count, all along


def _write_cache(tmp_path, monkeypatch, prices: dict, shares: dict) -> None:
    """A fetch cache on disk: one prices and one shares parquet per symbol, as Yahoo serves them today."""
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    for s, p in prices.items():
        write_atomic(tmp_path / "prices" / f"{s}.parquet", p)
    for s, sh in shares.items():
        write_atomic(tmp_path / "shares" / f"{s}.parquet", sh)


def _yahoo_today(days, real, splits=None, adjusted_from=0, adj=None):
    """Yahoo's bars today for a real close path: every bar before a split divided by its ratio,
    except bars before `adjusted_from`, which Yahoo left on the old basis (NFE's January 2026)."""
    splits = np.zeros(len(days)) if splits is None else np.asarray(splits, float)
    after = np.array([np.prod(np.where(splits[i + 1:] > 0, splits[i + 1:], 1.0)) for i in range(len(days))])
    after[:adjusted_from] = 1.0
    close = np.asarray(real, float) / after
    return pd.DataFrame({"date": days, "close": close, "adj_close": close if adj is None else adj, "splits": splits})


def test_a_build_as_of_any_day_matches_the_full_build_on_the_days_it_seals(monkeypatch, tmp_path):
    days = pd.bdate_range("2025-01-01", periods=140)
    n = len(days)
    walk = lambda seed, start: start * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.02, n)))
    ev = lambda i, q: np.where(np.arange(n) == i, q, 0.0)
    rows = lambda s, d, v: pd.DataFrame({"date": days[list(d)], "shares": [float(x) for x in v]})
    # DIV: adj_close only from day 30 (AVZO), with a 5% dividend on day 70
    div = walk(1, 20.0)
    div_adj = np.where(np.arange(n) >= 30, div * np.where(np.arange(n) < 70, 0.95, 1.0), np.nan)
    # TICK: a bad print on day 40 taken back after four sessions without a price, and one on day 90
    tick = walk(2, 10.0)
    tick[40], tick[41:45], tick[90] = tick[39] * 0.4, np.nan, tick[89] * 0.3
    # NFE: a 1-for-50 reverse split on day 120 that Yahoo applied back to day 60 only
    nfe = np.where(np.arange(n) >= 120, 50.0, 1.0) * walk(3, 1.1)
    # EARLY: a 4-for-1 split on day 90; Yahoo posts the new count on day 88 and the old one again on day 100
    early = np.where(np.arange(n) >= 90, 0.25, 1.0) * walk(4, 40.0)
    # GAP: no prices for eight sessions from day 50
    gap = walk(5, 30.0)
    gap[50:58] = np.nan
    # SPIN: a spin-off Yahoo books as a 3-for-1 split on day 70; the count does not change
    spin = np.where(np.arange(n) >= 70, 1 / 3, 1.0) * walk(6, 60.0)
    # SMALL: a spin-off Yahoo books as a 1.07-for-1 split on day 100, applied to every bar before it
    small = np.where(np.arange(n) >= 100, 1 / 1.07, 1.0) * walk(7, 45.0)
    prices = {
        "SMALL": _yahoo_today(days, small, ev(100, 1.07)),
        "DIV": _yahoo_today(days, div, adj=div_adj),
        "TICK": _yahoo_today(days, tick),
        "NFE": _yahoo_today(days, nfe, ev(120, 0.02), adjusted_from=60),
        "EARLY": _yahoo_today(days, early, ev(90, 4.0)),
        "GAP": _yahoo_today(days, gap),
        "SPIN": _yahoo_today(days, spin, ev(70, 3.0)),
    }
    prices = {s: p.dropna(subset=["close"]) for s, p in prices.items()}
    shares = {
        "SMALL": rows("SMALL", [0], [2e7]),
        "DIV": rows("DIV", [0, 60], [1e6, 1.01e6]),
        "TICK": rows("TICK", [0], [5e6]),
        "NFE": rows("NFE", [0, 100, 125], [5e8, 5.1e8, 1.02e7]),
        "EARLY": rows("EARLY", [0, 40, 88, 92, 100, 110], [1e7, 1e7, 4e7, 4e7, 1e7, 4e7]),
        "GAP": rows("GAP", [0], [2e6]),
        "SPIN": rows("SPIN", [0, 75], [3e6, 3e6]),
    }
    _write_cache(tmp_path, monkeypatch, prices, shares)
    listings = pd.DataFrame({"symbol": list(prices), "exchange": "NYSE", "asof": days[0]})
    full = panels.build(listings)
    for c in days[25::6]:
        part = panels.build(listings, asof=c)
        sealed = part.ret.index[:-1]  # the last day waits for its next session
        for f in ("ret", "me"):
            got, want = getattr(part, f).loc[sealed], getattr(full, f).loc[sealed, getattr(part, f).columns]
            pd.testing.assert_frame_equal(got, want, check_freq=False, obj=f"{f} as of {c:%Y-%m-%d}")


def test_reports_after_a_split_that_never_show_its_new_count_stand(monkeypatch):
    days = pd.bdate_range("2026-05-01", periods=120)
    # CTVA: a spin-off Yahoo booked as a 6.665-for-1 split on day 40; the count never changes
    split = np.where(np.arange(120) == 40, 6.665, 0.0)
    shares = pd.DataFrame({"date": days[[0, 42, 80]], "symbol": "A", "shares": [6.67e8, 6.67e8, 6.67e8]})
    _, me = build(monkeypatch, np.full(120, 50.0), splits=split, shares=shares, days=days)
    assert me.iloc[70] == pytest.approx(50.0 * 6.67e8)
    # SBET: a 1-for-12 reverse split on day 40, the new count on day 41, an offering on day 60
    split = np.where(np.arange(120) == 40, 1 / 12, 0.0)
    shares = pd.DataFrame({"date": days[[0, 41, 60]], "symbol": "A", "shares": [6.9e6, 5.75e5, 5.94e7]})
    _, me = build(monkeypatch, np.full(120, 5.0), splits=split, shares=shares, days=days)
    assert me.iloc[100] == pytest.approx(5.0 * 5.94e7)  # not divided by 12


def test_a_count_lagging_a_recorded_split_is_no_identity_jump(monkeypatch):
    # 7011.T, March 2024: a 10-for-1 split, the old count reported again on the ex-date and the
    # new one two weeks later. The median steps down 10x and back: the split's lag, not a new security
    days = pd.bdate_range("2024-01-02", periods=120)
    split = np.where(np.arange(120) == 60, 10.0, 0.0)
    shares = pd.DataFrame({"date": days[[0, 60, 72]], "symbol": "A", "shares": [3.36e8, 3.36e8, 3.36e9]})
    prices = pd.DataFrame({"date": days, "symbol": "A", "close": 500.0, "adj_close": 500.0, "splits": split})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares)
    p = panels.build(pd.DataFrame({"symbol": ["A"], "exchange": ["Prime"], "asof": [days[0]]}))
    assert p.share_jumps.empty


def test_a_move_of_exactly_2x_is_judged_the_same_on_any_split_basis(monkeypatch, tmp_path):
    # CAPS 2019 on today's basis: 20 -> 10 -> 10 -> 20 -> 10. Put back on the basis before its
    # 1-for-30 of 2026, log(2) lands a hair above the bad-print threshold instead of on it
    days = pd.bdate_range("2019-07-29", periods=40)
    close = np.array([20.0, 20.0, 10.0, 10.0, 20.0] + [10.0] * 35)
    bars = pd.DataFrame({"date": days, "close": close, "adj_close": close, "splits": np.where(np.arange(40) == 30, 1 / 30, 0.0)})
    _write_cache(tmp_path, monkeypatch, {"A": bars}, {"A": pd.DataFrame({"date": days[:1], "shares": [1e6]})})
    listings = pd.DataFrame({"symbol": ["A"], "exchange": "NYSE", "asof": days[0]})
    full, part = panels.build(listings), panels.build(listings, asof=days[20])
    pd.testing.assert_series_equal(part.ret["A"].iloc[:19], full.ret["A"].iloc[:19], check_freq=False)


def test_a_share_count_jump_before_a_ticker_has_any_price_is_not_flagged(monkeypatch):
    # LIFE: a recycled ticker whose cached prices start in 2026, with the old holder's counts from 2019
    monkeypatch.setattr(panels, "STALE", 10**6)
    days = pd.bdate_range("2019-06-03", periods=300)
    prices = pd.concat([pd.DataFrame({"date": days[250:], "symbol": "A", "close": 10.0, "adj_close": 10.0, "splits": 0.0}),
                        pd.DataFrame({"date": days, "symbol": "B", "close": 5.0, "adj_close": 5.0, "splits": 0.0})])
    shares = pd.DataFrame({"date": days[[0, 60, 0]], "symbol": ["A", "A", "B"], "shares": [1e6, 1e8, 1e6]})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares)
    p = panels.build(pd.DataFrame({"symbol": ["A", "B"], "exchange": "NYSE", "asof": days[0]}))
    assert p.share_jumps.empty and int(p.flags.to_numpy().sum()) == 0


def test_a_replay_leaves_bars_yahoo_has_not_put_on_a_later_splits_basis(monkeypatch, tmp_path):
    # JAGX: a 1-for-15 recorded on day 60 that Yahoo has not applied to the bars before it, so
    # they still jump 15x on day 62. A build as of day 40 sees those bars as they were
    days = pd.bdate_range("2026-06-01", periods=80)
    real = 70.0 * np.exp(np.cumsum(np.random.default_rng(3).normal(0, 0.02, 80)))
    yahoo = real * np.where(np.arange(80) >= 62, 15.0, 1.0)
    bars = pd.DataFrame({"date": days, "close": yahoo, "adj_close": yahoo, "splits": np.where(np.arange(80) == 60, 1 / 15, 0.0)})
    _write_cache(tmp_path, monkeypatch, {"A": bars}, {"A": pd.DataFrame({"date": days[:1], "shares": [3e6]})})
    listings = pd.DataFrame({"symbol": ["A"], "exchange": "NYSE", "asof": days[0]})
    full, part = panels.build(listings), panels.build(listings, asof=days[40])
    pd.testing.assert_series_equal(part.me["A"].iloc[:39], full.me["A"].iloc[:39], check_freq=False, rtol=1e-9)


def test_a_boards_day_yahoo_has_for_a_few_of_its_stocks_only_is_dropped(monkeypatch):
    days = pd.bdate_range("2025-07-28", periods=5)  # Monday to Friday; Yahoo has Thursday's TWSE for B only
    rows = [(d, s, 10.0 + i) for i, d in enumerate(days) for s in "ABCD" if not (i == 3 and s in "AC")]
    prices = pd.DataFrame(rows, columns=["date", "symbol", "close"]).assign(adj_close=lambda d: d["close"], splits=0.0)
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]] * 4, "symbol": list("ABCD"), "shares": 1.0}))
    p = panels.build(pd.DataFrame({"symbol": list("ABCD"), "exchange": ["TWSE"] * 3 + ["SGX"], "asof": days[0]}))
    assert np.isnan(p.ret.loc[days[3], "B"])
    assert p.ret.loc[days[4], "B"] == pytest.approx(14 / 12 - 1)  # Friday's return spans Thursday too
    assert p.ret.loc[days[3], "D"] == pytest.approx(13 / 12 - 1)  # another board's Thursday stands


def test_a_count_stands_two_years_whatever_other_stocks_report():
    # CVNA posted no count for a year: its last one stands up to two years, a span other stocks'
    # report dates must not shorten (a build of a few symbols would read it longer than the market's)
    days = pd.bdate_range("2023-01-02", "2025-03-31")
    close = pd.DataFrame({"A": 10.0, "B": 20.0}, index=days)
    raw = pd.DataFrame({"date": pd.to_datetime(["2023-01-02"]), "symbol": "A", "shares": 1e6})
    busy = pd.DataFrame({"date": pd.date_range("2023-01-02", "2025-03-31"), "symbol": "B", "shares": 2e6})
    alone = panels._shares(raw, pd.DataFrame(index=days), close[["A"]], days)[0]["A"]
    beside = panels._shares(pd.concat([raw, busy]), pd.DataFrame(index=days), close, days)[0]["A"]
    pd.testing.assert_series_equal(alone, beside)
    assert alone["2024-12-30"] == 1e6 and np.isnan(alone["2025-02-14"])  # two years, then the 21-day median


def test_a_close_unchanged_for_ten_sessions_is_stale_from_its_first_repeat(monkeypatch):
    # 000300.KS: one price from its first bar, every day; a stock that repeats a price for a
    # week is an illiquid one, and its zero returns stand
    days = pd.bdate_range("2026-07-20", periods=20)
    close = [5.0, 5.0, 5.0, 5.0, 6.0] + [7.0] * 12 + [8.0, 8.4, 8.0]
    prices = pd.DataFrame({"date": days, "symbol": "A", "close": close, "adj_close": close, "splits": 0.0})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]], "symbol": ["A"], "shares": [1e6]}))
    p = panels.build(pd.DataFrame({"symbol": ["A"], "exchange": ["KOSPI"], "asof": [days[0]]}))
    ret = p.ret["A"]
    assert ret.iloc[1:4].tolist() == [0.0, 0.0, 0.0]  # four days at 5: not stale
    # the first 7.0 is a trade; its eleven repeats are unknown, and the next trade carries the move
    assert ret.iloc[5] == pytest.approx(7 / 6 - 1) and ret.iloc[6:17].isna().all() and ret.iloc[17] == pytest.approx(8 / 7 - 1)
    assert (p.flags["A"].iloc[6:17] & panels.FLAGS["S"]).all() and not (p.flags["A"].drop(p.flags.index[6:17]) & panels.FLAGS["S"]).any()
    # known on the night of the tenth 7.0, when it changes the eight repeats before
    assert ("A", days[14]) in set(zip(p.events["symbol"], p.events["date"]))


def test_a_count_reported_before_the_first_price_takes_every_split_since(monkeypatch):
    # ACET's last count before its 1-for-7 of 2020-09-16 is dated 2019-04-03, before the cache's
    # first bar: it is on the old basis whatever other stocks report
    days = pd.bdate_range("2019-06-03", periods=300)
    split = np.where(np.arange(300) == 200, 1 / 7, 0.0)
    shares = pd.DataFrame({"date": pd.to_datetime(["2019-04-03", str(days[205].date())]), "symbol": "A", "shares": [7e6, 1e6]})
    close = 70.0 * (1 + 0.001 * (np.arange(300) % 2))  # on Yahoo's basis after the split
    _, me = build(monkeypatch, close, splits=split, shares=shares, days=days)
    assert me.iloc[100] == pytest.approx(close[100] * 1e6)


def test_a_line_quoted_in_another_currency_is_stale_on_its_quoted_price(monkeypatch):
    # a suspended USD line on SGX: its USD close repeats while the SGD it converts to moves with FX
    days = pd.bdate_range("2026-07-20", periods=14)
    close = [5.0] + [6.0] * 13
    prices = pd.DataFrame({"date": days, "symbol": "J", "close": close, "adj_close": close, "splits": 0.0})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]], "symbol": ["J"], "shares": [1e6]}))
    fx = pd.DataFrame({"J": 1.3 + 0.001 * np.arange(14)}, index=days)
    p = panels.build(pd.DataFrame({"symbol": ["J"], "exchange": ["Mainboard"], "asof": [days[0]]}), price_fx=fx)
    assert p.ret["J"].iloc[2:].isna().all()


def test_a_count_posted_weeks_before_its_split_stands_for_the_old_one_until_the_ex_date(monkeypatch):
    # 6919.TW: a 10-for-1 on 2025-07-14 whose new count Yahoo dates 06-10, 34 days early; Yahoo's
    # closes are on the post-split basis
    days = pd.bdate_range("2025-05-01", periods=80)
    split = np.where(days == "2025-07-14", 10.0, 0.0)
    shares = pd.DataFrame({"date": pd.to_datetime(["2025-05-01", "2025-06-10", "2025-07-20"]), "symbol": "A", "shares": [1e8, 1e9, 1e9]})
    _, me = build(monkeypatch, np.full(80, 10.0), splits=split, shares=shares, days=days)
    assert me.dropna().round(0).unique().tolist() == [1e10]  # one company, one count, all along


def test_a_ticker_yahoo_moved_keeps_the_counts_reported_under_the_old_one(monkeypatch):
    # Kyushu Electric: prices from 2019 under 642A.T, counts until October 2026 under 9508.T
    days = pd.bdate_range("2026-09-01", periods=30)
    prices = pd.DataFrame({"date": days, "symbol": "NEW", "close": 10.0 * (1 + 0.001 * (np.arange(30) % 2)), "adj_close": 10.0, "splits": 0.0})
    shares = pd.DataFrame({"date": pd.to_datetime(["2026-08-01", "2026-09-25"]), "symbol": ["OLD", "NEW"], "shares": [5e8, 5e8]})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices[prices["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares[shares["symbol"].isin(symbols) & (shares["date"] <= (asof or days[-1]))])
    from factors.issuers import issuers
    ids = issuers(pd.DataFrame({"symbol": ["OLD", "NEW"], "name": "Kyushu Electric Power", "exchange": "Prime", "source": "data_j",
                                "asof": pd.to_datetime(["2026-08-03", "2026-08-31"])}), "JP")
    assert ids.moved == {"OLD": "NEW"}
    p = panels.build(ids.listings, issuers=ids)
    assert p.me["OLD"].notna().all()  # the issuer keeps its first ticker's id
    # replayed before the new ticker reported anything: the old one's counts alone
    p = panels.build(ids.listings, asof=days[15], issuers=ids)
    assert p.me["OLD"].notna().all()


def test_a_recycled_tickers_earlier_issuer_never_lends_the_later_one_its_share_counts(monkeypatch):
    """PARA's share reports until Banzai listed under it (the copy of 2026-09-16) are Paramount's,
    687M; Banzai's own, under BNZI, which moved onto PARA, are 19M. PARA's bars before then are
    Banzai's, so its ME is Banzai's price times Banzai's count, never Paramount's: issuer
    isolation covers share counts too (GPT final P1-2, PARA on 2025-06-30). Yahoo's PARA file holds
    Banzai's history through today, as it does in the research cache."""
    days = pd.bdate_range("2025-06-02", "2026-10-30")
    prices = pd.DataFrame({"date": days, "symbol": "PARA", "close": 2.0 * (1 + 0.001 * (np.arange(len(days)) % 2)), "adj_close": 2.0, "splits": 0.0})
    shares = pd.DataFrame({"date": pd.to_datetime(["2024-11-01", "2025-05-01", "2025-05-15", "2026-10-01"]),
                           "symbol": ["PARA", "PARA", "BNZI", "PARA"], "shares": [6.87e8, 6.87e8, 1.91e7, 2.2e7]})
    kept = lambda asof: prices["date"] < pd.Timestamp(asof).normalize() if asof is not None else True  # a replay's bars (yf.load_prices)
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices[prices["symbol"].isin(symbols) & kept(asof)])
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares[shares["symbol"].isin(symbols)])
    from factors.issuers import issuers
    copy = lambda day, rows: pd.DataFrame({"symbol": [s for s, _ in rows], "name": [n for _, n in rows], "exchange": "NASDAQ",
                                           "asof": pd.Timestamp(day), "source": "nasdaqlisted"})
    banzai = "Banzai International, Inc."
    ids = issuers(pd.concat([copy("2025-06-02", [("BNZI", banzai), ("PARA", "Paramount Global")]), copy("2025-08-21", [("BNZI", banzai)]),
                             copy("2026-09-16", [("PARA", banzai)])]), "US")
    assert ids.moved == {"BNZI": "PARA"}
    p = panels.build(ids.listings, issuers=ids)
    assert p.me.loc["2025-06-30", "BNZI"] == pytest.approx(prices.set_index("date").loc["2025-06-30", "close"] * 1.91e7)
    assert "PARA" not in p.me.columns or p.me["PARA"].isna().all()  # Paramount: no bars of its own
    # a replay of a night before Banzai's copy on PARA reads the moved history too, as the research
    # cache holds it (Yahoo switched before files were set aside), never BNZI's old file
    assert ids.prices(pd.Timestamp("2025-07-01")).set_index("symbol").loc["BNZI", "ticker"] == "PARA"


def test_a_price_repeated_with_trades_is_a_price_not_a_stale_one(monkeypatch):
    """ComfortDelGro on SGX: one close for days on end, with shares changing hands each day. Its
    zero returns stand; the same closes with no volume are a suspension Yahoo repeats."""
    days = pd.bdate_range("2026-07-20", periods=16)
    close = [5.0] + [6.0] * 14 + [6.1]
    prices = pd.DataFrame({"date": days, "symbol": "A", "close": close, "adj_close": close, "splits": 0.0, "volume": 1e5})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]], "symbol": ["A"], "shares": [1e6]}))
    listing = pd.DataFrame({"symbol": ["A"], "exchange": ["Mainboard"], "asof": [days[0]]})
    p = panels.build(listing)
    assert p.ret["A"].iloc[2:15].eq(0.0).all() and not (p.flags["A"] & panels.FLAGS["S"]).any()
    prices["volume"] = [1e5] + [0.0] * 14 + [1e5]
    p = panels.build(listing)
    assert p.ret["A"].iloc[2:15].isna().all() and p.ret["A"].iloc[15] == pytest.approx(6.1 / 6 - 1)


def test_a_class_whose_firm_is_counted_under_another_is_flagged(monkeypatch):
    """one_class keeps one class of a firm a day; the others are flagged C, so a later night that
    moves the firm to another class can take the ME off the one sealed before."""
    days = pd.bdate_range("2025-07-01", periods=4)
    prices = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": 10.0 + np.arange(4) * 0.1, "adj_close": 10.0 + np.arange(4) * 0.1,
                                      "splits": 0.0, "volume": 1e5}) for s in ("GOOG", "GOOGL")])
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]] * 2, "symbol": ["GOOG", "GOOGL"], "shares": [1e9, 1e9]}))
    p = panels.build(pd.DataFrame({"symbol": ["GOOG", "GOOGL"], "exchange": "NASDAQ", "asof": days[0]}),
                     firms={2025: pd.Series({"GOOG": "GOOG", "GOOGL": "GOOG"})})
    assert p.me["GOOG"].notna().all() and p.me["GOOGL"].isna().all()
    assert (p.flags["GOOGL"] & panels.FLAGS["C"]).all() and not (p.flags["GOOG"] & panels.FLAGS["C"]).any()


def test_one_class_reads_each_days_listing_where_a_line_has_quote_counts(monkeypatch):
    """Swire-like A and B classes, both H-share-style lines with quote counts, and only B listed:
    B carries the firm. The quote's line counts once took the listing's place (Gemini P1-A)."""
    days = pd.bdate_range("2025-07-01", periods=3)
    prices = pd.concat([pd.DataFrame({"date": days, "symbol": s, "close": [10.0, 10.1, 10.2], "adj_close": [10.0, 10.1, 10.2],
                                      "splits": 0.0, "volume": 1e5}) for s in ("0019.HK", "0087.HK")])
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]] * 2, "symbol": ["0019.HK", "0087.HK"], "shares": [9e8, 9e8]}))
    lines = pd.DataFrame({"asof": days[0], "symbol": ["0019.HK", "0087.HK"], "listed": [5e8, 4e8], "company": [9e8, 9e8]})
    listed = pd.DataFrame({"0019.HK": False, "0087.HK": True}, index=days)
    p = panels.build(pd.DataFrame({"symbol": ["0019.HK", "0087.HK"], "exchange": "Main", "asof": days[0]}), lines=lines, listed=listed,
                     firms={2025: pd.Series({"0019.HK": "0019.HK", "0087.HK": "0019.HK"})})
    assert p.me["0019.HK"].isna().all() and p.me["0087.HK"].notna().all()


def test_a_run_of_one_close_in_which_a_repeat_traded_is_a_price(monkeypatch):
    """No volume for eleven sessions of one close, then shares change hands at it: the run was a
    thin stock's price all along, not a stale one. The night of the tenth close it looked stale,
    and the night of the trade says otherwise, so both nights are events."""
    days = pd.bdate_range("2026-07-20", periods=15)
    close = [5.0] + [6.0] * 13 + [6.1]
    volume = [1e5, 1e5] + [0.0] * 11 + [500.0, 1e5]
    prices = pd.DataFrame({"date": days, "symbol": "A", "close": close, "adj_close": close, "splits": 0.0, "volume": volume})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices)
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: pd.DataFrame({"date": [days[0]], "symbol": ["A"], "shares": [1e6]}))
    p = panels.build(pd.DataFrame({"symbol": ["A"], "exchange": ["Mainboard"], "asof": [days[0]]}))
    assert p.ret["A"].iloc[2:14].eq(0.0).all() and not (p.flags["A"] & panels.FLAGS["S"]).any()
    assert {days[10], days[13]} <= set(p.events.loc[p.events["symbol"] == "A", "date"])


def test_a_pooled_markets_lines_are_cleaned_on_their_home_sessions(monkeypatch):
    """HKSG pools Hong Kong and Singapore on one calendar. A Hong Kong line's bad print and its
    reversal, or its run of one untraded close, are judged over Hong Kong's sessions: a day only
    Singapore trades does not break them (Gemini P1-F)."""
    days = pd.bdate_range("2025-06-02", periods=20)
    hk = days.drop(days[8])  # a Hong Kong holiday on which Singapore trades
    bad = np.where(hk == days[7], 30.0, 10.0)  # the session before the holiday, reversed the one after
    flat = np.r_[np.full(12, 5.0), 5.0 + 0.1 * np.arange(1, len(hk) - 11)]  # one close, untraded, across the holiday
    rows = lambda s, d, c, v: pd.DataFrame({"date": d, "symbol": s, "close": c, "adj_close": c, "splits": 0.0, "volume": v})
    prices = pd.concat([rows("X.HK", hk, bad, 100.0), rows("Y.HK", hk, flat, np.where(np.arange(len(hk)) < 12, 0.0, 100.0)),
                        rows("Z.SI", days, 1.0 + 0.01 * np.arange(len(days)), 100.0)], ignore_index=True)
    shares = pd.DataFrame({"date": days[0], "symbol": ["X.HK", "Y.HK", "Z.SI"], "shares": 100.0})
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: prices[prices["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "load_shares", lambda symbols, asof=None: shares[shares["symbol"].isin(symbols)])
    listings = pd.DataFrame({"symbol": ["X.HK", "Y.HK", "Z.SI"], "exchange": ["Main Board", "Main Board", "Mainboard"],
                             "asof": days[0], "home": ["HK", "HK", "SG"]})
    p = panels.build(listings)
    assert p.flags.at[days[7], "X.HK"] & panels.FLAGS["T"]
    assert (p.flags["Y.HK"] & panels.FLAGS["S"]).astype(bool).sum() == 11
    assert p.ret.loc[days[9], "Z.SI"] == pytest.approx(1.09 / 1.08 - 1)  # Singapore's own sessions untouched


def test_days_before_the_first_june_take_the_first_junes_classes():
    """The price history starts on 2019-06-03, in June 2018's year, which has no class map:
    those sessions take June 2019's, so a firm's classes are not counted twice (Gemini P2-B)."""
    days = pd.bdate_range("2019-06-03", "2019-07-05")
    me = pd.DataFrame({"GOOG": 1e12, "GOOGL": 1e12}, index=days)
    got = panels.one_class(me, {2019: pd.Series({"GOOG": "GOOG", "GOOGL": "GOOG"})})
    assert got["GOOGL"].isna().all() and got["GOOG"].notna().all()


def test_a_symbol_first_cached_after_a_session_never_moves_the_night_that_session_arrived():
    """December 3's session reached the cache on December 7 for the whole market. A symbol first
    fetched on December 4, its history included, holds a bar of December 3 from then: the session
    still arrived on the 7th, since only symbols the cache held before a day date its arrival, and
    of the market only the new symbol's history before its first night came late (Gemini 6f P0-1)."""
    days = pd.bdate_range("2026-12-01", periods=6)
    seen = pd.DatetimeIndex([pd.NaT, *(days[1:] + pd.offsets.BDay(1))]).to_series().reset_index(drop=True)
    seen[2] = pd.Timestamp("2026-12-07")
    market = pd.concat([pd.DataFrame({"date": days, "symbol": f"S{k}", "close": 10.0, "seen": seen.to_numpy()}) for k in range(5)])
    new = pd.DataFrame({"date": days[:3], "symbol": "NEW", "close": 20.0, "seen": pd.Timestamp("2026-12-04")})
    _, before, _ = panels._arrivals(market, days)
    _, after, late = panels._arrivals(pd.concat([market, new]), days)
    pd.testing.assert_series_equal(after, before)
    assert after[days[2]] == pd.Timestamp("2026-12-07")
    assert set(late["symbol"]) == {"NEW"} and sorted(late["date"]) == list(days[:2])
