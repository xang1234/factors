"""Each exchange parser on a few hand-made lines: what stays, what goes, and the Yahoo symbol."""

import io
import json

import pandas as pd

from factors.sources import hkex, krx, sgx, twse


def test_hkex_keeps_hkd_ordinary_shares_on_main_board_and_gem():
    rows = pd.DataFrame(
        [
            ["00700", "TENCENT", "Equity", "Equity Securities (Main Board)", "HKD", "KYG875721634"],
            ["80700", "TENCENT-R", "Equity", "Equity Securities (Main Board)", "RMB", "KYG875721634"],
            ["08629", "SYNTRUST GK", "Equity", "Equity Securities (GEM)", "HKD", "KYG1"],
            ["09618", "JD-SW", "Equity", "Equity Securities (Main Board)", "HKD", "KYG2"],
            ["00945", "MANULIFE-S", "Equity", "Equity Securities (Main Board)", "HKD", "CA1"],
            ["01810", "XIAOMI-W", "Equity", "Equity Securities (Main Board)", "HKD", "KYG3"],
            ["00080", "CAI CORP", "Equity", "Investment Companies", "HKD", "KYG4"],
            ["00823", "LINK REIT", "Real Estate Investment Trusts", "", "HKD", "HK1"],
        ],
        columns=["Stock Code", "Name of Securities", "Category", "Sub-Category", "Trading Currency", "ISIN"],
    )
    buf = io.BytesIO()
    rows.to_excel(buf, startrow=2, index=False)
    got = hkex.parse(buf.getvalue())
    assert got["symbol"].tolist() == ["0700.HK", "8629.HK", "1810.HK"]
    assert got["board"].tolist() == ["Main Board", "GEM", "Main Board"]


def test_sgx_keeps_stocks_and_the_sgd_counter():
    def line(nc, n, type_="stocks", m="MAINBOARD", cur="SGD"):
        return {"nc": nc, "n": n, "type": type_, "m": m, "cur": cur, "i": ""}

    raw = json.dumps({"data": {"prices": [
        line("D05", "DBS"),
        line("AWX", "AEM SGD"),
        line("XWA", "AEM USD", cur="USD"),
        line("J36", "JMH USD", cur="USD"),
        line("N33", "Nomura Yen1k", cur="JPY"),
        line("NIO", "NIO Inc. USD OV", cur="USD"),
        line("HKB", "AMTD IDEA OV"),
        line("1A1", "Wong Fong Ind", m="CATALIST"),
        line("T15", "TCIL HK$", m="GLOBAL_QUOTE", cur="HKD"),
        line("C38U", "CapLand IntCom T", type_="reits"),
        line("NS8U", "HPH Trust USD", type_="businesstrusts", cur="USD"),
        line("ES3", "STI ETF", type_="etfs"),
    ]}}).encode()
    got = sgx.parse(raw)
    assert got["symbol"].tolist() == ["1A1.SI", "AWX.SI", "D05.SI", "J36.SI"]
    assert got.set_index("symbol").loc["J36.SI", "currency"] == "USD"


def test_krx_drops_konex_spacs_reits_and_funds():
    rows = [
        ("삼성전자", "유가", "005930", "통신 및 방송 장비 제조업", "12월"),
        ("유캐스트", "코스닥", "0175C0", "통신 및 방송 장비 제조업", "12월"),
        ("메리츠금융지주", "유가", "138040", "기타 금융업", "12월"),
        ("에이치스틸", "코넥스", "0061P0", "기타 금속 가공제품 제조업", "12월"),
        ("KB제34호스팩", "코스닥", "0209J0", "금융 지원 서비스업", "12월"),
        ("에스케이증권제14호기업인수목적", "코스닥", "0205H0", "금융 지원 서비스업", "12월"),
        ("한화리츠", "유가", "451800", "부동산 임대 및 공급업", "12월"),
        ("맥쿼리인프라", "유가", "088980", "신탁업 및 집합투자업", "12월"),
    ]
    body = "".join(
        f"<tr><td>{n}</td><td>{m}</td><td>{c}</td><td>{i}</td><td></td><td>2020-01-02</td><td>{f}</td>"
        "<td></td><td></td><td>서울특별시</td></tr>"
        for n, m, c, i, f in rows
    )
    html = (
        "<table><tr><th>회사명</th><th>시장구분</th><th>종목코드</th><th>업종</th><th>주요제품</th><th>상장일</th>"
        f"<th>결산월</th><th>대표자명</th><th>홈페이지</th><th>지역</th></tr>{body}</table>"
    )
    got = krx.parse(html.encode("cp949"))
    assert got["symbol"].tolist() == ["005930.KS", "0175C0.KQ", "138040.KS"]
    assert got["fye_month"].tolist() == [12, 12, 12]


def test_twse_joins_both_boards_and_drops_tdrs():
    twse_rows = [
        {"公司代號": "2330", "公司簡稱": "台積電", "產業別": "24", "已發行普通股數或TDR原股發行股數": "25932364970",
         "外國企業註冊地國": "－ ", "上市日期": "19940905"},
        {"公司代號": "9103", "公司簡稱": "美德醫療-DR", "產業別": "91", "已發行普通股數或TDR原股發行股數": "1",
         "外國企業註冊地國": "KY 開曼群島", "上市日期": "20090101"},
    ]
    tpex_rows = [
        {"SecuritiesCompanyCode": "6488", "CompanyAbbreviation": "環球晶", "SecuritiesIndustryCode": "24",
         "IssueShares": "528,113,725", "Registration": "－ ", "DateOfListing": "20150925"},
    ]
    got = twse.parse(json.dumps(twse_rows).encode(), json.dumps(tpex_rows).encode())
    assert got["symbol"].tolist() == ["2330.TW", "6488.TWO"]
    assert got["shares"].tolist() == [25932364970, 528113725]
    assert got["domicile"].tolist() == ["", ""]


def test_exchange_on_a_date_comes_from_the_latest_snapshot_on_or_before_it():
    from factors.sources.universe import exchange_at
    listings = pd.DataFrame({
        "symbol": ["GONE", "MOVER", "MOVER", "MOVER", "LATER"],
        "exchange": ["NASDAQ", "NASDAQ", "NASDAQ", "NYSE", "NYSE"],
        "asof": pd.to_datetime(["2024-06-24", "2024-06-24", "2025-03-27", "2025-10-07", "2025-10-07"]),
        "source": ["nasdaqlisted", "nasdaqlisted", "nasdaqlisted", "otherlisted", "otherlisted"],
    })
    june = exchange_at(listings, pd.Timestamp("2025-06-30"))
    # GONE left NASDAQ's list by March; October's move to NYSE and LATER's listing are not known yet
    assert june.to_dict() == {"MOVER": "NASDAQ"}
    assert exchange_at(listings, pd.Timestamp("2025-10-07")).to_dict() == {"LATER": "NYSE", "MOVER": "NYSE"}


def test_a_listing_is_kept_under_the_day_it_was_downloaded(monkeypatch, tmp_path):
    from factors.sources import listings

    class Answer:
        def __init__(self, body): self.content = body
        def raise_for_status(self): pass

    monkeypatch.setattr(listings, "CACHE", tmp_path)
    for day, body in [("2026-11-30", b"old"), ("2026-12-01", b"new")]:
        monkeypatch.setattr(listings.requests, "get", lambda url, headers, timeout, body=body: Answer(body))
        monkeypatch.setattr(listings, "_today", lambda day=day: pd.Timestamp(day))
        listings.download("https://example.com/list.txt", "list.txt")
    got = [(f"{d:%Y-%m-%d}", p.read_bytes()) for d, p in listings.history("list.txt")]
    assert got == [("2026-11-30", b"old"), ("2026-12-01", b"new")]


def test_a_refused_listing_stands_on_a_recent_copy_and_writes_none_for_today(monkeypatch, tmp_path):
    import pytest
    import requests
    from factors.sources import listings

    def refuse(url, headers, timeout):
        raise requests.HTTPError("403 Client Error: Forbidden")

    monkeypatch.setattr(listings, "CACHE", tmp_path)
    monkeypatch.setattr(listings.time, "sleep", lambda s: None)
    monkeypatch.setattr(listings.requests, "get", refuse)
    (tmp_path / "listings" / "20261125").mkdir(parents=True)
    (tmp_path / "listings" / "20261125" / "kind.html").write_bytes(b"old")
    monkeypatch.setattr(listings, "_today", lambda: pd.Timestamp("2026-12-04"))
    with pytest.warns(UserWarning, match="standing on the 2026-11-25 copy"):
        assert listings.download("https://example.com/k", "kind.html") == b"old"
    assert [f"{d:%Y%m%d}" for d, _ in listings.history("kind.html")] == ["20261125"]
    monkeypatch.setattr(listings, "_today", lambda: pd.Timestamp("2026-12-06"))  # 11 days on: too stale
    with pytest.raises(requests.HTTPError):
        listings.download("https://example.com/k", "kind.html")


def test_us_universe_drops_foreign_issuers_spacs_and_trusts_the_screener_misses():
    from factors.sources import universe
    rows = pd.DataFrame([
        # symbol, name, screener country, market cap and industry; NaN country: not in today's screener
        ("AAPL", "Apple Inc. - Common Stock", "United States", 3e12, "Computer Manufacturing", True),
        ("BAM", "Brookfield Asset Management Inc Class A Limited Voting Shares", "", 8e10, "", False),
        ("FTI", "TechnipFMC plc Ordinary Share", "", 2e10, "", False),
        ("GOOS", "Canada Goose Holdings Inc. Subordinate Voting Shares", "", 7e8, "", False),
        ("MH", "McGraw Hill, Inc. Common Stock", "", 2e9, "", True),  # US, the screener just has no country
        ("GONE", "Acquired Co. - Common Stock", None, None, None, True),  # delisted since, country unknown
        ("GONEPLC", "Old Foreign plc - Ordinary Shares", None, None, None, False),
        ("SKX", "Skechers U.S.A., Inc. Common Stock", None, None, None, True),  # U.S.A. is not S.A.
        ("ACHV", "Achieve Life Sciences, Inc.  - Common Shares", None, None, None, True),  # "Common Shares" alone decides nothing
        # a SPAC the screener has not classified yet has a market cap of 0 and no industry
        ("CEPV", "Cantor Equity Partners V, Inc. - Class A Ordinary Shares", "United States", 0.0, "", False),
        ("CEPF", "Cantor Equity Partners IV, Inc. - Class A Ordinary Shares", "United States", 0.0, "Blank Checks", False),
        # a company with an industry and a missing market cap is not a SPAC
        ("VESI", "Vesicor Therapeutics Holdings Inc. Class A Common Stock", "United States", 0.0, "Biotechnology", True),
    ], columns=["symbol", "name", "country", "marketCap", "industry", "common"])
    assert universe._common(rows).tolist() == rows["common"].tolist()


def test_a_trust_named_with_a_dash_is_not_common_stock():
    from factors.sources.universe import NOT_COMMON
    assert NOT_COMMON.search("Office Properties Income Trust - Common Shares of Beneficial Interest")
    assert not NOT_COMMON.search("Northern Trust Corporation - Common Stock")


def test_japan_me_check_reads_jpx_market_cap_per_segment(monkeypatch, tmp_path):
    from factors.sources import jpx, listings
    day = pd.Timestamp("2026-06-30")
    path = tmp_path / "jika.xlsx"
    # JPX's layout: three title rows, then date and each segment's market cap in million yen
    pd.DataFrame([["title", "", "", ""], [""] * 4, [""] * 4, [day, 2.0e6, 1.0e6, 0.5e6]]).to_excel(path, header=False, index=False)
    monkeypatch.setattr(listings, "download", lambda url, name, headers=None: b"")
    monkeypatch.setattr(listings, "history", lambda name: [(day, path)])
    me = pd.DataFrame({"1301.T": [1.5e12], "1332.T": [0.9e12], "2160.T": [0.4e12]}, index=[day])
    rows = pd.DataFrame({"symbol": ["1301.T", "1332.T", "2160.T"], "exchange": ["Prime", "Standard", "Growth"], "asof": day, "source": "data_j"})
    assert "1.5 / 2.0 (0.750)" in jpx.me_check(me, rows, [day])


def test_a_dated_listing_counts_a_stock_from_its_listing_date_until_a_copy_drops_it():
    from factors.sources.listings import listed_at
    rows = pd.DataFrame({
        "symbol": ["OLD", "NEW", "GONE", "BACK", "OLD", "NEW", "OLD", "NEW", "BACK"],
        "exchange": ["KOSPI", "KOSDAQ", "KOSDAQ", "KOSPI", "KOSPI", "KOSDAQ", "KOSPI", "KOSDAQ", "KOSPI"],
        "listed": pd.to_datetime(["2001-01-02", "2025-11-03", "2010-05-04", "2003-03-03", "2001-01-02", "2025-11-03",
                                  "2001-01-02", "2025-11-03", "2026-12-07"]),
        "asof": pd.to_datetime(["2026-11-30"] * 4 + ["2026-12-01"] * 2 + ["2026-12-08"] * 3), "source": "kind",
    })
    assert listed_at(rows, pd.Timestamp("2025-06-30")).to_dict() == {"BACK": "KOSPI", "GONE": "KOSDAQ", "OLD": "KOSPI"}  # NEW lists in November
    assert sorted(listed_at(rows, pd.Timestamp("2026-12-02")).index) == ["NEW", "OLD"]  # GONE and BACK left with the 12-01 copy
    # a copy stands until the next: BACK, dropped by the 12-01 copy, is out until the 12-08 copy has it
    assert "BACK" not in listed_at(rows, pd.Timestamp("2026-12-07")).index
    assert "BACK" in listed_at(rows, pd.Timestamp("2026-12-08")).index


def test_naver_market_value_reads_trillions_and_hundred_millions_of_won():
    assert krx._won("1,117조 2,238억") == 1_117_223_800_000_000
    assert krx._won("3,456억") == 345_600_000_000
    assert krx._won("18.3억") == 1_830_000_000


def test_each_us_snapshot_is_judged_by_the_screener_copy_of_its_day(tmp_path):
    import json
    from factors.sources import universe
    # the screener reclassifies PBK on 2026-12-01: the copies before keep it as they were
    copies = []
    for day, country in [("2026-11-30", "United States"), ("2026-12-01", "Canada")]:
        path = tmp_path / f"{day}.json"
        path.write_text(json.dumps({"data": {"rows": [{"symbol": "PBK", "country": country, "industry": "Electric Utilities",
                                                        "marketCap": "1e9"}]}}))
        copies.append((pd.Timestamp(day), path))
    listings = pd.DataFrame({"symbol": "PBK", "name": "PowerBank Corporation - Common Stock", "exchange": "NASDAQ",
                             "asof": pd.to_datetime(["2026-06-11", "2026-11-30", "2026-12-01"]), "source": "nasdaqlisted"})
    got = universe._with_screener(listings, copies)
    assert got["asof"].dt.strftime("%Y-%m-%d").tolist() == ["2026-06-11", "2026-11-30"]  # older than every copy: the first
