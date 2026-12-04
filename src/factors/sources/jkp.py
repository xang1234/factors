"""JKP Global Factor Data (jkpfactors.com): daily factor returns per country, capped value
weights, in USD. One file per country and factor, stored under its download date.

JKP data is CC BY-NC 4.0: downloaded for validation only, kept under data/vintages/ (gitignored),
never committed or re-hosted.

Each file's `ret` is already signed by the factor's `direction` column, so it is compared as is:
market_equity, at_gr1, ret_1_0 and betabab_1260d are -1 (small minus big, low minus high asset
growth, losers minus winners, low minus high beta). JKP's USA market_equity correlates 0.886 with
Ken French's SMB daily from 2010, and at_gr1 0.694 with CMA; with the sign flipped again they
would be negative.
"""

import pandas as pd
import requests

from factors.cache import VINTAGES, write_copy

URL = "https://data.jkpfactors.com/public/%5B{country}%5D_%5B{factor}%5D_%5Bdaily%5D_%5Bvw_cap%5D.parquet"


def daily(country: str, factor: str) -> pd.Series:
    """Decimal daily returns of JKP's `factor` in `country` (ISO alpha-3, lower case)."""
    path = VINTAGES / "jkp" / pd.Timestamp.now().strftime("%Y%m%d") / f"{country}_{factor}_daily_vw_cap.parquet"
    if not path.exists():
        r = requests.get(URL.format(country=country, factor=factor), timeout=120)
        r.raise_for_status()
        write_copy(path, r.content)
    d = pd.read_parquet(path, columns=["date", "ret"])
    return d.set_index(pd.to_datetime(d["date"]))["ret"].rename(factor)
