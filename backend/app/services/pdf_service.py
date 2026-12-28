# Reads the text out of a PDF file. Calculation only: no database, no network.
# An uploaded file is untrusted, so every limit is checked before the text is used.

# 1. Imports
import io
import re
from collections import Counter
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.services import ocr_service, pdf_layout_service
from app.services.ocr_service import OcrError
from app.services.pdf_layout_service import PageLayout

# 2. Limits
# a large annual report (a bank's has about 600 pages and 23 MB) must fit
MAX_FILE_MB = 30
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_PAGES = 700
MIN_TEXT_CHARS = 200

# scanned pages are slow to read (several seconds each), so only this many are read by OCR
MAX_OCR_PAGES = 40

# 3. Settings for cleaning the text
# a page with at least this many "number rows" is read as a table page
TABLE_MIN_ROWS = 5
# a page with fewer characters than this counts as an empty page (a picture or a scan)
EMPTY_PAGE_CHARS = 20
# how many lines at the top of a table page can be its title
TITLE_MAX_LINES = 6
# how many lines at the top and at the bottom of a page are checked for headers and footers
EDGE_LINES = 2
# how many times we look for another header or footer under the one we removed
CLEAN_ROUNDS = 3
# never take more header and footer lines than this out of one page
MAX_REMOVED_LINES = 4
# a header or footer must repeat on at least this many pages
MIN_REPEAT_PAGES = 3

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# one value in a table cell: 1,480.20  (530.80)  -12.5  99.99%  or a dash for "nil"
TABLE_VALUE = re.compile(r"^(?:\(?-?\d(?:[\d,]*\d)?(?:\.\d+)?\)?%?|-)$")
# a list marker that stands alone in a cell: (i)  (iv)  (a)  1.  -
LIST_MARKER = re.compile(r"^(?:\([ivxlc]+\)|\([a-z]\)|\d+\.|-)$")
COLUMN_GAP = re.compile(r" {2,}")
# a wide sheet read in two halves may differ from the plain text by this share of its letters
MAX_HALVES_DIFFERENCE = 0.02
# how many lines under a heading we search for its first row with values
HEADING_LOOK_AHEAD = 3
# what we write where the PDF draws the rupee symbol
RUPEE_TEXT = "Rs."


# 4. Error for a file we cannot use. The message is safe to show to the user.
class PdfError(Exception):
    pass


# 5. The text of one page.
#    page_number  = position in the file, starts at 1, the number a PDF viewer shows
#    printed_page = the number printed on the page itself, None when we could not find it
#    has_table    = True when the page was read in table mode (columns separated by " | ")
#    from_ocr     = True when the page was a picture and the text was read by OCR.
#                   OCR can misread a digit, so an answer from such a page must say so.
@dataclass
class PdfPage:
    page_number: int
    text: str
    printed_page: str | None = None
    has_table: bool = False
    from_ocr: bool = False


# 6. Does this line look like a table row?
#    A table row ends with two values: "Inventories 8 3,105.60 2,740.85".
#    A sentence with numbers in it does not: "Revenue grew 13% to Rs. 2,612 crore in FY 2025-26".
#    This matters on pages with two columns of text, which must not be read as a table.
def is_number_row(line: str) -> bool:
    words = line.replace("|", " ").split()
    if len(words) < 3:
        return False
    if words[-1] == "-" and words[-2] == "-":
        return False
    return bool(TABLE_VALUE.match(words[-1])) and bool(TABLE_VALUE.match(words[-2]))


# 7. Does this page look like a table page?
def looks_like_table(text: str) -> bool:
    rows = [line for line in text.splitlines() if is_number_row(line)]
    return len(rows) >= TABLE_MIN_ROWS


# 8. Split one layout line into cells.
#    Layout mode keeps the columns apart with many spaces. Many spaces cost tokens and are
#    hard to read, so every gap of two or more spaces is a border between two cells.
def split_cells(line: str) -> list[str]:
    cells = [cell.strip() for cell in COLUMN_GAP.split(line.strip())]
    cells = [cell for cell in cells if cell]
    # "(ii)" and "Trade receivables" are one row name, not two cells
    if len(cells) >= 2 and LIST_MARKER.match(cells[0]):
        cells = [cells[0] + " " + cells[1]] + cells[2:]
    return cells


# 9. A line without spaces and without column borders.
#    The same row read in plain mode and in layout mode gives the same key.
def row_key(line: str) -> str:
    return "".join(line.replace("|", " ").split())


# 10. Join the second line of a heading to the last columns of the first line.
#     ["Particulars", "As at", "As at"] + ["March 2026", "March 2025"]
#     gives ["Particulars", "As at March 2026", "As at March 2025"]
def join_heading_lines(first: list[str], second: list[str]) -> list[str] | None:
    if len(second) > len(first):
        return None
    start = len(first) - len(second)
    joined = list(first)
    for offset, cell in enumerate(second):
        joined[start + offset] = joined[start + offset] + " " + cell
    return joined


# 11. Put clear columns into the rows of a table page.
#     The plain text stays the base, because it is complete and in reading order.
#     Layout mode is only used to learn where the columns of each row are:
#         plain :  Inventories 10 32,900.69 31,825.15
#         result:  Inventories | 10 | 32,900.69 | 31,825.15
#     A line that layout mode does not have stays exactly as it was,
#     so no text and no number can get lost or changed.
def add_columns(plain_text: str, layout_text: str) -> tuple[str, int]:
    # 11a. every layout line that has columns, found by its key
    all_cells = [split_cells(line) for line in layout_text.splitlines()]
    all_cells = [cells for cells in all_cells if len(cells) >= 2]
    layout_rows = {}
    for cells in all_cells:
        row = " | ".join(cells)
        layout_rows[row_key(row)] = row

    # 11b. a column heading is often printed on two or three lines:
    #          Particulars | Notes | As at          | As at
    #                              | March 31, 2026 | March 31, 2025
    #      Plain mode reads it as one line. We join the layout lines the same way and
    #      offer the result as one more row. It is only used if its key is exactly a
    #      plain line, so a wrong join can never get into the text.
    for position in range(len(all_cells) - 1):
        joined = all_cells[position]
        for extra in all_cells[position + 1 : position + 3]:
            joined = join_heading_lines(joined, extra)
            if joined is None:
                break
            row = " | ".join(joined)
            layout_rows.setdefault(row_key(row), row)

    # 11c. swap each plain line for the layout row with the same key
    lines = []
    changed = 0
    for line in plain_text.splitlines():
        line = line.strip()
        # a line that already has columns (a table drawn with lines) is finished
        row = None if " | " in line else layout_rows.get(row_key(line))
        if row is None:
            lines.append(line)
        else:
            lines.append(row)
            changed += 1

    # 11d. the title must be at the top
    lines = move_title_to_top(lines, layout_text)
    return "\n".join(lines), changed


# 12. Plain mode sometimes puts the title of a page ("Consolidated Balance Sheet") at the
#     very end. Layout mode reads from top to bottom, so its first lines are the real title.
#     We move those lines to the top. The lines are only moved, never changed.
#     Only lines that plain mode put below the last table row are moved: a line that is
#     already above the table is in the right place.
def move_title_to_top(lines: list[str], layout_text: str) -> list[str]:
    if not lines:
        return lines
    keys = [row_key(line) for line in lines]
    value_rows = [position for position, line in enumerate(lines) if is_number_row(line)]
    if not value_rows:
        return lines
    last_value_row = value_rows[-1]

    # 12a. the first layout lines, until we reach where the plain text starts
    title_keys = []
    for layout_line in layout_text.splitlines():
        key = row_key(layout_line)
        if key == "":
            continue
        if key == keys[0] or key not in keys or len(title_keys) == TITLE_MAX_LINES:
            break
        if keys.index(key) < last_value_row:
            break
        # a title is one piece of text; a line with columns is a table row, not a title
        if len(split_cells(layout_line)) >= 2:
            break
        if key not in title_keys:
            title_keys.append(key)
    if not title_keys:
        return lines

    # 12b. title lines first, then everything else in the old order
    #      (only the first line with that key is moved, a second one stays where it is)
    title_positions = [keys.index(key) for key in title_keys]
    title = [lines[position] for position in title_positions]
    rest = [line for position, line in enumerate(lines) if position not in title_positions]
    return title + rest


# 13. Give columns to a heading that is still one piece of text.
#     Layout mode sometimes reads "As at   As at" as one cell, so step 11 finds no columns.
#     The rows under the heading tell us how many columns there are, and the heading
#     repeats its first words for every column:
#         Particulars As at March 31, 2026 As at March 31, 2025      (rows have 3 cells)
#         Particulars | As at March 31, 2026 | As at March 31, 2025
#     Only " | " is added. If the count does not fit, the line stays as it is.
def split_heading(line: str, cell_count: int) -> str:
    words = line.split()
    if cell_count < 3 or len(words) < 3:
        return line
    starts = [position for position, word in enumerate(words) if position > 0 and word == words[1]]
    if len(starts) != cell_count - 1:
        return line
    cells = [words[0]]
    for number, start in enumerate(starts):
        end = starts[number + 1] if number + 1 < len(starts) else len(words)
        cell = " ".join(words[start:end])
        # a column heading names a date or a year; a normal sentence is left alone
        if not NUMBER.search(cell):
            return line
        cells.append(cell)
    return " | ".join(cells)


# 14. Use split_heading on every line that stands just above rows with values.
#     Between a heading and its first row there can be a sub heading ("Assets"),
#     so we look up to HEADING_LOOK_AHEAD lines down for the first row.
def add_heading_columns(text: str) -> str:
    lines = text.splitlines()
    for position, line in enumerate(lines):
        if " | " in line or is_number_row(line):
            continue
        for next_line in lines[position + 1 : position + 1 + HEADING_LOOK_AHEAD]:
            if " | " in next_line and is_number_row(next_line):
                lines[position] = split_heading(line, len(next_line.split(" | ")))
                break
    return "\n".join(lines)


# 15. Write "Rs." where the PDF draws the rupee symbol.
#     Many Indian reports draw the rupee symbol with a special font. In that font the
#     symbol is stored as a normal letter, so the text says "H 250.82 Lacs" or "(in J)".
#     glyphs = the letters that this page drew with a rupee font, and how often.
#     We only change the text when the page has that letter standing alone exactly as
#     often as the font drew it. If the count is different we change nothing.
def fix_rupee_symbol(text: str, glyphs: Counter) -> str:
    for letter, count in glyphs.items():
        pattern = re.compile(r"(?<![A-Za-z])" + re.escape(letter) + r"(?![A-Za-z])")
        if len(pattern.findall(text)) == count:
            text = pattern.sub(RUPEE_TEXT, text)
    return text


# 16. The letters and digits of a text, counted. Spaces and punctuation are left out.
#     Two texts with the same count hold the same words and numbers, in any order.
def count_characters(text: str) -> Counter:
    return Counter(character for character in text if character.isalnum())


# 17. Put one table that is drawn with lines into the text of its page.
#     rows = the cells of the table, found from the drawn lines (pdf_layout_service).
#     In the plain text the same table is a block of lines, often cut in odd places:
#         Total Amount Spent
#         for the Financial Year.
#         Amount Unspent (in Rs.)
#     We look for the block of lines that holds exactly the letters and digits of the
#     table, and put the rows there instead:
#         Total Amount Spent for the Financial Year. | Amount Unspent (in Rs.)
#     If no block fits exactly, nothing is changed. So no word and no number can get lost.
def place_table(lines: list[str], rows: list[list[str]]) -> tuple[list[str], bool]:
    wanted = count_characters("".join("".join(row) for row in rows))
    wanted_size = sum(wanted.values())
    if wanted_size == 0:
        return lines, False

    # 17a. how many letters and digits there are before each line.
    #      With these sums we can tell at once which blocks have the right size,
    #      and only those few blocks are compared letter by letter. This keeps it fast.
    sizes = [sum(1 for character in line if character.isalnum()) for line in lines]
    before = [0]
    for size in sizes:
        before.append(before[-1] + size)

    # 17b. try every block of lines that has exactly the size of the table
    for start in range(len(lines)):
        if sizes[start] == 0:
            continue
        for end in range(start, len(lines)):
            block_size = before[end + 1] - before[start]
            if block_size > wanted_size:
                break
            if block_size < wanted_size:
                continue
            if count_characters("".join(lines[start : end + 1])) == wanted:
                table_lines = [" | ".join(row) for row in rows]
                return lines[:start] + table_lines + lines[end + 1 :], True
            break
    return lines, False


# 18. A wide sheet shows two printed pages next to each other. Read as one page, the
#     lines of the left and the right page can get mixed. We take the left half first,
#     then the right half, but only if the same letters and digits are still there
#     (MAX_HALVES_DIFFERENCE allows for a bullet or a symbol that two readers see differently).
def use_page_halves(text: str, halves: tuple[str, str] | None) -> str:
    if halves is None:
        return text
    halves_text = (halves[0] + "\n" + halves[1]).strip()

    digits = Counter(character for character in text if character.isdigit())
    halves_digits = Counter(character for character in halves_text if character.isdigit())
    if digits != halves_digits:
        return text

    before = count_characters(text)
    after = count_characters(halves_text)
    different = sum((before - after).values()) + sum((after - before).values())
    if different > sum(before.values()) * MAX_HALVES_DIFFERENCE:
        return text
    return halves_text


# 19. Read the text of one page.
#     Step by step: plain text, then the two halves of a wide sheet, then the tables
#     drawn with lines, then the columns of the other table rows, then the rupee symbol.
def read_page_text(page, layout: PageLayout | None = None) -> tuple[str, bool]:
    if layout is None:
        layout = PageLayout()

    # 19a. pypdf calls this for every piece of text and tells us the font it is drawn with
    rupee_glyphs = Counter()

    def note_rupee_font(piece, user_matrix, text_matrix, font, font_size):
        if font is None or not piece.strip():
            return
        if "rupee" in str(font.get("/BaseFont", "")).lower():
            rupee_glyphs[piece.strip()] += 1

    try:
        text = page.extract_text(visitor_text=note_rupee_font) or ""
    except Exception:
        return "", False
    # the database cannot store the NUL character
    text = text.replace("\x00", "").strip()

    # 19b. a wide sheet: left page first, then right page
    text = use_page_halves(text, layout.halves)

    # 19c. tables drawn with lines
    lines = [line.strip() for line in text.splitlines()]
    placed_tables = 0
    for rows in layout.tables:
        lines, placed = place_table(lines, rows)
        if placed:
            placed_tables += 1
    text = "\n".join(lines).strip()

    # 19d. the other table rows: find their columns with layout mode
    has_table = placed_tables > 0
    if looks_like_table(text):
        try:
            layout_text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            layout_text = ""
        table_text, changed = add_columns(text, layout_text.replace("\x00", ""))
        if changed >= TABLE_MIN_ROWS:
            text = add_heading_columns(table_text)
            has_table = True

    return fix_rupee_symbol(text, rupee_glyphs), has_table


# 20. Does this page hold a picture? A scanned page is one big picture.
def has_picture(page) -> bool:
    try:
        return len(page.images) > 0
    except Exception:
        return False


# 21. Read the scanned pages by OCR.
#     Only pages with a picture and almost no text are read, and at most MAX_OCR_PAGES.
#     If OCR is not installed or fails, the pages simply stay empty.
def read_scanned_pages(data: bytes, reader: PdfReader, pages: list[PdfPage]) -> None:
    if not ocr_service.is_available():
        return

    scanned = []
    for page in pages:
        if len(page.text) < EMPTY_PAGE_CHARS and has_picture(reader.pages[page.page_number - 1]):
            scanned.append(page.page_number)
    scanned = scanned[:MAX_OCR_PAGES]
    if not scanned:
        return

    try:
        texts = ocr_service.read_pages(data, scanned)
    except OcrError:
        return

    for page in pages:
        text = texts.get(page.page_number, "").replace("\x00", "").strip()
        if text:
            page.text = text
            page.from_ocr = True
            page.has_table = looks_like_table(text)


# 22. The same line with every number replaced by "#".
#     "Sample Ltd | Page 46" and "Sample Ltd | Page 47" become the same key.
def line_key(line: str) -> str:
    return NUMBER.sub("#", line.strip().lower())


# 23. Positions of the lines at the top and at the bottom of a page
def edge_positions(line_count: int) -> list[int]:
    if line_count <= EDGE_LINES * 2:
        return list(range(line_count))
    return list(range(EDGE_LINES)) + list(range(line_count - EDGE_LINES, line_count))


# 24. Find headers and footers: edge lines that repeat on at least half of the pages
def find_repeated_keys(pages: list[PdfPage]) -> set[str]:
    counts = Counter()
    for page in pages:
        lines = page.text.splitlines()
        keys = {line_key(lines[position]) for position in edge_positions(len(lines))}
        keys.discard("")
        counts.update(keys)

    needed = max(MIN_REPEAT_PAGES, len(pages) // 2)
    return {key for key, count in counts.items() if count >= needed}


# 25. Remove headers and footers, and read the printed page number out of them.
#     A printed page number grows by 1 on every page, so "printed number - page_number"
#     is the same on every page. A year in a header does not behave like that.
def clean_headers_and_footers(pages: list[PdfPage]) -> None:
    numbers_per_page = [[] for page in pages]
    removed_per_page = [0 for page in pages]

    # 25a. take the header and footer lines out of every page, keep their numbers.
    #      A page often has two footers under each other (the page number, and above it
    #      the name of the report). When the outer one is gone the inner one is the new
    #      last line, so we look again, up to CLEAN_ROUNDS times.
    for round_number in range(CLEAN_ROUNDS):
        repeated = find_repeated_keys(pages)
        if not repeated:
            break
        remove_repeated_lines(pages, repeated, numbers_per_page, removed_per_page)

    set_printed_pages(pages, numbers_per_page)


# 26. Take the lines with a repeated key out of the top and the bottom of every page.
#     The limit MAX_REMOVED_LINES protects the real text: without it, a few pages that
#     start with the same sentences could lose those sentences round after round.
def remove_repeated_lines(
    pages: list[PdfPage], repeated: set[str], numbers_per_page: list, removed_per_page: list
) -> None:
    for page_index, page in enumerate(pages):
        lines = page.text.splitlines()
        edges = set(edge_positions(len(lines)))
        kept = []
        numbers = []
        for position, line in enumerate(lines):
            limit_reached = removed_per_page[page_index] >= MAX_REMOVED_LINES
            if position in edges and line_key(line) in repeated and not limit_reached:
                removed_per_page[page_index] += 1
                for match in NUMBER.findall(line):
                    if match.isdigit():
                        numbers.append(int(match))
            else:
                kept.append(line)
        page.text = "\n".join(kept).strip()
        numbers_per_page[page_index].extend(numbers)


# 27. Find the printed page numbers from the numbers that stood in the headers and footers
def set_printed_pages(pages: list[PdfPage], numbers_per_page: list) -> None:
    # 27a. the difference that most pages agree on
    differences = Counter()
    for page, numbers in zip(pages, numbers_per_page):
        for difference in {number - page.page_number for number in numbers}:
            differences[difference] += 1
    if not differences:
        return
    difference, count = differences.most_common(1)[0]
    if count < max(MIN_REPEAT_PAGES, len(pages) // 2):
        return

    # 27b. set the printed page number where the page really shows it
    for page, numbers in zip(pages, numbers_per_page):
        if page.page_number + difference in numbers:
            page.printed_page = str(page.page_number + difference)


# 28. Page numbers of the pages with no usable text (pictures or scanned pages).
#     The caller stores this, so the user is told which pages could not be searched.
def empty_page_numbers(pages: list[PdfPage]) -> list[int]:
    return [page.page_number for page in pages if len(page.text) < EMPTY_PAGE_CHARS]


# 29. Read all pages of a PDF
def read_pdf(data: bytes) -> list[PdfPage]:
    # 29a. checks that need no parsing
    if len(data) == 0:
        raise PdfError("The file is empty")
    if len(data) > MAX_FILE_BYTES:
        raise PdfError(f"The file is larger than {MAX_FILE_MB} MB")
    if not data.startswith(b"%PDF-"):
        raise PdfError("The file is not a PDF")

    # 29b. open the file; a broken or password protected file stops here
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfError("The PDF is password protected")
        page_count = len(reader.pages)
    except PdfError:
        raise
    except (PyPdfError, ValueError, KeyError, RecursionError) as error:
        raise PdfError("The PDF could not be read") from error

    if page_count == 0:
        raise PdfError("The PDF has no pages")
    if page_count > MAX_PAGES:
        raise PdfError(f"The PDF has more than {MAX_PAGES} pages")

    # 29c. the text of every page; a page that cannot be read becomes an empty page
    layouts = pdf_layout_service.read_layout(data)
    pages = []
    for index in range(page_count):
        try:
            text, has_table = read_page_text(reader.pages[index], layouts.get(index + 1))
        except Exception:
            text, has_table = "", False
        pages.append(PdfPage(page_number=index + 1, text=text, has_table=has_table))

    # 29d. pages that are only a picture (a scan) are read by OCR
    read_scanned_pages(data, reader, pages)

    # 29e. still no text: nothing to search in this file
    total_chars = sum(len(page.text) for page in pages)
    if total_chars < MIN_TEXT_CHARS:
        raise PdfError("The PDF has no readable text")

    # 29f. remove headers and footers, find the printed page numbers
    clean_headers_and_footers(pages)

    return pages
