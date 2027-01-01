# Tests for the numbers of the charts of a report.
# Small made-up summaries (test data) only: no database, no network, no LLM.
import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services import chart_image_service, report_chart_service
from app.services.report_material_service import YEAR_ITEMS

CRORE = Decimal("10000000")


# 1. Helper: one year of a company (test data). Every number not given is missing.
def make_year(period_end: date, **numbers) -> SimpleNamespace:
    values = {
        "revenue": None, "net_income": None,
        "ebitda_margin_pct": None, "net_margin_pct": None,
        "roe_pct": None, "roce_pct": None,
    }
    values.update(numbers)
    return SimpleNamespace(period_end=period_end, **values)


# 2. Helper: the summary of a company, newest year first, as company_service gives it
def make_summary(years: list, currency: str = "INR") -> dict:
    return {
        "years": years,
        "statement_currency": currency,
        "company": SimpleNamespace(source="Test data"),
        "financials": SimpleNamespace(
            source="Test data", annual_report_sources=[], filled_from_market=[]
        ),
    }


#    Three full years (test data), newest first
def three_years() -> list:
    return [
        make_year(
            date(2026, 3, 31), revenue=Decimal("26115900000"), net_income=Decimal("2309800000"),
            ebitda_margin_pct=Decimal("15.17"), net_margin_pct=Decimal("8.84"),
            roe_pct=Decimal("20.14"), roce_pct=Decimal("25.19"),
        ),
        make_year(
            date(2025, 3, 31), revenue=Decimal("22701400000"), net_income=Decimal("1803200000"),
            ebitda_margin_pct=Decimal("13.45"), net_margin_pct=Decimal("7.94"),
            roe_pct=Decimal("18.16"), roce_pct=Decimal("20.49"),
        ),
        make_year(
            date(2024, 3, 31), revenue=Decimal("24267700000"), net_income=Decimal("2054100000"),
            ebitda_margin_pct=Decimal("13.57"), net_margin_pct=Decimal("8.46"),
            roe_pct=Decimal("22.74"), roce_pct=Decimal("28.70"),
        ),
    ]


#    Helper: the charts by their key
def charts_by_key(summary: dict) -> dict:
    return {chart.key: chart for chart in report_chart_service.yearly_charts(summary)}


# 3. Four charts in a fixed order; amounts as columns, ratios as lines
def test_the_four_charts_come_in_a_fixed_order():
    charts = report_chart_service.yearly_charts(make_summary(three_years()))

    assert [chart.key for chart in charts] == ["revenue", "net_income", "margins", "returns"]
    assert [chart.title for chart in charts] == ["Revenue", "Net income", "Margins", "Returns"]
    assert [chart.kind for chart in charts] == ["columns", "columns", "lines", "lines"]
    assert [chart.unit for chart in charts] == ["INR crore", "INR crore", "%", "%"]


# 4. The years run from the oldest to the newest, and every series has one value a year
def test_the_years_run_from_the_oldest_to_the_newest():
    charts = charts_by_key(make_summary(three_years()))

    revenue = charts["revenue"]
    assert revenue.labels == ["FY2024", "FY2025", "FY2026"]
    # rupees become crore: 24,267,700,000 / 10,000,000
    assert revenue.series[0].values == ["2426.77", "2270.14", "2611.59"]
    assert charts["net_income"].series[0].values == ["205.41", "180.32", "230.98"]
    for chart in charts.values():
        for series in chart.series:
            assert len(series.values) == len(chart.labels)


# 5. A percentage is shown as it is: nothing is divided
def test_a_percentage_is_not_changed():
    charts = charts_by_key(make_summary(three_years()))

    margins = charts["margins"]
    assert [series.name for series in margins.series] == ["EBITDA margin", "Net margin"]
    assert margins.series[0].values == ["13.57", "13.45", "15.17"]
    assert margins.series[1].values == ["8.46", "7.94", "8.84"]
    returns = charts["returns"]
    assert [series.name for series in returns.series] == ["ROE", "ROCE on reported profit"]
    assert returns.series[1].values == ["28.70", "20.49", "25.19"]


# 6. Another currency than the rupee is shown in million, and the unit names it
def test_another_currency_is_in_million():
    years = [
        make_year(date(2026, 3, 31), revenue=Decimal("20158000000")),
        make_year(date(2025, 3, 31), revenue=Decimal("19277000000")),
    ]

    revenue = charts_by_key(make_summary(years, currency="USD"))["revenue"]

    assert revenue.unit == "USD million"
    assert revenue.series[0].values == ["19277.00", "20158.00"]
    # no currency known: the unit says only how the amounts are cut
    assert report_chart_service.money_unit(None) == ("million", Decimal("1000000"))


# 7. A missing number stays missing. It is never turned into zero.
#    A real zero is a number and is kept.
def test_a_missing_number_is_never_zero():
    years = [
        make_year(date(2026, 3, 31), revenue=Decimal("300") * CRORE, net_income=Decimal("0")),
        make_year(date(2025, 3, 31), revenue=None, net_income=Decimal("-5") * CRORE),
        make_year(date(2024, 3, 31), revenue=Decimal("100") * CRORE, net_income=Decimal("7") * CRORE),
    ]

    charts = charts_by_key(make_summary(years))

    assert charts["revenue"].series[0].values == ["100.00", None, "300.00"]
    assert charts["net_income"].series[0].values == ["7.00", "-5.00", "0.00"]
    assert report_chart_service.chart_value(None, CRORE) is None


# 8. An amount is rounded to two decimals, a half away from zero (like the tables)
def test_values_are_rounded_to_two_decimals():
    assert report_chart_service.chart_value(Decimal("123450000"), CRORE) == "12.35"
    assert report_chart_service.chart_value(Decimal("123449999"), CRORE) == "12.34"
    assert report_chart_service.chart_value(Decimal("-734500000"), CRORE) == "-73.45"
    assert report_chart_service.chart_value(Decimal("8.8"), Decimal("1")) == "8.80"


# 9. A series with fewer than two numbers is left out, and the series that stays
#    keeps its own slot (so it keeps its own colour)
def test_a_series_with_one_number_is_left_out():
    years = three_years()
    # only the newest year has an EBITDA margin
    years[1].ebitda_margin_pct = None
    years[2].ebitda_margin_pct = None

    margins = charts_by_key(make_summary(years))["margins"]

    assert [(series.name, series.slot) for series in margins.series] == [("Net margin", 1)]


# 10. A chart without any series is left out; the other charts stay
def test_a_chart_without_a_series_is_left_out():
    years = three_years()
    for year in years:
        year.roe_pct = None
        year.roce_pct = None
        year.ebitda_margin_pct = None

    charts = charts_by_key(make_summary(years))

    # a bank looks like this: no EBITDA margin and no ROCE
    assert sorted(charts) == ["margins", "net_income", "revenue"]
    assert [series.name for series in charts["margins"].series] == ["Net margin"]


# 11. One year alone gives no chart at all: the table already shows its numbers
def test_one_year_gives_no_chart():
    assert report_chart_service.yearly_charts(make_summary(three_years()[:1])) == []
    assert report_chart_service.yearly_charts(make_summary([])) == []


# 12. The note says where the numbers come from and names the table they repeat
def test_the_note_names_the_source_and_the_table():
    summary = make_summary(three_years())
    summary["financials"].filled_from_market = ["capital_expenditure"]

    charts = report_chart_service.yearly_charts(summary)

    for chart in charts:
        assert chart.note == (
            "Calculated by this app from: Test data, gaps filled from Test data. "
            'The same numbers as in the table "Financial performance by year".'
        )


# 13. A chart can be saved as JSON, as a part of the saved report
def test_a_chart_can_be_saved_as_json():
    charts = report_chart_service.yearly_charts(make_summary(three_years()))

    saved = json.loads(json.dumps([asdict(chart) for chart in charts]))

    assert saved[0]["series"][0] == {
        "name": "Revenue", "slot": 0, "values": ["2426.77", "2270.14", "2611.59"],
    }
    assert sorted(saved[0]) == ["key", "kind", "labels", "note", "series", "title", "unit"]


# 14. Every series of a chart is a row of the yearly table, under the same name and
#     from the same field: a chart never shows a number the table does not have
def test_every_series_is_a_row_of_the_yearly_table():
    rows = {(label, field_name) for label, field_name, kind in YEAR_ITEMS}

    for key, title, kind, value_kind, wanted in report_chart_service.YEARLY_CHARTS:
        for name, field_name in wanted:
            assert (name, field_name) in rows


# 15. The picture can draw every chart that is built here: there is a colour for
#     every slot, and a chart of columns has one series
def test_every_chart_can_be_drawn():
    for key, title, kind, value_kind, wanted in report_chart_service.YEARLY_CHARTS:
        assert kind in ("columns", "lines")
        assert len(wanted) <= len(chart_image_service.SERIES_COLOURS)
        if kind == "columns":
            assert len(wanted) == 1

    for chart in report_chart_service.yearly_charts(make_summary(three_years())):
        assert chart_image_service.draw_chart(asdict(chart)) is not None
