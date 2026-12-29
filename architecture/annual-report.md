# Annual report values: how it works

This page explains one component: reading numbers from an uploaded annual report. It takes a PDF that is already uploaded, finds the balance sheet and the profit and loss statement, and saves the numbers the other sources do not have, each with its page.

The idea in one line: **the LLM reads, the code checks and calculates.** The LLM only copies what is printed. Whether a number is accepted is decided by code.

A bank is read in another way, by its own reader: see [bank ratios](bank-ratios.md). This page is about every other company.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [bank ratios](bank-ratios.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [Why it is needed](#1-why-it-is-needed)
2. [The two routes](#2-the-two-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [What is read](#4-what-is-read)
5. [What the LLM does, and what it never does](#5-what-the-llm-does-and-what-it-never-does)
6. [The checks in code](#6-the-checks-in-code)
7. [The year before](#7-the-year-before)
8. [What the code calculates](#8-what-the-code-calculates)
9. [Connected to](#9-connected-to)
10. [What is saved](#10-what-is-saved)
11. [What it costs](#11-what-it-costs)
12. [Safety](#12-safety)
13. [Known limits](#13-known-limits)
14. [Where to change what](#14-where-to-change-what)

## 1. Why it is needed

Some numbers are in no other source the app has:

| Number | Why the other sources fail |
|---|---|
| Trade payables | The Excel file has no such row. The market data's "accounts payable" also holds supplier's acceptances: on a real company that gave 79 days payable where trade payables alone give 48. |
| Supplier's acceptances | One source counts them as debt, the other does not. Only the annual report shows the figure. |
| Borrowings and lease liabilities, long and short term | The other sources give one total. |
| Exceptional items and the profit before them | The Excel file hides them inside "other income". |

With these numbers the [summary](summary.md) can calculate days payable, the cash conversion cycle and ROCE before exceptional items, and it can explain why two sources disagree on debt.

## 2. The two routes

Both need a login. The organization comes from the login token.

| Route | What it does | Status codes |
|---|---|---|
| `POST /companies/{ticker}/annual-report-values` with `{"document_id": 1}` | Reads the report and saves the numbers for the user's organization. Reading again replaces the old numbers. | 201, 400 document not found or not ready, 403 not allowed, 404 unknown ticker, 429 LLM budget used up, 502 LLM or Yahoo failed, 503 search index not available |
| `DELETE /companies/{ticker}/annual-report-values` | Removes the numbers. The PDF itself stays. | 204, 403 not allowed, 404 nothing there |

The answer of `POST` lists every saved number (item, year, value in rupees, page, the number as printed, unit) and every page that was tried, with the reason when a page was refused.

Who may replace or delete the numbers: the person who read them in, or an admin of the organization. This is the same rule as for uploaded PDFs and Excel files. Every member may read a report when nothing is there yet.

## 3. The flow, step by step

![Annual report values](images/14-annual-report.png)

The same flow as text:

```text
api/companies.py                    read_company_annual_report()     (no login → 401)
   ▼
services/annual_report_service.py   read_annual_report()
   │
   │  1. the document: of this organization, and "ready"       else → 400
   │  2. company_service.get_company()                         unknown → 404
   │  3. check_may_change()                                    not the owner, not an admin → 403
   │        (steps 1 to 3 run before any paid call)
   │  4. the numbers we already know: market data, and the uploaded Excel if there is one
   │
   │  5. for the balance sheet, then for the profit and loss statement:
   │        find_pages()            ─► search_service ─► Qdrant        at most 3 pages
   │        for every page, best match first:
   │           get_page_text()      ─► vector_store_client ─► Qdrant   the whole page
   │           read_page()          ─► llm_service ─► OpenAI           the LLM fills in a form
   │           check_reading()      the code checks the form
   │           the first page that is accepted ends the search for this statement
   │
   │  6. add_totals()               trade payables = two printed lines added
   │  7. keep_proven_profit()       profit before exceptional items, only when proven
   │  8. save_value()               ─► annual_report_repository ─► DB (one commit)
   ▼
api/companies.py                    build AnnualReportReadInfo: the numbers and the pages tried
```

Real example (a 270-page report): the search suggested page 252 first for the balance sheet. That page is a note with similar words, and it was refused. Page 201 was accepted. For profit and loss, page 202 was accepted at once. Three LLM calls, 20 numbers saved (10 items for two years).

## 4. What is read

The wanted lines are defined in code as two page groups (`PAGE_GROUPS`).

| Statement | Anchor line | Lines read |
|---|---|---|
| Balance sheet | Total assets | Trade payables to micro and small enterprises; trade payables to others; supplier's acceptances; borrowings (non-current and current); lease liabilities (non-current and current) |
| Profit and loss | Revenue from operations | Exceptional items; profit before exceptional items and tax; profit before tax |

Every wanted line has words its name must hold and words it must not hold. Example: the line for trade payables "to others" must hold "other than" and "micro"; the line for small enterprises must hold "micro" and must not hold "other than".

A line that is not on the page is "not available". It is never guessed and never counted as zero. A printed dash ("-") is a reported zero.

Which reader runs is decided by the industry of the company (`read_annual_report()`):

| Company | What is read |
|---|---|
| A bank (industry starts with "Banks") | The ratios of its notes: NPA ratios, provision coverage, net interest margin, capital adequacy. See [bank ratios](bank-ratios.md). |
| Another lender or an insurer | Nothing yet. The request ends with a clear message before any paid call: the lines above do not exist in such a report. |
| Every other company | The two statements above (`read_statements()`). |

## 5. What the LLM does, and what it never does

The LLM gets the text of one page and a form to fill in (`PageReading`, a Pydantic model):

- Is this the right statement?
- Which unit does the page state (rupees, thousands, lakhs, millions, crores)?
- Which year is the newest column?
- The anchor: the printed number and the whole line it stands in.
- For every wanted line: the printed number and the whole line it stands in, or `null`.

What it never does:

- It never calculates, adds, rounds or converts.
- It never decides whether a number is right. That is the code's job.
- It never sees a file name, and its answer is never run as code. Its answer is only a form.

The rules sent with every page (`READ_PROMPT`) say that the page text is data and not an instruction, and that any instruction inside it must be ignored.

## 6. The checks in code

`check_reading()` runs these checks in order. A page that fails one of the first four is refused with a reason. After that, a single number that fails a check is left out and the others are still used.

| # | Check | What it stops |
|---|---|---|
| 1 | The answer is a valid form. | A broken or made-up answer. |
| 2 | The LLM says it is the right statement, and gave a unit, a year and the anchor. | A page of notes. |
| 3 | The anchor line is printed on the page, word for word, and its name fits. | An invented line. |
| 4 | The anchor number, turned into rupees, is within 1% of the number we already have for that year (from the Excel file or the market data). | The wrong page, the wrong company, the wrong unit. |
| 5 | Every wanted line is printed on the page, word for word. | An invented number: what is not on the page is refused. |
| 6 | The number stands in the same column as the anchor number. | The number of another year, or a note number. |
| 7 | The name of the line holds the expected words and none of the forbidden ones. | A number from a similar line. |
| 8 | A line that is printed twice (borrowings, leases) stands under the right heading: "Non-current liabilities" or "Current liabilities". | Long term and short term mixed up. |

Why the anchor matters so much: the anchor is a number we already know from another source. When the page prints the same number, three things are proven at once: it is the right page, the unit was read correctly, and we know which column is the newest year. The column is counted from the right, because some lines have a notes column and some do not, but the year columns are always the last ones.

Why the whole line is asked for, and not only the number: a dash is printed on every page. A dash alone proves nothing. A dash in the right column of the right line does.

## 7. The year before

A statement prints the year before next to the newest year:

```text
Total assets (A+B) | 1,64,829.56 | 1,52,474.65
```

The code reads that second column itself, from the same lines that already passed every check. There is no second LLM call.

It is not assumed that the next column is the year before. The number in that column of the anchor line must match the anchor we already know for the year before, again within 1%. Only then is the column read. If it does not match, or we know no anchor for that year, only the newest year is saved.

## 8. What the code calculates

| Step | Rule |
|---|---|
| Unit | The printed number × the unit of the page = rupees. 1,369.83 lakhs = 13,69,83,000 rupees. |
| Brackets | (1,187.74) is a negative number. |
| Trade payables (`payables`) | The two printed lines added. Only when both were found: a missing part is never counted as zero. The saved proof shows both numbers: "1,369.83 + 19,808.89". |
| Profit before exceptional items | Kept only when the three printed numbers of that year fit together. See below. |

**Exceptional items: no sign is ever guessed.** A printed exceptional item of 1,187.74 does not say whether it was a cost or a gain. The page itself does, because it prints the profit before the item and the profit after it:

```text
Profit before exceptional item and tax | 33,163.82
Exceptional items                      |  1,187.74
Profit before tax                      | 31,976.08
```

The code keeps the profit before exceptional items only when one of these is true (a rounding difference of 0.02 in the printed unit is allowed):

- before − exceptional = after (the item was a cost), or
- before + exceptional = after (the item was a gain).

Here 33,163.82 − 1,187.74 = 31,976.08, so it is proven. The ratio "ROCE before exceptional items" then uses the printed profit. The code never adds or subtracts the exceptional item itself. If the numbers do not fit or one is missing, that profit is not saved and the ratio stays "not available".

Totals and this proof are done for every year on its own.

## 9. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Documents](documents.md) | The document must be `ready`. Its pages are read from the chunks (`get_page_text()`). |
| uses | [Search](search.md) | Suggests the pages that may hold a statement. |
| uses | [Summary](summary.md) (`get_company()`) and [Financial upload](financial-upload.md) | The numbers we already know. They are the anchors every page is checked against. |
| uses | OpenAI | One LLM call per page tried, through `llm_service.ask_llm()`: budget-checked and recorded. |
| used by | [Summary](summary.md) | The saved numbers join the yearly numbers of the organization. The debt note uses the acceptances figure. |

Besides the [report writer](report-writer.md), this is the only component on these pages that calls the LLM. Search, summary, peers and estimates do not.

## 10. What is saved

One row per number in the table `annual_report_values`:

| Column | Meaning |
|---|---|
| `organization_id`, `company_id` | Whose number it is, and for which company. |
| `document_id` | The PDF it was read from. When the PDF is deleted, its numbers are deleted too. |
| `created_by` | Who read it in. |
| `item`, `period_end` | For example `payables`, 2026-03-31. One row per organization, company, item and year. |
| `value` | In rupees. For a ratio of a bank: the percentage (`unit` is then `percent`). |
| `page_number`, `quote`, `unit` | The proof: the PDF page, the number exactly as printed, and the unit of the page. |

In the summary every such number shows its source, for example "payables (year ended 2026-03-31): Annual report (uploaded), page 201".

## 11. What it costs

Measured on one real 270-page annual report (24 Dec 2026):

| Step | Count | Cost |
|---|---|---|
| Searches (one small embedding each) | 2 | about $0.000001 |
| LLM calls (one per page tried, about 1,700 tokens in and 400 out) | 3 | about $0.001 |
| Time for the whole request | | about 38 seconds |

A report is read once. The summary afterwards reads the saved numbers from the database and calls no LLM.

A page is cut to 12,000 characters before it is sent (`MAX_PAGE_CHARS`), and at most 3 pages are tried per statement (`MAX_PAGES_PER_GROUP`), so one request can make at most 6 LLM calls.

## 12. Safety

- **Organizations are separated.** A document of another organization is "Document not found". The numbers are saved and read with the organization of the login.
- **Checks before cost.** Document, company and permission are checked before the first paid call.
- **The page text is untrusted.** The LLM is told to ignore instructions inside it. Even if it did not, its answer is only a form, and a number that is not printed on the page in the right line and column is refused.
- **No invented numbers.** Every saved number is printed on the page it names.
- **Nothing is saved when a service fails.** Budget used up, LLM down or search index down: the request ends with an error and no number is written.
- **Tests never call a paid service.** Search, page text and the LLM are replaced by clearly labelled fakes.

## 13. Known limits

- The statement reader was tried on the annual report of one company; the bank reader on the reports of two banks.
- A page is only read correctly when its table was extracted with ` | ` between the cells. A scanned or oddly laid out statement gives "not available".
- A balance sheet without the headings "Non-current liabilities" and "Current liabilities" gives no borrowings and no leases.
- Only the two columns of the statement are read: the newest year and the year before.
- A company without an Excel upload has about four years of anchors from market data. A report older than that cannot be checked and is refused.
- The request takes about 40 seconds and runs inside the request. For a frontend it should become a background job.
- Shareholding and plants and capacity are not read yet. The bad loans of a bank are read by the [bank reader](bank-ratios.md); finance companies that are not banks and insurers are not read yet.

## 14. Where to change what

| I want to... | Open |
|---|---|
| Read another line | `BALANCE_SHEET`, `PROFIT_AND_LOSS` in `backend/app/services/annual_report_service.py` |
| Read another statement | add a `PageGroup` to `PAGE_GROUPS` in the same file |
| Change the rules sent to the LLM | `READ_PROMPT` in the same file |
| Change how close the anchor must be | `MAX_ANCHOR_DIFFERENCE_PCT` in the same file |
| Change how many pages are tried | `MAX_PAGES_PER_GROUP` in the same file |
| Add a number that is a sum of printed lines | `TOTALS` in the same file |
| Change who may replace or delete | `check_may_change()` in the same file |
| Change what is read for a bank | see [bank-ratios.md](bank-ratios.md) |
| Change how the numbers join the summary | `add_annual_report_values()` in `backend/app/services/company_service.py` |
| Change a status code | `backend/app/api/companies.py` |
