# 1. Imports
import hashlib
import logging
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import ROOT_DIR, settings
from app.core.database import SessionLocal
from app.integrations import vector_store_client
from app.integrations.embedding_client import EmbeddingError
from app.integrations.vector_store_client import ChunkPoint, VectorStoreError
from app.models.document import Document
from app.models.user import User
from app.repositories import document_repository
from app.services import chunk_service, embedding_service, pdf_service, sparse_service
from app.services.pdf_service import PdfError
from app.services.usage_service import BudgetExceededError

logger = logging.getLogger(__name__)

# 2. The background job has no request, so it opens its own database session.
#    It is a variable so that the tests can point it at the test database.
open_session = SessionLocal


# 3. Error for an upload we cannot accept. The message is safe to show to the user.
class DocumentError(Exception):
    pass


# 4. Where a file is kept on disk: uploads/<organization id>/<file hash>.pdf
#    The name on disk is built from our own values only, never from the name the user
#    sent. So a name like "..\\..\\secret" cannot write outside the upload folder.
def file_path(organization_id: int, file_hash: str) -> Path:
    return ROOT_DIR / settings.upload_dir / str(organization_id) / f"{file_hash}.pdf"


# 5. The name we show to the user: no folders, not longer than the column
def clean_filename(filename: str | None) -> str:
    name = (filename or "").replace("\\", "/").split("/")[-1].strip()
    if not name:
        name = "document.pdf"
    return name[:255]


# 6. Checks that are quick enough to do before we answer the upload
def check_file(data: bytes) -> None:
    if len(data) == 0:
        raise DocumentError("The file is empty")
    if len(data) > pdf_service.MAX_FILE_BYTES:
        raise DocumentError(f"The file is larger than {pdf_service.MAX_FILE_MB} MB")
    if not data.startswith(b"%PDF-"):
        raise DocumentError("Only PDF files can be uploaded")


# 7. Take an uploaded file.
#    Returns the document and True when the file must now be read in the background,
#    or the document and False when this organization already has the same file.
def upload_document(db: Session, user: User, filename: str | None, data: bytes) -> tuple[Document, bool]:
    check_file(data)

    # 7a. the same bytes always give the same hash, whatever the file is called
    file_hash = hashlib.sha256(data).hexdigest()

    # 7b. the same file was uploaded before
    existing = document_repository.get_by_hash(db, user.organization_id, file_hash)
    if existing is not None:
        # still being read: leave it alone
        if existing.status == document_repository.STATUS_PROCESSING:
            return existing, False
        # ready and its chunks are in the search index: do not read it again
        if existing.status == document_repository.STATUS_READY and existing.chunk_count is not None:
            return existing, False
        # failed, or ready but never indexed: it gets a new try below (7d)

    # 7c. keep the file on disk, so the background job can read it
    path = file_path(user.organization_id, file_hash)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    # 7d. a file that failed or was never indexed gets a new try, a new file gets a new row
    if existing is not None:
        document_repository.mark_processing(db, existing)
        db.commit()
        return existing, True

    try:
        document = document_repository.create_document(
            db,
            organization_id=user.organization_id,
            uploaded_by=user.id,
            filename=clean_filename(filename),
            file_hash=file_hash,
            file_size=len(data),
        )
        db.commit()
    except IntegrityError:
        # 7e. two uploads of the same file at the same moment: the other one won
        db.rollback()
        existing = document_repository.get_by_hash(db, user.organization_id, file_hash)
        if existing is None:
            raise
        return existing, False
    return document, True


# 8. Cut the pages into chunks, make their vectors and store them in the vector database.
#    Returns the number of chunks.
def index_document(db: Session, document: Document, pages: list) -> int:
    # 8a. cut the pages into chunks of about 400 tokens
    chunks = chunk_service.make_chunks(pages)
    texts = [chunk.text for chunk in chunks]

    # 8b. the meaning of every chunk: one embedding per chunk (this is the part that costs money)
    dense_vectors = embedding_service.embed_texts(
        db,
        organization_id=document.organization_id,
        user_id=document.uploaded_by,
        texts=texts,
        purpose="document_chunks",
    )

    # 8c. put the facts, the text and both vectors of every chunk together
    points = []
    for chunk, dense in zip(chunks, dense_vectors):
        # the words of the chunk, for keyword search (no cost)
        sparse_indices, sparse_values = sparse_service.document_vector(chunk.text)
        points.append(
            ChunkPoint(
                organization_id=document.organization_id,
                document_id=document.id,
                chunk_index=chunk.chunk_index,
                page_number=chunk.page_number,
                printed_page=chunk.printed_page,
                text=chunk.text,
                token_count=chunk.token_count,
                has_table=chunk.has_table,
                from_ocr=chunk.from_ocr,
                dense=dense,
                sparse_indices=sparse_indices,
                sparse_values=sparse_values,
            )
        )

    # 8d. remove what an earlier try may have left, then store the new chunks
    vector_store_client.delete_document(document.organization_id, document.id)
    vector_store_client.save_chunks(points)
    return len(points)


# 9. Mark a document as failed. If chunks were already stored, they are removed,
#    so the vector database never holds chunks of a document that is not "ready".
def fail_document(db: Session, document: Document, message: str) -> None:
    db.rollback()
    try:
        vector_store_client.delete_document(document.organization_id, document.id)
    except VectorStoreError:
        # the vector database is down: nothing more we can do here
        pass
    document_repository.mark_failed(db, document, message)
    db.commit()


# 10. Read and index the file of a document. Runs in the background, after the upload
#     was answered. Whatever happens, the document ends as "ready" or "failed",
#     never stuck in "processing".
def process_document(document_id: int) -> None:
    db = open_session()
    try:
        document = document_repository.get_document_for_job(db, document_id)
        if document is None:
            return

        try:
            # 10a. read the text of every page
            data = file_path(document.organization_id, document.file_hash).read_bytes()
            pages = pdf_service.read_pdf(data)

            # 10b. chunks, vectors, vector database
            chunk_count = index_document(db, document, pages)
        except PdfError as error:
            # a file we cannot use: the message is written for the user
            fail_document(db, document, str(error))
            return
        except BudgetExceededError:
            fail_document(db, document, "The AI budget is used up, so the document could not be indexed")
            return
        except EmbeddingError:
            fail_document(db, document, "The document could not be indexed. Please try again later.")
            return
        except VectorStoreError:
            fail_document(db, document, "The search index is not available. Please try again later.")
            return
        except Exception:
            # anything else: log the details, show the user a general message
            logger.exception("document %s could not be processed", document_id)
            fail_document(db, document, "The file could not be processed")
            return

        # 10c. store what we found
        document_repository.mark_ready(
            db,
            document,
            page_count=len(pages),
            empty_pages=pdf_service.empty_page_numbers(pages),
            ocr_pages=[page.page_number for page in pages if page.from_ocr],
            chunk_count=chunk_count,
        )
        db.commit()
    finally:
        db.close()


# 11. One document of the user's organization, or None
def get_document(db: Session, user: User, document_id: int) -> Document | None:
    return document_repository.get_document(db, user.organization_id, document_id)


# 12. All documents of the user's organization
def list_documents(db: Session, user: User) -> list[Document]:
    return document_repository.list_documents(db, user.organization_id)



# 13. Called once when the server starts.
#     The background job lives inside the server. If the server stopped while a file
#     was being read, the job is gone but the document still says "processing".
#     Such a document is marked as failed, so the user can upload the file again.
def fail_interrupted_documents() -> int:
    db = open_session()
    try:
        # 13a. at start no job can be running, so every "processing" document is stuck
        documents = document_repository.list_processing(db)
        for document in documents:
            # 13b. remove half-written chunks and store a clear message
            fail_document(
                db,
                document,
                "The server stopped while the file was being read. Please upload it again.",
            )
        return len(documents)
    finally:
        db.close()


# 14. Errors for a delete that is not allowed. The messages are safe to show to the user.
class DocumentBusyError(Exception):
    pass


class DocumentPermissionError(Exception):
    pass


# 15. Delete one document of the user's organization: its chunks, its row and its file.
#     Returns False when the organization has no such document.
def delete_document(db: Session, user: User, document_id: int) -> bool:
    # 15a. only inside the user's own organization
    document = document_repository.get_document(db, user.organization_id, document_id)
    if document is None:
        return False

    # 15b. only the person who uploaded it, or an admin of the organization
    if document.uploaded_by != user.id and user.role != "admin":
        raise DocumentPermissionError("Only the person who uploaded the document or an admin can delete it")

    # 15c. not while the background job is reading it: the job would write chunks
    #      for a document that no longer exists
    if document.status == document_repository.STATUS_PROCESSING:
        raise DocumentBusyError("The document is still being read. Please try again in a few minutes.")

    # 15d. first the chunks in the vector database. If this fails, nothing else is
    #      removed and the user can try again (the error goes up to the route).
    vector_store_client.delete_document(document.organization_id, document.id)

    # 15e. then the row in the database
    path = file_path(document.organization_id, document.file_hash)
    document_repository.delete_document(db, document)
    db.commit()

    # 15f. last the file on disk. A file that is already gone is not an error.
    path.unlink(missing_ok=True)

    logger.info("document deleted", extra={"data": {"document_id": document_id}})
    return True
