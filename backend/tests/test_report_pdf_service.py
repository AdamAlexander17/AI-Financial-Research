# Tests for turning a saved report into a PDF file.
# The reports here are small made-up ones (test data). The PDF is read back with pypdf,
# so a test sees what a reader would see: the words on the pages and the pictures.
# No database, no network, no LLM.
import copy
import threading
from datetime import datetime, timezone
from io import BytesIO

import pytest
from pypdf import PdfReader
from reportlab.platypus.doctemplate import LayoutError

from app.models.report import (
    STATUS_DELETED,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    SavedReport,
)
from app.services import report_pdf_service
from app.services.report_pdf_service import ReportNotReadyError

YEARS = list(range(2017, 2027))
CHART_NOTE = (
    'Calculated by this app from: Test data. '
    'The same numbers as in the table "Financial performance by year".'
)


# 1. A made-up yearly table with ten years: too wide for one page
def yearly_table() -> dict:
    return {
        "title": "Financial performance by year",
        "columns": ["Item"] + [f"FY{year} (year ended {year}-03-31)" for year in YEARS],
        "rows": [
            ["Revenue"] + [f"{year - 1000}.50 crore" for year in YEARS],
            ["Net margin"] + [f"{year - 2010}.25%" for year in YEARS],
        ],
        "note": "Calculated by this app from: Test data. Money amounts are in INR.",
    }


# 2. Two made-up charts: columns and lines
def sample_charts() -> list[dict]:
    labels = [f"FY{year}" for year in YEARS]
    return [
        {
            "key": "revenue", "title": "Revenue", "kind": "columns", "unit": "INR crore",
            "labels": labels, "note": CHART_NOTE,
            "series": [
                {"name": "Revenue", "slot": 0, "values": [f"{year - 1000}.50" for year in YEARS]},
            ],
        },
        {
            "key": "margins", "title": "Margins", "kind": "lines", "unit": "%",
            "labels": labels, "note": CHART_NOTE,
            "series": [
                {"name": "EBITDA margin", "slot": 0, "values": [f"{year - 2005}.00" for year in YEARS]},
                {"name": "Net margin", "slot": 1, "values": [f"{year - 2010}.25" for year in YEARS]},
            ],
        },
    ]


# 3. A made-up saved report (test data), in the shape report_to_dict saves
def sample_content() -> dict:
    return {
        "ticker": "SAMPLE.NS",
        "company_name": "Sample Company Limited (test data)",
        "generated_at": "2026-12-28T07:09:00+00:00",
        "level": "Market data only",
        "sections": [
            {
                "key": "summary",
                "title": "Summary",
                "text": "Revenue rose to 1,016.50 crore [1].\n\nThe second paragraph is about peers [2].",
                "tables": [
                    {
                        "title": "Key data",
                        "columns": ["Item", "Value"],
                        "rows": [
                            ["Company", "Sample Company Limited (SAMPLE.NS)"],
                            ["Share price on 2026-12-28", "114.32"],
                        ],
                        "note": "Source: Test data, fetched at 2026-12-28 07:09 UTC.",
                    }
                ],
                "removed_paragraphs": 0,
                "note": "",
                "charts": [],
            },
            {
                "key": "financials",
                "title": "Financial performance",
                "text": "Net margin stood at 16.25% in FY2026 [1].",
                "tables": [yearly_table()],
                "removed_paragraphs": 0,
                "note": "What the reader must know about this section (test data).",
                "charts": sample_charts(),
            },
        ],
        "footnotes": [
            {
                "number": 1,
                "origin": "Calculated by this app from: Test data",
                "lines": ["Revenue, FY2026 (year ended 2026-03-31): 1,016.50 crore"],
            },
            {
                "number": 2,
                "origin": "Peer table of this app",
                "lines": ["Peer median of the net margin: 9.08%"],
            },
        ],
        "missing": ["The business overview is missing: no annual report was uploaded."],
        "notes": ["The two sources count debt differently (test data)."],
        "disclosures": [
            "This report was produced by software. It is not investment advice.",
            "Market data can be late, incomplete or wrong.",
        ],
        "rewrites": 0,
    }


# 4. Helpers: build the PDF and read it back
def build(content: dict) -> bytes:
    return report_pdf_service.build_pdf(report_pdf_service.read_content(content))


#    all words of the PDF in reading order; line breaks and double spaces are flattened,
#    because a sentence may be wrapped anywhere
def words_of(data: bytes) -> str:
    reader = PdfReader(BytesIO(data))
    text = " ".join(page.extract_text() for page in reader.pages)
    return " ".join(text.split())


def count_pictures(data: bytes) -> int:
    reader = PdfReader(BytesIO(data))
    return sum(len(page.images) for page in reader.pages)


def count_pages(data: bytes) -> int:
    return len(PdfReader(BytesIO(data)).pages)


# 5. The PDF holds the whole report, in the order of the report
def test_the_pdf_holds_the_whole_report():
    data = build(sample_content())

    assert data[:5] == b"%PDF-"
    text = words_of(data)
    wanted = [
        "Sample Company Limited (test data)",
        "SAMPLE.NS · Research report · Generated 2026-12-28 07:09 UTC",
        "Built from: Market data only",
        "Summary",
        "Revenue rose to 1,016.50 crore [1].",
        "The second paragraph is about peers [2].",
        "Key data",
        "Share price on 2026-12-28",
        "114.32",
        "Source: Test data, fetched at 2026-12-28 07:09 UTC.",
        "Financial performance",
        "What the reader must know about this section (test data).",
        "Net margin stood at 16.25% in FY2026 [1].",
        "Missing parts",
        "The business overview is missing: no annual report was uploaded.",
        "Notes about the data",
        "The two sources count debt differently (test data).",
        "Sources",
        "[1] Calculated by this app from: Test data",
        "Revenue, FY2026 (year ended 2026-03-31): 1,016.50 crore",
        "[2] Peer table of this app",
        "Disclosures",
        "This report was produced by software. It is not investment advice.",
        "Market data can be late, incomplete or wrong.",
    ]
    place = 0
    for phrase in wanted:
        found = text.find(phrase, place)
        assert found >= 0, f"not found, or not in this order: {phrase}"
        place = found

    # nothing of the report is printed twice
    once = [
        "Built from: Market data only",
        "Revenue rose to 1,016.50 crore [1].",
        "Key data",
        "What the reader must know about this section (test data).",
        "Missing parts",
        "The business overview is missing: no annual report was uploaded.",
        "Notes about the data",
        "[1] Calculated by this app from: Test data",
        "[2] Peer table of this app",
        "Disclosures",
        "This report was produced by software. It is not investment advice.",
        "Market data can be late, incomplete or wrong.",
    ]
    for phrase in once:
        assert text.count(phrase) == 1, f"printed {text.count(phrase)} times: {phrase}"


# 6. A table with ten years is cut into two parts, and no year and no number is lost
def test_a_wide_table_is_cut_into_parts():
    text = words_of(build(sample_content()))

    assert "Financial performance by year (part 1 of 2)" in text
    assert "Financial performance by year (part 2 of 2)" in text
    for year in YEARS:
        assert f"FY{year} (year ended {year}-03-31)" in text
        assert f"{year - 1000}.50 crore" in text
        assert f"{year - 2010}.25%" in text
    # the name of the row is repeated in every part: once in each part of the table,
    # and once in the sentence of the section
    assert text.count("Net margin") == 3
    # the note stands once, under the last part
    assert text.count("Money amounts are in INR.") == 1
    # a narrow table is not cut
    assert "Key data (part" not in text


# 7. How the columns are cut: the first column is the name of the row
def test_column_parts():
    parts = report_pdf_service.column_parts

    assert parts(2) == [(1, 2)]
    assert parts(6) == [(1, 6)]
    assert parts(7) == [(1, 6), (6, 7)]
    assert parts(11) == [(1, 6), (6, 11)]
    assert parts(12) == [(1, 6), (6, 11), (11, 12)]
    # a table of one column has no value column
    assert parts(1) == [(1, 1)]
    # every value column is in one part, and only in one
    for columns in range(2, 30):
        seen = []
        for start, end in parts(columns):
            assert end - start <= report_pdf_service.MAX_VALUE_COLUMNS
            seen += list(range(start, end))
        assert seen == list(range(1, columns))


# 8. Every chart of the report is a picture in the PDF, with its note written once
def test_the_charts_are_pictures_in_the_pdf():
    data = build(sample_content())

    assert count_pictures(data) == 2
    text = words_of(data)
    assert "Charts" in text
    assert text.count("The same numbers as in the table") == 1
    assert report_pdf_service.CHART_RULE in text


# 9. A report saved before charts existed has no "charts" at all: its PDF has no pictures
def test_an_old_report_without_charts_still_gives_a_pdf():
    content = sample_content()
    for section in content["sections"]:
        del section["charts"]
        del section["note"]

    data = build(content)

    assert count_pictures(data) == 0
    text = words_of(data)
    assert "Charts" not in text
    assert "Financial performance by year (part 1 of 2)" in text


# 10. A chart that cannot be drawn is left out; the other charts stay
def test_a_chart_that_cannot_be_drawn_is_left_out():
    content = sample_content()
    content["sections"][1]["charts"][0]["kind"] = "pie"
    assert count_pictures(build(content)) == 1

    # no chart left: no heading "Charts" and no sentence about charts
    content["sections"][1]["charts"][1]["kind"] = "pie"
    data = build(content)
    assert count_pictures(data) == 0
    assert "Charts" not in words_of(data)
    assert report_pdf_service.CHART_RULE not in words_of(data)


# 11. An odd number of charts: the last one stands alone in its row
def test_three_charts_are_all_there():
    content = sample_content()
    # a third chart with its own name and numbers
    # (a PDF keeps two pictures that are exactly the same only once)
    third = copy.deepcopy(content["sections"][1]["charts"][0])
    third["key"] = "net_income"
    third["title"] = "Net income"
    third["series"][0]["name"] = "Net income"
    third["series"][0]["values"] = [f"{year - 1900}.75" for year in YEARS]
    content["sections"][1]["charts"].append(third)

    assert count_pictures(build(content)) == 3


# 12. Words that look like commands for the page are shown as plain words.
#     A report holds words of an LLM and of uploaded files: none of them may change the page.
def test_marks_in_a_text_are_shown_as_plain_text():
    marks = "<b>bold</b> & 5 < 6 <font size=40>big</font> </para> <img src='x'/>"
    content = sample_content()
    content["company_name"] = f"Company {marks}"
    content["sections"][0]["text"] = f"Text {marks}"
    content["sections"][0]["title"] = f"Heading {marks}"
    content["sections"][0]["tables"][0]["title"] = f"Table {marks}"
    content["sections"][0]["tables"][0]["rows"][0][1] = f"Cell {marks}"
    content["sections"][0]["tables"][0]["note"] = f"Note {marks}"
    content["sections"][1]["charts"][0]["note"] = f"Chart note {marks}"
    content["footnotes"][0]["origin"] = f"Origin {marks}"
    content["footnotes"][0]["lines"] = [f"Line {marks}"]
    content["missing"] = [f"Missing {marks}"]
    content["notes"] = [f"Data note {marks}"]
    content["disclosures"] = [f"Disclosure {marks}"]

    text = words_of(build(content))

    for start in [
        "Company", "Text", "Heading", "Table", "Cell", "Note", "Chart note",
        "Origin", "Line", "Missing", "Data note", "Disclosure",
    ]:
        assert f"{start} <b>bold</b> & 5 < 6 <font size=40>big</font> </para>" in text


# 13. Signs that cannot be printed are taken out, and the PDF is still built
def test_control_characters_are_taken_out():
    content = sample_content()
    content["sections"][0]["text"] = "one\x00two\x07three\x1bfour\ttab"

    assert "onetwothreefour tab" in words_of(build(content))


# 14. Signs outside Western European letters are printed: the rupee sign, a long dash,
#     a curly apostrophe
def test_signs_outside_latin_letters_are_printed():
    content = sample_content()
    content["sections"][0]["text"] = "It costs ₹ 100 — the company’s price."

    assert "It costs ₹ 100 — the company’s price." in words_of(build(content))


# 15. An empty list gets no heading
def test_an_empty_list_gets_no_heading():
    content = sample_content()
    content["missing"] = []
    content["notes"] = []
    content["footnotes"] = []
    content["disclosures"] = []

    text = words_of(build(content))

    assert "Missing parts" not in text
    assert "Notes about the data" not in text
    assert "Sources" not in text
    assert "Disclosures" not in text
    assert "Financial performance" in text


# 16. A section without text, a table with a short row, a table with one column and
#     a table without rows do not stop the PDF
def test_odd_tables_and_empty_sections_are_laid_out():
    content = sample_content()
    content["sections"][0]["text"] = ""
    tables = content["sections"][0]["tables"]
    tables[0]["rows"].append(["A row with one cell"])
    tables.append({"title": "One column", "columns": ["Only"], "rows": [["alone"]], "note": ""})
    tables.append({"title": "No rows", "columns": ["Item", "Value"], "rows": [], "note": ""})

    text = words_of(build(content))

    assert "A row with one cell" in text
    assert "One column" in text
    assert "alone" in text
    assert "No rows" in text


# 17. Every page has the line at its foot: whose report, when it was made, the page number
def test_every_page_has_its_foot_line():
    content = sample_content()
    content["footnotes"][0]["lines"] = [f"Source line number {number} (test data)" for number in range(400)]

    data = build(content)
    reader = PdfReader(BytesIO(data))

    assert len(reader.pages) >= 3
    for number, page in enumerate(reader.pages, start=1):
        text = " ".join(page.extract_text().split())
        assert f"Page {number}" in text
        assert "Sample Company Limited (test data) (SAMPLE.NS) · generated 2026-12-28 07:09 UTC" in text
    # no source line was lost on the way over the pages
    words = words_of(data)
    assert "Source line number 0 (test data)" in words
    assert "Source line number 399 (test data)" in words


# 18. The file says what it is: its title names the company
def test_the_pdf_names_the_company_in_its_title():
    reader = PdfReader(BytesIO(build(sample_content())))

    assert reader.metadata.title == "Sample Company Limited (test data) (SAMPLE.NS) - research report"
    assert reader.metadata.author == "AI Financial Research"


# 19. A long text: an empty line starts a new paragraph, a single line break does not
def test_paragraphs():
    parts = report_pdf_service.paragraphs("first line\nsecond line\n\nnew paragraph\n \n\nthird", report_pdf_service.BODY)

    assert len(parts) == 3
    assert report_pdf_service.paragraphs("", report_pdf_service.BODY) == []
    assert report_pdf_service.paragraphs("  \n\n  ", report_pdf_service.BODY) == []


# 20. The name of the file: the ticker and the day, and nothing that could be a path
def test_pdf_file_name():
    name = report_pdf_service.pdf_file_name
    day = datetime(2026, 12, 28, 7, 9, tzinfo=timezone.utc)

    assert name("JAMNAAUTO.NS", day) == "report-JAMNAAUTO.NS-2026-12-28.pdf"
    assert name("M&M.NS", day) == "report-MM.NS-2026-12-28.pdf"
    assert name('../..\\evil"\r\nX: y', day) == "report-....evilXy-2026-12-28.pdf"
    assert name("", day) == "report-company-2026-12-28.pdf"
    assert name("***", day) == "report-company-2026-12-28.pdf"


# 21. Only a finished report has a PDF. The reason is written for the user.
@pytest.mark.parametrize(
    "status, content, message",
    [
        (STATUS_PENDING, None, "The report is not ready yet"),
        (STATUS_RUNNING, None, "The report is not ready yet"),
        (STATUS_FAILED, None, "The report could not be built, so there is no PDF of it"),
        # the status decides, not what is saved: a report that is not done has no PDF
        (STATUS_PENDING, sample_content(), "The report is not ready yet"),
        (STATUS_RUNNING, sample_content(), "The report is not ready yet"),
        (STATUS_DELETED, sample_content(), "The report is not ready yet"),
        (STATUS_FAILED, sample_content(), "The report could not be built, so there is no PDF of it"),
        # finished, but nothing was saved
        (STATUS_DONE, None, "The report is not ready yet"),
        (STATUS_DONE, {}, "The report is not ready yet"),
        # saved, but it is not a report
        (STATUS_DONE, {"ticker": "SAMPLE.NS"}, "The saved report cannot be shown as a PDF"),
    ],
)
def test_a_report_that_is_not_finished_has_no_pdf(status, content, message):
    saved = SavedReport(status=status, content=content)

    with pytest.raises(ReportNotReadyError) as error:
        report_pdf_service.export_pdf(saved)

    assert str(error.value) == message


# 22. A finished report gives the name of the file and the file
def test_a_finished_report_gives_its_pdf():
    saved = SavedReport(status=STATUS_DONE, content=sample_content())

    file_name, data = report_pdf_service.export_pdf(saved)

    assert file_name == "report-SAMPLE.NS-2026-12-28.pdf"
    assert data[:5] == b"%PDF-"
    assert count_pictures(data) == 2
    # the saved report itself was not changed
    assert saved.content == sample_content()


# 23. A cell that is longer than a whole page is cut over the pages, and no word is lost
def test_a_cell_longer_than_a_page_is_printed_in_full():
    content = sample_content()
    content["sections"][0]["tables"][0]["rows"][0][1] = "longword " * 6000

    data = build(content)

    assert count_pages(data) >= 5
    assert words_of(data).count("longword") == 6000


# 24. Several PDFs built at the same time: every one is whole
def test_pdfs_built_at_the_same_time_are_whole():
    alone = words_of(build(sample_content()))
    results = []

    def work():
        results.append(words_of(build(sample_content())))

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [alone] * 4


# 25. A report that fits on no page gives the plain sentence, not a raw error
def test_a_report_that_cannot_be_laid_out_is_said_plainly(monkeypatch):
    def too_large(report):
        raise LayoutError("A piece is too large for a page (test data)")

    monkeypatch.setattr(report_pdf_service, "build_pdf", too_large)
    saved = SavedReport(status=STATUS_DONE, content=sample_content())

    with pytest.raises(ReportNotReadyError) as error:
        report_pdf_service.export_pdf(saved)

    assert str(error.value) == "The saved report cannot be shown as a PDF"
