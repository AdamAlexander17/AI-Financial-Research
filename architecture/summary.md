# Summary: how it works

This page explains one component: the company summary. Give it a ticker and it returns the profile, the current price, the valuation and the ratios of every year, and it says where each number comes from.

The summary is the base of the company part. Peers and estimates are built on it.

Other components: [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [documents](documents.md), [search](search.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The three sources](#4-the-three-sources)
5. [How the numbers are calculated](#5-how-the-numbers-are-calculated)
6. [Banks, lenders and insurers](#6-banks-lenders-and-insurers)
7. [Connected to](#7-connected-to)
8. [What is saved and for how long](#8-what-is-saved-and-for-how-long)
9. [Rules the code always follows](#9-rules-the-code-always-follows)
10. [Known limits](#10-known-limits)
11. [Where to change what](#11-where-to-change-what)

## 1. What it does

| Part of the answer | What is in it |
|---|---|
| `company` | Name, exchange, currency, sector, industry, price with its time, 52-week high and low, source and fetch time. |
| `valuation` | Market cap, P/E on the last year, trailing P/E on the last four quarters, and where the quarters come from. |
| `years` | One row per year: revenue, EBITDA, net income, free cash flow, growth, margins, ROE, ROCE, ROCE before exceptional items, return on assets, debt to equity, debtor days, inventory days, days payable, cash conversion cycle. |
| `financials` | Where the yearly numbers come from: the source, the upload time, what was filled from market data, notes, and the annual report pages. |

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
   │        a. fresh price and profile          ─► market_data_client ─► Yahoo Finance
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

## 7. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Financial upload](financial-upload.md) | The numbers of the organization's Excel file, merged in step 2. |
| uses | [Annual report values](annual-report.md) | The numbers read from the organization's annual report, added in step 3. |
| uses | Yahoo Finance | Price, profile, statements, quarters (`market_data_client.py`). |
| used by | [Peers](peers.md) | One summary for the company and one for every peer. |
| used by | [Estimates](estimates.md) | The history, the price, the share count and the P/E. |
| used by | [Annual report values](annual-report.md) | `get_company()` gives the known numbers the pages are checked against. |
| used by | Chat | The tool `get_company_summary`. |

## 8. What is saved and for how long

| Data | Table | How long it is used |
|---|---|---|
| Price and profile | `companies` | Never reused. Fetched on every request. |
| Statements and the last quarters | `financial_records` | 24 hours (`CACHE_HOURS`) |
| Ratios and valuation | not saved | Calculated again on every request |

`companies` and `financial_records` are public market data, the same for everyone, so they have no organization.

## 9. Rules the code always follows

- **No invented numbers.** A number that is missing or cannot be calculated is `null`. It is never zero and never a guess.
- **Calculation is code.** Every ratio is calculated in plain Python. The LLM never calculates.
- **Every number has a label.** Period, source, fetch time and price time are sent with the answer.
- **The price is always current.** It is fetched on every request and sent with its time.
- **The organization comes from the login token**, never from the request.
- **No advice.** No buy, sell or hold rating and no price target.

## 10. Known limits

- Yahoo Finance is read through the unofficial `yfinance` library. It can change or fail without notice, and the data is not guaranteed.
- Without an uploaded file there are only about four years.
- ROCE is on reported profit. ROCE before exceptional items exists only for years an annual report was read for. For one checked year (March 2025) our ROCE is 20.49% where a public site shows 21%; the annual report shows no exceptional item in that year, so the reason is not known.
- The trailing EPS adds up the basic EPS of four quarters. A site that uses the diluted EPS shows a slightly lower number.
- Working capital days are not calculated.
- EBITDA is after one-off items, so it can differ a little from a broker report that removes them.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Change how a ratio is calculated | `backend/app/services/ratio_service.py` |
| Change which numbers are read from Yahoo | the item lists in `backend/app/integrations/market_data_client.py` |
| Change how long statements are used | `CACHE_HOURS` in `backend/app/services/company_service.py` |
| Change how the sources are merged | `backend/app/services/financial_merge_service.py` and `add_annual_report_values()` in `company_service.py` |
| Change the text of a note | `financial_merge_service.py`; the lender note is `LENDER_NOTE` in `company_service.py` |
| Change which companies count as lenders | `LENDER_INDUSTRY_PREFIXES`, `LENDER_MIN_INTEREST_SHARE_PCT` in `company_service.py` |
| Change which ratios are hidden for lenders | `NOT_FOR_LENDERS` in `ratio_service.py` |
| Change what the chat tool tells the LLM | `format_summary()` in `backend/app/tools/company_tools.py` |
| Change the fields of the answer | `backend/app/schemas/company.py` |
