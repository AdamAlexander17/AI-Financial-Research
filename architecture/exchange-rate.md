# Exchange rate: how it works

This page explains one part of the summary: what happens when a company reports in one currency and its share trades in another. Infosys reports in US dollars and its share on the NSE is priced in rupees. Such a company gets a P/E and a valuation grid, because the EPS is converted with the exchange rate of the day, and the answer says which rate was used.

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

No LLM is called. Everything is fetched and calculated in code.

## 2. Where the result is shown

There is no route of its own. The result is part of these answers:

| Where | What is added |
|---|---|
| `GET /companies/{ticker}/summary` | `exchange_rate` (`from_currency`, `to_currency`, `rate`, `rate_time`, `source`), or `null`. `valuation.pe` and `valuation.trailing_pe` are on the converted EPS. A note in `financials.notes` names the rate. `valuation.market_cap_currency` is the currency of the market cap (pounds for a share priced in pence). |
| `GET /companies/{ticker}/estimates` | `price_currency` (the currency of the grid), `exchange_rate`, and a sentence about the rate in `note`. |
| `GET /companies/{ticker}/peers` | A peer in two currencies has a P/E again and counts in the median. Its note stands in `warnings`. Every row has the currency of its market cap in `currency`. |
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
   ▼
report_material_service.py, report_service.py, tools/company_tools.py
                                 the rate goes into the lines, the tables and the chat text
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
| Margins, growth, ROE and the other ratios | Need no rate: both sides are in one currency. |
| The numbers of an uploaded Excel file | Never. The file is in the currency of the share price, and with a file the market data statements are left out completely. See [summary.md](summary.md#7-checks-on-the-market-data). |

Why only the EPS: a P/E needs one conversion and has one clear rate, the rate of the day of the share price. Converting ten years of revenue would need the rate of every year, and a report that shows rupees for a company that reports in dollars would no longer match the company's own filings.

The note says plainly which rate it is: "This is the rate of the day of the share price, not the rate of the year the profit was earned in."

**Every amount names its currency.** The first real report of Infosys read "market cap is 439,213.07 crore" and one sentence later "revenue was 20,158.00 million": rupees and dollars, and the text did not say which is which. So when one report holds amounts in more than one currency, every money amount and every price in the source lines is written with its currency: "Market cap: 438,645.98 crore INR", "Revenue, FY2026 (year ended 2026-03-31): 20,158.00 million USD" (`show(..., named=True)`, `has_two_currencies()`). A report with one currency is unchanged: there the currency is said once.

The same rule holds for the peer table. The market caps of the peers are not converted into one currency. When the rows are in different currencies, every market cap is written with its own, in the lines and in the table.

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

| Proof | Why it is needed | HCL Technologies |
|---|---|---|
| 1. The two currencies are far apart in value: 10 times or more (`LABEL_MIN_RATE`). | Otherwise one reading can be mistaken for the other. | 1 USD = 93.75 INR |
| 2. The P/E on the EPS as it stands, not converted, is within 25% of the market data's own P/E (`SAME_PE_LIMIT_PCT`). | Then the EPS is in the currency of the share price. | 20.64 against 20.67 |
| 3. Net income divided by the number of shares is within 10% of that EPS (`SAME_EPS_LIMIT_PCT`). | Then the amounts of the statements are in the currency of the EPS. | 61.51 against 61.46 |

When all three hold, the label is set aside: `statement_currency` is the currency of the share price, the P/E and the grid are calculated without a rate, and the amounts are written in that currency. The summary carries a note that says what was concluded and from what, and ends with "This is a conclusion of this app, not a statement of the market data." `company.financial_currency` still shows what the market data said.

When one of them fails, nothing is concluded. The company stays a company with two currencies and goes through the check above.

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
| Vodafone (`VOD.L`) | EUR | GBp | a loss | | none | no P/E |

- Where both have a trailing P/E, ours is within 10% of the market data's (Alibaba is the widest, at 9%). The gap that is left comes from the rate (today's rate against the rates of the quarters) and from basic against diluted EPS.
- For a share that is a bundle of ordinary shares (an ADR), the market data gives the EPS per listed share, so no extra factor is needed. TSMC, Alibaba, Toyota and HDFC Bank show that.
- HCL Technologies is a peer of Infosys. With its label set aside it has a P/E again, and the median P/E of the peers of Infosys is the median of three companies, not of two.
- The market caps of the two London shares come out in pounds: Tesco 33,075.67 million GBP, Shell 214,669.62 million GBP.

**How often is a label wrong?** A scan of 56 real companies (29 listed in India, 27 listed elsewhere): 22 have two currencies. For 19 of them the converted P/E fits the market data's own, the widest gap being 14.5% (Rio Tinto in London). One has a wrong label (HCL Technologies). Two have nothing to compare (a loss, or no EPS in the market data). Of the 34 companies with one currency, none was more than 3 times away from the market data's own P/E.

**One real report** (Infosys, 29 December 2026, the real LLM, $0.0040): all four sections passed the checks on the first draft, no rewrite, nothing removed. The peer text gave Infosys a P/E of 14.30 against a peer median of 22.75 with HCL Technologies in it. Reading the text showed two things no check counts, and both were changed afterwards: amounts in rupees and dollars stood next to each other without a currency (now every amount names it, section 5), and the footnote of the P/E taken from the peer table did not name the rate (now it does). After these two changes no second report was written: the new lines are tested, and sentences written by hand that cite them pass the seven checks that read a sentence.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| part of | [Summary](summary.md) | The rate is fetched in `get_company()` and used in `get_company_summary()`. |
| uses | Yahoo Finance | The currency pair, and the market data's own P/E for the check (`market_data_client.py`). |
| used by | [Peers](peers.md) | One summary per peer: a converted P/E counts in the median. |
| used by | [Estimates](estimates.md) | The rate for the grid, and the reason when there is no grid. |
| used by | Chat | The lines with the rate in `format_summary()` and `format_estimates()`. |
| used by | [Report writer](report-writer.md) | The rate in the P/E line, the grid lines, the key data table and the footnotes. |
| not used by | [Financial upload](financial-upload.md) | An uploaded file is in the price currency: nothing is converted. |

## 9. What is saved and for how long

| Data | Where | How long it is used |
|---|---|---|
| The rate, its time and its source | `companies.exchange_rate`, `exchange_rate_time`, `exchange_rate_source` | 60 seconds, like the price (`PRICE_CACHE_SECONDS`). A new price always gets a new rate. |
| The market data's own trailing P/E | `companies.market_trailing_pe` | 60 seconds, like the price. |
| The converted P/E and the grid | not saved | Calculated again on every request. |

The three rate fields are empty for a company with one currency. They are also emptied when a new rate cannot be fetched: an old rate next to a new price would give a P/E that looks exact and is not.

One report asks for the same company several times within seconds (summary, peers, estimates). They all get the same price and the same rate, so every P/E of one report agrees.

## 10. Rules the code always follows

- **A number that cannot be checked is not shown.** No rate, no P/E to compare with, or a result that does not fit: no P/E and no grid. The note gives the reason.
- **Calculation is code.** The LLM never converts anything. It gets the finished P/E and the rate as text.
- **The rate is always named.** Every place that shows a converted number also shows the rate, its source and its time.
- **It is today's rate, and the reader is told so.**
- **Only the EPS is converted,** only for the P/E and the grid. Every amount keeps the currency the company reports in.
- **No test calls Yahoo.** In the tests the rate function is replaced: by default it answers "no rate", and a test that needs a rate sets a labelled fake one (`no_real_exchange_rate` in `backend/tests/conftest.py`).

## 11. Known limits

- **A wrong currency label between two currencies of almost the same value is not found.** Between USD, EUR, GBP, CHF, CAD, AUD and SGD the rate is below 3, so a wrong label moves the P/E by less than the check allows. This cannot be closed with the data the app has: a rightly labelled company is already up to 14.5% away from the market data's own P/E, and a wrong label between dollars and euros moves it by only 7%. A test in `test_exchange_rate.py` writes this limit down.
- **A wrong label is only set aside on proof.** A company whose label is in doubt but where one of the three proofs is missing (for example a share that is a bundle of ordinary shares, where the number of shares does not fit the EPS) has no P/E and no grid, and its amounts are shown with the label the market data gives, with a warning.
- **The three proofs were seen on one real company.** The limits (10 times, 25%, 10%) are choices, not proven values.
- **A company that made a loss, or has no P/E in the market data, gets no grid** when it has two currencies, because the conversion cannot be checked.
- **The rate is the rate of the day of the share price.** A site that converts each quarter at its own rate shows a slightly different P/E.
- **Peers are not converted into one currency.** A market cap in dollars stands next to one in rupees, each written with its currency. Ratios compare without a rate.
- **The check was set on 22 real companies with two currencies.** That is a small sample, and the factor of 3 is a choice, not a proven value.
- **One real report of a company with two currencies was written,** before the amounts named their currency. Whether the LLM keeps the currency behind every amount is not seen yet.
- Yahoo Finance is read through the unofficial `yfinance` library. A rate can be missing or late without notice.

## 12. Where to change what

| I want to... | Open |
|---|---|
| Change where the rate comes from | `get_exchange_rate()` in `backend/app/integrations/market_data_client.py` |
| Add an exchange that quotes in a hundredth of a currency | `SMALL_UNITS` in `market_data_client.py` |
| Change when a rate is fetched or emptied | `save_exchange_rate()` in `backend/app/services/company_service.py` |
| Change how strict the check is | `PE_CHECK_FACTOR` and `conversion_problem()` in `company_service.py` |
| Change the reasons for no conversion | `NO_RATE`, `NO_YARDSTICK`, `LABEL_IN_DOUBT` in `company_service.py` |
| Change when a wrong label is set aside | `reads_as_price_currency()`, `eps_fits_net_income()`, `LABEL_MIN_RATE`, `SAME_PE_LIMIT_PCT`, `SAME_EPS_LIMIT_PCT`, `wrong_label_note()` in `company_service.py` |
| Change the currency of the market cap | `main_currency()`, `in_main_currency()` in `company_service.py` |
| Change when an amount names its currency | `has_two_currencies()` and `show()` in `report_material_service.py`; for the peer table `peer_table()` in `report_service.py` |
| Change the notes | `converted_note()`, `currency_warning()` in `company_service.py`; `converted_grid_note()`, `no_grid_note()` in `valuation_service.py` |
| Change how the rate is written | `rate_number_text()`, `rate_pair_text()`, `rate_origin_text()`, `rate_text()` in `company_service.py` |
| Change where the EPS is converted | `calculate_valuation()` in `ratio_service.py`, `calculate_grid()` in `valuation_service.py` |
| Change the lines of the report | `add_company_facts()`, `add_estimate_set()` in `report_material_service.py` |
| Change the rows and headings of the report tables | `key_data_table()`, `estimate_tables()` in `report_service.py` |
| Change what the chat is told | `exchange_rate_lines()`, `format_estimates()` in `backend/app/tools/company_tools.py` |
| Change the fields of the answer | `ExchangeRateInfo` in `backend/app/schemas/company.py` |
| Change the tests | `backend/tests/test_exchange_rate.py` |
