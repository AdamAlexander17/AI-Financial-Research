# AI Financial Research

AI-powered financial research and business intelligence platform.

## Setup

1. Create a virtual environment and install packages:

   ```powershell
   cd backend
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Create two PostgreSQL databases:

   ```powershell
   psql -U postgres -c "CREATE DATABASE ai_financial_research;"
   psql -U postgres -c "CREATE DATABASE ai_financial_research_test;"
   ```

3. Copy `.env.example` to `.env` and fill in the values.

   | Name | Meaning |
   |---|---|
   | `OPENAI_API_KEY` | Your OpenAI API key |
   | `DATABASE_URL` | PostgreSQL URL, for example `postgresql+psycopg://user:password@localhost:5432/ai_financial_research` |
   | `JWT_SECRET_KEY` | A long random string used to sign login tokens |
   | `OPENAI_MODEL` | The OpenAI model name to use |
   | `LLM_INPUT_PRICE_PER_MILLION` | Price in USD for 1 million input tokens of that model |
   | `LLM_OUTPUT_PRICE_PER_MILLION` | Price in USD for 1 million output tokens of that model |
   | `LLM_BUDGET_USD` | Total spend limit in USD. When it is reached, LLM calls are blocked. |
   | `TAVILY_API_KEY` | Optional. Key for Tavily web search (free plan: 1,000 searches a month). Without it the chat works, but cannot search the web, and a research report has no industry section. |
   | `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | Optional, for development only. With tracing on, every step of a report run is sent to LangSmith, including the prompts and the answers. Off by default. |

4. Create the tables:

   ```powershell
   alembic upgrade head
   ```

5. Start the vector database (Qdrant) for document search. It needs Docker Desktop. Run this from the project root:

   ```powershell
   docker compose up -d
   ```

   Without it everything else works, but an uploaded document ends as `failed`.

## Run

```powershell
cd backend
uvicorn app.main:app --reload
```

API docs: http://127.0.0.1:8000/docs

## Test

```powershell
cd backend
python -m pytest -v
```

Tests use the `ai_financial_research_test` database, a fake LLM, fake embeddings, fake market data and Qdrant in memory, so they never call OpenAI or Yahoo Finance, need no Docker and cost nothing.

## Company data

`GET /companies/search?q=name` finds the ticker of a company by its name.

`GET /companies/{ticker}/summary` returns the profile, share price, valuation and yearly ratios of one listed company. The price is at most one minute old. For a company that reports in one currency and trades in another (Infosys: US dollars and rupees) the EPS is converted with the exchange rate of the day for the P/E, and the answer names the rate, its source and its time. Use Yahoo Finance tickers: Indian companies end with `.NS` (NSE) or `.BO` (BSE), for example `JAMNAAUTO.NS`. US companies have no ending, for example `AAPL`.

`GET /companies/{ticker}/peers` compares the company with similar companies and returns the median of the peers. `PUT` on the same URL saves your organization's own peer list, `DELETE` goes back to the automatic one.

`GET /companies/{ticker}/estimates` returns bear, base and bull estimates for the next year, calculated from the company's own history, and a grid of estimated EPS multiplied by P/E. These are estimates and arithmetic, not price targets.

`POST /companies/{ticker}/financials` takes a Screener Excel export of the company. Its numbers (ten years) are saved for your organization and used before market data.

`POST /companies/{ticker}/annual-report-values` reads numbers from an annual report you uploaded as a document, for example trade payables and exceptional items. Every number is checked in code against the page and saved with its page number. With them the summary also shows days payable, the cash conversion cycle and ROCE before exceptional items. For a bank the same route reads other numbers: the gross and net NPA ratio, the provision coverage ratio, the net interest margin and the capital adequacy ratio, from the notes to its accounts, and the cost to income ratio when the bank prints it as a row of its table of key ratios. They are shown as the bank prints them, with the page, and are never calculated by this app.

`POST /companies/{ticker}/shareholding` reads the shareholding pattern (who holds the shares) from the table of an annual report you uploaded as a document. Program code reads the table alone, so this costs nothing: no LLM is called. A table is saved only when it proves itself: its rows add up to its total row of 100 and, when it prints share counts, to the number of shares known for the company. The categories are shown as the report names them, with the page. The summary and the research report then show the table. A report without such a table gives none, not a guess.

The chat can use the same data through its tools. Every part has its own page with a flow diagram: [summary](architecture/summary.md), [peers](architecture/peers.md), [estimates](architecture/estimates.md), [financial upload](architecture/financial-upload.md), [annual report values](architecture/annual-report.md), [bank ratios](architecture/bank-ratios.md), [shareholding pattern](architecture/shareholding.md), [exchange rate](architecture/exchange-rate.md). The whole company part in one place: [architecture/company-research.md](architecture/company-research.md). How the parts are connected is shown in [architecture/README.md](architecture/README.md).

Market data comes from Yahoo Finance through the unofficial `yfinance` package. It can be delayed or incomplete, so every number is stored and shown with its period, source and fetch time. This project does not give investment advice.

## Research report

`POST /companies/{ticker}/reports` asks for a research report of one company. The answer comes at once with status `pending`; the report is built in the background and takes about a minute. Ask `GET /reports/{id}` until the status is `done`. `GET /reports/{id}/pdf` gives a finished report as a PDF file. `GET /reports` lists the reports of your organization, and `DELETE /reports/{id}` deletes one (the person who asked for it, or an admin). An organization can ask for 20 reports a day (`REPORT_DAILY_LIMIT`).

A report has four sections with numbers (summary, financial performance, peer comparison, estimates and valuation), each with text and tables, then footnotes, notes and disclosures. It uses your organization's uploaded Excel file and annual report values when there are any, and says so.

Two more sections are text only. The business overview says what the company does; it is written from the annual report you uploaded and linked to the company, and every word must stand in the page it cites. The industry section says what web pages report about the industry of the company; it needs `TAVILY_API_KEY`, uses only pages of a fixed list of sites that are at most one year old, and every sentence is a copy of a sentence of a page, with a footnote that names the page, its link and its date. It is written for companies of India so far: a site of a country writes about that country, and the app has a tested list of sites for India only. The app does not check whether a web page is right, and the report says so. When one of the two cannot be written, the report is still built and says why the section is missing.

The LLM writes the sentences only. Every number is given to it as a numbered source line, every table is built by code, and code checks every sentence: each number must stand in the line it cites, a comparison must be backed by a comparison our own code made, and the item, the company and the year must fit. A paragraph that does not pass after two rewrites is removed and counted. The report gives no buy, sell or hold opinion and no price target. One report costs about half a US cent with the model used in development.

The section on financial performance also holds the data of up to four charts: revenue, net income, margins and returns. They are the numbers of its yearly table once more, and nothing new. The PDF shows them as pictures, and a year without a number is left empty, never drawn as zero. Program code makes the charts and the PDF from the saved report, so they cost nothing: no LLM is called and nothing is fetched.

How it works: [architecture/report-writer.md](architecture/report-writer.md), [architecture/business-overview.md](architecture/business-overview.md), [architecture/industry.md](architecture/industry.md), [architecture/report-pdf.md](architecture/report-pdf.md).

## Web search

The chat can search the web for news through Tavily. Every fact from the web is given with its link and published date. Searches are limited: 3 per chat message, 20 per organization per day and 900 per month for the whole app (`WEB_SEARCH_DAILY_LIMIT`, `WEB_SEARCH_MONTHLY_LIMIT`). Web text is treated as untrusted.

A research report makes two web searches for its industry section. They count against the same daily and monthly limits.

## Documents

`POST /documents` takes a PDF, for example an annual report (at most 30 MB and 700 pages). The answer comes at once with status `processing`; the file is read in the background. Ask `GET /documents/{id}` until the status is `ready`. A large report takes a few minutes.

After that the chat can answer questions about the file. Every fact is given with the file name and the page, for example "report.pdf, PDF page 201 (printed page 212)". The search is a hybrid of meaning and keywords and uses no LLM. Documents of one organization are never visible to another. Text from uploaded files is treated as untrusted.

`DELETE /documents/{id}` removes a document with its search chunks and its file. Only the person who uploaded it or an admin can do this.

How this works, what it costs and how it was measured is explained in [architecture/rag-pipeline.md](architecture/rag-pipeline.md). Each part also has its own page: [architecture/documents.md](architecture/documents.md) and [architecture/search.md](architecture/search.md).

## Project Structure

- `backend/app/api` - routes
- `backend/app/services` - business logic
- `backend/app/repositories` - database queries
- `backend/app/models` - database tables
- `backend/app/schemas` - request and response shapes
- `backend/app/integrations` - calls to outside services (OpenAI, Yahoo Finance, Tavily, Qdrant)
- `backend/app/tools` - functions the LLM is allowed to call
- `backend/app/agents` - LangGraph workflows
- `backend/app/core` - config, database, security, logging
- `backend/alembic` - database migrations
- `backend/evals` - evaluation of the document search and of the report writer

For diagrams and request flows, see [architecture/README.md](architecture/README.md).