# Cuts the text of a document into small pieces ("chunks") for search.
# Calculation only: no database, no network.
# The search later finds single chunks, so every chunk must make sense on its own
# and must know which page it came from.

# 1. Imports
from dataclasses import dataclass

import tiktoken

from app.services.pdf_service import PdfPage, is_number_row

# 2. Settings
# the size we aim for: small enough to be exact, large enough to keep a thought together
CHUNK_TOKENS = 400
# the end of one chunk is repeated at the start of the next, so a sentence cut by the
# border can still be found whole in one of the two
OVERLAP_TOKENS = 50
# how many lines at the top of a page can be its title ("Consolidated Balance Sheet ...")
TITLE_MAX_LINES = 5

# 3. The token counter of the OpenAI embedding models.
#    A token is a piece of a word. The model has a limit in tokens and we pay per token,
#    so we measure the text in tokens and not in letters.
_encoding = tiktoken.get_encoding("cl100k_base")


# 4. One chunk.
#    chunk_index  = position inside the document, starts at 0
#    page_number  = position of the page in the file (what a PDF viewer shows)
#    printed_page = the number printed on the page, None when it was not found
#    from_ocr     = True when the page was read by OCR (a digit can be misread)
@dataclass
class Chunk:
    chunk_index: int
    page_number: int
    printed_page: str | None
    text: str
    token_count: int
    has_table: bool
    from_ocr: bool


# 5. Number of tokens in a text
def count_tokens(text: str) -> int:
    return len(_encoding.encode(text))


# 6. A line that is longer than a whole chunk is cut into pieces of words.
#    (This is rare: for example one very long paragraph without a line break.)
def split_long_line(line: str, max_tokens: int) -> list[str]:
    if count_tokens(line) <= max_tokens:
        return [line]
    pieces = []
    words = []
    for word in line.split():
        words.append(word)
        if count_tokens(" ".join(words)) > max_tokens and len(words) > 1:
            # the last word made the piece too long: close the piece without it
            pieces.append(" ".join(words[:-1]))
            words = [word]
    if words:
        pieces.append(" ".join(words))
    return pieces


# 7. The title of a table page: the lines above the first row with values.
#    Example: "Consolidated Balance Sheet", "as at March 31, 2026",
#             "(All amounts in Rs. lakhs, unless otherwise stated)", the column headings.
#    When a table is cut into several chunks, every chunk gets this title again.
#    Without it a chunk would hold numbers, but not say what they are or in which unit.
def find_table_title(lines: list[str]) -> list[str]:
    title = []
    for line in lines[:TITLE_MAX_LINES]:
        if is_number_row(line):
            break
        title.append(line)
    # a page that is only "title" has no rows: then there is nothing to repeat
    if len(title) == len(lines):
        return []
    return title


# 8. The last lines of a chunk that together are not more than OVERLAP_TOKENS
def overlap_lines(lines: list[str]) -> list[str]:
    kept = []
    tokens = 0
    for line in reversed(lines):
        tokens += count_tokens(line)
        if tokens > OVERLAP_TOKENS:
            break
        kept.insert(0, line)
    return kept


# 9. Cut the text of one page into pieces of about CHUNK_TOKENS.
#    We cut between lines, never inside a line, so a table row is never torn apart.
def split_page(page: PdfPage) -> list[str]:
    # 9a. the lines of the page; a line that is too long alone is cut into pieces
    lines = []
    for line in page.text.splitlines():
        line = line.strip()
        if line:
            lines.extend(split_long_line(line, CHUNK_TOKENS))
    if not lines:
        return []

    # 9b. a page that fits into one chunk stays whole
    if count_tokens("\n".join(lines)) <= CHUNK_TOKENS:
        return ["\n".join(lines)]

    # 9c. a table page: the title is repeated on every piece
    #     a text page : the end of a piece is repeated at the start of the next piece
    title = find_table_title(lines) if page.has_table else []
    body = lines[len(title) :]

    pieces = []
    current = list(title)
    # counts the body lines in the current piece (title and overlap lines do not count)
    new_lines = 0
    for line in body:
        too_long = count_tokens("\n".join(current + [line])) > CHUNK_TOKENS
        if too_long and new_lines > 0:
            # 9d. the piece is full: close it and start the next one
            pieces.append("\n".join(current))
            if page.has_table:
                current = list(title)
            else:
                current = overlap_lines(current)
            new_lines = 0
        current.append(line)
        new_lines += 1
    if new_lines > 0:
        pieces.append("\n".join(current))
    return pieces


# 10. Cut all pages of a document into chunks.
#     A chunk never crosses a page border: so every chunk has exactly one page number,
#     and an answer can say "page 201" without guessing.
def make_chunks(pages: list[PdfPage]) -> list[Chunk]:
    chunks = []
    for page in pages:
        for text in split_page(page):
            chunks.append(
                Chunk(
                    chunk_index=len(chunks),
                    page_number=page.page_number,
                    printed_page=page.printed_page,
                    text=text,
                    token_count=count_tokens(text),
                    has_table=page.has_table,
                    from_ocr=page.from_ocr,
                )
            )
    return chunks