# 1. Imports
from datetime import datetime

from pydantic import BaseModel, ConfigDict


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