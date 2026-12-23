# Reads text from scanned PDF pages (OCR = optical character recognition).
# A scanned page is only a picture, so there is no text to copy. We draw the page as an
# image and let an OCR model read the letters. Everything runs on this computer:
# no network, no paid service.
# OCR can misread a letter or a digit, so the caller must mark this text as "read by OCR".

# 1. Imports
#    The OCR libraries are large, so they are only imported when they are really needed.
import importlib.util
import threading

from app.services.pdf_layout_service import PDFIUM_LOCK

# 2. Settings
# 2 = draw the page at double size; small digits are read much better
RENDER_SCALE = 2

# 3. The OCR model is loaded once and then used again (loading takes a few seconds)
_engine = None
_engine_lock = threading.Lock()


# 4. Error when a page could not be read by OCR
class OcrError(Exception):
    pass


# 5. Are the OCR libraries installed? The app also works without them.
def is_available() -> bool:
    for name in ("rapidocr", "pypdfium2"):
        if importlib.util.find_spec(name) is None:
            return False
    return True


# 6. Get the OCR model
def get_engine():
    global _engine
    with _engine_lock:
        if _engine is None:
            from rapidocr import RapidOCR

            _engine = RapidOCR()
        return _engine


# 7. Turn the words that OCR found into lines of text.
#    OCR gives every piece of text with its place on the page: (top, bottom, left, text).
#    Pieces at the same height are one line. In a table they are the cells of one row,
#    so they are joined with " | ", the same way pdf_service writes table rows.
def pieces_to_text(pieces: list[tuple[float, float, float, str]]) -> str:
    # 7a. from the top of the page to the bottom
    pieces = sorted(pieces, key=lambda piece: (piece[0] + piece[1]) / 2)

    # 7b. a piece starts a new line when its middle is below the bottom half of the line
    lines = []
    line_middle = None
    for top, bottom, left, text in pieces:
        text = text.strip()
        if not text:
            continue
        middle = (top + bottom) / 2
        height = bottom - top
        if line_middle is None or middle - line_middle > height / 2:
            lines.append([])
            line_middle = middle
        lines[-1].append((left, text))

    # 7c. inside a line, from left to right
    rows = []
    for line in lines:
        cells = [text for left, text in sorted(line)]
        rows.append(" | ".join(cells))
    return "\n".join(rows)


# 8. Read some pages of a PDF by OCR. Page numbers start at 1.
#    Returns {page_number: text}. A page where nothing was found gets an empty text.
def read_pages(data: bytes, page_numbers: list[int]) -> dict[int, str]:
    if not is_available():
        raise OcrError("OCR is not installed")

    try:
        import pypdfium2

        engine = get_engine()
        texts = {}
        for page_number in page_numbers:
            # 8a. draw the page as a picture (pdfium: one thread at a time)
            with PDFIUM_LOCK:
                document = pypdfium2.PdfDocument(data)
                image = document[page_number - 1].render(scale=RENDER_SCALE).to_numpy()
                document.close()

            # 8b. let the model read the picture
            result = engine(image)
            if result.boxes is None or result.txts is None:
                texts[page_number] = ""
                continue

            # 8c. a box has four corners (x, y); we need its top, bottom and left edge
            pieces = []
            for box, text in zip(result.boxes, result.txts):
                ys = [float(corner[1]) for corner in box]
                xs = [float(corner[0]) for corner in box]
                pieces.append((min(ys), max(ys), min(xs), text))
            texts[page_number] = pieces_to_text(pieces)
        return texts
    except OcrError:
        raise
    except Exception as error:
        raise OcrError("The scanned pages could not be read") from error
