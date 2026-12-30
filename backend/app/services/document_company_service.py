# This file says which company an uploaded document is about.
# A document can be linked to one company, for example an annual report to the company
# that published it. The report of a company takes the text of its business overview
# only from documents that are linked to that company.
# The link is made in two ways:
#   - by hand: the person who uploaded the document, or an admin, names the ticker;
#   - by the annual report reader: after it has proven numbers of a company on the
#     pages of a document, when the document has no company yet.

# 1. Imports
from sqlalchemy.orm import Session

from app.integrations import vector_store_client
from app.models.document import Document
from app.models.user import User
from app.repositories import company_repository, document_repository
from app.services import bank_ratio_service, company_service


# 2. Our own errors. The messages are safe to show to the user.
#    the link cannot be made: the document is not ready, or it does not name the company
class DocumentLinkError(Exception):
    pass


#    this user may not change the document
class DocumentLinkPermissionError(Exception):
    pass


# 3. The name of the company is looked for on this many pages at the start of the document
NAME_PAGES = 10


# 4. Same rule as for deleting a document: only the person who uploaded it, or an
#    admin of the organization, may change it.
def check_may_change(document: Document, user: User) -> None:
    if document.uploaded_by != user.id and user.role != "admin":
        raise DocumentLinkPermissionError(
            "Only the person who uploaded the document or an admin can link it to a company"
        )


# 5. Does the document name the company on its first pages?
#    Reading the pages is a plain read from the vector database: no search, no cost.
#    All pages come in one request.
def names_company(organization_id: int, document: Document, company_name: str) -> bool:
    last_page = min(NAME_PAGES, document.page_count or NAME_PAGES)
    page_texts = vector_store_client.get_pages_text(organization_id, document.id, 1, last_page)
    return bank_ratio_service.names_company(page_texts, company_name)


# 6. Link a document to a company by hand.
#    Returns None when the user's organization has no such document.
#    Raises CompanyNotFoundError or MarketDataError for the ticker (from company_service).
def link_company(db: Session, user: User, document_id: int, ticker: str) -> Document | None:
    # 6a. only inside the user's own organization
    document = document_repository.get_document(db, user.organization_id, document_id)
    if document is None:
        return None

    # 6b. only the uploader or an admin
    check_may_change(document, user)

    # 6c. the pages must be readable, so the document must be ready
    if document.status != document_repository.STATUS_READY:
        raise DocumentLinkError("The document is not ready yet")

    # 6d. the company behind the ticker
    company = company_service.get_company(db, ticker)

    # 6e. a wrong link would put the text of another company into a report, so the
    #     document must at least name the company
    if not names_company(user.organization_id, document, company.name):
        raise DocumentLinkError(
            f"The first {NAME_PAGES} pages of the document do not name {company.name}, "
            "so it was not linked to this company"
        )

    # 6f. save the link
    document_repository.set_company(db, document, company.id)
    db.commit()
    return document


# 7. Take the link of a document away.
#    Returns None when the user's organization has no such document.
def unlink_company(db: Session, user: User, document_id: int) -> Document | None:
    document = document_repository.get_document(db, user.organization_id, document_id)
    if document is None:
        return None
    check_may_change(document, user)

    document_repository.set_company(db, document, None)
    db.commit()
    return document


# 8. Called by the annual report reader after it proved numbers of a company on the
#    pages of a document. It fills an empty link and never changes one that is there:
#    changing a link is for the uploader or an admin (section 6).
#    No commit here: the reader commits the numbers and the link together.
def link_if_empty(db: Session, document: Document, company_id: int) -> None:
    if document.company_id is None:
        document_repository.set_company(db, document, company_id)


# 9. The ticker of the company a document is linked to, or None.
#    The document row holds only the id of the company; the API shows the ticker.
def company_ticker(db: Session, document: Document) -> str | None:
    if document.company_id is None:
        return None
    company = company_repository.get_company_by_id(db, document.company_id)
    if company is None:
        return None
    return company.ticker


# 10. The documents a report of this company may take text from: linked to the
#     company, ready to search, of this organization only. Newest first.
def documents_of_company(db: Session, organization_id: int, company_id: int) -> list[Document]:
    return document_repository.list_company_documents(db, organization_id, company_id)
