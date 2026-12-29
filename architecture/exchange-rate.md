# Exchange rate: how it works

This page explains one part of the summary: what happens when a company reports in one currency and its share trades in another. Infosys reports in US dollars and its share on the NSE is priced in rupees. Such a company gets a P/E and a valuation grid, because the EPS is converted with the exchange rate of the day, and the answer says which rate was used. Two more things need a rate, the average rate of a whole year: the check of an uploaded Excel file against market statements in another currency, and the revenue growth in the peer table (section 5).

It is not a component with its own route. It runs inside the [summary](summary.md), and the [peers](peers.md), the [estimates](estimates.md), the chat and the [report writer](report-writer.md) get its result through the summary.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [bank ratios](bank-ratios.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [Where the result is shown](#2-where-the-result-is-shown)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The rate](#4-the-rate)
5. [What is converted and what is not](#5-what-is-converted-and-what-is-not)
6. [The check of the conversion](#6-the-check-of-the-conversion)
7. [Checked on real companies](#7-checked-on-real-companies)
8. [Connected to](#8-connected-to)
9. [What is saved and for how long](#9-what-is-saved-and-for-how-long)
10. [Rules the code always follows](#10-rules-the-code-always-follows)
11. [Known limits](#11-known-limits)
12. [Where to change what](#12-where-to-change-what)

## 1. What it does

A P/E is the share price divided by the EPS. When the two are in different currencies, the result is nonsense: for Infosys, 1,093 rupees divided by 0.81 dollars gave a P/E above 1,300. Until this part was built, such a company had no P/E and no valuation grid at all.

Now:

| Step | What happens |
|---|---|
| 1 | The exchange rate "statement currency → price currency" is fetched together with the share price. |
| 2 | The EPS is multiplied by the rate before it is divided into the price: P/E = price ÷ (EPS × rate). |
| 3 | The result is checked against the P/E the market data states itself. |
| 4 | When it passes, the P/E, the trailing P/E and the valuation grid are shown, with the rate, its source and its time. |
| 5 | When there is no rate or the check fails, there is no P/E and no grid, and a note gives the reason. |
| 6 | When the market data's currency label is proven wrong, it is set aside: the statements are read in the currency of the share price and nothing is converted. |
| 7 | An uploaded Excel file is checked against the market data's sales, converted at the average rate of each year. The revenue growth in the peer table is turned into the currency of the share price with the same rates. |

No LLM is called. Everything is fetched and calculated in code.

## 2. Where the result is shown

There is no route of its own. The result is part of these answers:

| Where | What is added |
|---|---|
| `GET /companies/{ticker}/summary` | `exchange_rate` (`from_currency`, `to_currency`, `rate`, `rate_time`, `source`), or `null`. `valuation.pe` and `valuation.trailing_pe` are on the converted EPS. A note in `financials.notes` names the rate. `valuation.market_cap_currency` is the currency of the market cap (pounds for a share priced in pence). |
| `GET /companies/{ticker}/estimates` | `price_currency` (the currency of the grid), `exchange_rate`, and a sentence about the rate in `note`. |
| `GET /companies/{ticker}/peers` | A peer in two currencies has a P/E again and counts in the median. Its revenue growth is in the currency of its share price, or empty when a rate is missing. Both notes stand in `warnings`. Every row has the currency of its market cap in `currency`. |
| `POST /companies/{ticker}/financials` | The warnings of the upload compare the file with the market data's sales converted at the average rate of each year. |
| Chat tools | One line with the rate in the summary text and one in the estimates text. The LLM is told to name the rate and its time. |
| Research report | A row "Exchange rate used for the P/E and the grid" in the key data table. The P/E line and every grid line carry the rate, and the footnote names its source and time, also for the P/E in the peer table. The grid table says which column is in which currency. Every money amount and every price names its currency (section 5). |

## 3. The flow, step by step

![Exchange rate flow](images/18-exchange-rate.png)

The same flow as text:

```text
services/company_service.py      get_company()
   │
   │  1. the profile and the price            ─► market_data_client ─► Yahoo Finance
   │  2. save_exchange_rate()
   │        currencies_differ()?  no  ─► the three rate fields stay empty
   │        yes ─► market_data_client.get_exchange_rate()  ─► Yahoo Finance (USDINR=X)
   │               no usable rate ─► the three rate fields stay empty
   │  3. save                                 ─► company_repository ─► DB (one commit)
   ▼
services/company_service.py      get_company_summary()
   │
   │  4. reads_as_price_currency()             the label proven wrong? then one currency,
   │                                           wrong_label_note(), and nothing below runs
   │     rate_of()                             the saved rate, or None
   │        an uploaded Excel file ─► no rate: the file is in the price currency
   │  5. ratio_service.calculate_valuation(..., eps_rate)
   │        P/E = price / (EPS x rate), the same for the trailing P/E
   │  6. conversion_problem()                  our P/E against the market data's own P/E
   │        passed      ─► converted_note()    the rate, its source, its time
   │        not passed  ─► no P/E, currency_warning() with the reason
   │     in_main_currency()                    a market cap in pence is shown in pounds
   ▼
services/valuation_service.py    get_estimate_report()
   │  7. calculate_grid(..., eps_rate)         estimated EPS x rate x P/E, in the price currency
   │        no conversion ─► no grid, no_grid_note() with the reason
   ▼
services/peer_service.py         one summary per peer: a converted P/E counts in the median
   │  8. years_for_comparison()               the growth in the currency of the share price:
   │        company_service.average_rates()   saved rates, or market_data_client.get_average_rates()
   │        a rate is missing ─► no growth for that company, and a note
   ▼
report_material_service.py, report_service.py, tools/company_tools.py
                                 the rate goes into the lines, the tables and the chat text

services/financial_upload_service.py   upload_screener_excel()
   │  statements_in_other_currency()?  no ─► the file is compared as it is
   │  yes ─► company_service.average_rates(fetch=True)   one call for all years, then saved
   │         pick_check(values, market_records, rates)   the market side at each year's rate
   │         no rate of any year ─► "could not be checked", the file is saved all the same
   ▼
services/company_service.py      get_company_summary()
      other_currency_sales_notes()             the same check from the saved rates: no outside call
```

## 4. The rate

`market_data_client.get_exchange_rate(from_currency, to_currency)` is the only function that fetches a rate.

- **The pair.** Yahoo Finance names a currency pair like a ticker: `USDINR=X` is the price of one US dollar in rupees. The function reads the last price of that pair and the time of the quote.
- **A hundredth of a currency.** London quotes share prices in pence (`GBp`), Johannesburg in cents (`ZAc`), Tel Aviv in agorot (`ILA`). `SMALL_UNITS` maps each to its currency. The pair is asked for in the main currency and the answer is multiplied or divided by 100. Shell reports in dollars and trades in pence: the rate is "1 USD = 78.312 GBp".
- **Pounds and pence.** A UK company reports in pounds and trades in pence. That needs no market rate: the rate is 100, its source is "Definition of the currency unit", and it has no time.
- **No rate.** An unknown pair, a price of zero or a failed call raises `MarketDataError`. The company is still returned; it just has no P/E (section 5).

The rate is written the same way everywhere, by `rate_text()`:

```text
1 USD = 93.48 INR (Yahoo Finance, rate of 2026-12-28 14:00 UTC)
```

Six significant digits, no empty zeros, the time in UTC.

## 5. What is converted and what is not

| | Converted? |
|---|---|
| The EPS, inside the P/E and the trailing P/E | Yes. The P/E is on EPS × rate. |
| The estimated EPS, inside the valuation grid | Yes. A cell is estimated EPS × rate × P/E, so the grid is in the currency of the share price. |
| The EPS that is shown | No. It stays in the currency of the statements. |
| Revenue, profit, cash flow and every other statement amount | No. They are shown in `statement_currency`. |
| Market cap | Needs no rate: price × number of shares. For a share priced in pence it is divided by 100 and shown in pounds (`valuation.market_cap_currency`): 100 pence are one pound, by definition. |
| Margins, ROE, debt to equity | Need no rate: they divide two numbers of the same year and the same currency. |
| Revenue growth in the company's own summary | No. It is the growth of the statements, next to amounts in the statement currency. |
| Revenue growth in the peer table and in the pooled growth of the peers | Yes, with the average rates of the two years. See "The average rate of a year" below. |
| The market data's sales, for the check of an uploaded file | Yes, for the check only, at the average rate of each year. No converted amount is shown or saved. |
| The numbers of an uploaded Excel file | Never. The file is in the currency of the share price, and with a file the market data statements are left out completely. See [summary.md](summary.md#7-checks-on-the-market-data). |

Why only the EPS: a P/E needs one conversion and has one clear rate, the rate of the day of the share price. Converting ten years of revenue would need the rate of every year, and a report that shows rupees for a company that reports in dollars would no longer match the company's own filings.

The note says plainly which rate it is: "This is the rate of the day of the share price, not the rate of the year the profit was earned in."

**Every amount names its currency.** The first real report of Infosys read "market cap is 439,213.07 crore" and one sentence later "revenue was 20,158.00 million": rupees and dollars, and the text did not say which is which. So when one report holds amounts in more than one currency, every money amount and every price in the source lines is written with its currency: "Market cap: 438,645.98 crore INR", "Revenue, FY2026 (year ended 2026-03-31): 20,158.00 million USD" (`show(..., named=True)`, `has_two_currencies()`). A report with one currency is unchanged: there the currency is said once.

The same rule holds for the peer table. The market caps of the peers are not converted into one currency. When the rows are in different currencies, every market cap is written with its own, in the lines and in the table. The same is done when all rows are in one currency but the report itself holds two (`peer_amounts_named()`): the second real report of Infosys still read "market cap was 437,187.74 crore" in its peer text, next to a revenue in million USD. The lines that compare two years ("Revenue rose from ... to ...") name the currency too.

### The average rate of a year

Sales and profit are earned over a whole year, so a company converts them at the average rate of that year, not at the rate of one day. `market_data_client.get_average_rates()` fetches the daily closing rates of a currency pair in one call and averages every year (the year that ends on the year end of the statements; a year with fewer than 200 quoted days is left out). The average of a past year never changes, so a rate is fetched once and kept in the table `average_exchange_rates` (`company_service.average_rates()`).

How well this fits was measured on Infosys before it was built: the sales of its Excel file (INR) divided by the sales of the market data (USD) against the average of the daily rates.

| Year ended | File ÷ market data | Average rate of the year | Difference | Rate of today for comparison |
|---|---|---|---|---|
| March 2023 | 80.59 | 80.31 | 0.35% | 93.43 |
| March 2024 | 82.79 | 82.79 | 0.00% | 93.43 |
| March 2025 | 84.55 | 84.54 | 0.01% | 93.43 |
| March 2026 | 88.63 | 88.34 | 0.33% | 93.43 |

Two places use these rates.

**1. The check of an uploaded file.** The upload compares the sales of the file with the sales of the market data, to catch the file of another company. For Infosys it compared rupees with dollars and warned four times that the file was "7958% away from market data". Now the market data's sales of each year are converted first, and the limit stays at 5%. With the real files: the file of Infosys gives no warning; the files of TCS, Bosch and Jamna Auto, tried for Infosys, give four warnings each (50% to 98% away). The rates are fetched during the upload. Every summary repeats the check from the saved rates and makes no outside call for it. Without a rate the note says that the file could not be checked; the file is saved all the same, because the user decides.

**2. Revenue growth in the peer table.** A growth figure is not free of its currency. In the year to March 2026 the sales of Infosys grew 4.57% in USD and 9.61% in INR, because the rupee fell. Its peers report in INR, and the fourth real report said that Infosys grew slower than the peer median of 7.22%. In INR it grew faster. So for the peer table, and for the pooled growth that feeds the peer-based estimates, the growth of a company with two currencies is turned into the currency of its share price (`peer_service.years_for_comparison()`):

```text
(1 + growth) x average rate of the year / average rate of the year before - 1
(1 + 4.57%)  x 88.34 / 84.54 - 1 = 9.27%
```

9.27% is close to the 9.61% of the company's own rupee accounts, not equal: the company converts month by month. The row says that the growth was converted, and the footnote of that number names the rates. A growth without both rates is left out, with a note: a figure in another currency is never shown as if it could be compared.

## 6. The check of the conversion

The market data labels the currency of the statements, and that label can be wrong. This was found on the first real peer list: for HCL Technologies the label said USD while every number was in rupees. Converted at 93 rupees for one dollar, a real P/E of about 21 became 0.25.

So a converted P/E is only shown when it fits the P/E the market data states itself (`trailingPE`, saved as `companies.market_trailing_pe`). A P/E is a price divided by a profit per share. It has no currency, so the two can be compared directly.

`company_service.conversion_problem()`:

| Case | Result |
|---|---|
| Our P/E is within 3 times of the market data's own P/E (`PE_CHECK_FACTOR`) | Passed. The P/E and the grid are shown. |
| It is more than 3 times away, in either direction | Not converted. Reason: "a P/E on the converted EPS does not fit the P/E the market data states itself, so the currency label of the statements may be wrong". |
| There is nothing to compare: the company made a loss, or the market data states no P/E | Not converted. Reason: "the converted EPS could not be checked, because there is no P/E of this company to hold it against". |

- Our trailing P/E is compared when there is one, because the market data's own P/E is trailing too. Otherwise the P/E on the last full year is compared.
- Why a factor of 3: a wrong label moves the P/E by the whole exchange rate, 93 times for dollars and rupees and 100 times for pounds and pence. A real difference is far smaller. The largest one seen on real companies was 1.8 times (Shell: our P/E on the last full year against a trailing P/E after a much better year).
- When the label is in doubt, the note does not repeat it as a fact. It starts with "The market data says the financial statements of this company are in USD" and ends with "read them with care". The amounts are still shown with the label the market data gives, unless the label is proven wrong (below).
- The market data's own P/E is only a yardstick. It is never shown as a number of this app.
- A company with one currency is never checked this way. Nothing is converted there.

### A label that is proven wrong

"In doubt" would leave HCL Technologies with a revenue of 1,301,440 million "USD", where the company earned 130,144 crore rupees. So before anything is converted, `reads_as_price_currency()` looks for proof that the statements are in the currency of the share price after all. Three things must hold together:

| Proof | Why it is needed |
|---|---|
| 1. The two currencies are far apart in value: 5 times or more (`LABEL_MIN_RATE`). | Otherwise one reading can be mistaken for the other. |
| 2. The P/E on the EPS as it stands, not converted, is within 25% of the market data's own P/E (`SAME_PE_LIMIT_PCT`). | Then the EPS is in the currency of the share price. |
| 3. The newest revenue of the statements, divided by the revenue of the last twelve months that the market data states on its own, is within 40% of the exchange rate (`SAME_REVENUE_LIMIT_PCT`, `revenue_fits_price_currency()`). | Then the amounts of the statements are in the currency of the share price too. |

Why proof 3 works: the market data gives a second revenue figure outside the statement tables, the revenue of the last twelve months (`companies.market_trailing_revenue`), and that figure is in the labelled currency. With a right label the newest revenue of the statements is about the same number (Infosys 0.99 times it; TSMC 0.77 times, because its sales grew). With a wrong label it is the exchange rate times that number.

Four real companies were found, on 29 December 2026:

| Company | Label | Share price | 1 unit of the label in the price currency | P/E as it stands, against the market data's own | Statement revenue ÷ the market data's own revenue |
|---|---|---|---|---|---|
| HCL Technologies (`HCLTECH.NS`) | USD | INR | 93.64 | 20.68 against 20.71 | 87.65 |
| Vale (`VALE`) | BRL | USD | 0.1761 | 64.67 against 60.63 | 0.1779 |
| Petrobras (`PBR`) | BRL | USD | 0.1761 | 3.92 against 3.92 | 0.1512 |
| YPF (`YPF`) | ARS | USD | about 0.0006 | 6.91 against 6.95 | about 0.0006 |

An earlier version of proof 3 divided net income by the number of shares and compared the result with the EPS. It held for HCL Technologies only: one listed share of Petrobras is a bundle of two ordinary shares, and the market data has no share count for YPF. The revenue needs neither. Net income was tried in place of revenue and is not used: it moves too much from year to year (for Vale it pointed the wrong way).

When all three hold, the label is set aside: `statement_currency` is the currency of the share price, the P/E and the grid are calculated without a rate, and the amounts are written in that currency. The summary carries a note that says what was concluded and from what, and ends with "This is a conclusion of this app, not a statement of the market data." `company.financial_currency` still shows what the market data said.

When one of them fails, nothing is concluded. The company stays a company with two currencies and goes through the check above. A bank has no revenue line in the market data, so proof 3 cannot hold for it.

## 7. Checked on real companies

Runs on real market data (28 and 29 December 2026), no LLM involved:

| Company | Statements | Share price | Our P/E, last year | Our trailing P/E | Market data's own P/E | Result |
|---|---|---|---|---|---|---|
| Infosys (`INFY.NS`) | USD | INR | 14.44 | 14.44 | 14.56 | converted |
| TSMC (`TSM`) | TWD | USD | 35.14 | 23.42 | 22.56 | converted |
| Alibaba (`BABA`) | CNY | USD | 12.48 | 11.51 | 12.67 | converted |
| Toyota (`TM`) | JPY | USD | 12.20 | 10.44 | 10.10 | converted |
| SAP (`SAP`) | EUR | USD | 31.28 | 27.09 | 25.53 | converted |
| HDFC Bank ADR (`HDB`) | INR | USD | 19.12 | none | 18.17 | converted |
| Shell (`SHEL.L`) | USD | GBp | 16.17 | 8.42 | 8.92 | converted |
| Tesco (`TSCO.L`) | GBP | GBp | 19.53 | none | 17.90 | converted, 100 pence for a pound |
| HCL Technologies (`HCLTECH.NS`) | labelled USD, numbers in INR | INR | 22.73 as INR (0.25 converted) | 20.64 as INR | 20.67 | label proven wrong and set aside: read as INR, revenue 130,144 crore |
| Vale (`VALE`) | labelled BRL, numbers in USD | USD | 17.64 as USD | 64.67 as USD | 60.63 | label set aside: read as USD, revenue 38,403 million |
| Petrobras (`PBR`) | labelled BRL, numbers in USD | USD | 5.44 as USD | 3.92 as USD | 3.92 | label set aside: read as USD, revenue 89,195 million |
| YPF (`YPF`) | labelled ARS, numbers in USD | USD | none | 6.91 as USD | 6.95 | label set aside: read as USD, revenue 18,448 million |
| Glencore (`GLEN.L`) | USD | GBp | | 205.70 converted | 14.21 | no P/E: neither reading fits, the label is in doubt |
| Vodafone (`VOD.L`) | EUR | GBp | a loss | | none | no P/E |

- Where both have a trailing P/E, ours is within 10% of the market data's (Alibaba is the widest, at 9%). The gap that is left comes from the rate (today's rate against the rates of the quarters) and from basic against diluted EPS.
- For a share that is a bundle of ordinary shares (an ADR), the market data gives the EPS per listed share, so no extra factor is needed. TSMC, Alibaba, Toyota and HDFC Bank show that.
- HCL Technologies is a peer of Infosys. With its label set aside it has a P/E again, and the median P/E of the peers of Infosys is the median of three companies, not of two.
- The market caps of the two London shares come out in pounds: Tesco 33,075.67 million GBP, Shell 214,669.62 million GBP.

**How often is a label wrong?** Three scans of real market data (no LLM, nothing saved) covered 251 listings: 135 with one currency and 116 with two.

| Of the 116 listings with two currencies | Listings |
|---|---|
| The converted P/E passes the check | 100 |
| The label is proven wrong and set aside (four companies; HCL Technologies is listed on two Indian exchanges) | 5 |
| Nothing to compare: a loss, no EPS, or no P/E in the market data | 10 |
| Neither reading fits (Glencore) | 1 |

- Of the 100 that pass, 95 are within 20% of the market data's own P/E. The other five are between 22% and 96% away (the widest is Bancolombia: 10.47 against 5.34).
- For every listing whose two currencies are at least 5 times apart, proof 3 gives "the labelled currency" or has no revenue to compare, except for the five that are set aside.
- Of the 135 listings with one currency, none was more than 3 times away from the market data's own P/E.

**Three real reports** of Infosys on market data alone (29 December 2026, the real LLM, $0.0040, $0.0048 and $0.0045). In each, all four sections passed the checks on the first draft, with no rewrite and nothing removed. Each was read after it was written, and each reading changed the source lines:

| Report | What reading it showed | What was changed |
|---|---|---|
| 1 | Amounts in rupees and in dollars stood next to each other without a currency. The footnote of the P/E taken from the peer table did not name the rate. | Every money amount and every price names its currency (section 5). The footnote of a converted peer P/E names the rate. |
| 2 | The statement amounts and the company's own market cap now carried their currency. The market caps in the peer text did not: all rows were in INR, so nothing was named there. | The peer lines, the comparison lines, the order lines and the lines that compare two years name the currency whenever the report holds two currencies. |
| 3 | Every amount carries its currency: "market cap of 436,944.70 crore INR was above HCL Technologies Limited's market cap of 375,977.35 crore INR", "revenue was 20,158.00 million USD", "EPS of 0.84 USD". | Nothing. Three new plain words went into the known words file. |

**Two more reports, with the company's own files** (29 December 2026, $0.0043 and $0.0041; four of four sections passed on the first draft both times). The Excel file and the annual report of Infosys were uploaded, so the report is in rupees throughout and the market statements are left out.

| Report | What reading it showed | What was changed |
|---|---|---|
| 4 | "Revenue growth of 4.57% was below the peer median of 7.22%": the growth of the USD sales next to the INR growth of the peers. Two sections earlier the same report showed sales rising from 162,990 to 178,650 crore, which is 9.6%. | The growth in the peer table is turned into the currency of the share price (section 5). One new plain word went into the known words file. |
| 5 | "Infosys revenue growth of 9.27% was above peer median revenue growth of 7.22%", with a footnote that names the average exchange rates. | Nothing. |

In report 3 the text about the grid says that the EPS is converted into INR, but does not repeat the rate itself. The rate stands in the key data table, in the headings of the grid table, in the notes of the report and in the footnote of the P/E. The peer text was 217 words against a limit of 200, inside the 10% that the length check lets through: the currency behind every market cap makes that text a little longer.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| part of | [Summary](summary.md) | The rate is fetched in `get_company()` and used in `get_company_summary()`. |
| uses | Yahoo Finance | The currency pair, and the market data's own P/E for the check (`market_data_client.py`). |
| used by | [Peers](peers.md) | One summary per peer: a converted P/E counts in the median. The growth of a company in two currencies is converted with the average rates of the two years. |
| used by | [Estimates](estimates.md) | The rate for the grid, and the reason when there is no grid. |
| used by | Chat | The lines with the rate in `format_summary()` and `format_estimates()`. |
| used by | [Report writer](report-writer.md) | The rate in the P/E line, the grid lines, the key data table and the footnotes. |
| used by | [Financial upload](financial-upload.md) | The numbers of an uploaded file are never converted: the file is in the price currency. For the check of the file, the market data's sales are converted at the average rate of each year. |

## 9. What is saved and for how long

| Data | Where | How long it is used |
|---|---|---|
| The rate, its time and its source | `companies.exchange_rate`, `exchange_rate_time`, `exchange_rate_source` | 60 seconds, like the price (`PRICE_CACHE_SECONDS`). A new price always gets a new rate. |
| The market data's own trailing P/E | `companies.market_trailing_pe` | 60 seconds, like the price. |
| The market data's own revenue of the last twelve months | `companies.market_trailing_revenue` | 60 seconds, like the price. |
| The average rate of a year, for one pair of currencies | table `average_exchange_rates` (`from_currency`, `to_currency`, `period_end`, `rate`, `source`) | For good: the average of a past year does not change. A year is saved once. Public market data, it belongs to no organization. |
| The converted P/E, the grid and the converted growth | not saved | Calculated again on every request. |

The three rate fields are empty for a company with one currency. They are also emptied when a new rate cannot be fetched: an old rate next to a new price would give a P/E that looks exact and is not.

One report asks for the same company several times within seconds (summary, peers, estimates). They all get the same price and the same rate, so every P/E of one report agrees.

## 10. Rules the code always follows

- **A number that cannot be checked is not shown.** No rate, no P/E to compare with, or a result that does not fit: no P/E and no grid. The note gives the reason.
- **Calculation is code.** The LLM never converts anything. It gets the finished P/E and the rate as text.
- **The rate is always named.** Every place that shows a converted number also shows the rate, its source and its time.
- **It is today's rate, and the reader is told so.**
- **No amount is converted for display.** The EPS is converted for the P/E and the grid, the growth for the peer table, the market data's sales for the check of a file. Every amount that is shown keeps the currency the company reports in.
- **A summary fetches no average rate.** Only an upload and the peer table do; the summary reads what is saved.
- **No test calls Yahoo.** In the tests the rate function is replaced: by default it answers "no rate", and a test that needs a rate sets a labelled fake one (`no_real_exchange_rate` in `backend/tests/conftest.py`). The same holds for the average rates.

## 11. Known limits

- **A wrong currency label between two currencies of almost the same value is not found.** Between USD, EUR, GBP, CHF, CAD, AUD and SGD the rate is below 3, so a wrong label moves the P/E by less than the check allows. This cannot be closed with the data the app has: a rightly labelled company is already up to 14.5% away from the market data's own P/E, and a wrong label between dollars and euros moves it by only 7%. A test in `test_exchange_rate.py` writes this limit down.
- **A wrong label is only set aside on proof.** A company whose label is in doubt but where one of the three proofs is missing has no P/E and no grid, and its amounts are shown with the label the market data gives, with a warning. A bank cannot be proven: the market data has no revenue line for it.
- **The three proofs were seen on four real companies.** The limits (5 times, 25%, 40%) are choices, not proven values. The lowest rate seen on a wrong label is 5.7 (Vale and Petrobras).
- **The check of the converted P/E is wide.** A P/E up to 3 times away from the market data's own passes. In the scan one company passed with a P/E almost twice the market data's own (Bancolombia), and the app cannot say which of the two is right.
- **A company that made a loss, or has no P/E in the market data, gets no grid** when it has two currencies, because the conversion cannot be checked.
- **The rate is the rate of the day of the share price.** A site that converts each quarter at its own rate shows a slightly different P/E.
- **Peers are not converted into one currency.** A market cap in dollars stands next to one in rupees, each written with its currency. Margins, ROE and debt to equity compare without a rate.
- **The converted growth is close, not exact.** For Infosys it is 9.27% where the company's own rupee accounts give 9.61%. Each row is converted into the currency of its own share price; peers priced in different currencies still do not compare.
- **The average rate was measured on one company and four years.** A company that converts its sales in another way (a year that is not twelve months, or a currency that lost most of its value within the year) can be further off, and the 5% limit of the file check would then warn about the right file.
- **Only sales and net profit are compared across two currencies.** Debt and receivables of a file are not compared with market statements in another currency: a balance sheet number would need the rate of the last day of the year.
- **The check was set on 116 real listings with two currencies.** The factor of 3 is a choice, not a proven value.
- **Five real reports were written, all of one company (Infosys).** In the last one every amount carries its currency. No check enforces that: a text that drops the currency behind an amount would still pass.
- **The running text does not always repeat the rate.** It always stands in the key data table, the grid table, the notes and the footnote of the P/E.
- Yahoo Finance is read through the unofficial `yfinance` library. A rate can be missing or late without notice.

## 12. Where to change what

| I want to... | Open |
|---|---|
| Change where the rate comes from | `get_exchange_rate()` in `backend/app/integrations/market_data_client.py` |
| Add an exchange that quotes in a hundredth of a currency | `SMALL_UNITS` in `market_data_client.py` |
| Change when a rate is fetched or emptied | `save_exchange_rate()` in `backend/app/services/company_service.py` |
| Change how strict the check is | `PE_CHECK_FACTOR` and `conversion_problem()` in `company_service.py` |
| Change the reasons for no conversion | `NO_RATE`, `NO_YARDSTICK`, `LABEL_IN_DOUBT` in `company_service.py` |
| Change when a wrong label is set aside | `reads_as_price_currency()`, `revenue_fits_price_currency()`, `LABEL_MIN_RATE`, `SAME_PE_LIMIT_PCT`, `SAME_REVENUE_LIMIT_PCT`, `wrong_label_note()` in `company_service.py` |
| Change the currency of the market cap | `main_currency()`, `in_main_currency()` in `company_service.py` |
| Change when an amount names its currency | `has_two_currencies()` and `show()` in `report_material_service.py`; for the peer table `peer_table()` in `report_service.py` |
| Change the notes | `converted_note()`, `currency_warning()` in `company_service.py`; `converted_grid_note()`, `no_grid_note()` in `valuation_service.py` |
| Change how the rate is written | `rate_number_text()`, `rate_pair_text()`, `rate_origin_text()`, `rate_text()` in `company_service.py` |
| Change where the EPS is converted | `calculate_valuation()` in `ratio_service.py`, `calculate_grid()` in `valuation_service.py` |
| Change the lines of the report | `add_company_facts()`, `add_estimate_set()` in `report_material_service.py` |
| Change the rows and headings of the report tables | `key_data_table()`, `estimate_tables()` in `report_service.py` |
| Change what the chat is told | `exchange_rate_lines()`, `format_estimates()` in `backend/app/tools/company_tools.py` |
| Change the fields of the answer | `ExchangeRateInfo` in `backend/app/schemas/company.py` |
| Change how the average rate of a year is calculated | `get_average_rates()`, `MIN_DAYS_FOR_AVERAGE` in `market_data_client.py` |
| Change when average rates are fetched or how they are kept | `average_rates()` in `company_service.py`; `backend/app/repositories/exchange_rate_repository.py` |
| Change the check of a file in two currencies | `upload_screener_excel()` in `backend/app/services/financial_upload_service.py`; `convert_by_year()`, `pick_check()` in `financial_merge_service.py`; `other_currency_sales_notes()` in `company_service.py` |
| Change how the growth of the peer table is converted | `years_for_comparison()`, `comparison_row()`, `growth_note()` in `backend/app/services/peer_service.py` |
| Change the tests | `backend/tests/test_exchange_rate.py`, `backend/tests/test_file_check_two_currencies.py` |
