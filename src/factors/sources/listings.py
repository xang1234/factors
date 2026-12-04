"""Exchange listing downloads, kept one file per day so each day's listing is a vintage."""

import time
import warnings
from pathlib import Path

import pandas as pd
import requests

from factors.cache import CACHE, write_copy

BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}


def _today() -> pd.Timestamp:
    return pd.Timestamp.now().normalize()


STALE_DAYS = 10  # how long a refused download may stand on the newest earlier copy


def download(url: str, name: str, headers: dict | None = None) -> bytes:
    """Today's copy of a listing, fetched on first use and kept under today's date. Some sites
    refuse some GitHub runner addresses (KIND answered 403 to two runs and 200 to the next four),
    so a failed fetch is retried, then stands on the newest earlier copy for up to STALE_DAYS,
    writing no copy for today: a replay of tonight reads that same earlier copy."""
    path = CACHE / "listings" / _today().strftime("%Y%m%d") / name
    if path.exists():
        return path.read_bytes()
    for wait in (5, 20, None):
        try:
            r = requests.get(url, headers={**BROWSER, **(headers or {})}, timeout=120)
            r.raise_for_status()
            write_copy(path, r.content)
            return r.content
        except requests.RequestException as e:
            err = e
            if wait:
                time.sleep(wait)
    earlier = [(day, p) for day, p in history(name) if _today() - day <= pd.Timedelta(days=STALE_DAYS)]
    if not earlier:
        raise err
    day, p = earlier[-1]
    warnings.warn(f"{name}: {err}; standing on the {day:%Y-%m-%d} copy")
    return p.read_bytes()


def history(name: str) -> list[tuple[pd.Timestamp, Path]]:
    """Every downloaded copy of a listing, oldest first, each with the day it was downloaded."""
    return [(pd.Timestamp(p.parent.name), p) for p in sorted((CACHE / "listings").glob(f"[0-9]*/{name}"))]


def listed_at(rows: pd.DataFrame, date: pd.Timestamp) -> pd.Series:
    """symbol -> exchange on `date`, from lists that give each company's listing date (KIND,
    TWSE, TPEx): each source's latest copy dated on or before it, less the companies it lists
    only later. A copy stands until the next, so a company a copy drops is out from that copy
    until one has it again. Before a source's first copy the first stands with its listing dates:
    the lists hold only current companies, so a stock delisted before the first copy is missing,
    as it is from Yahoo."""
    first = rows["asof"] == rows.groupby("source")["asof"].transform("min")
    known = rows[(rows["asof"] <= date) | first]
    on = known[(known["asof"] == known.groupby("source")["asof"].transform("max")) & (known["listed"] <= date)]
    return on.sort_values("asof", kind="stable").drop_duplicates("symbol", keep="last").set_index("symbol")["exchange"].sort_index()


def share_check(yahoo: pd.Series, ref: pd.Series, me: pd.Series, what: str) -> list[str]:
    """coverage.md lines: Yahoo's latest share count over a reference count per stock, how many
    are within 2%, below and above, and the stocks off by more that hold the most ME."""
    r = (yahoo / ref).dropna()
    w = me.reindex(r.index).fillna(0)
    near, low = (r - 1).abs() <= 0.02, r < 0.98
    off = w[~near].sort_values(ascending=False).index[:10]
    return ["", f"Yahoo's latest share count over {what}: {len(r)} stocks, median ratio {r.median():.3f}; "
            f"{near.sum()} within 2% ({w[near].sum() / w.sum():.1%} of their ME), {low.sum()} below "
            f"({w[low].sum() / w.sum():.1%}), {(~near & ~low).sum()} above ({w[~near & ~low].sum() / w.sum():.1%}). "
            "Off by more, largest by ME: " + (", ".join(f"{s} {r[s]:.3f}" for s in off) or "none") + "."]
