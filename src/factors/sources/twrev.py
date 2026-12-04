"""Point-in-time monthly revenue for every TWSE (sii) and TPEx (otc) company.

Two official free sources, each read as a *vintage*: one raw response plus the
date the exchange generated it (出表日期, `as_of`).

- History: MOPS static summaries, one page per market, month and origin
  (`_0` domestic, `_1` foreign/KY). MOPS regenerates them daily, so they hold
  the latest restated values and no publish date.
- Current month: the TWSE and TPEx openapi, latest month only. Each fetch is
  kept under its fetch date, so running daily builds a log of real vintages.

Revenue is in TWD thousands (千元), as reported. fetched_at is the cache file's mtime, in UTC.
"""

import json
import re
import ssl
import time
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

from factors.cache import CACHE, write_copy

DIR = CACHE / "twrev"
START = pd.Timestamp("2023-01-01")
MOPS = "https://mopsov.twse.com.tw/nas/t21/{market}/t21sc03_{roc_year}_{month}_{origin}.html"
OPENAPI = {
    "sii": "https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
    "otc": "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
}
SUFFIX = {"sii": ".TW", "otc": ".TWO"}
BROWSER = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
SETTLE = pd.Timedelta(days=7)  # a month's MOPS page is fetched once, this long after its deadline

ROW = re.compile(r"<tr align=right><td align=center>(\w+)</td><td align=left>.*?</td>(.*?)</tr>", re.S)
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)


class _RsaKeyExchange(HTTPAdapter):
    """mopsov offers only TLS 1.2 with RSA key exchange, which Python's default ciphers leave out."""

    def init_poolmanager(self, *args, **kwargs):
        ctx = ssl.create_default_context()
        ctx.set_ciphers("DEFAULT:AES256-GCM-SHA384:AES128-GCM-SHA256")
        super().init_poolmanager(*args, ssl_context=ctx, **kwargs)


SESSION = requests.Session()
SESSION.mount("https://mopsov.twse.com.tw", _RsaKeyExchange())


def _get(url: str, path: Path, valid: bytes) -> Path:
    """Fetch once into the cache, about one request a second. `valid` must appear in a good response."""
    for attempt in range(3):
        if path.exists():
            return path
        try:
            r = SESSION.get(url, headers=BROWSER, timeout=60)
            r.raise_for_status()
            if valid not in r.content:
                raise ValueError(f"{url}: unexpected response {r.content[:200]!r}")
            write_copy(path, r.content)
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(10 * (attempt + 1))
        time.sleep(1)
    return path


def _roc_date(s: str) -> pd.Timestamp:
    y, m, d = re.fullmatch(r"(\d{2,3})/?(\d{2})/?(\d{2})", s.strip()).groups()
    return pd.Timestamp(int(y) + 1911, int(m), int(d))


def _num(s: str) -> float:
    s = re.sub(r"<[^>]+>|&nbsp;|,|\s", "", s)
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else float("nan")


def _vintage(rows: list[tuple], market: str, month: pd.Timestamp, as_of: pd.Timestamp, fetched_at: pd.Timestamp, source: str) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["local_code", "revenue", "revenue_prior_month", "revenue_prior_year_month"])
    return df.assign(market=market, revenue_month=month, as_of=as_of, fetched_at=fetched_at, source=source)


def parse_mops(html: bytes, market: str, fetched_at: pd.Timestamp) -> pd.DataFrame:
    text = html.decode("cp950", errors="replace")
    y, m = re.search(r"(\d{2,3})年(\d{1,2})月份", text).groups()
    as_of = _roc_date(re.search(r"出表日期：([\d/]+)", text).group(1))
    rows = []
    for code, rest in ROW.findall(text):
        cells = [_num(c) for c in CELL.findall(rest)]
        rows.append((code, cells[0], cells[1], cells[2]))  # 當月營收, 上月營收, 去年當月營收
    return _vintage(rows, market, pd.Timestamp(int(y) + 1911, int(m), 1), as_of, fetched_at, "mops")


def parse_openapi(records: list[dict], market: str, fetched_at: pd.Timestamp) -> pd.DataFrame:
    frames = []
    for (ym, made), group in pd.DataFrame(records).groupby(["資料年月", "出表日期"]):
        rows = [(r["公司代號"], _num(r["營業收入-當月營收"]), _num(r["營業收入-上月營收"]), _num(r["營業收入-去年當月營收"]))
                for r in group.to_dict("records")]
        month = pd.Timestamp(int(ym[:-2]) + 1911, int(ym[-2:]), 1)
        frames.append(_vintage(rows, market, month, _roc_date(made), fetched_at, "openapi"))
    return pd.concat(frames, ignore_index=True)


def publish(vintages: pd.DataFrame) -> pd.DataFrame:
    """Vintages to the point-in-time shape: one row per company, month and distinct value.

    A value is dated by the vintage that first shows it: its 出表日期, or the day (Taipei) the
    copy was fetched when that was later, since no night before the fetch had it (October 2026's
    table says 11-17; the first copy kept was fetched on 11-30). MOPS pages carry no
    publish date (MOPS regenerates them daily), so for the months before the first month an
    openapi vintage shows, the history fetched in bulk, a value first seen after its deadline
    (the 10th of the next month, the legal one) is dated by the deadline instead, imputed: a
    research convention. From that month on nothing is back-dated: a late filer, or a table the
    exchange put out after the deadline (October 2026's on 11-17), counts from when it was seen.
    A later different value, or the same one over a different prior-year figure, is a
    restatement dated by the vintage that shows it. Each vintage's
    prior-month figure counts as a value for the prior month, which catches restatements of
    last month.
    """
    live = vintages.loc[vintages["source"] == "openapi", "revenue_month"].min()
    live = pd.Timestamp.max if pd.isna(live) else live
    prior = vintages.assign(revenue=vintages["revenue_prior_month"], revenue_prior_year_month=float("nan"),
                            revenue_month=vintages["revenue_month"] - pd.DateOffset(months=1))
    df = pd.concat([vintages, prior], ignore_index=True).dropna(subset=["revenue"])
    fetched = pd.to_datetime(df["fetched_at"]).dt.tz_localize("UTC").dt.tz_convert("Asia/Taipei").dt.tz_localize(None).dt.normalize()
    df["seen"] = pd.concat([pd.to_datetime(df["as_of"]), fetched], axis=1).max(axis=1)
    df = df.sort_values(["market", "local_code", "revenue_month", "seen"], kind="stable")
    key = ["market", "local_code", "revenue_month"]
    first = ~df.duplicated(key)
    # a prior-month echo has no prior-year figure; take the latest earlier one, never a later table's
    df["revenue_prior_year_month"] = df.groupby(key)["revenue_prior_year_month"].ffill()
    # a new vintage changes the figure or its prior-year comparative (a recast base is one too)
    was = df.groupby(key)[["revenue", "revenue_prior_year_month"]].shift()
    same = lambda c: (was[c] == df[c]) | (was[c].isna() & df[c].isna())
    changed = ~(same("revenue") & same("revenue_prior_year_month"))
    df, first = df[changed], first[changed]
    deadline = df["revenue_month"] + pd.DateOffset(months=1, days=9)
    df["imputed"] = first & (df["seen"] > deadline) & (df["revenue_month"] < live)
    df["published_on"] = df["seen"].where(~df["imputed"], deadline).astype("datetime64[ns]")
    df["revenue_month"] = df["revenue_month"].astype("datetime64[ns]")
    df["revenue"] = df["revenue"].astype("int64")
    df["revenue_prior_year_month"] = df["revenue_prior_year_month"].astype("Int64")
    df["yahoo_symbol"] = df["local_code"] + df["market"].map(SUFFIX)
    return df[["local_code", "yahoo_symbol", "market", "revenue_month", "revenue", "revenue_prior_year_month",
               "published_on", "imputed", "fetched_at"]].reset_index(drop=True)


def _fetched_at(path: Path) -> pd.Timestamp:
    return pd.Timestamp(path.stat().st_mtime, unit="s").floor("s")


def _fetch_openapi() -> list[Path]:
    today = pd.Timestamp.now().strftime("%Y%m%d")
    return [_get(url, DIR / "openapi" / f"{market}_{today}.json", "公司代號".encode()) for market, url in OPENAPI.items()]


def _read_openapi(path: Path) -> pd.DataFrame:
    return parse_openapi(json.loads(path.read_bytes()), path.name.split("_")[0], _fetched_at(path))


def history(asof: pd.Timestamp | None = None) -> pd.DataFrame:
    """Every month from January 2023: MOPS pages plus every cached openapi snapshot. A live night
    fetches today's openapi tables and the MOPS pages due first; a replay (`asof`) reads only what
    is kept."""
    today = (asof if asof is not None else pd.Timestamp.now()).normalize()  # the months due by the night
    months = [m for m in pd.date_range(START, today, freq="MS") if m + pd.DateOffset(months=1, days=9) + SETTLE < today]
    if asof is None:
        _fetch_openapi()
    frames = [_read_openapi(p) for p in sorted((DIR / "openapi").glob("[!.]*.json"))]
    for month in months:
        for market in OPENAPI:
            for origin in (0, 1):
                path = DIR / "mops" / f"{market}_{month:%Y%m}_{origin}.html"
                url = MOPS.format(market=market, roc_year=month.year - 1911, month=month.month, origin=origin)
                if asof is None:
                    _get(url, path, "營業收入統計表".encode("cp950"))
                elif not path.exists():
                    continue
                frames.append(parse_mops(path.read_bytes(), market, _fetched_at(path)))
    return publish(pd.concat(frames, ignore_index=True))
