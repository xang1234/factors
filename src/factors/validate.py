"""Compare our daily USD factors with Ken French, AQR and JKP, and our NYSE breakpoints with KF's.

Writes output/<market>/validation.md. Reads our factors back from the published CSVs, so the
file format is checked by the same pass.
"""

import numpy as np
import pandas as pd

from factors import ledger
from factors.cache import ROOT
from factors.markets import Market
from factors.returns import FACTORS, WEIGHTS
from factors.sources import aqr, jkp, kf

# what a reader needs to know about a source before reading its rows
NOTES = {
    "jkp": "JKP (jkpfactors.com, CC BY-NC 4.0: downloaded for validation only, never re-hosted) sorts stocks into "
           "terciles each month with value weights capped at the NYSE 80th percentile, not 2x3 portfolios, so lower "
           "correlations are expected than against Ken French. Its daily files end in December 2025, so the overlap is "
           "July to December 2025, about 125 trading days and 6 months. Its returns are already signed by each "
           "factor's direction (small minus big, low minus high asset growth, losers minus winners, low minus high "
           "beta). Its be_me divides by the latest month-end ME, so it serves HML_DEVIL as well as HML.",
}


def benchmark(source: str, series: str) -> pd.Series:
    """Daily returns, or monthly ones on a PeriodIndex (Ken French's monthly-only files)."""
    name, col = series.split(":")
    if source == "jkp":
        return jkp.daily(name, col)
    return kf.daily(name)[col] if source == "kf" else aqr.daily(name, col)


def _monthly(r: pd.Series) -> pd.Series:
    return (1 + r).groupby(r.index.to_period("M")).prod() - 1


def compare(ours: pd.Series, theirs: pd.Series) -> dict:
    both = pd.concat([ours, theirs], axis=1, keys=["ours", "theirs"], sort=True).dropna()
    diff = both["ours"] - both["theirs"]
    # a whole month: every session we publish in it (a row of our file, with a value or not) has
    # a value in both series, it lies inside the overlap, and it has ended (a series goes on past
    # it, or its last day is the month's last business day). A benchmark's row on a day our
    # market was shut is no session: AQR keeps US holidays, with returns near 1e-4.
    days = ours.index
    span = pd.DataFrame({"min": days, "max": days, "missing": ~days.isin(both.index)}, index=days).groupby(
        days.to_period("M")).agg({"min": "min", "max": "max", "missing": "any"})
    last = max(ours.dropna().index[-1], theirs.dropna().index[-1]).to_period("M")
    ended = (span.index < last) | (span["max"] == span["max"] + pd.offsets.BMonthEnd(0))
    span = span[(span["min"] >= both.index[0]) & (span["max"] <= both.index[-1]) & ended & ~span["missing"]]
    whole = both[both.index.to_period("M").isin(span.index)]
    mo = pd.concat([_monthly(whole["ours"]), _monthly(whole["theirs"])], axis=1)
    return {
        "days": len(both),
        "first": f"{both.index[0]:%Y-%m-%d}", "last": f"{both.index[-1]:%Y-%m-%d}",
        "daily corr": both.corr().iloc[0, 1],
        "monthly corr": mo.corr().iloc[0, 1], "months": len(mo),
        "TE % ann": diff.std() * np.sqrt(252) * 100,
        "mean diff % ann": diff.mean() * 252 * 100,
        "ours % ann": both["ours"].mean() * 252 * 100, "theirs % ann": both["theirs"].mean() * 252 * 100,
        "vol ratio": both["ours"].std() / both["theirs"].std(),
    }


def _whole_months(r: pd.Series) -> pd.Series:
    """r compounded by month, less a first month joined late or a last one still open."""
    d = r.dropna()
    mo = _monthly(d)
    if d.index[0] > pd.offsets.BMonthBegin().rollback(d.index[0]):
        mo = mo.iloc[1:]
    if d.index[-1] < pd.offsets.BMonthEnd().rollforward(d.index[-1]):
        mo = mo.iloc[:-1]
    return mo


def compare_monthly(ours: pd.Series, theirs: pd.Series) -> dict:
    """Ours compounded over whole months against a monthly benchmark."""
    both = pd.concat([_whole_months(ours), theirs], axis=1, keys=["ours", "theirs"]).dropna()
    diff = both["ours"] - both["theirs"]
    return {
        "months": len(both), "first": str(both.index[0]), "last": str(both.index[-1]),
        "monthly corr": both.corr().iloc[0, 1],
        "TE % ann": diff.std() * np.sqrt(12) * 100, "mean diff % ann": diff.mean() * 12 * 100,
        "ours % ann": both["ours"].mean() * 12 * 100, "theirs % ann": both["theirs"].mean() * 12 * 100,
        "vol ratio": both["ours"].std() / both["theirs"].std(),
    }


def no_benchmark(market: Market, ours: pd.DataFrame) -> list[str]:
    """Rows for our factors no benchmark names: return, volatility, t-statistic of the mean, and
    correlation with our UMD and HML, daily and over whole months."""
    named = {f for f, _, _ in market.benchmarks} | {"RF"}
    mo = ours.apply(_whole_months)
    rows = []
    for name in [c for c in ours.columns if c not in named]:
        r = ours[name].dropna()
        rows.append(f"| {name} | {len(r)} | {r.mean() * 252 * 100:.2f} | {r.std() * np.sqrt(252) * 100:.2f} | "
                    f"{r.mean() / r.std() * np.sqrt(len(r)):.2f} | "
                    + " | ".join(f"{ours[name].corr(ours[o]):.3f} | {mo[name].corr(mo[o]):.3f}" for o in ("UMD", "HML")) + " |")
    return rows


def turnover_table(market: Market, sorts: list[str]) -> list[str]:
    """Stocks per portfolio and one-way turnover per formation, at formation weights (value
    weights, before the drift between formations)."""
    m = ledger.memberships(ROOT, market.name)
    lines = ["| sort | portfolio | formations | stocks, mean (min to max) | one-way turnover per formation, mean |", "|---|---|---|---|---|"]
    for (sort, size, bucket), g in m[m["sort"].isin(sorts)].groupby(["sort", "size", "bucket"]):
        w = g.pivot_table(index="formation", columns="symbol", values="me", aggfunc="sum").fillna(0)
        w = w.div(w.sum(axis=1), axis=0)
        n = g.groupby("formation").size()
        lines.append(f"| {sort} | {size}/{bucket} | {len(n)} | {n.mean():.0f} ({n.min()} to {n.max()}) | "
                     f"{0.5 * w.diff().abs().sum(axis=1).iloc[1:].mean():.1%} |")
    return lines


def _our_breakpoints(market: Market) -> pd.DataFrame:
    """Our NYSE breakpoints per frozen formation, each firm counted once (a firm's classes share
    its signal and bucket)."""
    m = ledger.memberships(ROOT, market.name)
    m = m[m["sort"].isin(list(market.kf_breakpoints))]
    m = m[m["formation"] == m.groupby(m["formation"].dt.to_period("M"))["formation"].transform("max")]  # PRIOR forms daily
    rows = []
    for (f, sort), g in m.groupby(["formation", "sort"]):
        nyse = g[market.char_breakpoint_stocks(g).to_numpy()].drop_duplicates("firm")
        rows.append({"formation": f, "sort": sort, "n": len(nyse),
                     "p30": nyse["signal"].quantile(0.3), "p70": nyse["signal"].quantile(0.7)})
    return pd.DataFrame(rows)


def breakpoints_table(market: Market) -> list[str]:
    ours = _our_breakpoints(market)
    lines = ["| formation | sort | NYSE n ours / KF | 30th ours / KF | 70th ours / KF |", "|---|---|---|---|---|"]
    for r in ours.itertuples():
        name, unit = market.kf_breakpoints[r.sort]
        key = f"{r.formation:%Y%m}" if r.sort == "PRIOR" else f"{r.formation:%Y}"
        if r.sort == "PRIOR" and r.formation.month not in (6, 12):
            continue  # two months a year keep the table short
        k = kf.breakpoints(name)
        if key not in k.index:
            continue
        lines.append(f"| {r.formation:%Y-%m} | {r.sort} | {r.n} / {k.loc[key, 'n']:.0f} | {r.p30:.3f} / {k.loc[key, 30] / unit:.3f} | "
                     f"{r.p70:.3f} / {k.loc[key, 70] / unit:.3f} |")
    return lines


def _row(f: str, src: str, series: str, r: dict, cols: list[str]) -> str:
    name, col = series.split(":")
    label = f"{src.upper()} " + (col if src == "kf" and "days" in r else f"{name} {col}")
    return f"| {f} | {label} | " + " | ".join(f"{r[c]:.3f}" if isinstance(r[c], float) else str(r[c]) for c in cols) + " |"


def validate(market: Market) -> None:
    out = ROOT / "output" / market.name
    lines = [f"# {market.name} validation", "",
             f"Our USD factors (`{market.name}_factors_<weighting>_daily.csv`, read back from the CSV) against the "
             "benchmark named per row, on the days both have. TE and mean difference are annualized "
             "(daily x 252, std x sqrt 252), in percent. Monthly correlation uses whole months only. "
             f"Benchmark files downloaded {pd.Timestamp.now():%Y-%m-%d}, kept under data/vintages/.", ""]
    lines += [NOTES[s] + "\n" for s in dict.fromkeys(src for _, src, _ in market.benchmarks) if s in NOTES]
    cols = ["days", "first", "last", "daily corr", "monthly corr", "months", "TE % ann", "mean diff % ann",
            "ours % ann", "theirs % ann", "vol ratio"]
    mcols = ["months", "first", "last", "monthly corr", "TE % ann", "mean diff % ann", "ours % ann", "theirs % ann", "vol ratio"]
    for weighting in WEIGHTS:
        ours = kf.parse((out / f"{market.name}_factors_{weighting}_daily.csv").read_text())
        daily, monthly = [], []
        for f, src, series in market.benchmarks:
            theirs = benchmark(src, series)
            if isinstance(theirs.index, pd.PeriodIndex):
                monthly.append(_row(f, src, series, compare_monthly(ours[f], theirs), mcols))
            else:
                daily.append(_row(f, src, series, compare(ours[f], theirs), cols))
        lines += [f"## {weighting}", "", "| factor | benchmark | " + " | ".join(cols) + " |",
                  "|---|---|" + "---|" * len(cols), *daily, ""]
        if monthly:
            lines += [f"## {weighting}, monthly-only benchmarks", "",
                      "Our daily returns compounded to whole months. TE and mean difference annualized as monthly x 12 "
                      "and std x sqrt 12.", "", "| factor | benchmark | " + " | ".join(mcols) + " |",
                      "|---|---|" + "---|" * len(mcols), *monthly, ""]
        if rows := no_benchmark(market, ours):
            lines += [f"## {weighting}, factors without a benchmark", "",
                      "Annualized mean and volatility in percent; t is the mean over its standard error. Correlations "
                      "are with our own UMD and HML, daily and over whole months.", "",
                      "| factor | days | % ann | vol % ann | t | UMD daily | UMD monthly | HML daily | HML monthly |",
                      "|---|---|---|---|---|---|---|---|---|", *rows, ""]
    unnamed = [f for f in FACTORS if f in ours and f not in {b for b, _, _ in market.benchmarks}]
    if unnamed:
        lines += ["## Portfolios of the factors without a benchmark", "", *turnover_table(market, [FACTORS[f].long[0][0] for f in unnamed]), ""]
    if market.validation_note:
        lines += ["## Notes", "", market.validation_note, ""]
    if market.kf_breakpoints:
        lines += ["## NYSE breakpoints, ours against Ken French", "",
                  "KF's OP and INV are in percent and divided by 100 here. B/M uses ME from December t-1. "
                  "The NYSE ME percentiles behind the size cut are in coverage.md.", ""]
        lines += breakpoints_table(market)
    (out / "validation.md").write_text("\n".join(lines) + "\n")
    print((out / "validation.md").read_text())
