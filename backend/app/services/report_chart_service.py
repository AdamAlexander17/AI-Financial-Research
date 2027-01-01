# This file prepares the numbers of the charts of a report.
# A chart here is only data: a title, the years, and one list of numbers for every
# line or set of columns. It is saved with the report.
# The picture is drawn later from this data: by chart_image_service.py for the PDF,
# or by a frontend. No number is calculated here: every number is the same number
# as in the yearly table of the report.

# 1. Imports
from dataclasses import dataclass
from decimal import Decimal

from app.services.financial_math_service import CRORE, MILLION, round_two_places
from app.services.report_material_service import year_origin


# 2. One line (or one set of columns) of a chart
@dataclass
class ChartSeries:
    name: str
    # the place of this series in its chart: 0 for the first, 1 for the second.
    # The colour follows this number, so a series keeps its colour when another
    # series of the chart is left out.
    slot: int
    # one value for every label, as text ("2611.59"); None = not available.
    # Text, because the report is saved as JSON and a Decimal cannot be saved as JSON.
    values: list[str | None]


# 3. One chart
@dataclass
class ReportChart:
    key: str
    title: str
    # "columns" for amounts, "lines" for ratios
    kind: str
    # what the numbers are: "INR crore", "USD million" or "%"
    unit: str
    # one label for every year, oldest first: "FY2017", "FY2018", ...
    labels: list[str]
    series: list[ChartSeries]
    # where the numbers come from
    note: str = ""


# 4. The charts of the yearly numbers:
#    key, title, kind of chart, kind of value, and the series as (name, field of a year).
#    The names are the row names of the yearly table.
#    Revenue and net income get a chart each. In one chart the net income would be
#    tiny next to the revenue, and a second scale on the same chart misleads.
YEARLY_CHARTS = [
    ("revenue", "Revenue", "columns", "money", [("Revenue", "revenue")]),
    ("net_income", "Net income", "columns", "money", [("Net income", "net_income")]),
    (
        "margins", "Margins", "lines", "percent",
        [("EBITDA margin", "ebitda_margin_pct"), ("Net margin", "net_margin_pct")],
    ),
    (
        "returns", "Returns", "lines", "percent",
        [("ROE", "roe_pct"), ("ROCE on reported profit", "roce_pct")],
    ),
]

#    A series needs at least this many years with a number. One column alone or one
#    point alone is not a chart: the table already shows that number.
MIN_POINTS = 2

#    The table the charts repeat; its title is named in the note of every chart
YEARLY_TABLE_TITLE = "Financial performance by year"


# 5. The unit of a money chart, and the number every amount is divided by.
#    The same rule as for the cells of the tables: rupees in crore, all else in million.
def money_unit(currency: str | None) -> tuple[str, Decimal]:
    if currency == "INR":
        return "INR crore", CRORE
    if currency:
        return f"{currency} million", MILLION
    return "million", MILLION


# 6. One value as text with two decimals.
#    A missing value stays None: a chart never shows a gap as zero.
def chart_value(value, divide_by: Decimal) -> str | None:
    if value is None:
        return None
    return str(round_two_places(Decimal(value) / divide_by))


# 7. Build the charts of the yearly numbers from the summary of a company
def yearly_charts(summary: dict) -> list[ReportChart]:
    # the summary has the newest year first; a chart reads from the oldest to the newest
    years = list(reversed(summary["years"]))
    labels = [f"FY{year.period_end.year}" for year in years]
    money_text, money_divider = money_unit(summary["statement_currency"])
    note = f'{year_origin(summary)}. The same numbers as in the table "{YEARLY_TABLE_TITLE}".'

    charts = []
    for key, title, kind, value_kind, wanted in YEARLY_CHARTS:
        # 7a. a percentage is shown as it is; an amount is shown in crore or in million
        unit = "%"
        divide_by = Decimal("1")
        if value_kind == "money":
            unit = money_text
            divide_by = money_divider

        # 7b. the series; one with fewer than two numbers is left out
        series = []
        for slot, (name, field_name) in enumerate(wanted):
            values = [chart_value(getattr(year, field_name), divide_by) for year in years]
            numbers = [value for value in values if value is not None]
            if len(numbers) >= MIN_POINTS:
                series.append(ChartSeries(name=name, slot=slot, values=values))

        # 7c. a chart without any series is left out
        if series:
            charts.append(
                ReportChart(
                    key=key, title=title, kind=kind, unit=unit,
                    labels=labels, series=series, note=note,
                )
            )
    return charts
