# 1. Imports
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.integrations.market_data_client import CompanyNotFoundError, MarketDataError
from app.models.user import User
from app.schemas.document import DocumentCompanyRequest, DocumentInfo
from app.services import document_company_service, document_service, pdf_service
from app.integrations.vector_store_client import VectorStoreError
from app.services.document_company_service import DocumentLinkError, DocumentLinkPermissionError
from app.services.document_service import DocumentBusyError, DocumentError, DocumentPermissionError

# 2. Router
router = APIRouter(prefix="/documents", tags=["documents"])


# 2b. Helper: the answer for one document.
#     The document row holds only the id of its company, so the ticker is looked up.
def to_info(db: Session, document) -> DocumentInfo:
    info = DocumentInfo.model_validate(document)
    info.company_ticker = document_company_service.company_ticker(db, document)
    return info


# 3. Upload a PDF (login required).
#    The answer comes at once. Reading the file happens afterwards, in the background.
#    202 = "accepted, we are working on it". 200 = "you already uploaded this file".
@router.post("", response_model=DocumentInfo, status_code=status.HTTP_202_ACCEPTED)
def upload_document(
    file: UploadFile,
    background_tasks: BackgroundTasks,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 3a. read the file into memory, but never more than the limit plus one byte.
    #     The one extra byte tells us "this file is too large" without loading all of it.
    data = file.file.read(pdf_service.MAX_FILE_BYTES + 1)

    # 3b. check the file, make the hash, save the file and the database row
    try:
        document, is_new = document_service.upload_document(db, current_user, file.filename, data)
    except DocumentError as error:
        # a file we cannot accept: tell the user why
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))

    # 3c. a new file: read it after this answer has been sent
    if is_new:
        background_tasks.add_task(document_service.process_document, document.id)
    else:
        # the same file was uploaded before: nothing new to do
        response.status_code = status.HTTP_200_OK

    return to_info(db, document)


# 4. All documents of my organization, newest first (login required)
@router.get("", response_model=list[DocumentInfo])
def list_documents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    documents = document_service.list_documents(db, current_user)
    return [to_info(db, document) for document in documents]


# 5. One document: used to ask "is my file ready yet?" (login required)
@router.get("/{document_id}", response_model=DocumentInfo)
def get_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = document_service.get_document(db, current_user, document_id)

    # a document of another organization is also "not found":
    # we do not even tell that it exists
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return to_info(db, document)



# 6. Delete one document with everything that was made from it (login required).
#    204 = "done, nothing to send back".
@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        deleted = document_service.delete_document(db, current_user, document_id)
    except DocumentPermissionError as error:
        # the document exists in my organization, but it is not mine to delete
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))
    except DocumentBusyError as error:
        # the file is still being read
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    except VectorStoreError:
        # the search index could not be reached: nothing was deleted
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The search index is not available. Nothing was deleted. Please try again later.",
        )

    # a document of another organization is also "not found"
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# 7. Say which company a document is about, for example whose annual report it is
#    (login required). The report of that company then takes the text of its business
#    overview from this document. Only the uploader or an admin may do this, and the
#    document must name the company on its first pages.
@router.put("/{document_id}/company", response_model=DocumentInfo)
def link_document_to_company(
    document_id: int,
    data: DocumentCompanyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        document = document_company_service.link_company(
            db, current_user, document_id, data.ticker
        )
    except DocumentLinkPermissionError as error:
        # the document exists in my organization, but it is not mine to change
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))
    except DocumentLinkError as error:
        # not ready yet, or the document does not name this company
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    except CompanyNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    except MarketDataError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Market data is unavailable right now",
        )
    except VectorStoreError:
        # the pages could not be read: nothing was changed
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The search index is not available. Nothing was changed. Please try again later.",
        )

    # a document of another organization is also "not found"
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return to_info(db, document)


# 8. Take the link between a document and its company away (login required).
#    The document itself and the numbers read from it stay.
@router.delete("/{document_id}/company", response_model=DocumentInfo)
def unlink_document_from_company(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        document = document_company_service.unlink_company(db, current_user, document_id)
    except DocumentLinkPermissionError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error))

    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return to_info(db, document)
