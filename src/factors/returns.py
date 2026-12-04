"""Daily portfolio and factor returns from a Membership frame.

Within a holding period each portfolio is buy-and-hold from its formation weights, which is
the same as weighting each day by the previous close's ME. A stock drops out on the first
day it has no return after its last price.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

WEIGHTS = {"vw": "me", "vwc": "me_cap"}


def hold(ret: pd.DataFrame, weights: pd.Series, groups: pd.Series) -> pd.DataFrame:
    """Daily returns (dates x group) of buy-and-hold portfolios over the dates in `ret`."""
    r = ret.reindex(columns=weights.index)
    alive = r.notna().to_numpy()
    rf = r.fillna(0).to_numpy()
    growth = np.vstack([np.ones(len(weights)), np.cumprod(1 + rf, axis=0)[:-1]])
    w = growth * weights.to_numpy()
    onehot = pd.get_dummies(groups).astype(float)
    num = (w * rf * alive) @ onehot.to_numpy()
    den = (w * alive) @ onehot.to_numpy()
    return pd.DataFrame(num / den, index=ret.index, columns=onehot.columns)


def capped(membership: pd.DataFrame, cap: pd.Series) -> pd.DataFrame:
    """Membership with `me_cap`, vwc's weight: each stock's ME capped at its formation day's cap
    (`cap`, per day, in the market's currency). BAB's rank weights are the same in vw and vwc."""
    at = cap.reindex(pd.DatetimeIndex(membership["formation"])).to_numpy()
    return membership.assign(me_cap=membership["me"].where(membership["sort"].eq("BAB"), np.fmin(membership["me"], at)))


def portfolios(ret: pd.DataFrame, membership: pd.DataFrame, weighting: str, formed: pd.DataFrame | None = None,
               restated: pd.DataFrame | None = None, own: pd.Series | None = None, since: pd.Timestamp | None = None) -> pd.DataFrame:
    """Daily returns with columns (sort, size, bucket), each formation held to the next. `formed`
    (formation, sort) lists every frozen formation, empty ones too: an empty one holds nothing.
    With `restated` (date, symbol, value, detected_on: later values of `ret`'s cells) and `own`
    (date -> the night its row is computed), each row is the one its night computed: its
    holdings grow by the returns known that night, `ret` with the restatements detected by then.
    With `since`, only the rows from that day on are computed."""
    col = WEIGHTS[weighting]
    formed = membership[["formation", "sort"]] if formed is None else formed
    rows = dict(list(membership.groupby(["sort", "formation"])))
    out = []
    for sort, f_of in formed.groupby("sort")["formation"]:
        dates = sorted(set(f_of))
        for f, nxt in zip(dates, dates[1:] + [ret.index[-1] + pd.Timedelta(days=1)]):
            if (sort, f) not in rows or (since is not None and nxt < since):
                continue
            period = ret.loc[(ret.index > f) & (ret.index <= nxt)]
            g = rows[sort, f].set_index("symbol")
            held = lambda r: hold(r, g[col], g["size"] + "/" + g["bucket"])
            cells = None if restated is None else restated[restated["symbol"].isin(g.index.intersection(ret.columns)) & restated["date"].isin(period.index)]
            if cells is None or cells.empty:
                p = held(period)
            else:
                # the rows whose nights know the same restatements share one holding path
                nights = own.reindex(period.index).to_numpy()
                seen = np.sort(cells["detected_on"].unique())
                segment = np.searchsorted(seen, nights, side="right")
                parts = []
                for k in np.unique(segment):
                    known = cells[cells["detected_on"] <= seen[k - 1]] if k else cells.iloc[:0]
                    r = period.copy()
                    if len(known):
                        known = known.drop_duplicates(["date", "symbol"], keep="last")
                        values = r.to_numpy(copy=True)
                        values[r.index.get_indexer(known["date"]), r.columns.get_indexer(known["symbol"])] = known["value"].to_numpy(float)
                        r = pd.DataFrame(values, index=r.index, columns=r.columns)
                    parts.append(held(r)[segment == k])
                p = pd.concat(parts).sort_index()
            p.columns = pd.MultiIndex.from_tuples([(sort, *c.split("/")) for c in p.columns])
            out.append(p)
    if not out:  # every formation asked froze empty: nothing held
        return pd.DataFrame(index=ret.index, columns=pd.MultiIndex.from_arrays([[], [], []]), dtype=float)
    return pd.concat(out).groupby(level=0).first().sort_index(axis=1).reindex(ret.index)


@dataclass(frozen=True)
class Factor:
    long: tuple[tuple[str, str, str], ...]  # (sort, size, bucket) portfolios, equally averaged
    short: tuple[tuple[str, str, str], ...]

    def __call__(self, p: pd.DataFrame) -> pd.Series:
        """Missing on a day any leg is empty, or never formed: averaging the legs left would
        reweight the factor."""
        leg = lambda keys: p.reindex(columns=list(keys)).mean(axis=1, skipna=False)
        return leg(self.long) - leg(self.short)


def hilo(sort: str, long: str, short: str) -> Factor:
    return Factor(((sort, "S", long), (sort, "B", long)), ((sort, "S", short), (sort, "B", short)))


FACTORS = {
    "SMB": Factor(
        tuple((s, "S", b) for s in ("BM", "OP", "INV") for b in "LMH"),
        tuple((s, "B", b) for s in ("BM", "OP", "INV") for b in "LMH"),
    ),
    "HML": hilo("BM", "H", "L"),
    "RMW": hilo("OP", "H", "L"),
    "CMA": hilo("INV", "L", "H"),
    "UMD": hilo("PRIOR", "H", "L"),
    "STR": hilo("STREV", "L", "H"),
    "HML_DEVIL": hilo("DEVIL", "H", "L"),
    "TW_REVMOM": hilo("REVMOM", "H", "L"),
}


def to_usd(local: pd.DataFrame, usd: pd.Series, priced: pd.DataFrame) -> pd.DataFrame:
    """USD returns from local ones, each converted at the FX move over its own interval: since
    the stock's last priced day, which after a day without a trade is more than one day."""
    lu = np.log(usd.reindex(local.index)).to_numpy()[:, None]
    at = pd.DataFrame(np.repeat(lu, local.shape[1], axis=1), index=local.index, columns=local.columns)
    since = at.where(priced.reindex(index=local.index, columns=local.columns, fill_value=False)).ffill().shift(1)
    return (1 + local) * np.exp(at - since) - 1


def market(ret: pd.DataFrame, me: pd.DataFrame, cap: pd.Series | None = None, listed: pd.DataFrame | None = None) -> pd.Series:
    """Weighted by the previous close's ME, optionally capped per day. Like Ken French's market,
    a stock counts from the first month that begins with its ME on record, and, given `listed`
    (date x symbol), only while the listing as it stood that day has it."""
    listed = True if listed is None else listed.reindex(index=me.index, columns=me.columns, fill_value=False).astype(bool)
    month = me.index.to_period("M")
    began = (me.notna() & listed).groupby(month).last().shift(1, fill_value=False).reindex(month).set_axis(me.index)
    w = me.shift(1).where(began & listed)
    if cap is not None:
        w = w.clip(upper=cap.shift(1), axis=0)
    ok = ret.notna() & w.notna()
    return (ret.where(ok) * w.where(ok)).sum(axis=1) / w.where(ok).sum(axis=1)


def bab(p: pd.DataFrame, membership: pd.DataFrame, rf: pd.Series) -> pd.Series:
    """(r_L - rf) / beta_L - (r_H - rf) / beta_H, betas fixed at each month's formation."""
    m = membership[membership["sort"] == "BAB"]
    leg_beta = (m["me"] * m["signal"]).groupby([m["formation"], m["bucket"]]).sum().unstack()
    # each day uses the latest formation strictly before it
    formed = pd.Series(leg_beta.index, index=leg_beta.index).asof(p.index - pd.Timedelta(days=1))
    beta = leg_beta.reindex(index=formed.to_numpy(), columns=["L", "H"]).set_axis(p.index)
    low, high = (p.reindex(columns=[("BAB", "", leg)]).iloc[:, 0] for leg in "LH")
    return (low - rf) / beta["L"] - (high - rf) / beta["H"]
