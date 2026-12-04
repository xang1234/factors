"""Taiwan monthly revenue: both raw formats parse into the point-in-time shape."""

import json
from pathlib import Path

import pandas as pd

from factors.sources.twrev import parse_mops, parse_openapi, publish

FIXTURES = Path(__file__).parent / "fixtures" / "twrev"
FETCHED = pd.Timestamp("2026-11-30")
on = lambda day: pd.Timestamp(day) + pd.Timedelta(hours=2)  # a table fetched the day it was made, Taipei's morning (UTC)


def _row(df, code, month):
    return df[(df["local_code"] == code) & (df["revenue_month"] == month)]


def test_mops_page_gives_imputed_deadline_rows():
    df = publish(parse_mops((FIXTURES / "t21sc03_sii_112_1_0.html").read_bytes(), "sii", FETCHED))
    jan = df[df["revenue_month"] == "2023-01-01"]
    assert list(jan["local_code"]) == ["1101", "1102"]  # the 合計 total row is not a company
    r = _row(df, "1101", "2023-01-01").iloc[0]
    assert (r.yahoo_symbol, r.market, r.revenue, r.revenue_prior_year_month) == ("1101.TW", "sii", 7325221, 7517896)
    assert r.published_on == pd.Timestamp("2023-02-10") and r.imputed
    # 上月營收 on the page is December's figure
    assert _row(df, "1101", "2022-12-01")["revenue"].tolist() == [12584154]


def test_openapi_and_restatement():
    records = json.loads((FIXTURES / "t187ap05_L.json").read_text())
    early = [dict(r, 出表日期="1151105") for r in records]
    restated = [dict(r, 出表日期="1151201", **({"營業收入-當月營收": "586000000"} if r["公司代號"] == "2330" else {}))
                for r in records]
    df = publish(pd.concat([parse_openapi(v, "sii", on(day)) for v, day in ((records, "2026-11-17"), (early, "2026-11-05"), (restated, "2026-12-01"))]))
    tsmc = _row(df, "2330", "2026-10-01")
    assert tsmc["revenue"].tolist() == [586890319, 586000000]
    assert tsmc["published_on"].tolist() == [pd.Timestamp("2026-11-05"), pd.Timestamp("2026-12-01")]
    assert not tsmc["imputed"].any()
    assert tsmc["revenue_prior_year_month"].tolist() == [367473051, 367473051]
    assert len(_row(df, "1101", "2026-10-01")) == 1  # unchanged across vintages


def test_from_the_first_month_the_daily_log_shows_a_figure_is_dated_by_the_vintage_that_first_shows_it():
    """MOPS history carries no publish date, so a figure first seen there is dated by the filing
    deadline. From the first month an openapi vintage shows, each figure is dated by the vintage
    that first shows it: October 2026's table came out on 11-17, a week after the deadline, and a
    late filer seen first in a later vintage is not back-dated to the 10th."""
    oct_ = json.loads((FIXTURES / "t187ap05_L.json").read_text())  # 出表日期 1151117
    late = [dict(oct_[0], 公司代號="9999", 出表日期="1151125")]
    df = publish(pd.concat([parse_mops((FIXTURES / "t21sc03_sii_112_1_0.html").read_bytes(), "sii", FETCHED),
                            *(parse_openapi(v, "sii", on(day)) for v, day in ((oct_, "2026-11-17"), (late, "2026-11-25")))]))
    jan23 = _row(df, "1101", "2023-01-01").iloc[0]
    assert jan23.published_on == pd.Timestamp("2023-02-10") and jan23.imputed
    assert _row(df, "1101", "2026-10-01")["published_on"].tolist() == [pd.Timestamp("2026-11-17")]
    assert _row(df, "9999", "2026-10-01")["published_on"].tolist() == [pd.Timestamp("2026-11-25")]
    assert not df.loc[df["revenue_month"] >= "2026-10-01", "imputed"].any()
    # September, before the log's first month, is history: its figure echoed in October's table
    assert _row(df, "1101", "2026-09-01")["published_on"].tolist() == [pd.Timestamp("2026-10-10")]


def test_a_figure_counts_from_the_first_night_a_saved_table_showed_it():
    """October 2026's table says 出表日期 11-17, but the first copy saved was fetched on 11-30
    (01:30 UTC, Taipei's morning): no night before then had it, so its figures date 11-30, in a
    replay as on the night (GPT final P1-4). A table fetched the day it was made dates that day."""
    oct_ = json.loads((FIXTURES / "t187ap05_L.json").read_text())  # 出表日期 1151117
    late = publish(parse_openapi(oct_, "sii", pd.Timestamp("2026-11-30 01:30")))
    assert set(late.loc[late["revenue_month"] == "2026-10-01", "published_on"]) == {pd.Timestamp("2026-11-30")}
    same = publish(parse_openapi(oct_, "sii", pd.Timestamp("2026-11-17 03:00")))
    assert set(same.loc[same["revenue_month"] == "2026-10-01", "published_on"]) == {pd.Timestamp("2026-11-17")}


def test_a_figure_never_takes_a_prior_year_figure_from_a_later_table():
    """October's table (fetched 11-17) echoes September's revenue with no prior-year figure; a
    September table fetched on 12-01 repeats it with one. The echo, published 11-17, keeps no
    prior-year figure: taking the later table's would hand a night before 12-01 a number it never
    had (Gemini final P1-6)."""
    oct_ = json.loads((FIXTURES / "t187ap05_L.json").read_text())
    sep = [dict(r, 資料年月="11509", 出表日期="1151201", **{"營業收入-當月營收": r["營業收入-上月營收"], "營業收入-上月營收": "1",
                                                          "營業收入-去年當月營收": "123456"}) for r in oct_]
    df = publish(pd.concat([parse_openapi(oct_, "sii", on("2026-11-17")), parse_openapi(sep, "sii", on("2026-12-01"))]))
    echo = _row(df, "1101", "2026-09-01")
    # the later table adds the prior-year figure from its own night, a new vintage
    assert echo["published_on"].tolist() == [pd.Timestamp("2026-11-17"), pd.Timestamp("2026-12-01")]
    assert echo["revenue_prior_year_month"].isna().tolist() == [True, False]


def test_a_later_table_that_changes_only_the_prior_year_figure_is_a_new_vintage():
    """A table of 12-10 restates last year's November from 1,000 to 1,500 and keeps this year's
    2,000. From 12-10 the growth is 2,000 over 1,500, not over the 1,000 a vintage that dropped
    the change would keep (GPT 6e P2)."""
    from factors.sources.twrev import _vintage
    first = _vintage([("2330", 2000, 1800, 1000)], "sii", pd.Timestamp("2026-11-01"), pd.Timestamp("2026-12-03"), on("2026-12-03"), "openapi")
    fixed = first.assign(as_of=pd.Timestamp("2026-12-10"), fetched_at=on("2026-12-10"), revenue_prior_year_month=1500)
    nov = _row(publish(pd.concat([first, fixed])), "2330", "2026-11-01")
    assert nov[["revenue", "revenue_prior_year_month"]].values.tolist() == [[2000, 1000], [2000, 1500]]
    assert nov["published_on"].tolist() == [pd.Timestamp("2026-12-03"), pd.Timestamp("2026-12-10")]


def test_a_replay_reads_only_the_mops_pages_due_by_its_night(monkeypatch, tmp_path):
    """A replay of a night reads the MOPS pages of the months due by that night, whatever the
    clock says (Gemini 6e P2-3)."""
    from factors.sources import twrev
    monkeypatch.setattr(twrev, "DIR", tmp_path)
    (tmp_path / "mops").mkdir()
    (tmp_path / "mops" / "sii_202301_0.html").write_bytes((FIXTURES / "t21sc03_sii_112_1_0.html").read_bytes())
    (tmp_path / "openapi").mkdir()
    (tmp_path / "openapi" / "sii_20261130.json").write_bytes((FIXTURES / "t187ap05_L.json").read_bytes())
    monkeypatch.setattr(twrev, "START", pd.Timestamp("2023-01-01"))
    months = lambda night: set(twrev.history(pd.Timestamp(night))["revenue_month"])
    assert pd.Timestamp("2023-01-01") not in months("2023-02-12 10:30")  # January is due 02-10, read a week after
    assert pd.Timestamp("2023-01-01") in months("2023-02-20 10:30")
