# The shapes of a report as the API sends it.

# 1. Imports
from datetime import datetime

from pydantic import BaseModel, ConfigDict


# 2. One table of a report. Every cell is finished text.
class ReportTableInfo(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[str]]
    # where the numbers come from
    note: str


# 3. One section: a heading, the checked text and the tables
class ReportSectionInfo(BaseModel):
    key: str
    title: str
    # the text with footnote marks like [1]; "" when there is no text
    text: str
    tables: list[ReportTableInfo]
    # how many paragraphs the checks took out of this section
    removed_paragraphs: int
    # what the reader must know about this section; "" when there is nothing.
    # A report saved before this field existed has none, so it has a default.
    note: str = ""


# 4. One footnote: where the numbers come from, and the source lines that were used
class FootnoteInfo(BaseModel):
    number: int
    origin: str
    lines: list[str]


# 5. The finished report
class ReportContent(BaseModel):
    ticker: str
    company_name: str
    generated_at: datetime
    # what the report is built from: market data only, or also uploaded files
    level: str
    sections: list[ReportSectionInfo]
    footnotes: list[FootnoteInfo]
    # parts that are missing, and why
    missing: list[str]
    # what the reader must know about the data
    notes: list[str]
    disclosures: list[str]
    # how many times the checks sent text back to the LLM
    rewrites: int


# 6. One line of the list of reports: no content, so the list stays small
class ReportListItem(BaseModel):
    # lets pydantic read the values straight from the database row
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticker: str
    # pending, running, done or failed
    status: str
    # filled only when the status is "failed"
    error: str | None
    created_at: datetime
    finished_at: datetime | None


# 7. One report: the same, with the content when the status is "done"
class ReportInfo(ReportListItem):
    content: ReportContent | None
