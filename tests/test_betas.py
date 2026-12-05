import numpy as np
import pytest
import pandas as pd

from factors.betas import currency_of, fit, load_factors, regress

COLS = ["Mkt-RF", "SMB", "HML"]


def factors(n=500, seed=0):
    rng = np.random.default_rng(seed)
    f = pd.DataFrame(rng.normal(0, 1, (n, 3)), pd.bdate_range("2025-07-01", periods=n), COLS).assign(RF=0.02)
    return f, rng


def test_regress_recovers_known_betas():
    f, rng = factors()
    y = f["RF"] + f[COLS] @ [1.1, 0.5, -0.3] + rng.normal(0, 0.2, len(f))
    r = regress(y.rename("X"), f, COLS)
    assert r["n"] == 500 and r["r2"] > 0.95
    assert [round(b["beta"], 1) for b in r["betas"].values()] == [1.1, 0.5, -0.3]
    assert r["notes"] == ["alpha not significant (|t| below 2)"]


def test_lag_sums_the_next_sessions_beta():
    f, rng = factors()
    y = f["RF"] + 0.6 * f["Mkt-RF"] + 0.4 * f["Mkt-RF"].shift(-1) + rng.normal(0, 0.2, len(f))
    assert abs(regress(y.rename("X"), f, ["Mkt-RF"])["betas"]["Mkt-RF"]["beta"] - 0.6) < 0.05
    assert abs(regress(y.rename("X"), f, ["Mkt-RF"], lag=True)["betas"]["Mkt-RF"]["beta"] - 1.0) < 0.05


def test_notes_flag_a_poor_fit_a_short_sample_and_a_real_alpha():
    f, rng = factors()
    noisy = f["RF"] + 0.3 * f["Mkt-RF"] + rng.normal(0, 2, len(f))
    notes = regress(noisy.rename("X")[:40], f, COLS)["notes"]
    assert any("R2" in n for n in notes) and any("only 40 days" in n for n in notes)
    alpha = f["RF"] + 0.1 + f["Mkt-RF"] + rng.normal(0, 0.2, len(f))
    assert regress(alpha.rename("X"), f, COLS)["notes"] == []


def test_load_factors_reads_the_rows_between_the_notes(tmp_path, monkeypatch):
    (tmp_path / "JP").mkdir()
    (tmp_path / "JP" / "JP_factors_vw_daily_JPY.csv").write_text(
        "JP daily factor returns.\nnotes, with a comma\n\n,Mkt-RF,SMB,RF\n20250701,   -0.4912,    0.1363,    0.0100\n"
        "20250702,   -0.3313,   -0.1259,    0.0100\n\nBuilt from free data.\n")
    monkeypatch.setenv("FACTORS_OUTPUT", str(tmp_path))
    f = load_factors("jp", currency="jpy")
    assert list(f.columns) == ["Mkt-RF", "SMB", "RF"] and f.index[1] == pd.Timestamp("2025-07-02") and f.loc["2025-07-01", "SMB"] == 0.1363


def test_missing_marker_cash_and_order(tmp_path, monkeypatch):
    (tmp_path / "US").mkdir()
    (tmp_path / "US" / "US_factors_vw_daily.csv").write_text(
        "notes\n\n,Mkt-RF,RF\n20250701,   -99.99,    0.0100\n20250702,   0.5,    0.0100\n")
    monkeypatch.setenv("FACTORS_OUTPUT", str(tmp_path))
    assert load_factors("US")["Mkt-RF"].isna().iloc[0]  # the CSV's missing marker is no -99.99% return
    f, rng = factors()
    with pytest.raises(ValueError, match="never moves"):
        regress(f["RF"].rename("CASH"), f, COLS)
    y = (f["RF"] + f[COLS] @ [1.0, 0.0, 0.0] + rng.normal(0, 0.2, len(f))).rename("X")
    r = regress(y[::-1], f, COLS + ["Mkt-RF"])  # newest first, a factor named twice
    assert r["first"] < r["last"] and list(r["betas"]) == COLS


def test_currency_follows_the_tickers():
    assert [currency_of(t) for t in ("SPY", "7203.T", "2330.TW", "6488.TWO", "D05.SI")] == ["USD", "JPY", "TWD", "TWD", "SGD"]
    with pytest.raises(ValueError, match="one currency"):
        fit("JP", ["EWJ", "7203.T"])
