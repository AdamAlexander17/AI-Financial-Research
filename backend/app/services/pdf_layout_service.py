# Looks at where things are on a PDF page, not only at the text.
# pdf_service reads the text. This file answers two questions that text alone cannot:
#   1. Where are the tables that are drawn with lines, and what is in each cell?
#   2. Is this one wide sheet that shows two printed pages next to each other?
# Calculation only: no database, no network.

# 1. Imports
#    The two libraries are large, so they are only imported when they are really needed.
import importlib.util
import io
import threading
from dataclasses import dataclass, field

# 2. Settings
# a sheet that is this much wider than high shows two printed pages (a "spread")
WIDE_PAGE_RATIO = 1.2
# a real table has at least this many rows and columns
MIN_TABLE_ROWS = 2
MIN_TABLE_COLUMNS = 2
# white space of at least this size (in points, 72 points = 1 inch) separates two blocks
MIN_COLUMN_GAP = 18
MIN_ROW_GAP = 10

# 3. The pdfium library must not be used by two threads at the same time.
#    Every function that uses it (here and in ocr_service) takes this lock first.
PDFIUM_LOCK = threading.Lock()


# 4. What we found on one page.
#    tables = every table drawn with lines: a list of rows, a row is a list of cell texts
#    halves = (left text, right text) for a wide sheet, None for a normal page
@dataclass
class PageLayout:
    tables: list[list[list[str]]] = field(default_factory=list)
    halves: tuple[str, str] | None = None


# 5. Are the libraries installed? The app also works without them.
def is_available() -> bool:
    for name in ("pdfplumber", "pypdfium2"):
        if importlib.util.find_spec(name) is None:
            return False
    return True


# 6. Text with single spaces only
def tidy(text: str) -> str:
    return " ".join(text.replace("\x00", "").split())


# 7. The rows of one table.
#    pdfplumber finds the cells from the drawn lines: every cell is a box on the page.
#    pdfium then reads the text inside each box. A cell that is spread over several
#    lines of text ("Amount transferred / to Unspent CSR / Account") comes back as one cell.
def read_table_rows(table, text_page, page_height: float) -> list[list[str]]:
    rows = []
    for row in table.rows:
        cells = []
        for box in row.cells:
            if box is None:
                cells.append("")
                continue
            left, top, right, bottom = box
            # pdfplumber measures from the top of the page, pdfium from the bottom
            text = text_page.get_text_bounded(
                left=left, bottom=page_height - bottom, right=right, top=page_height - top
            )
            cells.append(tidy(text))
        rows.append(cells)
    return clean_table_rows(rows)


# 8. Take out what is empty in a table: columns that are empty in every row (they come
#    from cells that were joined in the PDF), empty cells at the end of a row, empty rows.
def clean_table_rows(rows: list[list[str]]) -> list[list[str]]:
    width = max((len(row) for row in rows), default=0)
    rows = [row + [""] * (width - len(row)) for row in rows]
    used_columns = [column for column in range(width) if any(row[column] for row in rows)]

    cleaned = []
    for row in rows:
        cells = [row[column] for column in used_columns]
        while cells and cells[-1] == "":
            cells.pop()
        if cells:
            cleaned.append(cells)
    return cleaned


# 9. A box = one piece of text and where it is on the page: (left, bottom, right, top, text).
#    Read every box of a page. The page is measured from its bottom left corner.
def read_boxes(text_page) -> list[tuple[float, float, float, float, str]]:
    boxes = []
    for index in range(text_page.count_rects()):
        left, bottom, right, top = text_page.get_rect(index)
        text = tidy(text_page.get_text_bounded(left=left, bottom=bottom, right=right, top=top))
        if text:
            boxes.append((left, bottom, right, top, text))
    return boxes


# 10. The biggest strip of white space between the boxes, along one direction.
#     spans = (start, end) of every box. Returns (size of the gap, the middle of the gap).
def biggest_gap(spans: list[tuple[float, float]]) -> tuple[float, float]:
    spans = sorted(spans)
    best_size = 0.0
    best_middle = 0.0
    reach = spans[0][1]
    for start, end in spans[1:]:
        if start - reach > best_size:
            best_size = start - reach
            best_middle = (start + reach) / 2
        reach = max(reach, end)
    return best_size, best_middle


# 11. Put the boxes of a page with graphics into reading order.
#     A person reads such a page block by block. Blocks are separated by white space.
#     So we cut the page at its biggest strip of white space, and then do the same with
#     each part, until a part has no strip left. (This method is known as the "XY cut".)
#     A strip from left to right gives a part above and a part below: above is read first.
#     A strip from top to bottom gives a left and a right part: left is read first.
def order_boxes(boxes: list) -> list:
    if len(boxes) <= 1:
        return list(boxes)
    column_gap, column_cut = biggest_gap([(box[0], box[2]) for box in boxes])
    row_gap, row_cut = biggest_gap([(box[1], box[3]) for box in boxes])

    if row_gap >= MIN_ROW_GAP and (row_gap >= column_gap or column_gap < MIN_COLUMN_GAP):
        above = [box for box in boxes if box[1] > row_cut]
        below = [box for box in boxes if box[1] <= row_cut]
        return order_boxes(above) + order_boxes(below)
    if column_gap >= MIN_COLUMN_GAP:
        left = [box for box in boxes if box[0] < column_cut]
        right = [box for box in boxes if box[0] >= column_cut]
        return order_boxes(left) + order_boxes(right)
    # no white strip left: one block, read from the top down and from left to right
    return sorted(boxes, key=lambda box: (-box[3], box[0]))


# 12. Turn ordered boxes into text. Boxes that follow each other at the same height
#     are one line ("Lakshya RISE 5000" + ", our"), every other box starts a new line.
def boxes_to_text(boxes: list) -> str:
    lines = []
    line_boxes = []
    for box in boxes:
        if line_boxes:
            last = line_boxes[-1]
            middle = (box[1] + box[3]) / 2
            same_height = last[1] <= middle <= last[3]
            if not same_height:
                lines.append(line_boxes)
                line_boxes = []
        line_boxes.append(box)
    if line_boxes:
        lines.append(line_boxes)
    return "\n".join(" ".join(box[4] for box in sorted(line)) for line in lines)


# 13. Read the layout of every page. Returns {page_number: PageLayout}, page numbers start at 1.
#    A page that cannot be read gets an empty PageLayout, so the caller keeps the plain text.
def read_layout(data: bytes) -> dict[int, PageLayout]:
    if not is_available():
        return {}

    import pdfplumber
    import pypdfium2

    layouts = {}
    with PDFIUM_LOCK:
        try:
            plumber = pdfplumber.open(io.BytesIO(data))
            document = pypdfium2.PdfDocument(data)
            page_count = len(document)
        except Exception:
            return {}

        for index in range(page_count):
            layout = PageLayout()
            try:
                page = document[index]
                width, height = page.get_size()
                text_page = page.get_textpage()

                # 13a. a wide sheet: the left printed page, then the right printed page.
                #      These sheets are full of graphics, so each half is read block by block.
                if width > height * WIDE_PAGE_RATIO:
                    boxes = read_boxes(text_page)
                    left = [box for box in boxes if box[0] < width / 2]
                    right = [box for box in boxes if box[0] >= width / 2]
                    layout.halves = (boxes_to_text(order_boxes(left)), boxes_to_text(order_boxes(right)))

                # 13b. tables drawn with lines
                for table in plumber.pages[index].find_tables():
                    rows = read_table_rows(table, text_page, height)
                    widest = max((len(row) for row in rows), default=0)
                    if len(rows) >= MIN_TABLE_ROWS and widest >= MIN_TABLE_COLUMNS:
                        layout.tables.append(rows)
            except Exception:
                layout = PageLayout()
            layouts[index + 1] = layout
    return layouts
