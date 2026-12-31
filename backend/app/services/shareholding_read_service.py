# Reads the shareholding pattern of a company from an uploaded annual report and
# saves it: document -> every page -> the table reader -> checks -> database.
# Code alone reads the table (shareholding_service): no LLM call and no embedding
# call is made here, so reading costs nothing.

# 1. Imports
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations import vector_store_client
from app.integrations.market_data_client import QUARTER_STATEMENT
from app.models.user import User
from app.repositories import (
    company_repository,
    document_repository,
    financial_upload_repository,
    shareholding_repository,
)
from app.services import bank_ratio_service, chunk_service, company_service, shareholding_service
from app.services.annual_report_service import NAME_PAGES, PageNote, known_values
from app.services.shareholding_service import HoldingTable


# 2. Our own errors. The messages are safe to show to the user.
#    the report cannot be read at all
class ShareholdingError(Exception):
    pass


#    this user may not replace or delete the table that is already there
class ShareholdingPermissionError(Exception):
    pass


# 3. Same rule as for the numbers of the annual report: a table that is already there
#    may only be replaced or deleted by the person who read it in, or by an admin.
#    When nothing is there yet, every member of the organization may read a report.
#    Why: the table goes into the summary and the report the whole organization sees.
def check_may_change(existing_rows, user: User) -> None:
    if user.role == "admin":
        return
    for row in existing_rows:
        if row.created_by != user.id:
            raise ShareholdingPermissionError(
                "Only the person who read this table in or an admin can change it"
            )


# 4. The result of reading one report
@dataclass
class HoldingReadResult:
    ticker: str
    document_id: int
    # the tables that were saved, the newest date first
    tables: list[HoldingTable]
    # one note for every table that was found, accepted or refused
    pages: list[PageNote]


#    The name of the table in the notes
GROUP = "shareholding pattern"
#    How many pages of the report are fetched from the vector store in one request
PAGES_PER_REQUEST = 50

NO_PAGE_COUNT = "The pages of this document are not counted. Upload the file again."
OCR_PAGE = "The page was read by OCR, and a misread digit cannot be ruled out"
TWO_TABLES_DIFFER = "Another page of the report prints a different table for the same date"


# 5. What we already know about the company: its year ends and its number of shares
#    at each of them. Both come from the market data and from the uploaded file.
def known_facts(db: Session, user: User, company) -> tuple[list[date], dict[date, Decimal]]:
    market_records = company_repository.get_financial_records(db, company.id)
    uploaded_records = []
    upload = financial_upload_repository.get_upload(db, user.organization_id, company.id)
    if upload is not None:
        saved = financial_upload_repository.get_records(db, upload.id)
        # the quarters of the file are left out: a quarter end is not a year end
        uploaded_records = [
            record for record in saved if record.statement != QUARTER_STATEMENT
        ]

    known_years = sorted(
        set(known_values("revenue", market_records, uploaded_records))
        | set(known_values("net_income", market_records, uploaded_records)),
        reverse=True,
    )
    known_shares = known_values("shares", market_records, uploaded_records)
    return known_years, known_shares


# 6. Look at every page of the document. Returns the tables that passed every check,
#    a note for every table that was found, and the text of the pages that can name
#    the company: the first pages of the report and every page with a table.
def scan_pages(
    user: User, document, known_years: list[date], known_shares: dict[date, Decimal]
) -> tuple[list[HoldingTable], list[PageNote], list[str]]:
    tables = []
    notes = []
    name_pages = []
    for first_page in range(1, document.page_count + 1, PAGES_PER_REQUEST):
        last_page = min(first_page + PAGES_PER_REQUEST - 1, document.page_count)
        # raises VectorStoreError: then nothing is saved, and nothing was paid
        stored_pages = vector_store_client.get_pages_pieces(
            user.organization_id, document.id, first_page, last_page
        )
        for stored in stored_pages:
            # the page as it was printed: without the lines that were repeated when
            # it was cut into pieces (a repeated row would be counted twice)
            page_lines = chunk_service.join_pieces(stored.pieces, stored.has_table)
            results = shareholding_service.read_page_tables(page_lines, known_years, known_shares)
            if stored.page_number <= NAME_PAGES or results:
                name_pages.append("\n".join(page_lines))

            for result in results:
                accepted = result.accepted
                reason = result.reason
                # a page read by OCR is not used: a category name that was misread
                # passes every check of the numbers
                if accepted and stored.from_ocr:
                    accepted = False
                    reason = OCR_PAGE
                notes.append(PageNote(GROUP, stored.page_number, accepted, reason))
                if accepted:
                    result.table.page_number = stored.page_number
                    result.table.document_id = document.id
                    tables.append(result.table)
    return tables, notes, name_pages


# 7. One table for every date. The same table on a second page is kept once. Two
#    different tables for one date mean we cannot tell which one is the company's
#    own: none of them is used, and the notes say so.
def one_table_per_date(
    tables: list[HoldingTable], notes: list[PageNote]
) -> list[HoldingTable]:
    by_date = {}
    doubtful = set()
    for table in tables:
        first = by_date.get(table.period_end)
        if first is None:
            by_date[table.period_end] = table
        elif not shareholding_service.same_table(first, table):
            doubtful.add(table.period_end)

    #    the notes say what happened: a page whose table was not used is not "accepted"
    doubtful_pages = {table.page_number for table in tables if table.period_end in doubtful}
    for note in notes:
        if note.accepted and note.page_number in doubtful_pages:
            note.accepted = False
            note.reason = TWO_TABLES_DIFFER

    kept = [table for period_end, table in by_date.items() if period_end not in doubtful]
    return sorted(kept, key=lambda table: table.period_end, reverse=True)


# 8. Read the shareholding pattern of one company from one uploaded annual report and
#    save it. This is the one function the route calls.
def read_shareholding(db: Session, user: User, ticker: str, document_id: int) -> HoldingReadResult:
    # 8a. the document must belong to the user's organization and be ready.
    #     A document of another organization is simply "not found".
    document = document_repository.get_document(db, user.organization_id, document_id)
    if document is None:
        raise ShareholdingError("Document not found")
    if document.status != document_repository.STATUS_READY:
        raise ShareholdingError("The document is not ready yet")
    if not document.page_count:
        raise ShareholdingError(NO_PAGE_COUNT)

    # 8b. the company (this also refreshes the market data we compare with)
    #     raises CompanyNotFoundError or MarketDataError
    company = company_service.get_company(db, ticker)

    # 8c. a table that is already there may only be replaced by its owner or an admin
    existing = shareholding_repository.get_rows(db, user.organization_id, company.id)
    check_may_change(existing, user)

    # 8d. every page of the report
    known_years, known_shares = known_facts(db, user, company)
    tables, notes, name_pages = scan_pages(user, document, known_years, known_shares)

    # 8e. the report must name the company, on its first pages or on the page of a
    #     table: the report of another company is not read by mistake
    if tables and not bank_ratio_service.names_company(name_pages, company.name):
        raise ShareholdingError(
            f"The report does not name {company.name}, so its shareholding pattern "
            "is not read from it"
        )

    # 8f. one table for every date, saved with its page; one commit for all of them
    tables = one_table_per_date(tables, notes)
    for table in tables:
        shareholding_repository.save_table(
            db,
            organization_id=user.organization_id,
            company_id=company.id,
            document_id=document.id,
            created_by=user.id,
            period_end=table.period_end,
            page_number=table.page_number,
            rows=table.rows,
        )
    db.commit()

    return HoldingReadResult(
        ticker=company.ticker, document_id=document.id, tables=tables, pages=notes
    )


# 9. Delete the shareholding pattern of one company. True when something was deleted.
def delete_shareholding(db: Session, user: User, ticker: str) -> bool:
    # no outside call here: we only look in our own database
    company = company_repository.get_company_by_ticker(db, ticker.strip().upper())
    if company is None:
        return False
    # only the owner or an admin may delete
    existing = shareholding_repository.get_rows(db, user.organization_id, company.id)
    check_may_change(existing, user)

    deleted = shareholding_repository.delete_rows(db, user.organization_id, company.id)
    db.commit()
    return deleted
