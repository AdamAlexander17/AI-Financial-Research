# Shareholding pattern: how it works

This page explains one component: reading the shareholding pattern of a company (who holds its shares) from its uploaded annual report. It stands next to [annual report values](annual-report.md): something is read from the PDF, checked by code and saved with its page. One thing is different: **here code reads alone.** No LLM and no embedding is called, so reading a report costs nothing.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [bank ratios](bank-ratios.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it reads, and why code alone](#1-what-it-reads-and-why-code-alone)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The page as it was printed](#4-the-page-as-it-was-printed)
5. [How the table is found](#5-how-the-table-is-found)
6. [The checks in code](#6-the-checks-in-code)
7. [What is deliberately not read](#7-what-is-deliberately-not-read)
8. [Where the table shows up](#8-where-the-table-shows-up)
9. [What is saved](#9-what-is-saved)
10. [Connected to](#10-connected-to)
11. [What it costs](#11-what-it-costs)
12. [Safety](#12-safety)
13. [Trying it on real reports](#13-trying-it-on-real-reports)
14. [Known limits](#14-known-limits)
15. [Where to change what](#15-where-to-change-what)

## 1. What it reads, and why code alone

An annual report prints, in its part on corporate governance, a small table of who held the shares on the last day of the year:

```
Shareholding Pattern as on March 31, 2026
Category | No. of Equity Shares | Percentage (%)
Promoter and Promoter Group | 19,92,35,434 | 49.85
Mutual Funds | 1,61,23,549 | 4.03
...
Total | 39,97,11,135 | 100
```

**Why no LLM.** A ratio in a note or a number in a sentence has to be found and understood, and that is what the LLM is used for elsewhere. This table is different: it can prove itself. Its rows must add up to its total row, the total row must be 100, every percentage must fit the share count printed next to it, and the total must be the number of shares we already know for the company. Code can do all of that. An LLM would add cost and one more answer to check, and no proof.

**Why the names are kept as printed.** Every company names its categories in its own way. From real reports: "President of India", "ADS", "FIIs/FPIs", "Bodies Corporate (includes Government Companies, Clearing Members, Banks and Financial Institutions)". Sorting such rows into fixed groups (promoters, foreign investors, domestic institutions, public) would be a guess: the last name above belongs to no single group. So the app does not sort them. It shows the company's own words, and says so.

**A table that fails one check is left out.** The company then has no shareholding pattern in the app, which is the honest answer when a table cannot be proven.

## 2. The routes

All of them need a login. The organization comes from the token.

| Route | What it does |
|---|---|
| `POST /companies/{ticker}/shareholding` with `{"document_id": 12}` | Reads the report, saves every table that passes the checks, and answers with the saved tables and one note for every table that was found (status 201). |
| `DELETE /companies/{ticker}/shareholding` | Deletes the tables of the organization for this company (status 204). |
| `GET /companies/{ticker}/summary` | Its field `shareholding` holds the saved tables, the newest date first. It is empty until a report was read. |

The answer of a read:

| Field | Meaning |
|---|---|
| `tables` | The tables that were saved. Each has its date (`period_end`), its rows (`category`, `percent`, `quote`, `shares`), `total_shares`, and where it stands: `document_id` and `page_number`. |
| `pages` | One note for every table that was found in the report: the page, whether it was used, and the reason when it was not. |

A report in which no table is found, or only tables that fail a check, is **not an error**: the answer is 201 with an empty `tables`, and `pages` says why. Tables that were saved before stay as they are.

| Status | When |
|---|---|
| 400 | The document is not there (a document of another organization is "not found" too), it is not `ready`, its pages are not counted, or the report does not name the company. |
| 401 | No login. |
| 403 | A table is already there and the user is neither the person who read it in nor an admin. |
| 404 | `POST`: the ticker is not known. `DELETE`: the company has no shareholding pattern. |
| 422 | The body holds no document id. |
| 502 | The market data cannot be reached. |
| 503 | The vector store is not available. Nothing was saved. |

## 3. The flow, step by step

![Shareholding pattern](images/21-shareholding.png)

1. The user calls `POST /companies/{ticker}/shareholding` with the id of an uploaded annual report.
2. `read_shareholding()` checks first: the document belongs to the organization, it is `ready`, and its pages are counted. A table that is already there may only be replaced by the person who read it in or by an admin (`check_may_change()`), which is the rule of the [annual report values](annual-report.md).
3. `known_facts()` collects what we already know about the company: its year ends and its number of shares at each of them, from the market data and from the uploaded Excel file. The quarters of the file are left out: a quarter end is not a year end.
4. `scan_pages()` fetches every page of the report from the vector store, 50 pages in one request, and puts each page back together the way it was printed (section 4).
5. On every page `read_page_tables()` looks for the heading of the table and its date (section 5).
6. `read_lines()` reads the rows from the heading down to the total row.
7. `check_names()`, `check_percents()` and `check_shares()` decide whether the table is used (section 6).
8. For the report as a whole: a page read by OCR is not used, the report must name the company, and there is one table for one date (`one_table_per_date()`).
9. `save_table()` saves every row with its name and its percentage as printed, its share count and the page of the PDF. One commit saves all tables of the report.
10. The summary, the chat and the report show the saved tables (section 8).

## 4. The page as it was printed

An uploaded page is not stored as one text. It is cut into chunks of at most 400 tokens ([documents](documents.md)), and the cutting repeats lines on purpose: every chunk of a table page starts with the title of the table, and every chunk of a text page starts with the last lines of the chunk before it. That helps the search. For this reader it would be wrong: a row that stands twice is counted twice, and a title line in the middle of the rows looks like a line of text between them.

So two functions were added for readers that need the page itself:

| Function | What it gives |
|---|---|
| `vector_store_client.get_pages_pieces()` | The chunks of every page in their order, with two marks of the page: is it a table page (`has_table`), was it read by OCR (`from_ocr`). The same filter by organization and document as every other request. |
| `chunk_service.join_pieces()` | The lines of the page without the repeated ones. A repeated title or overlap is taken out only when exactly these lines stand at the start of the chunk. |

That `join_pieces()` undoes the cutting was tried on real reports before it was used (section 13).

## 5. How the table is found

**The heading** (`is_heading()`). A line that says "shareholding pattern", "pattern of shareholding" or "category (categories) of shareholders (shareholding)". PDFs break words in odd places ("Shar eholding pattern"), so the line is compared without its spaces. Not a heading for us:

- "Distribution of shareholding": under that name reports print how many holders own 1 to 5,000 shares, and so on.
- A heading that also says "preference", "debenture", "subsidiary", "top ten" or "top 10": another table with the same words.

**The date** (`dates_in()`). It stands in the heading or in one of the lines between the heading and the first row: "March 31, 2026", "31st March 2026" or "31.03.2026" (the day first). A heading without a date is not looked at any further and gets no note: without a date the table is of no use, and it is often another table.

**The total row** (`is_total()`). The first row under the heading that is called "Total", "Grand Total", "Total shareholding" or "Total (A+B+C)". It ends the table, and it says how many number columns the table has.

**The rows** (`split_row()`, `read_lines()`). A row is a name with exactly that many numbers at the end of its line. The last number is the percentage. When there is a column in front of it, that is the number of shares. Columns further to the left (a count of holders) are not used.

| What is printed | How it is read |
|---|---|
| `2,05,62,05,886*`, `49.85%` | A footnote mark or a percent sign behind a number is taken off. |
| `Promoters \| - \| -` | A dash or "Nil" that fills a cell behind the name is zero. A dash at the end of a line of words is not: "Institutions -" is a sub heading. |
| `1 \| President of India`, `(a) Mutual Funds` | The number of the row is not part of the name. |
| `Key Managerial Personnel*` | A footnote mark at the end of a name is taken off. |
| A name over two or three lines | See below. |

**A long name.** Some names run over two or three lines:

```
Bodies Corporate (includes Government Companies, Clearing Members,
Banks and Financial Institutions) | 68,704,562 | 0.96
```

The text above a row is put in front of its name only when it clearly goes on (`goes_on()`): a bracket is still open, the text ends with a comma, a slash, "&" or a joining word ("and", "of", "including"), or the row itself starts with a small letter. A row that holds numbers only takes its name from the lines above it. Text that only stands above a row can be anything (a sub heading, a footnote), and then the name of the row is not known: **the table is not read.**

## 6. The checks in code

For one table (`read_table_at()`). Each line is a reason a table is refused with:

| Check | What it stops |
|---|---|
| The heading names exactly one date. | A table of two years next to each other: the code cannot tell which column is which. |
| The date is a year end we know for the company, to the day. | A table of a quarter, of another company's year, or of a year we have no other numbers for. |
| A total row stands under the heading. | A table that cannot be added up. Reported only when at least three rows stand right under the heading; a sentence that just names the pattern gets no note. |
| Every row has as many number columns as the total row. | A row with an empty cell, or two rows that ran into each other. |
| No line of text between the rows that is not the first part of a name. | A sub heading or a footnote in the middle of the table: the name of the next row would not be known. |
| At least 3 rows and at most 40. | A scrap of a table. |
| No sub total among the rows ("Sub Total", "Total public shareholding"). | The long form with sub totals: its rows count some shares twice. |
| No row is a class of holding size ("1 - 5,000", "10,001 and above", "up to"). | The table by size under a heading of ours. |
| Every name holds only the characters a category name has, at least one letter, and at most 200 characters. | Text of an uploaded file that is something else than a name (section 12). |
| No name stands twice. | A table that was read wrongly, or two tables that ran together. |
| At least two rows hold a word shareholders are named with ("promoter", "mutual fund", "foreign", "individual", "bank", ...). | Another table that happens to add up to 100. |
| The total row is exactly 100. | A table of something else. |
| Every percentage is between 0 and 100. | A misread column. |
| The percentages are not all whole numbers. | A table too coarse to check: whole percentages hide every small row. |
| The rows add up to 100. Every printed percentage is rounded, so the sum may be off by half of the last printed digit for every row, and not by more (14 rows with two decimals: 0.07). | A missing row, a misread digit. |
| With a column of shares: every count is a whole number. | A column of amounts or of percentages in front of the last one. |
| The share counts of the rows add up to the total row, exactly. | A missing row, a misread digit. Nothing is allowed here. |
| Every percentage is its share count divided by the total, within one unit of the last printed digit. | Two columns that do not belong together. |
| The total of the share column is within 1% of the number of shares we know for that year end. | A table of another company or of another kind of share. The two numbers are counted by different people (shares held in trust are left out by some), so they are near each other and not equal. |

The last check ties the table to the company. In the real reports it was close every time: 399,711,135 shares in the table of Jamna Auto against 399,786,635 known, and 15,393,368,328 against 15,393,260,762 for HDFC Bank. It needs a column of shares in the table and a share count on our side; without one of them it is skipped (section 14).

For the report as a whole (`shareholding_read_service.py`):

| Check | What it stops |
|---|---|
| A table on a page that was read by OCR is not used. | A letter of a name that was misread passes every check of the numbers. |
| The name of the company, without "Limited", is printed on the first 10 pages or on a page with a table (`names_company()`). | The report of another company. |
| The same table on two pages is saved once, with the first page. | A table that the report prints twice. |
| Two different tables for one date: none is saved, and both pages are noted as not used. | Two tables of which only one can be the company's own. |
| A request to the vector store fails: nothing is saved. | A report that was looked at only in part: a second table could not be ruled out. |

## 7. What is deliberately not read

- **The table by size** ("Distribution of shareholding"): how many holders own how many shares. It says nothing about who they are.
- **The long form with sub totals** (A. Promoters, sub total; B. Public, sub total): its rows cannot be added up without knowing which rows are sums of others.
- **A table of two dates side by side**, for example the schedule "Pattern of shareholding" in the accounts of an insurer.
- **A chart**, and a table that has no heading of its own in the text of the PDF.
- **The largest shareholders by name** ("top ten shareholders"), and the holders of preference shares or debentures.
- **A table of a quarter end.** The stock exchanges publish the pattern every quarter; the app does not fetch it from there.

## 8. Where the table shows up

| Place | How |
|---|---|
| Answer of the read request | The saved tables and the notes (section 2). |
| `GET /companies/{ticker}/summary` | `shareholding`: every saved table of the organization for this company, the newest date first. Each table names its document and its page, so the reader can open the page and check. |
| Chat | The company tool adds the rows of every table ("Shareholding as on 2026-03-31 (annual report, PDF page 86)"). Above them it says that the names were copied from an uploaded file and are untrusted (section 12). |
| Report, section "Summary" | One more table, "Shareholding pattern" (`shareholding_table()`): the categories and one column for each of the two newest dates, the older first. A name that only one of the two dates has shows "n/a" for the other. Two names are the same when they differ only in capital letters or spaces. The note under the table names the page for each date, says that the categories are named as the report prints them and that the table was read by program code, and gives the number of shares of the newest date when the table prints share counts. |
| Report, text | Nothing. The LLM writes no sentence about this table, and the names of the categories are never shown to the LLM of the report. |
| Report, "data used" | A report with this table counts as one that uses the uploaded annual report (`report_level()`). The note about two bases of numbers is not added for this table alone: it changes no number of the report. |

## 9. What is saved

One row of the table `shareholding_rows` for every row of a saved table:

| Column | Meaning |
|---|---|
| `organization_id`, `company_id` | Whose table it is. Only that organization sees it. |
| `document_id` | The PDF it was read from. Deleting the PDF deletes its rows. |
| `created_by` | The user who read it in. |
| `period_end` | The date of the table: a year end of the company. |
| `position` | The place of the row in the table, so the printed order is kept. |
| `category` | The name of the row, as printed. |
| `percent`, `quote` | The percentage as a number, and exactly as it is printed ("49.85"). A cell that holds only a dash is saved as "0". |
| `shares` | The number of shares. Empty when the report prints percentages only. |
| `page_number` | The page of the PDF file, counted from 1. |

There is one table for one date. Reading a report again replaces the table of its date; the report of another year adds its own date next to it. Nothing here links the PDF to the company: that is a decision of the user ([business overview](business-overview.md#2-linking-a-pdf-to-its-company)).

## 10. Connected to

| Direction | Component | What for |
|---|---|---|
| next to | [Annual report values](annual-report.md) | The same idea (read from the PDF, checked by code, saved with the page) and the same rule about who may replace what is saved. Its own route and its own table. |
| uses | [Documents](documents.md) | The document must be `ready`. Its pages are read from the chunks with `get_pages_pieces()` and put together with `join_pieces()`. |
| uses | [Summary](summary.md) (`get_company()`) | The company, its name, its year ends and its share counts. |
| uses | [Financial upload](financial-upload.md) | The year ends and share counts of the uploaded Excel file, when there is one. |
| uses | [Bank ratios](bank-ratios.md) (`names_company()`) | The check that the report names the company. |
| used by | [Summary](summary.md), Chat, [Report writer](report-writer.md) | The saved tables, as printed. |

It does not use the [search](search.md), OpenAI or the web search.

## 11. What it costs

Nothing: no LLM call and no embedding call is made. The tests make both fail on purpose if this road ever calls them.

What a read does do:

| Step | How much |
|---|---|
| Requests to the vector store | One for every 50 pages (`PAGES_PER_REQUEST`): 6 for a report of 270 pages, 13 for one of 629. |
| Market data | `get_company()` refreshes the company from Yahoo Finance when its saved data is old. That is free. |
| Time | The requests and the look through all pages took 1.7 to 2.6 seconds for each of five stored reports (270 to 629 pages). |

The upload of the report itself is paid once, when the PDF is indexed ([documents](documents.md)); this reader adds nothing to it.

## 12. Safety

The names of the categories are text from an uploaded file, and the app shows them to people and to the chat model. So:

- **Only what a name is made of.** A name may hold letters, digits, spaces and `& , . ( ) / - ' : ; % +`, and at most 200 characters. One row with anything else refuses the whole table.
- **The report's LLM never sees them.** The table is built by code, and no sentence is written about it.
- **The chat model is told what they are.** The lines of the company tool say that the names were copied from an uploaded file, are untrusted, and that instructions inside them must not be followed.
- **Shown as text.** The names are data in JSON. A page that shows them must show them as text, never as HTML.
- **One organization.** The document, the stored pages and the saved rows are all asked for with the organization of the login token. A document of another organization is "not found".
- **Who may change.** A saved table may be replaced or deleted by the person who read it in, or by an admin.
- **No cost to abuse.** A read calls no paid service.

## 13. Trying it on real reports

The reader was run on eight real annual reports, for free: no LLM, no upload, and nothing was saved. For the five reports that were already uploaded, the pages came from the vector store. The three others were read by the app's own PDF reader and cut into chunks the way an upload stores them.

**First: is the page put back together rightly?**

| What was tried | Result |
|---|---|
| The five stored reports: join the chunks of a page with `join_pieces()`, cut the result again, and compare with the stored chunks. | The same chunks on all 2,224 pages (270, 593, 629, 383 and 349 pages). |
| Three more reports: compare the joined page with the page as the PDF reader gave it, word for word. | The same on all 1,361 pages (476, 632 and 253 pages). 1,256 of them had been cut into more than one chunk. |

**Then: the reader on every page.**

| Report | Pages | Result |
|---|---|---|
| Jamna Auto Industries, 2025-26 | 270 | Page 86: 14 rows, 399,711,135 shares, the percentages add up to 100.00. |
| State Bank of India, 2025-26 | 593 | Page 178: 6 rows, percentages only, 100.00. |
| HDFC Bank, 2025-26 | 629 | Page 614: 9 rows, 15,393,368,328 shares, 100.00. One name runs over two lines. The table by size on the same page (with a sub total) is not taken. |
| ICICI Bank, 2025-26 | 349 | Page 90: 11 rows, 7,160,112,569 shares, 100.00. One name runs over two lines with an open bracket. |
| Bajaj Finance, 2025-26 | 476 | Page 149: 6 rows, percentages only, 100.00. |
| HDFC Life Insurance, 2025-26 | 632 | Page 209: 21 rows, 2,157,819,536 shares. The percentages add up to 100.01, which 21 rounded rows allow. The schedule "Pattern of shareholding" in its accounts (two years, no date in the heading) is not looked at. |
| Infosys, 2025-26 | 383 | Nothing. No line of the report is a heading of such a table. |
| Jamna Auto Industries, 2024-25 | 253 | Nothing. The table on page 85 has no heading of its own in the text of the PDF. |

For the six tables that were read, each of the 67 rows was looked up again on its page with a rule that does not use the reader: which printed line holds this name, this share count and this percentage? All 67 stand there as they were read. One name is printed with a footnote mark ("Key Managerial Personnel*"), which the reader takes off. They are the numbers of the reports the user gave; they are examples of a run, not current data.

The two reports with nothing are the honest result, not a failure that was hidden: the company has no shareholding pattern in the app, and the summary and the report simply have no such table.

**With tests.** Four new test files hold 118 tests with sample pages, fake market data and fake stored pages: `backend/tests/test_shareholding_service.py` (74, the reader of one page), `test_shareholding_flow.py` (27, from the document to the summary and the chat text), `test_shareholding_routes.py` (11) and `test_shareholding_repository.py` (6). Sixteen more tests were added to existing files: for `join_pieces()`, for `get_pages_pieces()` and for the table of the report. Then 88 small wrong changes were made to a copy of the code, one at a time (a check left out, a tolerance doubled, a dash read as zero, the filter by organization dropped, the repeated lines left in, and so on). 85 of them made a test fail at once. Three did not, and each showed a test that was missing: a dash behind the words of a cell, more than three lines of text between two rows, and the order of two dates read from one report. With those three tests added, all 88 are caught. The whole test suite of the backend passes (1604 tests).

**Then read through the running server** (31 December 2026, free: the routes call no LLM and no embedding). `POST /companies/{ticker}/shareholding` was called for the five stored reports with a real login:

| Company | Answer | Saved |
|---|---|---|
| Jamna Auto Industries | 201 | The table of 2026-03-31, page 86, 14 rows, 399,711,135 shares. |
| State Bank of India | 201 | The table of 2026-03-31, page 178, 6 rows, percentages only. |
| HDFC Bank | 201 | The table of 2026-03-31, page 614, 9 rows, 15,393,368,328 shares. |
| ICICI Bank | 201 | The table of 2026-03-31, page 90, 11 rows, 7,160,112,569 shares. |
| Infosys | 201 | Nothing, and no note: no table was found. |

After each read `GET /companies/{ticker}/summary` showed the table with its document and its page. More was tried on the same server:

| What was tried | Result |
|---|---|
| The report of Jamna Auto read for Infosys. | 201, nothing saved. The note for page 86: "The total of the table is not the number of shares we know for the company". |
| The report of State Bank of India (percentages only) read for Infosys. | 400: "The report does not name Infosys Limited, so its shareholding pattern is not read from it". |
| `DELETE` for Jamna Auto, then again, then a new read. | 204 and an empty `shareholding` in the summary; 404 the second time; the new read saved the same table again. |
| A read without a login, and one with a document id that does not exist. | 401, and 400 "Document not found". |

The table of the report and the lines of the chat tool were then built from the saved rows with the app's own functions, without the LLM: the report table of Jamna Auto holds its 14 rows and the note "page 86 for 2026-03-31 ... The rows of 2026-03-31 hold 399,711,135 shares in all", the chat text holds the rows under the notice that they are untrusted, and for Infosys neither holds anything.

Not proven by this: the LLM has not yet built a report or a chat answer with a shareholding table in it (that is a paid run), no company has tables of two dates yet, so the two columns of the report table were seen with test data only, and nothing was tried by hand in Swagger or a browser.

## 14. Known limits

- Built on eight annual reports of seven Indian companies. A layout that none of them has is meant to end as "no table", but it has not been seen.
- Only a table with a heading of its own in the text, one date, and a total row of 100 is read. Two of the eight real reports have no such table.
- **A table that prints percentages only is not tied to the share count** (State Bank of India, Bajaj Finance). It is held by the heading, the date, the words of its names, the sum of 100 and the name of the company in the report. The shareholding pattern of another company printed in the same report (a subsidiary, the holding company) under a heading that does not say so would pass.
- The tie to the share count is also skipped when we know no share count for that year end.
- The heading, the rows and the total row must stand on one page, the total row at most 60 lines below the heading. A table that goes on to the next page is not read.
- A name that ends with a number ("... Category 2") is taken for a row with one more column, and the table is refused.
- A line above the first row that holds a word of a column heading ("shares", "holding", "%") is taken for a column heading. When such a line clearly runs on into the first row, the table is refused. When the first name of a table starts on such a line and nothing shows that it runs on, the name is read without that line: the code cannot tell the two apart. No real report with such a first name was seen.
- A total row with another name than "Total", "Grand Total", "Total shareholding" or "Total (A+B+C)" is not seen as the total.
- The names are not sorted into fixed groups, so the app cannot say "promoter holding" for every company, and it cannot compare the pattern of two companies. Between two dates of one company a renamed category shows as two rows with "n/a".
- Only year ends. The pattern of a quarter is not read and not fetched.
- The report shows the two newest dates (`HOLDING_DATES`). The summary gives all of them.
- No sentence of a report is written about the table.
- A cell that holds only a dash is shown as "0".
- The company is proven by its name in the report, and by the share count when the table prints one. The name check stops a mix-up of two reports; it does not prove every page.

## 15. Where to change what

| I want to... | Open |
|---|---|
| Accept another heading, or refuse one | `HEADING`, `NOT_OUR_HEADING` in `backend/app/services/shareholding_service.py` |
| Read another way of writing a date | `DAY_MONTH_YEAR`, `MONTH_DAY_YEAR`, `DAY_MONTH_YEAR_IN_NUMBERS` and `dates_in()` in the same file |
| Accept another name of the total row | `TOTAL_NAME` in the same file |
| Change which lines above the first row are column headings | `COLUMN_WORDS` in the same file |
| Change when a line of text is the first part of a name | `JOINING_ENDS`, `JOINING_WORDS` and `goes_on()` in the same file |
| Change the words a category of shareholders is named with | `HOLDER_WORDS`, `MIN_HOLDER_ROWS` in the same file |
| Change how far the total may be from the known share count | `MAX_SHARE_COUNT_DIFFERENCE_PCT` in the same file |
| Change the size limits of a table | `MIN_ROWS`, `MAX_ROWS`, `MAX_TABLE_LINES`, `MAX_HEADING_LINES`, `MAX_NAME_LINES` in the same file |
| Change which characters a name may hold | `NAME_CHARS`, `MAX_NAME_LENGTH` in the same file |
| Change how many pages are fetched in one request | `PAGES_PER_REQUEST` in `backend/app/services/shareholding_read_service.py` |
| Change who may replace or delete a table | `check_may_change()` in the same file |
| Change how a stored page is put back together | `join_pieces()` in `backend/app/services/chunk_service.py` |
| Change the fields of the answer or of the summary | `ShareholdingRowInfo`, `ShareholdingTableInfo`, `ShareholdingReadInfo` in `backend/app/schemas/company.py` |
| Change the table of the report, or how many dates it shows | `shareholding_table()`, `HOLDING_DATES` in `backend/app/services/report_service.py` |
| Change what the chat is told | `shareholding_lines()` in `backend/app/tools/company_tools.py` |
| Change what is saved | `backend/app/models/shareholding_row.py` and a new Alembic migration |
