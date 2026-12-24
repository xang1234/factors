"""Factor X-ray of well-known ETFs for the dashboard: FF6 betas, t-stats, R², alpha, a return
attribution and a one-line takeaway per fund, on its market's vw and vwc factors, in one JSON.

    python -m factors.xray --data-dir site/data --out site/data/etf_betas.json

--data-dir holds the release files, flat as the Pages deploy downloads them, or in <M>/ folders
as a checkout's output/. Each fund meets factors in its own quote currency; a US-listed fund of an
Asian market is fitted with lag, since it trades after that market closes."""

import argparse
import importlib
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd

betas = importlib.import_module("factors.betas")

ETFS = {
    "US": [("SPY", "S&P 500"), ("QQQ", "Nasdaq-100"), ("IWM", "Russell 2000"), ("IWD", "Russell 1000 Value"),
           ("IWF", "Russell 1000 Growth"), ("VTV", "Vanguard Value"), ("RSP", "S&P 500 Equal Weight"),
           ("MTUM", "MSCI USA Momentum"), ("QUAL", "MSCI USA Quality"), ("USMV", "MSCI USA Min Vol"),
           ("SCHD", "US Dividend 100"), ("AVUV", "Avantis US Small Cap Value"), ("ARKK", "ARK Innovation"),
           ("XLK", "Technology Select Sector"), ("XLE", "Energy Select Sector")],
    "JP": [("EWJ", "iShares MSCI Japan"), ("DXJ", "WisdomTree Japan Hedged Equity"), ("SCJ", "iShares MSCI Japan Small-Cap"),
           ("1306.T", "NEXT FUNDS TOPIX"), ("1321.T", "NEXT FUNDS Nikkei 225"), ("1489.T", "Nikkei High Dividend 50"),
           ("1615.T", "TOPIX Banks"), ("2516.T", "TSE Growth Market 250")],
    "HK": [("EWH", "iShares MSCI Hong Kong"), ("2800.HK", "Tracker Fund (Hang Seng)"),
           ("2828.HK", "Hang Seng China Enterprises"), ("3067.HK", "iShares Hang Seng TECH")],
    "SG": [("EWS", "iShares MSCI Singapore"), ("ES3.SI", "SPDR Straits Times Index"), ("CLR.SI", "Lion-Phillip S-REIT")],
    "KR": [("EWY", "iShares MSCI South Korea"), ("069500.KS", "KODEX 200"), ("229200.KS", "KODEX KOSDAQ 150"),
           ("091160.KS", "KODEX Semiconductor")],
    "TW": [("EWT", "iShares MSCI Taiwan"), ("0050.TW", "Yuanta Taiwan 50"), ("0056.TW", "Yuanta High Dividend"),
           ("00878.TW", "Cathay ESG High Dividend")],
}
TILTS = {"SMB": ("small-cap", "large-cap"), "HML": ("value", "growth"), "RMW": ("high-profitability", "low-profitability"),
         "CMA": ("conservative-investment", "aggressive-investment"), "UMD": ("momentum", "anti-momentum")}


def takeaway(fit: dict) -> str:
    """The fit in a sentence: its market beta, and each style beta with |t| >= 2 and |beta| >= 0.15."""
    mkt = fit["betas"]["Mkt-RF"]["beta"]
    tilts = [TILTS[c][b["beta"] < 0] for c, b in fit["betas"].items() if c in TILTS and abs(b["t"]) >= 2 and abs(b["beta"]) >= 0.15]
    s = f"{'High-beta' if mkt > 1.15 else 'Defensive' if mkt < 0.85 else 'Market-like'} (market beta {mkt:.2f})"
    s += f", {', '.join(tilts[:-1])} and {tilts[-1]} tilts" if len(tilts) > 1 else f", {tilts[0]} tilt" if tilts else ", no clear style tilt"
    return s + (f"; the factors explain only {fit['r2']:.0%} of its daily moves." if fit["r2"] < 0.7 else ".")


def fit_one(r: pd.Series, f: pd.DataFrame, lag: bool) -> dict:
    """betas.regress on FF6, with each factor's share of the annual excess return (beta times its
    mean over the fitted days, x 252) and the takeaway. A day of 50% or more is left out: no fund
    here moves that much, and Yahoo's adjusted closes sometimes miss a split (1306.T fell 90% on
    2026-03-30 and rose 948% two sessions later)."""
    split = r.abs() >= 50
    r = r[~split]
    res = betas.regress(r, f, betas.FF6, lag)
    if split.any():
        res["notes"].append(f"left out {split.sum()} days of 50% or more, a split Yahoo's prices miss")
    days = pd.concat([r, f[["RF", *betas.FF6]]], axis=1, join="inner").dropna().loc[res["first"]:res["last"]]
    # ponytail: same-day factor means; with lag the sample also needs the next session, a day off at most
    res["attrib_ann_pct"] = {c: round(res["betas"][c]["beta"] * days[c].mean() * 252, 2) for c in betas.FF6}
    res["takeaway"] = takeaway(res)
    return res


def load(data_dir: Path, keys: set) -> dict:
    """betas.load_factors for each (market, weighting, currency), read from data_dir."""
    data_dir = data_dir.resolve()
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, FACTORS_OUTPUT=tmp):
        for m in {m for m, _, _ in keys}:  # load_factors reads <FACTORS_OUTPUT>/<M>/<file>
            Path(tmp, m).symlink_to(data_dir / m if (data_dir / m).is_dir() else data_dir, target_is_directory=True)
        return {k: betas.load_factors(*k) for k in keys}


def build(data_dir: Path, etfs: dict) -> dict:
    items = [(m, t, name) for m, funds in etfs.items() for t, name in funds]
    with ThreadPoolExecutor(8) as pool:
        ccys = list(pool.map(betas.currency_of, [t for _, t, _ in items]))
    plan = [(m, t, name, c or "USD") for (m, t, name), c in zip(items, ccys)]
    factors = load(data_dir, {(m, w, c) for m, _, _, c in plan for w in ("vw", "vwc")})
    rets = betas.prices([t for _, t, _, _ in plan], min(f.index[0] for f in factors.values()) - pd.Timedelta(days=10))
    out = {"generated": date.today().isoformat(), "factors": betas.FF6, "markets": {}}
    for m, t, name, c in plan:
        lag, fits = m != "US" and c == "USD", {}
        for w in ("vw", "vwc"):
            try:
                fits[w] = fit_one(rets[t].rename(t), factors[m, w, c], lag)
            except ValueError as e:
                fits[w] = {"error": str(e)}
        out["markets"].setdefault(m, []).append({"ticker": t, "name": name, "currency": c, "lag": lag, "fits": fits})
    return out


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m factors.xray", description=__doc__.split("\n\n")[0])
    p.add_argument("--data-dir", type=Path, required=True, help="the release files: site/data, or a checkout's output/")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    res = build(a.data_dir, ETFS)
    funds = [x for xs in res["markets"].values() for x in xs]
    ok = sum("error" not in x["fits"]["vw"] for x in funds)
    if not ok:
        raise SystemExit("no ETF could be fitted: is Yahoo reachable?")
    a.out.write_text(json.dumps(res, allow_nan=False, separators=(",", ":")))
    print(f"{a.out}: {ok} of {len(funds)} ETFs fitted")


if __name__ == "__main__":
    main()
