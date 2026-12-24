import io
import json

import pandas as pd
import pytest
from test_api import kf_us
from test_betas import COLS, closes, factors, ken_french, published, yahoo  # noqa: F401 (fixtures)

from factors.cli import main


def run(capsys, *argv):
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def us(yahoo, published):
    """US factors and two tickers whose betas are known: SPY 1.0 on Mkt-RF, SML 0.6 on SMB."""
    f, rng = factors(300)
    published(f)
    spy, sml = f["RF"] + f["Mkt-RF"] + rng.normal(0, 0.1, len(f)), f["RF"] + 0.6 * f["SMB"] + rng.normal(0, 0.1, len(f))
    yahoo(closes({"SPY": spy, "SML": sml}), {"SPY": "USD", "SML": "USD"})
    return f, spy


def test_help_is_crisp(capsys):
    for argv in (["--help"], ["betas", "--help"], ["attribution", "--help"], ["returns", "--help"]):
        with pytest.raises(SystemExit) as done:
            main(argv)
        assert done.value.code == 0
    out = capsys.readouterr().out
    assert "factors betas JP EWJ DXJ --lag" in out and "--csv PATH" in out and "--extend" in out and "Mkt-RF,SMB,HML,RMW,CMA,UMD" in out


def test_betas_table_json_and_markdown(capsys, us):
    code, out, _ = run(capsys, "betas", "us", "spy", "SML", "--factors", ",".join(COLS))
    head, spy, sml = out.splitlines()[:3]
    assert code == 0 and head.split()[:3] == ["asset", "n", "R2"] and spy.startswith("SPY") and sml.startswith("SML")
    assert "short sample (<3 years)" in out and "(SPY, SML)" in out  # a note both share, said once
    code, out, _ = run(capsys, "betas", "US", "SPY", "--factors", ",".join(COLS), "--json", "--start", "2025-09-01")
    (r,) = json.loads(out)
    assert r["first"] == "2025-09-01" and abs(r["betas"]["Mkt-RF"]["beta"] - 1) < 0.02
    code, out, _ = run(capsys, "betas", "US", "SPY", "--factors", ",".join(COLS), "--md")
    lines = out.splitlines()
    assert lines[0].startswith("| asset | n | R2 | adj R2") and lines[1].startswith("| --- | ---: |") and lines[2].startswith("| SPY |")
    assert any(line.startswith("- short sample") for line in lines)


def test_betas_from_a_csv(capsys, us, tmp_path):
    f, spy = us
    one = tmp_path / "fund.csv"
    pd.DataFrame({"date": spy.index.strftime("%Y-%m-%d"), "return": spy.to_numpy()}).to_csv(one, index=False)
    code, out, _ = run(capsys, "betas", "US", "--csv", str(one), "--factors", ",".join(COLS), "--json")
    (r,) = json.loads(out)
    assert code == 0 and r["asset"] == "fund" and abs(r["betas"]["Mkt-RF"]["beta"] - 1) < 0.02  # date,return is named after the file
    two = tmp_path / "book.csv"
    pd.DataFrame({"A": spy, "B": f["RF"] + 0.5 * f["HML"]}).rename_axis("date").to_csv(two)
    code, out, _ = run(capsys, "betas", "US", "SPY", "--csv", str(two), "--factors", ",".join(COLS), "--json")
    assert [r["asset"] for r in json.loads(out)] == ["SPY", "A", "B"]


def test_attribution_table(capsys, us):
    code, out, _ = run(capsys, "attribution", "US", "SPY", "--factors", ",".join(COLS))
    head, spy = out.splitlines()[:2]
    assert code == 0 and head.split() == ["asset", "n", "first", "last", "total", "%", "rf", *COLS, "alpha_and_residual"]
    cells = spy.split()
    assert float(cells[4]) == pytest.approx(sum(map(float, cells[5:])), abs=0.03)  # the parts sum to the total, to their rounding
    code, out, _ = run(capsys, "attribution", "US", "SPY", "--factors", ",".join(COLS), "--json")
    assert set(json.loads(out)[0]) >= {"total_return_pct", "contributions_pct", "method"}


def test_errors_and_exit_codes(capsys, us):
    code, out, _ = run(capsys, "betas", "US", "SPY", "NOPE", "--factors", ",".join(COLS))
    assert code == 1 and "NOPE: no returns from Yahoo" in out and "SPY" in out
    code, _, err = run(capsys, "betas", "US")
    assert code == 2 and "give tickers, --csv PATH, or both" in err
    code, _, err = run(capsys, "betas", "US", "SPY", "--factors", "NOPE")
    assert code == 2 and err.startswith("factors: unknown factors")
    with pytest.raises(SystemExit):
        main(["betas", "XX", "SPY"])  # argparse names the markets
    assert "invalid choice" in capsys.readouterr().err


def test_returns_csv(capsys, published, ken_french):
    f, _ = factors(300)
    published(f.assign(BAB=0.2))
    code, out, _ = run(capsys, "returns", "US", "--tail", "2")
    rows = pd.read_csv(io.StringIO(out), index_col="date")
    assert code == 0 and list(rows.index) == [f"{d:%Y-%m-%d}" for d in f.index[-2:]]
    code, out, _ = run(capsys, "returns", "US", "--monthly", "--head", "1")
    assert out.splitlines()[1].startswith("2025-07,")
    kf_us(ken_french, pd.bdate_range("2025-06-02", "2025-06-30"))
    code, out, _ = run(capsys, "returns", "US", "--extend", "--end", "2025-07-02")
    rows = pd.read_csv(io.StringIO(out), index_col="date")
    assert rows.index[0] == "2025-06-02" and rows.index[-1] == "2025-07-02" and list(rows["source"].unique()) == ["kf", "factors"]
    code, _, err = run(capsys, "returns", "US", "--extend", "--currency", "JPY")
    assert code == 2 and "--extend" in err
