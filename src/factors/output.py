"""Ken French daily CSV layout: preamble, blank line, ',Name,...' header, YYYYMMDD rows in
percent, blank line, footer. stock-screener's parse_ken_french_daily reads it unchanged.

A published row never changes. Each build copies the rows already in the file as they stand,
adds only the days after its last row, and reports where tonight's values differ from a
published row; corrections.csv logs those, dated."""

from pathlib import Path

import pandas as pd

from factors.cache import write_atomic

CORRECTIONS = ["detected_on", "file", "date", "factor", "published", "restated"]


def _cell(v: float) -> str:
    return f"{v:10.4f}".replace("-0.0000", " 0.0000") if pd.notna(v) else "    -99.99"


def _rows(path: Path) -> tuple[list[str], dict[str, str]]:
    """(header columns, YYYYMMDD -> data line) of a published file."""
    if not path.exists():
        return [], {}
    lines = iter(path.read_text().splitlines())
    header = next(line for line in lines if line.startswith(","))
    rows = {}
    for line in lines:
        if not line.strip():
            break
        rows[line.split(",", 1)[0]] = line
    return header.split(",")[1:], rows


def _cells(df: pd.DataFrame) -> dict[str, list[str]]:
    return {f"{d:%Y%m%d}": [_cell(v) for v in r] for d, r in zip(df.index, (df * 100).to_numpy())}


def write_kf_csv(df: pd.DataFrame, path: Path, preamble: str, now: pd.DataFrame | None = None) -> pd.DataFrame:
    """Write `df` (decimal returns) in KF layout, keeping every row the file already has and
    adding, in date order, those of its days the file lacks (a session that appeared late too).
    Returns tonight's value (`now`, by default `df`) of each published cell it recomputes, those
    added tonight included: date, factor, published, restated."""
    cols, old = _rows(path)
    if cols and cols != list(df.columns):
        raise ValueError(f"{path} has columns {cols}, not {list(df.columns)}: a new layout needs a new file")
    rows = dict(sorted({**{d: f"{d}," + ",".join(cells) for d, cells in _cells(df).items()}, **old}.items()))
    tonight = _cells(df if now is None else now)
    found = [(d, c, a.strip(), b.strip()) for d, line in rows.items() if d in tonight
             for c, a, b in zip(df.columns, line.split(",")[1:], tonight[d])]
    rows = rows.values()
    text = "\n".join([*preamble.strip().splitlines(), "", "," + ",".join(df.columns), *rows, "",
                      f"Built from free data; see PLAN.md and output/{path.parent.name}/validation.md.", ""])
    write_atomic(path, text.encode())
    return pd.DataFrame(found, columns=["date", "factor", "published", "restated"])


def log_corrections(path: Path, file: str, found: pd.DataFrame, night: pd.Timestamp) -> int:
    """Append to corrections.csv each cell of `file` recomputed tonight (`found`) whose value
    differs from the one standing (the last correction logged, else the published value),
    including a correction withdrawn when a value returns to what was published. A cell tonight
    did not recompute keeps its standing value. Returns the rows added."""
    old = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame(columns=CORRECTIONS)
    logged = old[old["file"] == file].drop_duplicates(["date", "factor"], keep="last").set_index(["date", "factor"])
    found = found.set_index(["date", "factor"])
    standing = logged["restated"].reindex(found.index).fillna(found["published"])
    add = found[found["restated"] != standing].reset_index()
    if len(add):
        add = add.assign(detected_on=f"{night:%Y-%m-%d}", file=file)[CORRECTIONS]
        write_atomic(path, pd.concat([old, add], ignore_index=True).to_csv(index=False).encode())
    return len(add)
