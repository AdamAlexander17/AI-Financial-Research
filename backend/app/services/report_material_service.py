# This file turns the numbers of our own services into "sources" for the report writer.
# One source is one line with one fact. The LLM may only use numbers from these lines,
# and report_check_service checks that it did.

# 1. Imports
from datetime import date, datetime, timezone

from app.services.company_service import rate_origin_text, rate_pair_text
from app.services.financial_math_service import money
from app.services.report_check_service import WEB_START, Source


# 2. The groups of sources. Every section of the report gets only the groups it needs.
KEY_DATA = "key_data"
FINANCIALS = "financials"
PEERS = "peers"
ESTIMATES = "estimates"
#    the pieces of text from the company's annual report (see section 16)
OVERVIEW = "overview"
#    sentences of web pages about the industry of the company (see section 17)
INDUSTRY = "industry"

#    The start of the line about peers that had no data. It gives the reason itself
#    ("so"), see add_peer_facts.
PEERS_WITHOUT_DATA = "These peers had no data, so they are not in the table: "

#    The LLM is shown this many years. The tables of the report show all years.
REPORT_YEARS = 4


# 3. Add one source to a group.
#    material is a dict: group name -> list of sources.
#    The tag number runs through all groups, so one tag is one source in the whole report.
#    item and who say what the line is about (see Source); both may stay empty.
#    untrusted: the text was copied from an uploaded document, not written by our code.
def add_source(
    material: dict, group: str, text: str, origin: str, item: str = "", who: str = "",
    names: tuple = (), untrusted: bool = False,
) -> None:
    number = 1
    for sources in material.values():
        number += len(sources)

    if group not in material:
        material[group] = []
    material[group].append(Source(f"S{number}", text, origin, item, who, names, untrusted))


# 4. Write a value with its unit.
#    named: also write the currency behind a money amount or a price. It is used when
#    one report holds amounts in two currencies (Infosys: statements in USD, share price
#    in INR). A real report read "market cap is 439,213.07 crore" and one sentence later
#    "revenue was 20,158.00 million": rupees and dollars, and nothing said which is which.
#    With one currency it is said once in the report, not behind every number.
def show(value, kind: str, currency: str | None, named: bool = False) -> str:
    if kind == "percent":
        return f"{value}%"
    if kind == "days":
        return f"{value} days"
    if kind == "money":
        text = money(value, currency)
    elif kind == "price":
        text = f"{value:,.2f}"
    else:
        return f"{value}"
    if named and currency:
        text += f" {currency}"
    return text


# 5. Add one fact, but only when there is a value.
#    A missing number gets no line, so the LLM has nothing to write about it.
def add_fact(
    material: dict,
    group: str,
    label: str,
    value,
    kind: str,
    currency: str | None,
    origin: str,
    item: str = "",
    who: str = "",
    named: bool = False,
) -> None:
    if value is None:
        return
    add_source(
        material, group, f"{label}: {show(value, kind, currency, named)}", origin, item, who
    )


# 6. The name of a year in the report: both forms, so the LLM may write either
def year_label(period_end: date) -> str:
    return f"FY{period_end.year} (year ended {period_end})"


# 7. Write a time in UTC, so it reads the same on every server
def show_time(value: datetime | None) -> str:
    if value is None:
        return "time not known"
    return f"{value.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC"


#    The day only, also in UTC
def show_day(value: datetime | None) -> str:
    if value is None:
        return "day not known"
    return f"{value.astimezone(timezone.utc):%Y-%m-%d}"


#    Does this report hold amounts in more than one currency? Then every money amount
#    and every price is written with its currency (see "named" in section 4).
def has_two_currencies(summary: dict) -> bool:
    company = summary["company"]
    statement_currency = summary.get("statement_currency") or company.currency
    market_cap_currency = summary["valuation"].market_cap_currency or company.currency
    return statement_currency != company.currency or market_cap_currency != company.currency


# 8. The facts about the company and its share price
def add_company_facts(material: dict, summary: dict) -> None:
    company = summary["company"]
    valuation = summary["valuation"]
    financials = summary["financials"]
    currency = company.currency
    origin = f"{company.source}, fetched at {show_time(company.fetched_at)}"
    named = has_two_currencies(summary)

    # 8a. Who the company is, and the currency of every money amount in the report.
    #     When the statements are in another currency than the share price, both are named.
    #     A share priced in pence has its market cap in pounds: then all three are named.
    currency_text = f"currency: {currency}"
    statement_currency = summary.get("statement_currency") or currency
    market_cap_currency = valuation.market_cap_currency or currency
    if market_cap_currency != currency:
        currency_text = (
            f"currency of the share price: {currency}, "
            f"currency of the market cap: {market_cap_currency}, "
            f"currency of the financial statements: {statement_currency}"
        )
    elif statement_currency != currency:
        currency_text = (
            f"currency of the share price and the market cap: {currency}, "
            f"currency of the financial statements: {statement_currency}"
        )
    add_source(
        material,
        KEY_DATA,
        f"Company: {company.name} ({company.ticker}), sector: {company.sector}, "
        f"industry: {company.industry}, {currency_text}",
        origin,
        # the proper names of this line: the word checks must not read them as words
        # ("Peak Resorts Limited", "Home Improvement Retail")
        names=tuple(name for name in (company.name, company.sector, company.industry) if name),
    )

    # 8b. The share price with its day, the 52 week range and the market cap
    if company.price is not None and company.price_time is not None:
        day = show_day(company.price_time)
        price = show(company.price, "price", currency)
        add_source(
            material, KEY_DATA, f"Share price on {day}: {price} {currency}", origin, "share_price"
        )
    add_fact(
        material, KEY_DATA, "52 week high", company.week52_high, "price", currency, origin,
        "week52_high", named=named,
    )
    add_fact(
        material, KEY_DATA, "52 week low", company.week52_low, "price", currency, origin,
        "week52_low", named=named,
    )
    add_fact(
        material, KEY_DATA, "Market cap", valuation.market_cap, "money", market_cap_currency,
        origin, "market_cap", named=named,
    )

    #     Statements in another currency than the share price: the EPS was converted
    #     before it was divided into the price. The line says in which currency the EPS
    #     is and at which rate; the footnote says where the rate comes from.
    rate = summary.get("exchange_rate")
    converted = ""
    rate_origin = ""
    if rate is not None:
        converted = f" {rate.from_currency}, converted at {rate_pair_text(rate)}"
        rate_origin = f". Exchange rate: {rate_origin_text(rate)}"

    # 8c. P/E on the last full year. The price and the profit have different sources.
    if valuation.pe is not None:
        eps = show(valuation.eps, "price", currency)
        add_source(
            material,
            KEY_DATA,
            f"P/E on the EPS of {year_label(valuation.eps_period_end)}: {valuation.pe} "
            f"(EPS {eps}{converted})",
            f"Price: {origin}. Profit: {financials.source}{rate_origin}",
            "pe",
        )

    # 8d. P/E on the last four quarters
    if valuation.trailing_pe is not None:
        eps = show(valuation.trailing_eps, "price", currency)
        add_source(
            material,
            KEY_DATA,
            f"Trailing P/E on the EPS of the 12 months ended {valuation.trailing_period_end}: "
            f"{valuation.trailing_pe} (EPS {eps}{converted})",
            f"Price: {origin}. Quarters: {valuation.trailing_source}{rate_origin}",
            "trailing_pe",
        )


# 9. The yearly items of the report: label, field of the year, kind of value
YEAR_ITEMS = [
    ("Revenue", "revenue", "money"),
    ("EBITDA", "ebitda", "money"),
    ("Net income", "net_income", "money"),
    ("Free cash flow", "free_cash_flow", "money"),
    ("Revenue growth", "revenue_growth_pct", "percent"),
    ("EBITDA margin", "ebitda_margin_pct", "percent"),
    ("Net margin", "net_margin_pct", "percent"),
    ("ROE", "roe_pct", "percent"),
    ("ROCE on reported profit", "roce_pct", "percent"),
    ("ROCE before exceptional items", "roce_before_exceptional_pct", "percent"),
    ("Return on assets", "roa_pct", "percent"),
    ("Debt to equity ratio", "debt_to_equity", "ratio"),
    ("Debtor days", "debtor_days", "days"),
    ("Inventory days", "inventory_days", "days"),
    ("Days payable", "days_payable", "days"),
    ("Cash conversion cycle", "cash_conversion_cycle", "days"),
    ("Working capital days", "working_capital_days", "days"),
]

#    The ratios of a bank. They are empty for every other company, and for a bank
#    until its annual report was read. We do not calculate them: the bank prints them.
BANK_YEAR_ITEMS = [
    ("Gross NPA ratio", "gross_npa_pct", "percent"),
    ("Net NPA ratio", "net_npa_pct", "percent"),
    ("Provision coverage ratio", "provision_coverage_pct", "percent"),
    ("Net interest margin", "net_interest_margin_pct", "percent"),
    ("Capital adequacy ratio", "capital_adequacy_pct", "percent"),
    ("Cost to income ratio", "cost_to_income_pct", "percent"),
]
YEAR_ITEMS += BANK_YEAR_ITEMS
BANK_FIELDS = {field for label, field, kind in BANK_YEAR_ITEMS}


# 9b. Did a number of the annual report go into the calculated yearly numbers?
#     The ratios of a bank did not: they are shown as printed and have their own origin.
#     Trade payables or exceptional items did: days payable and ROCE are built on them.
def annual_report_in_calculations(summary: dict) -> bool:
    if not summary["financials"].annual_report_sources:
        return False
    pages = summary.get("annual_report_pages")
    # a summary without the page list: we cannot tell, so the annual report is named
    if pages is None:
        return True
    for item, period_end in pages:
        if item not in BANK_FIELDS:
            return True
    return False


#     Where the yearly numbers come from
def year_origin(summary: dict) -> str:
    company = summary["company"]
    financials = summary["financials"]
    origin = f"Calculated by this app from: {financials.source}"
    if annual_report_in_calculations(summary):
        origin += " and the uploaded annual report"
    if financials.filled_from_market:
        origin += f", gaps filled from {company.source}"
    return origin


# 9c. Where a ratio of a bank comes from. It is printed in the annual report, so the
#     footnote names the page and does not say "calculated".
def printed_origin(summary: dict, field: str, period_end: date) -> str:
    page = summary.get("annual_report_pages", {}).get((field, period_end))
    if page is None:
        return "Uploaded annual report of the bank, as printed"
    return f"Uploaded annual report of the bank, page {page}, as printed"


#     One sentence for the note under the yearly table. Empty when no year has a bank ratio.
#     It names the bank rows the table shows: a row without a number in any year is
#     left out of the table, so the note does not name it either.
def bank_ratio_note(summary: dict) -> str:
    shown = []
    for label, field, kind in BANK_YEAR_ITEMS:
        if any(getattr(year, field) is not None for year in summary["years"]):
            shown.append(label)
    if not shown:
        return ""
    if len(shown) == 1:
        return (
            f" The row {shown[0]} is printed in the uploaded annual report of the bank; "
            "this app did not calculate it."
        )
    return (
        f" The rows from {shown[0]} to {shown[-1]} are printed "
        "in the uploaded annual report of the bank; this app did not calculate them."
    )


# 10. The yearly facts of the newest years
def add_year_facts(material: dict, summary: dict) -> None:
    company = summary["company"]
    financials = summary["financials"]

    # 10a. Where the yearly numbers come from
    origin = year_origin(summary)
    named = has_two_currencies(summary)

    # 10b. One line for every item of every year. The years come newest first.
    for year in summary["years"][:REPORT_YEARS]:
        for label, field, kind in YEAR_ITEMS:
            # getattr reads a field by its name: getattr(year, "revenue") is year.revenue
            value = getattr(year, field)
            # a ratio of a bank is printed in its annual report, not calculated by us
            line_origin = origin
            if field in BANK_FIELDS:
                line_origin = printed_origin(summary, field, year.period_end)
            add_fact(
                material,
                FINANCIALS,
                f"{label}, {year_label(year.period_end)}",
                value,
                kind,
                # statement amounts are in the currency of the statements
                summary.get("statement_currency") or company.currency,
                line_origin,
                # the field name is also the name of the item for the name check
                field,
                named=named,
            )

    # 10c. The notes of the summary. Our own code wrote them, never text from a file.
    for note in financials.notes:
        add_source(material, FINANCIALS, f"Note: {note}", "Note written by this app")


# 11. The items of one line of the peer table: label, field of the row, kind of value
PEER_ITEMS = [
    ("Market cap", "market_cap", "money"),
    ("P/E", "pe", "ratio"),
    ("Revenue growth", "revenue_growth_pct", "percent"),
    ("EBITDA margin", "ebitda_margin_pct", "percent"),
    ("Net margin", "net_margin_pct", "percent"),
    ("ROE", "roe_pct", "percent"),
    ("Debt to equity ratio", "debt_to_equity", "ratio"),
]


#     The origin of everything our code works out from the peer table:
#     the median, the comparisons and the order
PEER_TABLE_ORIGIN = "Calculated by this app from the peers in the table"


# 12. The facts of the peer comparison: the company, every peer and the peer median
#     Do the amounts of the peer lines name their currency? Yes when the rows are in
#     different currencies. And yes when the report itself holds two currencies
#     ("two_currencies"): a market cap in rupees then stands in one text with a revenue
#     in dollars. A real report of Infosys showed that.
def peer_amounts_named(comparison, two_currencies: bool) -> bool:
    rows = [comparison.company] + comparison.peers
    return two_currencies or len({row.currency for row in rows}) > 1


def add_peer_facts(material: dict, comparison, two_currencies: bool = False) -> None:
    # 12a. No peers: no lines, so the report has no text about peers
    if not comparison.peers:
        return

    # 12b. How the peers were chosen and what the table is built from.
    #      Written as a full sentence: "chosen by: auto" was once read as the auto industry.
    if comparison.chosen_by == "user":
        chosen = "The peers were chosen by the user."
    else:
        chosen = (
            "The peers were chosen automatically by this app "
            f"(method: {comparison.method})."
        )
    add_source(material, PEERS, f"{chosen} {comparison.basis}", "This app")

    # 12c. One line for every item of the company and of every peer.
    #      The market caps are not converted into one currency. When the rows are in
    #      different currencies, every market cap is written with its own.
    rows = [comparison.company] + comparison.peers
    named = peer_amounts_named(comparison, two_currencies)
    for row in rows:
        whose = f"{row.name} ({row.ticker})"
        if row.period_end is not None:
            whose += f", {year_label(row.period_end)}"
        # a peer's numbers must be named with the peer; the company's own need no name
        owner = ""
        if row is not comparison.company:
            owner = row.name
        # the day of the price, not the minute: every peer was priced a few seconds
        # apart, and each minute would become a footnote of its own
        origin = (
            f"Price: {row.source}, on {show_day(row.price_time)}. "
            f"Yearly numbers: {row.financials_source}"
        )
        for label, field, kind in PEER_ITEMS:
            line_origin = origin
            # a P/E on a converted EPS: the footnote names the rate that was used
            if field == "pe" and row.exchange_rate is not None:
                line_origin = f"{origin}. Exchange rate: {rate_origin_text(row.exchange_rate)}"
            # a growth turned into the currency of the share price (peer_service 8b)
            if field == "revenue_growth_pct" and row.growth_rate_source is not None:
                line_origin = (
                    f"{origin}. Average exchange rates of the two years: "
                    f"{row.growth_rate_source}"
                )
            add_fact(
                material, PEERS, f"{label}, {whose}", getattr(row, field), kind, row.currency,
                line_origin, field, owner, named=named,
            )

    # 12c-2. What the reader must know about the data of one company in the table,
    #        for example why it has no P/E. Written by our own code.
    for row in [comparison.company] + comparison.peers:
        for warning in row.warnings:
            add_source(
                material, PEERS, f"Note about {row.name} ({row.ticker}): {warning}", "This app"
            )

    # 12d. The peer median. It has no market cap, so that item is skipped.
    for label, field, kind in PEER_ITEMS:
        if field == "market_cap":
            continue
        add_fact(
            material,
            PEERS,
            f"Peer median, {label}",
            getattr(comparison.median, field),
            kind,
            None,
            PEER_TABLE_ORIGIN,
            field,
            "median",
        )

    # 12e. Peers that had no data are named, so the reader knows the table is not complete.
    #      The line gives the reason with "so": then the LLM may say "was left out
    #      because it had no data". Without it a real draft was sent back for that
    #      "because" (Jamna Auto, 30 Dec 2026), although it is what our own code does.
    if comparison.skipped:
        add_source(
            material,
            PEERS,
            PEERS_WITHOUT_DATA + ", ".join(comparison.skipped),
            "This app",
        )


# 13. One set of estimates with its grid. There can be two sets: one on the company's
#     own history and one on the growth of the peers. set_name tells them apart.
#     rate: the exchange rate the EPS was converted with for the grid, or None
#     named: write the currency behind revenue, net income and EPS (see section 4);
#     set when the statements are in another currency than the share price
def add_estimate_set(
    material: dict, set_name: str, estimates, grid, currency: str | None, origin: str,
    rate=None, named: bool = False,
) -> None:
    # 13a. What the set is: the year, the method and that it is an estimate
    year = year_label(estimates.period_end)
    add_source(
        material,
        ESTIMATES,
        f"{set_name} for {year}, based on {year_label(estimates.based_on_period_end)}. "
        f"Method: {estimates.method}. These are estimates, not facts.",
        origin,
    )

    # 13b. Bear, base and bull: the two assumptions and the numbers they give
    for scenario in estimates.scenarios:
        case = f"{set_name}, {scenario.name} case, {year}"
        # label, value, kind of value, name of the item for the name check
        lines = [
            ("assumed revenue growth", scenario.revenue_growth_pct, "percent", "revenue_growth_pct"),
            ("assumed net margin", scenario.net_margin_pct, "percent", "net_margin_pct"),
            ("revenue", scenario.revenue, "money", "revenue"),
            ("net income", scenario.net_income, "money", "net_income"),
            ("EPS", scenario.eps, "price", "eps"),
        ]
        for label, value, kind, item in lines:
            add_fact(
                material, ESTIMATES, f"{case}, {label}", value, kind, currency, origin, item,
                named=named,
            )

    # 13c. The grid: the estimated EPS multiplied by a P/E. Arithmetic, not a price target.
    #      With two currencies the line says that the EPS was converted, at which rate,
    #      and in which currency the result is.
    converted = ""
    grid_origin = origin
    if rate is not None:
        converted = (
            f", in {rate.to_currency} after the EPS was converted at {rate_pair_text(rate)}"
        )
        grid_origin = f"{origin}. Exchange rate: {rate_origin_text(rate)}"
    for row in grid:
        for cell in row.cells:
            add_fact(
                material,
                ESTIMATES,
                f"{set_name}, {row.scenario} case, EPS multiplied by the {cell.label} "
                f"of {cell.pe}{converted}",
                cell.implied_price,
                "price",
                currency,
                grid_origin,
            )


# 14. The facts of the estimates and the valuation grid
def add_estimate_facts(material: dict, report) -> None:
    # 14a. Not enough history: no lines, so the LLM cannot make its own estimate
    if not report.estimates.scenarios:
        return

    # 14b. The first set: on the company's own history
    origin = (
        f"Calculated by this app. History: {report.history_source}. "
        f"Price: {report.source}, fetched at {show_time(report.fetched_at)}"
    )
    #      revenue, net income and EPS are in the currency of the statements; when
    #      that is not the currency of the share price, every amount names its currency
    named = report.price_currency is not None and report.currency != report.price_currency
    add_estimate_set(
        material, "Estimate", report.estimates, report.grid, report.currency, origin,
        report.exchange_rate, named,
    )

    # 14c. The second set, when there is one: on the growth of the peers
    peer_estimates = report.peer_estimates
    if peer_estimates is not None and peer_estimates.scenarios:
        peer_origin = (
            f"{origin}. Peer growth: {report.source}, "
            f"{report.peer_uploads_used} peers from a file uploaded by this organization"
        )
        add_estimate_set(
            material,
            "Peer-based estimate",
            peer_estimates,
            report.peer_grid,
            report.currency,
            peer_origin,
            report.exchange_rate,
            named,
        )

    # 14d. The note that goes out with every grid (and the extra one for a lender)
    add_source(material, ESTIMATES, f"Note: {report.note}", "Note written by this app")


# 14b. Words for a comparison. Code chooses them, so the LLM does not have to
#      work out which of two numbers is the larger one.
def compare_words(value, other) -> str:
    if value > other:
        return "above"
    if value < other:
        return "below"
    return "equal to"


def change_words(new, old) -> str:
    if new > old:
        return "rose"
    if new < old:
        return "fell"
    return "did not change"


#      The comparison lines below carry the same origin as the numbers they compare.
#      A footnote of the report is one origin, so "rose from A to B" and the numbers
#      A and B end up under one footnote and not under two.


# 14c. How every yearly item changed from one year to the next
def add_year_changes(material: dict, summary: dict) -> None:
    currency = summary.get("statement_currency") or summary["company"].currency
    #  two currencies in one report: every amount names its currency (see section 4)
    named = has_two_currencies(summary)
    years = summary["years"][:REPORT_YEARS]
    origin = year_origin(summary)

    # the years come newest first: years[0] is compared with years[1], and so on
    for index in range(len(years) - 1):
        newer = years[index]
        older = years[index + 1]
        for label, field, kind in YEAR_ITEMS:
            new = getattr(newer, field)
            old = getattr(older, field)
            if new is None or old is None:
                continue
            # both years of a bank ratio stand in the same printed row
            line_origin = origin
            if field in BANK_FIELDS:
                line_origin = printed_origin(summary, field, newer.period_end)
            add_source(
                material,
                FINANCIALS,
                f"Change: {label} {change_words(new, old)} from "
                f"{show(old, kind, currency, named)} "
                f"in {year_label(older.period_end)} to {show(new, kind, currency, named)} "
                f"in {year_label(newer.period_end)}",
                line_origin,
                field,
            )


# 14d. How the company stands against its peers: against the median, against every
#      single peer, and all of them in order
def add_peer_comparisons(material: dict, comparison, two_currencies: bool = False) -> None:
    if not comparison.peers:
        return

    #  the same rule as for the peer lines themselves (see peer_amounts_named)
    named = peer_amounts_named(comparison, two_currencies)
    company = comparison.company
    everyone = [company] + comparison.peers
    origin = PEER_TABLE_ORIGIN
    for label, field, kind in PEER_ITEMS:
        # the company against the peer median (the median has no market cap)
        own = getattr(company, field)
        own_text = f"{label} of {company.name}, {show(own, kind, company.currency, named)},"
        median = getattr(comparison.median, field, None)
        if own is not None and median is not None:
            add_source(
                material,
                PEERS,
                f"Comparison: {own_text} is {compare_words(own, median)} "
                f"the peer median of {show(median, kind, None)}",
                origin,
                field,
                "median",
            )

        # the company against every single peer
        for peer in comparison.peers:
            other = getattr(peer, field)
            if own is None or other is None:
                continue
            add_source(
                material,
                PEERS,
                f"Comparison: {own_text} is {compare_words(own, other)} "
                f"that of {peer.name}, {show(other, kind, peer.currency, named)}",
                origin,
                field,
                peer.name,
            )

        # all companies in order, highest first; companies without the number are left out
        rows = []
        for row in everyone:
            if getattr(row, field) is not None:
                rows.append(row)
        if len(rows) < 2:
            continue
        # sorted puts the rows in order; "key" says which number to sort by
        rows = sorted(rows, key=lambda row: getattr(row, field), reverse=True)
        parts = []
        for row in rows:
            parts.append(f"{row.name} {show(getattr(row, field), kind, row.currency, named)}")
        # "; " between the companies: a company name can hold a comma
        add_source(
            material, PEERS, f"Order by {label}, highest first: " + "; ".join(parts), origin, field
        )


# 15. All sources of one report.
#     The peers and the estimates may be missing (None) when their service failed:
#     the report is then written without those sections. The same goes for the
#     overview (the pieces of text from the company's annual report) and for the
#     industry (sentences of web pages).
def build_material(
    summary: dict, comparison=None, report=None, overview=None, industry=None
) -> dict:
    material = {}
    add_company_facts(material, summary)
    add_year_facts(material, summary)
    add_year_changes(material, summary)
    if comparison is not None:
        two_currencies = has_two_currencies(summary)
        add_peer_facts(material, comparison, two_currencies)
        add_peer_comparisons(material, comparison, two_currencies)
    if report is not None:
        add_estimate_facts(material, report)
    if overview is not None:
        add_overview_facts(material, summary, overview)
    if industry is not None:
        add_industry_facts(material, summary, industry)
    return material


# 16. The sources of the business overview: pieces of text from the company's own
#     annual report (found by report_overview_service).
#     Every piece starts with these words. They say what the piece is, and they make
#     sure that a piece can never look like a line of our own code: a line that starts
#     with "Change:", "Comparison:" or "Order by" backs a comparing word, and copied
#     text must not be able to do that. The words hold no digit: a number in a source
#     is a number the LLM may write.
PIECE_START = "Annual report text: "


#     Where a piece comes from, shown in the footnote of the report: the file and the
#     page. The file name was typed by a user. It is shown to the reader only; the LLM
#     never sees an origin.
def piece_origin(overview, piece) -> str:
    place = f"PDF page {piece.page_number}"
    if piece.printed_page:
        place += f" (printed page {piece.printed_page})"
    return (
        f'Annual report uploaded by the organization ("{overview.filename}", '
        f"uploaded on {show_day(overview.uploaded_at)}), {place}"
    )


def add_overview_facts(material: dict, summary: dict, overview) -> None:
    # 16a. No pieces: no lines, so the report has no overview
    if not overview.pieces:
        return
    company = summary["company"]

    # 16b. Who the company is. This line is written by our code; its name is a known
    #      name for the word checks.
    add_source(
        material,
        OVERVIEW,
        f"Company: {company.name} ({company.ticker})",
        f"{company.source}, fetched at {show_time(company.fetched_at)}",
        names=(company.name,),
    )

    # 16c. One source for every piece. Copied text is untrusted.
    for piece in overview.pieces:
        add_source(
            material,
            OVERVIEW,
            PIECE_START + piece.text,
            piece_origin(overview, piece),
            untrusted=True,
        )


# 17. The sources of the industry section: sentences of web pages about the industry
#     of the company (found by report_industry_service).
#     Every sentence is a source of its own, so a sentence of the report repeats one
#     sentence of one page. Like a piece of an annual report it starts with fixed
#     words that hold no digit and cannot be taken for a line of our own code:
#     WEB_START ("Web page text: "). The check that compares a written sentence with
#     its source needs these words too, so they are defined in report_check_service.


#     Where a sentence comes from, shown in the footnote of the report: the page, its
#     link and its date. The title and the link come from the web. They are shown to
#     the reader only; the LLM never sees an origin.
def page_origin(industry, piece) -> str:
    return (
        f'Web page "{piece.title}" ({piece.url}), published or last updated on '
        f"{piece.published.isoformat()} as the search service states it. Found by "
        f"{industry.source} on {show_day(industry.searched_at)}. Not checked by this app."
    )


def add_industry_facts(material: dict, summary: dict, industry) -> None:
    # 17a. No sentences: no lines, so the report has no industry section
    if not industry.pieces:
        return
    company = summary["company"]

    # 17b. Which industry the section is about. This line is written by our code.
    #      Only the name of the company is a known name for the word checks. The
    #      industry and the country are not: in this section a word is never free
    #      because it is a name (see check_grounded, names_free). Otherwise "India"
    #      could be written into a sentence about the whole world.
    line = f"Company: {company.name} ({company.ticker}), industry: {industry.name}"
    if industry.country:
        line += f", country: {industry.country}"
    add_source(
        material,
        INDUSTRY,
        line,
        f"{company.source}, fetched at {show_time(company.fetched_at)}",
        names=(company.name,),
    )

    # 17c. One source for every sentence. Text from the web is untrusted.
    for piece in industry.pieces:
        add_source(
            material,
            INDUSTRY,
            WEB_START + piece.text,
            page_origin(industry, piece),
            untrusted=True,
        )
