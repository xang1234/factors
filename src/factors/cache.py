"""On-disk cache root, an atomic writer (a crash never leaves a half file) and a fetch-once download."""

import os
import re
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path(os.environ.get("FACTORS_CACHE") or ROOT / "data" / "cache")  # fetch cache: can be deleted and rebuilt; FACTORS_CACHE moves it (an empty one tests the suite is hermetic)
VINTAGES = ROOT / "data" / "vintages"  # benchmark and rate files under their download date: cannot be rebuilt
BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}


def download(url: str, dest: str, offline: bool = False) -> Path:
    """data/cache/universe/<dest>, fetched on first use and kept; `offline` (a replay) never
    fetches, and stops when the cache lacks it."""
    path = CACHE / "universe" / dest
    if not path.exists():
        if offline:
            raise FileNotFoundError(f"a replay never downloads, and the cache has no universe/{dest}")
        r = requests.get(url, headers=BROWSER, timeout=120)
        r.raise_for_status()
        write_atomic(path, r.content)
    return path


def dated(folder: Path, name: str, asof: pd.Timestamp | None = None) -> Path:
    """folder/<download date>/name, a rate or benchmark download: today's on a live night (the
    caller downloads it when missing), or for a replay of the night `asof` the latest copy of
    `name` kept dated by then, else the latest kept (the research backfill's, whose rates dated
    after `asof` the caller drops). A download can hold only some files (validate's, one cut
    short), so only copies of `name` count. A replay never downloads: with none kept it stops."""
    if asof is None:
        return folder / f"{pd.Timestamp.now():%Y%m%d}" / name
    have = [p / name for p in sorted(folder.glob("[0-9]" * 8)) if (p / name).exists()]
    pick = [p for p in have if pd.Timestamp(p.parent.name) <= asof] or have
    if not pick:
        raise FileNotFoundError(f"a replay never downloads, and no {folder.name} download kept {name}")
    return pick[-1]


def until(rate: pd.Series, asof: pd.Timestamp | None) -> pd.Series:
    """The rates dated by `asof`, all of them without one."""
    return rate if asof is None else rate[rate.index <= asof]


def write_atomic(path: Path, data: bytes | pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if isinstance(data, pd.DataFrame):
        data.to_parquet(tmp, index=False)
    else:
        tmp.write_bytes(data)
    os.replace(tmp, path)


DAY = re.compile(r"(?<!\d)\d{8}(?!\d)")


def write_copy(path: Path, data: bytes) -> None:
    """write_atomic for a download kept under its date (a YYYYMMDD folder or name part). A copy
    byte for byte the latest earlier one is a hard link to it, so a store snapshot, which keeps
    hard links, holds each distinct copy once: most listing, rate and benchmark downloads repeat
    the day before's."""
    parts = path.parts
    at = max((i for i, part in enumerate(parts) if DAY.search(part)), default=None)  # the download's own date, the last one in the path
    if at is not None:
        day = DAY.search(parts[at]).group()
        base, pattern = Path(*parts[:at]), str(Path(DAY.sub("[0-9]" * 8, parts[at]), *parts[at + 1:]))
        earlier = sorted((DAY.search(q.relative_to(base).parts[0]).group(), q) for q in base.glob(pattern))
        earlier = [q for d, q in earlier if d < day]
        if earlier and earlier[-1].read_bytes() == data:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.unlink(missing_ok=True)
            os.link(earlier[-1], tmp)
            os.replace(tmp, path)
            return
    write_atomic(path, data)
