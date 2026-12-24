import asyncio
import io
import json

import pandas as pd
import pytest
from mcp.server.mcpserver.exceptions import ToolError
from test_api import kf_us
from test_betas import COLS, closes, factors, ken_french, published, yahoo  # noqa: F401 (fixtures)

from factors.mcp import server

ALL = ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "UMD", "STR", "HML_DEVIL", "BAB", "RF"]


def call(tool: str, **arguments):
    """A tool's answer as an agent reads it: CSV or Markdown text, or the structured result."""
    res = asyncio.run(server.call_tool(tool, arguments))
    return res.structured_content["result"] if res.structured_content else json.loads(res.content[0].text) if tool == "portfolio_betas" else res.content[0].text


def csv(text: str) -> pd.DataFrame:
    return pd.read_csv(io.StringIO(text), comment="#", index_col="date")


def test_the_server_lists_five_tools():
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert names == {"factor_returns", "factor_betas", "factor_attribution", "portfolio_betas", "factor_quality"}


def test_factor_returns_daily_monthly_and_extended(published, ken_french):
    f, _ = factors(300)
    published(f.reindex(columns=ALL).fillna(0.1))
    daily = call("factor_returns", market="US", start="2025-08-01", end="2025-08-29")
    assert daily.startswith("# US vw USD daily") and csv(daily).index[0] == "2025-08-01" and len(csv(daily)) == 21
    monthly = csv(call("factor_returns", market="US", frequency="monthly"))
    assert monthly.index[0] == "2025-07" and monthly.loc["2025-07", "SMB"] == pytest.approx(((1 + f.loc["2025-07", "SMB"] / 100).prod() - 1) * 100, abs=1e-4)
    kf_us(ken_french, pd.bdate_range("2023-01-02", "2025-06-30"))
    extended = call("factor_returns", market="US", extend=True)
    assert "returned the latest 500" in extended and len(csv(extended)) == 500  # 30 months of KF and 300 days of ours
    recent = call("factor_returns", market="US", extend=True, start="2025-06-02")
    rows = csv(recent)
    assert "source kf is Ken French's" in recent and rows.index[0] == "2025-06-02" and set(rows["source"]) == {"kf", "factors"}
    with pytest.raises(ToolError, match="ask currency USD"):
        call("factor_returns", market="US", currency="JPY", extend=True)
    with pytest.raises(ToolError, match="US or JP"):
        call("factor_returns", market="HK", extend=True)


def test_factor_betas_on_your_own_returns(published):
    f, rng = factors(300)
    published(f, "JP")
    y = f["RF"] + 0.7 * f["Mkt-RF"] + rng.normal(0, 0.1, len(f))
    returns = {"FUND": {f"{d:%Y-%m-%d}": float(v) for d, v in y.items()}}
    (r,) = call("factor_betas", market="JP", returns=returns, factors=COLS, start="2025-09-01")
    assert r["first"] == "2025-09-01" and abs(r["betas"]["Mkt-RF"]["beta"] - 0.7) < 0.02 and "adj_r2" in r
    assert any("lag=True" in n for n in r["notes"])  # JP factors in USD, no lag
    with pytest.raises(ToolError, match="unknown factors"):
        call("factor_betas", market="JP", returns=returns, factors=["NOPE"])


def test_factor_attribution(published):
    f, rng = factors(300)
    published(f)
    y = f["RF"] + f[COLS] @ [1.0, 0.2, 0.1] + rng.normal(0, 0.3, len(f))
    (r,) = call("factor_attribution", market="US", returns={"FUND": {f"{d:%Y-%m-%d}": float(v) for d, v in y.items()}}, factors=COLS)
    assert list(r["contributions_pct"]) == ["rf", *COLS, "alpha_and_residual"]
    assert abs(sum(r["contributions_pct"].values()) - r["total_return_pct"]) < 1e-9 and r["method"].startswith("Carino")


def test_portfolio_betas(yahoo, published):
    f, _ = factors(300)
    published(f)
    yahoo(closes({"AAA": f["RF"] + f["Mkt-RF"], "BBB": f["RF"] + 0.5 * f["SMB"]}), {"AAA": "USD", "BBB": "USD"})
    r = call("portfolio_betas", market="US", weights={"AAA": 0.5, "BBB": 0.5}, factors=COLS)
    assert r["asset"] == "portfolio" and r["weights"] == {"AAA": 0.5, "BBB": 0.5} and r["rebalance"] == "daily"
    assert r["betas"]["Mkt-RF"]["beta"] == pytest.approx(0.5, abs=1e-3) and r["betas"]["SMB"]["beta"] == pytest.approx(0.25, abs=1e-3)
    with pytest.raises(ToolError, match="weights"):
        call("portfolio_betas", market="US", weights={}, factors=COLS)


def test_factor_quality(published, tmp_path):
    (tmp_path / "out" / "SG").mkdir(parents=True)
    (tmp_path / "out" / "SG" / "validation.md").write_text("| factor | corr |\n|---|---|\n| HML | 0.4 |\n")
    assert "| HML | 0.4 |" in call("factor_quality", market="SG")
