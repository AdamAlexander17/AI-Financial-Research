# Tests for the sources of the report writer.
# Sample values only: no database, no network and no LLM.
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from app.services import financial_math_service, report_check_service, report_material_service
from app.services.report_material_service import ESTIMATES, FINANCIALS, KEY_DATA, PEERS
from app.tools import company_tools

# the time zone the development database gives back; the report must still say UTC
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))


# 1. Money is written in the unit people read: crore for India, millions for others
def test_money_in_crore_for_indian_companies():
    assert financial_math_service.money(Decimal("26115900000"), "INR") == "2,611.59 crore"


def test_money_in_millions_for_other_currencies():
    assert financial_math_service.money(Decimal("391035000000"), "USD") == "391,035.00 million"


def test_money_without_a_value():
    assert financial_math_service.money(None, "INR") == "None"


def test_the_company_tools_use_the_same_money_function():
    # there must be one money function in the app, not two that can drift apart
    assert company_tools.money is financial_math_service.money


# 2. Tags
def test_tags_are_numbered_through_all_groups():
    material = {}
    report_material_service.add_source(material, KEY_DATA, "first", "sample")
    report_material_service.add_source(material, FINANCIALS, "second", "sample")
    report_material_service.add_source(material, KEY_DATA, "third", "sample")

    assert [source.tag for source in material[KEY_DATA]] == ["S1", "S3"]
    assert [source.tag for source in material[FINANCIALS]] == ["S2"]


def test_a_source_keeps_its_text_and_origin():
    material = {}
    report_material_service.add_source(material, KEY_DATA, "Share price: 10", "sample data")

    source = material[KEY_DATA][0]
    assert source.text == "Share price: 10"
    assert source.origin == "sample data"


# 3. Values with their unit
def test_show_writes_every_kind_of_value():
    show = report_material_service.show
    assert show(Decimal("26115900000"), "money", "INR") == "2,611.59 crore"
    assert show(Decimal("156.0000"), "price", "INR") == "156.00"
    assert show(Decimal("1234.5"), "price", "USD") == "1,234.50"
    assert show(Decimal("15.04"), "percent", "INR") == "15.04%"
    assert show(Decimal("47.65"), "days", "INR") == "47.65 days"
    assert show(Decimal("0.13"), "ratio", "INR") == "0.13"


# 4. Facts
def test_a_fact_becomes_one_line():
    material = {}
    report_material_service.add_fact(
        material, FINANCIALS, "Revenue growth, FY2026", Decimal("15.04"), "percent", "INR", "sample"
    )
    assert material[FINANCIALS][0].text == "Revenue growth, FY2026: 15.04%"


def test_a_missing_value_gets_no_line():
    material = {}
    report_material_service.add_fact(
        material, FINANCIALS, "Days payable, FY2026", None, "days", "INR", "sample"
    )
    assert material == {}


# 5. The year label carries both forms of the year
def test_year_label():
    label = report_material_service.year_label(date(2026, 3, 31))
    assert label == "FY2026 (year ended 2026-03-31)"


# 6. The two files work together: a line built here passes the number check
def test_text_written_from_a_fact_passes_the_check():
    material = {}
    label = "Revenue, " + report_material_service.year_label(date(2026, 3, 31))
    report_material_service.add_fact(
        material, FINANCIALS, label, Decimal("26115900000"), "money", "INR", "sample"
    )
    sources = material[FINANCIALS]

    good = "Revenue was 2,611.59 crore in FY2026 [S1]."
    bad = "Revenue was 2,612 crore in FY2026 [S1]."
    assert report_check_service.check_text(good, sources) == []
    assert len(report_check_service.check_text(bad, sources)) == 1


# ---------------------------------------------------------------------------
# The sources built from a summary, a peer comparison and the estimates.
# Everything below is sample data (test data), shaped like what the services return.
# ---------------------------------------------------------------------------


# 7. A sample year: only "revenue" and the ratios given by the test have a value
def sample_year(period_end: date, **values):
    fields = [field for label, field, kind in report_material_service.YEAR_ITEMS]
    year = SimpleNamespace(period_end=period_end)
    for field in fields:
        setattr(year, field, values.get(field))
    return year


# 8. A sample summary, shaped like the answer of company_service.get_company_summary
def sample_summary(years=None, notes=None, annual_report_sources=None, filled=None):
    company = SimpleNamespace(
        name="Sample Springs Limited",
        ticker="SAMPLE.NS",
        sector="Consumer Cyclical",
        industry="Auto Parts",
        currency="INR",
        price=Decimal("115.4800"),
        # 15:30 in India is 10:00 UTC on the same day
        price_time=datetime(2026, 12, 24, 15, 30, tzinfo=INDIA_TIME),
        week52_high=Decimal("156.0000"),
        week52_low=Decimal("109.2200"),
        source="sample market data",
        # 13:22 in India is 07:52 UTC
        fetched_at=datetime(2026, 12, 25, 13, 22, tzinfo=INDIA_TIME),
    )
    valuation = SimpleNamespace(
        market_cap=Decimal("46200500000"),
        pe=Decimal("19.98"),
        eps=Decimal("5.7800"),
        eps_period_end=date(2026, 3, 31),
        trailing_pe=Decimal("18.45"),
        trailing_eps=Decimal("6.26"),
        trailing_period_end=date(2026, 9, 30),
        trailing_source="sample file",
        market_cap_currency="INR",
    )
    financials = SimpleNamespace(
        source="sample file",
        notes=notes or [],
        annual_report_sources=annual_report_sources or [],
        filled_from_market=filled or [],
    )
    if years is None:
        years = [
            sample_year(date(2026, 3, 31), revenue=Decimal("26115900000"), roe_pct=Decimal("20.14")),
            sample_year(date(2025, 3, 31), revenue=Decimal("22701400000")),
        ]
    return {"company": company, "valuation": valuation, "financials": financials, "years": years}


def texts_of(material: dict, group: str) -> list[str]:
    return [source.text for source in material.get(group, [])]


# 9. Times are written in UTC, whatever time zone the database gives back
def test_time_is_written_in_utc():
    india = datetime(2026, 12, 25, 13, 22, tzinfo=INDIA_TIME)
    assert report_material_service.show_time(india) == "2026-12-25 07:52 UTC"


def test_a_missing_time_is_said_so():
    assert report_material_service.show_time(None) == "time not known"


def test_day_is_written_in_utc():
    # 02:00 on the 25th in India is still the 24th in UTC
    india = datetime(2026, 12, 25, 2, 0, tzinfo=INDIA_TIME)
    assert report_material_service.show_day(india) == "2026-12-24"
    assert report_material_service.show_day(None) == "day not known"


# 10. Company facts
def test_company_facts():
    material = {}
    report_material_service.add_company_facts(material, sample_summary())

    assert texts_of(material, KEY_DATA) == [
        "Company: Sample Springs Limited (SAMPLE.NS), sector: Consumer Cyclical, "
        "industry: Auto Parts, currency: INR",
        "Share price on 2026-12-24: 115.48 INR",
        "52 week high: 156.00",
        "52 week low: 109.22",
        "Market cap: 4,620.05 crore",
        "P/E on the EPS of FY2026 (year ended 2026-03-31): 19.98 (EPS 5.78)",
        "Trailing P/E on the EPS of the 12 months ended 2026-09-30: 18.45 (EPS 6.26)",
    ]


def test_company_facts_name_the_source_and_the_fetch_time():
    material = {}
    report_material_service.add_company_facts(material, sample_summary())
    origins = [source.origin for source in material[KEY_DATA]]

    assert origins[1] == "sample market data, fetched at 2026-12-25 07:52 UTC"
    # the P/E has two sources: the price and the profit
    assert origins[5] == (
        "Price: sample market data, fetched at 2026-12-25 07:52 UTC. Profit: sample file"
    )
    assert origins[6].endswith("Quarters: sample file")


def test_company_without_price_and_pe_gets_no_such_lines():
    summary = sample_summary()
    summary["company"].price = None
    summary["valuation"].pe = None
    summary["valuation"].trailing_pe = None
    summary["valuation"].market_cap = None
    material = {}
    report_material_service.add_company_facts(material, summary)

    texts = texts_of(material, KEY_DATA)
    assert len(texts) == 3
    assert not any("Share price" in text or "P/E" in text or "Market cap" in text for text in texts)


# 11. Yearly facts
def test_year_facts_skip_missing_values():
    material = {}
    report_material_service.add_year_facts(material, sample_summary())

    assert texts_of(material, FINANCIALS) == [
        "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore",
        "ROE, FY2026 (year ended 2026-03-31): 20.14%",
        "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore",
    ]


def test_only_the_newest_years_are_shown_to_the_llm():
    years = [
        sample_year(date(2026 - age, 3, 31), revenue=Decimal("10000000")) for age in range(10)
    ]
    material = {}
    report_material_service.add_year_facts(material, sample_summary(years=years))

    texts = texts_of(material, FINANCIALS)
    assert len(texts) == report_material_service.REPORT_YEARS
    assert "FY2026" in texts[0]
    assert "FY2023" in texts[-1]


def test_year_origin_names_every_source_that_was_used():
    plain = {}
    report_material_service.add_year_facts(plain, sample_summary())
    assert plain[FINANCIALS][0].origin == "Calculated by this app from: sample file"

    mixed = {}
    summary = sample_summary(
        annual_report_sources=["payables: Annual report (uploaded), page 201"],
        filled=["total_debt"],
    )
    report_material_service.add_year_facts(mixed, summary)
    assert mixed[FINANCIALS][0].origin == (
        "Calculated by this app from: sample file and the uploaded annual report, "
        "gaps filled from sample market data"
    )


def test_notes_of_the_summary_become_sources():
    material = {}
    summary = sample_summary(notes=["Debt differs: 11.91 + 137.83 = 149.74 crore."])
    report_material_service.add_year_facts(material, summary)

    note = material[FINANCIALS][-1]
    assert note.text == "Note: Debt differs: 11.91 + 137.83 = 149.74 crore."
    assert note.origin == "Note written by this app"


# 12. Peer facts
def sample_peer_row(name: str, ticker: str, pe, market_cap=None):
    return SimpleNamespace(
        name=name,
        ticker=ticker,
        period_end=date(2026, 3, 31),
        price_time=datetime(2026, 12, 24, 15, 30, tzinfo=INDIA_TIME),
        source="sample market data",
        financials_source="sample market data",
        market_cap=market_cap,
        pe=pe,
        revenue_growth_pct=None,
        ebitda_margin_pct=None,
        net_margin_pct=None,
        roe_pct=None,
        debt_to_equity=None,
        currency="INR",
        warnings=[],
        exchange_rate=None,
        growth_rate_source=None,
    )


def sample_comparison(peers=None, skipped=None):
    if peers is None:
        peers = [sample_peer_row("Peer One Limited", "PEER1.NS", Decimal("14.90"))]
    return SimpleNamespace(
        chosen_by="auto",
        method="same industry, similar size",
        basis="Every company in this table uses market data.",
        company=sample_peer_row(
            "Sample Springs Limited", "SAMPLE.NS", Decimal("19.94"), Decimal("46200500000")
        ),
        peers=peers,
        median=SimpleNamespace(
            pe=Decimal("14.90"),
            revenue_growth_pct=None,
            ebitda_margin_pct=None,
            net_margin_pct=None,
            roe_pct=None,
            debt_to_equity=None,
        ),
        skipped=skipped or [],
    )


def test_peer_facts():
    material = {}
    report_material_service.add_peer_facts(material, sample_comparison(skipped=["GONE.NS"]))

    assert texts_of(material, PEERS) == [
        "The peers were chosen automatically by this app (method: same industry, "
        "similar size). Every company in this table uses market data.",
        "Market cap, Sample Springs Limited (SAMPLE.NS), FY2026 (year ended 2026-03-31): "
        "4,620.05 crore",
        "P/E, Sample Springs Limited (SAMPLE.NS), FY2026 (year ended 2026-03-31): 19.94",
        "P/E, Peer One Limited (PEER1.NS), FY2026 (year ended 2026-03-31): 14.90",
        "Peer median, P/E: 14.90",
        "These peers had no data, so they are not in the table: GONE.NS",
    ]
    # the day of the price: the minute would give every peer a footnote of its own
    assert material[PEERS][2].origin == (
        "Price: sample market data, on 2026-12-24. Yearly numbers: sample market data"
    )
    # the median is worked out by our code from the table
    assert material[PEERS][4].origin == "Calculated by this app from the peers in the table"


def test_no_peers_gives_no_peer_lines():
    material = {}
    report_material_service.add_peer_facts(material, sample_comparison(peers=[]))
    assert material == {}


# 13. Estimate facts
def sample_estimates(method: str, growth: str):
    scenario = SimpleNamespace(
        name="base",
        basis="median",
        revenue_growth_pct=Decimal(growth),
        net_margin_pct=Decimal("8.46"),
        revenue=Decimal("30043700000"),
        net_income=Decimal("2541700000"),
        eps=Decimal("6.35"),
    )
    return SimpleNamespace(
        method=method,
        period_end=date(2027, 3, 31),
        based_on_period_end=date(2026, 3, 31),
        history_years=10,
        scenarios=[scenario],
    )


def sample_grid(price: str):
    cell = SimpleNamespace(label="own current P/E", pe=Decimal("19.98"), implied_price=Decimal(price))
    return [SimpleNamespace(scenario="base", eps=Decimal("6.35"), cells=[cell])]


def sample_estimate_report(with_peer_set: bool = False, scenarios: bool = True):
    estimates = sample_estimates("own history", "15.04")
    if not scenarios:
        estimates.scenarios = []
    report = SimpleNamespace(
        currency="INR",
        source="sample market data",
        fetched_at=datetime(2026, 12, 25, 13, 22, tzinfo=INDIA_TIME),
        history_source="sample file",
        estimates=estimates,
        grid=sample_grid("126.87"),
        note="Arithmetic only. Not a price target and not investment advice.",
        peer_estimates=None,
        peer_grid=None,
        peer_uploads_used=0,
        # one currency: nothing was converted
        price_currency="INR",
        exchange_rate=None,
    )
    if with_peer_set:
        report.peer_estimates = sample_estimates("peer growth", "16.22")
        report.peer_grid = sample_grid("128.17")
    return report


def test_estimate_facts():
    material = {}
    report_material_service.add_estimate_facts(material, sample_estimate_report())

    year = "FY2027 (year ended 2027-03-31)"
    assert texts_of(material, ESTIMATES) == [
        f"Estimate for {year}, based on FY2026 (year ended 2026-03-31). "
        "Method: own history. These are estimates, not facts.",
        f"Estimate, base case, {year}, assumed revenue growth: 15.04%",
        f"Estimate, base case, {year}, assumed net margin: 8.46%",
        f"Estimate, base case, {year}, revenue: 3,004.37 crore",
        f"Estimate, base case, {year}, net income: 254.17 crore",
        f"Estimate, base case, {year}, EPS: 6.35",
        "Estimate, base case, EPS multiplied by the own current P/E of 19.98: 126.87",
        "Note: Arithmetic only. Not a price target and not investment advice.",
    ]
    assert material[ESTIMATES][1].origin == (
        "Calculated by this app. History: sample file. "
        "Price: sample market data, fetched at 2026-12-25 07:52 UTC"
    )


def test_the_peer_based_set_is_named_apart_from_the_first_set():
    material = {}
    report_material_service.add_estimate_facts(material, sample_estimate_report(with_peer_set=True))

    texts = texts_of(material, ESTIMATES)
    own = [text for text in texts if text.startswith("Estimate")]
    peer_based = [text for text in texts if text.startswith("Peer-based estimate")]
    assert len(own) == 7
    assert len(peer_based) == 7
    assert "Peer-based estimate, base case, FY2027 (year ended 2027-03-31), assumed revenue growth: 16.22%" in texts
    # the note comes once, after both sets
    assert texts[-1].startswith("Note: ")
    assert "Peer growth: sample market data" in material[ESTIMATES][8].origin


def test_no_estimates_gives_no_estimate_lines():
    material = {}
    report_material_service.add_estimate_facts(material, sample_estimate_report(scenarios=False))
    assert material == {}


# 14. Everything together
def test_build_material_numbers_the_tags_in_one_row():
    material = report_material_service.build_material(
        sample_summary(), sample_comparison(), sample_estimate_report(with_peer_set=True)
    )

    assert list(material) == [KEY_DATA, FINANCIALS, PEERS, ESTIMATES]
    tags = [source.tag for sources in material.values() for source in sources]
    assert tags == [f"S{number}" for number in range(1, len(tags) + 1)]


def test_build_material_works_without_peers_and_estimates():
    material = report_material_service.build_material(sample_summary())
    assert list(material) == [KEY_DATA, FINANCIALS]


def test_text_written_from_the_material_passes_the_number_check():
    material = report_material_service.build_material(
        sample_summary(), sample_comparison(), sample_estimate_report()
    )
    sources = [source for group in material.values() for source in group]
    tag = {source.text.split(":")[0]: source.tag for source in sources}

    price = tag["Share price on 2026-12-24"]
    revenue = tag["Revenue, FY2026 (year ended 2026-03-31)"]
    median = tag["Peer median, P/E"]
    text = (
        f"The share traded at 115.48 on 2026-12-24 [{price}]. "
        f"Revenue was 2,611.59 crore in FY2026 [{revenue}], "
        f"and the peer median P/E is 14.9 [{median}]."
    )
    assert report_check_service.check_text(text, sources) == []

    # the revenue of FY2026 cited for the share price source: refused
    wrong = f"Revenue was 2,611.59 crore [{price}]."
    assert len(report_check_service.check_text(wrong, sources)) == 1


# ---------------------------------------------------------------------------
# Comparisons are made by code, never by the LLM
# ---------------------------------------------------------------------------

# 15. The words
def test_compare_words():
    compare = report_material_service.compare_words
    assert compare(Decimal("19.94"), Decimal("24.89")) == "below"
    assert compare(Decimal("24.89"), Decimal("19.94")) == "above"
    assert compare(Decimal("24.89"), Decimal("24.890")) == "equal to"
    # a number below zero is below a positive one
    assert compare(Decimal("-6.45"), Decimal("15.04")) == "below"


def test_change_words():
    change = report_material_service.change_words
    assert change(Decimal("15.04"), Decimal("-6.45")) == "rose"
    assert change(Decimal("180.32"), Decimal("205.41")) == "fell"
    assert change(Decimal("8.46"), Decimal("8.46")) == "did not change"


# 16. Changes from year to year
def test_year_changes_compare_every_year_with_the_year_before():
    years = [
        sample_year(date(2026, 3, 31), revenue=Decimal("26115900000"), roe_pct=Decimal("20.14")),
        sample_year(date(2025, 3, 31), revenue=Decimal("22701400000"), roe_pct=Decimal("20.14")),
        sample_year(date(2024, 3, 31), revenue=Decimal("24267700000")),
    ]
    material = {}
    report_material_service.add_year_changes(material, sample_summary(years=years))

    assert texts_of(material, FINANCIALS) == [
        "Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) "
        "to 2,611.59 crore in FY2026 (year ended 2026-03-31)",
        "Change: ROE did not change from 20.14% in FY2025 (year ended 2025-03-31) "
        "to 20.14% in FY2026 (year ended 2026-03-31)",
        "Change: Revenue fell from 2,426.77 crore in FY2024 (year ended 2024-03-31) "
        "to 2,270.14 crore in FY2025 (year ended 2025-03-31)",
        # no ROE line for FY2024 to FY2025: FY2024 has no ROE
    ]
    # the same origin as the numbers it compares, so both share one footnote
    assert material[FINANCIALS][0].origin == "Calculated by this app from: sample file"


def test_one_year_alone_has_no_changes():
    years = [sample_year(date(2026, 3, 31), revenue=Decimal("26115900000"))]
    material = {}
    report_material_service.add_year_changes(material, sample_summary(years=years))
    assert material == {}


def test_changes_stay_inside_the_years_shown_to_the_llm():
    years = [
        sample_year(date(2026 - age, 3, 31), revenue=Decimal(10000000 * (age + 1)))
        for age in range(10)
    ]
    material = {}
    report_material_service.add_year_changes(material, sample_summary(years=years))

    texts = texts_of(material, FINANCIALS)
    # 4 years shown give 3 pairs
    assert len(texts) == report_material_service.REPORT_YEARS - 1
    assert "FY2022" not in " ".join(texts)


# 17. The company against its peers
def test_peer_comparisons_against_the_median_and_in_order():
    peers = [
        sample_peer_row("Peer One Limited", "PEER1.NS", Decimal("14.90"), Decimal("47503800000")),
        sample_peer_row("Peer Two Limited", "PEER2.NS", Decimal("34.82")),
    ]
    comparison = sample_comparison(peers=peers)
    comparison.median.pe = Decimal("24.89")
    material = {}
    report_material_service.add_peer_comparisons(material, comparison)

    assert texts_of(material, PEERS) == [
        # market cap: no median, and Peer Two has no market cap, so it is left out
        "Comparison: Market cap of Sample Springs Limited, 4,620.05 crore, "
        "is below that of Peer One Limited, 4,750.38 crore",
        "Order by Market cap, highest first: Peer One Limited 4,750.38 crore; "
        "Sample Springs Limited 4,620.05 crore",
        # P/E: against the median, against every peer, and all in order
        "Comparison: P/E of Sample Springs Limited, 19.94, is below the peer median of 24.89",
        "Comparison: P/E of Sample Springs Limited, 19.94, "
        "is above that of Peer One Limited, 14.90",
        "Comparison: P/E of Sample Springs Limited, 19.94, "
        "is below that of Peer Two Limited, 34.82",
        "Order by P/E, highest first: Peer Two Limited 34.82; "
        "Sample Springs Limited 19.94; Peer One Limited 14.90",
    ]
    assert material[PEERS][0].origin == "Calculated by this app from the peers in the table"


def test_peers_chosen_by_the_user_are_said_so():
    comparison = sample_comparison()
    comparison.chosen_by = "user"
    comparison.method = "chosen by the user"
    material = {}
    report_material_service.add_peer_facts(material, comparison)

    first = material[PEERS][0].text
    assert first.startswith("The peers were chosen by the user. ")
    assert "automatically" not in first


def test_no_peers_gives_no_comparisons():
    material = {}
    report_material_service.add_peer_comparisons(material, sample_comparison(peers=[]))
    assert material == {}


# 18. The comparison lines are part of the material and can be cited
def test_a_comparison_line_can_be_cited():
    material = report_material_service.build_material(sample_summary(), sample_comparison())
    sources = [source for group in material.values() for source in group]
    tag = {source.text.split(",")[0]: source.tag for source in sources}

    line = tag["Comparison: P/E of Sample Springs Limited"]
    text = f"The P/E of 19.94 is above the peer median of 14.90 [{line}]."
    assert report_check_service.check_text(text, sources) == []

    change = [source for source in sources if source.text.startswith("Change: Revenue")][0]
    text = f"Revenue rose from 2,270.14 crore in FY2025 to 2,611.59 crore in FY2026 [{change.tag}]."
    assert report_check_service.check_text(text, sources) == []


# ---------------------------------------------------------------------------
# Every source says what it is about, for the name check
# ---------------------------------------------------------------------------

# 19. Item and owner of the sources
def test_sources_carry_their_item_and_their_owner():
    peers = [sample_peer_row("Peer One Limited", "PEER1.NS", Decimal("14.90"))]
    material = report_material_service.build_material(
        sample_summary(), sample_comparison(peers=peers), sample_estimate_report()
    )
    by_text = {}
    for group in material.values():
        for source in group:
            by_text[source.text] = (source.item, source.who)

    year = "FY2026 (year ended 2026-03-31)"
    assert by_text["Share price on 2026-12-24: 115.48 INR"] == ("share_price", "")
    assert by_text["Market cap: 4,620.05 crore"] == ("market_cap", "")
    assert by_text[f"Revenue, {year}: 2,611.59 crore"] == ("revenue", "")
    assert by_text[f"ROE, {year}: 20.14%"] == ("roe_pct", "")
    # the company's own row needs no name, a peer's row names the peer
    assert by_text[f"P/E, Sample Springs Limited (SAMPLE.NS), {year}: 19.94"] == ("pe", "")
    assert by_text[f"P/E, Peer One Limited (PEER1.NS), {year}: 14.90"] == ("pe", "Peer One Limited")
    assert by_text["Peer median, P/E: 14.90"] == ("pe", "median")
    assert by_text[
        "Comparison: P/E of Sample Springs Limited, 19.94, is above that of Peer One Limited, 14.90"
    ] == ("pe", "Peer One Limited")
    assert by_text["Estimate, base case, FY2027 (year ended 2027-03-31), EPS: 6.35"] == ("eps", "")


def test_notes_and_the_grid_are_about_no_single_item():
    material = report_material_service.build_material(
        sample_summary(notes=["A note."]), None, sample_estimate_report()
    )
    for group in material.values():
        for source in group:
            if source.text.startswith("Note:") or "multiplied by" in source.text:
                assert source.item == "", source.text


def test_every_item_a_source_carries_is_known_to_the_name_check():
    material = report_material_service.build_material(
        sample_summary(), sample_comparison(), sample_estimate_report(with_peer_set=True)
    )
    for group in material.values():
        for source in group:
            if source.item:
                assert source.item in report_check_service.ITEM_NAMES, source.text
