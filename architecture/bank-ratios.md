# Bank ratios: how it works

This page explains one component: reading the ratios of a bank from its uploaded annual report. It is the bank's side of [annual report values](annual-report.md): the same route, the same table in the database, the same rule (**the LLM reads, the code checks**), but other pages of the report and other checks. One ratio is read by code alone, without the LLM (section 3).

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [shareholding pattern](shareholding.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [Why a bank needs its own reader](#1-why-a-bank-needs-its-own-reader)
2. [The flow, step by step](#2-the-flow-step-by-step)
3. [What is read](#3-what-is-read)
4. [What is deliberately not read](#4-what-is-deliberately-not-read)
5. [The checks in code](#5-the-checks-in-code)
6. [Where the ratios show up](#6-where-the-ratios-show-up)
7. [Connected to](#7-connected-to)
8. [What it costs](#8-what-it-costs)
9. [Trying it on real reports](#9-trying-it-on-real-reports)
10. [Known limits](#10-known-limits)
11. [Where to change what](#11-where-to-change-what)

## 1. Why a bank needs its own reader

For a bank, EBITDA, ROCE, debt to equity and the working capital days mean nothing, and the summary hides them (see [summary](summary.md)). What describes a bank instead:

| Ratio | In plain words |
|---|---|
| Gross NPA ratio | Bad loans as a share of all loans. |
| Net NPA ratio | The same after the money already set aside for them. |
| Provision coverage ratio | The share of the bad loans that is covered by money set aside. |
| Net interest margin | What the bank earns on lending after paying for its deposits. |
| Capital adequacy ratio (CRAR) | The bank's capital as a share of its assets weighted by risk. |
| Cost to income ratio | What the bank spends on running itself for every 100 of income. |

None of them is in the market data or in a balance sheet line, and none can be calculated from the numbers we have. The bank prints them itself: the first five in the notes to its accounts, the cost to income ratio (when it prints it as a row at all) in a table of key ratios in the management's discussion. So this app **does not calculate them: it shows them as printed**, with the page.

## 2. The flow, step by step

![Bank ratios](images/17-bank-ratios.png)

1. The user calls `POST /companies/{ticker}/annual-report-values` with the id of an uploaded annual report. The checks before any cost are the same as for every company: the document belongs to the organization and is `ready`, and numbers that are already there may only be replaced by the person who read them in or an admin.
2. `read_annual_report()` chooses the reader. A company whose industry starts with "Banks" gets the bank reader. Another lender (a finance company) or an insurer prints other tables again: nothing is read for it yet, the request ends with a clear message and nothing is paid. Every other company gets the [statement reader](annual-report.md).
3. One search per table inside this one document suggests at most 3 pages each.
4. Before the first paid call the name of the bank must be printed on the first 10 pages of the report or on one of the suggested pages. The report of another bank stops here.
5. The LLM fills in a form for one page: is this the table, which year, and for every ratio the percentage as printed and the whole line it stands in.
6. The code checks the page and every row (section 5). The first page of a table that proves at least one ratio ends the search for that table.
7. Ratios that cannot both be true are taken out.
8. The key ratios table: code looks at every page of the report for a row called "Cost to income" with two year columns. No LLM is asked. The table counts only when it also prints the net interest margin with the numbers that step 6 proved from the notes (section 3).
9. Every ratio is saved for the newest year and the year before, with its page, the percentage as printed and the unit `percent`.
10. The summary, the chat and the report show the saved ratios as printed (section 6).

## 3. What is read

The Reserve Bank of India tells every bank which tables the notes to its accounts must hold. That is why three tables look much alike from bank to bank:

| Table (`RatioGroup`) | Ratios read | The row as banks print it |
|---|---|---|
| Asset quality ratios | Gross NPA ratio, net NPA ratio, provision coverage ratio | "Gross NPA to Gross Advances", "Gross non-performing assets to gross advances", "Net NPA to Net Advances", "Provision coverage ratio" |
| Business ratios | Net interest margin | "Net Interest Margin", or "Net interest income as a percentage to working funds" |
| Regulatory capital | Capital adequacy ratio | "Capital to Risk Weighted Assets Ratio (CRAR)", or the row "Total" under the heading "Capital adequacy ratios" |

Both years of a row are read: the newest year and the year before stand in the same printed line.

These are the ratios of the bank itself (the standalone accounts), which is how banks are usually compared. A page of the consolidated statements is refused.

When a bank prints the provision coverage ratio twice, with and without the loans it has already written off, the row without them is taken.

**A row without `%` signs.** Some tables say the unit in the name of the row and print plain numbers: "Net interest margin (%) | 4.32 | 4.32". Such a row is read like the others (`row_cells()`): the name ends at "(%)", a digit glued to the bracket is a footnote mark ("(%)3"), and behind it only numbers may stand. One number alone behind a name is a footnote mark, and a line of years ("Ratios (%) | 2026 | 2025") is a heading: neither is a row.

**The key ratios table, read by code alone.** The cost to income ratio is not in the notes. A bank that prints it as a row does so in a small table of the management's discussion:

```
Particulars | Fiscal 2025 | Fiscal 2026
Net interest margin (%) | 4.32 | 4.32
Cost to income (%)3 | 38.64 | 39.75
```

That page is not one a search for the three tables of the notes suggests, and the row has a fixed name. So no LLM is asked: `read_key_table()` fetches the text of every page of the report from the vector store (50 pages in one request) and `read_key_ratios()` looks for the row. It costs nothing. Because no LLM looks at the line, the rules are stricter than for a row of the notes (section 5), and the table must be **tied to the notes**: the same table prints the net interest margin, and both of its numbers are the ones already proven from the notes. "The same table" is taken strictly (`block_start()`): both rows stand under the same heading line, with nothing but rows in between. A line of text between them ("Ratios of the group") starts another block, and that block is not tied. A report can print such a table for the whole group as well; the margin of the bank's own notes is what tells them apart. When the notes gave no margin, no page is fetched at all.

## 4. What is deliberately not read

The same ratios stand in many other places of an annual report. In the two real reports this was built on, a gross NPA figure was printed

- in the chairman's letter, as a sentence,
- for a subsidiary (2.44% where the bank's own was 1.15%),
- for one kind of loan ("reduced from 0.72% to 0.60%"),
- for all public sector banks of the country,
- in a table of six years with the oldest year first,
- and for the whole group, with one year only.

A sentence does not say whose number it is, and a table of many years does not say which column is the newest. So only **a row of a table with exactly two percentages and a heading that names the two years** is used. Everything else is refused, and the ratio stays "not available" rather than being taken from a place that cannot be proven.

## 5. The checks in code

For the page (`check_reading()`):

| Check | What it stops |
|---|---|
| The form is complete and says "this is the table". | An answer that cannot be used. |
| The year the LLM gives is a year end we know for this company, to the day. | A year we have no other numbers for. |
| The running head of the page does not say "consolidated" (without "standalone"). | The numbers of the group. |
| At least one row passes the checks below. | A page with the right words and no usable table. |

For every row (`check_row()`):

| Check | What it stops |
|---|---|
| The line is printed on the page, word for word. Only the spaces may differ. | An invented line. |
| The line holds exactly two percentages: with their `%` sign, or plain numbers behind a name that ends with "(%)". | A sentence, a table of many years, a table of one year. |
| The name of the row holds the words of the ratio and none of another one. The name may stand on the lines above the percentages. | The row next to the right one: Tier 1 instead of the total capital ratio, the coverage ratio that counts written-off loans. |
| A heading above the row names the two columns: "Current Year \| Previous Year", or two dates. | A row whose newest column cannot be told. |
| With "Current Year": the newest year printed on the page is the year the LLM gave. With dates: the newer date is that year. | A page of an older report. |
| The quote is the percentage in the column of the newest year. A cell printed without the sign may be quoted with it; a cell printed with the sign may not be quoted without it. | The number of the year before. |
| Both percentages are inside the range a real bank can have. | A misread row. One number outside the range drops the whole row. |

Across the rows (`drop_impossible()`): a net NPA ratio above the gross one cannot be true, so both are taken out for that year.

For the key ratios table (`read_key_ratios()`, then `read_key_table()`). The row passes every check of a row above (each cell and each known year is tried, and only the right pair passes), and on top of that:

| Check | What it stops |
|---|---|
| Behind the name stand the two cells and nothing else (`only_cells_behind_name()`). | A sentence under the table: "Cost to income ratio improved to 50.11% from 51.64%", or "50.11% (51.64%)". Its two numbers would be taken for the two columns, in the wrong order. |
| The name is the ratio and nothing else (`has_exact_name()`). A row number, the word "ratio", "(%)" and a footnote mark do not count. | "Cost to income ratio of the overseas branches", "Cost to income ratio excluding treasury": other numbers. |
| The running head of the page does not say "consolidated" (without "standalone"). | The table of the group. |
| The same block of rows (one heading, no line of text in between) prints the net interest margin, and its numbers for both years are the ones proven from the notes. | A table of the group or of a subsidiary on a page whose head does not say so, also when it stands under the same heading as the bank's own rows. |
| One page gives one number for a ratio of a year. | Two tied tables on one page with different numbers: none is used. |
| Every page that gives the ratio gives the same number. | Two tables on two pages: the ratio is not saved at all, and both pages are noted as not used. The same number on two pages is saved once, with the first page. |
| The whole report was looked at. | When the vector store fails half way, nothing of the table is saved: a second table could not be ruled out. The ratios of the notes, which are paid for, are kept. |

A stored page can print a line twice, because the end of one chunk is repeated at the start of the next (see [documents](documents.md)). So every row is checked at the place it stands, with the heading above that place.

Before all of that (`names_company()`): the name of the bank, without "Limited", must be printed in the report. The [statement reader](annual-report.md) proves the company with a number we already know (total assets, revenue). For a ratio there is no such number, so this check is weaker: it stops a mix-up of two reports, it does not prove every page.

## 6. Where the ratios show up

| Place | How |
|---|---|
| Answer of the read request | The list of pages tried gets one line for every page that holds a cost to income row: group `key ratios`, the page, used or not, and the reason when not. Pages without such a row are not listed. |
| `GET /companies/{ticker}/summary` | Six fields per year (`gross_npa_pct`, `net_npa_pct`, `provision_coverage_pct`, `net_interest_margin_pct`, `capital_adequacy_pct`, `cost_to_income_pct`), empty until a report was read. `annual_report_sources` names the page of each. |
| Chat | The company tool gives them with the words "as printed in the uploaded annual report, not calculated". |
| Report, yearly table | One more row for every ratio that has a number in some year. The note under the table names the first and the last of these rows and says they are printed, not calculated (`bank_ratio_note()`). |
| Report, text | The section "Financial performance" of a bank describes revenue, net income, ROE and the six ratios instead of debt and working capital (`BANK_FINANCIALS_TASK`). Each number is cited to "Uploaded annual report of the bank, page N, as printed". |
| Report, checks | The name check knows the six items, so "net NPA ratio of 0.39%" must be the net NPA number and not the gross one. |

## 7. Connected to

| Direction | Component | What for |
|---|---|---|
| part of | [Annual report values](annual-report.md) | Same route, same permission rule, same table `annual_report_values`, same errors. |
| uses | [Documents](documents.md) | The document must be `ready`. Its pages are read from the chunks: one page with `get_page_text()`, and for the key ratios table every page of the report with `get_pages_text()`, 50 pages in one request. |
| uses | [Search](search.md) | Suggests the pages that may hold a table. |
| uses | [Summary](summary.md) (`get_company()`) | The industry decides whether the company is a bank, and the year ends we know decide which years may be saved. |
| uses | OpenAI | One LLM call per page tried for the three tables of the notes, through `llm_service.ask_llm()`: budget-checked and recorded. None for the key ratios table. |
| used by | [Summary](summary.md), Chat, [Report writer](report-writer.md) | The saved ratios join the yearly numbers of the organization, as printed. |

## 8. What it costs

Measured on three real annual reports (State Bank of India and HDFC Bank on 28 December 2026, ICICI Bank on 31 December 2026):

| Step | State Bank of India | HDFC Bank | ICICI Bank |
|---|---|---|---|
| The PDF | 593 pages, 22.5 MB | 629 pages, 18.6 MB | 349 pages, 20 MB |
| Upload: reading the PDF and indexing it (once per report, see [documents](documents.md)) | 1,579 chunks, 526,545 tokens, $0.0105, about 4.5 minutes | 1,492 chunks, 482,341 tokens, $0.0096, about 3 minutes | 867 chunks, 283,506 tokens, $0.0057, about 3.5 minutes |
| Searches (one small embedding each) | 3 | 3 | 3 |
| Pages tried = LLM calls (about 1,200 tokens in, 130 to 1,000 out) | 4 | 4 | 4 |
| Cost of reading the ratios | $0.0013 | $0.0011 | $0.0010 |
| Ratios saved | 10 (5 ratios, 2 years) | 10 (5 ratios, 2 years) | 12 (6 ratios, 2 years) |
| Time for the request | about 107 seconds | about 106 seconds | 18 seconds |

The three times cannot be compared: the first two were measured while every request to the vector store waited about two seconds (the name `localhost` was tried over IPv6 first; fixed on 30 December 2026, see [documents](documents.md)), the third after that.

So the upload is the larger cost (about one US cent for a report of 600 pages), and it is paid once. Reading the ratios costs about a tenth of a cent. At most 3 pages are tried per table, so one request makes at most 9 LLM calls.

The key ratios table adds no LLM call and no embedding call. It adds requests to the vector store: one for every 50 pages (`KEY_PAGES_PER_REQUEST`), so 12 and 13 for the two reports above, and 7 for a report of 349 pages. The code that looks through the page texts took about a tenth of a second for each of the three real reports (349, 593 and 629 pages). On the stored report of ICICI Bank the 7 requests and the look through all 349 pages took 1.6 seconds together.

Both reports were larger than the old upload limits, so the limits were raised to 30 MB and 700 pages (`MAX_FILE_MB`, `MAX_PAGES` in `pdf_service.py`).

## 9. Trying it on real reports

Both reports were read with the real LLM on 28 December 2026. Every saved ratio was then looked up again on its page with a rule that does not use the checks of the app: which lines of that page print this percentage?

| Ratio | State Bank of India, FY2026 / FY2025 | Page | HDFC Bank, FY2026 / FY2025 | Page |
|---|---|---|---|---|
| Gross NPA ratio | 1.49% / 1.82% | 244 | 1.15% / 1.33% | 400 |
| Net NPA ratio | 0.39% / 0.47% | 244 | 0.38% / 0.43% | 400 |
| Provision coverage ratio | 74.36% / 74.42% | 244 | 67.21% / 67.86% | 400 |
| Net interest margin | 2.91% / 3.08% | 269 | 3.34% / 3.48% | 435 |
| Capital adequacy ratio | 15.40% / 14.25% | 226 | 19.71% / 19.55% | 378 |

These are the numbers of the two reports the user uploaded; they are examples of a run, not current data.

- **All 20 ratios stand in the printed row they were saved from.** The headline figures the banks give elsewhere in the same reports agree with them (State Bank of India: gross NPA 1.49%, net NPA 0.39%, capital adequacy 15.40%; HDFC Bank: net NPA 0.38%, capital adequacy 19.7%).
- **One page was refused in each report**, and rightly: for State Bank of India a page of the Basel III disclosure template, which has the words of the capital table but no year the LLM could give; for HDFC Bank the first page of the notes, one page before the capital table.
- **Before the paid run** the checks were tried for free on the real page text with the answers a careful reader would give, right ones and wrong ones: the older year, the row next to the right one, the table of six years, the sentence in the chairman's letter, the row of the group with one year. Every wrong one was refused. One right row was refused too: the capital ratio of State Bank of India is printed with an unusual space between its two percentages. Lines are now compared with their spaces tidied.
- **The reports built afterwards** used the ratios in the section "Financial performance" and cited them as "Uploaded annual report of the bank, page 244, as printed". The first attempt showed a mistake in the report writer, not in the reader: the check looked the section up in the list of usual sections and did not know the bank's lines, so it called every tag of them unknown. It is fixed and has tests ([report writer](report-writer.md), section 17).

### A third report: first for free, then with the real LLM (31 December 2026)

The annual report of ICICI Bank for 2025-26 (349 pages, 20 MB) is the first real one that prints a key ratios table. It was tried for free first, without an upload and without the LLM: the app's own PDF reader read all 349 pages, and the checks ran on that text.

| What was tried | Result |
|---|---|
| `read_key_ratios()` on every page, with the margin of the notes (4.32% in both years, printed on page 170) | One page of 349 holds a row called "Cost to income" with two year columns: page 117. Its table also prints "Net interest margin (%) \| 4.32 \| 4.32", so it is tied. Read: **39.75% for FY2026, 38.64% for FY2025**, which is what the page prints. |
| The same after cutting every page into chunks and joining them again, the way an upload stores a page (both ways of cutting: a table page and a text page) | The same page and the same two numbers. |
| The same with a margin that is not the one of the notes (4.30% for FY2026, then 4.31% for FY2025) | Page 117 is refused both times: "not tied to the notes". |
| The same on the saved page texts of State Bank of India (593 pages) and HDFC Bank (629 pages) | No page holds such a row, so nothing is read, which is right: both print the ratio only in sentences, highlights and charts (section 10). |
| `check_row()` on the three pages of the notes, with the form filled in by hand as a right answer of the LLM would be | All five ratios of the notes are proven (gross NPA 1.44% / 1.73% and net NPA 0.35% / 0.42% and provision coverage 75.8% / 76.2% on page 199, net interest margin 4.32% / 4.32% on page 170, capital adequacy 17.18% / 16.55% on page 171), and where the two years differ, the number of the older year is refused as the quote. |

**With tests.** `backend/tests/test_bank_ratio_service.py` and `backend/tests/test_bank_ratio_flow.py` hold 57 tests with sample pages, a fake LLM and a fake vector store; 20 of them are for the rows of plain numbers and the key ratios table. Then 45 small wrong changes were made to a copy of the code, one at a time (the tie left out, the margin of one year taken as enough, a sentence let through as a row, a block running past its heading, different numbers of two pages saved, and so on): each of them made at least one of these tests fail. The whole test suite of the backend passes (1470 tests).

**Then read for real** (the user said yes; $0.0067 in all, see section 8). The report was uploaded and read once through the app's own functions:

| Page tried | Table | Result |
|---|---|---|
| 199 | Asset quality ratios | Used. |
| 118 | Business ratios | Refused by the LLM, and rightly: a page of the management's discussion with an analysis of the interest spread, not the table of the notes. |
| 170 | Business ratios | Used. |
| 171 | Regulatory capital | Used. |
| 117 | Key ratios (code alone) | Used: its margin row prints the 4.32% that page 170 had just proven for both years. |

| Ratio | ICICI Bank, FY2026 / FY2025 | Page |
|---|---|---|
| Gross NPA ratio | 1.44% / 1.73% | 199 |
| Net NPA ratio | 0.35% / 0.42% | 199 |
| Provision coverage ratio | 75.8% / 76.2% | 199 |
| Net interest margin | 4.32% / 4.32% | 170 |
| Capital adequacy ratio | 17.18% / 16.55% | 171 |
| Cost to income ratio | 39.75% / 38.64% | 117 |

All 12 ratios stand in the printed row they were saved from (looked up again on the page with the rule that does not use the checks of the app). They are the numbers of the report the user uploaded: an example of a run, not current data. Afterwards the summary, the yearly table of the report (six rows, and the note "The rows from Gross NPA ratio to Cost to income ratio are printed ...") and the text of the chat tool were looked at for free: each shows the six ratios of both years.

Not proven by this: the read was started through the app's function, not through the HTTP route, and the LLM has not yet written a report that holds the cost to income ratio.

## 10. Known limits

- Built on the annual reports of three Indian banks, each read once with the real LLM. A bank that prints these tables in another shape gives "not available" for that ratio, not a wrong number.
- A row whose cells carry no `%` sign is read when its name ends with "(%)". A table that says the unit only in its heading ("in %", "Rs. in billion, except percentages") is not read: nothing in the row says that its numbers are percentages.
- The cost to income ratio is read only from a table with two year columns that also prints the net interest margin of the notes. Of the three real reports one has such a table (ICICI Bank). State Bank of India prints the ratio in a sentence ("improved further to 50.11% from 51.64% last year"), in a list of highlights for one year, and in a chart of three years whose numbers stand on lines of their own; HDFC Bank prints it in a sentence, as a highlight of one year ("38.0%") and in a chart. A sentence or a chart cannot be checked the way a row is (its name, its column, its year), so for these two banks the ratio stays "not available", on purpose. It could be calculated in code from the bank's own profit and loss account (operating expenses against net interest income and other income); that needs a reader for that account, which is not built.
- The tie of the key ratios table is the net interest margin, to two decimals, in both years. A bank whose discussion uses another definition of the margin than its notes gets no cost to income ratio. And a table of the group that prints exactly the bank's margin in both years would pass the tie; the running head of the page and the rule about two different numbers are the only other guards then. No real report with such a table was seen.
- The margin row and the cost to income row must stand in one run of rows. A table that puts a sub-heading between them ("Profitability", "Efficiency"), or prints the name of every row on a line of its own above the numbers, is not read: code cannot tell such a line from the start of the group's rows.
- The row must be called "Cost to income" or "Cost income", with or without "ratio", a row number, "(%)" and a footnote mark. Any other name ("Cost/income", "Operating cost to income") is not read.
- The key ratios table was read from one real stored report (section 9). The LLM has not yet written a report that holds the cost to income ratio: the task of the bank's financials section names it now, and the checks of the report know it, both proven with tests only.
- The net interest margin is not defined the same way by every bank (on working funds, or on interest earning assets). The app shows what the bank prints and does not compare it across banks.
- The company is proven by its name only (section 5).
- Finance companies that are not banks, and insurers, are not read yet.
- Only the newest year and the year before are read from one report.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Read another ratio, or accept another name of a row | `ASSET_QUALITY`, `BUSINESS_RATIOS`, `REGULATORY_CAPITAL` in `backend/app/services/bank_ratio_service.py` |
| Read another table | add a `RatioGroup` to `RATIO_GROUPS` in the same file |
| Read another ratio from the key ratios table, or accept another name of its row | `KEY_ITEMS` in the same file. Its names are whole names of a row, not words inside one. |
| Change the row that ties the key ratios table to the notes | `ANCHOR_ITEM` in the same file |
| Change how many pages are fetched in one request for the key ratios table | `KEY_PAGES_PER_REQUEST` in `backend/app/services/annual_report_service.py` |
| Change the rules sent to the LLM | `READ_PROMPT` in the same file |
| Change the range a ratio may have | `lowest` and `highest` of its `WantedRatio` |
| Change which companies count as a bank | `BANK_INDUSTRY_PREFIX` in `backend/app/services/annual_report_service.py` |
| Show a new ratio in the summary | `YearRatios` in `backend/app/services/ratio_service.py` and `YearRatiosInfo` in `backend/app/schemas/company.py` |
| Show a new ratio in the report | `BANK_YEAR_ITEMS` in `backend/app/services/report_material_service.py`, `ITEM_NAMES` in `backend/app/services/report_check_service.py`, `BANK_FINANCIALS_ITEMS` in `backend/app/agents/report_graph.py` |
| Show a new ratio in the chat | `BANK_RATIO_LABELS` in `backend/app/tools/company_tools.py`. The test `test_bank_items_are_known_everywhere` fails until a new ratio stands in every one of these lists. |
