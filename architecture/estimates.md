# Estimates: how it works

This page explains one component: the estimates. Give it a ticker and it returns bear, base and bull estimates for the next year, and a grid of estimated EPS multiplied by P/E.

The estimates are arithmetic on past numbers. They are not a price target and not investment advice.

Other components: [summary](summary.md), [peers](peers.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The route](#2-the-route)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The two sets and the three scenarios](#4-the-two-sets-and-the-three-scenarios)
5. [The arithmetic, with an example](#5-the-arithmetic-with-an-example)
6. [The valuation grid](#6-the-valuation-grid)
7. [What can fail](#7-what-can-fail)
8. [Connected to](#8-connected-to)
9. [Rules the code always follows](#9-rules-the-code-always-follows)
10. [Known limits](#10-known-limits)
11. [Where to change what](#11-where-to-change-what)

## 1. What it does

| Part of the answer | What is in it |
|---|---|
| `estimates` | Set 1: bear, base and bull on the company's own history. |
| `peer_estimates` | Set 2: the same, with the growth of the peers. |
| `grid`, `peer_grid` | Estimated EPS of every scenario × every P/E we know, once for every set. |
| `peer_uploads_used` | How many peers used an uploaded file for their growth. |
| `currency`, `price_currency` | The currency of revenue, net income and EPS, and the currency of the share price and the grid. They differ for a company that reports in one currency and trades in another. |
| `exchange_rate` | Only then: the rate the EPS was converted with for the grid, with its time and its source. |
| `note` | "Arithmetic only, not a price target." For a lender it adds that the estimates are rough. |

Every scenario comes with the growth and the margin it used and a `basis` text, so a reader can check the arithmetic. No LLM is called.

## 2. The route

| Route | What it does | Service |
|---|---|---|
| `GET /companies/{ticker}/estimates` | Both sets and both grids. Login needed. `404` unknown ticker, `502` Yahoo Finance failed. | `valuation_service.get_estimate_report()` |

The chat tool `get_company_estimates` (`backend/app/tools/company_tools.py`) calls the same service.

## 3. The flow, step by step

![Estimates flow](images/13-estimates-flow.png)

The same flow as text:

```text
api/companies.py                 company_estimates()               (no login → 401)
   ▼
services/valuation_service.py    get_estimate_report()
   │
   │  1. company_service.get_company_summary()      history, price, share count, P/E
   │
   │  2. estimate_service.calculate_estimates()     set 1: bear, base, bull on own history
   │
   │  3. peer_service.get_peer_comparison()         (inside a try: it may fail)
   │     peer_service.pool_peer_growth()            all growth figures of the peers in one list
   │
   │  4. estimate_service.calculate_peer_estimates()   set 2: growth of the peers
   │
   │  5. calculate_grid()                           EPS × P/E, once for every set
   ▼
api/companies.py                 build EstimateReportInfo
                                 (unknown ticker → 404, Yahoo failure → 502)
```

One request makes about seven small Yahoo calls (the company twice, five peers once) and no LLM call. The first request for a company is slower, because the statements of every peer are fetched too. Measured on 2026-12-28 through the running server: 6.4 s (Sun Pharma) and 10.7 s (Microsoft) for a first request, 0.1 s for the next one; after the peers route was called for a company, its first estimates request took 0.1 to 1.0 s.

## 4. The two sets and the three scenarios

The answer has two sets. They are shown next to each other and never averaged.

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
- **Peers:** the growth of a peer comes from market data, or from a file the organization uploaded for that peer.

## 5. The arithmetic, with an example

![How the numbers are calculated](images/07-calculation-chain.png)

The example numbers are Jamna Auto Industries, from Yahoo Finance data fetched on 21 December 2026. They are an example of the arithmetic, not current data.

| Step | Formula | Example |
|---|---|---|
| Estimated revenue | latest revenue × (1 + growth ÷ 100) | 2,611.59 × 1.0436 = 2,725.45 cr |
| Estimated profit | estimated revenue × net margin ÷ 100 | 2,725.45 × 8.20 ÷ 100 = 223.49 cr |
| Estimated EPS | estimated profit ÷ number of shares | 5.59 |
| Grid cell | estimated EPS × P/E | 5.59 × 20.54 = 114.82 |

The number of shares is the count of the whole company, every class of shares (see [summary.md](summary.md#7-checks-on-the-market-data)). For a company with one class it is the plain share count. For Alphabet the class behind the ticker `GOOGL` is 5.9 billion shares and the whole company 12.3 billion: divided by the first, the estimated EPS came out at about double the reported one.

The same company with an uploaded 10-year file and 5 peers from market data (24 December 2026):

| Set | bear | base | bull |
|---|---|---|---|
| Own history: growth → EPS | −4.38% → 5.12 | 15.04% → 6.35 | 34.48% → 7.59 |
| Peer growth (15 figures): growth → EPS | 9.62% → 5.87 | 11.39% → 6.15 | 17.76% → 6.65 |

## 6. The valuation grid

The grid multiplies the estimated EPS of every scenario with every P/E we know:

- **own current P/E:** today's price ÷ the EPS of the latest reported year.
- **peer median P/E:** the median P/E of the peers.

A cell is empty when the EPS is missing, zero or negative, because a P/E means nothing for a loss.

**Two currencies.** When the statements are in another currency than the share price, a cell is estimated EPS × exchange rate × P/E, so the grid is in the currency of the share price. The EPS in the row stays in the currency of the statements. The rate comes from the summary and is named in the note. When the EPS could not be converted, there is no grid. See [exchange-rate.md](exchange-rate.md).

The grid is arithmetic only. It is not a price target and not investment advice. That sentence is sent with every answer in the `note` field.

## 7. What can fail

| What fails | Result |
|---|---|
| The company itself is unknown | 404 |
| Yahoo fails for the company itself | 502 |
| The whole peer step fails | The estimates still come, without the "peer median P/E" column and without set 2. |
| The history is too short | `method` is "not enough history", no scenarios, an empty grid. |
| The peers give fewer than 6 growth figures | Set 2 has `method` "not enough peer history" and no scenarios. Set 1 still comes. |
| The statements and the share price are in different currencies, and there is no uploaded file | The scenarios come in the currency of the statements. For the grid the estimated EPS is converted with the exchange rate of the day, so the grid is in the currency of the share price (`price_currency`). The answer carries the rate (`exchange_rate`) and the note names it. See [exchange-rate.md](exchange-rate.md). |
| Two currencies, and the EPS could not be converted (no rate, a loss, or a converted P/E that does not fit the market data's own) | The scenarios still come, in the currency of the statements. There is no P/E to multiply with, so the grid has no P/E column, and the note gives the reason. |

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | [Summary](summary.md) | The yearly revenue and net profit, the price, the share count and the P/E. With the organization of the login, so an uploaded file gives ten years. |
| uses | [Peers](peers.md) | The median P/E for the grid and the growth figures of the peers for set 2. |
| uses, through the summary | [Exchange rate](exchange-rate.md) | The rate for the grid of a company with two currencies, or the reason there is no grid. |
| uses, through the summary | [Financial upload](financial-upload.md) | A longer history for the company, and for a peer when the organization uploaded its file. |
| used by | Chat | The tool `get_company_estimates`. |
| used by | [Report writer](report-writer.md) | Both sets of scenarios and both grids, as source lines and as tables. |

Calls only go one way: `valuation_service` calls `peer_service`, and `peer_service` calls `company_service`, never the other way round. That is why the estimates live in their own file and not in `company_service.py`.

![Which file calls which](images/06-company-services.png)

- `estimate_service.py` and `ratio_service.py` only calculate. They get numbers in and give numbers out. They never touch the database or the network, so they are easy to test.
- Nothing of the estimates is saved. They are calculated again on every request.

## 9. Rules the code always follows

- **Estimates are called estimates.** The estimated year and the year it is based on are both in the answer.
- **Calculation is code.** The LLM never calculates and never chooses an assumption.
- **Every assumption is shown.** Each scenario carries its growth, its margin and where they came from.
- **No advice.** No buy, sell or hold rating and no price target.
- **No invented numbers.** Too little history means no scenarios, not a guess.

## 10. Known limits

- The estimates only look back. They know nothing about new plants, orders, prices or management guidance.
- Without an uploaded file the estimates rest on about three growth numbers.
- The margin rule (newest 3 years) was chosen from a test on only 15 past years of real files. That is weak evidence.
- The peer-growth set could not be tested against past years, because the market data has no older years of the peers. That is why it is shown next to the own-history set and does not replace it.
- For a bank, lender or insurer the estimates are rough: their profit depends mostly on bad loans and claims, which past growth and margin do not show. In the test on real files the base case of a bank was still about a third away from the real profit.
- "bear" is the 25th percentile of the history, not the worst that can happen.
- The own current P/E is built on the latest reported EPS and multiplied with next year's estimated EPS. This assumes the market keeps the same P/E.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Change how the scenarios are built | `backend/app/services/estimate_service.py` |
| Change how many years the margin uses | `MARGIN_YEARS` in `estimate_service.py` |
| Change how many peer growth figures are needed | `MIN_PEER_GROWTH_FIGURES` in `estimate_service.py` |
| Change how the growth of the peers is collected | `pool_peer_growth()` in `backend/app/services/peer_service.py` |
| Add a P/E column to the grid | `get_estimate_report()` in `backend/app/services/valuation_service.py` |
| Change the text sent with the grid | `GRID_NOTE`, `LENDER_ESTIMATE_NOTE`, `converted_grid_note()`, `no_grid_note()` in `valuation_service.py` |
| Change the fields of the answer | `backend/app/schemas/company.py` |
