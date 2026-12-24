import importlib
import io
import sys
import types
import urllib.request
import zipfile

import numpy as np
import pandas as pd
import pytest

from factors.betas import currency_of, fit, fit_attribution, fit_portfolio, load_factors, regress

B = importlib.import_module("factors.betas")  # the module: factors.betas on the package is the function
COLS = ["Mkt-RF", "SMB", "HML"]
SHORT_NOTE = "short sample (<3 years): betas are reliable, alpha and factor premia are not"


def factors(n=500, seed=0, start="2025-07-01"):
    rng = np.random.default_rng(seed)
    f = pd.DataFrame(rng.normal(0, 1, (n, 3)), pd.bdate_range(start, periods=n), COLS).assign(RF=0.02)
    return f, rng


def release(root, f, market="US", weighting="vw", currency="USD"):
    """f written as the release CSV that FACTORS_OUTPUT=root serves: notes, the table, a footer."""
    (root / market).mkdir(parents=True, exist_ok=True)
    name = f"{market}_factors_{weighting}_daily{'' if currency == 'USD' else '_' + currency}.csv"
    (root / market / name).write_text(f"{market} daily factor returns.\n\n" + f.set_axis(f.index.strftime("%Y%m%d")).to_csv()
                                      + "\nBuilt from free data.\n")


@pytest.fixture
def published(tmp_path, monkeypatch):
    """Serve factor frames as the latest release: published(f, market, weighting, currency)."""
    monkeypatch.setenv("FACTORS_OUTPUT", str(tmp_path / "out"))
    return lambda f, market="US", weighting="vw", currency="USD": release(tmp_path / "out", f, market, weighting, currency)


class Yahoo(types.ModuleType):
    """yfinance as a test sees it: closes per ticker and a quote currency each, never the network;
    offline, every lookup raises."""

    def __init__(self, closes=None, currencies=None, offline=False):
        super().__init__("yfinance")
        self.closes, self.currencies, self.offline = closes if closes is not None else pd.DataFrame(), currencies or {}, offline

    def download(self, tickers, start, auto_adjust, progress):
        return pd.concat({"Close": self.closes.loc[start:, [t for t in tickers if t in self.closes]]}, axis=1)

    def Ticker(self, ticker):
        if self.offline:
            raise ConnectionError("Yahoo is out of reach")
        return types.SimpleNamespace(fast_info={"currency": self.currencies.get(ticker)})


@pytest.fixture
def yahoo(monkeypatch):
    """Install a fake Yahoo: yahoo(closes, currencies, offline)."""
    def install(closes=None, currencies=None, offline=False):
        monkeypatch.setitem(sys.modules, "yfinance", Yahoo(closes, currencies, offline))
    install(offline=True)
    return install


def closes(returns: dict[str, pd.Series]) -> pd.DataFrame:
    """Prices from 100 whose daily returns (percent) are returns, the base a day before the first."""
    out = {}
    for t, r in returns.items():
        g = 100 * (1 + r / 100).cumprod()
        out[t] = pd.concat([pd.Series([100.0], [r.index[0] - pd.offsets.BDay()]), g])
    return pd.DataFrame(out)


def test_regress_recovers_known_betas():
    f, rng = factors()
    y = f["RF"] + f[COLS] @ [1.1, 0.5, -0.3] + rng.normal(0, 0.2, len(f))
    r = regress(y.rename("X"), f, COLS)
    assert r["n"] == 500 and r["r2"] > 0.95 and r["r2"] - 0.001 <= r["adj_r2"] <= r["r2"]
    assert [round(b["beta"], 1) for b in r["betas"].values()] == [1.1, 0.5, -0.3]
    assert r["notes"] == [SHORT_NOTE, "alpha not significant (|t| below 2)"]


def test_adjusted_r2_charges_for_regressors():
    f, rng = factors(80)
    y = f["RF"] + 0.5 * f["Mkt-RF"] + rng.normal(0, 1, len(f))
    r = regress(y.rename("X"), f, COLS)
    assert r["adj_r2"] == pytest.approx(1 - (1 - r["r2"]) * 79 / 76, abs=1e-3) and r["adj_r2"] < r["r2"]  # 80 days, an intercept and 3 betas


def test_lag_sums_the_next_sessions_beta():
    f, rng = factors()
    y = f["RF"] + 0.6 * f["Mkt-RF"] + 0.4 * f["Mkt-RF"].shift(-1) + rng.normal(0, 0.2, len(f))
    assert abs(regress(y.rename("X"), f, ["Mkt-RF"])["betas"]["Mkt-RF"]["beta"] - 0.6) < 0.05
    lagged = regress(y.rename("X"), f, ["Mkt-RF"], lag=True)
    assert abs(lagged["betas"]["Mkt-RF"]["beta"] - 1.0) < 0.05 and np.isfinite(lagged["betas"]["Mkt-RF"]["t"]) and np.isfinite(lagged["alpha_t"])


def test_notes_flag_a_poor_fit_a_short_sample_and_a_real_alpha():
    f, rng = factors()
    noisy = f["RF"] + 0.3 * f["Mkt-RF"] + rng.normal(0, 2, len(f))
    notes = regress(noisy.rename("X")[:40], f, COLS)["notes"]
    assert any("R2" in n for n in notes) and any("only 40 days" in n for n in notes) and SHORT_NOTE in notes
    alpha = f["RF"] + 0.1 + f["Mkt-RF"] + rng.normal(0, 0.2, len(f))
    assert regress(alpha.rename("X"), f, COLS)["notes"] == [SHORT_NOTE]  # |alpha t| above 2 still says the sample is short
    f, rng = factors(800)
    alpha = f["RF"] + 0.1 + f["Mkt-RF"] + rng.normal(0, 0.2, len(f))
    assert regress(alpha.rename("X"), f, COLS)["notes"] == []


def test_start_and_end_bound_the_days_fitted():
    f, rng = factors()
    y = (f["RF"] + f["Mkt-RF"] + rng.normal(0, 0.2, len(f))).rename("X")
    r = regress(y, f, COLS, start="2025-09-01", end="2025-12-31")
    assert (r["first"], r["last"], r["n"]) == ("2025-09-01", "2025-12-31", len(pd.bdate_range("2025-09-01", "2025-12-31")))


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


def test_currency_is_yahoos_else_the_suffixs(yahoo):
    tickers = ["SPY", "7203.T", "2330.TW", "6488.TWO", "D05.SI", "J36.SI", "BARC.L", "SAP.DE", "RY.TO", "BHP.AX", "X.ZZ"]
    assert [currency_of(t) for t in tickers] == ["USD", "JPY", "TWD", "TWD", "SGD", "USD", "GBP", "EUR", "CAD", "AUD", None]
    yahoo(currencies={"C07.SI": "USD", "BARC.L": "GBp"})  # Yahoo's answer wins; pence are pounds
    assert [currency_of(t) for t in ("C07.SI", "BARC.L", "7203.T")] == ["USD", "GBP", "JPY"]


def test_tickers_meet_factors_in_their_own_currency_or_say_why_not(yahoo, published):
    f, _ = factors(300)
    published(f, "JP")
    with pytest.raises(ValueError, match="one currency"):
        fit("JP", ["EWJ", "7203.T"])
    errors = {r["asset"]: r["error"] for r in fit("JP", ["7203.T", "BARC.L", "X.ZZ"], cols=COLS, currency="USD")}
    assert "ask currency JPY" in errors["7203.T"]
    assert "JP factors come in USD or JPY only" in errors["BARC.L"] and "pass them as returns" in errors["BARC.L"]
    assert "unknown" in errors["X.ZZ"]


def test_tickers_are_priced_and_fitted(yahoo, published):
    f, rng = factors(300)
    published(f)
    y = f["RF"] + f[COLS] @ [0.9, 0.3, 0.0] + rng.normal(0, 0.1, len(f))
    yahoo(closes({"FUND": y}), {"FUND": "USD"})
    (r, missing) = fit("US", ["fund", "NOPE"], cols=COLS)
    assert r["asset"] == "FUND" and r["n"] == 300 and abs(r["betas"]["Mkt-RF"]["beta"] - 0.9) < 0.02
    assert missing == {"asset": "NOPE", "error": "no returns from Yahoo: check the symbol (7203.T, not 7203)"}


def test_market_notes_ask_for_lag_and_capped_weights(published):
    f, rng = factors(300)
    y = f["RF"] + f["Mkt-RF"] + rng.normal(0, 0.2, len(f))
    for m in ("US", "JP", "TW"):
        published(f, m)
        published(f, m, "vwc")
    notes = lambda m, **kw: fit(m, returns={"FUND": y}, cols=COLS, **kw)[0]["notes"]
    assert any("lag=True" in n for n in notes("JP")) and not any("lag=True" in n for n in notes("JP", lag=True))
    assert not any("lag=True" in n for n in notes("US"))
    assert any("weighting vwc" in n for n in notes("TW")) and not any("weighting vwc" in n for n in notes("TW", weighting="vwc"))
    assert not any("weighting vwc" in n for n in notes("JP"))


def test_attribution_splits_the_compounded_return_exactly(published):
    f, rng = factors(300)
    published(f)
    exact = (f["RF"] + 1.2 * f["Mkt-RF"]).rename("EXACT")  # no alpha, no noise
    noisy = (f["RF"] + 0.05 + f[COLS] @ [0.8, 0.4, -0.2] + rng.normal(0, 0.5, len(f))).rename("NOISY")
    for r, y in zip(fit_attribution("US", returns={"EXACT": exact, "NOISY": noisy}, cols=COLS), [exact, noisy]):
        c = r["contributions_pct"]
        assert list(c) == ["rf", *COLS, "alpha_and_residual"]
        assert abs(r["total_return_pct"] - ((1 + y / 100).prod() - 1) * 100) < 1e-3
        assert abs(sum(c.values()) - r["total_return_pct"]) < 1e-9
    c = fit_attribution("US", returns={"EXACT": exact}, cols=COLS)[0]["contributions_pct"]
    assert abs(c["alpha_and_residual"]) < 1e-3 and abs(c["SMB"]) < 1e-3 and abs(c["HML"]) < 1e-3


def test_attribution_of_a_lagged_fit_counts_both_sessions(published):
    f, rng = factors(300)
    published(f, "JP")
    y = (f["RF"] + 0.6 * f["Mkt-RF"] + 0.4 * f["Mkt-RF"].shift(-1)).dropna()  # half its move lands a session late, no noise
    c = fit_attribution("JP", returns={"ETF": y}, cols=["Mkt-RF"], lag=True)[0]["contributions_pct"]
    assert abs(c["alpha_and_residual"]) < 1e-3 and abs(c["Mkt-RF"]) > 1


def test_portfolio_rebalanced_daily_or_held(yahoo, published):
    f, rng = factors(300)
    published(f)
    a = f["RF"] + 1.0 * f["Mkt-RF"] + 0.5 * f["SMB"]
    b = f["RF"] + 0.2 * f["Mkt-RF"] - 0.5 * f["HML"]
    yahoo(closes({"AAA": a, "BBB": b}), {"AAA": "USD", "BBB": "USD"})
    daily = fit_portfolio("US", {"aaa": 3, "BBB": 1}, cols=COLS)
    assert daily["weights"] == {"AAA": 0.75, "BBB": 0.25} and daily["weight_sum"] == 4 and daily["rebalance"] == "daily"
    assert [b["beta"] for b in daily["betas"].values()] == pytest.approx([0.8, 0.375, -0.125], abs=1e-3)
    assert any("summed to 4" in n for n in daily["notes"]) and abs(sum(daily["contributions_pct"].values()) - daily["total_return_pct"]) < 1e-9
    held = fit_portfolio("US", {"AAA": 0.75, "BBB": 0.25}, cols=COLS, rebalance="none")
    grown = 0.75 * (1 + a / 100).prod() + 0.25 * (1 + b / 100).prod() - 1
    assert held["total_return_pct"] == pytest.approx(100 * grown, abs=1e-3) and not any("summed" in n for n in held["notes"])
    for bad in ({}, {"AAA": -1}, {"AAA": float("nan")}, {"AAA": 1, "aaa": 1}):
        with pytest.raises(ValueError, match="weights"):
            fit_portfolio("US", bad)
    with pytest.raises(ValueError, match="rebalance"):
        fit_portfolio("US", {"AAA": 1}, rebalance="weekly")
    with pytest.raises(ValueError, match="no prices for NOPE"):
        fit_portfolio("US", {"AAA": 1, "NOPE": 1}, cols=COLS)


def test_portfolio_buy_and_hold_does_not_drift_before_factor_start(yahoo, published):
    f, _ = factors(300)
    published(f)
    pre = pd.bdate_range("2025-06-20", periods=7)
    a = pd.concat([pd.Series(50.0, index=pre), f["RF"] + f["Mkt-RF"]])
    b = pd.concat([pd.Series(-10.0, index=pre), f["RF"] + 0.5 * f["SMB"]])
    yahoo(closes({"AAA": a, "BBB": b}), {"AAA": "USD", "BBB": "USD"})
    held = fit_portfolio("US", {"AAA": 0.5, "BBB": 0.5}, cols=COLS, rebalance="none")
    grown = 0.5 * (1 + a.loc[f.index] / 100).prod() + 0.5 * (1 + b.loc[f.index] / 100).prod() - 1
    assert held["first"] == f"{f.index[0]:%Y-%m-%d}" and held["total_return_pct"] == pytest.approx(100 * grown, abs=1e-3)


def kf_zip(name: str, f: pd.DataFrame, japan: bool = False) -> bytes:
    """f as Ken French ships a daily file: a zip of one CSV, notes, the table, a copyright line,
    CRLF line ends; Japan's pad each cell with spaces."""
    pad = (lambda v: f"{v:<12}") if japan else (lambda v: f"{v:>8}")
    rows = [f"{d:%Y%m%d}{'    ' if japan else ''}," + ",".join(pad(f"{x:.2f}") for x in row) for d, row in zip(f.index, f.to_numpy())]
    text = "\r\n".join(["This file was created by CMPT using the 202610 CRSP database.", "", "," + ",".join(f.columns), *rows, "",
                        "Copyright 2026 Eugene F. Fama and Kenneth R. French", ""])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{name}.csv", text)
    return buf.getvalue()


@pytest.fixture
def ken_french(tmp_path, monkeypatch):
    """Ken French's library, offline: serve(name, frame, japan) puts a file up, asked lists the
    URLs fetched; the cache is under tmp_path."""
    monkeypatch.setattr(B, "CACHE", tmp_path / "cache")
    files, asked = {}, []

    def urlopen(url, timeout):
        asked.append(url)
        return io.BytesIO(files[url])

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return types.SimpleNamespace(asked=asked, serve=lambda name, f, japan=False: files.__setitem__(B.KF.format(name), kf_zip(name, f, japan)))
