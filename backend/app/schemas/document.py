# 1. Imports
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# 2. What the API tells the user about one document.
#    The file hash and the path on disk are not here: the user does not need them.
class DocumentInfo(BaseModel):
    # lets pydantic read the values straight from the Document database row
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_size: int
    # processing, ready or failed
    status: str
    # filled only when the status is "failed"
    error_message: str | None
    # the next three are filled only when the status is "ready"
    page_count: int | None
    # pages with no text: they cannot be searched
    empty_pages: list[int] | None
    # pages read by OCR: a number from these pages can be misread
    ocr_pages: list[int] | None
    # how many searchable pieces the document was cut into
    chunk_count: int | None
    created_at: datetime
    processed_at: datetime | None
    # the company this document is about, for example the company whose annual report
    # it is. Both are empty until the document is linked (PUT /documents/{id}/company,
    # or the annual report reader after it proved numbers of a company in the document).
    company_id: int | None = None
    company_ticker: str | None = None


# 3. What the user sends to PUT /documents/{id}/company
class DocumentCompanyRequest(BaseModel):
    # the ticker of the company the document is about, for example INFY.NS
    ticker: str = Field(min_length=1, max_length=20)