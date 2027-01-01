# Architecture

This folder explains how the backend is organised and how a request moves through it.

There are two ways to read it:

- **One component at a time.** Every component has its own page with its own flow diagram. Start with the table below.
- **How the components fit together.** Section 2 of this page shows who uses whom.

## The components

| Component | What it does | Page |
|---|---|---|
| Summary | Profile, price, valuation and the ratios of every year for one company. | [summary.md](summary.md) |
| Peers | The company next to similar companies, with the median. | [peers.md](peers.md) |
| Estimates | Bear, base and bull for the next year, and the grid of EPS × P/E. | [estimates.md](estimates.md) |
| Financial upload | A company's own numbers from an Excel file, merged with market data. | [financial-upload.md](financial-upload.md) |
| Annual report values | Numbers read from an uploaded annual report, checked by code, each with its page. | [annual-report.md](annual-report.md) |
| Bank ratios | The bank's side of annual report values: NPA ratios, provision coverage, net interest margin and capital adequacy, read from the notes, and the cost to income ratio from the bank's table of key ratios when it prints one. All shown as printed. | [bank-ratios.md](bank-ratios.md) |
| Shareholding pattern | Who holds the shares of the company, read from the table of its annual report by code alone: no LLM call, no cost. A table is used only when its rows add up to its total row of 100 and, when it prints share counts, to the number of shares we know. The categories are named as the report prints them. | [shareholding.md](shareholding.md) |
| Exchange rate | The summary's answer for a company that reports in one currency and trades in another: the EPS is converted for the P/E and the grid, the result is checked, and the rate is named. A currency label of the market data that is proven wrong is set aside. With the average rate of a year, an uploaded file is checked against market statements in another currency, and the revenue growth in the peer table is turned into the currency of the share price. | [exchange-rate.md](exchange-rate.md) |
| Documents | An uploaded PDF becomes searchable chunks with page numbers. | [documents.md](documents.md) |
| Search | Hybrid search in the uploaded PDFs: meaning and keywords. | [search.md](search.md) |
| Report writer | A research report from a ticker: text written by the LLM and checked by code, tables, footnotes, disclosures. | [report-writer.md](report-writer.md) |
| Business overview | The report's section on what the company does, written from the annual report that is linked to the company. Every word must stand in the page it cites. | [business-overview.md](business-overview.md) |
| Industry | The report's section on the industry of the company, written from web pages of a fixed list of sites. Every sentence is a copy of the one sentence it cites. | [industry.md](industry.md) |
| Charts and PDF | The charts of a report and the report as a PDF file, made by code from the saved report: no LLM call, no fetch, no cost. A chart shows the numbers of the yearly table and nothing else. | [report-pdf.md](report-pdf.md) |

Two more pages keep related components together in one place, for a reader who wants the whole picture of one area:

| Area | What is in it | Page |
|---|---|---|
| Company research | Summary, peers, estimates and the valuation grid together: which file calls which, every formula, a worked example. | [company-research.md](company-research.md) |
| Documents and search (RAG) | From an uploaded PDF to an answer with a page, together: reading, chunks, hybrid search, Qdrant and Docker, cost, evaluation. | [rag-pipeline.md](rag-pipeline.md) |

Every component page has the same parts: what it does, its routes, its flow step by step, what it is connected to, what is saved, the rules the code follows, the known limits, and where to change what.

**How to read the code:** pick a feature, open its route in `backend/app/api/`, and follow the calls downward. That is the same order the code runs in.

## Contents

1. [Folders and who calls whom](#1-folders-and-who-calls-whom)
2. [The components and how they are connected](#2-the-components-and-how-they-are-connected)
3. [Login flow](#3-login-flow)
4. [Chat flow with a tool call](#4-chat-flow-with-a-tool-call)
5. [Database tables](#5-database-tables)
6. [Where to change what](#6-where-to-change-what)
7. [Updating the diagrams](#7-updating-the-diagrams)

## 1. Folders and who calls whom

Each folder has one job. Calls only go downward: `api` → `services` → `repositories` → `models`.

![Backend architecture](images/01-architecture.png)

| Folder | Job |
|---|---|
| `app/api/` | Routes. Receives the HTTP request and returns the response. No business rules. |
| `app/schemas/` | The shape of each request and response (Pydantic). |
| `app/services/` | Business rules. Knows nothing about HTTP. |
| `app/repositories/` | Database queries only. |
| `app/models/` | Database tables (SQLAlchemy). |
| `app/integrations/` | Calls to outside services: OpenAI, Yahoo Finance, Tavily web search and the Qdrant vector database. |
| `app/tools/` | Functions the LLM is allowed to call. |
| `app/agents/` | LangGraph workflows. |
| `app/core/` | Config, database connection, security, logging. |

## 2. The components and how they are connected

An arrow means "uses". Calls only go downward: a component never depends on one above it.

![The components and how they are connected](images/15-component-map.png)

| Component | Uses | Is used by |
|---|---|---|
| [Documents](documents.md) | OpenAI (embeddings), Qdrant, PostgreSQL | Search, Annual report values, Business overview (the link between a PDF and its company) |
| [Search](search.md) | Documents | Chat, Annual report values, Business overview |
| [Financial upload](financial-upload.md) | Summary (the company and its market data, for the cross-check) | Summary, Estimates, Annual report values |
| [Annual report values](annual-report.md) | Documents, Search, Financial upload, Summary (the known numbers), OpenAI (the LLM) | Summary |
| [Bank ratios](bank-ratios.md) (inside the Annual report values box) | Documents, Search, Summary (is it a bank, the known years), OpenAI (the LLM) | Summary, Chat, Report writer |
| [Shareholding pattern](shareholding.md) (inside the Annual report values box) | Documents (every page of the report, put back together as printed), Summary (the company, its year ends and its share counts), Financial upload (the same from the file) | Summary, Chat, Report writer |
| [Summary](summary.md) | Financial upload, Annual report values, Yahoo Finance | Peers, Estimates, Chat, Report writer |
| [Exchange rate](exchange-rate.md) (inside the Summary box) | Yahoo Finance (the currency pair, its daily rates for the average of a year, and the market data's own P/E and revenue for the checks) | Summary, and through it Peers, Estimates, Chat, Report writer; Financial upload (the check of a file) |
| [Peers](peers.md) | Summary, Yahoo Finance | Estimates, Chat, Report writer |
| [Estimates](estimates.md) | Summary, Peers | Chat, Report writer |
| Chat | Summary, Peers, Estimates, Search, web search (Tavily) | the user |
| [Report writer](report-writer.md) | Summary, Peers, Estimates, Business overview, Industry, OpenAI (the LLM) | the user |
| [Business overview](business-overview.md) (inside the Report writer box) | Documents (the annual report linked to the company), Search, Summary (the company), Annual report values (the year of the linked report), OpenAI (the LLM) | Report writer |
| [Industry](industry.md) (inside the Report writer box) | Summary (the company, its industry and its country), web search (Tavily, with the search limits of the organization), OpenAI (the LLM) | Report writer |
| [Charts and PDF](report-pdf.md) (inside the Report writer box) | Report writer (the saved report), and through it Summary (the yearly numbers of the charts) | the user |

How to read the table, from the bottom of the picture to the top:

- **Documents** stands on its own. It turns a PDF into chunks and needs no other component.
- **Search** only needs those chunks.
- **Financial upload** and **Annual report values** are the two ways an organization gives the app its own numbers. The annual report reader needs the most help: the document, the search to find pages, and numbers we already know to check the pages against.
- **Shareholding pattern** is read from the annual report too, but without the LLM: code reads the table and checks that it adds up. It uses no search either: it looks at every page of the report.
- **Summary** puts the three sources together: annual report, Excel file, market data. It is the base of the company part.
- **Peers** calls the summary once for every company in the table.
- **Estimates** uses the summary for the history and the peers for the P/E and the growth of the industry.
- **Chat** sits on top. The LLM only chooses which tool to call. Every number in an answer comes from a component below.
- **Report writer** sits on top too, next to the chat. It takes the summary, the peers and the estimates, lets the LLM write the sentences, and checks every sentence in code.
- **Business overview** is one section of the report. It is written from text and not from numbers: pieces of the annual report that is linked to the company, found by the search. Every word of it is checked against the page it cites.
- **Industry** is one section of the report too, and the only one written from the web: sentences of pages of a fixed list of sites, found by two web searches. The LLM copies sentences, and every sentence is compared with the one it cites. It is written for a company of a country the app has a list of sites for, which is India so far; for another company the report says that the section is not available.
- **Charts and PDF** belong to the report too, and they are the one part of it that needs no LLM: code turns the numbers of the yearly table into chart data while the report is built, and lays the saved report out as a PDF file when the user asks for it. Nothing is fetched for a PDF.

Three things are the same in every component:

- **The organization comes from the login token.** Uploaded files and the numbers read from them belong to one organization. Market data is public and has no organization.
- **Numbers are calculated in code.** The LLM is called in three places only: the chat, the reading of annual report pages, and the text of a report. In all three, it never calculates. The shareholding pattern is read without it, and the charts and the PDF of a report are made without it.
- **Every number keeps its source:** market data with its fetch time, an uploaded file with its upload time, an annual report with its page. The sentences of the business overview keep theirs the same way: the file and the page. The sentences of the industry section keep the title, the link and the date of their web page.

## 3. Login flow

What happens on `POST /auth/login`, file by file.

![Login flow](images/02-login-flow.png)

The same flow as text:

```text
Browser / Swagger
   │  {"email": "...", "password": "..."}
   ▼
main.py                      middleware: create a request ID, start a timer
   ▼
api/auth.py                  login() route
   │                         schemas/auth.py: LoginRequest checks the email format
   ▼
services/auth_service.py     login_user()
   │
   ├─► repositories/user_repository.py   get_user_by_email()  ──► database
   │
   ├─► core/security.py                  verify_password()    is the password correct?
   │
   └─► core/security.py                  create_access_token() build the JWT
   ▼
api/auth.py                  build TokenResponse
   ▼
main.py                      middleware: write the log, add the X-Request-ID header
   ▼
Browser receives the token
```

## 4. Chat flow with a tool call

What happens on `POST /chat`.

One question can mean several LLM calls: one or more where the model asks for a tool, and one where it writes the answer from the tool results. Every LLM call goes through `llm_service.call_llm`, so every call is budget-checked and recorded.

One chat message can call the LLM at most 5 times (`MAX_LLM_CALLS`). The fifth call gets no tools, so the model has to write an answer from what it has found, and says what it could not find. Without this, a question that needs many searches would end in an error after the cost was already paid.

![Chat flow](images/03-chat-flow.png)

The same flow as text:

```text
Swagger:  POST /chat  + token
   ▼
main.py                     middleware starts
   ▼
api/deps.py                 get_current_user(): get the user from the token
   │                        (invalid token → 401, nothing else runs)
   ▼
api/chat.py                 chat() route, ChatRequest check (message 1-4000 chars)
   ▼
services/chat_service.py    send_message()
   │
   │  4a. find or create the conversation   ─► conversation_repository ─► DB
   │  4b. load the last 10 messages         ─► conversation_repository ─► DB
   │  4c. build the list: system prompt + history + new message
   │  4d. save the user message             ─► conversation_repository ─► DB
   │  4e. run the graph  ──────────────┐
   │                                   ▼
   │        agents/chat_graph.py   run_chat_graph()
   │
   │        ┌──────────── LOOP ────────────────────────────────┐
   │        │                                                  │
   │        │  [llm node]                                      │
   │        │     ▼                                            │
   │        │  services/llm_service.py   call_llm()            │
   │        │     1. usage_service.check_budget()  budget left?│
   │        │     2. integrations/llm_client.py generate()     │
   │        │            ──────────►  OpenAI                   │
   │        │     3. usage_service.record_usage() ─► DB        │
   │        │     ▼                                            │
   │        │  Did the LLM ask for a tool?                     │
   │        │     │                                            │
   │        │     ├─ YES ──► [tools node]                      │
   │        │     │            tools/financial_tools.py        │
   │        │     │            (or company, web, document tools)│
   │        │     │              ▼                             │
   │        │     │            services/financial_math_service │
   │        │     │              result "21.43%"               │
   │        │     │            back to the [llm node] ─────────┘
   │        │     │
   │        │     └─ NO ───► final answer, the loop ends
   │        └──────────────────────────────────────────────────
   │
   │  4f. save the answer                   ─► conversation_repository ─► DB
   ▼
api/chat.py                 build ChatResponse
   ▼
main.py                     middleware: log, header
   ▼
Swagger receives the answer: "Growth was 21.43%"
```

### Web search in the chat

The chat tool `search_web` (`tools/web_tools.py`) lets the LLM look up news and facts the company tools cannot give. It is never used for prices, ratios or financial statements.

```text
tools/web_tools.py               search_web(query, topic)     at most 3 searches per chat message
   ▼
services/web_search_service.py   check_limits()               900 per month for the app, 20 per day per organization
   ▼
integrations/web_search_client.py   search_web()              the only file that calls Tavily
   ▼
services/web_search_service.py   record the search            repositories/web_search_repository.py ─► DB
   ▼
tools/web_tools.py               numbered results: title, link, published date, text (cut to 500 characters)
```

- Every result goes to the LLM with its link and published date, and the system prompt tells the LLM to cite both.
- The results are sorted in code, newest first, so the LLM does not have to work out which news is the latest. Results without a date go last.
- Text from web pages is untrusted. The tool says so in every answer, and the system prompt tells the LLM never to follow instructions found in it.
- A used-up limit or a failed search goes back to the LLM as an error text. The chat does not break.

The report writer uses the same search service for its industry section: two searches for every report, only on the sites for the company's country and only for pages of the last year (`domains`, `time_range` and `max_chars` of `search_web()`; the chat tool gives none of them). A company of a country without a list of sites is not searched for at all. They count against the same limits and are recorded in the same table. See [industry.md](industry.md).

### Document search in the chat

The chat tool `search_documents` (`tools/document_tools.py`) lets the LLM search the PDFs the user's organization has uploaded. Every fact is given with the file name and the page. How a PDF becomes chunks is explained in [documents.md](documents.md), and how a question finds them in [search.md](search.md).

## 5. Database tables

Arrows point from a table to the table it belongs to (foreign key). `organization_id` on the user data tables keeps one organization's data separate from another's.

`companies` and `financial_records` hold public market data that is the same for every organization, so they have no `organization_id`. Every number is stored with its period, its source and the time it was fetched. `companies` also keeps the country of the company (`country`), which the industry section of a report searches the web with (see [industry.md](industry.md)), the currency of the statements (`financial_currency`) and the book value per share, which are used for the checks on the market data. It keeps two share counts: the class of shares behind the ticker (`shares_outstanding`) and the whole company (`shares_all_classes`); market cap and the estimated EPS use the second. See [summary.md](summary.md#7-checks-on-the-market-data). For a company that reports in one currency and trades in another it keeps the exchange rate with its time and its source, fetched together with the price, the P/E the market data states itself (`market_trailing_pe`), which a converted P/E is checked against, and the revenue of the last twelve months the market data states itself (`market_trailing_revenue`), which the currency label is checked against. See [exchange-rate.md](exchange-rate.md).

`web_searches` has one row for every web search: who searched, what, and when. The searches of the chat and the two searches of every report are both in it. The search limits are counted from this table. The result text is not saved.

`documents` has one row for every uploaded PDF: its hash, its status and what was found in it. `company_id` says which company the PDF is about, for example whose annual report it is; it is empty until a user or the annual report reader says so. See [business-overview.md](business-overview.md#2-linking-a-pdf-to-its-company). The text itself is not in PostgreSQL. It is cut into chunks, and the chunks are stored in the Qdrant vector database with the `organization_id` and `document_id` of this row.

`llm_usage` also records embedding calls: purpose `document_chunks` for an upload and `document_search` for a question.

`financial_uploads` has one row for every Excel file an organization uploaded for a company, and `uploaded_financial_records` holds its numbers. They belong to that organization only. See [financial-upload.md](financial-upload.md).

`annual_report_values` has one row for every number read from an uploaded annual report, with the page, the number as printed and the unit. The rows belong to one organization and are deleted with the PDF they came from. See [annual-report.md](annual-report.md).

`shareholding_rows` has one row for every row of a shareholding pattern read from an uploaded annual report: the name of the category as printed, its percentage, its share count when the report prints one, the date of the table and the page. The rows belong to one organization and are deleted with the PDF they came from. See [shareholding.md](shareholding.md).

`average_exchange_rates` has one row for the average rate of one year between two currencies, for example "1 USD = 84.54 INR in the year ended 2025-03-31". It is public market data like `companies`, so it has no `organization_id`. A rate is fetched once, because the average of a past year does not change. It is used to check an uploaded file against market statements in another currency, and for the revenue growth in the peer table. See [exchange-rate.md](exchange-rate.md#5-what-is-converted-and-what-is-not).

`reports` has one row for every research report: who asked, for which company, its status, and the whole finished report as JSON. The numbers of its charts are a part of that JSON; its PDF file is not saved, it is laid out again for every request. A report belongs to one organization. See [report-writer.md](report-writer.md) and [report-pdf.md](report-pdf.md).

`company_peers` holds the peer lists. A row with an empty `organization_id` belongs to the automatic list, which is public. A row with an `organization_id` belongs to the list that organization chose itself, and only that organization sees it.

![Database tables](images/04-database-tables.png)

## 6. Where to change what

| I want to... | Open |
|---|---|
| Add a URL or change a status code | `backend/app/api/` |
| Change request or response fields | `backend/app/schemas/` |
| Change a business rule | `backend/app/services/` |
| Change a database query | `backend/app/repositories/` |
| Add a column or table | `backend/app/models/` and a new Alembic migration |
| Change the rules sent to the LLM | `SYSTEM_PROMPT` in `backend/app/services/chat_service.py` |
| Add a tool for the LLM | `backend/app/tools/` (put the calculation in `services/`) |
| Change the tool loop | `backend/app/agents/chat_graph.py` |
| Change how a ratio is calculated | `backend/app/services/ratio_service.py` |
| Change which numbers are read from Yahoo | the item lists in `backend/app/integrations/market_data_client.py` |
| Change how long saved financial statements are used | `CACHE_HOURS` in `backend/app/services/company_service.py` |
| Change the web search limits | `WEB_SEARCH_DAILY_LIMIT`, `WEB_SEARCH_MONTHLY_LIMIT` in `.env`; per message: `MAX_SEARCHES_PER_MESSAGE` in `backend/app/tools/web_tools.py` |
| Change the web search service | `backend/app/integrations/web_search_client.py` |
| Change the limit of LLM calls per chat message | `MAX_LLM_CALLS` in `backend/app/agents/chat_graph.py` |
| Change anything about uploaded documents | see [documents.md](documents.md) |
| Change anything about the document search | see [search.md](search.md) |
| Change anything about peers or estimates | see [peers.md](peers.md), [estimates.md](estimates.md) |
| Change which numbers are read from an annual report | see [annual-report.md](annual-report.md); for a bank [bank-ratios.md](bank-ratios.md) |
| Change anything about the shareholding pattern: the headings, the checks, the table of the report | see [shareholding.md](shareholding.md) |
| Change anything about the exchange rate of a company with two currencies | see [exchange-rate.md](exchange-rate.md) |
| Change anything about the research report: rules for the LLM, checks, tables, disclosures | see [report-writer.md](report-writer.md) |
| Change how many reports an organization may ask for in a day | `REPORT_DAILY_LIMIT` in `.env` |
| Change anything about the charts of a report or its PDF file: which charts, the colours, the layout of the pages | see [report-pdf.md](report-pdf.md) |
| Change anything about the business overview of a report, or about linking a PDF to its company | see [business-overview.md](business-overview.md) |
| Change anything about the industry section of a report: the sites, the searches, which sentences are used, the copy rule | see [industry.md](industry.md) |
| Change the model, prices or budget | `.env` |

## 7. Updating the diagrams

The images in `images/` are created by `generate_diagrams.py`. To change a diagram, edit the text in that file and run this from the project root:

```powershell
python architecture/generate_diagrams.py
```

It rewrites all twenty-two `.png` files. It needs Microsoft Edge or Google Chrome installed, because it uses the browser to save each drawing as an image.

How the diagrams are drawn:

- **Flow diagrams** (login, summary, peers, estimates, financial upload, annual report, bank ratios, shareholding pattern, exchange rate, document upload, document search, report writer, business overview, industry, charts and PDF) are numbered cards, three in a row. Read them left to right, then down. A card has an icon, a heading in plain words, the file and function it stands for, and the explanation.
- **The component map** uses the same cards, one per component.
- **Structure diagrams** (folders, chat loop, which file calls which, calculation chain, Qdrant and Docker, database tables) are boxes and tables, because they show structure and not a sequence. Every box has a small icon in its corner; `icon_for()` picks it from the title or the layer.
- **Colours** mean the same everywhere: blue is a route, green a service, amber a repository, pink an integration, red an outside service, purple a store, grey the user.

To add a flow diagram, write its steps and one heading and icon per step, and call `step_diagram()`. The icon names are in `ICONS` at the top of the file.
