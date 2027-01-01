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
| `company` | Name, exchange, currency, sector, industry, price with its time, 52-week high and low, the two share counts (the class behind the ticker, and the whole company), source and fetch time. |
| `valuation` | Market cap with its currency (pounds for a share priced in pence), P/E on the last year, trailing P/E on the last four quarters, and where the quarters come from. |
| `years` | One row per year: revenue, EBITDA, net income, free cash flow, growth, margins, ROE, ROCE, ROCE before exceptional items, return on assets, debt to equity, debtor days, inventory days, days payable, cash conversion cycle, working capital days. |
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
   │  7. conversion_problem(), equity_warning(),       the checks on the market data
   │     share_count_warning()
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
| Working capital days | (current assets − current liabilities − cash) ÷ revenue × 365 |
| Market cap | price × number of shares of the whole company (every class of shares) |
| P/E | price ÷ EPS of the latest year |
| Trailing P/E | price ÷ EPS of the last four quarters |

Three of these need the annual report: days payable, the cash conversion cycle and ROCE before exceptional items. Without it they are "not available".

- **Days payable** needs trade payables. The Excel file has no such row, and the market data's "accounts payable" also holds supplier's acceptances, which gave 79 days on a real company where trade payables alone give 48.
- **Working capital days** leave the cash out: it lies in the bank and is not tied up in the business. Current liabilities are taken whole, short-term borrowings included. The Excel file has no current assets and no current liabilities, so with an uploaded file these two come from the market data (only in a year where the sales of both sources agree) and the cash comes from the file. The answer lists them under `filled_from_market`. A year without one of the four numbers is "not available". The number is also left out in a year in which the company holds short-term investments (mutual funds, deposits for less than a year) worth more than 3 days of sales, and a note of the answer names these years. Such investments are current assets but not cash, so the formula does not take them off, and the market data does not say how much of them is used in the business (`MAX_INVESTMENT_DAYS`; the check below shows why).
- **ROCE before exceptional items** uses the profit line the annual report prints. The code never adds or subtracts an exceptional item itself.
- **Trailing P/E** adds up four quarters in a row. The quarters come from the uploaded file, unless the market data has a newer quarter. The answer says which.
- **Number of shares:** the live count of the market data for the whole company, every class of shares (`share_count()`). When the market data has only the count of the class behind the ticker, that one is used. When it has none, the count of the newest balance sheet is used. Market cap, the estimated EPS and a trailing EPS made from quarterly profits all divide by this one count. See "Two share counts" in section 7.

Checked on one real company (Jamna Auto Industries, year to March 2026) against a public financial site:

| Ratio | Ours | The site |
|---|---|---|
| Debtor days | 11.05 | 11 |
| Inventory days | 74.03 | 74 |
| Days payable | 47.65 | 48 |
| Cash conversion cycle | 37.43 | 37 |
| ROCE before exceptional items | 26.09% | 26% |

Working capital days of the same company, four years:

| Year to March | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| Ours | 31.10 | 24.60 | 6.04 | 5.26 |
| The site | 31 | 25 | 6 | 5 |

We do not know the site's own formula: its help pages do not give one. Several ways of counting the working capital were tried on these four years, and this one is the one that gives the site's numbers.

A second company (Bosch, checked on 31 December 2026) showed where the formula stops working. Bosch holds large short-term investments and deposits; Jamna Auto holds almost none.

| Year to March | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| The formula (cash from the file) | 42.86 | 92.08 | 87.75 | 108.40 |
| Cash and short-term investments of the market data taken off | 26.0 | 31.5 | 4.1 | 0.5 |
| The site | 26 | 75 | 78 | 68 |
| Short-term investments in days of sales | 57.9 | 63.8 | 86.8 | 108.0 |

Neither way gives the site's numbers. The market data puts mutual funds, bank deposits and deposits with other companies into one row, and the site evidently takes off only a part of it. Taking off the current investments that data sites publish for Bosch (690, 797, 870 and 2,181 crore, not checked against the annual report) gives 26.0, 74.7, 70.2 and 68.7 days: close in three years, 8 days off in one. So for a company like this the app shows no number instead of a doubtful one. Of seven companies looked at (Jamna Auto, Bosch, Gabriel India, Sun Pharma, Maruti Suzuki, TCS, Tata Steel), only Jamna Auto stays under the limit of 3 days in every year; Tata Steel does in two of four years. The limit is a choice, not a proven value.

The same check on Bosch for ten years (March 2017 to March 2026): debtor days and inventory days are the same as the site's in every year, after rounding. ROCE is the same in four of the nine years that have one (2019, 2022, 2023, 2025), about one point away in 2018 and 3 to 8 points away in the other four (2020, 2021, 2024, 2026); a likely reason is exceptional items, which our ROCE on reported profit includes. This reason was not checked against the annual report. (2018 to 2020 have a ROCE since 1 January 2027: the file leaves the Borrowings cell of 2017 to 2019 empty, and the debt of those years is now saved as zero because the file's own balance sheet proves it.)

## 6. Banks, lenders and insurers

For these companies interest is the main cost and deposits are counted as borrowings. EBITDA, free cash flow, debt to equity, ROCE, debtor days, inventory days, days payable, the cash conversion cycle and working capital days come out as nonsense, so they are set to "not available" and the summary carries a note. Return on assets is shown instead.

How a lender is recognised (`company_service.is_lender()`):

- The Yahoo industry starts with `Banks`, `Insurance -`, `Mortgage Finance` or `Financial Conglomerates`.
- The industry `Credit Services` holds both lenders and payment networks. There the company is a lender when its interest expense is at least 10% of its revenue.

## 7. Checks on the market data

Market data can be inconsistent in itself. Four cases were found on real companies, and the code now looks for all of them. A check never changes a number of the statements. It leaves out what would be wrong and tells the reader in the notes. The notes below are also sent on their own, in `warnings`.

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

**Two share counts.** The market data holds two share counts. One counts the class of shares behind the ticker. The other counts the whole company, every class and every listing, in shares of this ticker. For a company with one class of shares the two are the same number. For Alphabet they are not: the ticker `GOOGL` alone is 5,888 million shares, the whole company 12,294 million. Price times the first count gave a market cap of 48% of the real one, and the estimated EPS came out at about double.

`share_count()` takes the count of the whole company first. When the two counts differ by more than 1%, `share_classes_note()` adds a note with both counts to `financials.notes` (it is information, not a warning, so it is not in `warnings` and not in a peer row).

A free scan of 207 real listings (29 December 2026) shows how common this is, and that the count of the whole company is the right one:

| | Count |
|---|---|
| Listings scanned | 207 |
| The two counts differ by more than 1% | 64 |
| Market cap on the one class, as a share of the market data's own market cap | 12% to 98%, half of them below 64% |
| ...of these, with a share count of their own in the statements (net income ÷ basic EPS of the same year) | 60 |
| Count of the whole company within 10% of the statements' own count | 56 of 60 |
| Count of the one class within 10% of the statements' own count | 8 of 60 |

Price times the count of the whole company is the market cap the market data states itself, for all 207. Among the 64 are Alphabet, Meta, Berkshire Hathaway, Visa, Nike, Samsung Electronics, Volkswagen, Novo Nordisk, Petrobras, Itaú and Rio Tinto.

`share_count_warning()` checks the choice. It is only made when the two counts differ. It divides the net income of the newest year by the basic EPS of the same year: that is the share count the statements themselves divide by. When the count of the whole company is more than 25% away from it (`SHARE_COUNT_LIMIT_PCT`), a warning gives both numbers and says that market cap and the estimated EPS may be off. In the scan this is one company: for Fox the market data counts 568 million shares, the statements divide by 431 million, and the balance sheet shows 420 million.

- The profit and the EPS must be of the same year. For one real company the newest year had an EPS and no profit yet; dividing the profit of the year before by it would give a wrong share count.
- An EPS below 0.10 is not divided by: it is printed too roughly. A profit with a negative EPS gives no count either.
- The numbers are not changed and nothing is left out: the app cannot say which of the two is wrong.

The [peers](peers.md) table carries the warnings of every row, and the [report writer](report-writer.md) prints them in the notes of the report.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Financial upload](financial-upload.md) | The numbers of the organization's Excel file, merged in step 2. |
| uses | [Annual report values](annual-report.md) | The numbers read from the organization's annual report, added in step 3. |
| uses | [Shareholding pattern](shareholding.md) | The tables read from the organization's annual report, in the field `shareholding`: the newest date first, each with its rows as printed, its document and its page. Empty until a report was read. No number of the summary is calculated from them. |
| uses | Yahoo Finance | Price, profile, statements, quarters (`market_data_client.py`). |
| contains | [Exchange rate](exchange-rate.md) | The rate between the statement currency and the price currency, and the check of the converted P/E. |
| used by | [Peers](peers.md) | One summary for the company and one for every peer. |
| used by | [Estimates](estimates.md) | The history, the price, the share count and the P/E. |
| used by | [Annual report values](annual-report.md) | `get_company()` gives the known numbers the pages are checked against. |
| used by | [Shareholding pattern](shareholding.md) | `get_company()` gives the name of the company, and the saved records give the year ends and the share counts a table is checked against. |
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
- ROCE is on reported profit. ROCE before exceptional items exists only for years an annual report was read for. For one checked year (March 2025) our ROCE is 20.49% where a public site shows 21%; the annual report shows no exceptional item in that year. A likely reason was found on 31 December 2026, by arithmetic on the printed consolidated statements of that company's annual reports for two years: the uploaded file gives one number for borrowings, supplier's acceptances and lease liabilities together (the three printed lines add up to it, to the lakh), and the ratio fits the site in both years only when the lease liabilities are left out of the capital employed: 20.64% for March 2025 and 26.29% for March 2026, against 20.44% and 26.04% with them. The file does not split the number, so the app cannot leave them out. This rests on two years of one company, and the site's own formula was not read: it is likely, not proven, and no rule was built on it.
- The trailing EPS adds up the basic EPS of four quarters. A site that uses the diluted EPS shows a slightly lower number.
- Working capital days need current assets and current liabilities, and only the market data has them. So there are about four years of them, also with an uploaded file of ten years. A company whose market statements are in another currency than its uploaded file gets none (Infosys): rupees of cash are never mixed with dollars of current assets.
- With an uploaded file the working capital days mix two sources: cash from the file, current assets and current liabilities from the market data. The answer says so (`filled_from_market`), and nothing is filled in when the sales of the two sources do not agree.
- The formula of the working capital days fits a public site on one company and four years (section 5), and with the market data's own cash the result there is about one day higher. It does not fit a company with large short-term investments (Bosch), so such a company gets no number at all. Most large companies hold such investments, so many companies have no working capital days. To give them a number, the current investments and the bank balances would have to be read from the balance sheet in the annual report; that is not built.
- The check for short-term investments rests on one row of the market data. A company that holds such investments under another row is not caught, and its number can be too high.
- An empty Borrowings cell in the Excel file is saved as a debt of zero only when the file's own balance sheet proves it, and an empty Interest cell only when the profit and loss rows prove it and the year ends without debt ([financial-upload.md](financial-upload.md#4-what-is-read-from-the-file)). Without the proof the year has no debt to equity and no ROCE. With it, Bosch has a ROCE of 21.79%, 24.64% and 10.78% for March 2018, 2019 and 2020, where a public site shows 23%, 25% and 18%; the gaps of 2018 and 2020 were not explained. The first year of a file never has a ROCE, because the average capital needs the year before (Bosch, March 2017, where the site shows 26%).
- A company whose statements and share price are in different currencies gets its P/E on an EPS converted at today's rate. When there is no rate, when the company made a loss, or when the converted P/E does not fit the market data's own, it has no P/E. A wrong currency label is only found between two currencies that are far apart in value. The limits are in [exchange-rate.md](exchange-rate.md#11-known-limits).
- The count of the whole company is the market data's own number, and it values every class of shares at the price of this ticker. When the classes trade at different prices the market cap is a little off: for Petrobras the preferred share `PETR4.SA` gives a count 6% above the statements' own, for Samsung Electronics 3% below. Four listings were 10% or more away (Fox 32%, Baidu 16%, Pinterest 15%, NIO 10%); only beyond 25% is there a warning.
- The share count check needs a profit and an EPS of the same year in the statements. 4 of the 64 listings with two counts had none that could be used, so their count is not checked.
- A company with one class of shares is not checked against the statements' own count. The balance sheet count cannot be used for it: for a share that is a bundle of local shares (an ADR) it counts the local shares.
- The equity check was set on 18 real companies. That is a small sample, and the 25% limit is a choice, not a proven value.
- EBITDA is after one-off items, so it can differ a little from a broker report that removes them.

## 12. Where to change what

| I want to... | Open |
|---|---|
| Change how a ratio is calculated | `backend/app/services/ratio_service.py` |
| Change which numbers are read from Yahoo | the item lists in `backend/app/integrations/market_data_client.py` |
| Change how long statements are used | `CACHE_HOURS` in `backend/app/services/company_service.py` |
| Change how long a price is reused | `PRICE_CACHE_SECONDS` in `company_service.py` |
| Change the checks on the market data or their texts | `currency_warning()`, `converted_note()`, `conversion_problem()`, `PE_CHECK_FACTOR`, `reads_as_price_currency()`, `wrong_label_note()`, `equity_warning()`, `EQUITY_GAP_LIMIT`, `share_count_warning()`, `SHARE_COUNT_LIMIT_PCT` in `company_service.py` |
| Change which share count is used, or the note about it | `share_count()`, `share_classes_note()`, `SHARE_CLASS_LIMIT_PCT` in `company_service.py` |
| Change anything about the exchange rate | see [exchange-rate.md](exchange-rate.md#12-where-to-change-what) |
| Change how the sources are merged | `backend/app/services/financial_merge_service.py` and `add_annual_report_values()` in `company_service.py` |
| Change the text of a note | `financial_merge_service.py`; the lender note is `LENDER_NOTE` in `company_service.py` |
| Change which companies count as lenders | `LENDER_INDUSTRY_PREFIXES`, `LENDER_MIN_INTEREST_SHARE_PCT` in `company_service.py` |
| Change which ratios are hidden for lenders | `NOT_FOR_LENDERS` in `ratio_service.py` |
| Change when working capital days are left out | `MAX_INVESTMENT_DAYS` in `ratio_service.py`; the note is `working_capital_days_note()` in `company_service.py`; the row taken from the market data is `short_term_investments` in `market_data_client.py` |
| Change what the chat tool tells the LLM | `format_summary()` in `backend/app/tools/company_tools.py` |
| Change the fields of the answer | `backend/app/schemas/company.py` |
