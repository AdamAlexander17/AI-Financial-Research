# 1. Imports
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.financial_math_service import round_two_places


# 2. The ratios of one company for one year
@dataclass
class YearRatios:
    period_end: date
    revenue: Decimal | None
    ebitda: Decimal | None
    net_income: Decimal | None
    free_cash_flow: Decimal | None
    revenue_growth_pct: Decimal | None
    ebitda_margin_pct: Decimal | None
    net_margin_pct: Decimal | None
    roe_pct: Decimal | None
    debt_to_equity: Decimal | None
    # days of sales still to be collected from customers
    debtor_days: Decimal | None
    # days the stock would last at the year's cost of goods sold
    inventory_days: Decimal | None
    # return on capital employed, on reported profit (exceptional items included)
    roce_pct: Decimal | None
    # return on assets: net profit / average total assets. The usual yardstick for a bank.
    roa_pct: Decimal | None = None
    # days the company takes to pay its suppliers. Needs the trade payables, which
    # neither the Screener file nor the market data gives cleanly: empty until the
    # annual report supplies them.
    days_payable: Decimal | None = None
    # days between paying for goods and getting the money back from customers
    cash_conversion_cycle: Decimal | None = None
    # days of sales that are tied up in the working capital, with the cash left out:
    # (current assets - current liabilities - cash) / sales x 365
    working_capital_days: Decimal | None = None
    # True when the working capital days of this year were left out because the
    # company holds a lot of short-term investments (see section 5b). It is not a
    # ratio: the summary uses it to tell the reader why the number is missing.
    working_capital_days_left_out: bool = False
    # ROCE on the profit before exceptional items. Only there when the annual report
    # prints that profit and its numbers fit together; otherwise "not available".
    roce_before_exceptional_pct: Decimal | None = None
    # The ratios of a bank. They are NOT calculated here: a bank prints them in the
    # notes of its annual report, and we show them as printed (see bank_ratio_service).
    # Empty until the annual report of a bank was read.
    # bad loans as a share of all loans, before and after the money set aside for them
    gross_npa_pct: Decimal | None = None
    net_npa_pct: Decimal | None = None
    # the share of the bad loans that is already covered by money set aside
    provision_coverage_pct: Decimal | None = None
    # what the bank earns on lending after paying for its deposits
    net_interest_margin_pct: Decimal | None = None
    # the bank's capital as a share of its assets weighted by risk (CRAR)
    capital_adequacy_pct: Decimal | None = None
    # what the bank spends on running itself for every 100 of income. It is not in
    # the notes: only a bank that prints a table of key ratios has it.
    cost_to_income_pct: Decimal | None = None


# 3. The ratios that depend on today's share price
@dataclass
class Valuation:
    market_cap: Decimal | None
    eps: Decimal | None
    eps_period_end: date | None
    pe: Decimal | None
    # the same on the last four quarters ("trailing twelve months"), when we have quarters
    trailing_eps: Decimal | None = None
    trailing_period_end: date | None = None
    trailing_pe: Decimal | None = None
    # where the quarters came from: the uploaded file or the market data
    trailing_source: str | None = None
    # the currency of the market cap. It is the currency of the share price, except for
    # a price in a hundredth of a currency (London: pence): then the market cap is in
    # the currency itself, pounds. Set by company_service.
    market_cap_currency: str | None = None


# 4. Helpers: every one returns None when a number is missing
def add(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    if first is None or second is None:
        return None
    return first + second


def divide(top: Decimal | None, bottom: Decimal | None) -> Decimal | None:
    if top is None or bottom is None or bottom == 0:
        return None
    return round_two_places(top / bottom)


def percent(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    if part is None or whole is None or whole == 0:
        return None
    return round_two_places(part / whole * 100)


def growth(old: Decimal | None, new: Decimal | None) -> Decimal | None:
    if old is None or new is None or old <= 0:
        return None
    return round_two_places((new - old) / old * 100)


def days(part: Decimal | None, whole: Decimal | None) -> Decimal | None:
    if part is None or whole is None or whole <= 0:
        return None
    return round_two_places(part / whole * 365)


def average(first: Decimal | None, second: Decimal | None) -> Decimal | None:
    if first is None or second is None:
        return None
    return (first + second) / 2


#    A percentage that was read from a report: nothing is calculated, the number is
#    only written with two decimals like every other ratio (1.4900 -> 1.49)
def as_printed(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return round_two_places(value)


# 5. Turn the flat list of records into {period_end: {item: value}}
def group_by_period(records) -> dict[date, dict[str, Decimal]]:
    periods = {}
    for record in records:
        if record.period_end not in periods:
            periods[record.period_end] = {}
        periods[record.period_end][record.item] = record.value
    return periods


# 5b. Working capital days and short-term investments.
#     Short-term investments (mutual funds, deposits for less than a year) are current
#     assets, but they are not cash, so the formula does not take them off. The market
#     data does not say how much of them is money put aside and how much is used in the
#     business, and a public site we compare with counts them in its own way: for a
#     real company with large investments (Bosch) our number was 10 to 40 days away
#     from the site's, for one with almost none (Jamna Auto) it was the same in all
#     four years. So the number is only shown when these investments are worth at most
#     this many days of sales. The limit is a choice, not a proven value.
MAX_INVESTMENT_DAYS = Decimal("3")


# 6. Calculate the ratios of every year, newest year first
def calculate_year_ratios(records) -> list[YearRatios]:
    periods = group_by_period(records)
    dates = sorted(periods, reverse=True)

    result = []
    for position, period_end in enumerate(dates):
        items = periods[period_end]

        # the year before this one (empty for the oldest year)
        previous = {}
        if position + 1 < len(dates):
            previous = periods[dates[position + 1]]

        revenue = items.get("revenue")
        net_income = items.get("net_income")
        ebitda = add(items.get("ebit"), items.get("depreciation"))

        # ROCE = (profit before tax + interest) / average capital employed
        # capital employed = equity + debt; the average is of this year and the year before
        profit_before_interest = add(items.get("pretax_income"), items.get("interest_expense"))
        capital = add(items.get("total_equity"), items.get("total_debt"))
        previous_capital = add(previous.get("total_equity"), previous.get("total_debt"))
        # the same, on the profit before exceptional items as the annual report prints it.
        # We take the printed profit; we never add or subtract the exceptional item ourselves.
        profit_before_exceptional_and_interest = add(
            items.get("profit_before_exceptional"), items.get("interest_expense")
        )

        # the three "days" numbers of the working capital
        debtor_days = days(items.get("receivables"), revenue)
        inventory_days = days(items.get("inventory"), items.get("cost_of_goods_sold"))
        # payables are compared with the cost of goods, because that is what suppliers bill
        days_payable = days(items.get("payables"), items.get("cost_of_goods_sold"))

        # cash conversion cycle = debtor days + inventory days - days payable
        # If one of the three is missing, the result is None: we never count a gap as zero.
        cash_conversion_cycle = None
        if debtor_days is not None and inventory_days is not None and days_payable is not None:
            cash_conversion_cycle = debtor_days + inventory_days - days_payable

        # working capital days = (current assets - current liabilities - cash) / sales x 365
        # Cash is left out: it lies in the bank and is not tied up in the business.
        # Current liabilities are taken whole, short-term borrowings included.
        # If one of the three numbers is missing, the result is None.
        working_capital = None
        current_assets = items.get("current_assets")
        current_liabilities = items.get("current_liabilities")
        cash = items.get("cash")
        if current_assets is not None and current_liabilities is not None and cash is not None:
            working_capital = current_assets - current_liabilities - cash
        working_capital_days = days(working_capital, revenue)

        # the short-term investments in days of sales (see section 5b). Market data
        # that has no such row means the company holds none: nothing is left out then.
        investment_days = days(items.get("short_term_investments"), revenue)
        left_out = (
            working_capital_days is not None
            and investment_days is not None
            and investment_days > MAX_INVESTMENT_DAYS
        )
        if left_out:
            working_capital_days = None

        result.append(
            YearRatios(
                period_end=period_end,
                revenue=revenue,
                ebitda=ebitda,
                net_income=net_income,
                # capital expenditure is a negative number in the data, so we add it
                free_cash_flow=add(
                    items.get("operating_cash_flow"), items.get("capital_expenditure")
                ),
                revenue_growth_pct=growth(previous.get("revenue"), revenue),
                ebitda_margin_pct=percent(ebitda, revenue),
                net_margin_pct=percent(net_income, revenue),
                roe_pct=percent(net_income, items.get("total_equity")),
                debt_to_equity=divide(
                    items.get("total_debt"), items.get("total_equity")
                ),
                debtor_days=debtor_days,
                inventory_days=inventory_days,
                days_payable=days_payable,
                cash_conversion_cycle=cash_conversion_cycle,
                working_capital_days=working_capital_days,
                working_capital_days_left_out=left_out,
                roce_pct=percent(profit_before_interest, average(capital, previous_capital)),
                roce_before_exceptional_pct=percent(
                    profit_before_exceptional_and_interest,
                    average(capital, previous_capital),
                ),
                # the average of this year's and last year's assets, like ROCE
                roa_pct=percent(
                    net_income,
                    average(items.get("total_assets"), previous.get("total_assets")),
                ),
                # the ratios of a bank, as printed in its annual report
                gross_npa_pct=as_printed(items.get("gross_npa_pct")),
                net_npa_pct=as_printed(items.get("net_npa_pct")),
                provision_coverage_pct=as_printed(items.get("provision_coverage_pct")),
                net_interest_margin_pct=as_printed(items.get("net_interest_margin_pct")),
                capital_adequacy_pct=as_printed(items.get("capital_adequacy_pct")),
                cost_to_income_pct=as_printed(items.get("cost_to_income_pct")),
            )
        )
    return result


# 7. One item over the last twelve months: its four newest quarters added up.
#    Returns (sum, end of the last quarter), or (None, None) when four quarters in a row
#    are not there.
QUARTERS_IN_A_YEAR = 4
#    two quarter ends are 89 to 92 days apart; a wider gap means a quarter is missing
MAX_DAYS_BETWEEN_QUARTERS = 100


def trailing_sum(quarterly, item: str) -> tuple[Decimal | None, date | None]:
    profits = {}
    for record in quarterly:
        if record.item == item:
            profits[record.period_end] = record.value

    newest = sorted(profits, reverse=True)[:QUARTERS_IN_A_YEAR]
    if len(newest) < QUARTERS_IN_A_YEAR:
        return None, None
    # the four quarters must follow each other, otherwise the sum is not one year
    for position in range(QUARTERS_IN_A_YEAR - 1):
        if (newest[position] - newest[position + 1]).days > MAX_DAYS_BETWEEN_QUARTERS:
            return None, None

    total = sum(profits[period_end] for period_end in newest)
    return total, newest[0]


#    Calculate market cap and P/E from one price and the latest yearly EPS.
#    With quarters (from an uploaded file) the trailing P/E is added.
#    eps_rate: how many units of the price currency one unit of the EPS currency is.
#    It is 1 for almost every company. When the statements are in another currency than
#    the share price, the EPS is multiplied by it before it is divided into the price.
#    The EPS itself is returned unchanged, in the currency of the statements.
def calculate_valuation(
    price: Decimal | None,
    shares_outstanding: int | None,
    records,
    quarterly=(),
    eps_rate: Decimal = Decimal("1"),
) -> Valuation:
    market_cap = None
    if price is not None and shares_outstanding is not None:
        market_cap = round_two_places(price * shares_outstanding)

    # the newest year that has an EPS number
    eps = None
    eps_period_end = None
    periods = group_by_period(records)
    for period_end in sorted(periods, reverse=True):
        if "eps_basic" in periods[period_end]:
            eps = periods[period_end]["eps_basic"]
            eps_period_end = period_end
            break

    # P/E has no meaning when the company made a loss
    pe = None
    if eps is not None and eps > 0:
        pe = divide(price, eps * eps_rate)

    # trailing EPS, first choice: the EPS of the last four quarters added up
    # (the market data has an EPS for every quarter)
    trailing_eps, trailing_period_end = trailing_sum(quarterly, "quarterly_eps")
    if trailing_eps is not None:
        trailing_eps = round_two_places(trailing_eps)

    # second choice: profit of the last four quarters / number of shares (an uploaded file
    # has no quarterly EPS). The share count of the newest year in the records comes
    # first; the live count from the market data is the fallback.
    trailing_profit = None
    if trailing_eps is None:
        trailing_profit, trailing_period_end = trailing_sum(quarterly, "quarterly_net_income")
    share_count = None
    for period_end in sorted(periods, reverse=True):
        if "shares" in periods[period_end]:
            share_count = periods[period_end]["shares"]
            break
    if share_count is None:
        share_count = shares_outstanding

    if trailing_profit is not None and share_count:
        trailing_eps = round_two_places(trailing_profit / share_count)
    if trailing_eps is None:
        trailing_period_end = None

    # no P/E on a loss, same as above
    trailing_pe = None
    if trailing_eps is not None and trailing_eps > 0:
        trailing_pe = divide(price, trailing_eps * eps_rate)

    return Valuation(
        market_cap=market_cap,
        eps=eps,
        eps_period_end=eps_period_end,
        pe=pe,
        trailing_eps=trailing_eps,
        trailing_period_end=trailing_period_end,
        trailing_pe=trailing_pe,
    )


# 9. Ratios that mean nothing for a bank, a lender or an insurer.
#    For them interest is the main cost of doing business and deposits are counted
#    as borrowings, so EBITDA, ROCE and debt to equity come out as nonsense numbers.
#    A stock of goods and customers who pay later do not exist either.
NOT_FOR_LENDERS = [
    "ebitda",
    "ebitda_margin_pct",
    "free_cash_flow",
    "debt_to_equity",
    "debtor_days",
    "inventory_days",
    "days_payable",
    "cash_conversion_cycle",
    "working_capital_days",
    "roce_pct",
    "roce_before_exceptional_pct",
]


#    Set those ratios to None ("not available") in every year. Showing a wrong
#    number is worse than showing none.
def hide_ratios_not_for_lenders(years: list[YearRatios]) -> None:
    for year in years:
        for field in NOT_FOR_LENDERS:
            setattr(year, field, None)
