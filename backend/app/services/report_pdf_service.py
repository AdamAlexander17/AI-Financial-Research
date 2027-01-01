# This file turns a saved report into a PDF file.
# It makes no outside call and asks no LLM: it only lays out what was saved.
# So the PDF shows the same text, the same tables, the same sources and the same
# disclosures as the report itself, and it costs nothing.
# Every text of a report is put on the page as plain text. A report holds words of
# an LLM and of uploaded files, and nothing in them may act as a command here.

# 1. Imports
import re
import threading
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib
from pydantic import ValidationError
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.platypus.doctemplate import LayoutError

from app.models.report import STATUS_DONE, STATUS_FAILED, SavedReport
from app.schemas.report import ReportContent
from app.services import chart_image_service
from app.services.report_material_service import show_time

# 2. The page: A4, with the same margin on both sides. Sizes are in points (1/72 inch).
PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 42
BOTTOM_MARGIN = 50  # room for the line at the foot of every page
TEXT_WIDTH = PAGE_WIDTH - 2 * MARGIN

#    A table wider than this many value columns is cut into parts. The first column
#    (the name of the row) is repeated in every part. Ten years do not fit side by side.
MAX_VALUE_COLUMNS = 5
#    The share of the width that the first column of a table gets
FIRST_COLUMN_SHARE = 0.27
FIRST_COLUMN_SHARE_OF_TWO = 0.35

#    Two charts stand side by side; CHART_GAP is the room between them
CHARTS_PER_ROW = 2
CHART_GAP = 11
CHART_WIDTH = (TEXT_WIDTH - CHART_GAP) / CHARTS_PER_ROW
CHART_HEIGHT = CHART_WIDTH * chart_image_service.HEIGHT_INCHES / chart_image_service.WIDTH_INCHES

#    One sentence under the charts, written by us
CHART_RULE = "A year without a number is left empty in a chart. It is never drawn as zero."

# 3. The colours, the same as in the charts
INK = colors.HexColor("#191919")
INK_SECONDARY = colors.HexColor("#666666")
LINE = colors.HexColor("#e7e7e7")
HEAD_LINE = colors.HexColor("#c2c2c2")
HEAD_FILL = colors.HexColor("#f4f4f4")

# 4. The font. The usual fonts of a PDF only know Western European letters: a rupee
#    sign or a long dash would come out as a black box. DejaVu Sans knows many more
#    signs, and its files come with matplotlib, so no font file has to be kept here.
FONT = "ReportSans"
FONT_BOLD = "ReportSans-Bold"
FONT_FOLDER = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
#    Two requests can ask for their first PDF at the same moment: one of them
#    registers the fonts, the other waits for it
FONT_LOCK = threading.Lock()


def register_fonts() -> None:
    with FONT_LOCK:
        # a font is registered once; after that this does nothing
        if FONT in pdfmetrics.getRegisteredFontNames():
            return
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_FOLDER / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONT_FOLDER / "DejaVuSans-Bold.ttf")))


# 5. The styles of the text
TITLE = ParagraphStyle("title", fontName=FONT_BOLD, fontSize=18, leading=23, textColor=INK)
SUBTITLE = ParagraphStyle(
    "subtitle", fontName=FONT, fontSize=8.5, leading=12, textColor=INK_SECONDARY, spaceAfter=4
)
HEADING = ParagraphStyle(
    "heading", fontName=FONT_BOLD, fontSize=13, leading=17, textColor=INK,
    spaceBefore=16, spaceAfter=6, keepWithNext=True,
)
BODY = ParagraphStyle("body", fontName=FONT, fontSize=9.5, leading=14, textColor=INK, spaceAfter=7)
SMALL = ParagraphStyle(
    "small", fontName=FONT, fontSize=7.5, leading=10.5, textColor=INK_SECONDARY, spaceAfter=3
)
SMALL_BOLD = ParagraphStyle("small_bold", parent=SMALL, fontName=FONT_BOLD, textColor=INK, spaceBefore=5)
TABLE_TITLE = ParagraphStyle(
    "table_title", fontName=FONT_BOLD, fontSize=9.5, leading=13, textColor=INK,
    spaceBefore=9, spaceAfter=4, keepWithNext=True,
)
CELL = ParagraphStyle("cell", fontName=FONT, fontSize=7.5, leading=9.5, textColor=INK)
CELL_RIGHT = ParagraphStyle("cell_right", parent=CELL, alignment=TA_RIGHT)
HEAD_CELL = ParagraphStyle("head_cell", parent=CELL, fontName=FONT_BOLD)
HEAD_CELL_RIGHT = ParagraphStyle("head_cell_right", parent=HEAD_CELL, alignment=TA_RIGHT)


# 6. One piece of text for the page.
#    The page reads marks like <b> as commands. escape() turns every such sign into a
#    plain letter first, so a report can never change how its own page is laid out.
#    Signs that cannot be printed at all (control characters) are taken out before that.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    clean = CONTROL_CHARACTERS.sub("", str(text)).replace("\t", " ")
    safe = escape(clean).replace("\n", "<br/>")
    return Paragraph(safe, style)


# 7. A long text: an empty line starts a new paragraph
def paragraphs(text: str, style: ParagraphStyle) -> list:
    result = []
    for part in re.split(r"\n\s*\n", str(text)):
        if part.strip():
            result.append(paragraph(part.strip(), style))
    return result


# 8. Cut the value columns of a table into parts of at most MAX_VALUE_COLUMNS.
#    Returns a list of (first column number, last column number + 1).
def column_parts(column_count: int) -> list[tuple[int, int]]:
    value_columns = column_count - 1
    if value_columns <= MAX_VALUE_COLUMNS:
        return [(1, column_count)]
    parts = []
    for start in range(1, column_count, MAX_VALUE_COLUMNS):
        parts.append((start, min(start + MAX_VALUE_COLUMNS, column_count)))
    return parts


# 9. One cell of a row; a row that is shorter than the heading gets an empty cell
def cell_of(row: list[str], number: int) -> str:
    if number < len(row):
        return row[number]
    return ""


# 10. One table of the report: its title, the table itself (in parts when it is wide)
#     and the note that says where the numbers come from
def table_block(table) -> list:
    result = []
    parts = column_parts(len(table.columns))
    # a table of two columns is a list of names and texts: both are read from the left.
    # In a wider table the value columns hold numbers: they are set to the right.
    numbers = len(table.columns) > 2

    for place, (start, end) in enumerate(parts, start=1):
        title = table.title
        if len(parts) > 1:
            title = f"{table.title} (part {place} of {len(parts)})"
        result.append(paragraph(title, TABLE_TITLE))

        # 10a. the cells: the first column, then the value columns of this part
        wanted = [0] + list(range(start, end))
        value_style = CELL_RIGHT if numbers else CELL
        head_style = HEAD_CELL_RIGHT if numbers else HEAD_CELL
        cells = [[paragraph(cell_of(table.columns, 0), HEAD_CELL)]]
        for number in wanted[1:]:
            cells[0].append(paragraph(cell_of(table.columns, number), head_style))
        for row in table.rows:
            line = [paragraph(cell_of(row, 0), CELL)]
            for number in wanted[1:]:
                line.append(paragraph(cell_of(row, number), value_style))
            cells.append(line)

        # 10b. the widths: the first column is wider, the others share the rest
        value_count = len(wanted) - 1
        if value_count == 0:
            widths = [TEXT_WIDTH]
        else:
            share = FIRST_COLUMN_SHARE if numbers else FIRST_COLUMN_SHARE_OF_TWO
            first_width = TEXT_WIDTH * share
            widths = [first_width] + [(TEXT_WIDTH - first_width) / value_count] * value_count

        # 10c. thin grey lines; the heading is repeated when the table goes on to a new page.
        #      splitInRow: a row that is taller than a page is cut and goes on on the next
        #      page. Without it one very long cell would stop the whole PDF.
        drawn = Table(cells, colWidths=widths, repeatRows=1, splitInRow=1)
        drawn.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), HEAD_FILL),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.6, HEAD_LINE),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        result.append(drawn)

    if table.note:
        result.append(Spacer(1, 3))
        result.append(paragraph(table.note, SMALL))
    return result


# 11. The charts of one section: the pictures two by two, then their notes.
#     A chart that cannot be drawn is left out; its numbers are in the table anyway.
def chart_block(charts) -> list:
    pictures = []
    notes = []
    for chart in charts:
        # the chart as plain data: the numbers become text again, as they were saved
        picture = chart_image_service.draw_chart(chart.model_dump(mode="json"))
        if picture is None:
            continue
        pictures.append(Image(BytesIO(picture), width=CHART_WIDTH, height=CHART_HEIGHT))
        # the charts of one section share one note: it is written once
        if chart.note and chart.note not in notes:
            notes.append(chart.note)
    if not pictures:
        return []

    # 11a. rows of two pictures; an empty cell fills a row that has only one
    rows = []
    for start in range(0, len(pictures), CHARTS_PER_ROW):
        row = pictures[start:start + CHARTS_PER_ROW]
        while len(row) < CHARTS_PER_ROW:
            row.append("")
        rows.append(row)
    grid = Table(rows, colWidths=[CHART_WIDTH + CHART_GAP / 2] * CHARTS_PER_ROW)
    grid.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ]
        )
    )

    result = [paragraph("Charts", TABLE_TITLE), grid]
    for note in notes:
        result.append(paragraph(note, SMALL))
    result.append(paragraph(CHART_RULE, SMALL))
    return result


# 12. One section: the heading, what the reader must know, the text, the tables, the charts
def section_block(section) -> list:
    result = [paragraph(section.title, HEADING)]
    if section.note:
        result.append(paragraph(section.note, SMALL))
    result += paragraphs(section.text, BODY)
    for table in section.tables:
        result += table_block(table)
    result += chart_block(section.charts)
    return result


# 13. A heading with a list of sentences under it. Nothing at all when the list is empty.
def list_block(title: str, lines: list[str], style: ParagraphStyle = BODY) -> list:
    if not lines:
        return []
    result = [paragraph(title, HEADING)]
    for line in lines:
        result.append(paragraph(line, style))
    return result


# 14. The sources: every footnote with the place its numbers come from, and the
#     source lines that were used. The marks [1], [2] in the text point here.
def sources_block(footnotes) -> list:
    if not footnotes:
        return []
    result = [paragraph("Sources", HEADING)]
    for footnote in footnotes:
        result.append(paragraph(f"[{footnote.number}] {footnote.origin}", SMALL_BOLD))
        for line in footnote.lines:
            result.append(paragraph(line, SMALL))
    return result


# 15. The name of the file. Only letters, digits, dots and dashes of the ticker are
#     kept, so the name can never hold a path or a quote.
def pdf_file_name(ticker: str, generated_at: datetime) -> str:
    safe_ticker = re.sub(r"[^A-Za-z0-9.-]", "", ticker) or "company"
    return f"report-{safe_ticker}-{generated_at:%Y-%m-%d}.pdf"


# 16. The saved report in its known shape: the same shape the API sends.
#     A report saved before charts existed has no charts: it gets an empty list here,
#     and its PDF has none. Raises ValidationError when the content is not a report.
def read_content(content: dict) -> ReportContent:
    return ReportContent.model_validate(content)


# 17. Build the PDF of one finished report
def build_pdf(report: ReportContent) -> bytes:
    register_fonts()
    generated = show_time(report.generated_at)

    # 17a. the pieces of the document, from the top to the bottom
    story = [
        paragraph(report.company_name, TITLE),
        paragraph(f"{report.ticker} · Research report · Generated {generated}", SUBTITLE),
        paragraph(f"Built from: {report.level}", SUBTITLE),
    ]
    for section in report.sections:
        story += section_block(section)
    story += list_block("Missing parts", report.missing)
    story += list_block("Notes about the data", report.notes)
    story += sources_block(report.footnotes)
    story += list_block("Disclosures", report.disclosures)

    # 17b. the line at the foot of every page: whose report, when it was made, the page
    owner = f"{report.company_name[:70]} ({report.ticker[:30]})"

    def foot(canvas, document) -> None:
        canvas.saveState()
        canvas.setFont(FONT, 7)
        canvas.setFillColor(INK_SECONDARY)
        canvas.drawString(MARGIN, 30, f"{owner} · generated {generated}")
        canvas.drawRightString(PAGE_WIDTH - MARGIN, 30, f"Page {document.page}")
        canvas.restoreState()

    # 17c. lay the pieces out on pages and give back the bytes of the file
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=BOTTOM_MARGIN,
        title=f"{report.company_name} ({report.ticker}) - research report",
        author="AI Financial Research",
    )
    document.build(story, onFirstPage=foot, onLaterPages=foot)
    return buffer.getvalue()


# 18. Our own error: this report has no PDF (yet). The message is written for the user.
class ReportNotReadyError(Exception):
    pass


# 19. The PDF of one saved report: the name of the file and its bytes.
#     The caller has already made sure that the report belongs to the user's organization.
def export_pdf(saved: SavedReport) -> tuple[str, bytes]:
    if saved.status == STATUS_FAILED:
        raise ReportNotReadyError("The report could not be built, so there is no PDF of it")
    if saved.status != STATUS_DONE or not saved.content:
        raise ReportNotReadyError("The report is not ready yet")
    try:
        report = read_content(saved.content)
    except ValidationError:
        # a saved report that does not have the shape of a report cannot be laid out
        raise ReportNotReadyError("The saved report cannot be shown as a PDF")
    try:
        data = build_pdf(report)
    except LayoutError:
        # a piece that fits on no page: the user gets a plain sentence, not a raw error
        raise ReportNotReadyError("The saved report cannot be shown as a PDF")
    return pdf_file_name(report.ticker, report.generated_at), data
