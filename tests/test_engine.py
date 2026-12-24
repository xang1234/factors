"""The engine on a synthetic universe whose answers are worked out by hand."""

import dataclasses
import numpy as np
import pandas as pd
import pytest

from factors.issuers import issuers
from factors.formation import sort_2x3
from factors.markets import MARKETS, top90_cut
from factors.pipeline import vwc_cap
from factors.returns import FACTORS, portfolios
from factors.sources import boj, kf, yf

US = MARKETS["US"]


def universe() -> pd.DataFrame:
    # NYSE ME 1..10 sets the size cut at the median 5.5; NYSE signals 1..10 set the
    # 30th/70th percentile cuts at 3.7 and 7.3. NASDAQ stocks never move the cuts.
    nyse = pd.DataFrame({"me": np.arange(1.0, 11), "signal": np.arange(1.0, 11), "exchange": "NYSE"},
                        index=[f"N{i}" for i in range(1, 11)])
    nasdaq = pd.DataFrame({"me": [100.0, 0.5, 6.0], "signal": [0.0, 99.0, 5.0], "exchange": "NASDAQ"},
                          index=["Q1", "Q2", "Q3"])
    return pd.concat([nyse, nasdaq])


def test_buckets_use_nyse_breakpoints_only():
    d = sort_2x3(universe(), US)
    assert d.loc[["N1", "N5", "N6", "N10"], "size"].tolist() == ["S", "S", "B", "B"]
    assert d.loc[["N3", "N4", "N7", "N8"], "bucket"].tolist() == ["L", "M", "M", "H"]
    # a NASDAQ giant is big with a low signal, a NASDAQ micro is small and high
    assert d.loc["Q1", ["size", "bucket"]].tolist() == ["B", "L"]
    assert d.loc["Q2", ["size", "bucket"]].tolist() == ["S", "H"]
    assert d.loc["Q3", ["size", "bucket"]].tolist() == ["B", "M"]


def test_size_cut_counts_nyse_stocks_outside_the_sort():
    # two NYSE giants with no signal (say, negative book equity) still move the NYSE median
    # from 5.5 to 6.5, so N6 turns small
    eligible = universe()
    giants = pd.DataFrame({"me": [50.0, 60.0], "exchange": "NYSE"}, index=["G1", "G2"])
    everyone = pd.concat([eligible[["me", "exchange"]], giants])
    d = sort_2x3(eligible, US, everyone)
    assert d.loc[["N6", "N7"], "size"].tolist() == ["S", "B"]


def test_the_stock_on_a_breakpoint_is_not_above_it():
    # 331 firms put the 70th percentile on the 231st's own signal, and floats put 0.7 * 330 a hair under 231
    d = pd.DataFrame({"signal": np.arange(331) / 7, "me": 1.0, "exchange": "NYSE"}, index=[f"S{i}" for i in range(331)])
    got = sort_2x3(d, US)
    assert got.loc[["S231", "S232"], "bucket"].tolist() == ["M", "H"]


def test_vwc_caps_weights_at_the_formation_days_cap():
    from factors.returns import capped
    f = pd.Timestamp("2025-06-30")
    m = sort_2x3(universe(), US).rename_axis("symbol").reset_index().assign(formation=f, sort="BM")
    d = capped(m, pd.Series([1.0, 8.2], index=[f - pd.Timedelta(days=1), f])).set_index("symbol")
    assert d.loc[["Q1", "N10", "N5"], "me_cap"].tolist() == [8.2, 8.2, 5.0]
    assert d.loc["Q1", "me"] == 100.0  # vw keeps the full ME


def test_vwc_cap_is_nyse_80th_percentile_on_each_days_listing():
    days = pd.to_datetime(["2025-06-30", "2026-06-30"])
    me = pd.DataFrame({f"N{i}": float(i) for i in range(1, 11)} | {"X": 1000.0}, index=days)
    # X trades on NASDAQ in 2025 and on NYSE by 2026, which moves the 2026 cap
    nyse = [f"N{i}" for i in range(1, 11)]
    listings = pd.DataFrame({"symbol": [*nyse, "X", *nyse, "X"], "exchange": ["NYSE"] * 10 + ["NASDAQ"] + ["NYSE"] * 11,
                             "asof": [days[0]] * 11 + [days[1]] * 11, "source": "list"})
    cap = vwc_cap(US, me, listings)
    assert cap.tolist() == pytest.approx([8.2, 9.0])  # 80th percentile of 1..10, then of 1..10 and 1000


def _membership(sort: str) -> pd.DataFrame:
    # one stock per 2x3 cell; small cells hold ME 1, big cells ME 3
    cells = [(s, b) for s in "SB" for b in "LMH"]
    return pd.DataFrame({
        "formation": pd.Timestamp("2025-06-30"), "sort": sort,
        "symbol": [f"{s}{b}" for s, b in cells], "size": [s for s, _ in cells], "bucket": [b for _, b in cells],
        "me": [1.0 if s == "S" else 3.0 for s, _ in cells], "me_cap": 1.0,
    })


def test_hml_is_average_high_minus_average_low():
    days = pd.to_datetime(["2025-07-01", "2025-07-02"])
    ret = pd.DataFrame({"SL": [0.01, 0.0], "SM": [0.02, 0.0], "SH": [0.05, 0.0],
                        "BL": [-0.01, 0.0], "BM": [0.00, 0.0], "BH": [0.03, 0.0]}, index=days)
    p = portfolios(ret, _membership("BM"), "vw")
    # HML = (SH + BH)/2 - (SL + BL)/2 = (0.05 + 0.03)/2 - (0.01 - 0.01)/2
    assert FACTORS["HML"](p).iloc[0] == pytest.approx(0.04)


def test_weights_drift_buy_and_hold_from_formation_me():
    days = pd.to_datetime(["2025-07-01", "2025-07-02"])
    m = pd.DataFrame({"formation": pd.Timestamp("2025-06-30"), "sort": "BM", "symbol": ["A", "B"],
                      "size": "B", "bucket": "H", "me": [1.0, 1.0], "me_cap": [1.0, 1.0]})
    ret = pd.DataFrame({"A": [1.0, 0.10], "B": [0.0, -0.20]}, index=days)
    p = portfolios(ret, m, "vw")[("BM", "B", "H")]
    # day 1 equal weights: (1.0 + 0.0)/2. Day 2 A has doubled, weights 2:1: (2*0.10 - 0.20)/3
    assert p.tolist() == pytest.approx([0.5, 0.0])


def test_stock_without_return_drops_out_of_the_average():
    days = pd.to_datetime(["2025-07-01", "2025-07-02"])
    m = pd.DataFrame({"formation": pd.Timestamp("2025-06-30"), "sort": "BM", "symbol": ["A", "B"],
                      "size": "S", "bucket": "L", "me": [1.0, 3.0], "me_cap": [1.0, 3.0]})
    ret = pd.DataFrame({"A": [0.10, 0.10], "B": [0.02, np.nan]}, index=days)  # B delisted after day 1
    p = portfolios(ret, m, "vw")[("BM", "S", "L")]
    assert p.tolist() == pytest.approx([(0.10 + 3 * 0.02) / 4, 0.10])


def test_international_size_cut_leaves_the_bottom_tenth_of_me_small():
    d = pd.DataFrame({"me": [90.0, 4.0, 3.0, 2.0, 1.0]})
    assert top90_cut(d) == 4.0  # 1+2+3+4 = 10% of 100; the 90 stock is the only big one


def test_yen_rf_accrues_the_previous_days_call_rate_over_calendar_days(monkeypatch):
    days = pd.to_datetime(["2026-06-25", "2026-06-26", "2026-06-29"])  # Thursday, Friday, Monday
    monkeypatch.setattr(boj, "call_rate", lambda asof=None: pd.Series([0.5, 0.73, 0.9], index=days))
    rf = boj.daily_rf(days)
    assert np.isnan(rf.iloc[0])
    assert rf.iloc[1:].tolist() == pytest.approx([0.5 / 100 / 365, 3 * 0.73 / 100 / 365])


def test_a_day_without_a_published_rate_carries_the_rate_not_the_return(monkeypatch):
    # the bank publishes nothing for Friday, a session; Monday holds three days at Thursday's rate
    days = pd.to_datetime(["2026-06-24", "2026-06-25", "2026-06-26", "2026-06-29", "2026-06-30"])
    monkeypatch.setattr(boj, "call_rate", lambda asof=None: pd.Series([0.5, 0.73], index=days[:2]))
    rf = boj.daily_rf(days)
    assert rf.iloc[1:].tolist() == pytest.approx([0.5 / 36500, 0.73 / 36500, 3 * 0.73 / 36500, 0.73 / 36500])
    assert rf.attrs["through"] == days[1]  # the last rate published, for the CSV's preamble


def test_fx_at_the_end_of_a_day_is_the_close_yahoo_dates_the_next_day(monkeypatch):
    # Yahoo's JPY=X close dated D is the rate at 23:00 UTC on D-1, before Tokyo opens on D
    bars = pd.DataFrame({"date": pd.to_datetime(["2026-06-25", "2026-06-26", "2026-06-29"]), "close": [100.0, 125.0, 200.0]})
    monkeypatch.setattr(yf, "_todo", lambda kind, symbols: [])  # the pair is cached: no fetch, whatever the real cache holds
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: bars)
    days = pd.to_datetime(["2026-06-25", "2026-06-26", "2026-06-29"])
    assert (1 / yf.usd_per_unit("JPY", days)).tolist() == [125.0, 200.0, 200.0]  # the last day takes the latest quote


def test_a_june_whose_30th_is_a_holiday_turns_on_its_last_session():
    from factors.panel import june_year
    days = pd.to_datetime(["2027-06-28", "2027-06-29", "2027-07-01", "2027-07-02"])  # shut on Wednesday the 30th
    assert june_year(days).tolist() == [2026, 2027, 2027, 2027]
    assert june_year(days[1:2], days).tolist() == [2027]  # one day, judged on the market's calendar


def test_a_company_with_several_classes_is_counted_once_under_one_class():
    from factors.panel import one_class
    days = pd.to_datetime(["2025-06-27", "2025-06-30", "2025-07-01"])
    # Yahoo gives every class the company's total count (33 of 33 US dual-class firms), so each
    # class's "ME" is the company's, whatever the classes' prices or report dates do
    me = pd.DataFrame({"GOOG": [2000.0, 2100.0, np.nan], "GOOGL": [1990.0, 2110.0, 2120.0],
                       "FOXA": [30.0, 30.0, 31.0], "FOX": [28.0, 26.0, 27.0]}, index=days)
    firms = {2024: pd.Series({"GOOG": "GOOG", "GOOGL": "GOOG", "FOXA": "FOX", "FOX": "FOX"}),
             2025: pd.Series({"GOOG": "GOOG", "GOOGL": "GOOG", "FOXA": "FOX", "FOX": "FOX"})}
    got = one_class(me, firms)
    assert got.notna().sum(axis=1).tolist() == [2, 2, 2]
    assert got.loc[days[0], ["GOOG", "FOX"]].tolist() == [2000.0, 28.0]  # the first class alphabetically
    assert got.loc[days[2], "GOOGL"] == 2120.0  # the next class stands in on a day the first has no price


def test_identical_statements_join_classes_only_under_one_company_name_listed_that_june(monkeypatch):
    from factors import pipeline
    # one statements vintage, fetched on 2026-11-30, gives identical statements under each pair
    pairs = [("GOOG", "GOOGL", 4e11), ("SO", "SONN", 1.5e11), ("ACHV", "QUIT", 2e8), ("BNZI", "PARA", 9e7)]
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2024-12-31"), v) for a, b, v in pairs for s in (a, b)] +
                      [("X", "TotalAssets", pd.Timestamp("2024-12-31"), 1e9)], columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "vintage_date", lambda v, market, asof=None: pd.Timestamp("2026-11-30"))
    names = {"GOOG": "Alphabet Inc. - Class C Capital Stock", "GOOGL": "Alphabet Inc. - Class A Common Stock",
             "SO": "Southern Company (The) Common Stock", "SONN": "Sonnet BioTherapeutics Holdings, Inc. - Common Stock",
             "ACHV": "Achieve Life Sciences, Inc. - Common Shares", "QUIT": "Achieve Life Sciences, Inc. - Common Shares",
             "BNZI": "Banzai International, Inc. - Class A Common Stock", "X": "X Corp. Common Stock"}
    copy = lambda day, syms, **renamed: pd.DataFrame({"symbol": syms, "name": [renamed.get(s, names.get(s)) for s in syms],
                                                      "exchange": "NASDAQ", "asof": pd.Timestamp(day), "source": "nasdaqlisted"})
    listings = pd.concat([copy("2025-06-02", ["GOOG", "GOOGL", "SO", "SONN", "ACHV", "BNZI", "PARA", "X"], PARA="Paramount Global - Class B"),
                          copy("2026-11-30", ["GOOG", "GOOGL", "SO", "QUIT", "PARA", "X"], PARA="Parabolic Technologies, Inc. - Class A")])
    firms, mixed = pipeline.firm_groups(US, 2025, listings)
    assert firms.to_dict() == {"GOOG": "GOOG", "GOOGL": "GOOG"}  # QUIT, Achieve's ticker from November 2026, joins nothing in 2025
    # Yahoo serves Southern Co's statements under Sonnet's ticker too: SO, listed under its name
    # when they were fetched, keeps them. PARA was Paramount in June 2025 and Banzai's by then
    assert mixed == ["BNZI", "PARA", "SONN"]
    firms, mixed = pipeline.firm_groups(US, 2027, listings)
    assert firms.to_dict() == {"GOOG": "GOOG", "GOOGL": "GOOG"} and mixed == []


def test_a_class_not_listed_that_day_never_takes_its_firms_place():
    from factors.panel import one_class
    days = pd.to_datetime(["2026-09-15", "2026-09-16"])
    me = pd.DataFrame({"ACHV": [5.0, 5.0], "QUIT": [5.1, 5.2]}, index=days)  # Yahoo still prices the old ticker
    listed = pd.DataFrame({"ACHV": [True, False], "QUIT": [False, True]}, index=days)
    got = one_class(me, {2026: pd.Series({"ACHV": "ACHV", "QUIT": "ACHV"})}, listed)
    assert got.notna().to_numpy().tolist() == [[True, False], [False, True]]


def test_each_day_takes_its_latest_listing_whole():
    from factors.pipeline import exchanges
    cuts = pd.to_datetime(["2024-06-01", "2025-09-01"])
    # GONE leaves NYSE American by the second snapshot and trades on OTC; LATE joins NASDAQ then
    listings = pd.DataFrame({"symbol": ["A", "GONE", "A", "LATE"], "exchange": ["NYSE", "AMEX", "NYSE", "NASDAQ"],
                             "asof": [cuts[0], cuts[0], cuts[1], cuts[1]], "source": "list"})
    days = pd.to_datetime(["2024-01-02", "2025-08-29", "2025-09-02"])
    got = exchanges(US, listings, days)
    assert got.loc["2024-01-02"].dropna().to_dict() == {"A": "NYSE", "GONE": "AMEX"}  # before the first, the first
    assert got.loc["2025-08-29"].dropna().to_dict() == {"A": "NYSE", "GONE": "AMEX"}
    assert got.loc["2025-09-02"].dropna().to_dict() == {"A": "NYSE", "LATE": "NASDAQ"}


def test_before_a_files_first_snapshot_its_first_stands_in_the_history():
    from factors.pipeline import exchanges
    # otherlisted's archive starts on 2024-06-16, nasdaqlisted's on 2024-06-24
    listings = pd.DataFrame({"symbol": ["IBM", "AAPL"], "exchange": ["NYSE", "NASDAQ"], "source": ["otherlisted", "nasdaqlisted"],
                             "asof": pd.to_datetime(["2024-06-16", "2024-06-24"])})
    got = exchanges(US, listings, pd.to_datetime(["2020-01-02", "2024-06-20", "2024-06-25"]))
    assert got.notna().all().all()


def test_a_list_with_listing_dates_lists_a_stock_from_its_date():
    from factors.pipeline import exchanges
    from factors.sources.listings import listed_at
    # KIND, TWSE and TPEx list current companies with their listing dates: NEW trades on the
    # emerging board before it lists on 2025-09-15, between the two copies
    rows = pd.DataFrame({"symbol": ["OLD", "NEW"] * 2, "exchange": "TPEx", "listed": pd.to_datetime(["2001-01-02", "2025-09-15"] * 2),
                         "asof": pd.to_datetime(["2025-05-01"] * 2 + ["2025-11-03"] * 2), "source": "tpex"})
    days = pd.to_datetime(["2025-09-12", "2025-09-15", "2025-12-01"])
    got = exchanges(dataclasses.replace(US, exchange_at=listed_at), rows, days)
    assert got["NEW"].notna().tolist() == [False, True, True]


def test_the_market_takes_a_stock_only_on_days_it_is_listed():
    from factors.returns import market
    days = pd.bdate_range("2025-06-02", periods=45)
    ret = pd.DataFrame({"A": 0.01, "OTC": 0.5}, index=days)
    me = pd.DataFrame({"A": 100.0, "OTC": 100.0}, index=days)
    listed = pd.DataFrame({"A": True, "OTC": days >= "2025-07-15"}, index=days)  # OTC joins NASDAQ in mid July
    got = market(ret, me, listed=listed)
    assert (got.loc["2025-07-01":"2025-07-31"] == 0.01).all()  # and from August, a month that begins with it listed
    assert got.loc["2025-08-01"] == pytest.approx(0.255)


def test_share_classes_with_their_own_counts_sort_as_one_firm():
    from factors.formation import Inputs, bm, form
    from factors.panel import Panel
    days = pd.bdate_range("2024-12-02", "2025-07-02")
    f = pd.Timestamp("2025-06-30")
    # FOXA and FOX: one company, statements shared, each class's own count and price
    me = pd.DataFrame({"FOXA": 12.0, "FOX": 10.0, "N1": 5.0, "N2": 8.0, "N3": 40.0}, index=days)
    ret = me * 0.0
    exchange = pd.DataFrame({"symbol": me.columns, "exchange": "NYSE", "asof": days[0], "source": "list"})
    fund = pd.DataFrame({"be": [11.0, 11.0, 5.0, 3.0, 40.0], "fye": pd.Timestamp("2024-12-31")},
                        index=pd.MultiIndex.from_product([me.columns, [2024]], names=["symbol", "fy"]))
    x = Inputs(Panel(ret, me, exchange), {2025: fund}, tri=None,
               firm={2025: pd.Series({"FOXA": "FOX", "FOX": "FOX"})})
    b = bm(x, f)
    assert b.loc[["FOXA", "FOX"], "signal"].tolist() == pytest.approx([0.5, 0.5])  # 11 / (12 + 10), not 11/12 and 11/10
    m = form(US, x, [(f, "BM")], mkt=None)
    m = m[m["formation"] == f].set_index("symbol")
    assert m.loc["FOXA", ["size", "bucket"]].tolist() == m.loc["FOX", ["size", "bucket"]].tolist()
    assert m.loc[["FOXA", "FOX"], "me"].tolist() == [12.0, 10.0]  # each class weighted by its own ME
    # firm ME 22 is above the NYSE median of 22, 5, 8, 40, one per firm; by class FOXA would be
    # big and FOX small around the median of 12, 10, 5, 8, 40
    assert m.loc[["FOXA", "FOX"], "size"].tolist() == ["B", "B"]


def test_a_stock_without_a_signal_is_in_no_bucket():
    d = universe()
    d.loc["Q3", "signal"] = np.nan  # an OP sort stock with no operating profit
    assert "Q3" not in sort_2x3(d, US).index


def test_a_lookback_longer_than_the_history_gives_no_signal():
    from factors.formation import Inputs, prior
    from factors.panel import Panel
    days = pd.bdate_range("2025-01-01", periods=100)
    tri = pd.DataFrame({"A": np.linspace(1.0, 2.0, 100)}, index=days)
    me = pd.DataFrame({"A": 1.0}, index=days)
    x = Inputs(Panel(tri * 0, me, pd.DataFrame()), {}, tri)
    assert prior(x, days[50]).empty  # day -250 is before the data starts, not wrapped to the end


def test_a_fiscal_year_end_moved_within_a_calendar_year_fills_the_empty_year_before(monkeypatch):
    # VWAV: a March year end moved to September in 2024, and Yahoo's four years start there, so
    # FYE 2024-03-31 is the only fiscal year before 2024's and gives June 2025 its t-2 assets
    st = pd.DataFrame({"symbol": "A", "item": "TotalAssets", "fye": pd.to_datetime(["2024-03-31", "2024-09-30", "2025-09-30"]),
                       "currency": "USD", "value": [100.0, 110.0, 130.0]})
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, asof=None: st)
    assert yf.fundamentals(["A"], "USD", False, 2026, "US").loc["A", "total_assets"].to_dict() == {2023: 100.0, 2024: 110.0, 2025: 130.0}
    # with the year before taken, the earlier year end of the two is dropped, as before
    st = pd.concat([st, st.iloc[:1].assign(fye=pd.Timestamp("2023-03-31"), value=90.0)])
    assert yf.fundamentals(["A"], "USD", False, 2026, "US").loc["A", "total_assets"].to_dict() == {2023: 90.0, 2024: 110.0, 2025: 130.0}


def _fy_inputs(me_dec_a: float):
    """Stock A with FY2024 statements and ME 100 in June 2025; its December 2024 ME given."""
    from factors.formation import Inputs
    from factors.panel import Panel
    days = pd.bdate_range("2024-12-02", "2025-06-30")
    me = pd.DataFrame({"A": 100.0}, index=days)
    me.loc["2024-12-31", "A"] = me_dec_a
    fund = pd.DataFrame({"be": [50.0, 40.0], "minority_interest": [10.0, 0.0], "revenue": 80.0, "cogs": 30.0,
                         "sga": np.nan, "interest": np.nan, "op_profit": [12.0, 9.0], "total_assets": [220.0, 200.0],
                         "fye": pd.to_datetime(["2024-12-31", "2023-12-31"])},
                        index=pd.MultiIndex.from_tuples([("A", 2024), ("A", 2023)], names=["symbol", "fy"]))
    return Inputs(Panel(me * 0, me, pd.DataFrame()), {2025: fund}, tri=None)


def test_every_june_sort_needs_december_and_june_me():
    # KF's factor file: SMB, HML, RMW and CMA take stocks with ME for December t-1 and June t (its
    # standalone ME/OP and ME/INV portfolios ask for June only, but those are not the factors)
    from factors.formation import bm, inv, op
    x, f = _fy_inputs(np.nan), pd.Timestamp("2025-06-30")
    assert bm(x, f).empty and op(x, f).empty and inv(x, f).empty
    x = _fy_inputs(90.0)
    assert bm(x, f).index.tolist() == op(x, f).index.tolist() == inv(x, f).index.tolist() == ["A"]


def test_operating_profitability_divides_by_book_equity_plus_minority_interest():
    from factors.formation import op
    assert op(_fy_inputs(90.0), pd.Timestamp("2025-06-30")).loc["A", "signal"] == pytest.approx(12.0 / (50.0 + 10.0))


def _bab_inputs(me_b: float):
    from factors.formation import Inputs
    from factors.panel import Panel
    days = pd.bdate_range("2019-06-03", periods=1400)
    rng = np.random.default_rng(7)
    rf = pd.Series(np.linspace(0.0, 0.002, len(days)), index=days)  # a rate that moves, as in 2022
    mkt_ex = pd.Series(rng.normal(0, 0.01, len(days)), index=days)
    # A's excess return is 1.6 times the market's; B's 0.5 times; C's is noise
    ret = pd.DataFrame({"A": 1.6 * mkt_ex + rf, "B": 0.5 * mkt_ex + rf, "C": rng.normal(0, 0.01, len(days)) + rf})
    me = pd.DataFrame({"A": 10.0, "B": me_b, "C": 10.0}, index=days)
    listings = pd.DataFrame({"symbol": list(me.columns), "exchange": "NYSE", "asof": days[0], "source": "list"})
    return Inputs(Panel(ret, me, listings), {}, None, rf=rf), mkt_ex + rf, days[-1]


def test_bab_betas_come_from_excess_returns():
    from factors.formation import BAB_SHRINK, bab
    x, mkt, f = _bab_inputs(10.0)
    # in excess returns A's beta is 1.6 and B's 0.5, up to log1p's curvature (under 1e-4); total
    # returns share the moving rate with the market and miss by 8e-4
    got = bab(x, f, mkt)["signal"]
    assert got["A"] == pytest.approx(BAB_SHRINK * 1.6 + 1 - BAB_SHRINK, abs=2e-4)
    assert got["B"] == pytest.approx(BAB_SHRINK * 0.5 + 1 - BAB_SHRINK, abs=2e-4)


def test_bab_takes_only_stocks_with_me_on_the_formation_day():
    from factors.formation import bab
    x, mkt, f = _bab_inputs(np.nan)
    assert "B" not in bab(x, f, mkt).index


def test_an_empty_formation_holds_nothing_until_the_next():
    days = pd.to_datetime(["2025-07-01", "2025-07-02", "2025-07-03"])
    m = _membership("PRIOR")
    m = pd.concat([m, m.assign(formation=pd.Timestamp("2025-07-02"))])  # 07-01 formed, but empty
    formed = pd.DataFrame({"formation": pd.to_datetime(["2025-06-30", "2025-07-01", "2025-07-02"]), "sort": "PRIOR"})
    ret = pd.DataFrame(0.01, index=days, columns=m["symbol"].unique())
    p = portfolios(ret, m, "vw", formed)[("PRIOR", "S", "L")]
    assert p.iloc[0] == pytest.approx(0.01) and np.isnan(p.iloc[1]) and p.iloc[2] == pytest.approx(0.01)


def test_a_factor_with_a_missing_leg_is_missing_that_day():
    keys = list(dict.fromkeys((*FACTORS["SMB"].long, *FACTORS["SMB"].short)))
    p = pd.DataFrame([[0.09 if k[1] == "S" else 0.0 for k in keys]] * 2, columns=pd.MultiIndex.from_tuples(keys))
    p.iloc[1, p.columns.get_loc(("BM", "S", "L"))] = np.nan  # no stock in small growth that day
    smb = FACTORS["SMB"](p)
    assert smb.iloc[0] == pytest.approx(0.09)
    assert np.isnan(smb.iloc[1])  # not the mean of the eight legs left, which reweights


def test_validation_counts_only_months_both_series_cover_whole():
    from factors.validate import compare
    days = pd.bdate_range("2025-07-01", "2025-09-30")
    ours = pd.Series(np.random.default_rng(1).normal(0, 0.01, len(days)), index=days)
    theirs = ours[ours.index >= "2025-07-08"]  # 17 days of July: not a whole month
    assert compare(ours, theirs)["months"] == 2


def test_operating_profitability_needs_a_positive_denominator():
    # FBIO: book equity 50 but minority interest -60, so OP/(BE+MI) flips sign and tops the sort
    from factors.formation import op
    x = _fy_inputs(90.0)
    x.fund[2025].loc[("A", 2024), "minority_interest"] = -60.0
    assert op(x, pd.Timestamp("2025-06-30")).empty


def test_validation_drops_a_month_with_a_session_one_series_lacks():
    from factors.validate import compare
    days = pd.bdate_range("2025-06-02", "2025-08-29")
    theirs = pd.Series(np.random.default_rng(20).normal(0, 0.01, len(days)), index=days)
    ours = theirs.drop(pd.Timestamp("2025-07-04"))  # our market shut; AQR keeps a row with a tiny return
    assert compare(ours, theirs)["months"] == 3
    ours.loc["2025-06-16"] = np.nan  # a session we published as -99.99
    assert compare(ours, theirs)["months"] == 2  # June is not whole


def test_a_factor_whose_leg_never_formed_is_missing_not_an_error():
    legs = pd.DataFrame({("BM", "B", "H"): [0.05], ("BM", "S", "H"): [0.06], ("BM", "B", "L"): [0.07]})
    assert np.isnan(FACTORS["HML"](legs).iloc[0])


def test_june_never_reads_a_fiscal_year_that_ends_after_it(monkeypatch):
    # two year ends in 2026, July and October: neither existed on 2026-06-30
    st = pd.DataFrame([(item, v, d, "A", "USD") for d in pd.to_datetime(["2025-07-31", "2026-07-31", "2026-10-31"])
                       for item, v in [("TotalAssets", 100.0), ("CommonStockEquity", 50.0)]],
                      columns=["item", "value", "fye", "symbol", "currency"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, asof=None: st)
    got = yf.fundamentals(["A"], "USD", False, 2026, "US")
    assert got["fye"].max() == pd.Timestamp("2025-07-31")


def test_won_rf_without_an_ecos_key_takes_the_latest_month_already_ended(monkeypatch):
    """FRED's monthly average is known once its month ends: a day never takes its own month's."""
    from factors.sources import bok
    monkeypatch.setattr(bok, "KEY", None)
    monkeypatch.setattr(bok, "_get", lambda url, name, asof: b"observation_date,IRSTCI01KRM156N\n2026-08-01,2.4\n2026-09-01,2.5\n2026-10-01,3.65\n")
    days = pd.to_datetime(["2026-09-30", "2026-10-02", "2026-10-05", "2026-11-02", "2026-11-03"])
    rf = bok.daily_rf(days)
    # Oct 2 holds from Sep 30 at August's average, the latest of a month ended by then; Oct 5 and
    # Nov 2 at September's; Nov 3 at October's, known from November 1
    assert rf.iloc[1:].tolist() == pytest.approx([2 * 2.4 / 36500, 3 * 2.5 / 36500, 28 * 2.5 / 36500, 3.65 / 36500])


def test_a_replay_reads_the_rate_download_of_its_night_and_no_later_rate(monkeypatch, tmp_path):
    """A rate is read from the download dated on or before the night replayed, else from the
    latest one, without the rates dated after the night."""
    from factors import cache
    monkeypatch.setattr(boj, "VINTAGES", tmp_path)
    days = pd.bdate_range("2025-07-01", "2025-07-31")
    for folder, level in (("20250716", 0.5), ("20250801", 0.6)):  # the later download restates July
        rows = "".join(f"STRDCLUCON,{d:%Y%m%d},{level}\n" for d in days if d <= pd.Timestamp(folder))
        cache.write_atomic(tmp_path / "boj" / folder / "STRDCLUCON.csv", rows.encode())
    rf = boj.daily_rf(days, asof=pd.Timestamp("2025-07-20"))
    assert rf.dropna().mul(36500).round(6).isin([0.5, 1.5]).all()  # the July 16 download's level
    assert rf.attrs["through"] == pd.Timestamp("2025-07-16")
    rf = boj.daily_rf(days, asof=pd.Timestamp("2025-07-10"))  # before every download: the latest, cut at the night
    assert rf.attrs["through"] == pd.Timestamp("2025-07-10")


def test_us_rf_past_kens_last_month_is_built_as_he_builds_his_from_freds_bill_rate(monkeypatch, tmp_path):
    """KF publishes late: through September 2026 on December 1. October and November are built as
    KF builds its daily RF, from FRED's 4-week bill rate the day before each month: 3.60% over
    October's 31 days on 360 is 0.31%, 0.014% a day over its 22 weekdays, KF's 0.01%; 5.40% over
    November's 30 is 0.45%, 0.021% over 21, 0.02%. Carried forward, September's 0.01% held both.
    A replay with no FRED copy kept asks nothing and has KF's days only, the caller carrying its
    last rate; a live night FRED fails reads the latest copy kept, as a replay of it does."""
    from factors import cache
    monkeypatch.setattr(kf, "VINTAGES", tmp_path)
    days = pd.bdate_range("2026-09-28", "2026-11-30")
    rows = [f"{d:%Y%m%d},0.1,0.1,0.1,0.1,0.1,0.01" for d in days[days <= "2026-09-30"]]
    for folder in ("20261201", f"{pd.Timestamp.now():%Y%m%d}"):  # the replayed night's download, and a live night's
        cache.write_atomic(tmp_path / "kf" / folder / f"{kf.US_RF}.csv", "\n".join(["x", "", ",Mkt-RF,SMB,HML,RMW,CMA,RF", *rows, ""]).encode("latin-1"))
    asked = []

    def down(url, timeout):
        asked.append(url)
        raise kf.requests.ConnectionError("FRED is down")

    monkeypatch.setattr(kf.requests, "get", down)
    night = pd.Timestamp("2026-12-01 22:30")
    rf = kf.us_rf(days, asof=night)
    assert rf[:"2026-09-30"].round(6).eq(0.0001).all() and rf["2026-10-01":].isna().all() and not asked
    assert rf.attrs["through"] == pd.Timestamp("2026-09-30") and rf.attrs["source"] == kf.SOURCE
    cache.write_atomic(tmp_path / "fred" / "20261201" / "DTB4WK.csv", b"observation_date,DTB4WK\n2026-09-29,3.50\n2026-09-30,3.60\n2026-10-30,5.40\n2026-11-02,.\n")
    for asof in (night, None):
        rf = kf.us_rf(days, asof=asof)
        assert rf[:"2026-10-31"].round(6).eq(0.0001).all() and rf["2026-11"].round(6).eq(0.0002).all(), asof
        assert rf.attrs["through"] == pd.Timestamp("2026-11-30") and "DTB4WK" in rf.attrs["source"]
    assert asked == [kf.FRED]  # the live night asked once
    # HTML error response on HTTP 200 falls back to cached vintage; stale FRED never fills months
    # beyond m-1; non-US session on a US month-end holiday in KF's last month is not overwritten
    class _Html:
        content = b"<html><body>Service unavailable</body></html>"
        def raise_for_status(self): pass
    monkeypatch.setattr(kf.requests, "get", lambda url, timeout: _Html())
    days_ext = pd.bdate_range("2026-09-28", "2026-12-31")
    rf = kf.us_rf(days_ext)  # live: HTML fails validation -> uses 20261201 copy (last obs 2026-10-30 -> fills Oct & Nov, not Dec)
    assert rf["2026-10"].round(6).eq(0.0001).all() and rf["2026-11"].round(6).eq(0.0002).all() and rf["2026-12"].isna().all()
    assert rf.attrs["through"] == pd.Timestamp("2026-11-30")
    # non-US trading day at end of KF's last month (e.g. Sep 30 if KF ended Sep 29) stays NaN for ffill, not FRED
    rows_short = [f"{d:%Y%m%d},0.1,0.1,0.1,0.1,0.1,0.01" for d in days[days <= "2026-09-29"]]
    cache.write_atomic(tmp_path / "kf" / "20261201" / f"{kf.US_RF}.csv", "\n".join(["x", "", ",Mkt-RF,SMB,HML,RMW,CMA,RF", *rows_short, ""]).encode("latin-1"))
    rf_hol = kf.us_rf(pd.bdate_range("2026-09-28", "2026-09-30"), asof=night)
    assert pd.isna(rf_hol.loc["2026-09-30"]) and rf_hol.attrs["source"] == kf.SOURCE


def test_taiwan_rate_joins_the_csv_and_the_pages_after_its_last_day(monkeypatch):
    from factors.sources import cbc
    csv = "日期,利率[%]\r\n2026/3/17,0.826\r\n2026/3/18,0.826\r\n".encode("big5")
    row = '<td data-th="Date"><span>{}</span></td>\n<td data-th="Rate"><span>{}</span></td>'
    pages = {1: [("2026/11/30", "0.814"), ("2026/11/27", "0.812")], 2: [("2026/3/19", "0.820"), ("2026/3/18", "0.826")],
             3: [("2026/3/17", "0.826")]}
    fetched = []

    def get(url, name, asof=None):
        if name == "WebF2.csv":
            return csv
        page = int(name.split("-")[3])
        fetched.append(page)
        return "".join(row.format(d, r) for d, r in pages[page]).encode()

    monkeypatch.setattr(cbc, "_get", get)
    rate = cbc.call_rate()
    assert fetched == [1, 2]  # page 2 reaches back to the CSV's last day
    assert rate.index.strftime("%m-%d").tolist() == ["03-17", "03-18", "03-19", "11-27", "11-30"]


def test_a_monthly_benchmark_compares_our_whole_months_only():
    from factors.validate import compare_monthly
    days = pd.bdate_range("2025-07-01", "2025-10-15")
    ours = pd.Series(0.001, index=days)
    theirs = pd.Series(np.arange(7) / 100, index=pd.period_range("2025-06", "2025-12", freq="M"))
    r = compare_monthly(ours, theirs)
    assert (r["months"], r["first"], r["last"]) == (3, "2025-07", "2025-09")  # October is still open


def test_a_monthly_kf_file_gets_a_monthly_index():
    df = kf.parse("Monthly\n\n,Mkt-RF,WML\n202608    ,4.37   ,8.02\n202609   ,-1.48,5.92\n\n Annual\n")
    assert str(df.index[0]) == "2026-08" and df.loc[pd.Period("2026-09"), "WML"] == pytest.approx(0.0592)


def test_a_revenue_sort_forms_on_the_first_session_after_the_11th_by_which_the_month_is_out():
    """A month's revenue is out once 90% as many companies have published it as had published the
    month before; the sort forms on the first session after that and on or after the 11th, in the
    month after the revenue's, so it never freezes before the figures it sorts on exist."""
    from factors.formation import formation_dates, revenue_ready
    days = pd.bdate_range("2026-08-03", "2026-12-31")
    pub = lambda month, dates: pd.DataFrame({"yahoo_symbol": [f"{i}.TW" for i in range(len(dates))], "revenue_month": pd.Timestamp(month),
                                             "published_on": pd.to_datetime(dates)})
    rev = pd.concat([
        pub("2026-08-01", ["2026-09-09"] * 10),
        pub("2026-09-01", ["2026-10-08"] * 10),  # out before the 11th, a Sunday
        pub("2026-10-01", ["2026-11-06"] * 8 + ["2026-11-17"] * 2),  # 8 of 10 by the 10th; the rest in the table of 11-17
        pub("2026-11-01", ["2027-01-04"] * 10),  # out only after December ends: November's sort never forms
    ])
    ready = revenue_ready(rev)
    assert ready[pd.Timestamp("2026-10-01")] == pd.Timestamp("2026-11-17")
    assert [f"{d:%m-%d}" for d in formation_dates(days, days[0], "revenue", ready)] == ["09-11", "10-12", "11-18"]
    # a night that knows only what was published by 11-12 has no sort for October's revenue yet
    known = revenue_ready(rev[rev["published_on"] <= "2026-11-12"])
    assert [f"{d:%m-%d}" for d in formation_dates(days, days[0], "revenue", known)] == ["09-11", "10-12"]


def test_a_month_is_not_out_on_a_handful_of_figures_when_the_month_before_is_missing():
    """The archive lacks September, and a new table brings one company's October figure with its
    September echo: one company is not a month's revenue out. The base is the most companies that
    published any of the three months before, by then, so a month missing from the archive cannot
    lower it (GPT final P1-4)."""
    from factors.formation import revenue_ready
    pub = lambda month, n, day, first=0: pd.DataFrame({"yahoo_symbol": [f"{i}.TW" for i in range(first, first + n)],
                                                       "revenue_month": pd.Timestamp(month), "published_on": pd.Timestamp(day)})
    rev = pd.concat([pub("2026-07-01", 100, "2026-08-10"), pub("2026-08-01", 100, "2026-09-10"),
                     pub("2026-09-01", 1, "2026-11-17"), pub("2026-10-01", 1, "2026-11-17"), pub("2026-10-01", 95, "2026-11-20", first=1)])
    assert revenue_ready(rev)[pd.Timestamp("2026-10-01")] == pd.Timestamp("2026-11-20")


def test_revenue_momentum_uses_last_months_revenue_published_before_the_formation_day():
    from factors.formation import Inputs, revmom
    from factors.panel import Panel
    days = pd.bdate_range("2026-09-01", "2026-11-30")
    me = pd.DataFrame(1.0, index=days, columns=["A.TW", "B.TW", "C.TWO"])
    rev = pd.DataFrame({
        "yahoo_symbol": ["A.TW", "A.TW", "B.TW", "C.TWO", "A.TW"],
        "revenue_month": pd.to_datetime(["2026-10-01", "2026-10-01", "2026-10-01", "2026-10-01", "2026-09-01"]),
        "revenue": [150_000, 120_000, 500_000, 300_000, 999_000],
        # A's restatement comes out on the formation day itself, so it is not known yet; C has no base
        "revenue_prior_year_month": [100_000, 100_000, 500_000, 0, 1_000],
        "published_on": pd.to_datetime(["2026-11-10", "2026-11-11", "2026-11-10", "2026-11-10", "2026-10-10"]),
    })
    x = Inputs(Panel(me * 0, me, pd.DataFrame()), {}, me, revenue=rev)
    assert revmom(x, pd.Timestamp("2026-11-11"))["signal"].to_dict() == {"A.TW": 0.5, "B.TW": 0.0}


def test_another_market_reads_the_us_cap_as_the_us_build_left_it_that_night(tmp_path):
    from factors import pipeline
    days = pd.to_datetime(["2026-11-23", "2026-11-24", "2026-11-25"])
    pipeline.vwc_path(tmp_path).parent.mkdir(parents=True)
    # the US backfill of 12-01 dates each row by its own night, the night after the next US session
    pd.DataFrame({"date": days, "cap_usd": [2e10, 2.1e10, 2.2e10], "fetched_at": ["2026-11-25", "2026-11-30", "2026-12-01"]}).to_csv(
        pipeline.vwc_path(tmp_path), index=False)
    read = lambda night: pipeline._cap(MARKETS["JP"], tmp_path, None, None, None, night, pipeline.run_at("JP", night)).index.max()
    # Japan's run at 10:30 UTC on the night the US built it at 22:30 UTC sees only the rows whose
    # nights came before: the 25th's is the build's
    assert read(pd.Timestamp("2026-12-01")) == days[1]
    assert read(pd.Timestamp("2026-12-02")) == days[-1]  # the night after: all of it
    # a replay of an earlier night: the 23rd's own night is the 25th, at 22:30 UTC
    assert read(pd.Timestamp("2026-11-26")) == days[0] and pd.isna(read(pd.Timestamp("2026-11-25")))


def test_a_replay_reads_no_cap_row_the_us_computed_after_its_night(tmp_path):
    """The US's first night computes its backfill, each day as of its own night (the next US
    session); every later row counts from the night that computed it, even one dated earlier."""
    from factors import pipeline
    pipeline.vwc_path(tmp_path).parent.mkdir(parents=True)
    pipeline.vwc_path(tmp_path).write_text("date,cap_usd,fetched_at\n2026-07-27,100,2026-07-28\n2026-07-28,200,2026-07-30\n2026-07-29,300,2026-07-30\n")
    cap = pipeline._cap(MARKETS["JP"], tmp_path, None, None, None, pd.Timestamp("2026-07-29"), pipeline.run_at("JP", pd.Timestamp("2026-07-29")))
    assert cap.to_dict() == {pd.Timestamp("2026-07-27"): 100.0}


def test_a_ticker_one_copy_drops_and_the_next_adds_under_the_same_statements_is_one_stock(monkeypatch):
        # Yahoo moved FG Nexus's history to FGC and Kyushu Electric's to its holding company's code;
    # GONE delists while NEWCO, another company, lists
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2025-12-31"), v) for s, v in
                       [("FGNX", 3e8), ("FGC", 3e8), ("9508.T", 5e12), ("642A.T", 5e12), ("GONE", 1e8), ("NEWCO", 2e8), ("KEEP", 4e9)]],
                      columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: pd.DataFrame({"date": pd.Timestamp("2026-11-27"), "symbol": list(symbols), "close": 1.0}))  # each ticker's file
    copy = lambda day, syms, source: pd.DataFrame({"symbol": syms, "name": syms, "exchange": "NASDAQ", "asof": pd.Timestamp(day), "source": source})
    listings = pd.concat([copy("2026-09-16", ["FGNX", "GONE", "KEEP"], "us"), copy("2026-11-18", ["FGC", "NEWCO", "KEEP"], "us"),
                          copy("2026-06-30", ["9508.T"], "jp"), copy("2026-10-31", ["642A.T"], "jp")])
    ids = issuers(listings, "US")
    assert ids.moved == {"FGNX": "FGC", "9508.T": "642A.T"}
    on = lambda day: set(US.exchange_at(ids.listings, pd.Timestamp(day)).index)  # each issuer keeps its first ticker's id
    assert on("2026-10-01") == {"FGNX", "GONE", "KEEP", "9508.T"} and on("2026-11-20") == {"FGNX", "NEWCO", "KEEP", "9508.T"}
    assert ids.prices().set_index("symbol")["ticker"].to_dict() == {"FGNX": "FGC", "9508.T": "642A.T", "GONE": "GONE", "NEWCO": "NEWCO", "KEEP": "KEEP"}


def test_a_ticker_moved_twice_stands_under_its_last_name(monkeypatch):
    """A moves to B, then B to C: Yahoo keeps the whole history under C, so A's listed days take C
    too, not B, which has no bars of its own (Gemini P2-A)."""
    from factors import pipeline
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2024-12-31"), 5e8) for s in ("A", "B", "C")], columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: pd.DataFrame({"date": pd.Timestamp("2026-11-27"), "symbol": [x for x in symbols if x == "C"], "close": 1.0}))
    copy = lambda day, sym: pd.DataFrame({"symbol": [sym, "X"], "name": ["Alpha Corp.", "X Corp."], "exchange": "NASDAQ",
                                          "asof": pd.Timestamp(day), "source": "nasdaqlisted"})
    listings = pd.concat([copy("2025-06-02", "A"), copy("2025-09-01", "B"), copy("2026-02-02", "C")])
    ids = issuers(listings, "US")
    assert ids.moved == {"A": "C", "B": "C"}
    assert set(ids.listings["symbol"]) == {"A", "X"} and ids.prices().set_index("symbol").loc["A", "ticker"] == "C"


def test_a_recycled_tickers_earlier_issuer_leaves_and_the_later_issuers_history_moves_onto_it(monkeypatch):
    """PARA was Paramount's until 2025; BNZI drops out as PARA lists Banzai in 2026, under Banzai's
    statements. Yahoo keeps Banzai's history under PARA, so PARA's bars before then are Banzai's,
    not Paramount's: a ticker listed under one name, dropped by a copy and listed again under
    names sharing no first word is recycled, and its rows before the reuse go (Paramount has no
    Yahoo prices of its own), and the bars running on while the ticker was unlisted show it.
    PARA is then new in 2026, so BNZI moves onto it by its statements. Banzai renaming itself
    Parabolic without a gap is the same issuer. A reused code whose bars stop while it was unlisted
    (OLD, as Yahoo keeps many Hong Kong codes) keeps its earlier issuer's own bars, and the later
    issuer is another, from the relisting on."""
    from factors import pipeline
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2024-12-31"), v) for s, v in [("BNZI", 9e7), ("PARA", 9e7), ("X", 1e9)]],
                      columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "vintage_date", lambda v, market, asof=None: pd.Timestamp("2026-11-30"))
    monkeypatch.setattr(yf, "captured", lambda june, market, asof=None, exact=True: pd.Series(pd.Timestamp("2026-11-30"), index=["BNZI", "PARA", "X"]))  # each file's fetch night
    days = pd.bdate_range("2024-01-02", "2026-11-27")
    bars = {"PARA": days, "X": days, "OLD": days[(days < "2025-07-01") | (days >= "2026-09-16")],
            "ONE": pd.DatetimeIndex(["2026-01-05"])}  # one bar, on a day no copy listed it
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: pd.concat(
        [pd.DataFrame({"date": bars[s], "symbol": s, "close": 1.0}) for s in symbols if s in bars], ignore_index=True))
    names = {"BNZI": "Banzai International, Inc.", "X": "X Corp."}
    copy = lambda day, syms, **renamed: pd.DataFrame({"symbol": syms, "name": [renamed.get(s, names.get(s)) for s in syms],
                                                      "exchange": "NASDAQ", "asof": pd.Timestamp(day), "source": "nasdaqlisted"})
    listings = pd.concat([copy("2025-06-02", ["BNZI", "PARA", "X", "OLD", "ONE"], PARA="Paramount Global - Class B", OLD="Old Holdings", ONE="One Corp."),
                          copy("2025-08-21", ["BNZI", "X"]),
                          copy("2026-09-16", ["PARA", "X", "OLD", "ONE"], PARA="Banzai International, Inc.", OLD="Fresh Corp.", ONE="Two Inc."),
                          copy("2026-11-30", ["PARA", "X", "OLD", "ONE"], PARA="Parabolic Technologies, Inc.", OLD="Fresh Corp.", ONE="Two Inc.")])
    ids = issuers(listings, "US")
    relisted = [pd.Timestamp("2026-09-16")]
    assert ids.recycled == {"PARA": relisted, "ONE": relisted, "OLD": relisted} and ids.moved == {"BNZI": "PARA"}
    src = ids.prices().set_index("symbol")
    # Paramount and One Corp. have no bars of their own (Yahoo's are the later issuers', moved in or
    # trading while unlisted); Banzai reads PARA's whole history; OLD's bars split at the relisting
    assert set(src.index) == {"BNZI", "X", "OLD", "OLD@20260916", "ONE@20260916"} and src.loc["BNZI", "ticker"] == "PARA"
    assert src.loc["OLD", "end"] == src.loc["OLD@20260916", "start"] == relisted[0] and pd.isna(src.loc["BNZI", "start"])
    june = ids.listings[ids.listings["asof"] == "2025-06-02"]
    assert set(june["symbol"]) == {"BNZI", "PARA", "X", "OLD", "ONE"}
    assert pipeline.firm_groups(US, 2025, ids.listings, ids=ids)[1] == []


def test_a_ticker_back_under_another_tickers_exact_name_is_recycled_and_that_ticker_moves_onto_it(monkeypatch):
    """SunPower Corporation listed as SPWR until 2024. Complete Solaria listed as CSLR, then came
    back under SPWR as "Complete Solaria, Inc. - Common Stock", CSLR's exact name, before taking
    SunPower's. The names share a first word, but the exact name is identity evidence: SPWR is
    recycled, SunPower Corporation's days go, and CSLR, which has no statements of its own, moves
    onto SPWR by that name, so Yahoo's SPWR bars (Complete Solaria's) stand for it (GPT final P2)."""
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2024-12-31"), v) for s, v in [("SPWR", 2e8), ("X", 1e9)]],
                      columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    days = pd.bdate_range("2024-01-02", "2026-11-27")
    monkeypatch.setattr(yf, "load_prices", lambda symbols, asof=None: pd.concat(
        [pd.DataFrame({"date": days, "symbol": s, "close": 1.0}) for s in symbols if s in ("SPWR", "X")], ignore_index=True))
    solaria, sunpower = "Complete Solaria, Inc. - Common Stock", "SunPower Corporation - Common Stock"
    copy = lambda day, rows: pd.DataFrame({"symbol": [s for s, _ in rows], "name": [n for _, n in rows], "exchange": "NASDAQ",
                                           "asof": pd.Timestamp(day), "source": "nasdaqlisted"})
    listings = pd.concat([copy("2024-06-24", [("SPWR", sunpower), ("CSLR", solaria), ("X", "X Corp.")]),
                          copy("2025-03-27", [("CSLR", solaria), ("X", "X Corp.")]),
                          copy("2025-08-21", [("SPWR", solaria), ("X", "X Corp.")]),
                          copy("2025-11-28", [("SPWR", "SunPower Inc. - Common Stock"), ("X", "X Corp.")])])
    ids = issuers(listings, "US")
    assert ids.recycled == {"SPWR": [pd.Timestamp("2025-08-21")]} and ids.moved == {"CSLR": "SPWR"}
    src = ids.prices().set_index("symbol")
    assert set(src.index) == {"CSLR", "X"} and src.loc["CSLR", "ticker"] == "SPWR"  # SunPower Corporation has no bars of its own


def test_a_row_compounds_each_earlier_return_as_its_own_night_knew_it():
    """A row published late is the one its own night would have published: its holdings grow by
    the returns that night knew, restated ones included, and not by later restatements."""
    days = pd.bdate_range("2025-07-01", periods=6)
    sealed = pd.DataFrame({"A": [0.0, -0.9, 0.1, 0.1, 0.1, 0.1], "B": [0.0, 0.01, 0.02, -0.01, 0.0, 0.01]}, index=days)
    m = pd.DataFrame({"formation": days[0], "sort": "BM", "symbol": ["A", "B"], "size": "S", "bucket": "L", "me": [1.0, 1.0]})
    # A's day-1 fall was a split Yahoo recorded late: the night of day 3 restates it to a 1% gain
    restated = pd.DataFrame({"date": [days[1]], "symbol": ["A"], "value": [0.01], "detected_on": [days[3]]})
    own = pd.Series(days[1:].append(pd.DatetimeIndex([days[-1] + pd.Timedelta(days=1)])), index=days)
    got = portfolios(sealed, m, "vw", restated=restated, own=own)[("BM", "S", "L")]
    for d in days[1:]:
        known = sealed.copy()
        if own[d] >= days[3]:
            known.loc[days[1], "A"] = 0.01
        assert got[d] == pytest.approx(portfolios(known, m, "vw")[("BM", "S", "L")][d], abs=1e-15), d


def test_statements_convert_at_the_rate_the_night_knew(monkeypatch, tmp_path):
    """A replay of June 30 converts a June 30 year end at that night's latest yuan quote, not
    at the close Yahoo dated the next day."""
    from factors.cache import write_atomic
    monkeypatch.setattr(yf, "CACHE", tmp_path)
    days = pd.to_datetime(["2026-06-29", "2026-06-30", "2026-07-01"])
    for pair, rates in (("CNY=X", [7.0, 7.0, 8.0]), ("HKD=X", [7.8, 7.8, 7.8])):
        write_atomic(tmp_path / "prices" / f"{pair}.parquet", pd.DataFrame({"date": days, "close": rates, "adj_close": rates, "splits": 0.0, "volume": 0.0}))
    st = pd.DataFrame({"symbol": "A", "item": "TotalAssets", "fye": pd.Timestamp("2026-06-30"), "currency": "CNY", "value": [100.0]})
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, asof=None: st)
    got = yf.fundamentals(["A"], "HKD", True, 2026, "HK", asof=pd.Timestamp("2026-06-30"))
    assert got.loc[("A", 2026), "total_assets"] == pytest.approx(100 * 7.8 / 7.0)


def test_a_list_that_dates_each_listing_groups_each_june_from_the_stocks_listed_then(monkeypatch):
    """KIND's one copy dates each company's listing: June 2022 has only the A class, June 2024
    both, so only 2024 groups them (Gemini P1-D: every year took 2019's groups)."""
    from factors import pipeline
    st = pd.DataFrame([(s, "TotalAssets", pd.Timestamp("2021-12-31"), 5e12) for s in ("005930.KS", "005935.KS")],
                      columns=["symbol", "item", "fye", "value"])
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None: st[st["symbol"].isin(symbols)])
    monkeypatch.setattr(yf, "vintage", lambda june, market, exact=True, asof=None: 2026)
    monkeypatch.setattr(yf, "vintage_date", lambda v, market, asof=None: pd.Timestamp("2026-11-30"))
    listings = pd.DataFrame({"symbol": ["005930.KS", "005935.KS"], "name": ["Samsung Electronics", "Samsung Electronics (1P)"],
                             "exchange": "KOSPI", "listed": pd.to_datetime(["1975-06-11", "2023-01-02"]),
                             "asof": pd.Timestamp("2026-11-30"), "source": "kind"})
    groups = pipeline._firms(MARKETS["KR"], listings, 2024)
    assert groups[2022][0].empty and set(groups[2024][0].index) == {"005930.KS", "005935.KS"}



def test_an_appledouble_file_a_macos_tar_left_is_never_read(monkeypatch, tmp_path):
    """A snapshot packed on macOS can carry AppleDouble `._<name>` files (xattrs), which GNU tar
    extracts as real files: the ledger, Taiwan's revenue log and the FX pairs a fetch refreshes
    must skip them, not parse them (Gemini final P0-2)."""
    from factors import __main__, ledger
    from factors.cache import write_atomic
    from factors.sources import twrev
    days = pd.bdate_range("2025-07-01", periods=3)
    write_atomic(ledger.store(tmp_path, "US") / "ledger" / "2025-07.parquet",
                 pd.DataFrame({"date": days, "symbol": "A", "ret": 0.01, "ret_usd": 0.01, "me": 1.0, "flags": "", "fetched_at": days[-1]}))
    (ledger.store(tmp_path, "US") / "ledger" / "._2025-07.parquet").write_bytes(b"\x00\x05\x16\x07 AppleDouble")
    assert len(ledger.read(tmp_path, "US").rows) == 3
    monkeypatch.setattr(twrev, "DIR", tmp_path / "twrev")
    (tmp_path / "twrev" / "openapi").mkdir(parents=True)
    (tmp_path / "twrev" / "openapi" / "._sii_20261130.json").write_bytes(b"\x00\x05\x16\x07\xff")
    monkeypatch.setattr(twrev, "_fetch_openapi", lambda: [])
    monkeypatch.setattr(twrev, "START", pd.Timestamp.now() + pd.Timedelta(days=400))  # no MOPS month due
    with pytest.raises(ValueError, match="No objects to concatenate"):
        twrev.history()  # nothing to read, and no ._ file parsed on the way
    monkeypatch.setattr(yf, "CACHE", tmp_path / "cache")
    write_atomic(tmp_path / "cache" / "prices" / "JPY=X.parquet", pd.DataFrame({"date": days, "close": 150.0}))
    (tmp_path / "cache" / "prices" / "._JPY=X.parquet").write_bytes(b"\x00")
    asked = []
    monkeypatch.setattr(yf, "fetch_prices", lambda symbols, through, current=None, **kw: asked.extend(symbols))
    import dataclasses
    from factors.markets import MARKETS
    monkeypatch.setitem(MARKETS, "US", dataclasses.replace(MARKETS["US"], universe=lambda asof=None: pd.DataFrame(
        {"symbol": ["A"], "exchange": "NYSE", "asof": days[0], "source": "x"})))
    __main__.main(["fetch-prices", "US"])
    assert "._JPY=X" not in asked and "JPY=X" in asked


def test_portfolios_over_empty_formations_hold_nothing():
    """Every formation spanning the days asked froze empty (a night whose sorts found no stock):
    the portfolios hold nothing those days rather than fail (Gemini final P2)."""
    days = pd.bdate_range("2025-07-01", periods=4)
    ret = pd.DataFrame({"A": 0.01}, index=days)
    empty = pd.DataFrame(columns=["formation", "sort", "symbol", "size", "bucket", "me"])
    formed = pd.DataFrame({"formation": [days[0]], "sort": ["BM"]})
    got = portfolios(ret, empty, "vw", formed, since=days[1])
    assert got.index.equals(days) and got.isna().all().all()


def test_an_exact_name_ties_a_move_only_one_to_one(monkeypatch):
    """Two tickers with one listing name drop out as one ticker with that name lists: the name ties
    neither to it (GPT 6e P1.2)."""
    monkeypatch.setattr(yf, "load_statements", lambda symbols, june, market, exact=True, asof=None, tickers=None: pd.DataFrame(
        columns=["symbol", "item", "fye", "value"]))
    rows = pd.DataFrame({"symbol": ["OLD_A", "OLD_B", "NEW"], "name": "Identical Short Name", "exchange": "Main Board", "source": "hkex",
                         "asof": pd.to_datetime(["2026-01-01", "2026-01-01", "2026-01-02"])})
    assert issuers(rows, "HK").moved == {}
