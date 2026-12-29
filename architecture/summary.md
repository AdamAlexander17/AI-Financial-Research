# Summary: how it works

This page explains one component: the company summary. Give it a ticker and it returns the profile, the current price, the valuation and the ratios of every year, and it says where each number comes from.

The summary is the base of the company part. Peers and estimates are built on it.

Other components: [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The three sources](#4-the-three-sources)
5. [How the numbers are calculated](#5-how-the-numbers-are-calculated)
6. [Banks, lenders and insurers](#6-banks-lenders-and-insurers)
7. [Checks on the market data](#7-checks-on-the-market-data)
8. [Connected to](#8-connected-to)
9. [What is saved and for how long](#9-what-is-saved-and-for-how-long)
10. [Rules the code always follows](#10-rules-the-code-always-follows)
11. [Known limits](#11-known-limits)
12. [Where to change what](#12-where-to-change-what)

## 1. What it does

| Part of the answer | What is in it |
|---|---|
| `company` | Name, exchange, currency, sector, industry, price with its time, 52-week high and low, source and fetch time. |
| `valuation` | Market cap with its currency (pounds for a share priced in pence), P/E on the last year, trailing P/E on the last four quarters, and where the quarters come from. |
| `years` | One row per year: revenue, EBITDA, net income, free cash flow, growth, margins, ROE, ROCE, ROCE before exceptional items, return on assets, debt to equity, debtor days, inventory days, days payable, cash conversion cycle. |
| `financials` | Where the yearly numbers come from: the source, the upload time, what was filled from market data, notes, and the annual report pages. |
| `statement_currency` | The currency the financial statements are read in. It can differ from the currency of the share price. |
| `exchange_rate` | Only when the two currencies differ and the EPS was converted for the P/E: the rate, its time and its source. See [exchange-rate.md](exchange-rate.md). |
| `warnings` | What the checks on the market data found. See section 7. |

No LLM is called. Everything is fetched, merged and calculated in code.

## 2. The routes

Both need a login.

| Route | What it does | Service |
|---|---|---|
| `GET /companies/search?q=name` | Tickers that match a company name. Shares only; futures, funds and indexes are filtered out. | `company_service.search_companies()` |
| `GET /companies/{ticker}/summary` | The summary of one company. `404` unknown ticker, `502` Yahoo Finance failed. | `company_service.get_company_summary()` |

Tickers are Yahoo Finance tickers: `JAMNAAUTO.NS` (NSE), `JAMNAAUTO.BO` (BSE), `AAPL` (US).

The chat tools `search_companies` and `get_company_summary` (`backend/app/tools/company_tools.py`) call the same services, so a chat answer uses the same numbers as the routes. The organization is fixed when the tools are built for a request. The LLM cannot choose it.

## 3. The flow, step by step

![Summary flow](images/05-company-flow.png)

The same flow as text:

```text
api/companies.py                 company_summary()                 (no login → 401)
   ▼
services/company_service.py      get_company_summary()
   │
   │  1. get_company()
   │        a. price and profile, at most 60 seconds old  ─► market_data_client ─► Yahoo Finance
   │           statements in another currency: the exchange rate too (save_exchange_rate())
   │        b. statements older than 24 hours?  ─► market_data_client ─► Yahoo Finance
   │        c. save                             ─► company_repository ─► DB (one commit)
   │
   │  2. the organization's uploaded Excel, if there is one
   │        financial_merge_service.merge_records()    the file wins, market data fills gaps
   │        sales_notes(), debt_notes(), receivables_notes()
   │
   │  3. the organization's annual report values, if there are any
   │        add_annual_report_values()                 each number with its page
   │
   │  4. ratio_service.calculate_year_ratios()         the ratios of every year
   │  5. is_lender()                                   hide the ratios that mean nothing for a lender
   │  6. ratio_service.calculate_valuation()           market cap, P/E, trailing P/E
   │                                                   (two currencies: on the converted EPS)
   │  7. conversion_problem(), equity_warning()        the checks on the market data
   ▼
api/companies.py                 build CompanySummary
                                 (unknown ticker → 404, Yahoo failure → 502)
```

Steps 2 and 3 only run with the organization of the login. Without an upload and without annual report values, the summary is market data only.

## 4. The three sources

The numbers of a year can come from three places. When two of them have the same number for the same year, the more trusted one is used:

| Order | Source | What it gives | How it gets in |
|---|---|---|---|
| 1 | Annual report (uploaded) | Numbers no other source has: trade payables, supplier's acceptances, leases, profit before exceptional items. Each with its page. | [annual-report.md](annual-report.md) |
| 2 | Excel file (uploaded) | Ten years and ten quarters of the company's own numbers. | [financial-upload.md](financial-upload.md) |
| 3 | Market data (Yahoo Finance) | About four years of statements, the price, the profile. | fetched by this component |

- Uploaded numbers belong to one organization. Another organization never sees them.
- Every number keeps its source. The answer says which source the yearly numbers come from and lists every annual report number with its page (`annual_report_sources`).
- When the Excel file and the market data are far apart on sales, debt or receivables, a note says so. The app compares and reports. It never changes a number to make two sources agree.
- The debt note names the reason when the annual report proves it. Real example: "the file says 149.74 crore, market data says 11.91 crore. The annual report (page 201) shows supplier's acceptances of 137.83 crore. The file counts them as debt, market data does not: 11.91 + 137.83 = 149.74 crore."

## 5. How the numbers are calculated

All in `backend/app/services/ratio_service.py`.

| Number | Formula |
|---|---|
| Revenue growth | (this year − last year) ÷ last year × 100 |
| EBITDA | EBIT + depreciation |
| EBITDA margin, net margin | EBITDA or net income ÷ revenue × 100 |
| Free cash flow | operating cash flow + capital expenditure (capex is a negative number) |
| ROE | net income ÷ equity × 100 |
| ROCE | (profit before tax + interest) ÷ average of (equity + debt) × 100 |
| ROCE before exceptional items | (profit before exceptional items and tax + interest) ÷ average of (equity + debt) × 100 |
| Return on assets | net income ÷ average total assets × 100 |
| Debt to equity | debt ÷ equity |
| Debtor days | receivables ÷ revenue × 365 |
| Inventory days | inventory ÷ cost of goods sold × 365 |
| Days payable | trade payables ÷ cost of goods sold × 365 |
| Cash conversion cycle | debtor days + inventory days − days payable |
| Market cap | price × number of shares |
| P/E | price ÷ EPS of the latest year |
| Trailing P/E | price ÷ EPS of the last four quarters |

Three of these need the annual report: days payable, the cash conversion cycle and ROCE before exceptional items. Without it they are "not available".

- **Days payable** needs trade payables. The Excel file has no such row, and the market data's "accounts payable" also holds supplier's acceptances, which gave 79 days on a real company where trade payables alone give 48.
- **ROCE before exceptional items** uses the profit line the annual report prints. The code never adds or subtracts an exceptional item itself.
- **Trailing P/E** adds up four quarters in a row. The quarters come from the uploaded file, unless the market data has a newer quarter. The answer says which.
- **Number of shares:** the live count of the market data. When the market data has none, the count of the newest balance sheet is used.

Checked on one real company (Jamna Auto Industries, year to March 2026) against a public financial site:

| Ratio | Ours | The site |
|---|---|---|
| Debtor days | 11.05 | 11 |
| Inventory days | 74.03 | 74 |
| Days payable | 47.65 | 48 |
| Cash conversion cycle | 37.43 | 37 |
| ROCE before exceptional items | 26.09% | 26% |

## 6. Banks, lenders and insurers

For these companies interest is the main cost and deposits are counted as borrowings. EBITDA, free cash flow, debt to equity, ROCE, debtor days, inventory days, days payable and the cash conversion cycle come out as nonsense, so they are set to "not available" and the summary carries a note. Return on assets is shown instead.

How a lender is recognised (`company_service.is_lender()`):

- The Yahoo industry starts with `Banks`, `Insurance -`, `Mortgage Finance` or `Financial Conglomerates`.
- The industry `Credit Services` holds both lenders and payment networks. There the company is a lender when its interest expense is at least 10% of its revenue.

## 7. Checks on the market data

Market data can be inconsistent in itself. Three cases were found on real companies, and the code now looks for all of them. A check never changes a number of the statements. It leaves out what would be wrong and tells the reader in the notes. The notes below are also sent on their own, in `warnings`.

**Two currencies.** Some companies report in one currency and trade in another: Infosys reports in US dollars and its share on the NSE is priced in rupees. A price in rupees divided by an EPS in dollars gave a P/E of 1337.65. `currencies_differ()` compares the currency of the statements with the currency of the price:

| Case | What the summary does |
|---|---|
| The currencies are the same | Nothing changes. |
| They differ, no uploaded Excel file | The EPS is converted with the exchange rate of the day, for the P/E and the trailing P/E only. A note names the rate, its source and its time. Annual report values are left out, because they are in the other currency too. |
| They differ, and there is no rate, or the converted P/E does not pass its check | P/E and trailing P/E are "not available". A note names both currencies and gives the reason. |
| They differ, and the organization uploaded an Excel file | The yearly numbers and the quarters come from the file only. Nothing is filled in from the market data statements, and a note says so. The file is in the currency of the share price, so P/E is calculated as usual. The sales of the file are still checked against the market data's sales, converted at the average exchange rate of each year (the rates were saved at upload; the summary fetches none). When no rate is saved, a note says that the file could not be checked. See [exchange-rate.md](exchange-rate.md#5-what-is-converted-and-what-is-not). |

Only the EPS is converted, and only inside the P/E, the trailing P/E and the valuation grid. Every amount from the statements, and the EPS itself, is shown in `statement_currency`. The rate is fetched together with the share price, so both are of the same moment, and the note says that it is today's rate and not the rate of the year the profit was earned in.

**A wrong currency label.** The market data labels the currency of the statements, and the label can be wrong: for one company it said USD while every number was in rupees, and the converted P/E came out at 0.25 where the real one is about 21. `conversion_problem()` holds the converted P/E against the P/E the market data states itself. When the two are more than 3 times apart, or there is nothing to compare, the EPS is not converted and there is no P/E.

Before that, `reads_as_price_currency()` looks for proof that the label is wrong: the two currencies are at least 5 times apart in value, the P/E on the EPS as it stands is within 25% of the market data's own, and the newest revenue of the statements is the exchange rate times the revenue of the last twelve months that the market data states itself (within 40%). Four real companies were found this way: HCL Technologies, Vale, Petrobras and YPF. When all three hold, the label is set aside. The statements are read in the currency of the share price, nothing is converted, and a note says that this is a conclusion of the app and not a statement of the market data. For HCL Technologies the summary now gives a revenue of 130,144 crore INR and a P/E of 22.73. The whole part has its own page: [exchange-rate.md](exchange-rate.md).

**Two equity figures.** The market data states equity twice: in the balance sheet, and as book value per share. For one bank the balance sheet gave a third more per share than the book value, and ROE came out at 8.63% where the market data's own figure was 11%. `equity_warning()` compares the two for the newest year. When the balance sheet is more than 25% above the book value (`EQUITY_GAP_LIMIT`), a warning gives both figures and says that ROE is calculated from the balance sheet and may differ from the company's filings.

- Only "balance sheet far above book value" is reported. The other way round is normal for a growing company, because the book value is the newer number.
- Equity from an uploaded file is not checked. The file is the organization's own source.
- The app cannot say which figure is right, so it only says that they disagree.

The [peers](peers.md) table carries the warnings of every row, and the [report writer](report-writer.md) prints them in the notes of the report.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Financial upload](financial-upload.md) | The numbers of the organization's Excel file, merged in step 2. |
| uses | [Annual report values](annual-report.md) | The numbers read from the organization's annual report, added in step 3. |
| uses | Yahoo Finance | Price, profile, statements, quarters (`market_data_client.py`). |
| contains | [Exchange rate](exchange-rate.md) | The rate between the statement currency and the price currency, and the check of the converted P/E. |
| used by | [Peers](peers.md) | One summary for the company and one for every peer. |
| used by | [Estimates](estimates.md) | The history, the price, the share count and the P/E. |
| used by | [Annual report values](annual-report.md) | `get_company()` gives the known numbers the pages are checked against. |
| used by | Chat | The tool `get_company_summary`. |
| used by | [Report writer](report-writer.md) | The key data, the yearly numbers, the notes and the warnings of a report. |

## 9. What is saved and for how long

| Data | Table | How long it is used |
|---|---|---|
| Price and profile | `companies` | 60 seconds (`PRICE_CACHE_SECONDS`), then fetched again |
| Exchange rate (two currencies only) and the market data's own P/E | `companies` | 60 seconds, fetched with the price |
| Statements and the last quarters | `financial_records` | 24 hours (`CACHE_HOURS`) |
| Ratios and valuation | not saved | Calculated again on every request |

`companies` and `financial_records` are public market data, the same for everyone, so they have no organization.

## 10. Rules the code always follows

- **No invented numbers.** A number that is missing or cannot be calculated is `null`. It is never zero and never a guess.
- **Calculation is code.** Every ratio is calculated in plain Python. The LLM never calculates.
- **Every number has a label.** Period, source, fetch time and price time are sent with the answer.
- **The price is at most one minute old** and is sent with its time. One report asks for the same company several times (summary, peers, estimates); within a minute they all get the same price, so the numbers of one report fit together.
- **The organization comes from the login token**, never from the request.
- **No advice.** No buy, sell or hold rating and no price target.

## 11. Known limits

- Yahoo Finance is read through the unofficial `yfinance` library. It can change or fail without notice, and the data is not guaranteed.
- Without an uploaded file there are only about four years.
- ROCE is on reported profit. ROCE before exceptional items exists only for years an annual report was read for. For one checked year (March 2025) our ROCE is 20.49% where a public site shows 21%; the annual report shows no exceptional item in that year, so the reason is not known.
- The trailing EPS adds up the basic EPS of four quarters. A site that uses the diluted EPS shows a slightly lower number.
- Working capital days are not calculated.
- A company whose statements and share price are in different currencies gets its P/E on an EPS converted at today's rate. When there is no rate, when the company made a loss, or when the converted P/E does not fit the market data's own, it has no P/E. A wrong currency label is only found between two currencies that are far apart in value. The limits are in [exchange-rate.md](exchange-rate.md#11-known-limits).
- The market cap is the share price times the number of shares the market data gives for that listing. For a company with more than one class of shares this counts one class only: for Petrobras, Itaú, Bancolombia and Novo Nordisk it came out at 46% to 76% of the market cap the market data states itself.
- The equity check was set on 18 real companies. That is a small sample, and the 25% limit is a choice, not a proven value.
- EBITDA is after one-off items, so it can differ a little from a broker report that removes them.

## 12. Where to change what

| I want to... | Open |
|---|---|
| Change how a ratio is calculated | `backend/app/services/ratio_service.py` |
| Change which numbers are read from Yahoo | the item lists in `backend/app/integrations/market_data_client.py` |
| Change how long statements are used | `CACHE_HOURS` in `backend/app/services/company_service.py` |
| Change how long a price is reused | `PRICE_CACHE_SECONDS` in `company_service.py` |
| Change the checks on the market data or their texts | `currency_warning()`, `converted_note()`, `conversion_problem()`, `PE_CHECK_FACTOR`, `reads_as_price_currency()`, `wrong_label_note()`, `equity_warning()`, `EQUITY_GAP_LIMIT` in `company_service.py` |
| Change anything about the exchange rate | see [exchange-rate.md](exchange-rate.md#12-where-to-change-what) |
| Change how the sources are merged | `backend/app/services/financial_merge_service.py` and `add_annual_report_values()` in `company_service.py` |
| Change the text of a note | `financial_merge_service.py`; the lender note is `LENDER_NOTE` in `company_service.py` |
| Change which companies count as lenders | `LENDER_INDUSTRY_PREFIXES`, `LENDER_MIN_INTEREST_SHARE_PCT` in `company_service.py` |
| Change which ratios are hidden for lenders | `NOT_FOR_LENDERS` in `ratio_service.py` |
| Change what the chat tool tells the LLM | `format_summary()` in `backend/app/tools/company_tools.py` |
| Change the fields of the answer | `backend/app/schemas/company.py` |
