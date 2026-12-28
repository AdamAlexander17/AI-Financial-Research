# Report writer: how it works

This page explains one component: the report writer. Give it a ticker and it builds a research report for that company: a summary, the financial performance, the peer comparison, and the estimates, each with text and tables, followed by footnotes, notes and disclosures.

The idea in one line: **the LLM writes sentences only. Code gives every number, builds every table and checks every sentence.**

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [documents](documents.md), [search](search.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [Why the report is built in the background](#4-why-the-report-is-built-in-the-background)
5. [The source lines](#5-the-source-lines)
6. [What the LLM does, and what it never does](#6-what-the-llm-does-and-what-it-never-does)
7. [The seven checks in code](#7-the-seven-checks-in-code)
8. [Rewrite, or take it out](#8-rewrite-or-take-it-out)
9. [Tables, footnotes, notes and disclosures](#9-tables-footnotes-notes-and-disclosures)
10. [What can fail](#10-what-can-fail)
11. [Connected to](#11-connected-to)
12. [What is saved](#12-what-is-saved)
13. [What it costs](#13-what-it-costs)
14. [Safety](#14-safety)
15. [Looking at a run with LangSmith](#15-looking-at-a-run-with-langsmith)
16. [Known limits](#16-known-limits)
17. [Where to change what](#17-where-to-change-what)

## 1. What it does

| Part of the report | What is in it | Who makes it |
|---|---|---|
| `sections` | Summary, Financial performance, Peer comparison, Estimates and valuation. Each has a text and its tables. | Text: the LLM, then checked by code. Tables: code. |
| `footnotes` | Where the numbers of the text come from: the source, the fetch time, and the exact lines that were used. | code |
| `level` | What the report is built from: market data only, or also the organization's uploaded Excel file, annual report, or both. | code |
| `missing` | The parts that are not in the report, and why. | code |
| `notes` | What the reader must know about the data, for example two sources that disagree on debt. | code |
| `disclosures` | Fixed text: written by software, not advice, how the text was checked, how many paragraphs were removed. | fixed text |
| `rewrites` | How many times the checks sent text back to the LLM. | code |

The report gives no buy, sell or hold opinion and no price target.

## 2. The routes

All three need a login. The organization comes from the login token.

| Route | What it does | Status codes |
|---|---|---|
| `POST /companies/{ticker}/reports` | Asks for a report. The answer comes at once with status `pending`; the report is built afterwards. | 202 a new report was started, 200 a report of this company is already on its way (that one is returned), 404 unknown ticker, 429 LLM budget used up, 502 market data failed |
| `GET /reports/{id}` | One report: its status and, when it is `done`, its content. Ask again until it is `done` or `failed`. | 200, 404 not found or of another organization |
| `GET /reports` | The newest 50 reports of the organization, without their content. | 200 |

The status of a report:

| Status | Meaning |
|---|---|
| `pending` | Saved, the job has not started yet. |
| `running` | The job is building the report. |
| `done` | `content` holds the report. |
| `failed` | `error` holds a message written for the user. |

## 3. The flow, step by step

![Report writer flow](images/16-report-flow.png)

The same flow as text:

```text
api/reports.py                       create_report()                  (no login → 401)
   ▼
services/report_service.py           start_report()
   │  1. company_service.get_company()        unknown ticker → 404, market data down → 502
   │  2. a report of this company is pending or running?   → give that one back (200)
   │  3. usage_service.check_budget()         budget used up → 429
   │  4. report_repository.create_report()    status "pending", commit
   ▼
api/reports.py                       answer 202, then the background job starts
   ▼
services/report_service.py           run_report()                     own database session
   │  status "running"
   ▼
services/report_service.py           build_report()
   │
   │  a. gather_report_data()
   │        company_service.get_company_summary()      must work
   │        peer_service.get_peer_comparison()         extra: may fail
   │        valuation_service.get_estimate_report()    extra: may fail
   │
   │  b. report_material_service.build_material()      numbers → numbered source lines
   │
   │  c. agents/report_graph.py   run_report_graph()
   │
   │        write ──► check ──► finish
   │                   │  ▲
   │                   ▼  │        at most 2 times
   │                 rewrite
   │
   │        write, rewrite:  llm_service.call_llm()  ─► OpenAI   (budget checked, usage recorded)
   │        check:           report_check_service     seven checks, no LLM
   │        finish:          paragraphs that still fail are taken out and counted
   │
   │  d. report_citation_service.number_citations()    [S12] → [1], one footnote per origin
   │  e. key_data_table(), yearly_table(), peer_table(), all_estimate_tables()
   │  f. data_notes(), build_disclosures()
   ▼
repositories/report_repository.py    mark_done()  or  mark_failed()   ─► DB
   ▼
api/reports.py                       get_report()   GET /reports/{id} until "done"
```

## 4. Why the report is built in the background

A report takes about a minute, because the LLM is called once for every section and again for every rewrite. A request that waits a minute is easy to lose: the browser gives up, the user clicks again, and the report is paid for twice.

So the request only saves a row and answers. The work is done afterwards by a FastAPI background task, the same pattern the document upload uses.

- **A second click costs nothing.** While a report of a company is `pending` or `running`, asking again returns that same report.
- **The budget is checked before the row is saved**, so a used-up budget is reported at once and not a minute later.
- **A report never stays `running` for ever.** Whatever goes wrong in the job, the report ends as `failed` with a message. When the server starts, `fail_interrupted_reports()` marks every report that was still `pending` or `running` as failed, because their job died with the old server.
- The job has no request, so it opens its own database session (`open_session`).

## 5. The source lines

The LLM never sees a table or a database row. `report_material_service.build_material()` turns every number into one line with a tag:

```text
[S8]  Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore
[S70] Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) to 2,611.59 crore in FY2026 (year ended 2026-03-31)
[S165] Comparison: EBITDA margin of Jamna Auto Industries Limited, 15.09%, is above the peer median of 14.80%
[S171] Order by P/E, highest first: A Limited 34.82; B Limited 14.90
```

The first three lines are Jamna Auto Industries, from a real run on 28 December 2026; the last one only shows the form. They are examples, not current data.

There are four groups of lines. A section only gets the groups it needs:

| Group | What is in it | Used by the sections |
|---|---|---|
| key data | Company, sector, price, 52-week range, market cap, P/E | all |
| financials | The yearly numbers of the newest 4 years, their changes, the notes | Financial performance, Summary |
| peers | One line per number of every peer, the comparisons, the orders, how the peers were chosen | Peer comparison, Summary |
| estimates | The scenarios of both sets, the grid, the note that it is arithmetic | Estimates and valuation, Summary |

Three kinds of lines carry a judgement that our code made, so the LLM does not have to make it:

| Line starts with | It says | Written by |
|---|---|---|
| `Change:` | An item rose, fell or did not change from one year to the next. | `add_year_changes()` |
| `Comparison:` | The company is above, below or equal to the peer median, or to one peer. | `add_peer_comparisons()` |
| `Order by` | All companies in order for one item, highest first. | `add_peer_comparisons()` |

Every line also knows what it is about: which item (`revenue`, `pe`, ...) and whose number it is (the company, a named peer, or the median). The checks use this.

- A number that is missing gets no line, so the LLM has nothing to write about it.
- A value is written by one function, `show()`, for the lines and for the tables. A number in the text and in a table always looks the same.
- When the statements and the share price are in different currencies, the lines name both.

## 6. What the LLM does, and what it never does

The LLM gets the rules (`WRITER_RULES` in `report_graph.py`), the task of one section, a word limit and the source lines. It writes 2 to 4 short paragraphs and puts the tag of a line right after every number.

| The LLM does | The LLM never does |
|---|---|
| Write sentences from the source lines | Calculate, round or convert a number |
| Put a source tag after every number, date and year | Decide which of two numbers is higher, or whether something rose or fell |
| Use a comparing word when a `Change`, `Comparison` or `Order` line says it | Write a table, a footnote, a note or a disclosure |
| Leave out what the sources do not say | Use its own knowledge about the company |
| | Give an opinion on buying or selling, or a price target |

The sections are written in this order: financials, peers, estimates, summary. The reader gets the summary first.

| Section | Word limit | Is written when |
|---|---|---|
| Financial performance | 260 | there are yearly numbers |
| Peer comparison | 200 | there are peers |
| Estimates and valuation | 220 | there are estimates |
| Summary | 160 | always |

An answer that was cut off by the token limit is not used: half a text is no text. The section is asked for again.

## 7. The seven checks in code

The prompt asks the LLM to follow the rules. The checks make sure of it. They are plain code in `report_check_service.py`, so the same text always gets the same result, and they cost nothing.

| Check | What it refuses | Example of a refused sentence |
|---|---|---|
| `check_text` | A number, date or year that is not in the line it cites, or that has no tag. | "Revenue was 2,650 crore [S8]" when S8 says 2,611.59 |
| `check_comparisons` | A comparing word (above, rose, fell, highest, improved, ...) that is not backed by a `Change`, `Comparison` or `Order` line cited right after it, or that says another direction than that line. | "P/E of 19.94 is above the peer median of 24.89" |
| `check_names` | A number given under the name of another item or another company than its line is about. | "Net profit was 2,611.59 crore [S8]" when S8 is the revenue line |
| `check_years` | A number given for another year than its line states. | "Revenue was 2,611.59 crore in FY2025 [S8]" when S8 is FY2026 |
| `check_words` | A number written in words, and a word that hides a calculation: doubled, tripled, twice, half, one third, threefold and the like. | "Net income nearly doubled", "about three thousand crore" |
| `check_advice` | Words of advice: undervalued, upside, recommend, buy rating, fair value and the like. "Price target" is allowed only in a sentence that says something is not one. | "The shares look undervalued" |
| `check_length` | A text more than 10% over the word limit of its section. | |

Some details that matter:

- **Why a comparison check is needed:** "19.94 is above 24.89" holds two correct numbers, so the number check alone cannot see that it is wrong.
- **One direction per tag.** "rose and then fell [S70]" is refused, because one line says one thing. Each word needs the tag of its own line.
- **Every cited line must say it.** A comparing word followed by two tags is accepted only when both lines say that direction.
- **Highest and lowest** are checked by the number: the sentence must give the number of the first or the last company of the cited `Order` line.
- **Why a word check is needed:** the number check only sees digits. "Net income doubled" and "about three thousand crore" hold no digit it could look up, so they passed every other check. Only a number word in front of a unit is refused ("two percent", "several hundred crore"). "The two sets" and "over four years" are plain writing and stay.
- **Names:** when the sentence with the number names no item, the sentence in front of it is looked at ("Revenue was ... . It rose to ..."). A number of a peer or of the median needs the name of that peer, or the words "peer median", in the same way.

## 8. Rewrite, or take it out

The graph in `agents/report_graph.py` has four nodes:

| Node | What it does |
|---|---|
| write | One LLM call for every section that has data. |
| check | The seven checks on every section. No LLM. A section without text is a problem too. |
| rewrite | Only the sections with problems go back to the LLM, together with the old text and the list of problems. |
| finish | A paragraph that still has a problem is taken out and counted. |

- A section is sent back at most 2 times (`MAX_REWRITES`). Two, because there are several checks: the second round is for what the first did not fix.
- After that, the paragraph with the problem is removed. The reader never sees a sentence that failed a check. How many paragraphs were removed is in every section (`removed_paragraphs`) and in the disclosures.
- A text that is only too long is never cut. A long text is not a wrong text.
- When no text of a section is left, the section keeps its tables and `missing` says that the text did not pass the checks.
- The graph stops after 10 steps (`MAX_GRAPH_STEPS`), so it cannot loop.
- **Why a text was sent back is written to the log.** Every time a section does not pass, `log_problems()` writes one line: the section, the round, and every refused number or word with its reason. The text of the report is not logged.

```text
{"level": "INFO", "logger": "app.agents.report_graph", "message": "report section did not pass the checks",
 "section": "estimates", "rewrites_so_far": 0, "problem_count": 1,
 "problems": ["paragraph 1: [S214] (this source is about Net margin, but the sentence does not name it)"]}
```

## 9. Tables, footnotes, notes and disclosures

**Tables** are built in `report_service.py` from the same data the source lines were built from. Every cell is finished text.

| Table | In section | What is in it |
|---|---|---|
| Key data | Summary | Company, sector, industry, both currencies, price with its day, 52-week high and low, market cap, P/E and trailing P/E with the year they stand on. |
| Financial performance by year | Financial performance | One row per item, one column per year, oldest first. All years are shown. A row without a number in any year is left out. |
| Peer comparison | Peer comparison | The company, every peer and the peer median. The note says how the peers were chosen and which peers had no data. |
| Estimate, and its valuation grid | Estimates and valuation | Bear, base and bull with their two assumptions; estimated EPS multiplied by every P/E. Once for the own-history set and once for the peer-growth set. No grid when there is no P/E. |

A missing value is shown as `n/a`. It is never zero and never a guess. Every table has a note that names its source.

**Footnotes.** While the text is written and checked, every number carries the tag of its line, such as `[S96]`. That is right for the check and hard to read. After the check, `report_citation_service.number_citations()` replaces the tags by footnote marks:

```text
before:  rose [S96] from 2,325.32 crore [S53] in FY2023 [S53] to 2,426.77 crore [S40]
after:   rose from 2,325.32 crore in FY2023 to 2,426.77 crore [1]

[1] Calculated by this app from: Screener Excel (uploaded)
```

One footnote is one origin: where the numbers came from, with the fetch time. The exact source lines stay with every footnote, so each number can still be traced. Only tags and spaces are changed, never a word or a number.

**Notes** come from the data: the notes of the summary, the warnings of every peer, and one more when uploaded files are used. The key data and the yearly table then use the organization's files, while the peer table uses market data for every company. The same ratio can differ a little between the two, and the note says so.

**Disclosures** are six fixed sentences written by us (`build_disclosures()`). The LLM never writes or changes them. They say that the report was produced by software, that it is not investment advice and not a research report of a registered research analyst, how the text was checked, how many paragraphs were removed, that the estimates are arithmetic, and that market data can be late or wrong.

## 10. What can fail

| What fails | Result |
|---|---|
| The ticker is unknown | 404, nothing is saved |
| Market data is down when the report is asked for | 502, nothing is saved |
| The LLM budget is used up when the report is asked for | 429, nothing is saved |
| The peers cannot be fetched, or none are found | The report is written without the peer section. `missing` says why. |
| The estimates cannot be calculated | The report is written without the estimates section. `missing` says why. For a bank, lender or insurer it says that the market data has no sales figure. |
| A section does not pass the checks after 2 rewrites | The failing paragraphs are removed and counted. |
| The LLM fails, or the budget runs out, while the report is built | Status `failed` with a message for the user. |
| Anything else goes wrong in the job | Status `failed` with a general message. The details go to the log, not to the user. |
| The server stops while a report is built | At the next start the report is marked `failed`: "Please ask again." |

## 11. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Summary](summary.md) | The company, its price and valuation, the numbers of every year and the notes. With the organization of the login, so uploaded files are used. |
| uses | [Peers](peers.md) | The peer table, the median, and the warnings of every peer. |
| uses | [Estimates](estimates.md) | Both sets of scenarios and both grids. |
| uses, through the summary | [Financial upload](financial-upload.md), [Annual report values](annual-report.md) | They decide the `level` of the report. |
| uses | OpenAI (the LLM) | The text of the sections, through `llm_service.call_llm()`: budget checked, usage recorded. |
| used by | the user | The three routes. Later: charts and a PDF built from the saved report. |

The report writer does not use the document search or the web search yet. Text sections that need them (business overview, industry) come later.

## 12. What is saved

| Data | Table | How long |
|---|---|---|
| One row per report: organization, company, who asked, ticker, status, error, the whole report as JSON, the two times | `reports` | Until it is deleted. There is no delete route yet. |
| Every LLM call with its tokens and cost, purpose `report` or `report_rewrite` | `llm_usage` | for the budget |

The report is saved as it was built. Reading it again later does not fetch new prices and does not call the LLM. `generated_at` says when it was built.

## 13. What it costs

A report needs one LLM call per section, plus one for every section that is sent back.

Real runs with the model `gpt-6-luna`, December 2026:

| Run | LLM calls | Rewrite rounds | Removed paragraphs | Time | Cost |
|---|---|---|---|---|---|
| Jamna Auto Industries, through the route | 5 | 1 | 0 | 54 s | $0.0051 |
| Jamna Auto Industries, `build_report()` | 6 | 2 | 0 | 54 s | $0.0054 |
| Apple, graph only | 4 | 0 | 0 | | $0.0037 |
| State Bank of India, graph only | 3 | 0 | 0 | | $0.0019 |

So a report costs about half a US cent. The data steps cost nothing.

- Every call checks the budget first (`LLM_BUDGET_USD`) and is recorded in `llm_usage`.
- The output of one call is limited to `REPORT_MAX_OUTPUT_TOKENS` (3000). The model is a reasoning model, and its reasoning tokens count toward this limit.
- The tests use a fake LLM and cost nothing.

## 14. Safety

- **The organization comes from the login token.** A report is built from the uploaded files of that organization only, and only that organization can read it. For another organization a report is "not found".
- **The source lines are data.** The rules tell the LLM not to follow an instruction found in a source. The lines are written by our own code from numbers; no text from an uploaded file or a web page is in them, and a file name typed by a user is never shown to the LLM.
- **A number the LLM writes must stand in the line it cites.** If it does not, code refuses the sentence. The names of companies, sectors and industries in the lines come from the market data.
- **No advice.** The prompt forbids it, the advice check enforces it, and the disclosures say it.
- **Error messages for the user are fixed sentences.** Internal details go to the log.
- **No LLM-written code is run.**

## 15. Looking at a run with LangSmith

A graph run can be sent to LangSmith, where every node, every prompt and every answer can be looked at. This is how the reasons for a rewrite were studied.

| Setting in `.env` | Meaning |
|---|---|
| `LANGSMITH_TRACING` | `true` turns tracing on. The default is off. |
| `LANGSMITH_API_KEY` | The key of your LangSmith account. |
| `LANGSMITH_PROJECT` | The project the runs are saved in. |

Tracing only runs when all three hold: the switch is on, a key is set, and `ENVIRONMENT` is `development` (`core/tracing.py`). With tracing on, the prompts and the answers are sent to the servers of LangSmith, so it is for development only. The tests always run with tracing off.

## 16. Known limits

- The checks are rules, not understanding. Two cases are known that they do not catch: the company's own number written under the name of a peer in a sentence that also names that peer, and two years swapped inside one sentence.
- The estimates section often needs one rewrite. It lists three cases for two sets, and the LLM tends to name an item once ("net margin of 8.20%") and then shorten it ("margin of 8.46%") or give the next numbers without a name. The name check sends that back, and the rewrite fixes it. In a sample of 4 real first drafts (28 December 2026) 2 failed this way; the other checks found nothing. A stricter rule in the prompt removed the name problem but made 3 of 4 drafts longer than the word limit, so it was not kept.
- The word check is a list of words. A calculation said in a way that is not on the list ("most of the profit", "virtually debt-free") is not caught.
- Why a text was sent back is in the server log only, not in the saved report. The drafts themselves can only be seen in LangSmith, and only when tracing was on for that run.
- The evidence is a handful of real runs on three companies. There is no evaluation set for the report text yet.
- The report has no business overview and no industry section yet, because those need the document search and the web search.
- A bank, lender or insurer gets no estimates from market data alone. The report says why.
- When the statements and the share price are in different currencies, nothing is converted: there is no P/E and no grid, and a note says so.
- The background job runs inside the server process. There is no queue and no automatic retry: a report that failed has to be asked for again.
- There is no route to delete a report, and no limit per day besides the LLM budget.
- The text can still contain mistakes that are not about a number. The disclosures tell the reader to read it together with the tables.

## 17. Where to change what

| I want to... | Open |
|---|---|
| Change the rules for the LLM | `WRITER_RULES` in `backend/app/agents/report_graph.py` |
| Add a section, or change a task or a word limit | `SECTIONS` in `report_graph.py`, and `REPORT_ORDER` in `backend/app/services/report_service.py` |
| Change how often a text is sent back | `MAX_REWRITES`, `MAX_GRAPH_STEPS` in `report_graph.py` |
| Change what the LLM is told after a failed check | `build_rewrite_note()` in `report_graph.py` |
| Change a check, or add one | `backend/app/services/report_check_service.py`, and call it in `check_node` in `report_graph.py` |
| Change the comparing words or the advice words | `COMPARE_WORDS`, `ADVICE_WORDS` in `report_check_service.py` |
| Change the words that count as a calculation or as a number in words | `MATH_WORDS`, `NUMBER_WORD`, `UNIT_WORD` in `report_check_service.py` |
| Change what is logged when a text does not pass | `log_problems()` in `report_graph.py` |
| Change which numbers become source lines | `YEAR_ITEMS`, `PEER_ITEMS`, `REPORT_YEARS` in `backend/app/services/report_material_service.py` |
| Change a table | `key_data_table()`, `yearly_table()`, `peer_table()`, `estimate_tables()` in `report_service.py` |
| Change the footnotes | `backend/app/services/report_citation_service.py` |
| Change the disclosures or the notes | `build_disclosures()`, `data_notes()` in `report_service.py` |
| Change the messages of a failed report | `run_report()` in `report_service.py` |
| Change the routes or the status codes | `backend/app/api/reports.py` |
| Change the fields of the answer | `backend/app/schemas/report.py` |
| Change the table or the queries | `backend/app/models/report.py`, `backend/app/repositories/report_repository.py`, and a new Alembic migration |
| Change the output limit of one call | `REPORT_MAX_OUTPUT_TOKENS` in `.env` |
