# 1. Imports
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.document import DocumentInfo
from app.services import document_service, pdf_service
from app.integrations.vector_store_client import VectorStoreError
from app.services.document_service import DocumentBusyError, DocumentError, DocumentPermissionError

# 2. Router
router = APIRouter(prefix="/documents", tags=["documents"])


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

    return document


# 4. All documents of my organization, newest first (login required)
@router.get("", response_model=list[DocumentInfo])
def list_documents(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return document_service.list_documents(db, current_user)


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
    return document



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
