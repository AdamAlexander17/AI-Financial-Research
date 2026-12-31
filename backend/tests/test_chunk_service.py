# Tests for cutting pages into chunks. Sample text only (test data).
from app.services import chunk_service
from app.services.pdf_service import PdfPage

# 1. Sample text: about 1100 tokens of sentences, one sentence per line
SENTENCES = [f"Sample sentence number {number} of the test report talks about sample things." for number in range(80)]
LONG_PAGE = "\n".join(SENTENCES)

# 2. Sample table page: a title, a unit line, column headings and 120 rows
TABLE_TITLE = [
    "Sample Balance Sheet (test data)",
    "(All amounts in Rs. lakhs, unless otherwise stated)",
    "Particulars | March 2026 | March 2025",
]
TABLE_ROWS = [f"Sample item {number} | {number},100.50 | {number},200.75" for number in range(1, 121)]
TABLE_PAGE = "\n".join(TABLE_TITLE + TABLE_ROWS)


# 3. A short page stays one chunk and keeps the facts of its page
def test_short_page_is_one_chunk():
    page = PdfPage(page_number=7, text="A short sample page.\nSecond line.", printed_page="18", from_ocr=True)

    chunks = chunk_service.make_chunks([page])

    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].page_number == 7
    assert chunks[0].printed_page == "18"
    assert chunks[0].from_ocr is True
    assert chunks[0].has_table is False
    assert chunks[0].text == "A short sample page.\nSecond line."
    assert chunks[0].token_count == chunk_service.count_tokens(chunks[0].text)


# 4. A long text page is cut into several chunks; none is larger than the limit
def test_long_page_is_split():
    chunks = chunk_service.make_chunks([PdfPage(page_number=1, text=LONG_PAGE)])

    assert len(chunks) >= 3
    for chunk in chunks:
        assert chunk.token_count <= chunk_service.CHUNK_TOKENS
    # every sentence is whole in at least one chunk
    for sentence in SENTENCES:
        assert any(sentence in chunk.text for chunk in chunks)


# 5. Text chunks overlap: the next chunk starts with the last lines of the one before
def test_text_chunks_overlap():
    chunks = chunk_service.make_chunks([PdfPage(page_number=1, text=LONG_PAGE)])

    last_line = chunks[0].text.splitlines()[-1]
    assert last_line in chunks[1].text.splitlines()[:5]


# 6. A table that is cut keeps its title, unit line and headings on every chunk
def test_table_chunks_repeat_the_title():
    chunks = chunk_service.make_chunks([PdfPage(page_number=3, text=TABLE_PAGE, has_table=True)])

    assert len(chunks) >= 3
    for chunk in chunks:
        assert chunk.text.splitlines()[:3] == TABLE_TITLE
        assert chunk.has_table is True
        assert chunk.token_count <= chunk_service.CHUNK_TOKENS


# 7. A table row is never cut and never repeated: every row is in exactly one chunk
def test_table_rows_are_kept_whole():
    chunks = chunk_service.make_chunks([PdfPage(page_number=3, text=TABLE_PAGE, has_table=True)])

    for row in TABLE_ROWS:
        holders = [chunk for chunk in chunks if row in chunk.text.splitlines()]
        assert len(holders) == 1


# 8. A chunk never crosses a page border, and the index counts through the document
def test_chunks_do_not_cross_pages():
    pages = [
        PdfPage(page_number=1, text=LONG_PAGE),
        PdfPage(page_number=2, text=""),
        PdfPage(page_number=3, text="Only on page three."),
    ]

    chunks = chunk_service.make_chunks(pages)

    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert chunks[-1].page_number == 3
    assert chunks[-1].text == "Only on page three."
    # the empty page gives no chunk
    assert all(chunk.page_number != 2 for chunk in chunks)
    # nothing from page one is in the chunk of page three
    assert "Sample sentence" not in chunks[-1].text


# 9. One line that is longer than a whole chunk is cut between words, and no word is lost
def test_very_long_line():
    line = " ".join(f"word{number}" for number in range(900))

    chunks = chunk_service.make_chunks([PdfPage(page_number=1, text=line)])

    assert len(chunks) >= 2
    words = []
    for piece in chunk_service.split_long_line(line, chunk_service.CHUNK_TOKENS):
        assert chunk_service.count_tokens(piece) <= chunk_service.CHUNK_TOKENS
        words.extend(piece.split())
    assert words == line.split()


# 10. The title of a table page ends at the first row with values
def test_find_table_title():
    assert chunk_service.find_table_title(TABLE_TITLE + TABLE_ROWS) == TABLE_TITLE
    # a page with no rows has no title to repeat
    assert chunk_service.find_table_title(["Only a heading", "and a sentence"]) == []

# 11. Taking the repeated lines out again gives the printed page back: a text page.
#     (The pieces of a text page start with the last lines of the piece before.)
def test_join_pieces_gives_a_text_page_back():
    pieces = chunk_service.split_page(PdfPage(page_number=1, text=LONG_PAGE))

    assert len(pieces) >= 3
    # joined as they are, the pieces hold some lines twice
    assert len("\n".join(pieces).split("\n")) > len(SENTENCES)
    assert chunk_service.join_pieces(pieces, has_table=False) == SENTENCES


# 12. The same for a table page: the title stands once, and every row once
def test_join_pieces_gives_a_table_page_back():
    pieces = chunk_service.split_page(PdfPage(page_number=3, text=TABLE_PAGE, has_table=True))

    assert len(pieces) >= 3
    assert "\n".join(pieces).split("\n").count(TABLE_TITLE[0]) == len(pieces)
    assert chunk_service.join_pieces(pieces, has_table=True) == TABLE_TITLE + TABLE_ROWS


# 13. A page in one piece, and a page without text
def test_join_pieces_of_a_short_page():
    assert chunk_service.join_pieces(["One line\nSecond line"], has_table=False) == ["One line", "Second line"]
    assert chunk_service.join_pieces(["One line\nSecond line"], has_table=True) == ["One line", "Second line"]
    assert chunk_service.join_pieces([], has_table=True) == []


# 14. Lines that the page itself prints twice are kept twice: only what the cutting
#     repeated is taken out
def test_join_pieces_keeps_what_the_page_prints_twice():
    twice = SENTENCES + SENTENCES
    pieces = chunk_service.split_page(PdfPage(page_number=1, text="\n".join(twice)))
    assert chunk_service.join_pieces(pieces, has_table=False) == twice

    rows_twice = TABLE_TITLE + TABLE_ROWS[:60] + TABLE_ROWS[:60]
    pieces = chunk_service.split_page(PdfPage(page_number=3, text="\n".join(rows_twice), has_table=True))
    assert chunk_service.join_pieces(pieces, has_table=True) == rows_twice


# 15. Pieces that do not start with the repeated lines (a page cut with other settings)
#     keep every line: a line too many can be found later, a missing line cannot
def test_join_pieces_takes_out_only_what_really_stands_there():
    table_pieces = ["Sample title\nRow one | 1.00 | 2.00", "Another start\nRow two | 1.00 | 2.00"]
    assert chunk_service.join_pieces(table_pieces, has_table=True) == [
        "Sample title", "Row one | 1.00 | 2.00", "Another start", "Row two | 1.00 | 2.00",
    ]

    text_pieces = ["first line\nsecond line", "something else\nthird line"]
    assert chunk_service.join_pieces(text_pieces, has_table=False) == [
        "first line", "second line", "something else", "third line",
    ]


# 16. Cut, join, cut again: the same pieces. This is the check that can be run on a
#     stored document, where the printed page is no longer there.
def test_cutting_the_joined_page_again_gives_the_same_pieces():
    for text, has_table in [(LONG_PAGE, False), (TABLE_PAGE, True), (TABLE_PAGE, False)]:
        pieces = chunk_service.split_page(PdfPage(page_number=1, text=text, has_table=has_table))
        lines = chunk_service.join_pieces(pieces, has_table)
        again = chunk_service.split_page(PdfPage(page_number=1, text="\n".join(lines), has_table=has_table))
        assert again == pieces
