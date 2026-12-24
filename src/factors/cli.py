"""factors: the published factor returns, and the factor betas and return attribution of any fund
on them, from the command line."""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from factors.betas import CURRENCY, FF6, fit, fit_attribution, load, load_extended

EXAMPLES = """examples:
  factors betas JP EWJ DXJ --lag          US-listed Japan ETFs on Japan's factors
  factors betas US --csv fund.csv --md    your own daily returns, as a Markdown table
  factors attribution US SPY QQQ          where each one's return came from
  factors returns JP --monthly --tail 12  the last year of Japan's factors, monthly
  factors returns US --extend > us.csv    Ken French's US factors from 1963, then ours

Returns are simple, in percent (1.0 is 1%). The factors start in July 2025: betas are reliable,
alpha and factor premia are not, and the notes under each table say so."""


def returns_csv(path: Path) -> pd.DataFrame:
    """A CSV of daily returns in percent: a header row, then a date and one column per asset; a
    lone column named return(s) takes the file's name."""
    df = pd.read_csv(path, index_col=0)
    return df.set_axis([path.stem if df.shape[1] == 1 and str(c).lower() in ("return", "returns") else str(c) for c in df.columns], axis=1)


def render(results: list[dict], attribution: bool, md: bool) -> str:
    """results as an aligned table, or a Markdown one, with each note once, naming its assets."""
    fitted = [r for r in results if "error" not in r]
    if attribution:
        head = ["asset", "n", "first", "last", "total %", *(fitted[0]["contributions_pct"] if fitted else [])]
        rows = [[r["asset"], r["n"], r["first"], r["last"], f"{r['total_return_pct']:.2f}",
                 *(f"{v:.2f}" for v in r["contributions_pct"].values())] for r in fitted]
    else:
        head = ["asset", "n", "R2", "adj R2", "alpha %/yr (t)", *(fitted[0]["betas"] if fitted else [])]
        rows = [[r["asset"], r["n"], f"{r['r2']:.2f}", f"{r['adj_r2']:.2f}", f"{r['alpha_ann_pct']:.1f} ({r['alpha_t']:.1f})",
                 *(f"{b['beta']:.2f} ({b['t']:.1f})" for b in r["betas"].values())] for r in fitted]
    rows = [[str(c) for c in row] for row in rows]
    notes = {}
    for r in fitted:
        for note in r["notes"]:
            notes.setdefault(note, []).append(r["asset"])
    tail = [f"{r['asset']}: {r['error']}" for r in results if "error" in r] + [f"{n} ({', '.join(a)})" for n, a in notes.items()]
    if md:
        lines = ["| " + " | ".join(row) + " |" for row in [head, ["---"] + ["---:"] * (len(head) - 1), *rows]]
        tail = [f"- {t}" for t in tail]
    else:
        width = [max(map(len, col)) for col in zip(head, *rows)]
        lines = ["  ".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(row, width))) for row in [head, *rows]]
    return "\n".join(lines + ([""] + tail if tail else []))


def run_fit(args) -> int:
    returns = returns_csv(args.csv) if args.csv else None
    if not args.tickers and returns is None:
        raise ValueError("give tickers, --csv PATH, or both")
    cols = (args.factors or FF6) + (["BAB"] if args.bab else [])
    results = (fit_attribution if args.command == "attribution" else fit)(
        args.market, args.tickers, returns, cols, "vwc" if args.vwc else "vw", args.currency, args.lag, args.start, args.end)
    print(json.dumps(results, indent=2) if args.json else render(results, args.command == "attribution", args.md))
    return 1 if any("error" in r for r in results) else 0


def run_returns(args) -> int:
    freq = "M" if args.monthly else "D"
    if args.extend:
        if args.currency not in (None, "USD"):
            raise ValueError("--extend splices Ken French's factors, which are in USD")
        f = load_extended(args.market, "vwc" if args.vwc else "vw", freq, args.start, args.end)
    else:
        f = load(args.market, "vwc" if args.vwc else "vw", args.currency or "USD", freq, args.start, args.end)
    f = f.head(args.head) if args.head is not None else f.tail(args.tail) if args.tail is not None else f
    if args.monthly:
        f.index = f.index.strftime("%Y-%m")
    sys.stdout.write(f.round(4).to_csv(index_label="date", date_format="%Y-%m-%d"))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="factors", description="Daily Fama-French factors for the US, Japan, Hong Kong,\n"
                                "Singapore, Korea and Taiwan, and the factor betas of any fund on them.",
                                epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True, metavar="{betas,attribution,returns}")
    market = dict(type=str.upper, choices=list(CURRENCY), metavar="market", help=f"one of {', '.join(CURRENCY)}")
    for name, about in [("betas", "factor betas of tickers or your own returns"),
                        ("attribution", "split each asset's return into rf, factor and alpha parts")]:
        s = sub.add_parser(name, help=about, description=f"{about[0].upper()}{about[1:]}, on a market's daily factors.",
                           epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
        s.set_defaults(run=run_fit)
        s.add_argument("market", **market)
        s.add_argument("tickers", nargs="*", type=str.upper, help="Yahoo symbols: SPY, EWJ, 7203.T")
        s.add_argument("--csv", type=Path, metavar="PATH", help="your own daily returns in percent: a header row, then date "
                       "and one column per asset (date,return names the asset after the file)")
        s.add_argument("--factors", type=lambda v: [c.strip() for c in v.split(",") if c.strip()], metavar="LIST",
                       help=f"comma-separated (default {','.join(FF6)})")
        s.add_argument("--bab", action="store_true", help="add betting against beta")
        s.add_argument("--vwc", action="store_true", help="capped value weights (recommended for KR and TW)")
        s.add_argument("--currency", type=str.upper, metavar="CCY", help="USD or the market's own (default the tickers' own)")
        s.add_argument("--lag", action="store_true", help="add the next session's factors, for a fund that trades after "
                       "the market closes (a US-listed Japan ETF)")
        s.add_argument("--start", metavar="YYYY-MM-DD", help="first day to fit")
        s.add_argument("--end", metavar="YYYY-MM-DD", help="last day to fit")
        out = s.add_mutually_exclusive_group()
        out.add_argument("--json", action="store_true", help="print the results as JSON")
        out.add_argument("--md", action="store_true", help="print a Markdown table")
    r = sub.add_parser("returns", help="a market's factor returns as CSV", description="A market's factor returns and RF, "
                       "in percent per period, as CSV on stdout.", epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    r.set_defaults(run=run_returns)
    r.add_argument("market", **market)
    r.add_argument("--vwc", action="store_true", help="capped value weights")
    r.add_argument("--currency", type=str.upper, metavar="CCY", help="USD (default) or the market's own")
    r.add_argument("--monthly", action="store_true", help="compound the days to months")
    r.add_argument("--extend", action="store_true", help="Ken French's history first (US from 1963, JP from 1990; vw, USD)")
    r.add_argument("--start", metavar="YYYY-MM-DD", help="first day")
    r.add_argument("--end", metavar="YYYY-MM-DD", help="last day")
    rows = r.add_mutually_exclusive_group()
    rows.add_argument("--head", type=int, metavar="N", help="only the first N rows")
    rows.add_argument("--tail", type=int, metavar="N", help="only the last N rows")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except (ValueError, OSError) as e:  # a bad argument, file or download: the reason, not a traceback
        print(f"factors: {e}", file=sys.stderr)
        return 2
