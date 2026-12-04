"""AQR daily factor datasets: one xlsx per family, one sheet per factor, one column per country.
A download keeps the factor sheets read here, every country, as parquet: the xlsx is about 55 MB
and AQR revises it monthly, so its copies would outgrow a store snapshot."""

import io

import pandas as pd
import requests

from factors.cache import VINTAGES, write_copy

URL = "https://www.aqr.com/-/media/AQR/Documents/Insights/Data-Sets/{name}.xlsx"
BAB_FILE = "Betting-Against-Beta-Equity-Factors-Daily"
DATASETS = {
    "HML_DEVIL": ("The-Devil-in-HMLs-Details-Factors-Daily", "HML Devil"),
    "BAB": (BAB_FILE, "BAB Factors"),
    # the BAB file also carries AQR's own market, size, value and momentum per country
    "MKT": (BAB_FILE, "MKT"),
    "SMB": (BAB_FILE, "SMB"),
    "HML_FF": (BAB_FILE, "HML FF"),
    "UMD": (BAB_FILE, "UMD"),
}


def kept(xlsx: bytes, name: str) -> bytes:
    """The sheets of one AQR file that DATASETS reads, as one parquet: DATE and a "<sheet>|<country>" column each."""
    sheets = [s for n, s in DATASETS.values() if n == name]
    frames = [pd.read_excel(io.BytesIO(xlsx), sheet_name=s, header=18, engine="calamine").dropna(subset=["DATE"]).set_index("DATE")
              .rename(columns=lambda c, s=s: f"{s}|{c}") for s in sheets]
    out = io.BytesIO()
    pd.concat(frames, axis=1).copy().reset_index().astype({"DATE": str}).to_parquet(out, index=False)
    return out.getvalue()


def daily(factor: str, country: str = "USA") -> pd.Series:
    name, sheet = DATASETS[factor]
    path = VINTAGES / "aqr" / pd.Timestamp.now().strftime("%Y%m%d") / f"{name}.parquet"
    if not path.exists():
        r = requests.get(URL.format(name=name), headers={"User-Agent": "Mozilla/5.0"}, timeout=300)
        r.raise_for_status()
        write_copy(path, kept(r.content, name))
    df = pd.read_parquet(path, columns=["DATE", f"{sheet}|{country}"]).dropna()
    return pd.Series(df.iloc[:, 1].to_numpy(), index=pd.to_datetime(df["DATE"], format="%m/%d/%Y"), name=factor).sort_index()
