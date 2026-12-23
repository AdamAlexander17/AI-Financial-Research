# Tests for the PDF reader. Sample files only, built in memory: no real document.
from collections import Counter

import pytest

from app.services import pdf_layout_service, pdf_service
from app.services.ocr_service import OcrError
from app.services.pdf_service import PdfError


# 1. Helper: build a small but real PDF (test data).
#    One list entry = one page. A page is one line of text, or a list of lines.
#    A line is text, or a list of cells that are drawn next to each other (a table row).
def make_pdf(page_texts):
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    font_number = 3
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    page_numbers = []
    for page in page_texts:
        lines = [page] if isinstance(page, str) else page
        parts = []
        for line_index, line in enumerate(lines):
            cells = [line] if isinstance(line, str) else line
            for cell_index, cell in enumerate(cells):
                x = 72 + cell_index * 150
                y = 720 - line_index * 16
                parts.append(f"BT /F1 10 Tf {x} {y} Td ({cell}) Tj ET")
        stream = "\n".join(parts)
        content_number = len(objects) + 1
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        page_number = len(objects) + 1
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_number} 0 R "
            f"/Resources << /Font << /F1 {font_number} 0 R >> >> >>"
        )
        page_numbers.append(page_number)

    kids = " ".join(f"{number} 0 R" for number in page_numbers)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_numbers)} >>"

    output = "%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n{body}\nendobj\n"
    xref_start = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n"
    output += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF"
    return output.encode("latin-1")


LONG_TEXT = "Sample annual report text. " * 10


# 2. Every page comes back with its page number and its text
def test_read_pdf():
    pages = pdf_service.read_pdf(make_pdf([LONG_TEXT, "Revenue was 1000 in the sample year"]))

    assert len(pages) == 2
    assert pages[0].page_number == 1
    assert "Sample annual report text" in pages[0].text
    assert pages[1].page_number == 2
    assert "Revenue was 1000" in pages[1].text


# 3. Files that are not usable PDFs are refused with a clear message
def test_bad_files():
    with pytest.raises(PdfError, match="empty"):
        pdf_service.read_pdf(b"")
    with pytest.raises(PdfError, match="not a PDF"):
        pdf_service.read_pdf(b"This is a text file, not a PDF")
    with pytest.raises(PdfError, match="could not be read"):
        pdf_service.read_pdf(b"%PDF-1.4\nthis is broken")


# 4. A file that is too large is refused before it is opened
def test_file_too_large(monkeypatch):
    monkeypatch.setattr(pdf_service, "MAX_FILE_BYTES", 10)

    with pytest.raises(PdfError, match="larger"):
        pdf_service.read_pdf(make_pdf([LONG_TEXT]))


# 5. Too many pages
def test_too_many_pages(monkeypatch):
    monkeypatch.setattr(pdf_service, "MAX_PAGES", 2)

    with pytest.raises(PdfError, match="more than 2 pages"):
        pdf_service.read_pdf(make_pdf([LONG_TEXT, LONG_TEXT, LONG_TEXT]))


# 6. A PDF with almost no text (for example a scan) is refused
def test_no_readable_text():
    with pytest.raises(PdfError, match="no readable text"):
        pdf_service.read_pdf(make_pdf(["Hi"]))

# 7. Helper: one page of a sample report with a header, a body and a footer (test data)
def report_page(body_lines, printed_page):
    header = "Sample Company Limited (test data) - Annual Report 2025-26"
    footer = f"Sample Company Limited - Page {printed_page}"
    return [header] + body_lines + [footer]


TABLE_ROWS = [
    ["Particulars", "31 March 2026", "31 March 2025"],
    ["Inventories", "3,105.60", "2,740.85"],
    ["Trade receivables", "1,480.20", "1,215.45"],
    ["Borrowings", "125.00", "980.50"],
    ["Deferred tax", "(549.70)", "156.65"],
    ["Total equity", "11,468.90", "9,912.35"],
]


# 8. A table page keeps every number next to its row name, with clear columns
def test_table_page():
    pages = pdf_service.read_pdf(make_pdf([LONG_TEXT, TABLE_ROWS]))

    assert pages[0].has_table is False
    assert pages[1].has_table is True
    assert "Inventories | 3,105.60 | 2,740.85" in pages[1].text
    assert "Particulars | 31 March 2026 | 31 March 2025" in pages[1].text


# 9. Headers and footers are removed, and the printed page number is read from the footer
def test_headers_footers_and_printed_page():
    pdf = make_pdf(
        [
            report_page([LONG_TEXT, "Steel prices are a key risk"], 45),
            report_page(TABLE_ROWS, 46),
            report_page([LONG_TEXT, "Contingent liabilities are 214.60"], 47),
        ]
    )

    pages = pdf_service.read_pdf(pdf)

    assert [page.page_number for page in pages] == [1, 2, 3]
    assert [page.printed_page for page in pages] == ["45", "46", "47"]
    for page in pages:
        assert "Annual Report 2025-26" not in page.text
        assert "Page 4" not in page.text
    assert "Steel prices are a key risk" in pages[0].text
    assert "Inventories | 3,105.60 | 2,740.85" in pages[1].text
    assert "Contingent liabilities are 214.60" in pages[2].text


# 10. A year that repeats in a header is not taken as a page number
def test_no_printed_page_without_a_page_number():
    header = "Sample Company Limited (test data) - Annual Report 2025-26"
    pdf = make_pdf([[header, LONG_TEXT], [header, LONG_TEXT], [header, LONG_TEXT]])

    pages = pdf_service.read_pdf(pdf)

    assert [page.printed_page for page in pages] == [None, None, None]
    assert "Annual Report" not in pages[0].text


# 11. Text that repeats in the middle of a page is not a header and stays
def test_repeated_body_text_is_kept():
    middle = "The same sentence in the middle of every page"
    page = ["First line", "Second line", "Third line", middle, LONG_TEXT, "Line", "Last"]
    pages = pdf_service.read_pdf(make_pdf([page, page, page]))

    assert middle in pages[0].text


# 12. Pages without text are reported, so the user knows what could not be searched
def test_empty_page_numbers():
    pages = pdf_service.read_pdf(make_pdf([LONG_TEXT, "", LONG_TEXT, "x"]))

    assert pdf_service.empty_page_numbers(pages) == [2, 4]


# 13. A sentence with numbers in it is not a table row; a row that ends with two values is
def test_is_number_row():
    assert pdf_service.is_number_row("Inventories 8 3,105.60 2,740.85") is True
    assert pdf_service.is_number_row("Deferred tax charge 9 (549.70) 156.65") is True
    assert pdf_service.is_number_row("Assets held for sale 8(a) - 212.43") is True
    assert pdf_service.is_number_row("Revenue grew 13% to Rs. 2,612 crore in FY 2025-26") is False
    assert pdf_service.is_number_row("Particulars 31 March 2026 31 March 2025") is False


# 14. Columns are added to the rows; a line that layout mode does not have stays unchanged
def test_add_columns():
    plain = "Sample note (test data)\nInventories 10 3,105.60 2,740.85\nOnly in plain 1 2"
    layout = "Inventories        10      3,105.60     2,740.85\n(i)   Loans    6    241.70"

    text, changed = pdf_service.add_columns(plain, layout)

    assert changed == 1
    assert text.splitlines() == [
        "Sample note (test data)",
        "Inventories | 10 | 3,105.60 | 2,740.85",
        "Only in plain 1 2",
    ]


# 15. A list marker like "(ii)" stays with its row name
def test_split_cells():
    cells = pdf_service.split_cells("(ii)   Trade receivables    11    7,903.91")

    assert cells == ["(ii) Trade receivables", "11", "7,903.91"]


# 16. A title that plain mode put at the end is moved to the top; nothing is lost
def test_move_title_to_top():
    lines = ["Particulars 2026 2025", "Inventories | 10 | 20", "as at 2026", "Sample Balance Sheet", "as at 2026"]
    layout = "Sample Balance Sheet\nas at 2026\nParticulars     2026\n2025\nInventories   10   20"

    moved = pdf_service.move_title_to_top(lines, layout)

    assert moved == ["Sample Balance Sheet", "as at 2026", "Particulars 2026 2025", "Inventories | 10 | 20", "as at 2026"]


# 17. A page whose title is already at the top is not changed
def test_title_already_at_top():
    lines = ["Sample Balance Sheet", "Inventories | 10 | 20"]

    assert pdf_service.move_title_to_top(lines, "Sample Balance Sheet\nInventories   10   20") == lines


# 18. Two footers under each other are both removed (the report name above the page number)
def test_stacked_footers():
    def page(body, printed_page):
        return [
            body,
            f"Details of {body}",
            LONG_TEXT,
            f"Closing of {body}",
            f"End of {body}",
            "Sample Company Limited",
            "Annual Report 2025-26",
            str(printed_page),
            "Sample Overview",
        ]

    pages = pdf_service.read_pdf(make_pdf([page("First body", 45), page("Second body", 46), page("Third body", 47)]))

    assert [p.printed_page for p in pages] == ["45", "46", "47"]
    assert "Annual Report" not in pages[0].text
    assert "Sample Company Limited" not in pages[0].text
    assert pages[0].text.splitlines()[0] == "First body"
    assert pages[0].text.splitlines()[-1] == "End of First body"
    assert "Sample annual report text" in pages[0].text


# 19. Real text is safe: at most four header and footer lines are taken out of a page
def test_removal_limit():
    page = ["One", "Two", "Three", "Four", "Five", "Six", LONG_TEXT]
    pages = pdf_service.read_pdf(make_pdf([page, page, page]))

    assert len(pages[0].text.splitlines()) == 3


# 20. A heading printed on two lines gets its columns when the joined text is the plain line
def test_two_line_heading():
    plain = "Particulars Notes As at March 2026 As at March 2025\nInventories 10 20.50 30.50"
    layout = "Particulars    Notes    As at    As at\n   March 2026    March 2025\nInventories   10   20.50   30.50"

    text, changed = pdf_service.add_columns(plain, layout)

    assert text.splitlines()[0] == "Particulars | Notes | As at March 2026 | As at March 2025"


# 21. A title that is already above the table stays where it is
def test_title_above_table_is_not_moved():
    lines = ["Notes to the sample statements", "3. Sample property", "Opening amount | 24.67 | 24.67"]
    layout = "3. Sample property\nOpening amount    24.67    24.67"

    assert pdf_service.move_title_to_top(lines, layout) == lines


# 22. The rupee symbol: the letter is replaced when the page has it exactly as often as the font drew it
def test_fix_rupee_symbol():
    glyphs = Counter({"H": 2})

    text = pdf_service.fix_rupee_symbol("Paid H 250.82 lakhs and H1 per share to Hari", glyphs)

    assert text == "Paid Rs. 250.82 lakhs and Rs.1 per share to Hari"


# 23. The rupee symbol: when the count does not fit, nothing is changed
def test_fix_rupee_symbol_unsure():
    text = "Mr. H Sample paid H 250.82 lakhs"

    assert pdf_service.fix_rupee_symbol(text, Counter({"H": 1})) == text
    assert pdf_service.fix_rupee_symbol(text, Counter()) == text


# 24. A heading in one piece gets its columns from the rows under it
def test_add_heading_columns():
    text = "Particulars As at March 2026 As at March 2025\nGross amount\nOpening amount | 24.67 | 24.67"

    lines = pdf_service.add_heading_columns(text).splitlines()

    assert lines[0] == "Particulars | As at March 2026 | As at March 2025"
    assert lines[1] == "Gross amount"


# 25. A normal sentence above a row is not cut into columns
def test_sentence_is_not_a_heading():
    text = "Total of the profit of the year\nSample profit | 24.67 | 24.67"

    assert pdf_service.add_heading_columns(text) == text


# 26. A scanned page (a picture, no text) is read by OCR and marked as such
def test_scanned_page_is_read_by_ocr(monkeypatch):
    asked = []

    def fake_read_pages(data, page_numbers):
        asked.extend(page_numbers)
        return {number: "Scanned sample text (test data). " * 10 for number in page_numbers}

    monkeypatch.setattr(pdf_service.ocr_service, "is_available", lambda: True)
    monkeypatch.setattr(pdf_service.ocr_service, "read_pages", fake_read_pages)
    monkeypatch.setattr(pdf_service, "has_picture", lambda page: True)

    pages = pdf_service.read_pdf(make_pdf([LONG_TEXT, ""]))

    assert asked == [2]
    assert pages[0].from_ocr is False
    assert pages[1].from_ocr is True
    assert "Scanned sample text" in pages[1].text
    assert pdf_service.empty_page_numbers(pages) == []


# 27. No more than MAX_OCR_PAGES scanned pages are read; the others stay empty
def test_ocr_page_limit(monkeypatch):
    monkeypatch.setattr(pdf_service, "MAX_OCR_PAGES", 1)
    monkeypatch.setattr(pdf_service.ocr_service, "is_available", lambda: True)
    monkeypatch.setattr(
        pdf_service.ocr_service, "read_pages", lambda data, numbers: {number: LONG_TEXT for number in numbers}
    )
    monkeypatch.setattr(pdf_service, "has_picture", lambda page: True)

    pages = pdf_service.read_pdf(make_pdf(["", "", LONG_TEXT]))

    assert [page.from_ocr for page in pages] == [True, False, False]
    assert pdf_service.empty_page_numbers(pages) == [2]


# 28. Without OCR, or when OCR fails, a scanned PDF is refused with a clear message
def test_scanned_pdf_without_ocr(monkeypatch):
    monkeypatch.setattr(pdf_service, "has_picture", lambda page: True)

    monkeypatch.setattr(pdf_service.ocr_service, "is_available", lambda: False)
    with pytest.raises(PdfError, match="no readable text"):
        pdf_service.read_pdf(make_pdf([""]))

    def failing_read_pages(data, page_numbers):
        raise OcrError("The scanned pages could not be read")

    monkeypatch.setattr(pdf_service.ocr_service, "is_available", lambda: True)
    monkeypatch.setattr(pdf_service.ocr_service, "read_pages", failing_read_pages)
    with pytest.raises(PdfError, match="no readable text"):
        pdf_service.read_pdf(make_pdf([""]))


# 29. A table drawn with lines replaces the block of plain lines that holds the same text
def test_place_table():
    lines = ["Sample CSR note (test data)", "Total Amount Spent", "for the Year", "Amount Unspent", "5.72 crore Nil", "After the table"]
    rows = [["Total Amount Spent for the Year", "Amount Unspent"], ["5.72 crore", "Nil"]]

    new_lines, placed = pdf_service.place_table(lines, rows)

    assert placed is True
    assert new_lines == [
        "Sample CSR note (test data)",
        "Total Amount Spent for the Year | Amount Unspent",
        "5.72 crore | Nil",
        "After the table",
    ]


# 30. If the plain text does not hold exactly the text of the table, nothing is changed
def test_place_table_no_exact_block():
    lines = ["Total Amount Spent", "Amount Unspent 5.72"]
    rows = [["Total Amount Spent", "Amount Unspent"], ["9.99", "Nil"]]

    new_lines, placed = pdf_service.place_table(lines, rows)

    assert placed is False
    assert new_lines == lines


# 31. A wide sheet: the left page comes first, then the right page
def test_use_page_halves():
    mixed = "Left title Right title\nLeft 10 Right 20"

    assert pdf_service.use_page_halves(mixed, ("Left title\nLeft 10", "Right title\nRight 20")) == (
        "Left title\nLeft 10\nRight title\nRight 20"
    )
    assert pdf_service.use_page_halves(mixed, None) == mixed


# 32. A wide sheet: if a number is missing in the halves, the plain text is kept
def test_use_page_halves_number_missing():
    mixed = "Left title Right title\nLeft 10 Right 20"

    assert pdf_service.use_page_halves(mixed, ("Left title\nLeft 10", "Right title")) == mixed


# 33. The whole way: a page with a table from the layout gets the table rows
def test_read_pdf_with_ruled_table(monkeypatch):
    layout = pdf_layout_service.PageLayout(tables=[[["Sample name", "Amount"], ["Sample fund", "5.72"]]])
    monkeypatch.setattr(pdf_service.pdf_layout_service, "read_layout", lambda data: {1: layout})

    pages = pdf_service.read_pdf(make_pdf([[LONG_TEXT, "Sample", "name Amount", "Sample fund 5.72"]]))

    assert pages[0].has_table is True
    assert "Sample name | Amount" in pages[0].text
    assert "Sample fund | 5.72" in pages[0].text
    assert "Sample annual report text" in pages[0].text
