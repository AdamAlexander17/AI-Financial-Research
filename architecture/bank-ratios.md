# Bank ratios: how it works

This page explains one component: reading the ratios of a bank from its uploaded annual report. It is the bank's side of [annual report values](annual-report.md): the same route, the same table in the database, the same rule (**the LLM reads, the code checks**), but other pages of the report and other checks.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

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

None of them is in the market data or in a balance sheet line, and none can be calculated from the numbers we have. The bank prints them itself, in the notes to its accounts. So this app **does not calculate them: it shows them as printed**, with the page.

## 2. The flow, step by step

![Bank ratios](images/17-bank-ratios.png)

1. The user calls `POST /companies/{ticker}/annual-report-values` with the id of an uploaded annual report. The checks before any cost are the same as for every company: the document belongs to the organization and is `ready`, and numbers that are already there may only be replaced by the person who read them in or an admin.
2. `read_annual_report()` chooses the reader. A company whose industry starts with "Banks" gets the bank reader. Another lender (a finance company) or an insurer prints other tables again: nothing is read for it yet, the request ends with a clear message and nothing is paid. Every other company gets the [statement reader](annual-report.md).
3. One search per table inside this one document suggests at most 3 pages each.
4. Before the first paid call the name of the bank must be printed on the first 10 pages of the report or on one of the suggested pages. The report of another bank stops here.
5. The LLM fills in a form for one page: is this the table, which year, and for every ratio the percentage as printed and the whole line it stands in.
6. The code checks the page and every row (section 5). The first page of a table that proves at least one ratio ends the search for that table.
7. Ratios that cannot both be true are taken out.
8. Every ratio is saved for the newest year and the year before, with its page, the percentage as printed and the unit `percent`.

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
| The line holds exactly two percentages. | A sentence, a table of many years, a table of one year. |
| The name of the row holds the words of the ratio and none of another one. The name may stand on the lines above the percentages. | The row next to the right one: Tier 1 instead of the total capital ratio, the coverage ratio that counts written-off loans. |
| A heading above the row names the two columns: "Current Year \| Previous Year", or two dates. | A row whose newest column cannot be told. |
| With "Current Year": the newest year printed on the page is the year the LLM gave. With dates: the newer date is that year. | A page of an older report. |
| The quote is the percentage in the column of the newest year. | The number of the year before. |
| Both percentages are inside the range a real bank can have. | A misread row. One number outside the range drops the whole row. |

Across the rows (`drop_impossible()`): a net NPA ratio above the gross one cannot be true, so both are taken out for that year.

Before all of that (`names_company()`): the name of the bank, without "Limited", must be printed in the report. The [statement reader](annual-report.md) proves the company with a number we already know (total assets, revenue). For a ratio there is no such number, so this check is weaker: it stops a mix-up of two reports, it does not prove every page.

## 6. Where the ratios show up

| Place | How |
|---|---|
| `GET /companies/{ticker}/summary` | Five new fields per year (`gross_npa_pct`, `net_npa_pct`, `provision_coverage_pct`, `net_interest_margin_pct`, `capital_adequacy_pct`), empty until a report was read. `annual_report_sources` names the page of each. |
| Chat | The company tool gives them with the words "as printed in the uploaded annual report, not calculated". |
| Report, yearly table | Five more rows. The note under the table says they are printed, not calculated. |
| Report, text | The section "Financial performance" of a bank describes revenue, net income, ROE and the five ratios instead of debt and working capital (`BANK_FINANCIALS_TASK`). Each number is cited to "Uploaded annual report of the bank, page N, as printed". |
| Report, checks | The name check knows the five items, so "net NPA ratio of 0.39%" must be the net NPA number and not the gross one. |

## 7. Connected to

| Direction | Component | What for |
|---|---|---|
| part of | [Annual report values](annual-report.md) | Same route, same permission rule, same table `annual_report_values`, same errors. |
| uses | [Documents](documents.md) | The document must be `ready`. Its pages are read from the chunks (`get_page_text()`). |
| uses | [Search](search.md) | Suggests the pages that may hold a table. |
| uses | [Summary](summary.md) (`get_company()`) | The industry decides whether the company is a bank, and the year ends we know decide which years may be saved. |
| uses | OpenAI | One LLM call per page tried, through `llm_service.ask_llm()`: budget-checked and recorded. |
| used by | [Summary](summary.md), Chat, [Report writer](report-writer.md) | The saved ratios join the yearly numbers of the organization, as printed. |

## 8. What it costs

Measured on two real annual reports (28 Dec 2026):

| Step | State Bank of India | HDFC Bank |
|---|---|---|
| The PDF | 593 pages, 22.5 MB | 629 pages, 18.6 MB |
| Upload: reading the PDF and indexing it (once per report, see [documents](documents.md)) | 1,579 chunks, 526,545 tokens, $0.0105, about 4.5 minutes | 1,492 chunks, 482,341 tokens, $0.0096, about 3 minutes |
| Searches (one small embedding each) | 3 | 3 |
| Pages tried = LLM calls (about 1,200 tokens in, 130 to 1,000 out) | 4 | 4 |
| Cost of reading the ratios | $0.0013 | $0.0011 |
| Ratios saved | 10 (5 ratios, 2 years) | 10 (5 ratios, 2 years) |
| Time for the request | about 107 seconds | about 106 seconds |

So the upload is the larger cost (about one US cent for a report of 600 pages), and it is paid once. Reading the ratios costs about a tenth of a cent. At most 3 pages are tried per table, so one request makes at most 9 LLM calls.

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

## 10. Known limits

- Built on the annual reports of two Indian banks. A bank that prints these tables in another shape gives "not available" for that ratio, not a wrong number.
- A ratio printed without a `%` sign in its cell (the sign only in the name of the row) is not read. In both real reports every wanted row carries the sign, so there is no real page of the other kind to build and test this on. It is left until a third bank's report shows it.
- The cost to income ratio is not read: it is not part of these tables. Both real reports were searched for it again on 31 December 2026 (for free, in the saved page texts). State Bank of India prints it in a sentence ("improved further to 50.11% from 51.64% last year"), in a list of highlights for one year, and in a chart of three years whose numbers stand on lines of their own; HDFC Bank prints it in a sentence, as a highlight of one year ("38.0%") and in a chart. None of these is a row of a table with two year columns, and a sentence or a chart cannot be checked the way a row is (its name, its column, its year). So it stays out, on purpose. It could be calculated in code from the bank's own profit and loss account (operating expenses against net interest income and other income); that needs a reader for that account, which is not built.
- The net interest margin is not defined the same way by every bank (on working funds, or on interest earning assets). The app shows what the bank prints and does not compare it across banks.
- The company is proven by its name only (section 5).
- Finance companies that are not banks, and insurers, are not read yet.
- Only the newest year and the year before are read from one report.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Read another ratio, or accept another name of a row | `ASSET_QUALITY`, `BUSINESS_RATIOS`, `REGULATORY_CAPITAL` in `backend/app/services/bank_ratio_service.py` |
| Read another table | add a `RatioGroup` to `RATIO_GROUPS` in the same file |
| Change the rules sent to the LLM | `READ_PROMPT` in the same file |
| Change the range a ratio may have | `lowest` and `highest` of its `WantedRatio` |
| Change which companies count as a bank | `BANK_INDUSTRY_PREFIX` in `backend/app/services/annual_report_service.py` |
| Show a new ratio in the summary | `YearRatios` in `backend/app/services/ratio_service.py` and `YearRatiosInfo` in `backend/app/schemas/company.py` |
| Show a new ratio in the report | `BANK_YEAR_ITEMS` in `backend/app/services/report_material_service.py`, `ITEM_NAMES` in `backend/app/services/report_check_service.py`, `BANK_FINANCIALS_ITEMS` in `backend/app/agents/report_graph.py` |
