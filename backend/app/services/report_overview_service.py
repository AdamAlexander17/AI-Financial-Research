# This file finds the text for the "Business overview" section of a report:
# pieces of the company's own annual report, found by the document search.
# Only a document that is linked to the company is used (see document_company_service).
# No LLM call happens here. The only paid step is one small embedding per question.

# 1. Imports
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy.orm import Session

from app.integrations.embedding_client import EmbeddingError
from app.integrations.vector_store_client import VectorStoreError
from app.models.company import Company
from app.models.document import Document
from app.models.user import User
from app.repositories import annual_report_repository
from app.services import document_company_service, search_service

logger = logging.getLogger(__name__)


# 2. What the search is asked. Each question finds another part of what a company
#    writes about itself. They are fixed: no text from a user or a file goes into them.
QUESTIONS = [
    "what the company does: its business, products and services",
    "business segments, customers and the markets the company sells in",
    "manufacturing plants, offices, locations and number of employees",
]

# 3. Limits that keep the cost of the section small and fixed
MAX_PIECES = 6          # at most this many pieces of text go to the LLM
MAX_PIECE_CHARS = 2000  # a longer piece is cut


# 4. One piece of text from the annual report, with the page it stands on
@dataclass
class OverviewPiece:
    page_number: int           # the page of the PDF file, counted from 1
    printed_page: str | None   # the page number printed on that page, when there is one
    text: str


# 5. Everything the overview section is written from
@dataclass
class Overview:
    pieces: list[OverviewPiece] = field(default_factory=list)
    # the document the pieces come from; empty when there is none
    document_id: int | None = None
    filename: str = ""
    uploaded_at: datetime | None = None
    # the year the document reports on: the newest year of the numbers that the annual
    # report reader read from it and checked. None when no numbers were read from it:
    # then the document was linked to the company by a user, and the year is not known.
    period_end: date | None = None
    # why there are no pieces. Written by our code, shown in the report.
    missing: str = ""


# 6. The sentences for a missing overview
NO_DOCUMENT = (
    "Business overview: not available. No annual report of this company was uploaded "
    "and linked to it."
)
NO_TEXT_FOUND = (
    "Business overview: not available, no fitting text was found in the uploaded annual report."
)
NO_SEARCH = "Business overview: not available, the document search could not be reached."


# 7. Tidy a piece before it is shown to the LLM. The text comes from an uploaded file,
#    so it is untrusted.
#    - Line breaks become spaces: every source is one line for the LLM, and a piece
#      must not be able to start a line of its own.
#    - Anything that looks like one of our source tags ([S12]) is taken out: a piece
#      must not be able to pose as another source.
LOOKS_LIKE_A_TAG = re.compile(r"\[\s*S\s*\d+[^\]]*\]", re.IGNORECASE)


def clean_piece(text: str) -> str:
    text = LOOKS_LIKE_A_TAG.sub(" ", text)
    text = " ".join(text.split())
    return text[:MAX_PIECE_CHARS]


# 8. Choose the pieces: the best hit of every question first, then the second best
#    of every question, and so on. So no question takes all the room.
#    A chunk is taken once, even when two questions found it.
#    Left out: a chunk with a table (rows of numbers say nothing about what a company
#    does) and a chunk read by OCR (a scanned page can be misread).
def choose_pieces(hits_per_question: list[list]) -> list[OverviewPiece]:
    pieces = []
    taken = set()
    longest = max((len(hits) for hits in hits_per_question), default=0)
    for place in range(longest):
        for hits in hits_per_question:
            if place >= len(hits) or len(pieces) >= MAX_PIECES:
                continue
            hit = hits[place]
            if hit.has_table or hit.from_ocr or hit.chunk_index in taken:
                continue
            text = clean_piece(hit.text)
            if not text:
                continue
            taken.add(hit.chunk_index)
            pieces.append(OverviewPiece(hit.page_number, hit.printed_page, text))
    return pieces


# 8b. The year each document reports on, for the documents we know it of: the newest
#     year of the numbers that were read from the document for this company. These
#     numbers were checked against numbers we already had, so they also prove that the
#     document is about this company.
def report_years(db: Session, organization_id: int, company_id: int) -> dict[int, date]:
    years = {}
    for value in annual_report_repository.get_values(db, organization_id, company_id):
        known = years.get(value.document_id)
        if known is None or value.period_end > known:
            years[value.document_id] = value.period_end
    return years


# 8c. Choose one of the linked documents (they come newest upload first). Two reports
#     of different years can say different things, so:
#     - the year of every document is known: the report of the newest year;
#     - else: the newest upload. A year we do not know cannot be compared.
def choose_document(documents: list[Document], years: dict[int, date]) -> Document:
    for document in documents:
        if document.id not in years:
            return documents[0]
    best = documents[0]
    for document in documents:
        if years[document.id] > years[best.id]:
            best = document
    return best


# 9. Find the text for the overview of one company, for one user.
#    A used-up budget is not caught here: it stops the whole report (see report_service).
def find_overview(db: Session, user: User, company: Company) -> Overview:
    # 9a. the documents of the user's own organization that are linked to the company
    documents = document_company_service.documents_of_company(
        db, user.organization_id, company.id
    )
    if not documents:
        return Overview(missing=NO_DOCUMENT)
    years = report_years(db, user.organization_id, company.id)
    document = choose_document(documents, years)

    # 9b. one search per question, only inside that document
    hits_per_question = []
    try:
        for question in QUESTIONS:
            hits_per_question.append(
                search_service.search_documents(db, user, question, document_ids=[document.id])
            )
    except (EmbeddingError, VectorStoreError):
        # the overview is extra: the report is still written without it
        logger.warning("overview search failed", extra={"data": {"document_id": document.id}})
        return Overview(missing=NO_SEARCH)

    # 9c. the pieces, or the reason why there are none
    pieces = choose_pieces(hits_per_question)
    if not pieces:
        return Overview(missing=NO_TEXT_FOUND)
    return Overview(
        pieces=pieces,
        document_id=document.id,
        filename=document.filename,
        uploaded_at=document.created_at,
        period_end=years.get(document.id),
    )
