"""Append-only stores per market under <root>/data/store/<market>/. Yahoo-derived, so private.

ledger/<YYYY-MM>.parquet    one row per (date, symbol): ret and ret_usd (total return since the
                            last price, in the market's currency and in USD), me (in the market's
                            currency), flags (panel.FLAGS letters), fetched_at (the night it was
                            sealed). A day is sealed the night after it, and a month file only
                            ever gains new days.
restatements.parquet        detected_on, date, symbol, field, value (or letters, for flags): what a
                            later night computed for a sealed (date, symbol) where it differs from
                            what the ledger holds. A night works from the ledger with these applied.
formations/<YYYY-MM>.parquet  membership rows, frozen the night each formation is first formed.
formations/index.csv        formation, sort, rows, vintage, fetched_at for every frozen formation,
                            empty ones included.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from factors.cache import write_atomic
from factors.panel import FLAGS

NUMERIC = ["ret", "ret_usd", "me"]
RESTATED = ["detected_on", "date", "symbol", "field", "value", "letters"]
RET_TOL, ME_TOL = 1e-9, 1e-6  # a restatement moves a return by more than this, or ME by this fraction
UNKNOWN = FLAGS["T"] | FLAGS["U"] | FLAGS["S"]  # flags that make a value unknown, the evidence a restatement to unknown needs
NO_ME = UNKNOWN | FLAGS["C"]  # and an ME: its firm's ME counted under another class
LETTERS = np.array(["".join(k for k, bit in FLAGS.items() if v & bit) for v in range(max(FLAGS.values()) * 2)], dtype=object)


def store(root: Path, market: str) -> Path:
    return root / "data" / "store" / market


@dataclass
class View:
    """The ledger with its restatements applied, as date x symbol frames."""
    ret: pd.DataFrame
    ret_usd: pd.DataFrame
    me: pd.DataFrame
    flags: pd.Series  # (date, symbol) -> letters, nonempty only
    fetched_at: pd.Series  # date -> the night it was sealed

    @property
    def share_jumps(self) -> pd.DataFrame:
        j = self.flags[self.flags.str.contains("J")].index.to_frame(index=False)
        return j[["symbol", "date"]]


def _read(folder: Path) -> pd.DataFrame | None:
    files = sorted(folder.glob("[!.]*.parquet"))  # not an AppleDouble ._ file a macOS tar left
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True) if files else None


def _append(folder: Path, rows: pd.DataFrame, key: list[str], month_of: str) -> None:
    """Add the rows whose key is not stored yet to their month's file. Stored rows never change."""
    for month, new in rows.groupby(rows[month_of].dt.to_period("M")):
        path = folder / f"{month}.parquet"
        old = pd.read_parquet(path) if path.exists() else new.iloc[:0]
        new = new[~pd.MultiIndex.from_frame(new[key]).isin(pd.MultiIndex.from_frame(old[key]))]
        if len(new):
            write_atomic(path, pd.concat([old, new], ignore_index=True))


def _long(frames: dict[str, pd.DataFrame], days: pd.DatetimeIndex) -> pd.DataFrame:
    """Rows (date, symbol, ret, ret_usd, me, flags) for `days` where any field has a value."""
    cols = {k: f.reindex(days) for k, f in frames.items()}
    have = cols["ret"].notna() | cols["me"].notna() | cols["flags"].fillna(0).ne(0)
    idx = have.stack().loc[lambda s: s].index
    out = pd.DataFrame({k: cols[k].stack().reindex(idx).to_numpy() for k in NUMERIC}, index=idx)
    out["flags"] = LETTERS[cols["flags"].fillna(0).astype(int).stack().reindex(idx).to_numpy()]
    return out.rename_axis(["date", "symbol"]).reset_index()


def _view(rows: pd.DataFrame, rs: pd.DataFrame) -> View:
    fetched_at = rows.groupby("date")["fetched_at"].first()
    if len(rs):
        latest = rs.drop_duplicates(["date", "symbol", "field"], keep="last").set_index(["date", "symbol"])
        rows = rows.set_index(["date", "symbol"])
        rows = rows.reindex(rows.index.union(latest.index.unique()))
        for f, v in latest.groupby("field"):
            new = v["letters" if f == "flags" else "value"].reindex(rows.index)
            rows[f] = rows[f].where(~rows.index.isin(v.index), new)  # a value restated to unknown stays unknown
        rows = rows.reset_index()
    wide = {k: rows.pivot(index="date", columns="symbol", values=k).astype(float) for k in NUMERIC}
    flags = rows.set_index(["date", "symbol"])["flags"].fillna("")
    return View(**wide, flags=flags[flags != ""], fetched_at=fetched_at)


@dataclass
class Ledger:
    """A market's ledger rows and restatements, read once."""
    rows: pd.DataFrame
    rs: pd.DataFrame

    def detected(self, by: pd.Timestamp | pd.Series | None = None) -> pd.DataFrame:
        """The restatements detected by `by`: all when None, up to a night, or per date (a Series
        date -> night) up to that date's night."""
        if by is None:
            return self.rs
        if isinstance(by, pd.Series):
            night = by.reindex(pd.DatetimeIndex(self.rs["date"])).fillna(pd.Timestamp.max).to_numpy()
            return self.rs[pd.DatetimeIndex(self.rs["detected_on"]).to_numpy() <= night]
        return self.rs[self.rs["detected_on"] <= by]

    def view(self, by: pd.Timestamp | pd.Series | None = None) -> View:
        """The rows with the restatements detected by `by` applied (see detected)."""
        return _view(self.rows, self.detected(by))


def read(root: Path, market: str) -> Ledger | None:
    rows = _read(store(root, market) / "ledger")
    return None if rows is None else Ledger(rows, restatements(root, market))


def load(root: Path, market: str, by: pd.Timestamp | pd.Series | None = None) -> View | None:
    led = read(root, market)
    return None if led is None else led.view(by)


def patch(view: View, rs: pd.DataFrame) -> None:
    """Apply restatements to a view in place, the latest per cell: a view as of one night moved
    on to a later one without rebuilding it."""
    latest = rs.drop_duplicates(["date", "symbol", "field"], keep="last")
    for f, v in latest.groupby("field"):
        if f == "flags":
            idx = pd.MultiIndex.from_frame(v[["date", "symbol"]])
            flags = pd.concat([view.flags[~view.flags.index.isin(idx)], pd.Series(v["letters"].to_numpy(), index=idx)])
            view.flags = flags[flags != ""].sort_index()
            continue
        frame = getattr(view, f)
        frame = frame.reindex(columns=frame.columns.append(pd.Index(v["symbol"].unique()).difference(frame.columns)))
        values = frame.to_numpy(copy=True)
        values[frame.index.get_indexer(v["date"]), frame.columns.get_indexer(v["symbol"])] = v["value"].to_numpy(float)
        setattr(view, f, pd.DataFrame(values, index=frame.index, columns=frame.columns))


def restatements(root: Path, market: str) -> pd.DataFrame:
    path = store(root, market) / "restatements.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=RESTATED)


def _cells(mask: pd.DataFrame, values: pd.DataFrame, **fields) -> pd.DataFrame:
    """Rows (date, symbol, value, **fields) for the cells of `mask` that are True."""
    r, c = np.nonzero(mask.to_numpy())
    return pd.DataFrame({"date": mask.index[r], "symbol": mask.columns[c], "value": values.to_numpy()[r, c], **fields})


def letters(bits: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(LETTERS[bits.fillna(0).astype(int).to_numpy()], index=bits.index, columns=bits.columns)


def spanned(was: dict[str, pd.DataFrame], now: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Which of tonight's returns (`now`'s cells) span a bar the ledger priced (`was`) that
    tonight lacks for no stated reason, missing from the symbol or from tonight's whole calendar:
    such a return starts before that bar, so it holds a move the ledger already has. Also, for
    ret and ret_usd, the log of the sealed returns over those bars, to take back out. A return
    starts at tonight's last priced bar (`now["priced"]`, the panel's), which a bar with no
    return of its own (U, or the first tonight holds) still is."""
    r = now["ret"]
    idx = r.index.union(was["ret"].index)
    has = (now["priced"].reindex(index=idx, columns=r.columns).fillna(False).astype(bool) if "priced" in now
           else r.reindex(idx).notna())
    bits = now["flags"].reindex(index=idx, columns=r.columns).fillna(0).astype(int)
    w = {f: was[f].reindex(index=idx, columns=r.columns) for f in ("ret", "ret_usd")}
    gone = ~has & w["ret"].notna() & (bits & UNKNOWN).eq(0)
    since = lambda x: (x - x.where(has).ffill().shift(1).fillna(0)).reindex(r.index)  # over each return's interval
    spans = has.reindex(r.index) & since(gone.cumsum()).gt(0)
    return spans, {f: since(np.log1p(w[f].where(gone)).fillna(0.0).cumsum()) for f in w}


def changes(was: dict[str, pd.DataFrame], now: dict[str, pd.DataFrame], days: pd.DatetimeIndex) -> pd.DataFrame:
    """Restatement rows (date, symbol, field, value, letters) for `days`: the values `now`
    fetched that differ from `was`. Absence is not evidence: a symbol or a bar `now` lacks
    restates nothing, and a value turns unknown only where `now`'s flags say why (a bad print,
    an unexplained rise). Both map ret, ret_usd and me (floats) to date x symbol frames; `was`
    maps flags to letters, `now` to FLAGS bits."""
    bits = now["flags"].reindex(days).fillna(0).astype(int)
    present = bits.ne(0) | now["ret"].reindex(days).notna() | now["me"].reindex(days).notna()
    why = lambda mask, cols: (bits.reindex(columns=cols, fill_value=0) & mask).ne(0)
    # a return spanning a bar the ledger holds and tonight lacks says nothing new
    spans = spanned(was, now)[0].reindex(days)
    out = []
    for f in NUMERIC:
        b = now[f].reindex(days)
        a = was[f].reindex(index=days, columns=b.columns)
        tol = RET_TOL if f != "me" else ME_TOL * a.abs()
        moved = b.notna() & (a.isna() | ((a - b).abs() > tol))
        if f != "me":
            moved = (moved & ~spans.reindex(columns=b.columns, fill_value=False)) | (b.isna() & a.notna() & why(UNKNOWN, b.columns))
        else:
            moved |= b.isna() & a.notna() & why(NO_ME, b.columns)
        out.append(_cells(moved, b, field=f, letters=""))
    w = was["flags"].reindex(index=days, columns=bits.columns, fill_value="")
    n = letters(bits)
    out.append(_cells(present & (w != n), n, field="flags").rename(columns={"value": "letters"}).assign(value=np.nan))
    return pd.concat(out, ignore_index=True)


def seal(root: Path, market: str, frames: dict[str, pd.DataFrame], through: pd.Timestamp, night: pd.Timestamp,
         own: dict[str, pd.DataFrame] | None = None, later: pd.DataFrame | None = None) -> dict:
    """Append the days through `through` not sealed yet: the next ones, and a session Yahoo
    lacked on its night that has appeared since. For days already sealed, log as restatements
    what tonight fetched that differs from the ledger's view (see changes).
    `frames` maps ret, ret_usd, me (floats) and flags (FLAGS bits) to date x symbol frames, as
    computed tonight. Where a night after a new day's own one learned more about it, `own`
    holds what its own night computed, which is sealed. `later` holds the restatements each
    night since the store last ran made (RESTATED rows, detected_on that night), of new days
    and of days sealed before; tonight logs what differs beyond them."""
    view = load(root, market)
    sealed = view.fetched_at.index if view else pd.DatetimeIndex([])
    days = frames["ret"].index
    new_days = days[(days <= through) & ~days.isin(sealed)]
    later = None if later is None else later[later["date"].isin(new_days) | later["date"].isin(sealed)]
    src = own or frames
    if view is not None:
        if later is not None and len(old := later[later["date"].isin(sealed)]):
            patch(view, old)
        was = {f: getattr(view, f) for f in NUMERIC} | {"flags": view.flags.unstack(fill_value="") if len(view.flags) else pd.DataFrame()}
        # a new day's return that spans a sealed bar tonight lacks keeps only the move after it
        spans, carry = spanned(was, src)
        src = src | {f: src[f].where(~spans, np.expm1(np.log1p(src[f]) - c)) for f, c in carry.items()}
        if later is not None:  # and so does a later night's value for it
            later, at = later.copy(), pd.MultiIndex.from_frame(later[["date", "symbol"]])
            for f, c in carry.items():
                hit = later["field"].eq(f).to_numpy() & spans.stack().reindex(at, fill_value=False).to_numpy()
                later.loc[hit, "value"] = np.expm1(np.log1p(later.loc[hit, "value"].to_numpy(float)) - c.stack().reindex(at[hit]).to_numpy())
    new = _long(src, new_days)
    _append(store(root, market) / "ledger", new.assign(fetched_at=night), ["date"], "date")
    rs = [] if later is None else [later]
    if view is not None:
        rs.append(changes(was, frames, sealed[sealed.isin(days)]).assign(detected_on=night))
    rs = pd.concat(rs, ignore_index=True)[RESTATED] if rs else pd.DataFrame(columns=RESTATED)
    if len(rs):
        old = restatements(root, market)
        write_atomic(store(root, market) / "restatements.parquet", pd.concat([old, rs], ignore_index=True) if len(old) else rs)
    return {"days sealed": int(new["date"].nunique()), "restatements": len(rs)}


def formed(root: Path, market: str) -> pd.DataFrame:
    path = store(root, market) / "formations" / "index.csv"
    if not path.exists():
        return pd.DataFrame(columns=["formation", "sort", "rows", "vintage", "fetched_at"])
    return pd.read_csv(path, parse_dates=["formation", "fetched_at"], dtype={"vintage": str}, keep_default_na=False)


def freeze(root: Path, market: str, membership: pd.DataFrame, keys: list[tuple], vintage: dict, night: pd.Timestamp) -> None:
    """Store new formations: `keys` (formation, sort) were formed tonight, `membership` holds
    their rows (none for an empty one), `vintage` maps a key to the statements vintage it read."""
    if not keys:
        return
    folder = store(root, market) / "formations"
    _append(folder, membership.assign(fetched_at=night), ["formation", "sort", "symbol"], "formation")
    n = membership.groupby(["formation", "sort"]).size()
    index = pd.DataFrame([{"formation": f, "sort": s, "rows": int(n.get((f, s), 0)), "vintage": vintage.get((f, s), ""),
                           "fetched_at": night} for f, s in keys])
    old = formed(root, market)
    index = index[~pd.MultiIndex.from_frame(index[["formation", "sort"]]).isin(pd.MultiIndex.from_frame(old[["formation", "sort"]]))]
    write_atomic(folder / "index.csv", pd.concat([old, index], ignore_index=True).sort_values(["formation", "sort"])
                 .to_csv(index=False, date_format="%Y-%m-%d").encode())


def memberships(root: Path, market: str) -> pd.DataFrame | None:
    return _read(store(root, market) / "formations")
