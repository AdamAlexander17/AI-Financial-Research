# This file builds one research report for one company.
# The order: get the data, let the LLM write the text and check it,
# build the tables in code, number the footnotes, add the disclosures.
# The LLM writes sentences only. Every table here is built by code from our own numbers.

# 1. Imports
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents import report_graph
from app.core.config import settings
from app.core.database import SessionLocal
from app.integrations.llm_client import LLMError
from app.integrations.market_data_client import MarketDataError
from app.models.report import STATUS_PENDING, STATUS_RUNNING, SavedReport
from app.models.user import User
from app.repositories import report_repository, user_repository
from app.services import (
    company_service,
    peer_service,
    report_chart_service,
    report_citation_service,
    report_industry_service,
    report_material_service,
    report_overview_service,
    usage_service,
    valuation_service,
)
from app.services.usage_service import BudgetExceededError
from app.services.web_search_service import start_of_today
from app.services.report_chart_service import ReportChart
from app.services.report_citation_service import Citation
from app.services.report_material_service import (
    PEER_ITEMS,
    YEAR_ITEMS,
    has_two_currencies,
    peer_amounts_named,
    show,
    show_day,
    show_time,
    year_label,
    bank_ratio_note,
    year_origin,
)


# 2. Everything one report is built from
@dataclass
class ReportData:
    summary: dict              # the company: profile, valuation, yearly numbers
    comparison: object | None  # the peer table; None when there is none
    estimates: object | None   # the estimates; None when there are none
    # the pieces of the company's annual report for the business overview;
    # None when there are none (see add_overview)
    overview: object | None = None
    # the sentences of web pages for the industry section; None when there are none
    # (see add_industry)
    industry: object | None = None
    # why a part of the report is missing. Written by our code, shown in the report.
    missing: list[str] = field(default_factory=list)


# 3. The sentences for a missing part
NO_PEER_DATA = "Peer comparison: not available, the market data of the peers could not be fetched."
NO_PEERS = "Peer comparison: not available, no comparable listed companies were found."
NO_ESTIMATE_DATA = "Estimates: not available, the market data could not be fetched."
NO_ESTIMATES = "Estimates: not available, the yearly history is too short to calculate them."
NO_LENDER_ESTIMATES = (
    "Estimates: not available. The market data has no sales figure for a bank, "
    "lender or insurer, so nothing can be calculated from its history."
)


# 4. Get the data of one report
def gather_report_data(db: Session, ticker: str, organization_id: int) -> ReportData:
    # 4a. The company itself. An error here is not caught: without the company
    #     there is no report, and the route will turn the error into an answer.
    summary = company_service.get_company_summary(db, ticker, organization_id)
    data = ReportData(summary=summary, comparison=None, estimates=None)

    # 4b. The peers are extra: if they fail, the report is still written
    try:
        comparison = peer_service.get_peer_comparison(db, ticker, organization_id)
        if comparison.peers:
            data.comparison = comparison
        else:
            data.missing.append(NO_PEERS)
    except MarketDataError:
        data.missing.append(NO_PEER_DATA)

    # 4c. The estimates are extra too
    try:
        report = valuation_service.get_estimate_report(db, ticker, organization_id)
        if report.estimates.scenarios:
            data.estimates = report
        elif summary["is_lender"]:
            data.missing.append(NO_LENDER_ESTIMATES)
        else:
            data.missing.append(NO_ESTIMATES)
    except MarketDataError:
        data.missing.append(NO_ESTIMATE_DATA)

    return data


# 4d. The text for the business overview: pieces of the company's own annual report.
#     It needs the user, because the document search runs inside the user's own
#     organization and its small embedding cost is booked on the user.
#     The overview is extra: without a linked annual report the report is still written.
def add_overview(db: Session, user: User, data: ReportData) -> None:
    overview = report_overview_service.find_overview(db, user, data.summary["company"])
    if overview.pieces:
        data.overview = overview
    else:
        data.missing.append(overview.missing)


# 4e. The text for the industry section: sentences of web pages, found by a web
#     search. It needs the user, because the searches count against the web search
#     limits of the user's organization. The section is extra: without it the report
#     is still written.
def add_industry(db: Session, user: User, data: ReportData) -> None:
    industry = report_industry_service.find_industry(db, user, data.summary["company"])
    if industry.pieces:
        data.industry = industry
    else:
        data.missing.append(industry.missing)


# 5. One table of the report. Every cell is finished text.
@dataclass
class ReportTable:
    title: str
    columns: list[str]
    rows: list[list[str]]
    # where the numbers come from, and what the reader must know about them
    note: str = ""


# 6. One cell: the value with its unit, written exactly as in the source lines of the
#    LLM (both use "show"), so a number in the text and in the table look the same.
NOT_AVAILABLE = "n/a"


def cell(value, kind: str, currency: str | None, named: bool = False) -> str:
    if value is None:
        return NOT_AVAILABLE
    return show(value, kind, currency, named)


# 7. The key data table: who the company is, its price and its valuation
def key_data_table(summary: dict) -> ReportTable:
    company = summary["company"]
    valuation = summary["valuation"]
    currency = company.currency

    # a share priced in pence has its market cap in pounds (see company_service 5e)
    market_cap_currency = valuation.market_cap_currency or currency

    rows = [
        ["Company", f"{company.name} ({company.ticker})"],
        ["Sector", company.sector or NOT_AVAILABLE],
        ["Industry", company.industry or NOT_AVAILABLE],
        ["Currency of the share price", currency or NOT_AVAILABLE],
    ]
    if market_cap_currency != currency:
        rows.append(["Currency of the market cap", market_cap_currency])
    rows.append(
        ["Currency of the financial statements", summary["statement_currency"] or NOT_AVAILABLE]
    )
    # two currencies: the rate the EPS was converted with, and where it comes from
    rate = summary.get("exchange_rate")
    if rate is not None:
        rows.append(["Exchange rate used for the P/E and the grid", company_service.rate_text(rate)])
    rows += [
        [f"Share price on {show_day(company.price_time)}", cell(company.price, "price", currency)],
        ["52 week high", cell(company.week52_high, "price", currency)],
        ["52 week low", cell(company.week52_low, "price", currency)],
        ["Market cap", cell(valuation.market_cap, "money", market_cap_currency)],
    ]

    # the P/E rows say which profit they stand on
    pe_label = "P/E"
    if valuation.eps_period_end is not None:
        pe_label = f"P/E on the EPS of {year_label(valuation.eps_period_end)}"
    rows.append([pe_label, cell(valuation.pe, "ratio", None)])
    trailing_label = "Trailing P/E"
    if valuation.trailing_period_end is not None:
        trailing_label = f"Trailing P/E, 12 months ended {valuation.trailing_period_end}"
    rows.append([trailing_label, cell(valuation.trailing_pe, "ratio", None)])

    return ReportTable(
        title="Key data",
        columns=["Item", "Value"],
        rows=rows,
        note=f"Source: {company.source}, fetched at {show_time(company.fetched_at)}.",
    )


# 8. The yearly table: one row for every item, one column for every year.
#    All years are shown, oldest first. A row without a number in any year is left out
#    (a bank has no EBITDA; the note of the summary says why).
def yearly_table(summary: dict) -> ReportTable:
    currency = summary["statement_currency"]
    # the summary has the newest year first; a table reads from the oldest to the newest
    years = list(reversed(summary["years"]))

    columns = ["Item"]
    for year in years:
        columns.append(year_label(year.period_end))

    rows = []
    for label, field_name, kind in YEAR_ITEMS:
        cells = []
        has_number = False
        for year in years:
            value = getattr(year, field_name)
            if value is not None:
                has_number = True
            cells.append(cell(value, kind, currency))
        if has_number:
            rows.append([label] + cells)

    return ReportTable(
        title=report_chart_service.YEARLY_TABLE_TITLE,
        columns=columns,
        rows=rows,
        # the unit (crore, million) is in every cell; the currency is said once, here
        note=(
            f"{year_origin(summary)}. Money amounts are in {currency}."
            f"{bank_ratio_note(summary)}"
        ),
    )


# 8b. The shareholding table: who holds the shares, as the company's own annual report
#     prints it. None when no table was read.
#     It shows the newest date, and the date before it when a table was read for that
#     too. The names of the categories are the report's own words: every company names
#     them in its own way, so they are not sorted into fixed groups.
#     No sentence of the report is written about this table: its names come from an
#     uploaded file, and they are not shown to the LLM.
HOLDING_DATES = 2


#     Helper: a category name for comparing two dates ("Mutual  Funds" = "mutual funds")
def holding_key(category: str) -> str:
    return " ".join(category.lower().split())


def shareholding_table(summary: dict) -> ReportTable | None:
    tables = (summary.get("shareholding") or [])[:HOLDING_DATES]
    if not tables:
        return None
    # the summary has the newest date first; a table reads from the older to the newer
    shown = list(reversed(tables))

    columns = ["Category"]
    for table in shown:
        columns.append(f"% of shares on {table.period_end.isoformat()}")

    # the rows of the newest table in printed order, then the rows only the older has
    names = []
    seen = set()
    for table in tables:
        for row in table.rows:
            if holding_key(row.category) not in seen:
                seen.add(holding_key(row.category))
                names.append(row.category)

    rows = []
    for name in names:
        cells = [name]
        for table in shown:
            printed = NOT_AVAILABLE
            for row in table.rows:
                if holding_key(row.category) == holding_key(name):
                    # the percentage exactly as the report prints it
                    printed = f"{row.quote}%"
            cells.append(printed)
        rows.append(cells)

    pages = [f"page {table.page_number} for {table.period_end.isoformat()}" for table in shown]
    note = (
        "Source: the company's annual report as uploaded by the organization, "
        + " and ".join(pages)
        + ". The categories are named as the report prints them. The table was read by "
        "program code and is shown only because its rows add up to its total row of 100%."
    )
    newest = tables[0]
    if newest.total_shares is not None:
        note += (
            f" The rows of {newest.period_end.isoformat()} hold "
            f"{newest.total_shares:,} shares in all."
        )
    if len(shown) > 1:
        note += f" {NOT_AVAILABLE}: the report of that date prints no row with this name."
    return ReportTable(title="Shareholding pattern", columns=columns, rows=rows, note=note)


# 9. The peer table: the company, every peer and the peer median
#    two_currencies: the report itself holds two currencies (see peer_amounts_named)
def peer_table(comparison, two_currencies: bool = False) -> ReportTable:
    columns = ["Company", "Year ended"]
    for label, field_name, kind in PEER_ITEMS:
        columns.append(label)

    # the market caps are not converted into one currency: when the rows are in
    # different currencies, or the report holds two currencies, every market cap is
    # written with its own
    table_rows = [comparison.company] + comparison.peers
    named = peer_amounts_named(comparison, two_currencies)

    rows = []
    for row in table_rows:
        cells = [f"{row.name} ({row.ticker})", f"{row.period_end or NOT_AVAILABLE}"]
        for label, field_name, kind in PEER_ITEMS:
            cells.append(cell(getattr(row, field_name), kind, row.currency, named))
        rows.append(cells)

    # the median has no year and no market cap
    cells = ["Peer median", ""]
    for label, field_name, kind in PEER_ITEMS:
        if field_name == "market_cap":
            cells.append("")
            continue
        cells.append(cell(getattr(comparison.median, field_name), kind, None))
    rows.append(cells)

    # how the peers were chosen, what the table is built from, and who is missing
    if comparison.chosen_by == "user":
        note = "The peers were chosen by the user."
    else:
        note = f"The peers were chosen automatically by this app (method: {comparison.method})."
    note += f" {comparison.basis}"
    note += f" Share prices of {show_day(comparison.company.price_time)}."
    if comparison.skipped:
        note += " Peers without data, not in the table: " + ", ".join(comparison.skipped) + "."

    return ReportTable(title="Peer comparison", columns=columns, rows=rows, note=note)


# 10. The tables of one set of estimates: the three cases, and the grid when there is one
#     rate: the exchange rate the EPS was converted with for the grid, or None
def estimate_tables(
    set_name: str, estimates, grid, currency: str | None, note: str, rate=None
) -> list:
    year = year_label(estimates.period_end)

    # 10a. Bear, base and bull: the two assumptions and what they give
    rows = []
    for scenario in estimates.scenarios:
        rows.append(
            [
                scenario.name,
                cell(scenario.revenue_growth_pct, "percent", currency),
                cell(scenario.net_margin_pct, "percent", currency),
                cell(scenario.revenue, "money", currency),
                cell(scenario.net_income, "money", currency),
                cell(scenario.eps, "price", currency),
            ]
        )
    tables = [
        ReportTable(
            title=f"{set_name} for {year}",
            columns=[
                "Case",
                "Assumed revenue growth",
                "Assumed net margin",
                "Revenue",
                "Net income",
                "EPS",
            ],
            rows=rows,
            note=(
                f"Method: {estimates.method}. Based on {year_label(estimates.based_on_period_end)}. "
                f"Revenue, net income and EPS are in {currency}. "
                "These are estimates calculated by this app, not facts."
            ),
        )
    ]

    # 10b. The grid: estimated EPS multiplied by a P/E. No grid without a P/E.
    if not grid or not grid[0].cells:
        return tables
    #      Two currencies: the EPS column is in the statement currency and the other
    #      columns in the currency of the share price, so every heading says which.
    eps_heading = "EPS"
    price_currency = ""
    if rate is not None:
        eps_heading = f"EPS ({rate.from_currency})"
        price_currency = f", in {rate.to_currency}"
    columns = ["Case", eps_heading]
    for one in grid[0].cells:
        columns.append(f"EPS x {one.label} ({one.pe}){price_currency}")
    rows = []
    for row in grid:
        cells = [row.scenario, cell(row.eps, "price", currency)]
        for one in row.cells:
            cells.append(cell(one.implied_price, "price", currency))
        rows.append(cells)
    tables.append(
        ReportTable(title=f"{set_name}: valuation grid", columns=columns, rows=rows, note=note)
    )
    return tables


#     Both sets of estimates of one report
def all_estimate_tables(report) -> list[ReportTable]:
    tables = estimate_tables(
        "Estimate", report.estimates, report.grid, report.currency, report.note,
        report.exchange_rate,
    )
    peer_estimates = report.peer_estimates
    if peer_estimates is not None and peer_estimates.scenarios:
        tables += estimate_tables(
            "Peer-based estimate", peer_estimates, report.peer_grid, report.currency,
            report.note, report.exchange_rate,
        )
    return tables


# 11. One section of the finished report: a heading, the text and the tables
@dataclass
class ReportSection:
    key: str
    title: str
    # the checked text with footnote marks like [1]; "" when there is no text
    text: str
    tables: list[ReportTable]
    # how many paragraphs the check took out of this section
    removed_paragraphs: int = 0
    # what the reader must know about this section. Written by our code.
    note: str = ""
    # the numbers of the charts of this section (only data: the picture is drawn
    # from it later, for the PDF or by a frontend). Built by code, like the tables.
    charts: list[ReportChart] = field(default_factory=list)


# 12. The finished report
@dataclass
class Report:
    ticker: str
    company_name: str
    generated_at: datetime
    # what the report is built from: market data only, or also uploaded files
    level: str
    sections: list[ReportSection]
    # one footnote per origin, with the source lines that were used
    footnotes: list[Citation]
    # parts that are missing, and why
    missing: list[str]
    # what the reader must know about the data
    notes: list[str]
    disclosures: list[str]
    # how many times the checks sent text back to the LLM
    rewrites: int


# 13. The order of the sections in the report. The LLM writes the summary last
#     (it needs everything), the reader gets it first.
REPORT_ORDER = ["summary", "overview", "industry", "financials", "peers", "estimates"]


#     The sentence for a section whose text did not pass the checks.
#     has_tables: the section still shows its tables (the overview has none)
def no_text(title: str, has_tables: bool = True) -> str:
    sentence = f"{title}: the text is not shown, because it did not pass the checks."
    if has_tables:
        sentence += " The numbers are in the tables."
    return sentence


# 13b. The note of the business overview: whose words the section repeats, from which
#      file, how we know that the file is this company's report, and what was checked.
#      The file name was typed by a user; it is shown to the reader here and never to
#      the LLM.
LINK_PROVEN = (
    "The file is taken as this company's report because numbers of the company were "
    "read from its pages and checked."
)
LINK_BY_USER = (
    "The file was linked to this company by a user of the organization. The app only "
    "checked that its first pages name the company, and it does not know which year "
    "the report is for."
)


def overview_note(overview) -> str:
    file = f'("{overview.filename}", uploaded on {show_day(overview.uploaded_at)})'
    if overview.period_end is None:
        start = f"This section repeats what the company says about itself in its annual report {file}. "
        link = LINK_BY_USER
    else:
        start = (
            "This section repeats what the company says about itself in its annual report "
            f"for the year ended {overview.period_end.isoformat()} {file}. "
        )
        link = LINK_PROVEN
    return (
        start + link + " Every word of the section was checked against the page it cites. "
        "It was not checked against any other source."
    )


# 13c. The note of the industry section: whose words it repeats, how the pages were
#      found, what was checked and what was not.
def industry_note(industry) -> str:
    about = industry.name
    if industry.country:
        about += f", {industry.country}"
    return (
        f"This section repeats what web pages say about the industry ({about}). It is "
        "not about this company alone. The pages were found by a web search on "
        f"{show_day(industry.searched_at)}, only on a fixed list of sites, and they are "
        "at most one year old; each footnote names the page and its date. Every word "
        "and every number of the section was checked against the sentence it cites. "
        "The app did not check whether the pages are right. What the pages say about "
        "the future, and their opinions, are left out. Two pages can give two "
        "different numbers for the same thing."
    )


# 14. What the report is built from
LEVEL_MARKET = "Market data only"
LEVEL_FILE = "Market data and the financial file uploaded by the organization"
LEVEL_ANNUAL_REPORT = "Market data and the annual report uploaded by the organization"
LEVEL_BOTH = "Market data, the uploaded financial file and the uploaded annual report"


#     Do the yearly numbers use a file of the organization? The shareholding table
#     alone does not: it changes no number of the report.
def numbers_from_files(summary: dict) -> bool:
    financials = summary["financials"]
    return financials.filename is not None or bool(financials.annual_report_sources)


def report_level(summary: dict) -> str:
    financials = summary["financials"]
    has_file = financials.filename is not None
    # numbers of the annual report, or its shareholding table
    has_annual_report = bool(financials.annual_report_sources) or bool(
        summary.get("shareholding")
    )
    if has_file and has_annual_report:
        return LEVEL_BOTH
    if has_file:
        return LEVEL_FILE
    if has_annual_report:
        return LEVEL_ANNUAL_REPORT
    return LEVEL_MARKET


# 15. The notes about the data: of the company itself, and of every peer in the table
TWO_BASES_NOTE = (
    "The key data, the yearly table and the estimates use the files uploaded by the "
    "organization. The peer table uses market data for every company, also for this one, "
    "so that all companies are measured the same way. The same ratio can therefore differ "
    "a little between them, for example P/E, EBITDA margin and debt to equity."
)


#     The ratios that both tables give for the company, as they are named in a sentence
TWO_BASES_ITEMS = [
    ("revenue growth", "revenue_growth_pct", "percent"),
    ("EBITDA margin", "ebitda_margin_pct", "percent"),
    ("net margin", "net_margin_pct", "percent"),
    ("ROE", "roe_pct", "percent"),
    ("debt to equity ratio", "debt_to_equity", "ratio"),
]


#     Which ratios differ, with both values. A real report (Infosys, 30 Dec 2026) gave a
#     revenue growth of 9.61% in its summary and of 9.27% two sentences later: the first
#     from the uploaded file, the second from the peer table. Both were right, and the
#     note above only said that ratios "can differ a little". Now the reader is shown
#     every pair. Only when both tables are for the same year: otherwise the numbers
#     differ because the years do.
def two_bases_differences(data: ReportData) -> str:
    years = data.summary["years"]
    own = data.comparison.company
    if not years or own.period_end != years[0].period_end:
        return ""
    newest = years[0]

    pairs = []
    for name, field_name, kind in TWO_BASES_ITEMS:
        from_files = getattr(newest, field_name)
        from_market = getattr(own, field_name)
        if from_files is None or from_market is None:
            continue
        # compared as numbers: 9.6 and 9.60 are one value. Every ratio is rounded to
        # two places when it is calculated, so a difference that small is not there.
        if from_files != from_market:
            pairs.append(
                f"{name} {cell(from_files, kind, None)} in the yearly table and "
                f"{cell(from_market, kind, None)} in the peer table"
            )
    if not pairs:
        return ""
    return (
        f"For {year_label(newest.period_end)} these ratios of the company differ between "
        "the two: " + "; ".join(pairs) + "."
    )


def data_notes(data: ReportData) -> list[str]:
    notes = list(data.summary["financials"].notes)
    # one report, two bases: say it, or two values of the same P/E look like a mistake
    if data.comparison is not None and numbers_from_files(data.summary):
        notes.append(TWO_BASES_NOTE)
        differences = two_bases_differences(data)
        if differences:
            notes.append(differences)
    if data.comparison is not None:
        for row in data.comparison.peers:
            for warning in row.warnings:
                notes.append(f"{row.name} ({row.ticker}): {warning}")
    return notes


# 16. The disclosures. Fixed text written by us: the LLM never writes or changes them.
#     has_overview: the report has a business overview written from the annual report
#     has_industry: the report has an industry section written from web pages
def build_disclosures(
    removed: int, has_overview: bool = False, has_industry: bool = False
) -> list[str]:
    disclosures = [
        "This report was produced by software. It is not investment advice. It gives no "
        "buy, sell or hold opinion and no price target.",
        "This is not a research report issued by a registered research analyst or "
        "investment adviser.",
        "Every number in the tables was taken or calculated by program code from the "
        "sources named with each table.",
        "The text was written by an AI language model from numbered source lines and then "
        "checked by program code: every number, every comparison, and the name of the item, "
        "the company and the year it is given for had to match the source line it cites. "
        f"Paragraphs that did not pass were removed ({removed} in this report). "
        "The text can still contain mistakes: read it together with the tables.",
        "The estimates are arithmetic on past numbers. They are not forecasts and can be "
        "far from what will happen.",
        "Market data can be late, incomplete or wrong. Uploaded files are used as the "
        "organization provided them. The footnotes name the source and the fetch time "
        "of every number used in the text.",
    ]
    if has_overview:
        disclosures.append(
            "The business overview is written from the company's own annual report, as "
            "uploaded by the organization. It says what the company says about itself: "
            "that can be incomplete or one-sided, and nobody checked it against other sources."
        )
    if has_industry:
        disclosures.append(
            "The industry section is written from web pages of other publishers, found "
            "by a web search. A web page can be wrong, out of date or one-sided. The app "
            "checked that the section says what the pages print; it did not check the "
            "pages themselves."
        )
    return disclosures


# 17. Build the report of one company for one user.
#     Errors that stop the report are not caught here; the route turns them into an answer:
#     an unknown ticker, market data that is down, an LLM error, a used-up budget.
def build_report(db: Session, user: User, ticker: str) -> Report:
    # 17a. The data, only of the user's own organization
    data = gather_report_data(db, ticker, user.organization_id)
    add_overview(db, user, data)
    add_industry(db, user, data)
    company = data.summary["company"]

    # 17b. The source lines, then the text: written by the LLM, checked by code
    material = report_material_service.build_material(
        data.summary, data.comparison, data.estimates, data.overview, data.industry
    )
    state = report_graph.run_report_graph(db, user, material)

    # 17c. The texts in the order of the report, so the first footnote is number 1
    texts = {}
    for key in REPORT_ORDER:
        if key in state["texts"]:
            texts[key] = state["texts"][key]

    # 17d. Source tags like [S12] become footnote marks like [1]
    sources = []
    for group in material.values():
        sources += group
    shown, footnotes = report_citation_service.number_citations(texts, sources)

    # 17e. The tables of every section
    tables = {
        "summary": [key_data_table(data.summary)],
        "overview": [],
        "industry": [],
        "financials": [yearly_table(data.summary)],
        "peers": [],
        "estimates": [],
    }
    if data.comparison is not None:
        tables["peers"] = [peer_table(data.comparison, has_two_currencies(data.summary))]
    if data.estimates is not None:
        tables["estimates"] = all_estimate_tables(data.estimates)
    #     who holds the shares, when the annual report was read for it
    holding = shareholding_table(data.summary)
    if holding is not None:
        tables["summary"].append(holding)

    #      The charts: the yearly numbers once more, as pictures. They repeat the
    #      yearly table, so no sentence of the report is written about them.
    charts = {"financials": report_chart_service.yearly_charts(data.summary)}

    # 17f. Put the sections together. A section without text and without a table is
    #      left out; "missing" already says why (see section 4).
    sections = []
    shown_keys = []  # the keys of the sections that are in the report
    missing = list(data.missing)
    removed_total = 0
    for key in REPORT_ORDER:
        title = report_graph.section_by_key(key).title
        text = shown.get(key, "")
        removed = state["removed"].get(key, 0)
        removed_total += removed
        # a section the LLM was asked for, but whose text did not survive the checks
        if not text and key in texts:
            missing.append(no_text(title, bool(tables[key])))
        if not text and not tables[key]:
            continue
        # the overview and the industry section say whose words they repeat
        note = ""
        if key == "overview":
            note = overview_note(data.overview)
        if key == "industry":
            note = industry_note(data.industry)
        sections.append(
            ReportSection(
                key=key, title=title, text=text, tables=tables[key],
                removed_paragraphs=removed, note=note, charts=charts.get(key, []),
            )
        )
        shown_keys.append(key)

    return Report(
        ticker=company.ticker,
        company_name=company.name,
        generated_at=datetime.now(timezone.utc),
        level=report_level(data.summary),
        sections=sections,
        footnotes=footnotes,
        missing=missing,
        notes=data_notes(data),
        disclosures=build_disclosures(
            removed_total,
            has_overview="overview" in shown_keys,
            has_industry="industry" in shown_keys,
        ),
        rewrites=state["rewrites"],
    )


# ---------------------------------------------------------------------------
# Saving a report and building it in the background.
# A report takes about a minute. The request is answered at once with a
# "pending" report; the report is built afterwards and its status changes.
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)

# 18. The background job has no request, so it opens its own database session.
#     It is a variable so that the tests can point it at the test database.
open_session = SessionLocal


# 19. Turn a finished report into plain data that can be saved as JSON
def report_to_dict(report: Report) -> dict:
    # asdict turns the report and everything inside it (sections, tables, footnotes)
    # into dicts and lists
    content = asdict(report)
    # a date cannot be saved as JSON; text can
    content["generated_at"] = report.generated_at.isoformat()
    return content


# 19b. Errors that stop a new report or a delete. The messages are safe to show.
class ReportLimitError(Exception):
    pass


class ReportPermissionError(Exception):
    pass


class ReportBusyError(Exception):
    pass


# 19c. BEFORE a new report: has the organization a report left for today?
#      The day starts at midnight UTC, as for the web searches. Every report that was
#      asked for today counts, also one that failed or was deleted afterwards.
def check_daily_limit(db: Session, user: User) -> None:
    count = report_repository.count_since(db, user.organization_id, start_of_today())
    if count >= settings.report_daily_limit:
        raise ReportLimitError("The daily report limit is used up")


# 20. Ask for a report. Returns the saved report and whether it is a new one.
#     An unknown ticker, market data that is down, a used-up daily limit or a used-up
#     budget stops here, before anything is saved.
def start_report(db: Session, user: User, ticker: str) -> tuple[SavedReport, bool]:
    company = company_service.get_company(db, ticker)

    # 20a. A report of this company is already on its way: give that one back.
    #      A second click must not pay for a second report.
    unfinished = report_repository.get_unfinished(db, user.organization_id, company.id)
    if unfinished is not None:
        return unfinished, False

    # 20b. The organization has used up its reports for today
    check_daily_limit(db, user)

    # 20c. No money left for the LLM: say so now, not a minute later
    usage_service.check_budget(db)

    # 20d. A new report that waits to be built
    saved = report_repository.create_report(
        db, user.organization_id, company.id, user.id, company.ticker
    )
    db.commit()
    return saved, True


# 21. Helper: the report could not be built. The message is written for the user.
def fail_report(db: Session, saved: SavedReport, message: str) -> None:
    # throw away what the failed work left in the session, then save the reason
    db.rollback()
    report_repository.mark_failed(db, saved, message)
    db.commit()


# 22. Build a saved report. Runs in the background, after the request was answered.
#     Whatever happens, the report ends as "done" or "failed", never stuck in "running".
def run_report(report_id: int) -> None:
    db = open_session()
    try:
        saved = report_repository.get_report_for_job(db, report_id)
        if saved is None:
            return
        user = user_repository.get_user_by_id(db, saved.created_by)
        if user is None:
            fail_report(db, saved, "The user who asked for this report no longer exists.")
            return

        report_repository.mark_running(db, saved)
        db.commit()

        try:
            report = build_report(db, user, saved.ticker)
        except BudgetExceededError:
            fail_report(db, saved, "The AI budget is used up, so the report could not be written.")
            return
        except LLMError:
            fail_report(db, saved, "The AI service is not available. Please try again later.")
            return
        except MarketDataError:
            fail_report(db, saved, "Market data is unavailable right now. Please try again later.")
            return
        except Exception:
            # anything else: log the details, show the user a general message
            logger.exception("report %s could not be built", report_id)
            fail_report(db, saved, "The report could not be built.")
            return

        report_repository.mark_done(db, saved, report_to_dict(report))
        db.commit()
    finally:
        db.close()


# 23. One report of the user's organization, or None
def get_report(db: Session, user: User, report_id: int) -> SavedReport | None:
    return report_repository.get_report(db, user.organization_id, report_id)


# 24. The reports of the user's organization, newest first
def list_reports(db: Session, user: User) -> list[SavedReport]:
    return report_repository.list_reports(db, user.organization_id)


# 24b. Delete one report of the user's organization.
#      Returns False when the organization has no such report.
def delete_report(db: Session, user: User, report_id: int) -> bool:
    # only inside the user's own organization
    saved = report_repository.get_report(db, user.organization_id, report_id)
    if saved is None:
        return False

    # only the person who asked for it, or an admin of the organization
    if saved.created_by != user.id and user.role != "admin":
        raise ReportPermissionError("Only the person who asked for the report or an admin can delete it")

    # not while the background job works on it: the job would save its text
    # into a report that was deleted
    if saved.status in (STATUS_PENDING, STATUS_RUNNING):
        raise ReportBusyError("The report is still being built. Please try again in a few minutes.")

    report_repository.mark_deleted(db, saved)
    db.commit()
    logger.info("report deleted", extra={"data": {"report_id": report_id}})
    return True


# 25. Called once when the server starts.
#     The background job lives inside the server. If the server stopped while a report
#     was being built, the job is gone but the report still says "running".
#     Such a report is marked as failed, so the user can ask for it again.
def fail_interrupted_reports() -> int:
    db = open_session()
    try:
        reports = report_repository.list_unfinished(db)
        for saved in reports:
            report_repository.mark_failed(
                db, saved, "The server stopped while the report was being built. Please ask again."
            )
        db.commit()
        return len(reports)
    finally:
        db.close()
