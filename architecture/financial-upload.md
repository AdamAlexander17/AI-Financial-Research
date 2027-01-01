# Uploaded financials: how it works

This page explains how a user gives the app a company's own numbers as an Excel file, and how those numbers are used next to the market data.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [Why upload a file](#1-why-upload-a-file)
2. [The two routes](#2-the-two-routes)
3. [What one upload does, step by step](#3-what-one-upload-does-step-by-step)
4. [What is read from the file](#4-what-is-read-from-the-file)
5. [How the file and the market data are put together](#5-how-the-file-and-the-market-data-are-put-together)
6. [Warnings and notes](#6-warnings-and-notes)
7. [Banks, lenders and insurers](#7-banks-lenders-and-insurers)
8. [Connected to](#8-connected-to)
9. [Safety](#9-safety)
10. [What is saved](#10-what-is-saved)
11. [Known limits](#11-known-limits)
12. [Where to change what](#12-where-to-change-what)

## 1. Why upload a file

Yahoo Finance gives about four years of statements. A Screener Excel export of the same company gives ten years and ten quarters. With the file, the summary and the estimates stand on a longer history.

The user downloads the export from Screener and uploads it. The app never fetches anything from Screener itself.

A file the user uploads is the most trusted source: where the file and the market data both have a number, the file's number is used.

## 2. The two routes

Both need a login. The organization comes from the login token.

| Route | What it does | Status codes |
|---|---|---|
| `POST /companies/{ticker}/financials` | Reads the file and saves its numbers for the user's organization. A second upload for the same company replaces the first. | 201, 400 file cannot be read, 403 not allowed, 404 unknown ticker, 502 Yahoo failed |
| `DELETE /companies/{ticker}/financials` | Removes the upload. The summary uses market data again. | 204, 403 not allowed, 404 nothing uploaded |

Who may replace or delete an upload: the person who uploaded it, or an admin of the organization. This is the same rule as for uploaded PDFs. Every member may upload when nothing is there yet.

## 3. What one upload does, step by step

![Uploaded financials: from a Screener Excel export to the company summary](images/11-financial-upload.png)

The same flow as text:

```text
api/companies.py                      upload_company_financials()   (no login → 401)
   ▼
services/financial_upload_service.py  upload_screener_excel()
   │
   │  1. size checks                    empty or more than 2 MB → 400
   │  2. screener_excel_service         read_screener_excel()      bad file → 400
   │                                    to_financial_values()      yearly numbers, in rupees
   │  3. company_service.get_company()  ─► market_data_client ─► Yahoo   (unknown → 404)
   │  4. check_may_change()             not the uploader and not an admin → 403
   │  5. market statements in another currency than the share price?
   │        company_service.average_rates()   the average rate of each year, fetched once
   │     cross_check()                  sales of the file against the market data → warnings
   │     layout_warnings()              untested template version, rows not found → warnings
   │  6. save_upload()                  ─► financial_upload_repository ─► DB (one commit)
   ▼
api/companies.py                      build FinancialUploadInfo: years, first and last year, warnings
```

Nothing runs in the background. The file is read in memory and is not kept on disk.

## 4. What is read from the file

A Screener export keeps all raw numbers in one sheet called `Data Sheet`. Money is in Rs. crore; the app saves rupees, like the market data. (Checked on a real company: sales of 2,611.59 in the file are Rs. 2,61,158.73 lakhs in the annual report.)

| Section in the file | What is taken |
|---|---|
| `PROFIT & LOSS` | Sales, depreciation, interest, profit before tax, tax, net profit, other income, dividend |
| `BALANCE SHEET` | Share capital, reserves, borrowings, total assets, receivables, inventory, cash, number of shares |
| `CASH FLOW:` | Cash from operating activity |
| `Quarters` | Sales and net profit of every quarter (for the trailing P/E) |
| `DERIVED:` | Share count adjusted for splits and bonus issues |

Numbers the file does not have as a row are calculated in code:

| Number | Formula |
|---|---|
| EBIT | profit before tax + interest − other income |
| Cost of goods sold | raw material cost − change in inventory |
| EPS | net profit ÷ adjusted number of shares |
| Equity | share capital + reserves |
| Total liabilities | total assets − equity |

An empty cell is "not available". It is never saved as zero.

## 5. How the file and the market data are put together

`financial_merge_service.merge_records()` builds one list of yearly numbers:

- **The file's number wins** wherever the file has one.
- **Market data fills a gap in a year of the file** (for example capital expenditure, which the file does not have), but only when the sales of both sources agree within 5% for that year. For a bank the market data has no sales, so net profit is compared instead.
- **Years only the market data has are kept.**
- **Every number keeps its source.** The summary says where the yearly numbers come from, when the file was uploaded, and which items were filled from market data.

The upload of one organization is never used for another organization.

The **peer comparison table** always uses market data for every row, also for a company with an upload. A file and the market data do not count debt the same way, so mixing them in one table would compare numbers that are not calculated alike. The table says so in its `basis` field.

The **estimates** do use an upload, for the company itself and for the growth of its peers (see [estimates.md](estimates.md)).

## 6. Warnings and notes

**Warnings** come once, in the answer of the upload. The file is still saved; the user decides.

| Warning | Meaning |
|---|---|
| Sales (or net profit) more than 5% away from market data in a year | The file may belong to another company. |
| No year in common | The file could not be checked. |
| No average exchange rate found | The market data statements are in another currency than the file and could not be converted, so the file could not be checked. |
| Template version not tested | Tested versions are listed in `TESTED_VERSIONS` (2.1 today). |
| Rows not found | A row our calculations read is not in the file at all. An empty row is normal and gives no warning. |

**Notes** come with every summary, as long as the upload is there:

| Note | When |
|---|---|
| Sales note | The sales warning above, repeated, so it cannot get lost. |
| Debt note | The file and the market data are more than 5% apart on debt. Real example: the file counts supplier's acceptances as borrowings, the market data does not (149.74 against 11.91 crore). When an annual report was read and its acceptances figure explains the gap, the note names the figure and its page (see [annual-report.md](annual-report.md)). |
| Receivables note | The same for receivables. Real example: the file adds work that is done but not yet billed. |
| Lender note | The company is a bank, lender or insurer (next section). |

The app only compares and reports. It never changes a number to make two sources agree.

**A company whose market data is in another currency.** Infosys trades in rupees, and the market data gives its statements in US dollars. The file is in rupees. For the check, the market data's sales of each year are converted at the average exchange rate of that year; the limit stays at 5%. The file of Infosys fits within half a percent in all four years; the files of three other companies, tried for Infosys, are 50% to 98% away and are warned about. The rates are fetched during the upload and saved, so every summary can repeat the check without an outside call. Nothing else changes for such a company: none of the market statements is merged into the file's years, and debt and receivables are not compared. How the rate is calculated is in [exchange-rate.md](exchange-rate.md#5-what-is-converted-and-what-is-not).

## 7. Banks, lenders and insurers

For these companies interest is the main cost and deposits are counted as borrowings, so EBITDA, free cash flow, debt to equity, ROCE, debtor days, inventory days, days payable, the cash conversion cycle and working capital days come out as nonsense. They are set to "not available" and the summary carries a note. Return on assets is shown instead.

How a lender is recognised (`company_service.is_lender()`):

- The Yahoo industry starts with `Banks`, `Insurance -`, `Mortgage Finance` or `Financial Conglomerates`.
- The industry `Credit Services` holds both lenders and payment networks. There the company is a lender when its interest expense is at least 10% of its revenue. Real numbers: lenders 15% to 60%, payment networks 1% to 2%.

Checked with real files of a bank, a non-bank lender and a life insurer.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Summary](summary.md) (`get_company()`) | The ticker must be a real company, and its market data is what the file is checked against. |
| uses | Yahoo Finance, through the summary | The market data for the cross-check. |
| uses | [Exchange rate](exchange-rate.md) | The average rate of each year, when the market data is in another currency than the file. |
| used by | [Summary](summary.md) | The file's numbers are merged with the market data. |
| used by | [Estimates](estimates.md) | A ten-year history for the company, and for a peer when the organization uploaded its file. |
| used by | [Annual report values](annual-report.md) | The file's numbers are the anchors the pages of the report are checked against. |
| not used by | [Peers](peers.md) | The comparison table stays on market data for every row. |

No LLM is called anywhere in this component.

## 9. Safety

- **Size:** more than 2 MB is refused before the file is opened.
- **Zip bomb:** an `.xlsx` file is a zip file. The sizes in the zip directory are added up before anything is unzipped; more than 5 MB or more than 200 parts is refused. A real export unzips to about 140 KB.
- **Rows and columns:** at most 500 rows and 30 columns are read.
- **File name:** only the name without a path is saved, cut to 255 characters. It is text typed by a user, so it is never given to the LLM.
- **No formulas are run.** Cells are read as values.
- **Isolation:** every query for an upload filters on the organization of the login.

## 10. What is saved

| Table | One row per | Notes |
|---|---|---|
| `financial_uploads` | organization and company | who uploaded it, file name, SHA-256 hash, company name found in the file, source text |
| `uploaded_financial_records` | number | statement, item, period end, value in rupees; deleted together with its upload |

The quarters are saved in the same table with the statement name `quarter`, so they can never be read as a year.

For a company in two currencies the upload also saves the average exchange rates it fetched, in `average_exchange_rates`. They are public market data and belong to no organization.

## 11. Known limits

- Only the Screener export layout is read. Template version 2.1 was tested on five real files: auto parts, IT services, a bank, a non-bank lender and a life insurer.
- The file has no capital expenditure, so free cash flow exists only for the years the market data covers.
- The file has no trade payables. Days payable and the cash conversion cycle stay empty until an annual report is read ([annual-report.md](annual-report.md)): the market data's "accounts payable" was checked against a real annual report and included supplier's acceptances, which gave 79 days where trade payables alone give 48.
- ROCE is calculated on reported profit. A site that leaves out exceptional items shows a slightly different number. ROCE before exceptional items needs the annual report.
- Bank ratios such as net interest margin or bad loans cannot be calculated from the file.
- An insurer's sales include gains and losses of its investments, so its growth swings with the share market.
- The total assets of the file can be smaller than the total a company prints: the file sets deferred tax assets and deferred tax liabilities off against each other (Infosys, March 2026: 1,54,288 against 1,55,967 crore). Ratios on total assets use the file's number. The annual report reader has a second proof for this case ([annual-report.md](annual-report.md#6-the-checks-in-code)).
- The check of a file against market data in another currency was run on one company (Infosys).

## 12. Where to change what

| I want to... | Open |
|---|---|
| Read another row from the file | the item lists in `backend/app/services/screener_excel_service.py` |
| Accept a new template version | `TESTED_VERSIONS` in the same file, after checking a real file |
| Change the size limits | `MAX_FILE_BYTES` in `financial_upload_service.py`; `MAX_UNZIPPED_BYTES`, `MAX_ROWS`, `MAX_COLUMNS` in `screener_excel_service.py` |
| Change who may replace or delete | `check_may_change()` in `backend/app/services/financial_upload_service.py` |
| Change how far two sources may be apart | `MAX_SALES_DIFFERENCE_PCT`, `MAX_DEBT_DIFFERENCE_PCT` in `backend/app/services/financial_merge_service.py` |
| Change the check of a file against market data in another currency | `upload_screener_excel()` in `financial_upload_service.py`; `convert_by_year()` in `financial_merge_service.py`; `average_rates()` in `company_service.py` |
| Change the text of a note | `financial_merge_service.py`; the lender note is `LENDER_NOTE` in `company_service.py` |
| Change which companies count as lenders | `LENDER_INDUSTRY_PREFIXES`, `LENDER_MIN_INTEREST_SHARE_PCT` in `backend/app/services/company_service.py` |
| Change which ratios are hidden for lenders | `NOT_FOR_LENDERS` in `backend/app/services/ratio_service.py` |
