import subprocess
import sys

import numpy as np
import pandas as pd
import pytest
from test_betas import COLS, closes, factors, ken_french, published, yahoo  # noqa: F401 (fixtures)

import factors as ff

US_KF = ["F-F_Research_Data_5_Factors_2x3_daily", "F-F_Momentum_Factor_daily", "F-F_ST_Reversal_Factor_daily"]


def test_the_public_api():
    assert ff.__all__ == ["load", "load_extended", "betas", "attribution", "portfolio_betas", "quality"]
    assert all(callable(getattr(ff, name)) for name in ff.__all__)


def test_load_cuts_and_compounds(published):
    f, _ = factors(300)
    published(f, "JP", currency="JPY")
    daily = ff.load("jp", currency="jpy", start="2025-08-01", end="2025-09-30")
    assert daily.index[0] == pd.Timestamp("2025-08-01") and daily.index[-1] == pd.Timestamp("2025-09-30")
    monthly = ff.load("JP", currency="JPY", freq="M")
    assert monthly.index[0] == pd.Timestamp("2025-07-31") and len(monthly) == len(f.resample("ME").size())
    july = f.loc["2025-07"]
    assert monthly.loc["2025-07-31", "SMB"] == pytest.approx(((1 + july["SMB"] / 100).prod() - 1) * 100)
    assert ff.load("JP", currency="JPY", freq="monthly").equals(monthly)
    pd.testing.assert_frame_equal(ff.load("JP", currency="JPY", freq="daily"), f, check_freq=False)
    with pytest.raises(ValueError, match="freq"):
        ff.load("JP", currency="JPY", freq="W")
    with pytest.raises(ValueError, match="currency"):
        ff.load("JP", currency="EUR")


def kf_us(ken_french, days, umd_missing_first=True):
    rng = np.random.default_rng(1)
    five = pd.DataFrame(rng.normal(0, 1, (len(days), 6)).round(2), days, ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"])
    mom = pd.DataFrame({"Mom": rng.normal(0, 1, len(days)).round(2)}, days)
    if umd_missing_first:
        mom.iloc[0] = -99.99
    ken_french.serve(US_KF[0], five)
    ken_french.serve(US_KF[1], mom)
    ken_french.serve(US_KF[2], pd.DataFrame({"ST_Rev": rng.normal(0, 1, len(days)).round(2)}, days))
    return five, mom


def test_load_extended_puts_ken_french_first(ken_french, published):
    ours, _ = factors(15, start="2026-10-19")
    ours = ours.reindex(columns=["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD", "STR", "HML_DEVIL", "BAB", "RF"]).fillna(0.5)
    published(ours)
    five, _ = kf_us(ken_french, pd.bdate_range("2026-10-12", "2026-10-23"))  # KF ends mid-October, a week into ours
    f = ff.load_extended("us")
    assert list(f.columns) == [*ours.columns, "source"]
    kf_rows, our_rows = f[f["source"] == "kf"], f[f["source"] == "factors"]
    assert kf_rows.index.equals(five.index) and our_rows.index.equals(ours.loc["2026-10-24":].index)
    pd.testing.assert_frame_equal(kf_rows[five.columns], five, check_freq=False)  # overlap days are KF's, not ours
    assert np.isnan(kf_rows["UMD"].iloc[0]) and kf_rows["UMD"].iloc[1:].notna().all()  # KF's -99.99 is missing, Mom is UMD
    assert kf_rows["STR"].notna().all() and kf_rows[["HML_DEVIL", "BAB"]].isna().all().all()
    pd.testing.assert_frame_equal(our_rows[["Mkt-RF", "BAB"]], ours.loc["2026-10-24":, ["Mkt-RF", "BAB"]], check_freq=False)
    assert "source" not in ff.load_extended("US", include_source=False)
    m = ff.load_extended("US", freq="M")
    october = f.loc["2026-10"]
    assert m.loc["2026-10-31", "source"] == "kf+factors" and m.loc["2026-11-30", "source"] == "factors"
    assert m.loc["2026-10-31", "Mkt-RF"] == pytest.approx(((1 + october["Mkt-RF"] / 100).prod() - 1) * 100)
    assert np.isnan(m.loc["2026-10-31", "BAB"]) and m.loc["2026-11-30", "BAB"] == pytest.approx(((1.005) ** 5 - 1) * 100)  # KF's days lack BAB
    assert ff.load_extended("US", start="2026-10-20", end="2026-10-27").index.equals(pd.bdate_range("2026-10-20", "2026-10-27"))


def test_load_extended_japan_and_the_cache(ken_french, published):
    ours, _ = factors(10, start="2026-11-02")
    published(ours.reindex(columns=["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD", "STR", "HML_DEVIL", "BAB", "RF"]).fillna(0.1), "JP")
    days = pd.bdate_range("2026-10-01", "2026-10-30")
    ken_french.serve("Japan_5_Factors_Daily", pd.DataFrame(0.25, days, ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"]), japan=True)
    ken_french.serve("Japan_Mom_Factor_Daily", pd.DataFrame({"WML": -0.5}, days[5:]), japan=True)
    f = ff.load_extended("JP")
    assert (f["source"] == "kf").sum() == len(days) and f.loc["2026-10-30", "Mkt-RF"] == 0.25
    assert f["UMD"].iloc[:5].isna().all() and (f.loc["2026-10-08":"2026-10-30", "UMD"] == -0.5).all()  # WML from its first day
    assert f.loc[f["source"] == "kf", "STR"].isna().all()  # KF has no Japan reversal
    fetched = len(ken_french.asked)
    ff.load_extended("JP")
    assert len(ken_french.asked) == fetched == 2  # kept 12 hours


def test_load_extended_refuses_what_ken_french_lacks():
    for args in [("HK",), ("TW",), ("US", "vwc"), ("JP", "vwc")]:
        with pytest.raises(ValueError, match="US or JP at weighting vw in USD"):
            ff.load_extended(*args)


def test_betas_attribution_and_portfolio(yahoo, published):
    f, rng = factors(300)
    published(f)
    a = f["RF"] + f["Mkt-RF"] + rng.normal(0, 0.1, len(f))
    yahoo(closes({"SPY": a}), {"SPY": "USD"})
    (spy,) = ff.betas("US", "spy", factors=COLS)  # one ticker as a string
    assert spy["asset"] == "SPY" and abs(spy["betas"]["Mkt-RF"]["beta"] - 1) < 0.02
    own = pd.DataFrame({"A": a, "B": f["RF"] + 0.5 * f["SMB"] + rng.normal(0, 0.1, len(f))}).set_axis(f.index.strftime("%Y-%m-%d"))
    fitted = ff.betas("US", returns=own, factors=COLS, start="2025-08-01")
    assert [r["asset"] for r in fitted] == ["A", "B"] and all(r["first"] == "2025-08-01" for r in fitted)
    tz = a.tz_localize("America/New_York").rename("TZ")  # Yahoo history() dates come zoned
    assert ff.betas("US", returns=tz, factors=COLS)[0]["n"] == 300
    (attr,) = ff.attribution("US", returns={"A": a}, factors=COLS)
    assert abs(sum(attr["contributions_pct"].values()) - attr["total_return_pct"]) < 1e-9
    port = ff.portfolio_betas("US", {"SPY": 1.0}, factors=COLS, rebalance="none")
    assert port["weights"] == {"SPY": 1.0} and abs(port["betas"]["Mkt-RF"]["beta"] - spy["betas"]["Mkt-RF"]["beta"]) < 1e-6


def test_quality(published, tmp_path):
    (tmp_path / "out" / "HK").mkdir(parents=True)
    (tmp_path / "out" / "HK" / "validation.md").write_text("| factor | corr |\n|---|---|\n| SMB | 0.6 |\n")
    assert "| SMB | 0.6 |" in ff.quality("hk")
    with pytest.raises(ValueError, match="market"):
        ff.quality("XX")


def test_importing_the_package_skips_the_pipeline_and_yahoo():
    heavy = ["requests", "openpyxl", "python_calamine", "yfinance", "curl_cffi"]
    code = f"import sys, factors, factors.mcp, factors.cli; print([m for m in {heavy} if m in sys.modules])"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip() == "[]"
