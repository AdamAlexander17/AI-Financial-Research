# Charts and PDF: how it works

This page explains one component: the charts of a research report, and the report as a PDF file. It stands on top of the [report writer](report-writer.md): that one builds and saves a report, this one shows a saved report in two more ways. **Code alone does it.** No LLM is asked and nothing is fetched, so a chart and a PDF cost nothing and can never say something the report does not say.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [annual report values](annual-report.md), [bank ratios](bank-ratios.md), [shareholding pattern](shareholding.md), [exchange rate](exchange-rate.md), [documents](documents.md), [search](search.md), [report writer](report-writer.md), [business overview](business-overview.md), [industry](industry.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does, and why this way](#1-what-it-does-and-why-this-way)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [The chart data](#4-the-chart-data)
5. [The picture of a chart](#5-the-picture-of-a-chart)
6. [The PDF](#6-the-pdf)
7. [What is saved](#7-what-is-saved)
8. [Connected to](#8-connected-to)
9. [What it costs](#9-what-it-costs)
10. [Safety](#10-safety)
11. [Trying it](#11-trying-it)
12. [Known limits](#12-known-limits)
13. [Where to change what](#13-where-to-change-what)

## 1. What it does, and why this way

A report has a table "Financial performance by year" with up to ten years. Ten columns of numbers are exact, but a trend is hard to see in them. So the same numbers are shown once more as four small charts, and the whole report can be downloaded as one PDF file.

Three decisions shape the component:

**The chart is saved as numbers, not as a picture.** When a report is built, the numbers of its charts are saved inside the report. A picture is drawn from them only when someone asks for the PDF. So the report stays small, a web page can draw the same charts later in its own way, and the numbers of a chart can be read and checked like every other number of the report.

**A chart never has a number of its own.** Every value of a chart is a value of the yearly table, with the same rounding. Nothing is calculated for a chart. A test compares the two for every chart.

**The PDF is laid out from the saved report.** It does not build the report again. It reads what was saved and puts it on pages: the same text, tables, sources and disclosures. That is why it costs nothing, why it is the same every time, and why the report of last month still prints as it was written last month.

## 2. The routes

Both need a login. The organization comes from the token.

| Route | What it does |
|---|---|
| `GET /reports/{id}/pdf` | The finished report as a PDF file. The answer is the file itself (`application/pdf`), sent as a download with the name `report-TICKER-date.pdf`, for example `report-JAMNAAUTO.NS-2026-12-28.pdf`. |
| `GET /reports/{id}` | The report as data ([report writer](report-writer.md#2-the-routes)). Every section now has a field `charts`. Only the section "Financial performance" has charts so far; in the others the list is empty. |

The answers of `GET /reports/{id}/pdf`:

| Status | When |
|---|---|
| 200 | The PDF. |
| 401 | No login. |
| 404 | No such report, a report of another organization, or a deleted report. All three look the same: "Report not found". |
| 409 | The report has no PDF. The answer says why in one sentence: "The report is not ready yet" (it is waiting or being built), "The report could not be built, so there is no PDF of it" (it failed), or "The saved report cannot be shown as a PDF" (what is saved does not have the shape of a report, or does not fit on a page). |

Two headers of the answer:

| Header | Why |
|---|---|
| `Content-Disposition: attachment; filename="report-....pdf"` | The browser saves the file under this name and does not open it in place. |
| `Cache-Control: private, no-store` | A report belongs to one organization. No shared cache between the server and the browser may keep a copy. |

One chart inside `charts`:

| Field | Meaning |
|---|---|
| `key` | `revenue`, `net_income`, `margins` or `returns`. |
| `title` | The title to show: "Revenue", "Net income", "Margins", "Returns". |
| `kind` | `columns` for amounts, `lines` for ratios. |
| `unit` | What the numbers are: "INR crore", "USD million" or "%". |
| `labels` | One label for every year, the oldest first: "FY2017", "FY2018", ... |
| `series` | The lines or sets of columns. Each has its `name` (the name of the row in the table), its `slot` (its fixed place in the chart, 0 or 1; the colour follows it) and its `values`: one for every label, or `null` for a year without a number. |
| `note` | Where the numbers come from, and the name of the table they repeat. |

## 3. The flow, step by step

![Charts and PDF](images/22-report-pdf.png)

1. While a report is built, `build_report()` calls `report_chart_service.yearly_charts()` with the summary of the company. It gives the data of up to four charts (section 4).
2. The charts are put into the section "Financial performance" and saved with the report by `mark_done()`, as a part of its JSON.
3. Later the user calls `GET /reports/{id}/pdf`.
4. `get_report_pdf()` asks `report_service.get_report()` for the report of this organization. No report: 404.
5. `report_pdf_service.export_pdf()` looks at the status first. Only a report that is `done` and has content goes on; every other case is a 409 with its sentence.
6. `read_content()` reads the saved JSON in the shape the API sends (`ReportContent`). A report that was saved before charts existed has no `charts`: it gets empty lists.
7. `build_pdf()` walks through the report from the top to the bottom. For every section: its heading, its note, its text, its tables (`table_block()`), its charts (`chart_block()`).
8. `chart_block()` gives every chart to `chart_image_service.draw_chart()`, which draws a PNG picture in memory (section 5). A chart that cannot be drawn is left out.
9. The missing parts, the notes about the data, the sources and the disclosures follow, and every page gets its foot line.
10. The route sends the bytes of the file with the two headers of section 2.

## 4. The chart data

`YEARLY_CHARTS` in `report_chart_service.py` names the four charts:

| Chart | Kind | Series (the row of the yearly table) |
|---|---|---|
| Revenue | columns | Revenue |
| Net income | columns | Net income |
| Margins | lines | EBITDA margin, Net margin |
| Returns | lines | ROE, ROCE on reported profit |

**Why revenue and net income are two charts.** In one chart the net income would be a thin strip next to the revenue. A second scale on the same chart would fix that and mislead instead: the reader compares heights that do not compare. So each gets its own chart with its own scale, and no chart here has two scales.

The rules `yearly_charts()` follows:

| Rule | Why |
|---|---|
| The years run from the oldest to the newest. | A chart is read from left to right. The summary has the newest first. |
| An amount is shown in crore for rupees and in million for every other currency, rounded to two decimals, a half away from zero. | The same rule and the same rounding as the cells of the table, so the numbers are the same. |
| A percentage is shown as it is. | Nothing is divided or recalculated. |
| A year without a number stays `null`. | It is never turned into zero: a zero would be a claim about the company. |
| A series needs at least two years with a number (`MIN_POINTS`). | One column or one point is not a chart; the table shows that number already. |
| A chart without any series is left out. | For example "Returns" for a company whose equity is known for one year only. |
| A series keeps its `slot` when the other series of its chart is left out. | The colour follows the slot. So the net margin is orange in every report, with or without the EBITDA margin next to it. |
| The note names the origin and the table. | For example: `Calculated by this app from: Screener Excel (uploaded). The same numbers as in the table "Financial performance by year".` The origin is the same sentence the table has under it. |

## 5. The picture of a chart

`chart_image_service.draw_chart()` gets one chart as plain data and gives back a PNG picture, or nothing when there is nothing to draw. It uses matplotlib. It only draws: it never calculates or changes a number.

| Rule | How |
|---|---|
| One size for every chart | 3.5 × 2.35 inches at 220 dots per inch (770 × 517 dots). Two stand side by side on an A4 page and stay sharp in print. |
| One layout for every chart | The title, the unit and the legend stand above the plot; the plot has the same place in every picture (`PLOT_AREA`), so charts side by side line up. |
| The axis always holds zero | `axis_limits()`. The height of a column and the place of a line can be read honestly. |
| One axis | A chart has one scale. |
| A gap stays a gap | A year without a number gets no column, and a line is broken there. |
| A loss goes down | A negative value is drawn below the zero line. |
| Two colours in a fixed order | Blue `#257de0` for slot 0, orange `#f47230` for slot 1. The pair was checked with a program for readers who do not see colours well, and it passes. Orange is light on a white page (a contrast of 2.88 to 1), so colour is never the only sign: two lines always have a legend, and the numbers are in the table. |
| Few numbers on the chart | Only the newest value is written: above the last column, and at the end of every line. When two labels at the ends of two lines would touch, neither is written (`labels_fit()`). The exact numbers of all years are in the table. |
| Labels of the years | With more than six years a year is written short ("FY17"). When the labels would still touch, every second one is written, counted back from the newest. |
| Numbers on the axis | In full below 10,000 ("2,500"), short from there on ("10K", "1M"). |
| Thin marks | Lines of 1.5 points with dots, columns at most 18 points wide with rounded tops, a grid of thin grey lines that stays in the background. |
| One chart at a time | matplotlib is not made for many threads, and the server has several. A lock (`DRAW_LOCK`) lets one chart be drawn at a time. No window is opened: the picture is made in memory. |

`draw_chart()` gives nothing, and the PDF simply has no picture for that chart, when: no value is a number, the kind is not `columns` or `lines`, a series has another number of values than there are years, a series has a slot without a colour, or a chart of columns has more than one series.

The same chart gives the same picture every time, dot for dot.

## 6. The PDF

`report_pdf_service.build_pdf()` lays the report out on A4 pages with reportlab.

| Part | How it is laid out |
|---|---|
| Top | The name of the company, then "TICKER · Research report · Generated 2026-12-28 07:09 UTC" and "Built from: ..." (the level of the report). |
| Sections | In the order of the report. For each: the heading, its note, the text, the tables, the charts. |
| Tables | A table with more than five value columns is cut into parts ("part 1 of 2"), and the first column, the name of the row, is repeated in every part. Ten years become two parts of five. Numbers stand at the right edge of their column. When a table goes on to a new page, its heading row is repeated. A row that is taller than a page is cut and goes on on the next page. The note of the table stands under its last part. |
| Charts | Under the tables of their section, two in a row, under the small heading "Charts". Then their note, once, and one sentence written by us: "A year without a number is left empty in a chart. It is never drawn as zero." |
| After the sections | "Missing parts", "Notes about the data", "Sources", "Disclosures". A list that is empty gets no heading. |
| Sources | Every footnote with its number and its origin, and under it the source lines that were used. The marks `[1]`, `[2]` in the text point here. |
| Foot of every page | "Company (TICKER) · generated time" on the left, "Page N" on the right. A single page that gets separated from the rest still says whose report it is and when it was made. |
| The file itself | Its title is "Company (TICKER) - research report", its author "AI Financial Research". |

**The font.** The built-in fonts of a PDF know Western European letters only: a rupee sign (₹) or a long dash would be printed as a black box. The PDF uses DejaVu Sans, which knows many more signs. Its files come with matplotlib, so no font file is kept in this project.

**Nothing is left out to make it fit.** The PDF has no rule that shortens a text or drops a row. A long report has more pages.

## 7. What is saved

No new table and no new column. The chart data is a part of the JSON of the report (`reports.content`): every section has a list `charts`. The values are saved as text ("2611.59"), because a report is saved as JSON.

The PDF is **not** saved. It is laid out again for every request, from the saved report. Deleting a report ([report writer](report-writer.md#2-the-routes)) removes its content, and with it its charts; after that there is no PDF of it.

A report that was saved before this component existed has no `charts`. It is read as a report with empty lists, and its PDF has no pictures. Charts are not added to an old report afterwards: they would be numbers of today under a report of another day.

## 8. Connected to

| Direction | Component | What for |
|---|---|---|
| inside | [Report writer](report-writer.md) | The chart data is built while a report is built (`build_report()`), and saved with it. The PDF route stands next to the other report routes and uses the same rule for "whose report is it". |
| uses | [Summary](summary.md) | Through the report writer: the yearly numbers of the charts are the years of the summary, the ones the yearly table shows. |
| used by | the user | The PDF file. A web page can use the chart data of `GET /reports/{id}` to draw the charts itself. |

It does not use OpenAI, the web search, the market data, the search or the vector database. It reads one row of PostgreSQL: the saved report.

## 9. What it costs

Nothing: no LLM call, no embedding call, no web search and no market data request. The tests make the LLM and the market data fail on purpose after a report was built, and the PDF is still given.

| What | How much |
|---|---|
| Two libraries | matplotlib for the pictures, reportlab for the PDF. Both are free and open source. No outside service is called. |
| Time | The saved report of Jamna Auto (7 pages, no charts) took 0.4 seconds through the running server. A test report with two charts takes under one second. One chart takes about 0.2 seconds. |
| Size | 62 KB for the saved report without charts; 172 KB for the same report with four charts. |
| Daily limit | None. The limit of 20 reports a day counts new reports, and a PDF builds none. |

## 10. Safety

A report holds words of an LLM and words of uploaded files (a company name, the categories of a shareholding pattern, the lines of a source). None of them may change the page.

- **Every text is plain text.** reportlab reads marks like `<b>` or `<font size=40>` as commands. `paragraph()` turns every such sign into a plain letter first (`escape()`), so `<b>` is printed as the five signs it is. There is no place in the PDF service where a text of the report is used without it.
- **Signs that cannot be printed are taken out.** Control characters are removed before the text is laid out.
- **The name of the file is built from safe letters only.** Of the ticker only letters, digits, dots and dashes are kept (`pdf_file_name()`), so the name can never hold a path, a quote or a line break that would change the header of the answer.
- **One organization.** The report is asked for with the organization of the login token. A report of another organization is "not found", with the same words as a report that does not exist.
- **No shared cache.** `Cache-Control: private, no-store`.
- **Numbers, not code.** A chart is drawn from numbers and labels. The schema reads the saved values as numbers, and a saved report with something else in their place is not laid out at all ("cannot be shown as a PDF"). Nothing of a report is run as code.
- **No raw error.** A saved report in a wrong shape, or one that cannot be laid out, gives one plain sentence (409), not the text of an exception.
- **No cost to abuse.** Asking for a PDF many times calls no paid service.

## 11. Trying it

**With tests.** Four new test files with made-up reports, fake market data and a fake LLM (test data):

| File | Tests | What they look at |
|---|---|---|
| `backend/tests/test_report_chart_service.py` | 13 | The chart data: order, years, units, rounding, gaps, what is left out, the slot, the note, that every series is a row of the yearly table and that every chart can be drawn. |
| `backend/tests/test_chart_image_service.py` | 39 | The picture, by counting its dots: a column for every year with a number and none for a gap, heights in proportion, a loss below the zero line, narrow columns that stand apart, the colour of a slot, a line that joins only years with a number, where the written values stand and when they are left out, the legend, the title and the unit, the same picture twice, several threads at once, and everything that must give no picture. |
| `backend/tests/test_report_pdf_service.py` | 30 | The PDF, read back with a PDF reader: every part of the report in its order and none of them twice, a wide table in parts without a lost number, charts as pictures, an old report without charts, marks shown as plain text, control characters, the rupee sign, the foot line on every page, a cell longer than a page, several PDFs at once, the file name, and the reports that have no PDF. |
| `backend/tests/test_report_pdf_route.py` | 15 | The whole way through the API: ask for a report, get its PDF with the right headers; no login; another organization; a colleague of the same organization; waiting, failed and deleted reports; no LLM call and no market data request for a PDF; the charts of a built report against its yearly table. |

Then 118 small wrong changes were made to a copy of the code, one at a time: a gap turned into zero, the slot of a series lost, the axis without zero, a wide table not cut, marks in a text not made plain, the check of the organization dropped, the file sent with another header, and so on. 105 of them made a test fail at once. Thirteen did not:

- **Twelve showed what no test looked at.** Ten were in the picture: the value written at a newest year that has no number, the colour of columns in the second slot, values at the ends of two lines that run into each other, the legend (two cases), columns that fill their whole slot, the value above the newest column, the title, the unit, and the line between two dots. Two were in the PDF: a part of the report printed twice, and a report that is not done but has something saved in it. Eight new tests of the picture, one more check in the test of the whole PDF and four more cases of reports without a PDF were added for them, and all twelve are caught now.
- **One changes nothing.** A table of exactly five value columns comes out as one part on both roads through `column_parts()`, so no test can tell that change apart.

One thing a test cannot prove: the two locks (one chart at a time, the fonts registered once). The tests draw charts and build PDFs in several threads and compare every result with the one made alone, and they pass; that shows no mix-up in those runs, not that one can never happen.

The whole test suite of the backend passes (1788 tests).

**With real numbers, for a look** (1 January 2027, free). The yearly numbers of Jamna Auto Industries (ten years, rupees) and of Infosys (ten years, US dollars) were taken from the app's own summary, and their four charts each were drawn and looked at: the columns, the lines, a line that starts one year later because its first year has no number (the ROCE of Jamna Auto), the legend and the labels. The pictures showed two things that were then changed: the axis said "0K" for zero, and the labels of ten years ran into each other under a chart of lines. Then a PDF was laid out from a copy of the saved report of Jamna Auto with those charts added to the copy (8 pages), and its pages were looked at. Nothing was saved.

**Through the running server** (1 January 2027, free: the route asks no LLM). With a real login:

| What was tried | Result |
|---|---|
| `GET /reports/1/pdf` for the saved report of Jamna Auto (built on 28 December 2026, before charts existed) | 200, `application/pdf`, the name `report-JAMNAAUTO.NS-2026-12-28.pdf`, `private, no-store`, 62 KB in 0.4 seconds. 7 pages and no picture. Every section title, every table title, every source and every disclosure of the report was found in the text of the PDF (25 of 25). |
| The same without a login, and with a wrong token | 401 both times. |
| `GET /reports/1` | 200. Every section has `charts: []`: the old report is read without an error. |
| `GET /reports/999999/pdf` | 404, "Report not found". |

Not proven by this: **no new report has been built by the real LLM since the charts were added** (that is a paid run), so a report with charts went through the server only in the tests, with test data. The PDF of the saved report was then downloaded by hand through Swagger (1 January 2027). A report with charts has not been opened by hand yet, and no PDF was printed.

## 12. Known limits

- **Four charts, of the yearly numbers only.** The peer comparison, the estimates and the shareholding pattern have no chart.
- **A report saved before this component has no charts.** Asking for a new report of the company gives one with charts.
- **A chart shows what the table shows**, rounded to two decimals in crore or million. It is a second look at the same numbers, not a new analysis.
- **Two colours.** A chart with a third series is not drawn. A chart of columns has one series.
- **Printed in black and white, the two lines of a chart are hard to tell apart.** They differ in colour only; the legend names them, and the table has the numbers.
- **Only the newest value is written on a chart**, and at the ends of two lines none when the two would touch.
- **The picture is for the PDF.** A web page needs its own drawing of the same data; there is none yet.
- **Letters DejaVu Sans does not know** (for example Devanagari, Chinese) are not printed rightly. The names and texts of the reports so far are in Latin letters.
- **The PDF is not made for a screen reader.** It has no reading order marks, and a chart has no text that describes it. The numbers of every chart are in the table above it, as text.
- **The PDF is laid out again for every request** and not kept. One chart is drawn at a time, so many requests at once wait for each other.
- **There is no limit on how often a PDF may be asked for.** It costs no money, but every request is work for the server (about half a second for a report).
- **No table of contents, no "page N of M", no logo.**
- **The times are in UTC**, as in the report.
- A saved report that is not in the shape of a report gives "The saved report cannot be shown as a PDF". The app does not try to repair it.

## 13. Where to change what

| I want to... | Open |
|---|---|
| Add a chart, or change which rows a chart shows | `YEARLY_CHARTS` in `backend/app/services/report_chart_service.py` (a new chart of another section: `build_report()` in `report_service.py`, where `charts` is filled) |
| Change how many years a series needs | `MIN_POINTS` in the same file |
| Change the unit of the amounts | `money_unit()` in the same file (and `show()` in `report_material_service.py`, so the table stays the same) |
| Change the fields of a chart in the API | `ReportChartInfo`, `ReportChartSeriesInfo` in `backend/app/schemas/report.py` |
| Change the colours, or add a third one | `SERIES_COLOURS` in `backend/app/services/chart_image_service.py` (check a new colour for readers who do not see colours well) |
| Change the size or the sharpness of a picture | `WIDTH_INCHES`, `HEIGHT_INCHES`, `DPI`, `PLOT_AREA` in the same file |
| Change the thickness of lines, dots and columns | `LINE_WIDTH`, `MARKER_SIZE`, `COLUMN_MAX_WIDTH`, `COLUMN_SHARE`, `COLUMN_RADIUS` in the same file |
| Change which values are written on a chart | `draw_columns()`, `draw_lines()`, `labels_fit()`, `value_label()` in the same file |
| Change the labels of the years or the numbers on the axis | `axis_labels()`, `MAX_LONG_LABELS`, `axis_number()` in the same file |
| Change the margins of the page | `MARGIN`, `BOTTOM_MARGIN` in `backend/app/services/report_pdf_service.py` |
| Change how many columns of a table stand side by side | `MAX_VALUE_COLUMNS`, `FIRST_COLUMN_SHARE` in the same file |
| Change how many charts stand in a row | `CHARTS_PER_ROW`, `CHART_GAP` in the same file |
| Change the sizes of the text | the styles `TITLE`, `HEADING`, `BODY`, `SMALL`, `CELL` in the same file |
| Change the order of the parts of the PDF, or the foot line | `build_pdf()` in the same file |
| Change the font | `FONT_FOLDER`, `register_fonts()` in the same file |
| Change the name of the file | `pdf_file_name()` in the same file |
| Change the sentences for a report without a PDF | `export_pdf()` in the same file |
| Change the status codes or the headers | `get_report_pdf()` in `backend/app/api/reports.py` |
