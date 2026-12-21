# 1. Imports
from dataclasses import dataclass
from datetime import date , datetime, timezone
from decimal import Decimal

import pandas as pd
import yfinance as yf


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


# 4. Helper: turn a Yahoo number into a Decimal (None stays None)
def to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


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
    )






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
    "current_assets": "Current Assets",
    "current_liabilities": "Current Liabilities",
    "shares": "Ordinary Shares Number",
}

CASHFLOW_ITEMS = {
    "operating_cash_flow": "Operating Cash Flow",
    "capital_expenditure": "Capital Expenditure",
    "dividends_paid": "Cash Dividends Paid",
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


# 9. Get the yearly financial numbers of one company
def get_financial_values(ticker: str) -> list[FinancialValue]:
    ticker = ticker.strip().upper()
    try:
        company = yf.Ticker(ticker)
        values = read_statement(company.income_stmt, "income", INCOME_ITEMS)
        values += read_statement(company.balance_sheet, "balance", BALANCE_ITEMS)
        values += read_statement(company.cashflow, "cashflow", CASHFLOW_ITEMS)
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