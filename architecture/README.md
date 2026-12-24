# Architecture

This folder explains how the backend is organised and how a request moves through it.

**Company research** (summary, peers, estimates, valuation grid) has its own page: [company-research.md](company-research.md).

**Uploaded financials** (a company's own numbers from an Excel file, and how they are merged with market data) has its own page: [financial-upload.md](financial-upload.md).

**Documents and search** (upload, chunks, hybrid search, answers with a page) has its own page: [rag-pipeline.md](rag-pipeline.md).

**How to read the code:** pick a feature, open its route in `backend/app/api/`, and follow the calls downward. That is the same order the code runs in.

## Contents

1. [Folders and who calls whom](#1-folders-and-who-calls-whom)
2. [Login flow](#2-login-flow)
3. [Chat flow with a tool call](#3-chat-flow-with-a-tool-call)
4. [Database tables](#4-database-tables)
5. [Company summary flow](#5-company-summary-flow)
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

## 2. Login flow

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

## 3. Chat flow with a tool call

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

### Document search in the chat

The chat tool `search_documents` (`tools/document_tools.py`) lets the LLM search the PDFs the user's organization has uploaded. Every fact is given with the file name and the page. The whole path, from upload to answer, is explained in [rag-pipeline.md](rag-pipeline.md).

## 4. Database tables

Arrows point from a table to the table it belongs to (foreign key). `organization_id` on the user data tables keeps one organization's data separate from another's.

`companies` and `financial_records` hold public market data that is the same for every organization, so they have no `organization_id`. Every number is stored with its period, its source and the time it was fetched.

`web_searches` has one row for every web search: who searched, what, and when. The search limits are counted from this table. The result text is not saved.

`documents` has one row for every uploaded PDF: its hash, its status and what was found in it. The text itself is not in PostgreSQL. It is cut into chunks, and the chunks are stored in the Qdrant vector database with the `organization_id` and `document_id` of this row.

`llm_usage` also records embedding calls: purpose `document_chunks` for an upload and `document_search` for a question.

`financial_uploads` has one row for every Excel file an organization uploaded for a company, and `uploaded_financial_records` holds its numbers. They belong to that organization only. See [financial-upload.md](financial-upload.md).

`company_peers` holds the peer lists. A row with an empty `organization_id` belongs to the automatic list, which is public. A row with an `organization_id` belongs to the list that organization chose itself, and only that organization sees it.

![Database tables](images/04-database-tables.png)

## 5. Company summary flow

What happens on `GET /companies/{ticker}/summary`.

The price and the profile are fetched from Yahoo Finance on every request, so the price is never an old saved one. The financial statements change rarely, so the saved ones are used for 24 hours. When the user's organization has uploaded an Excel file for the company, its numbers are used first and market data only fills the gaps. All ratios are calculated in code (`ratio_service.py`), never by the LLM. A ratio with a missing number is returned as `null`, never as zero.

The chat tool `get_company_summary` calls the same service, so a chat answer uses the same numbers as this route.

The chat tools `get_peer_comparison` and `get_company_estimates` do the same for peers and estimates.

Peers, estimates and the valuation grid build on this flow. They have their own page with two more diagrams: [Company research: how it works](company-research.md).

`GET /companies/search?q=name` (and the chat tool `search_companies`) finds the ticker of a company by its name. Only shares are returned; futures, funds and indexes are filtered out.

![Company summary flow](images/05-company-flow.png)

The same flow as text:

```text
Swagger:  GET /companies/JAMNAAUTO.NS/summary  + token
   ▼
main.py                          middleware starts
   ▼
api/deps.py                      get_current_user()  (invalid token → 401)
   ▼
api/companies.py                 company_summary() route
   ▼
services/company_service.py      get_company_summary()
   │
   │  1. get_company()
   │        a. fresh price and profile ─► integrations/market_data_client.py ─► Yahoo Finance
   │        b. are the saved statements less than 24 hours old?
   │              ├─ YES ─► keep the saved rows
   │              └─ NO ──► market_data_client.py ─► Yahoo Finance
   │        c. save                    ─► repositories/company_repository.py ─► DB (one commit)
   │
   │  2. load the financial records      ─► company_repository ─► DB
   │  3. services/ratio_service.py       yearly ratios, market cap, P/E
   ▼
api/companies.py                 build CompanySummary
   │                             (unknown ticker → 404, Yahoo failure → 502)
   ▼
main.py                          middleware: log, header
   ▼
Swagger receives the profile, the valuation and the yearly ratios
```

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
| Change anything about uploaded documents or their search | see [rag-pipeline.md](rag-pipeline.md) |
| Change the model, prices or budget | `.env` |

## 7. Updating the diagrams

The images in `images/` are created by `generate_diagrams.py`. To change a diagram, edit the text in that file and run this from the project root:

```powershell
python architecture/generate_diagrams.py
```

It rewrites the eleven `.png` files. It needs Microsoft Edge or Google Chrome installed, because it uses the browser to save each drawing as an image.
