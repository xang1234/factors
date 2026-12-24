import importlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from factors import xray

betas = importlib.import_module("factors.betas")

ROOT = Path(__file__).parents[1]
OUTPUT = ROOT / "output"


def factor_frame(market, currency, weighting="vw"):
    os.environ["FACTORS_OUTPUT"] = str(OUTPUT)
    try:
        return betas.load_factors(market, weighting, currency)
    finally:
        del os.environ["FACTORS_OUTPUT"]


def mix(f, loads, seed, lag=None):
    """RF plus a known mix of factors (with lag, split between the day and the next session), plus noise."""
    x = f[list(loads)] @ list(loads.values())
    if lag:
        x = lag * x + (1 - lag) * x.shift(-1)
    return (f["RF"] + x + np.random.default_rng(seed).normal(0, 0.1, len(f))).dropna()


def fake_yahoo(monkeypatch, series):
    monkeypatch.setattr(betas, "prices", lambda tickers, start: {t: series.get(t, pd.Series(dtype=float)) for t in tickers})
    monkeypatch.setattr(betas, "currency_of", lambda t: next((c for sfx, c in betas.SUFFIX.items() if t.upper().endswith(sfx)), "USD"))


def test_build_fits_each_fund_on_its_market_in_its_currency(monkeypatch):
    us, jp_jpy, jp_usd = factor_frame("US", "USD"), factor_frame("JP", "JPY"), factor_frame("JP", "USD")
    small = mix(us, {"Mkt-RF": 1.2, "SMB": 0.6}, 1)
    small.iloc[100] = -90.0  # a split Yahoo missed
    fake_yahoo(monkeypatch, {"SMALL": small, "1306.T": mix(jp_jpy, {"Mkt-RF": 0.9, "HML": -0.4}, 2),
                             "EWJ": mix(jp_usd, {"Mkt-RF": 1.0}, 3, lag=0.6)})
    res = xray.build(OUTPUT, {"US": [("SMALL", "a")], "JP": [("1306.T", "b"), ("EWJ", "c")], "HK": [("GONE.HK", "d")]})
    json.dumps(res, allow_nan=False)
    assert res["factors"] == betas.FF6 and list(res["markets"]) == ["US", "JP", "HK"]

    a, b, c = res["markets"]["US"][0], *res["markets"]["JP"]
    assert (a["currency"], a["lag"], b["currency"], b["lag"], c["currency"], c["lag"]) == ("USD", False, "JPY", False, "USD", True)
    fit = a["fits"]["vw"]
    assert set(fit) >= {"n", "first", "last", "r2", "alpha_ann_pct", "alpha_t", "betas", "notes", "attrib_ann_pct", "takeaway"}
    assert abs(fit["betas"]["Mkt-RF"]["beta"] - 1.2) < 0.05 and abs(fit["betas"]["SMB"]["beta"] - 0.6) < 0.05
    assert "small-cap tilt" in fit["takeaway"] and any("left out 1 days" in n for n in fit["notes"])
    assert abs(b["fits"]["vw"]["betas"]["HML"]["beta"] + 0.4) < 0.05 and "growth tilt" in b["fits"]["vw"]["takeaway"]
    assert abs(c["fits"]["vw"]["betas"]["Mkt-RF"]["beta"] - 1.0) < 0.05  # the day's 0.6 and the next session's 0.4
    assert "error" not in a["fits"]["vwc"]
    # the attribution adds up, with alpha, to the mean excess return over the fitted days
    days = pd.concat([small[small.abs() < 50].rename("y"), us[["RF", *betas.FF6]]], axis=1, join="inner").dropna().loc[fit["first"]:fit["last"]]
    total = (days["y"] - days["RF"]).mean() * 252
    assert abs(sum(fit["attrib_ann_pct"].values()) + fit["alpha_ann_pct"] - total) < 0.05
    assert set(res["markets"]["HK"][0]["fits"]["vw"]) == {"error"}


def test_cli_reads_a_flat_release_folder_and_refuses_an_empty_result(tmp_path, monkeypatch):
    for name in ("US_factors_vw_daily.csv", "US_factors_vwc_daily.csv"):
        shutil.copy(OUTPUT / "US" / name, tmp_path / name)  # site/data's layout
    monkeypatch.setattr(xray, "ETFS", {"US": [("SPY", "S&P 500"), ("GONE", "x")]})
    out = tmp_path / "etf_betas.json"
    fake_yahoo(monkeypatch, {})
    with pytest.raises(SystemExit, match="no ETF"):
        xray.main(["--data-dir", str(tmp_path), "--out", str(out)])
    assert not out.exists()
    fake_yahoo(monkeypatch, {"SPY": mix(factor_frame("US", "USD"), {"Mkt-RF": 1.0}, 4)})
    xray.main(["--data-dir", str(tmp_path), "--out", str(out)])
    funds = json.loads(out.read_text())["markets"]["US"]
    assert [f["ticker"] for f in funds] == ["SPY", "GONE"] and "error" in funds[1]["fits"]["vw"]
    assert funds[0]["fits"]["vw"]["takeaway"].startswith("Market-like (market beta ") and "no clear style tilt" in funds[0]["fits"]["vw"]["takeaway"]


PURE = re.compile(r"// ---- pure:[^\n]*\n(.*)// ---- end pure ----", re.S)
NODE = """
const fs = require("fs");
const inp = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const kf = parseKF(fs.readFileSync(inp.csv, "utf8"));
const F = { dates: kf.dates, rf: kf.rows.map((r) => r[kf.cols.indexOf("RF")] * 100),
            x: Object.fromEntries(kf.cols.map((c, j) => [c, kf.rows.map((r) => r[j] * 100)])) };
const asset = new Map(inp.dates.map((d, i) => [d, inp.r[i]]));
console.log(JSON.stringify({
  kf: { cols: kf.cols, n: kf.dates.length, missing: parseKF("notes\\n,A,RF\\n20250701, -99.99, 0.01\\n").rows[0] },
  val: parseValidation(fs.readFileSync(inp.md, "utf8"), "vw")[0],
  plain: regress(asset, F, inp.cols), lag: regress(asset, F, inp.cols, true),
  pasted: parseReturns("Date,Return\\n2025-07-02,0.5%\\n07/01/2025,-1.25%\\nnot a row\\n"),
  decimals: parseReturns("20250701,0.01\\n20250702,-0.004\\n20250703,0.002"),
  behind: [behind("20261127", new Date(2026, 11, 24)), behind("20261218", new Date(2026, 11, 21)), behind("20261218", new Date(2026, 11, 22))],
}));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_pages_parsers_and_regression_match_betas(tmp_path):
    us = factor_frame("US", "USD")
    y = mix(us, {"Mkt-RF": 1.1, "SMB": 0.3, "HML": -0.2, "UMD": 0.1}, 5).rename("X")
    (tmp_path / "check.js").write_text(PURE.search((ROOT / "site" / "index.html").read_text()).group(1) + NODE)
    (tmp_path / "in.json").write_text(json.dumps({"csv": str(OUTPUT / "US" / "US_factors_vw_daily.csv"), "md": str(OUTPUT / "US" / "validation.md"),
                                                  "cols": betas.FF6, "dates": [f"{d:%Y%m%d}" for d in y.index], "r": y.tolist()}))
    js = json.loads(subprocess.run(["node", tmp_path / "check.js", tmp_path / "in.json"], capture_output=True, text=True, check=True).stdout)

    def agrees(a, b, decimals):  # betas.regress rounds; the page does not
        return abs(a - b) <= 0.5 * 10 ** -decimals + 1e-9

    for key, lag in (("plain", False), ("lag", True)):
        py, got = betas.regress(y, us, betas.FF6, lag), js[key]
        assert (got["n"], got["first"], got["last"], got["notes"]) == (py["n"], py["first"], py["last"], py["notes"])
        assert agrees(got["r2"], py["r2"], 3) and agrees(got["alpha_ann_pct"], py["alpha_ann_pct"], 2) and agrees(got["alpha_t"], py["alpha_t"], 2)
        for c in betas.FF6:
            assert agrees(got["betas"][c]["beta"], py["betas"][c]["beta"], 3) and agrees(got["betas"][c]["t"], py["betas"][c]["t"], 2)
    plain = js["plain"]
    assert [round(plain["betas"][c]["beta"], 1) for c in ("Mkt-RF", "SMB", "HML", "UMD")] == [1.1, 0.3, -0.2, 0.1]
    assert abs(sum(plain["attrib"].values()) + plain["alpha_ann_pct"] - plain["excess_ann_pct"]) < 1e-9
    lagged = js["lag"]
    assert abs(sum(lagged["attrib"].values()) + lagged["alpha_ann_pct"] - lagged["excess_ann_pct"]) < 1e-9

    assert js["kf"] == {"cols": list(us.columns), "n": len(us), "missing": [None, 0.0001]}
    assert (js["val"]["factor"], js["val"]["benchmark"]) == ("Mkt-RF", "KF Mkt-RF")
    assert {k: js["pasted"][k] for k in ("dates", "r", "unit", "skipped")} == {"dates": ["20250702", "20250701"], "r": [0.5, -1.25], "unit": "percent", "skipped": 1}
    assert js["decimals"]["unit"] == "decimals" and np.allclose(js["decimals"]["r"], [1.0, -0.4, 0.2])
    assert js["behind"] == [18, 0, 1]  # weekdays missed: the 18 after 2026-11-27 on 12-24; none over a weekend
