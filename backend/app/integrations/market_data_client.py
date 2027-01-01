# 1. Imports
from dataclasses import dataclass
from datetime import date , datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
import yfinance as yf
from yfinance import EquityQuery


# 2. Errors
class MarketDataError(Exception):
    pass


class CompanyNotFoundError(MarketDataError):
    pass


# 3. The shape of a company profile in OUR app (not Yahoo's shape)
@dataclass
class CompanyProfile:
    ticker: str
    name: str
    exchange: str | None
    currency: str | None
    sector: str | None
    industry: str | None
    price: Decimal | None
    price_time: datetime | None
    shares_outstanding: int | None
    week52_high: Decimal | None
    week52_low: Decimal | None
    source: str
    fetched_at: datetime
    # the currency of the financial statements. It can differ from the currency of the
    # share price: Infosys trades in INR and reports in USD.
    financial_currency: str | None = None
    # equity per share as the market data states it, for a check of the balance sheet
    book_value_per_share: Decimal | None = None
    # the P/E of the last twelve months as the market data itself states it. It is not
    # shown: it is only the yardstick for a P/E we calculate on a converted EPS
    # (see company_service 5c).
    market_trailing_pe: Decimal | None = None
    # the revenue of the last twelve months as the market data itself states it, in the
    # currency it labels the statements with. It is not shown: it is only used to check
    # that label (see company_service 5d).
    market_trailing_revenue: Decimal | None = None
    # shares_outstanding counts the shares of the class behind this ticker only.
    # This field counts every class and every listing of the company, in shares of this
    # ticker (Alphabet has three classes of shares; GOOGL is one of them).
    shares_all_classes: int | None = None
    # the country of the company ("India"), not of the exchange: Infosys is traded in
    # New York too, and it is still an Indian company
    country: str | None = None


# 4. Helper: turn a Yahoo number into a Decimal (None stays None)
def to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


#    The same, but only for a number that is above zero and not "infinity".
#    The market data writes "Infinity" for a P/E on a profit of zero.
def to_positive_decimal(value) -> Decimal | None:
    try:
        number = to_decimal(value)
    except ArithmeticError:
        # not a number at all
        return None
    if number is None or not number.is_finite() or number <= 0:
        return None
    return number


# 5. Get the profile and the current price of one company
def get_company_profile(ticker: str) -> CompanyProfile:
    ticker = ticker.strip().upper()

    # 5a. Ask Yahoo
    try:
        info = yf.Ticker(ticker).info
    except Exception as error:
        raise MarketDataError(f"Could not fetch data for {ticker}") from error

    # 5b. An unknown ticker comes back without a name
    if not info.get("longName"):
        raise CompanyNotFoundError(f"Company not found: {ticker}")

    # 5c. The time of the price (Yahoo gives seconds since 1970)
    price_time = None
    if info.get("regularMarketTime"):
        price_time = datetime.fromtimestamp(info["regularMarketTime"], tz=timezone.utc)

    # 5d. Build our own object
    return CompanyProfile(
        ticker=ticker,
        name=info["longName"],
        exchange=info.get("exchange"),
        currency=info.get("currency"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        price=to_decimal(info.get("currentPrice")),
        price_time=price_time,
        shares_outstanding=info.get("sharesOutstanding"),
        week52_high=to_decimal(info.get("fiftyTwoWeekHigh")),
        week52_low=to_decimal(info.get("fiftyTwoWeekLow")),
        source="Yahoo Finance",
        fetched_at=datetime.now(timezone.utc),
        financial_currency=info.get("financialCurrency"),
        book_value_per_share=to_decimal(info.get("bookValue")),
        market_trailing_pe=to_positive_decimal(info.get("trailingPE")),
        market_trailing_revenue=to_positive_decimal(info.get("totalRevenue")),
        shares_all_classes=info.get("impliedSharesOutstanding"),
        country=info.get("country"),
    )


# 5e. The rate between two currencies in OUR app's shape
@dataclass
class ExchangeRate:
    from_currency: str
    to_currency: str
    # how many units of to_currency one unit of from_currency is: 1 USD = 93.495 INR
    rate: Decimal
    # when the rate was quoted. None for a rate that is a definition (pence and pounds).
    rate_time: datetime | None
    source: str


#     Some exchanges quote a share price in a hundredth of the currency: London in
#     pence ("GBp"), Johannesburg in cents ("ZAc"), Tel Aviv in agorot ("ILA").
#     small unit -> the currency it belongs to
SMALL_UNITS = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}
SMALL_PER_MAIN = Decimal("100")


# 5f. Get the rate from one currency to another, for example from USD to INR.
#     Raises MarketDataError when there is no usable rate.
def get_exchange_rate(from_currency: str, to_currency: str) -> ExchangeRate:
    # a small unit is turned into its main currency first, and the 100 is kept
    main_from = SMALL_UNITS.get(from_currency, from_currency)
    main_to = SMALL_UNITS.get(to_currency, to_currency)
    factor = Decimal("1")
    if from_currency in SMALL_UNITS:
        factor = factor / SMALL_PER_MAIN
    if to_currency in SMALL_UNITS:
        factor = factor * SMALL_PER_MAIN

    # pence and pounds: no market rate is needed, 100 pence are one pound
    if main_from == main_to:
        return ExchangeRate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=factor,
            rate_time=None,
            source="Definition of the currency unit",
        )

    # Yahoo's name of a currency pair: USDINR=X is the price of one USD in INR
    symbol = f"{main_from}{main_to}=X"
    try:
        info = yf.Ticker(symbol).info
    except Exception as error:
        raise MarketDataError(f"Could not fetch the exchange rate {symbol}") from error

    rate = to_decimal(info.get("regularMarketPrice"))
    if rate is None or rate <= 0:
        raise MarketDataError(f"No exchange rate found for {symbol}")

    rate_time = None
    if info.get("regularMarketTime"):
        rate_time = datetime.fromtimestamp(info["regularMarketTime"], tz=timezone.utc)

    return ExchangeRate(
        from_currency=from_currency,
        to_currency=to_currency,
        rate=rate * factor,
        rate_time=rate_time,
        source="Yahoo Finance",
    )


# 5g. The average rate of whole years, for example from USD to INR.
#     Sales and profit are earned over a whole year, so a company converts them at the
#     average rate of that year, not at the rate of one day. To compare the sales of
#     one year in two currencies, this is the rate to use.
#     A year ends on the given date and starts one year before it.
#     Returns {year end: rate}. A year with too few quoted days is left out.
#     Raises MarketDataError when the rates cannot be fetched at all.
AVERAGE_RATE_SOURCE = "Yahoo Finance (average of daily closes)"
#     a full year has about 260 quoted days
MIN_DAYS_FOR_AVERAGE = 200


def get_average_rates(
    from_currency: str, to_currency: str, year_ends: list[date]
) -> dict[date, Decimal]:
    if not year_ends:
        return {}

    # small units as in 5f: the 100 is kept as a factor
    main_from = SMALL_UNITS.get(from_currency, from_currency)
    main_to = SMALL_UNITS.get(to_currency, to_currency)
    factor = Decimal("1")
    if from_currency in SMALL_UNITS:
        factor = factor / SMALL_PER_MAIN
    if to_currency in SMALL_UNITS:
        factor = factor * SMALL_PER_MAIN

    # pence and pounds: the same in every year
    if main_from == main_to:
        return {year_end: factor for year_end in year_ends}

    # a. the daily closing rates from one year before the oldest year end to the newest
    symbol = f"{main_from}{main_to}=X"
    first_day = min(year_ends) - timedelta(days=366)
    last_day = max(year_ends) + timedelta(days=1)
    try:
        history = yf.Ticker(symbol).history(start=str(first_day), end=str(last_day))
        closes = list(history["Close"].items())
    except Exception as error:
        raise MarketDataError(f"Could not fetch the exchange rates {symbol}") from error

    #    (day, rate) for every day with a usable rate
    days = []
    for moment, close in closes:
        rate = to_positive_decimal(close)
        if rate is not None:
            days.append((moment.date(), rate))

    # b. the average of every year
    averages = {}
    for year_end in year_ends:
        year_start = year_end - timedelta(days=365)
        rates = [rate for day, rate in days if year_start < day <= year_end]
        if len(rates) < MIN_DAYS_FOR_AVERAGE:
            continue
        average = sum(rates) / len(rates) * factor
        averages[year_end] = average.quantize(Decimal("0.000001"))
    return averages






# 6. One number from a financial statement
@dataclass
class FinancialValue:
    statement: str
    item: str
    period_end: date
    value: Decimal


# 7. The rows we take from Yahoo: our name -> Yahoo's name
INCOME_ITEMS = {
    "revenue": "Total Revenue",
    "ebit": "EBIT",
    "depreciation": "Reconciled Depreciation",
    "interest_expense": "Interest Expense",
    "pretax_income": "Pretax Income",
    "tax": "Tax Provision",
    "net_income": "Net Income",
    "eps_basic": "Basic EPS",
}

BALANCE_ITEMS = {
    "total_assets": "Total Assets",
    "total_liabilities": "Total Liabilities Net Minority Interest",
    "total_equity": "Stockholders Equity",
    "total_debt": "Total Debt",
    "cash": "Cash And Cash Equivalents",
    "inventory": "Inventory",
    "receivables": "Accounts Receivable",
    # "Accounts Payable" is NOT taken. Checked against a real annual report: Yahoo's
    # figure was trade payables plus supplier's acceptances, so days payable came out at
    # 79 days where trade payables alone give 48. Trade payables will come from the
    # annual report; until then days payable is "not available".
    "current_assets": "Current Assets",
    "current_liabilities": "Current Liabilities",
    # Mutual funds and deposits the company holds for less than a year. They are part
    # of the current assets, but they are not cash. Only used as a check on the working
    # capital days (see ratio_service section 5b). Yahoo has this row only for a company
    # that holds such investments.
    "short_term_investments": "Other Short Term Investments",
    "shares": "Ordinary Shares Number",
}

CASHFLOW_ITEMS = {
    "operating_cash_flow": "Operating Cash Flow",
    "capital_expenditure": "Capital Expenditure",
    "dividends_paid": "Cash Dividends Paid",
}


#    The quarters are saved under their own statement name and their own item names,
#    so nobody can mistake a quarter for a year. They are used for the trailing P/E.
QUARTER_STATEMENT = "quarter"
QUARTER_ITEMS = {
    "quarterly_revenue": "Total Revenue",
    "quarterly_net_income": "Net Income",
    # the EPS the company itself reported for the quarter. It already uses the share
    # count of that quarter, so buybacks and new shares are handled correctly.
    "quarterly_eps": "Basic EPS",
}


# 8. Helper: read the chosen rows out of one Yahoo table
def read_statement(table, statement: str, items: dict) -> list[FinancialValue]:
    values = []
    for item, yahoo_name in items.items():
        if yahoo_name not in table.index:
            continue
        for period_end, number in table.loc[yahoo_name].items():
            if pd.isna(number):
                continue
            values.append(
                FinancialValue(
                    statement=statement,
                    item=item,
                    period_end=period_end.date(),
                    value=Decimal(str(number)),
                )
            )
    return values


# 9. Get the yearly financial numbers of one company, and its last quarters
def get_financial_values(ticker: str) -> list[FinancialValue]:
    ticker = ticker.strip().upper()
    try:
        company = yf.Ticker(ticker)
        values = read_statement(company.income_stmt, "income", INCOME_ITEMS)
        values += read_statement(company.balance_sheet, "balance", BALANCE_ITEMS)
        values += read_statement(company.cashflow, "cashflow", CASHFLOW_ITEMS)
        # sales and net profit of the last quarters, for the trailing P/E
        values += read_statement(
            company.quarterly_income_stmt, QUARTER_STATEMENT, QUARTER_ITEMS
        )
    except Exception as error:
        raise MarketDataError(f"Could not fetch financials for {ticker}") from error
    return values


# 10. One result of a company name search
@dataclass
class CompanyMatch:
    ticker: str
    name: str
    exchange: str | None


# 11. Find companies by name. Only shares are returned (no futures, funds or indexes)
def search_companies(query: str) -> list[CompanyMatch]:
    try:
        quotes = yf.Search(query, max_results=8).quotes
    except Exception as error:
        raise MarketDataError(f"Could not search for {query}") from error

    matches = []
    for quote in quotes:
        if quote.get("quoteType") != "EQUITY":
            continue
        matches.append(
            CompanyMatch(
                ticker=quote["symbol"],
                name=quote.get("longname") or quote.get("shortname") or quote["symbol"],
                exchange=quote.get("exchDisp"),
            )
        )
    return matches


# 12. One peer company found by the screener
@dataclass
class PeerMatch:
    ticker: str
    name: str
    market_cap: Decimal | None


# 13. The peers of one company and how they were chosen
@dataclass
class PeerList:
    method: str
    peers: list[PeerMatch]


# 14. Peer search settings
# we keep a few more than we show, because Yahoo has no data for some companies
PEER_CANDIDATES = 8
MIN_PEERS = 3

# Yahoo exchange code of the company -> (screener region, exchanges to search)
PEER_MARKETS = {
    "NSI": ("in", ["NSI"]),
    "BSE": ("in", ["BSE"]),
    "NMS": ("us", ["NMS", "NYQ"]),
    "NYQ": ("us", ["NMS", "NYQ"]),
}


# 15. Helper: one screener search for companies of a similar size
def run_peer_screen(
    region: str, exchanges: list[str], field: str, value: str, low: Decimal, high: Decimal
) -> list[PeerMatch]:
    query = EquityQuery(
        "and",
        [
            EquityQuery("eq", ["region", region]),
            EquityQuery("is-in", ["exchange"] + exchanges),
            EquityQuery("eq", [field, value]),
            EquityQuery("btwn", ["intradaymarketcap", float(low), float(high)]),
        ],
    )
    result = yf.screen(query, sortField="intradaymarketcap", sortAsc=False, size=100)

    matches = []
    for quote in result.get("quotes", []):
        if quote.get("marketCap") is None:
            continue
        matches.append(
            PeerMatch(
                ticker=quote["symbol"],
                name=quote.get("longName") or quote.get("shortName") or quote["symbol"],
                market_cap=Decimal(str(quote["marketCap"])),
            )
        )
    return matches


# 15b. The screener spells an industry with a long dash and no spaces ("Banks\u2014Regional"),
#      the company page with a short one ("Banks - Regional"). Without this change the
#      screener refuses the name, and no bank, insurer or drug maker gets any peers.
def screener_industry(industry: str) -> str:
    return industry.replace(" - ", "\u2014")


# 16. Find the peers of one company: three tries, from the closest match to the widest
def find_peers(ticker: str) -> PeerList:
    ticker = ticker.strip().upper()

    try:
        info = yf.Ticker(ticker).info
    except Exception as error:
        raise MarketDataError(f"Could not get data for {ticker}") from error

    if not info.get("longName"):
        raise CompanyNotFoundError(f"No company found for ticker {ticker}")

    name = info["longName"]
    industry = info.get("industry")
    sector = info.get("sector")
    market = PEER_MARKETS.get(info.get("exchange"))
    if not industry or not sector or not market or not info.get("marketCap"):
        return PeerList(method="none", peers=[])

    region, exchanges = market
    market_cap = Decimal(str(info["marketCap"]))

    # (how the peers were chosen, screener field, value, size range)
    industry_name = screener_industry(industry)
    tries = [
        ("same industry, similar size", "industry", industry_name, 3),
        ("same industry, wider size range", "industry", industry_name, 10),
        ("same sector, wider size range", "sector", sector, 10),
    ]

    failed = 0
    last_error = None
    for method, field, value, size_range in tries:
        try:
            matches = run_peer_screen(
                region, exchanges, field, value, market_cap / size_range, market_cap * size_range
            )
        except Exception as error:
            # one search that fails (for example an industry name the screener does not
            # know) is not the end: the next, wider search is still tried
            failed += 1
            last_error = error
            continue

        # remove the company itself (also its other share classes, same name)
        peers = []
        for match in matches:
            if match.ticker != ticker and match.name != name:
                peers.append(match)

        # keep the companies closest in size
        peers.sort(key=lambda match: abs(match.market_cap - market_cap))
        if len(peers) >= MIN_PEERS:
            return PeerList(method=method, peers=peers[:PEER_CANDIDATES])

    # every search failed: that is an error, not "this company has no peers"
    if failed == len(tries):
        raise MarketDataError(f"Could not find peers for {ticker}") from last_error
    return PeerList(method="none", peers=[])