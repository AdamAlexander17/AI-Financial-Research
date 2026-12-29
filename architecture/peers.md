# Peers: how it works

This page explains one component: the peer comparison. Give it a ticker and it returns the company next to similar companies, in one table, with the median of the peers.

Other components: [summary](summary.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [How the peers are chosen](#4-how-the-peers-are-chosen)
5. [Why the table uses market data only](#5-why-the-table-uses-market-data-only)
6. [What can fail](#6-what-can-fail)
7. [Connected to](#7-connected-to)
8. [What is saved and for how long](#8-what-is-saved-and-for-how-long)
9. [Rules the code always follows](#9-rules-the-code-always-follows)
10. [Known limits](#10-known-limits)
11. [Where to change what](#11-where-to-change-what)

## 1. What it does

| Part of the answer | What is in it |
|---|---|
| `company` and `peers` | One row per company: market cap, P/E, revenue growth, EBITDA margin, net margin, ROE, debt to equity, each with its own year end and currency, and the `warnings` about its market data (see [summary.md](summary.md#7-checks-on-the-market-data)). |
| `median` | The median of the peers for every ratio. The company itself is not part of it. |
| `method`, `chosen_by` | How the list was chosen and by whom: "auto" or "user". |
| `skipped` | Peers that could not be loaded. |
| `basis` | A sentence that says every row uses market data. |

No LLM is called.

## 2. The routes

All need a login.

| Route | What it does | Service |
|---|---|---|
| `GET /companies/{ticker}/peers` | The comparison table. | `peer_service.get_peer_comparison()` |
| `PUT /companies/{ticker}/peers` | Saves the peer list the user's organization chose itself. | `peer_service.set_user_peers()` |
| `DELETE /companies/{ticker}/peers` | Removes that list. The automatic list is used again. | `peer_service.clear_user_peers()` |

The chat tool `get_peer_comparison` (`backend/app/tools/company_tools.py`) calls the same service.

## 3. The flow, step by step

![Peers flow](images/12-peers-flow.png)

The same flow as text:

```text
api/companies.py                 company_peers()                   (no login → 401)
   ▼
services/peer_service.py         get_peer_comparison()
   │
   │  1. get_peer_list()
   │        own list of this organization?   ─► use it
   │        saved automatic list < 7 days?   ─► use it
   │        else find_peers()                ─► market_data_client ─► Yahoo screener
   │                                         ─► peer_repository.replace_peers() ─► DB
   │
   │  2. company_service.get_company_summary()   once for the company, once for every peer
   │        (market data only, the same formulas for every row)
   │
   │  3. the first 5 peers that have data become the rows; the others are named in "skipped"
   │     years_for_comparison()          statements in another currency than the share price:
   │                                     the growth is turned into the price currency
   │  4. the median of every ratio
   ▼
api/companies.py                 build PeerComparisonInfo
                                 (unknown ticker → 404, Yahoo failure → 502)
```

## 4. How the peers are chosen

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
- A try that fails does not stop the search: the next try runs. Only when all three fail is the search reported as failed.
- The screener spells an industry differently from the company page: "Banks—Regional" with a long dash, where the company page says "Banks - Regional". `screener_industry()` changes the name before the search. Without it no bank, insurer or drug maker got any peers.

The automatic list is only a suggestion. Yahoo's industries are broad, so a user can replace the list with `PUT /companies/{ticker}/peers`. That list belongs to the user's organization: it always wins for that organization, and no other organization sees it.

## 5. Why the table uses market data only

The table always uses market data for every row, also for a company the organization uploaded a file for.

A file and the market data do not count debt the same way. Real example: a file counted supplier's acceptances as borrowings (149.74 crore), the market data did not (11.91 crore). With the file in one row and market data in the others, debt to equity and ROCE in one table would not be calculated alike. So the table stays on one source and says so in `basis`.

Uploaded files are used in the [summary](summary.md) and in the [estimates](estimates.md).

## 6. What can fail

| What fails | Result |
|---|---|
| The company itself is unknown | 404 |
| Yahoo fails for the company itself | 502 |
| The peer search fails | The old saved list is used. If there is none, there are no peers. |
| One peer cannot be loaded | That peer is skipped and named in `skipped`. The others still work. |

## 7. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Summary](summary.md) | One summary for the company and one for every peer. Called without an organization, so it is market data only. |
| uses | Yahoo Finance | The screener that finds similar companies (`market_data_client.find_peers()`). |
| uses | [Exchange rate](exchange-rate.md) | The converted P/E of a company in two currencies, and the average rates of two years for its growth. |
| used by | [Estimates](estimates.md) | The median P/E of the peers for the grid, and the growth figures of the peers for the second set of estimates. |
| used by | Chat | The tool `get_peer_comparison`. |
| used by | [Report writer](report-writer.md) | The peer table, the median, the comparison lines and the warnings of every peer. |

One special case: `pool_peer_growth()` in `peer_service.py` collects the yearly growth of all peers for the estimates. There a peer's uploaded file is used when the organization has one, because growth is counted the same way in every source.

**Growth is not free of its currency.** A company whose statements are in another currency than its share price (Infosys: USD and INR) grows at another rate in each: 4.57% in USD and 9.61% in INR in the year to March 2026. Next to peers that report in INR, the USD figure made a real report say that Infosys grew slower than its peers. So the growth of such a company is turned into the currency of its share price with the average exchange rates of the two years, for the table and for the pooled growth (`years_for_comparison()`). The row carries a note, and the report names the rates in the footnote. When a rate is missing, the growth of that company is left out. Details and the real numbers: [exchange-rate.md](exchange-rate.md#5-what-is-converted-and-what-is-not).

## 8. What is saved and for how long

| Data | Table | How long it is used |
|---|---|---|
| Automatic peer list | `company_peers`, `organization_id` empty | 7 days (`PEER_LIST_DAYS`) |
| Peer list chosen by an organization | `company_peers`, `organization_id` set | Until the organization changes or removes it |
| The table and the median | not saved | Calculated again on every request |
| Average exchange rates fetched for a growth | `average_exchange_rates` | For good: the average of a past year does not change |

The automatic list is public market data, the same for everyone. A list an organization chose itself is private to that organization.

## 9. Rules the code always follows

- **Peers are never invented.** Nothing found means an empty list.
- **One formula for everyone.** The ratios of the peers come from the same `ratio_service` as the ratios of the company. Yahoo's ready-made ratios are not used.
- **One source per table.** Market data for every row.
- **The answer says how the list was made:** `method` and `chosen_by`.
- **The organization comes from the login token**, never from the request.

## 10. Known limits

- Yahoo's industries are broad, so the automatic list can hold companies a person would not call peers. That is why a user can set the list.
- Peers can have different financial year ends. Every row shows its own `period_end`.
- The first request for a company is slower, because the statements of every peer are fetched too.
- A peer whose statements and share price are in different currencies gets its P/E on an EPS converted at today's exchange rate, and counts in the median P/E. Its note names the rate. When the EPS could not be converted (no rate, or a result that does not fit the market data's own P/E), the peer has no P/E and is not part of the median. See [exchange-rate.md](exchange-rate.md).
- Market caps are not converted into one currency. Every row carries the currency of its market cap, and when the rows differ the report writes it behind every market cap. Margins, ROE and debt to equity compare without a rate.
- The converted growth of a company in two currencies is close to the growth in its own accounts, not equal (Infosys: 9.27% against 9.61%). It is in the currency of that company's own share price: a table whose rows are priced in different currencies still mixes growth in different currencies.
- Columns a financial site builds from its own data (number of plants, R&D spend) are not available.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Change how peers are searched (tries, size range, how many are saved) | `find_peers()`, `PEER_CANDIDATES`, `MIN_PEERS` in `backend/app/integrations/market_data_client.py` |
| Change how many peers the table shows | `MAX_AUTO_PEERS` in `backend/app/services/peer_service.py` |
| Support another stock exchange for peers | `PEER_MARKETS` in the same file |
| Change how long a peer list is used | `PEER_LIST_DAYS` in `backend/app/services/peer_service.py` |
| Change the text about the basis | `COMPARISON_BASIS` in `peer_service.py` |
| Change how the growth of the peers is collected | `pool_peer_growth()` in `peer_service.py` |
| Change the columns of the table | `PeerRow` in `peer_service.py` and `backend/app/schemas/company.py` |
