# Tests for the layout reader (tables drawn with lines, wide sheets). Sample data only.
import io
from types import SimpleNamespace

import pytest

from app.services import pdf_layout_service


# 1. Stand-in for the pdfium text page: gives back the text of the box it is asked for
class FakeTextPage:
    def __init__(self, texts):
        self.texts = texts

    def get_text_bounded(self, left, bottom, right, top):
        return self.texts[(left, bottom, right, top)]


# 2. The cells of a table are read box by box; a cell on several lines becomes one cell
def test_read_table_rows():
    # boxes are (left, top, right, bottom), measured from the top of a page that is 100 high
    table = SimpleNamespace(
        rows=[
            SimpleNamespace(cells=[(0, 10, 50, 20), (50, 10, 90, 20)]),
            SimpleNamespace(cells=[(0, 20, 50, 30), None]),
            SimpleNamespace(cells=[None, None]),
        ]
    )
    text_page = FakeTextPage(
        {
            (0, 80, 50, 90): "Amount transferred\r\nto the sample fund",
            (50, 80, 90, 90): " 5.72 ",
            (0, 70, 50, 80): "Nil",
        }
    )

    rows = pdf_layout_service.read_table_rows(table, text_page, page_height=100)

    assert rows == [["Amount transferred to the sample fund", "5.72"], ["Nil"]]


# 3. A file that is not a PDF gives no layout instead of an error
def test_read_layout_bad_file():
    assert pdf_layout_service.read_layout(b"this is not a PDF") == {}


# 4. Without the libraries there is no layout, and the app still works
def test_read_layout_not_installed(monkeypatch):
    monkeypatch.setattr(pdf_layout_service, "is_available", lambda: False)

    assert pdf_layout_service.read_layout(b"%PDF-1.4") == {}


# 5. The real libraries on a real PDF: a wide sheet is split into its left and right half
#    (skipped when the libraries are not installed)
def test_real_wide_sheet():
    if not pdf_layout_service.is_available():
        pytest.skip("layout libraries are not installed")
    from PIL import Image

    # 5a. make a wide PDF page and a normal PDF page (pictures only, sample data)
    buffer = io.BytesIO()
    wide = Image.new("RGB", (1200, 600), "white")
    normal = Image.new("RGB", (600, 800), "white")
    wide.save(buffer, format="PDF", save_all=True, append_images=[normal])

    layouts = pdf_layout_service.read_layout(buffer.getvalue())

    assert layouts[1].halves == ("", "")
    assert layouts[2].halves is None
    assert layouts[1].tables == []


# 6. Columns that are empty in every row are removed; an empty cell inside a row stays
def test_clean_table_rows():
    rows = [
        ["Standalone", "", "Consolidated", ""],
        ["", "", "5.72", ""],
        ["", "", "", ""],
    ]

    assert pdf_layout_service.clean_table_rows(rows) == [["Standalone", "Consolidated"], ["", "5.72"]]


# 7. The biggest strip of white space between boxes
def test_biggest_gap():
    size, middle = pdf_layout_service.biggest_gap([(0, 10), (12, 20), (50, 60)])

    assert size == 30
    assert middle == 35


# 8. A page with graphics is read block by block: the heading of a block stays with its text.
#    Boxes are (left, bottom, right, top, text). Sample page: a title on top, two blocks under it.
def test_order_boxes():
    boxes = [
        (300, 400, 420, 412, "Second block"),
        (10, 500, 200, 520, "Sample title (test data)"),
        (10, 380, 120, 392, "first point"),
        (300, 380, 420, 392, "second point"),
        (10, 400, 120, 412, "First block"),
    ]

    ordered = pdf_layout_service.order_boxes(boxes)

    assert [box[4] for box in ordered] == [
        "Sample title (test data)",
        "First block",
        "first point",
        "Second block",
        "second point",
    ]


# 9. Boxes at the same height are one line; a box at another height starts a new line
def test_boxes_to_text():
    boxes = [
        (10, 100, 15, 112, "-"),
        (20, 100, 90, 112, "Sample point"),
        (20, 80, 90, 92, "next line"),
    ]

    assert pdf_layout_service.boxes_to_text(boxes) == "- Sample point\nnext line"
    assert pdf_layout_service.boxes_to_text([]) == ""
