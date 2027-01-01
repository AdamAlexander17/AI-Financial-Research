# Company research: how it works

This page explains the company part of the backend: the summary, the peer comparison, the estimates and the valuation grid. It shows which file calls which, how every number is calculated, and the rules the code always follows.

This page keeps the whole company part in one place. Each part also has its own page with its own flow diagram: [summary.md](summary.md), [peers.md](peers.md), [estimates.md](estimates.md).

For the rest of the backend (login, chat, database tables) see [README.md](README.md). A user can also give the app a company's own numbers: as an Excel file ([financial-upload.md](financial-upload.md)) and from an annual report ([annual-report.md](annual-report.md)).

## Contents

1. [The four things a user can ask for](#1-the-four-things-a-user-can-ask-for)
2. [Which file calls which](#2-which-file-calls-which)
3. [How the numbers are calculated](#3-how-the-numbers-are-calculated)
4. [What one estimates request does, step by step](#4-what-one-estimates-request-does-step-by-step)
5. [How the peers are chosen](#5-how-the-peers-are-chosen)
6. [What is saved and for how long](#6-what-is-saved-and-for-how-long)
7. [Rules the code always follows](#7-rules-the-code-always-follows)
8. [Known limits](#8-known-limits)
9. [Where to change what](#9-where-to-change-what)

## 1. The four things a user can ask for

Every route needs a login.

| Route | What it returns | Service |
|---|---|---|
| `GET /companies/search?q=name` | Tickers that match a company name. Shares only. | `company_service.search_companies()` |
| `GET /companies/{ticker}/summary` | Profile, current price, market cap, P/E, trailing P/E and the yearly ratios. Flow diagram: [summary.md](summary.md). | `company_service.get_company_summary()` |
| `GET /companies/{ticker}/peers` | The company next to its peers, with the median of the peers. | `peer_service.get_peer_comparison()` |
| `PUT /companies/{ticker}/peers` | Saves the peer list the user's organization chose itself. | `peer_service.set_user_peers()` |
| `DELETE /companies/{ticker}/peers` | Removes that list. The automatic list is used again. | `peer_service.clear_user_peers()` |
| `GET /companies/{ticker}/estimates` | Two sets of bear, base and bull estimates for the next year, each with a valuation grid. | `valuation_service.get_estimate_report()` |

The chat has one tool for each of these: `search_companies`, `get_company_summary`, `get_peer_comparison` and `get_company_estimates` (`backend/app/tools/company_tools.py`). The tools call the same services as the routes, so a chat answer uses the same numbers. The organization is fixed when the tools are built for a request. The LLM cannot choose it.

Tickers are Yahoo Finance tickers: `JAMNAAUTO.NS` (NSE), `JAMNAAUTO.BO` (BSE), `AAPL` (US).

## 2. Which file calls which

![Company research: which file calls which](images/06-company-services.png)

How to read the picture:

- **Top:** `api/companies.py` only receives the request, calls one service and turns errors into status codes. It has no calculation.
- **Middle (dashed frame):** three services that fetch and save.
  - `company_service.py` is the base. It gets one company: price, profile, statements, ratios.
  - `peer_service.py` uses `company_service` once for the company and once for every peer.
  - `valuation_service.py` uses the other two and adds the estimates and the grid.
- **Bottom:** what those services call.
  - `ratio_service.py` and `estimate_service.py` only calculate. They get numbers in and give numbers out. They never touch the database or the network, so they are easy to test.
  - `company_repository.py` and `peer_repository.py` are the only files with database queries.
  - `market_data_client.py` is the only file that talks to Yahoo Finance.

Calls only go one way. `valuation_service` calls `peer_service`, and `peer_service` calls `company_service`, never the other way round. That is why the estimates live in their own file and not in `company_service.py`.

## 3. How the numbers are calculated

![Company research: how the numbers are calculated](images/07-calculation-chain.png)

The example numbers are Jamna Auto Industries, from Yahoo Finance data fetched on 21 December 2026. They are an example of the arithmetic, not current data.

| Step | Formula | Example |
|---|---|---|
| Revenue growth | (this year − last year) ÷ last year × 100 | (2,611.59 − 2,270.14) ÷ 2,270.14 × 100 = 15.04% |
| Net margin | net income ÷ revenue × 100 | 8.84% |
| EBITDA | EBIT + depreciation | |
| Free cash flow | operating cash flow + capital expenditure (capex is a negative number) | |
| P/E | price ÷ EPS of the latest year | 118.91 ÷ 5.79 = 20.54 |
| Trailing P/E | price ÷ EPS of the last four quarters | |
| Debtor days | receivables ÷ revenue × 365 | |
| Inventory days | inventory ÷ cost of goods sold × 365 | |
| Days payable | trade payables ÷ cost of goods sold × 365 (needs the annual report) | |
| Cash conversion cycle | debtor days + inventory days − days payable | |
| Working capital days | (current assets − current liabilities − cash) ÷ revenue × 365 | |
| ROCE | (profit before tax + interest) ÷ average of (equity + debt) × 100 | |
| ROCE before exceptional items | (profit before exceptional items and tax + interest) ÷ average of (equity + debt) × 100 (needs the annual report) | |
| Return on assets | net income ÷ average total assets × 100 | |
| Market cap | price × number of shares of the whole company (every class of shares, see [summary.md](summary.md#7-checks-on-the-market-data)) | |
| Peer median | the middle value of the peers, for every ratio | |
| Estimated revenue | latest revenue × (1 + growth ÷ 100) | 2,611.59 × 1.0436 = 2,725.45 cr |
| Estimated profit | estimated revenue × net margin ÷ 100 | 2,725.45 × 8.20 ÷ 100 = 223.49 cr |
| Estimated EPS | estimated profit ÷ number of shares | 5.59 |
| Grid cell | estimated EPS × P/E | 5.59 × 20.54 = 114.82 |

### The three scenarios

The answer has two sets of scenarios. They are shown next to each other and never averaged.

**Set 1, own history** (`estimates`): the revenue growth and the net margin the company itself really had.

**Set 2, peer growth** (`peer_estimates`): the yearly growth figures of all peers are put into one list, and the growth comes from that list. The margin is still the company's own. One company's history shows only what happened to that company; the peers show what the industry did. This set is empty when the peers give fewer than 6 growth figures.

Both sets cut their lists at the same three places, the quartiles:

| Scenario | Growth used | Margin used |
|---|---|---|
| bear | 25th percentile | 25th percentile |
| base | median | median |
| bull | 75th percentile | 75th percentile |

- **Why quartiles and not the lowest and highest year:** one crash year or one recovery year lies outside the two cuts, so it cannot stretch the range.
- **Growth uses the whole history. The margin uses only the newest 3 years** (`MARGIN_YEARS`). Growth jumps up and down, so it needs many years. A margin moves slowly: next year's margin is close to the margin of the last few years. This was checked on real files by estimating past years from the years before them. For a bank the base case was 60% away from the real profit with the whole history and 33% away with the newest 3 years; for the other companies it stayed about the same.
- **Peers:** the growth of a peer comes from market data, or from a file the organization uploaded for that peer. `peer_uploads_used` says how many peers used a file.

Example, Jamna Auto Industries with an uploaded 10-year file and 5 peers from market data (24 December 2026):

| Set | bear | base | bull |
|---|---|---|---|
| Own history: growth → EPS | −4.38% → 5.12 | 15.04% → 6.35 | 34.48% → 7.59 |
| Peer growth (15 figures): growth → EPS | 9.62% → 5.87 | 11.39% → 6.15 | 17.76% → 6.65 |

For a bank, lender or insurer the `note` adds that the estimates are rough: their profit depends mostly on bad loans and claims, which past growth and margin do not show.

Every scenario is returned with the growth and the margin it used and a `basis` text that says where they came from, so a reader can check the arithmetic.

### The valuation grid

The grid multiplies the estimated EPS of every scenario with every P/E we know:

- **own current P/E:** today's price ÷ the EPS of the latest reported year.
- **peer median P/E:** the median P/E of the peers.

A cell is empty when the EPS is missing, zero or negative, because a P/E means nothing for a loss.

When the statements are in another currency than the share price (Infosys: US dollars and rupees), the EPS is first converted with the exchange rate of the day: P/E = price ÷ (EPS × rate), and a grid cell is estimated EPS × rate × P/E. The result is checked against the market data's own P/E, and the rate is named wherever it was used. See [exchange-rate.md](exchange-rate.md).

The grid is arithmetic only. It is not a price target and not investment advice. That sentence is sent with every answer in the `note` field.

## 4. What one estimates request does, step by step

`GET /companies/JAMNAAUTO.NS/estimates`

```text
api/companies.py                 company_estimates()   (no login → 401)
   ▼
services/valuation_service.py    get_estimate_report()
   │
   │  1. company_service.get_company_summary()
   │        a. fresh price and profile          ─► market_data_client ─► Yahoo
   │        b. statements older than 24 hours?  ─► market_data_client ─► Yahoo
   │        c. save                             ─► company_repository ─► DB
   │        d. ratio_service: yearly ratios, market cap, P/E
   │
   │  2. estimate_service.calculate_estimates()     set 1: bear, base, bull on own history
   │
   │  3. peer_service.get_peer_comparison()         (inside a try: it may fail)
   │        a. get_peer_list()
   │              own list of this organization?  ─► use it
   │              saved automatic list < 7 days?  ─► use it
   │              else find_peers()               ─► market_data_client ─► Yahoo screener
   │        b. company_service.get_company_summary() for every peer
   │        c. median of every ratio
   │
   │        d. pool_peer_growth()                   all growth figures of the peers in one list
   │
   │  4. estimate_service.calculate_peer_estimates()   set 2: growth of the peers
   │
   │  5. calculate_grid()                           EPS × P/E, once for every set
   ▼
api/companies.py                 build EstimateReportInfo
                                 (unknown ticker → 404, Yahoo failure → 502)
```

What can fail, and what happens:

| What fails | Result |
|---|---|
| The company itself is unknown | 404 |
| Yahoo fails for the company itself | 502 |
| The peer search fails | The old saved list is used. If there is none, there are no peers. |
| One peer cannot be loaded | That peer is skipped and named in `skipped`. The others still work. |
| The whole peer step fails | The estimates still come, without the "peer median P/E" column. |
| The history is too short | `method` is "not enough history", no scenarios, an empty grid. |
| The peers give fewer than 6 growth figures | Set 2 has `method` "not enough peer history" and no scenarios. Set 1 still comes. |

One request makes about seven small Yahoo calls (the company twice, five peers once) and no LLM call. The first request for a company is slower, because the statements of every peer are fetched too.

## 5. How the peers are chosen

`market_data_client.find_peers()` asks the Yahoo screener, with three tries from the closest match to the widest:

| Try | Same... | Market cap between |
|---|---|---|
| 1 | industry | one third and three times the company |
| 2 | industry | one tenth and ten times the company |
| 3 | sector | one tenth and ten times the company |

- The first try that finds at least 3 companies wins. The 8 closest in size are saved. The comparison shows the first 5 that have data, so a company Yahoo has no data for is replaced by the next one and named in `skipped`.
- The company itself is removed, and so is another share class of the same company.
- Indian companies are compared on their own exchange (NSE or BSE). US companies are compared across NASDAQ and NYSE.
- If nothing is found, the list is empty and `method` is "none". Peers are never invented.

The answer always says how the list was chosen (`method`) and by whom (`chosen_by`: "auto" or "user").

The automatic list is only a suggestion. Yahoo's industries are broad, so a user can replace the list with `PUT /companies/{ticker}/peers`. That list belongs to the user's organization: it always wins for that organization, and no other organization sees it.

## 6. What is saved and for how long

| Data | Table | How long it is used |
|---|---|---|
| Price and profile | `companies` | 60 seconds (`PRICE_CACHE_SECONDS`), then fetched again |
| Financial statements and the last quarters | `financial_records` | 24 hours (`CACHE_HOURS`) |
| Numbers an organization uploaded | `financial_uploads`, `uploaded_financial_records` | Until the organization replaces or deletes the upload |
| Automatic peer list | `company_peers`, `organization_id` empty | 7 days (`PEER_LIST_DAYS`) |
| Peer list chosen by an organization | `company_peers`, `organization_id` set | Until the organization changes or removes it |
| Ratios, estimates, grid | not saved | Calculated again on every request |

`companies`, `financial_records` and the automatic peer lists are public market data, the same for everyone, so they have no organization. A list an organization chose itself is private to that organization.

## 7. Rules the code always follows

- **No invented numbers.** A number that is missing or cannot be calculated is `null`. It is never zero and never a guess.
- **Calculation is code.** Every ratio, estimate and grid cell is calculated in plain Python. The LLM never calculates.
- **One formula for everyone.** The ratios of the peers come from the same `ratio_service` as the ratios of the company. Yahoo's ready-made ratios are not used.
- **Every number has a label.** Period, source, fetch time and price time are sent with the answer. Peers come with how they were chosen. Estimates come with the assumptions they used.
- **Estimates are called estimates.** The estimated year and the year it is based on are both in the answer.
- **No advice.** No buy, sell or hold rating and no price target.
- **The organization comes from the login token**, never from the request.

## 8. Known limits

- Yahoo Finance is read through the unofficial `yfinance` library. It can change or fail without notice, and the data is not guaranteed.
- Yahoo gives about four years of statements, so without an uploaded file the estimates rest on three growth numbers. An uploaded file gives ten years.
- The peer-growth set could not be tested against past years, because the market data has no older years of the peers. That is why it is shown next to the own-history set and does not replace it.
- For a bank, lender or insurer the estimates are rough. In the test on real files the base case of a bank was still about a third away from the real profit.
- The trailing EPS adds up the basic EPS of four quarters. A site that uses the diluted EPS shows a slightly lower number.
- Days payable, the cash conversion cycle and ROCE before exceptional items are empty until an annual report is read for the company (see [annual-report.md](annual-report.md)). The Excel file and the market data do not give trade payables cleanly.
- Working capital days exist only for the years the market data has current assets and current liabilities for (about four), and not for a company that holds a lot of short-term investments: there the formula does not fit a public site, so no number is shown (see [summary.md](summary.md#11-known-limits)).
- The estimates only look back. They know nothing about new plants, orders, prices or management guidance.
- "bear" is the 25th percentile of the history, not the worst that can happen.
- The own current P/E is built on the latest reported EPS and multiplied with next year's estimated EPS. This assumes the market keeps the same P/E.
- EBITDA is after one-off items, so it can differ a little from a broker report that removes them.
- Peers can have different financial year ends. Every row shows its own `period_end`.

## 9. Where to change what

| I want to... | Open |
|---|---|
| Change how a ratio is calculated | `backend/app/services/ratio_service.py` |
| Change how the scenarios are built | `backend/app/services/estimate_service.py` |
| Change how the growth of the peers is collected | `pool_peer_growth()` in `backend/app/services/peer_service.py` |
| Change anything about uploaded Excel files | see [financial-upload.md](financial-upload.md) |
| Change which numbers are read from an annual report | see [annual-report.md](annual-report.md) |
| Add a P/E column to the grid | `get_estimate_report()` in `backend/app/services/valuation_service.py` |
| Change the text sent with the grid | `GRID_NOTE` in `backend/app/services/valuation_service.py` |
| Change how peers are searched (tries, size range, count) | `find_peers()`, `PEER_COUNT`, `MIN_PEERS` in `backend/app/integrations/market_data_client.py` |
| Support another stock exchange for peers | `PEER_MARKETS` in `backend/app/integrations/market_data_client.py` |
| Change how long a peer list is used | `PEER_LIST_DAYS` in `backend/app/services/peer_service.py` |
| Change how long statements are used | `CACHE_HOURS` in `backend/app/services/company_service.py` |
| Change the fields of an answer | `backend/app/schemas/company.py` |
| Change a status code | `backend/app/api/companies.py` |
