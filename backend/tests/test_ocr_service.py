# Tests for OCR (reading text from a picture of a page). Sample data only.
import io

import pytest

from app.services import ocr_service, pdf_service


# 1. Pieces at the same height are one row, from left to right; rows go from top to bottom
def test_pieces_to_text():
    pieces = [
        (100, 120, 300, "3,105.60"),
        (50, 70, 10, "Sample Balance Sheet (test data)"),
        (101, 121, 10, "Inventories"),
        (99, 119, 400, "2,740.85"),
        (150, 170, 10, "Borrowings"),
        (150, 170, 300, "125.00"),
    ]

    text = ocr_service.pieces_to_text(pieces)

    assert text.splitlines() == [
        "Sample Balance Sheet (test data)",
        "Inventories | 3,105.60 | 2,740.85",
        "Borrowings | 125.00",
    ]


# 2. Empty pieces are left out
def test_pieces_to_text_empty():
    assert ocr_service.pieces_to_text([]) == ""
    assert ocr_service.pieces_to_text([(1, 2, 3, "  ")]) == ""


# 3. Without the OCR libraries a clear error is raised
def test_read_pages_not_installed(monkeypatch):
    monkeypatch.setattr(ocr_service, "is_available", lambda: False)

    with pytest.raises(ocr_service.OcrError, match="not installed"):
        ocr_service.read_pages(b"%PDF-1.4", [1])


# 4. The real OCR model reads a real picture-only PDF (skipped when OCR is not installed).
#    This is the only test that loads the model, so it takes a few seconds.
def test_real_ocr_on_a_scanned_page():
    if not ocr_service.is_available():
        pytest.skip("OCR libraries are not installed")
    from PIL import Image, ImageDraw, ImageFont

    # 4a. a white page with black text drawn on it: a picture, no text inside the PDF
    image = Image.new("RGB", (1240, 900), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    draw.text((80, 80), "Sample Balance Sheet", fill="black", font=font)
    for row, (name, value_one, value_two) in enumerate(
        [("Inventories", "3,105.60", "2,740.85"), ("Borrowings", "125.00", "980.50"), ("Total equity", "11,468.90", "9,912.35")]
    ):
        y = 220 + row * 110
        draw.text((80, y), name, fill="black", font=font)
        draw.text((620, y), value_one, fill="black", font=font)
        draw.text((920, y), value_two, fill="black", font=font)
    for line in range(4):
        draw.text((80, 560 + line * 70), "This sample page is test data for the OCR reader.", fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")

    # 4b. the whole way through the PDF reader
    pages = pdf_service.read_pdf(buffer.getvalue())

    assert len(pages) == 1
    assert pages[0].from_ocr is True
    assert "Sample Balance Sheet" in pages[0].text
    assert "Inventories | 3,105.60 | 2,740.85" in pages[0].text
    assert "Total equity | 11,468.90 | 9,912.35" in pages[0].text
