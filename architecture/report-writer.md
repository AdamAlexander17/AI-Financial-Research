# Report writer: how it works

This page explains one component: the report writer. Give it a ticker and it builds a research report for that company: a summary, the financial performance, the peer comparison, and the estimates, each with text and tables, followed by footnotes, notes and disclosures. When an annual report is linked to the company, the report also says what the company does: the [business overview](business-overview.md). When the web search is set up, it also says what web pages report about the industry of the company: the [industry](industry.md) section.

The idea in one line: **the LLM writes sentences only. Code gives every number, builds every table and checks every sentence.**

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [business overview](business-overview.md), [industry](industry.md), [charts and PDF](report-pdf.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [Why the report is built in the background](#4-why-the-report-is-built-in-the-background)
5. [The source lines](#5-the-source-lines)
6. [What the LLM does, and what it never does](#6-what-the-llm-does-and-what-it-never-does)
7. [The eight checks in code](#7-the-eight-checks-in-code)
8. [Rewrite, or take it out](#8-rewrite-or-take-it-out)
9. [Tables, footnotes, notes and disclosures](#9-tables-footnotes-notes-and-disclosures)
10. [What can fail](#10-what-can-fail)
11. [Connected to](#11-connected-to)
12. [What is saved](#12-what-is-saved)
13. [What it costs](#13-what-it-costs)
14. [Safety](#14-safety)
15. [Looking at a run with LangSmith](#15-looking-at-a-run-with-langsmith)
16. [Known limits](#16-known-limits)
17. [Trying it on real companies](#17-trying-it-on-real-companies)
18. [Where to change what](#18-where-to-change-what)

## 1. What it does

| Part of the report | What is in it | Who makes it |
|---|---|---|
| `sections` | Summary, Business overview, Industry, Financial performance, Peer comparison, Estimates and valuation. Each has a text and its tables. The business overview and the industry section have no table; each has a `note` that says whose words it repeats. | Text: the LLM, then checked by code. Tables: code. |
| `footnotes` | Where the numbers of the text come from: the source, the fetch time, and the exact lines that were used. | code |
| `level` | What the report is built from: market data only, or also the organization's uploaded Excel file, annual report, or both. | code |
| `missing` | The parts that are not in the report, and why. | code |
| `notes` | What the reader must know about the data, for example two sources that disagree on debt. | code |
| `disclosures` | Fixed text: written by software, not advice, how the text was checked, how many paragraphs were removed. | fixed text |
| `rewrites` | How many times the checks sent text back to the LLM. | code |

The report gives no buy, sell or hold opinion and no price target.

## 2. The routes

All five need a login. The organization comes from the login token.

| Route | What it does | Status codes |
|---|---|---|
| `POST /companies/{ticker}/reports` | Asks for a report. The answer comes at once with status `pending`; the report is built afterwards. | 202 a new report was started, 200 a report of this company is already on its way (that one is returned), 404 unknown ticker, 429 the organization has used up its reports of today or the LLM budget is used up, 502 market data failed |
| `GET /reports/{id}` | One report: its status and, when it is `done`, its content. Ask again until it is `done` or `failed`. | 200, 404 not found or of another organization |
| `GET /reports/{id}/pdf` | A finished report as a PDF file, with its charts. Code lays it out from the saved report: no LLM call. See [report-pdf.md](report-pdf.md). | 200, 404 not found or of another organization, 409 the report is not finished, or it failed |
| `GET /reports` | The newest 50 reports of the organization, without their content. | 200 |
| `DELETE /reports/{id}` | Deletes one report. Only the person who asked for it, or an admin of the organization. | 204 deleted, 403 not yours to delete, 404 not found or of another organization, 409 the report is still being built |

**The daily limit.** An organization can ask for 20 reports in one day (`REPORT_DAILY_LIMIT` in `.env`). The day starts at midnight UTC, as for the web searches. A report costs LLM calls and two web searches, and the LLM budget is shared by the whole app, so one organization must not be able to use it up in a day. Every report that was asked for counts, whatever became of it: done, failed or deleted. A second click on a report that is on its way is no new report and is not refused.

**What delete does.** The content of the report and its error text are removed, and the report is gone from `GET /reports` and `GET /reports/{id}`. Its row stays in the table with the status `deleted`: the ticker, who asked for it and when. If the row were removed, a user could ask for a report, delete it and ask again without end, and the daily limit would stop nobody. A report that is waiting or being built cannot be deleted, because the job would save its text into a deleted report; ask again when it is done.

The status of a report:

| Status | Meaning |
|---|---|
| `pending` | Saved, the job has not started yet. |
| `running` | The job is building the report. |
| `done` | `content` holds the report. |
| `failed` | `error` holds a message written for the user. |
| `deleted` | Deleted by a user. Never shown: the row only counts for the daily limit. |

## 3. The flow, step by step

![Report writer flow](images/16-report-flow.png)

The same flow as text:

```text
api/reports.py                       create_report()                  (no login → 401)
   ▼
services/report_service.py           start_report()
   │  1. company_service.get_company()        unknown ticker → 404, market data down → 502
   │  2. a report of this company is pending or running?   → give that one back (200)
   │  3. check_daily_limit()                  20 reports of today already asked for → 429
   │  4. usage_service.check_budget()         budget used up → 429
   │  5. report_repository.create_report()    status "pending", commit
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
   │     add_overview()
   │        report_overview_service.find_overview()    extra: pieces of the linked annual report,
   │                                                   or the reason why there are none
   │     add_industry()
   │        report_industry_service.find_industry()    extra: sentences of web pages about the
   │                                                   industry, or the reason why there are none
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
   │        check:           report_check_service     eight checks, no LLM (the overview: its own nine,
   │                                                   the industry section: its own eleven)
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

There are six groups of lines. A section only gets the groups it needs:

| Group | What is in it | Used by the sections |
|---|---|---|
| key data | Company, sector, price, 52-week range, market cap, P/E | all |
| financials | The yearly numbers of the newest 4 years, their changes, the notes | Financial performance, Summary |
| peers | One line per number of every peer, the comparisons, the orders, how the peers were chosen | Peer comparison, Summary |
| estimates | The scenarios of both sets, the grid, the note that it is arithmetic | Estimates and valuation, Summary |
| overview | One line with the name of the company, and pieces of text copied from the annual report that is linked to it. Each piece starts with "Annual report text: ". | Business overview only |
| industry | One line with the company, its industry and its country, and single sentences of web pages. Each sentence is a line of its own and starts with "Web page text: ". | Industry only |

Three kinds of lines carry a judgement that our code made, so the LLM does not have to make it:

| Line starts with | It says | Written by |
|---|---|---|
| `Change:` | An item rose, fell or did not change from one year to the next. | `add_year_changes()` |
| `Comparison:` | The company is above, below or equal to the peer median, or to one peer. | `add_peer_comparisons()` |
| `Order by` | All companies in order for one item, highest first. | `add_peer_comparisons()` |

Every line also knows what it is about: which item (`revenue`, `pe`, ...) and whose number it is (the company, a named peer, or the median). The checks use this.

The overview group and the industry group are the two that hold text we did not write. Their lines are marked as untrusted (`Source.untrusted`), no other section is shown them, and each of the two sections is shown its own group and no other. See [business-overview.md](business-overview.md#5-what-the-llm-is-shown-and-what-it-never-sees) and [industry.md](industry.md#5-what-the-llm-is-shown-and-what-it-never-sees).

- A number that is missing gets no line, so the LLM has nothing to write about it.
- A value is written by one function, `show()`, for the lines and for the tables. A number in the text and in a table always looks the same.
- When the statements and the share price are in different currencies, the lines name both. The P/E line then reads "P/E on the EPS of FY2026 (year ended 2026-03-31): 14.44 (EPS 0.81 USD, converted at 1 USD = 93.48 INR)", every grid line ends with "in INR after the EPS was converted at 1 USD = 93.48 INR", and the origin of these lines names the source and the time of the rate, also for a converted P/E in the peer table. In such a report every money amount and every price is written with its currency ("Market cap: 438,645.98 crore INR", "Revenue, FY2026 (year ended 2026-03-31): 20,158.00 million USD"), also in the peer lines, the comparison lines and the lines that compare two years, so rupees and dollars cannot be mixed up. A report with one currency says the currency once. See [exchange-rate.md](exchange-rate.md).

**A bank.** When the annual report of a bank was read (see [bank ratios](bank-ratios.md)), up to six more yearly items get lines: the gross NPA ratio, the net NPA ratio, the provision coverage ratio, the net interest margin, the capital adequacy ratio and, for a bank that prints a table of key ratios, the cost to income ratio (`BANK_YEAR_ITEMS`). They are not calculated by this app, so their origin is not "Calculated by this app" but the page they are printed on:

```text
Gross NPA ratio, FY2026 (year ended 2026-03-31): 1.49%        origin: Uploaded annual report of the bank, page 244, as printed
```

The section "Financial performance" then gets another task and other items (`BANK_FINANCIALS_TASK`, `BANK_FINANCIALS_ITEMS`): revenue, net income, ROE and the six ratios, instead of the debt to equity ratio and the cash conversion cycle, which a bank does not have. A bank whose annual report was not read keeps the usual task. The yearly table shows a row for every ratio that has a number, and its note names the first and the last of these rows and says that they are printed, not calculated.

## 6. What the LLM does, and what it never does

The LLM gets the rules (`WRITER_RULES` in `report_graph.py`), the task of one section, a word limit and the source lines. It writes 2 to 4 short paragraphs and puts the tag of a line right after every number. The business overview has its own rules (`TEXT_RULES`): 1 or 2 short paragraphs, the tag of a piece at the end of every sentence, and the words of that piece. The industry section has its own too (`WEB_RULES`): the LLM writes no sentence of its own there, it chooses sentences of web pages and copies them, each with the tag of its source.

| The LLM does | The LLM never does |
|---|---|
| Write sentences from the source lines | Calculate, round or convert a number |
| Put a source tag after every number, date and year | Decide which of two numbers is higher, or whether something rose or fell |
| Use a comparing word when a `Change`, `Comparison` or `Order` line says it | Write a table, a footnote, a note or a disclosure |
| Leave out what the sources do not say | Use its own knowledge about the company |
| | Give an opinion on buying or selling, or a price target |

The sections are written in this order: financials, peers, estimates, overview, industry, summary. The reader gets the summary first, then the overview and the industry section, then the numbers (`REPORT_ORDER`).

Two parts of the prompt come from looking at real first drafts (28 December 2026):

- **The full name with every number.** The estimates section lists three cases for two sets. The LLM named an item once ("net margin of 8.20%") and then shortened it ("margin of 8.46%") or gave the next numbers without a name. The name check sent 2 of 4 sampled first drafts back for this, and the one real report run that was traced before them. Rule 10 now says: give the full name with every number, also in a list.
- **The name once in a sentence, not in front of every number.** Asked for "the full name with every number", the LLM wrote "Revenue rose from revenue of 2,325.32 crore in FY2023 to revenue of 2,426.77 crore in FY2024" in 4 of 5 reports. No check refused it, because it is correct; it was found by reading the saved texts. Rule 10 now says: every sentence names the item of each number, numbers of different items each get their name, and several numbers of one item need the name only once. In the next three reports no sentence repeated a name.
- **The owner in front of its number.** The owner check reads whose number it is in the words in front of the number (section 7). A right sentence with the owner behind its number ("was below the peer median, at 19.05 versus 23.95") was refused and cost a rewrite, most likely twice in one real summary. Rule 10 now shows the form: the name of the peer or the words peer median right in front of that number, the number of the company first, with the example "P/E of 19.76 [S150] was below the peer median of 24.70 [S150]" and the form not to use. In the two reports of run 18 every sentence that compares with a peer or with the median was written this way, and no draft was refused by the owner check (section 17).
- **The estimates text does not repeat the tables.** With full names, a list of every number was longer than the word limit in 3 of 4 drafts. The task now asks for three items per case (assumed revenue growth, assumed net margin, EPS) and leaves revenue and net income to the tables.

After both changes, 4 of 4 sampled first drafts of the estimates section passed every check, and so did all four sections of one full report.

- **The financials text does not go through every item.** The source lines held 16 items for 4 years at that time (17 since working capital days were added). Asked to describe "revenue, profit, margins, returns and the working capital days", the LLM tried to cover all of it: in the first eval run one first draft had 305 words and one rewrite 328, against a limit of 260. Asking for "the oldest and the newest year" made it worse (287 and 396 words in three drafts), because the direction words need a `Change` line for every yearly step. The task now names six items (revenue, net income, net margin, ROE, debt to equity, cash conversion cycle) and leaves the rest to the table. After that, none of 8 sampled first drafts on three companies was too long, and none of the 3 in the second eval run.
- **An item the sources do not give is skipped.** Sun Pharma has debtor days but no cash conversion cycle, and the LLM wrote "The sources provide debtor days, not ..." without a tag, which the source check refuses. The task now says to skip such an item without mentioning it; the table shows `n/a` for it.
- **The financials section is shown the lines of its six items only** (`Section.items`, `sources_for()`). In the 8 real drafts written with the new task no line of another yearly item was cited, so those lines (about 60% of the lines of the section) only cost tokens and invited a wrong tag. Because the checks only know the lines of the section, the LLM now cannot write about another yearly item there at all: its numbers would be refused. The summary section still gets every line.

| Section | Word limit | Is written when |
|---|---|---|
| Financial performance | 260 | there are yearly numbers |
| Peer comparison | 200 | there are peers |
| Estimates and valuation | 220 | there are estimates |
| Business overview | 150 | an annual report is linked to the company and the search found text in it |
| Industry | 150 | the web search found at least 3 usable sentences about the industry |
| Summary | 160 | always |

An answer that was cut off by the token limit is not used: half a text is no text. The section is asked for again.

## 7. The eight checks in code

The prompt asks the LLM to follow the rules. The checks make sure of it. They are plain code in `report_check_service.py`, so the same text always gets the same result, and they cost nothing.

| Check | What it refuses | Example of a refused sentence |
|---|---|---|
| `check_text` | A number, date or year that is not in the line it cites, or that has no tag. | "Revenue was 2,650 crore [S8]" when S8 says 2,611.59 |
| `check_comparisons` | A comparing word (above, rose, fell, highest, improved, ...) that is not backed by a `Change`, `Comparison` or `Order` line cited right after it, or that says another direction than that line. | "P/E of 19.94 is above the peer median of 24.89" |
| `check_names` | A number given under the name of another item or another company than its line is about. Also a number given to the wrong owner when both owners are named (`check_owners`), and the two numbers of a comparison the wrong way round when an owner is left unsaid (`check_sides`). | "Net profit was 2,611.59 crore [S8]" when S8 is the revenue line; "Its P/E of 24.70 [S150] is below the peer median of 19.76 [S150]" when the line says it the other way round; "Compared with the peer median, P/E of 24.70 [S152] was below [S150] 19.76 [S7]" |
| `check_years` | A number given for another year than its line states. The year right behind a number is its year. | "Revenue was 2,611.59 crore in FY2025 [S8] and 2,270.14 crore in FY2026 [S24]" when S8 is FY2026 and S24 is FY2025 |
| `check_words` | Two things. (1) Words on five lists, which say something no source line says: a number written in words; a calculation in words (doubled, twice, half, threefold, most of, debt-free); a judgement of size or quality (strong, sharp, modest, large, healthy, manageable, attractive); a reason (due to, driven by, because); a look into the future (is expected to, will rise, outlook, guidance). (2) Any word that is not a known plain word, in the places where a judgement is made: after "is", "was", "looks", "remains"; after a word of change; in front of a financial word; and every word ending in -ly. | "Net income nearly doubled", "a large part of the profit", "debt is tolerable", "revenue rose nicely", "enviable margins" |
| `check_sourced` | A sentence that speaks about a financial item (revenue, margins, profit, debt, cash flow, a ratio, ...) and cites no source line at all. | "Margins have been under pressure." |
| `check_advice` | Words of advice: undervalued, upside, recommend, buy rating, fair value and the like. "Price target" is allowed only in a sentence that says something is not one. | "The shares look undervalued" |
| `check_length` | A text more than 10% over the word limit of its section. | |

Some details that matter:

- **Why a comparison check is needed:** "19.94 is above 24.89" holds two correct numbers, so the number check alone cannot see that it is wrong.
- **One direction per tag.** "rose and then fell [S70]" is refused, because one line says one thing. Each word needs the tag of its own line.
- **Every cited line must say it.** A comparing word followed by two tags is accepted only when both lines say that direction.
- **Highest and lowest** are checked by the number: the sentence must give the number of the first or the last company of the cited `Order` line.
- **Why a word check is needed:** the number check only sees digits. "Net income doubled" and "about three thousand crore" hold no digit it could look up, so they passed every other check. Only a number word in front of a unit is refused ("two percent", "several hundred crore"). "The two sets" and "over four years" are plain writing and stay.
- **A word the cited line says is allowed.** The word check lets a word pass when the source line cited in the same sentence contains it: "ROCE before exceptional items" is the name of an item, and a note of ours may say "not meaningful". The LLM may repeat what the line says. It may not borrow the word for another sentence: "the valuation is high [S5]" does not pass because another line is called "52 week high".
- **Why the places are checked, and not only lists.** A list of bad words is never complete: "tolerable", "nicely" and "enviable" were on no list and passed. A judgement is nearly always made in one of four places: after a linking verb ("debt is tolerable", "this is a record"), after a word of change ("rose nicely"), in front of a financial word ("enviable margins"), or with a word ending in -ly ("comfortably"). In these places the rule is turned round: only a number, a name, a word of the cited line, a comparing word (the comparison check looks after those) or a known plain word may stand there. The plain words are in `backend/app/services/report_known_words.txt`: about 450 words that real reports used and a person has read, and the small words of the language. For the industry "Drug Manufacturers" a text may say "is a drug manufacturer", when the sentence cites the company line. In the real drafts that were kept with their source lines (25 texts), this rule refused nothing.
- **A word inside a name is not a claim.** A company can be called "Peak Resorts" or "Solid Half Price Stores", and an industry "Home Improvement Retail". The company line carries its proper names (`Source.names`), and the comparison check and the word check cover these names before they look for their words. The name itself gives no word to the list of allowed words either.
- **"Because", "therefore" and the reason a line gives.** A note of ours can give a reason itself: "The statements are in another currency than the share price, so there is no grid." A sentence that cites such a line may say the same with "because", "therefore", "hence", "thus" or "consequently". In any other sentence these words are refused like "due to".
- **Why a source check is needed:** the other checks look at numbers and at certain words. "Margins have been under pressure" has neither. A sentence about a financial item must end with the tag of the line it is based on, so that it can be traced like a number; a sentence that explains the method ("these are estimates, not facts") names no item and needs no tag.
- **Names:** when the sentence with the number names no item, the sentence in front of it is looked at ("Revenue was ... . It rose to ..."). A number of a peer or of the median needs the name of that peer, or the words "peer median", in the same way.
- **Whose number is it.** A `Comparison` line holds two numbers, the company's and the median's or the peer's, and an `Order` line one for every company. A sentence could name both owners and still give each number to the wrong one; the number check, the comparison check and the name check all passed it. So for every number the cited line is asked whose it is: in a `Comparison` line the number in front of "is above" is the company's and the one behind it the other's, in an `Order` line each number stands behind its company. The text is asked the same: the last owner named in front of the number counts (a peer, "the peer median", the company by its name or as "the company" or "its"). When the two do not agree, the number is refused. "its" after the name of a peer can mean either company, so such a number is not judged. The reason that goes back to the LLM says how to put it right: each owner right in front of its own number, the number of the company first. Without that sentence a real summary was refused twice in a row (section 17, run 15).
- **The two sides of a comparison.** The owner check reads the owner in front of a number. A sentence can leave an owner unsaid and still be wrong: "Compared with the peer median, P/E of 23.95 [S152] was below [S165] 19.05 [S111]" passed all checks. Each number is in the line it cites, "below" is the direction of the `Comparison` line, and the owner check read "peer median" in front of 23.95 and nothing in front of 19.05. But the sentence gives the company the number of the median. So `check_sides` looks at every sentence that cites a `Comparison` line and gives both of its numbers: when the text does not name an owner in front of each of them, the numbers must stand in the order of the line, the company's first. A sentence that names both owners may give them in any order ("The peer median P/E was 23.95, and the company's P/E of 19.05 was below it"): the owner check has judged those. This was found by trying hand-written sentences against the real source lines of Jamna Auto, not by a report: no real draft was seen that way round.
- **Whose year is it.** The year right behind a number is its year: "2,611.59 crore in FY2026". Before, any year of the sentence was enough, so two years swapped inside one sentence passed. A `Change` line holds two numbers with a year behind each, and is read the same way. A number with no year behind it ("In FY2026, revenue was A and EBITDA was B") may still go with any year of its sentence. A number ends with a digit: in "2,270.14 crore in FY2025, and 2,611.59 crore in FY2026" the comma behind the year is not part of it. It used to be, so "2025," was not seen as a year, and this right sentence was refused while the same sentence without the comma passed.

**The business overview has its own set of checks.** It is written from copied text, not from lines of our code, so two of the eight do not fit it: the name check and the source check are about financial items. The describing-word part of the word check is switched off too, because it knows the words of number reports only. In their place stands one stricter check, `check_grounded`: every sentence must cite a piece, and every word must stand in the piece it cites. The other checks stay, and the word lists (judgement, reason, future) apply without exception: a word of the lists is refused even when the annual report says it. `check_section()` in `report_graph.py` picks the set for a section. The details are in [business-overview.md](business-overview.md#6-the-checks-in-code).

**The industry section has its own set too.** It is written from sentences of web pages, the least trusted source of the report. So the LLM writes no sentence of its own there: every sentence must be a copy of the one web sentence it cites, from its first word on, and it may stop early only where a clause of that sentence ends (`check_copied`). A sentence cites one source (`check_one_source`). Words about the future are refused in a wider list than in the other sections (`check_forecast`), and so are rankings and praise (`check_ranks`), also when the page prints them. The comparison check is not used: a copied sentence may say "rose" when the page says "rose". `check_web_section()` runs eleven checks in all. The details are in [industry.md](industry.md#7-the-checks-in-code).

## 8. Rewrite, or take it out

The graph in `agents/report_graph.py` has four nodes:

| Node | What it does |
|---|---|
| write | One LLM call for every section that has data. |
| check | The eight checks on every section (the business overview: its own nine, the industry section: its own eleven). No LLM. A section without text is a problem too. |
| rewrite | Only the sections with problems go back to the LLM, together with the old text, the list of its problems, and what the drafts before it were refused for. |
| finish | A paragraph that still has a problem is taken out and counted. |

- A section is sent back at most 2 times (`MAX_REWRITES`). Two, because there are several checks: the second round is for what the first did not fix.
- **The second rewrite is told what the first draft was refused for.** The LLM is shown only the newest draft and its problems. A real report showed what that costs: a word that was refused in the first draft came back in the third, and the paragraph was taken out (run 15 in section 17). So the graph keeps every problem of every draft of a section (`refused` in the state), and the note names the older ones under "A draft before this one was refused for these. Do not bring them back:" (`earlier_problems()`): without the ones the newest draft still has, each once, at most 10.
- After that, the paragraph with the problem is removed. The reader never sees a sentence that failed a check. How many paragraphs were removed is in every section (`removed_paragraphs`) and in the disclosures.
- A text that is only too long is never cut. A long text is not a wrong text.
- When no text of a section is left, the section keeps its tables and `missing` says that the text did not pass the checks. The business overview and the industry section have no table, so they are then left out of the report altogether; `missing` still says why.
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
| Key data | Summary | Company, sector, industry, both currencies, the exchange rate when the EPS was converted, price with its day, 52-week high and low, market cap, P/E and trailing P/E with the year they stand on. |
| Shareholding pattern | Summary | Only when a [shareholding pattern](shareholding.md) was read from the organization's annual report: the categories as the report names them, and one column for each of the two newest dates. The note names the page of each date. No sentence is written about this table, and its names are never shown to the LLM. |
| Financial performance by year | Financial performance | One row per item, one column per year, oldest first. All years are shown. A row without a number in any year is left out. |
| Peer comparison | Peer comparison | The company, every peer and the peer median. The note says how the peers were chosen and which peers had no data. When the rows are in different currencies, every market cap names its own. |
| Estimate, and its valuation grid | Estimates and valuation | Bear, base and bull with their two assumptions; estimated EPS multiplied by every P/E. Once for the own-history set and once for the peer-growth set. No grid when there is no P/E. For a company with two currencies the headings say which column is in which currency: "EPS (USD)" and "EPS x own current P/E (14.44), in INR". |

A missing value is shown as `n/a`. It is never zero and never a guess. Every table has a note that names its source.

**Charts.** The section "Financial performance" also gets the data of up to four charts (revenue, net income, margins, returns). Code builds it from the numbers of the table "Financial performance by year", with the same rounding, so a chart never shows a number the table does not show. The LLM never sees a chart and writes no sentence about one. See [report-pdf.md](report-pdf.md).

**Footnotes.** While the text is written and checked, every number carries the tag of its line, such as `[S96]`. That is right for the check and hard to read. After the check, `report_citation_service.number_citations()` replaces the tags by footnote marks:

```text
before:  rose [S96] from 2,325.32 crore [S53] in FY2023 [S53] to 2,426.77 crore [S40]
after:   rose from 2,325.32 crore in FY2023 to 2,426.77 crore [1]

[1] Calculated by this app from: Screener Excel (uploaded)
```

One footnote is one origin: where the numbers came from, with the fetch time. The exact source lines stay with every footnote, so each number can still be traced. Only tags and spaces are changed, never a word or a number.

A footnote of the business overview is one page of the annual report: the file, the day it was uploaded, the PDF page and the printed page. The piece of text that was copied from that page stays with the footnote in the same way.

A footnote of the industry section is one web page: its title, its link, the day it was published or last updated as the search service states it, the search service with the day of the search, and "Not checked by this app." The sentences of that page that were shown to the LLM stay with the footnote.

A mark belongs behind the number it stands for. The comparison check needs a tag right after a comparing word, so a text would read "was below [3] Fiem Industries Limited's P/E of 21.58 [8]". `settle_marks()` takes such a mark out of the middle of the phrase and adds its number to the next mark of the same sentence: "was below Fiem Industries Limited's P/E of 21.58 [3, 8]". When no later mark follows, it goes to the end of its sentence. A mark never moves into another sentence. A mark that the LLM wrote behind the full stop ("... currencies. [6]") is put in front of it.

The first version of this step missed marks: in "... of 21.69 [3, 4], below [4] HDFC Bank ..." it took the 4 of the mark in front for a number of the text, and so did the count that was meant to prove it. Reading five real reports showed 8 marks still in the middle of a phrase and 2 behind a full stop. After the fix, three new real reports (124 marks) had none of either, counted with a rule that does not use the app's own code.

**Notes** come from the data: the notes of the summary, the warnings of every peer, and one more when uploaded files are used. The key data and the yearly table then use the organization's files, while the peer table uses market data for every company. The same ratio can differ a little between the two, and the note says so. When both tables are for the same year, a second note names every ratio that differs, with both values (`two_bases_differences()`): "For FY2026 (year ended 2026-03-31) these ratios of the company differ between the two: revenue growth 9.61% in the yearly table and 9.27% in the peer table; ...". It looks at revenue growth, EBITDA margin, net margin, ROE and the debt to equity ratio. Every ratio is rounded to two places when it is calculated, and the two rounded numbers are compared, so a difference behind the second place is not named. These two notes are written for the reader when the report is put together; the LLM is not shown them (it is shown the notes of the summary only).

**Disclosures** are six fixed sentences written by us (`build_disclosures()`). The LLM never writes or changes them. They say that the report was produced by software, that it is not investment advice and not a research report of a registered research analyst, how the text was checked, how many paragraphs were removed, that the estimates are arithmetic, and that market data can be late or wrong. A report with a business overview gets a seventh: the overview says what the company says about itself, which can be incomplete or one-sided, and nobody checked it against other sources. A report with an industry section gets one more: the section is written from web pages of other publishers, a web page can be wrong, out of date or one-sided, and the app checked that the section says what the pages print, not the pages themselves.

## 10. What can fail

| What fails | Result |
|---|---|
| The ticker is unknown | 404, nothing is saved |
| Market data is down when the report is asked for | 502, nothing is saved |
| The LLM budget is used up when the report is asked for | 429, nothing is saved |
| The peers cannot be fetched, or none are found | The report is written without the peer section. `missing` says why. |
| The estimates cannot be calculated | The report is written without the estimates section. `missing` says why. For a bank, lender or insurer it says that the market data has no sales figure. |
| No annual report is linked to the company, the search finds no fitting text in it, or the document search cannot be reached | The report is written without the business overview. `missing` says why. |
| The web search is not set up, cannot be reached, has no search left for the organization today, or finds fewer than 3 usable sentences; or the market data names no industry or no country; or the app has no list of sites for the country of the company (only India has one) | The report is written without the industry section. `missing` says why. |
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
| uses, through the summary | [Bank ratios](bank-ratios.md) | The ratios of a bank (five from its notes, and the cost to income ratio when it prints a key ratios table), as printed, with their page. They change the task of the financials section. |
| uses, through the summary | [Shareholding pattern](shareholding.md) | The table "Shareholding pattern" of the summary section, built by code. It counts as use of the annual report for the `level` of the report. |
| uses, through the summary | [Exchange rate](exchange-rate.md) | For a company with two currencies: the rate in the P/E line, the grid lines, the key data table and the footnotes. |
| uses | [Business overview](business-overview.md), and through it [Documents](documents.md) and [Search](search.md) | The pieces of the annual report that is linked to the company, for the section on what the company does. |
| uses | [Industry](industry.md), and through it the web search (Tavily) | Sentences of web pages about the industry of the company, for the industry section. Two searches for every report, with the search limits of the organization. |
| uses | OpenAI (the LLM) | The text of the sections, through `llm_service.call_llm()`: budget checked, usage recorded. |
| used by | [Charts and PDF](report-pdf.md) | The saved report. Its yearly numbers become chart data while the report is built, and the saved report is laid out as a PDF file when the user asks for it. |
| used by | the user | The five routes. |

## 12. What is saved

| Data | Table | How long |
|---|---|---|
| One row per report: organization, company, who asked, ticker, status, error, the whole report as JSON (with the data of its charts), the two times | `reports` | Until it is deleted: then the content is removed and the row stays (section 2). |
| Every LLM call with its tokens and cost, purpose `report` or `report_rewrite` | `llm_usage` | for the budget |
| The three search embeddings of the business overview, purpose `document_search` | `llm_usage` | for the budget |
| The two web searches of the industry section: who, what and when | `web_searches` | for the search limits |

The report is saved as it was built. Reading it again later does not fetch new prices and does not call the LLM. `generated_at` says when it was built.

## 13. What it costs

A report needs one LLM call per section, plus one for every section that is sent back.

Real runs with the model `gpt-6-luna`, December 2026:

| Run | LLM calls | Rewrite rounds | Removed paragraphs | Time | Cost |
|---|---|---|---|---|---|
| Jamna Auto Industries, through the route | 5 | 1 | 0 | 54 s | $0.0051 |
| Jamna Auto Industries, `build_report()` | 6 | 2 | 0 | 54 s | $0.0054 |
| Jamna Auto Industries, `build_report()`, after the prompt changes of section 6 | 4 | 0 | 0 | 46 s | $0.0049 |
| Apple, graph only | 4 | 0 | 0 | | $0.0037 |
| State Bank of India, graph only | 3 | 0 | 0 | | $0.0019 |

So a report costs about half a US cent. The data steps cost nothing. The eval of section 17 gave the same picture on five companies: $0.0027 (a bank, three sections) to $0.0078 (two rewrite rounds) for one report, and 29 to 78 seconds.

- Every call checks the budget first (`LLM_BUDGET_USD`) and is recorded in `llm_usage`.
- The output of one call is limited to `REPORT_MAX_OUTPUT_TOKENS` (3000). The model is a reasoning model, and its reasoning tokens count toward this limit.
- The tests use a fake LLM and cost nothing.
- All numbers above are from reports without a business overview. With one, a report needs one more LLM call (more when it is sent back) and three small search embeddings. Measured on Infosys and Jamna Auto (runs 13 to 16 in section 17): the overview call has 2,400 to 2,500 input tokens and costs $0.0007 to $0.0011, and a whole report with the section cost $0.0046 to $0.0056 without a rewrite and up to $0.0111 with two rewrite rounds.
- The industry section adds two web searches (two credits of the search service, no money on the free plan) and one more LLM call. Measured on Jamna Auto and Infosys (run 18 in section 17): the call has 900 to 1,200 input tokens and costs $0.0005 to $0.0008, and a rewrite of the section about the same. The two full reports of that run, each with six sections, cost $0.0085 (three sections rewritten) and $0.0065 (one section rewritten). In run 19 the call for a longer industry text cost $0.0012 (Jamna Auto) and the one for a bank $0.0006; the two reports cost $0.0078 and $0.0035.

## 14. Safety

- **The organization comes from the login token.** A report is built from the uploaded files of that organization only, and only that organization can read it. For another organization a report is "not found".
- **The source lines are data.** The rules tell the LLM not to follow an instruction found in a source. The lines are written by our own code from numbers, with one exception: the pieces of the business overview are copied from an uploaded annual report. They are marked as untrusted, only the overview section is shown them, and every word written from them is checked ([business-overview.md](business-overview.md#11-safety)). The second exception: the sentences of the industry section are copied from web pages. They are marked as untrusted too, only the industry section is shown them, and every sentence written from them must be a copy of the sentence it cites ([industry.md](industry.md#12-safety)). The title and the link of a web page, and a file name typed by a user, are never shown to the LLM.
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

- The checks are rules, not understanding. Three cases that used to pass are closed now (a number given to the wrong owner, two years swapped inside one sentence, the two numbers of a comparison the wrong way round with an owner left unsaid; section 7). What is still not caught: a number whose owner is only said with "its" after the name of a peer, and a number with its year in front that is given for the wrong one of several years named in the same sentence.
- The owner check asks for one form: the owner in front of its number. Three right sentences are refused by it, each with the reason that says how to write it: "Compared with the peer median, P/E of 19.05 was below 23.95", "P/E was below the peer median, at 19.05 versus 23.95" and "19.05 for the company and 23.95 for the peer median". The check of the sides refuses one right form too: the other number first with its owner, then the company's number without one ("Against the peer median of 23.95, P/E of 19.05 was below"). Code cannot tell these from their wrong twins, so they cost a rewrite. Rule 10 now shows the LLM the form the check reads (section 6). In run 18 no draft used one of the refused forms; two reports do not prove that it never will.
- The prompt changes of section 6 rest on small samples: 16 full reports on five companies and some twenty single drafts. In the last two runs 27 of 31 first drafts passed; the rest needed one rewrite, mostly for a number or a year under the wrong tag. The log says why each time.
- The word check knows lists of words and four places in a sentence. A judgement made somewhere else, or with plain words, still passes: "The company is a cash machine [S1]", "Earnings quality deserves attention". The number in such a sentence is checked; the picture it paints is not. The other way round, a harmless word that is new can be refused in one of the four places and cost a rewrite, until a person adds it to the known words (section 17).
- The source check knows a fixed set of financial words. A sentence about the business that uses none of them ("The company enjoys loyal customers.") needs no tag and is not checked.
- Why a text was sent back is in the server log only, not in the saved report. The drafts themselves can only be seen in LangSmith, and only when tracing was on for that run.
- The evaluation of section 17 counts what the checks refuse and saves every finished text in `backend/evals/output/`. Whether a text that passed reads well and says the important things cannot be counted: a person has to read the saved texts.
- The industry section was written by the real LLM four times, for three companies, all Indian (runs 18 and 19 in section 17), and it is written only for companies of India: the app has no list of sites for another country yet. The app does not check whether a web page is right, and the section leaves out what pages say about the future. Its limits are in [industry.md](industry.md#13-known-limits).
- The business overview has been written by the real LLM for two companies only (Infosys and Jamna Auto). The text of Jamna Auto was sent back in three of four runs, the text of Infosys never. What was found and changed is in [business-overview.md](business-overview.md#14-real-runs), its limits in [business-overview.md](business-overview.md#12-known-limits).
- A draft of the summary was refused twice by the owner check in run 15 and passed after the second rewrite. The drafts were not saved then. The likely cause was found later with the real source lines (section 17): right sentences with the owner behind its number. It is likely, not proven: the two forms that give exactly the problems of the log were written by hand, the real drafts are gone.
- A bank, lender or insurer gets no estimates from market data alone. The report says why.
- When the statements and the share price are in different currencies, the EPS is converted at today's exchange rate for the P/E and the grid, and the report names the rate. Nothing else is converted. Without a rate, or when the converted P/E does not fit the market data's own, there is no P/E and no grid, and a note gives the reason. Three real reports of such a company were written on market data alone, all of Infosys (runs 8 to 10 in section 17). In the last one every amount carries its currency. No check enforces that. Two more were written after its Excel file and its annual report were uploaded (runs 11 and 12): the report is then in rupees throughout.
- The peer table uses market data for every row, so a company with an uploaded file shows two sets of ratios in one report: its own numbers in the financial section and the market data's in the peer section. The revenue growth of a company with two currencies is converted for the peer table and is close to, not equal to, the growth of its own accounts (Infosys: 9.27% in the peer section, 9.61% in the financial table). The footnotes tell the two sources apart, and a note of the report names every ratio that differs with both values (section 9). The text itself still gives both numbers and does not explain the difference.
- The background job runs inside the server process. There is no queue and no automatic retry: a report that failed has to be asked for again.
- A failed report counts for the daily limit like every other one, also when the failure was ours (the AI service was down). The limit is 20, so this rarely matters; it keeps the rule simple and cannot be worked around.
- A deleted report keeps its row without content (section 2). Nothing removes these rows yet.
- The daily limit and the delete route have tests (19 small changes made on purpose on a copy of the code, one at a time, each made a test fail); they were not tried by hand through a running server.
- The text can still contain mistakes that are not about a number. The disclosures tell the reader to read it together with the tables.

## 17. Trying it on real companies

`backend/evals/run_report_eval.py` builds one full report for every ticker it is given, with the same function the route uses, and prints what the checks found:

```text
python -m evals.run_report_eval JAMNAAUTO.NS SBIN.NS AAPL
```

For every report it prints the time, the LLM calls, the search embeddings, the rewrites and the cost; for every section the words, the removed paragraphs and whether the first draft passed; and for every refused draft the refused number or word with the reason (the same lines the server log gets from `log_problems()`). At the end come the totals.

A report that breaks off is not raised: the eval prints `NO REPORT` with the error and goes on with the next ticker. The calls that were made before the failure are paid for, so the line also gives their number and their cost, and they are in the total. The cost is read from the `llm_usage` table, where the app saves every call at once. Since the industry section was built, a report of the eval also makes two real web searches, when a key for the search service is set.

It also prints the **new words**: every word of the finished text that is not in `app/services/report_known_words.txt`. That file holds the words of earlier reports that a person has read, and the small words of the language (about 470 words; the LLM writes these reports with a small vocabulary). The word check of the app uses the same file (section 7), so a word that is added there is also allowed in the report. A word that a source line of the report says itself, such as the name of an item or a sector, is not counted as new. A new word is read by a person: a word that judges, explains or predicts goes on the list of the word check, a harmless one goes into the file.

Every finished text is saved in `backend/evals/output/<ticker>.txt` (the folder is not committed), because whether a text reads well can only be judged by reading it. Under the report the file holds **every answer of the LLM in the order it was given**, the refused drafts too, each with its section and with the source tags still in it. The log of the app holds only the refused word and the reason; why a draft was refused can only be understood next to its text. Twice a reason was lost before this was added. For the business overview the file also holds the note of the section and, under each footnote, the piece of the annual report it was written from, so the text can be read against its source. The same holds for the industry section: its note, and under each footnote the sentences of the web page. This is how the word list is kept honest: by reading what the LLM really wrote, not by guessing what it might write.

**What it showed (December 2026, model `gpt-6-luna`).**

| Run | Reports | Sections | First draft passed | Rewrite rounds | Removed paragraphs | Cost |
|---|---|---|---|---|---|---|
| 1: Jamna Auto, State Bank of India, Apple, Infosys, Sun Pharma | 5 | 19 | 15 | 4 | 0 | $0.0253 |
| 2: Jamna Auto, Infosys, Sun Pharma, after the fixes of run 1 | 3 | 12 | 10 | 2 | 0 | $0.0146 |
| 3: all five, with the check of describing words and the six-item lines | 5 | 19 | 18 | 1 | 0 | $0.0201 |
| 4: Jamna Auto, Apple, Sun Pharma, after the fixes of run 3 | 3 | 12 | 9 | 2 | 0 | $0.0166 |
| 5: Jamna Auto, State Bank of India, Sun Pharma, with the owner check and the stricter year check | 3 | 11 | 10 | 1 | 0 | $0.0116 |
| 6: State Bank of India, HDFC Bank, with the ratios of their annual reports | 2 | 6 | 4 | 2 | 0 | $0.0067 |
| 7: the same two, after the fix of run 6 | 2 | 6 | 5 | 1 | 0 | $0.0050 |
| 8: Infosys, with the EPS converted at the exchange rate | 1 | 4 | 4 | 0 | 0 | $0.0040 |
| 9: Infosys, after every amount of the company names its currency | 1 | 4 | 4 | 0 | 0 | $0.0048 |
| 10: Infosys, after the peer lines name the currency too | 1 | 4 | 4 | 0 | 0 | $0.0045 |
| 11: Infosys, with its Excel file and its annual report uploaded | 1 | 4 | 4 | 0 | 0 | $0.0043 |
| 12: Infosys, after the growth in the peer table is converted | 1 | 4 | 4 | 0 | 0 | $0.0041 |
| 13: Infosys, Jamna Auto, the first with the business overview | 2 | 10 | 9 | 1 | 0 | $0.0102 |
| 14: the same two, with the stricter word forms and the "not" check | 2 | 10 | 10 | 0 | 0 | $0.0103 |
| 15: the same two, with the first-person check | 2 | 10 | 7 | 2 | 1 | $0.0160 |
| 16: Jamna Auto, with the printed word in the reason and the memory of earlier drafts | 1 | 5 | 3 | 2 | 0 | $0.0082 |
| 17: Jamna Auto, after the short forms and the line about peers without data | 1 | 5 | 5 | 0 | 0 | $0.0053 |
| 18: Jamna Auto, Infosys, the first with the industry section, and with the owner form in rule 10 | 2 | 12 | 8 | 2 | 0 | $0.0151 |
| 19: Jamna Auto, State Bank of India, with the sites by country and the wider task of the industry section | 2 | 11 | 10 | 1 | 0 | $0.0113 |

- **No paragraph was removed in runs 1 to 14 and in runs 16 to 19.** Every refused draft was put right by one or two rewrites. Run 15 is the one exception: a paragraph of the business overview.
- **The source check and the wider word check gave no false alarm in run 1**, on 19 sections of 5 companies in 4 sectors and 2 currencies.
- **Run 1, what failed:** the financials text was too long twice (305 and 328 words against a limit of 260); Sun Pharma had numbers with a wrong or a missing tag in two sections; State Bank of India had a year in the summary that is not in the line it cites. The length was the only cause that came twice, so the financials task was changed (section 6).
- **Run 2, what failed:** "because" in a sentence about the Infosys currency note, and a sentence without a tag about an item Sun Pharma does not have. The first was a false alarm of the word check: the note gives that reason with "so". Both were fixed (section 7 and section 6) and have tests.
- **Run 3:** the check of describing words and the shorter list of lines for the financials section ran for the first time. 18 of 19 first drafts passed, against 15 of 19 in run 1, and the run cost a fifth less. The new rule refused nothing that was harmless.
- **Run 3, what reading the saved texts showed** (no check had counted it): the repeated names ("rose from revenue of ... to revenue of ...") and the footnote marks that were still misplaced. Both are described in section 6 and section 9 and were fixed.
- **Run 4, what failed:** a year under the wrong tag, "highest" without the number of the company it stands for, and "consequently" in a sentence about our own debt note. The last one was a mistake in the new rule (the word was let through as a reason the note gives and then refused as an unknown word ending in -ly); it is fixed and has a test. The repeated names were gone and no mark was misplaced.
- **Not run again after that last fix:** it is a change in code with a test, so no paid run was spent on it.
- **Run 5:** the owner check and the stricter year check (section 7) ran for the first time and refused nothing that was right. The one refused draft had a year next to a peer comparison, whose line has no year: the third time this was seen, each time in the summary. Rule 4 now says that a line without a year is cited without one; this sentence of the rule has not been run with the real LLM yet.
- **Run 6** was the first with the [ratios of a bank](bank-ratios.md). Both financials drafts were refused with 35 and 51 problems, all of one kind: "this source tag does not exist" for the lines of the bank ratios. The drafts were right; the check was wrong. The text is written with the bank's own financials section, but the check and the rewrite looked the section up in the list of usual sections, whose items do not include the bank ratios. Both now use the section the text was written with (`section_for()`), and two tests fail with the old lookup.
- **Run 7:** five of six first drafts passed. Both reports give the five ratios for FY2025 and FY2026 with the direction of the change lines, and the footnotes name the pages of the annual report. The one refused draft had a number without a source in the paragraph about the notes and was put right by one rewrite.
- **Run 8** was the first report of a company with two currencies since the [exchange rate](exchange-rate.md) was built. All four first drafts passed. The text gives the P/E of 14.30 on the converted EPS, compares it with the peer median, and says that the grid is arithmetic after converting the EPS from USD to INR. Reading the saved text showed two things no check counts: amounts in rupees and in dollars stood next to each other without a currency, and the footnote of the P/E taken from the peer table did not name the rate. Both were changed in the lines and have tests.
- **Runs 9 and 10** checked those changes. Run 9: the statement amounts and the company's own market cap carried their currency, but the market caps in the peer text did not, because all rows of the peer table were in one currency. The peer lines, the comparison lines and the lines that compare two years were changed. Run 10: every amount in the text carries its currency. The three new words of run 10 (converts, date, newer) are plain and went into the known words file. What reading them showed is in [exchange-rate.md](exchange-rate.md#7-checked-on-real-companies).
- **Runs 11 and 12** used the company's own files: every amount is in rupees and the market statements in USD are left out, which the text says. Run 11 passed every check and was still wrong in one sentence: "revenue growth of 4.57% was below the peer median of 7.22%" compared the growth of USD sales with the INR growth of the peers. No check can see that; reading the report did. The growth in the peer table is now converted (see [exchange-rate.md](exchange-rate.md#5-what-is-converted-and-what-is-not)). Run 12 reads "revenue growth of 9.27% was above peer median revenue growth of 7.22%", with a footnote that names the average exchange rates. One new plain word (fill) went into the known words file.
- The new words of all runs were read: all were plain (at, basis, describes, operates, statements, calculation, fiscal, ...) and went into the known words file, except "therefore", which went on the list of reason words. No judging word was found in any real report.

- **Runs 13 to 16** were the first with the [business overview](business-overview.md). What they showed about that section, and what was changed after each of them, is in [business-overview.md](business-overview.md#14-real-runs). For the other sections:
  - Run 15, summary: two drafts were refused by the owner check and the third passed. The drafts were not saved. The log kept the refused numbers: in the first draft the P/E and the EBITDA margin of the company, both "given to the peer median"; in the second draft these two again and the two numbers of the median, "given to the company itself". After run 17 hand-written sentences were tried against the real source lines of that day, for free. "P/E was below the peer median, at 19.05 versus 23.95, and EBITDA margin was above the peer median, at 15.09% versus 14.80%" gives exactly the two problems of the first draft, and "19.05 for the company and 23.95 for the peer median" gives those of the second. Both sentences are right: the owner is named, but behind its number or once for two numbers, and the check reads the owner in front. So the check was probably too strict about the form, not the drafts wrong. The reason of the check now says how to write it (section 7). The same try found a wrong sentence that passed, and the check of the sides was built for it (section 7).
  - Run 15, financials: "yielding" was refused as a describing word and left out by the rewrite.
  - Run 16, peers: "HEROMOTORS.NS was not included because it had no data" was refused for its "because". That is what our own code does with a peer without data. The line about these peers now gives the reason itself ("These peers had no data, so they are not in the table: ..."), and a test shows that the sentence passes. This was not run again with the real LLM.
  - The new words of these runs were read: "caters" and "comprises" are plain; "therefore" stood in a sentence about our own debt note, which gives that reason, so the reason check let it pass as it should.
  - Run 17: all five first drafts passed, the first Jamna Auto report with the business overview that needed no rewrite. The text was read against its sources and is right. It does not prove the two fixes it was run for: this time the overview did not use "i.e.", and the peer text did not mention the peer without data (the line about it was among the sources). The new words were read: "differs" is plain and went into the known words file; "average" stood in "not an average of the own-history estimates" and was left out of the file on purpose, because "margins were average" is a judgement and must stay refused.
  - While the check of the sides was tested, a mistake in the year check was found: a comma behind a year hid the year, and a right sentence was refused (section 7). Some of the rewrites for "a number under the wrong year" in earlier runs may have been this; the drafts are not there to tell.

- **Run 18** was the first with the [industry section](industry.md). What it showed about that section, and what was changed after it, is in [industry.md](industry.md#15-what-was-tried): both first drafts were right copies and were refused for a tag behind a full stop, which code now puts in order. For the other sections:
  - The owner form of rule 10 (section 6) was new. Summary and peer comparison of both reports give every number with its owner in front ("P/E of 19.26 was below the peer median P/E of 23.93"), and the owner check refused nothing. Both summaries passed as first drafts; in run 15 the summary was refused twice. Eight of the ten sections outside the industry section passed as first drafts.
  - Jamna Auto, business overview: "The Company is engaged in manufacture, distribution, sale and trading ..." was refused for "engaged". The word stands in another piece of the annual report than the one the sentence cited. The check was right, and the rewrite left the sentence out.
  - Jamna Auto, peers: "HEROMOTORS.NS was omitted because it had no data" was refused for "omitted", a word no report had used. It is harmless: it says what the line about peers without data says. The "because" was not refused, as the fix after run 16 intended; this is its first real proof. The rewrite wrote "HEROMOTORS.NS had no data".
  - The new words were read: "chose" ("The app chose peers automatically"), "calculate" and "omitted" are plain and went into the known words file.
  - Reading the Infosys text showed one thing no check counts: the summary gives a revenue growth of 9.61% from the company's file and, two sentences later, 9.27% from the peer table, which is calculated from market data. Both are true to their footnotes, and a reader sees two growth numbers for one company. A note of the app explained such a gap for debt (in the Jamna Auto report), not for growth. Since 31 December 2026 the notes name every ratio that differs between the yearly table and the peer table (section 9). Tried for free on the saved data of both companies: Infosys gets revenue growth 9.61% and 9.27%, EBITDA margin 23.67% and 25.32%, net margin 16.48% and 16.44%, ROE 31.71% and 33.85%; Jamna Auto gets EBITDA margin 15.17% and 15.09% and the debt to equity ratio 0.13 and 0.01. The text of the summary was not changed: it can still give both growth numbers.

- **Run 19** was the second with the [industry section](industry.md) and the first that wrote it for a bank. Both industry texts passed as first drafts; what reading them showed (a list of the kinds of banks cut in the middle) and what was changed is in [industry.md](industry.md#15-what-was-tried). For the other sections:
  - Ten of eleven first drafts passed, and the two reports cost $0.0078 (Jamna Auto, seven LLM calls) and $0.0035 (State Bank of India, five calls; a bank has no estimates section).
  - Jamna Auto, estimates: the opening sentence "The own-history figures are estimates calculated from the company's historical revenue growth and newest-year net margins, not facts." had no source tag. The source check refuses a sentence about a financial item without one, and it was right to: the rewrite gave the sentence the tag of the estimate lines and passed. This is the one rewrite of the run.
  - Jamna Auto, peers: "HEROMOTORS.NS was excluded because it had no data" passed. The line about peers without data gives that reason, so the "because" is allowed: the second real proof of the fix after run 16. The eval still lists "because" as a new word in every run that uses it. It stays out of the known words file on purpose, because a reason that no line gives must stay refused.
  - Both saved texts were read. The overview and the industry sentences were read against the page text under their footnotes. The sections agree in every number they share (the summary with the financials, the peers and the estimates), and the estimates and the two peer medians of the bank were calculated again by hand and fit. The numbers were not compared with a source outside the app. The financials text of Jamna Auto repeats the debt note (supplier's acceptances of 137.83 crore in the debt of the file, 11.91 crore of debt in the market data), and the text of the bank gives the five ratios of its annual report with the pages they stand on.
  - Not seen in this run: the notes that name every ratio that differs between the two tables (they are in the report, and the eval does not print the notes), and the rule that reads the next page of a statement (no file was read in this run).

Runs 1 to 12 had no business overview: it was built afterwards.

**One run is not in the table.** Between runs 15 and 16 a run of Jamna Auto lost its network connection (`getaddrinfo failed`) after two LLM calls. It gave no report and the eval printed a cost of $0.0000, but the `llm_usage` table shows $0.0018 for those two calls and the three searches. So runs 13 to 16 cost $0.0466 together by that table, not the $0.0447 this table adds up to; with run 17 it is $0.0519, with run 18 $0.0670, and with run 19 $0.0783. The eval now counts the calls of a report that breaks off, and a test fails with the old counting.

The eval calls the real LLM, about half a US cent for one report, so it is run by hand and never by the tests. `tests/test_report_eval.py` tests its counting and printing with a fake report.

## 18. Where to change what

| I want to... | Open |
|---|---|
| Change the rules for the LLM | `WRITER_RULES` in `backend/app/agents/report_graph.py` (`TEXT_RULES` for the business overview) |
| Change anything about the business overview: the search questions, the pieces, the word check, the note | see [business-overview.md](business-overview.md) |
| Change anything about the industry section: the sites, the searches, the sentences, the copy rule, the note | see [industry.md](industry.md) (`WEB_RULES` and `check_web_section()` in `report_graph.py`) |
| Add a section, or change a task or a word limit | `SECTIONS` in `report_graph.py`, and `REPORT_ORDER` in `backend/app/services/report_service.py` |
| Change how often a text is sent back | `MAX_REWRITES`, `MAX_GRAPH_STEPS` in `report_graph.py` |
| Change what the LLM is told after a failed check | `build_rewrite_note()` in `report_graph.py` |
| Change a check, or add one | `backend/app/services/report_check_service.py`, and call it in `check_section()` in `report_graph.py` (`check_quoted_section()` for the business overview) |
| Change the comparing words or the advice words | `COMPARE_WORDS`, `ADVICE_WORDS` in `report_check_service.py` |
| Change the words that count as a calculation or as a number in words | `MATH_WORDS`, `NUMBER_WORD`, `UNIT_WORD` in `report_check_service.py` |
| Change the words that count as a judgement, a reason or a look into the future | `SIZE_WORDS`, `REASON_WORDS`, `FUTURE_WORDS` in `report_check_service.py` |
| Change which words make a sentence "about a financial item" | `FINANCIAL_WORDS` in `report_check_service.py` |
| Change which names are covered before the word checks | `known_names()` in `report_check_service.py`, and `names=` in `add_source()` calls in `report_material_service.py` |
| Change where a footnote mark is placed | `settle_marks()` in `backend/app/services/report_citation_service.py` |
| Try the report writer on real companies | `backend/evals/run_report_eval.py` |
| Allow a plain word that the word check refused | `backend/app/services/report_known_words.txt` |
| Change the places where a describing word is looked for | `AFTER_LINKING`, `AFTER_CHANGE`, `BEFORE_FINANCIAL`, `ENDS_IN_LY` in `report_check_service.py` |
| Change which yearly items the financials section is shown | `items=` of the section in `SECTIONS` in `report_graph.py` |
| Change what is logged when a text does not pass | `log_problems()` in `report_graph.py` |
| Change which numbers become source lines | `YEAR_ITEMS`, `BANK_YEAR_ITEMS`, `PEER_ITEMS`, `REPORT_YEARS` in `backend/app/services/report_material_service.py` |
| Change what the financials section of a bank describes | `BANK_FINANCIALS_TASK`, `BANK_FINANCIALS_ITEMS` in `report_graph.py` |
| Change a table | `key_data_table()`, `yearly_table()`, `peer_table()`, `estimate_tables()` in `report_service.py` |
| Change the footnotes | `backend/app/services/report_citation_service.py` |
| Change the disclosures or the notes | `build_disclosures()`, `data_notes()` in `report_service.py` |
| Change the messages of a failed report | `run_report()` in `report_service.py` |
| Change the routes or the status codes | `backend/app/api/reports.py` |
| Change how many reports an organization may ask for in a day | `REPORT_DAILY_LIMIT` in `.env`; the check is `check_daily_limit()` in `report_service.py` |
| Change who may delete a report, or what delete removes | `delete_report()` in `report_service.py`, `mark_deleted()` in `backend/app/repositories/report_repository.py` |
| Change the fields of the answer | `backend/app/schemas/report.py` |
| Change the table or the queries | `backend/app/models/report.py`, `backend/app/repositories/report_repository.py`, and a new Alembic migration |
| Change the output limit of one call | `REPORT_MAX_OUTPUT_TOKENS` in `.env` |
