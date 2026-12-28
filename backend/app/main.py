# 1. Imports
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import auth, chat, companies, documents, health, reports
from app.core.config import settings
from app.core.logging import setup_logging


from contextlib import asynccontextmanager

from app.services import document_service, report_service



# 2. start logging system
setup_logging()
logger = logging.getLogger("app.requests")

# 3. Work that runs once when the server starts
@asynccontextmanager
async def lifespan(app: FastAPI):
    # documents that were being read when the server stopped can never finish
    try:
        count = document_service.fail_interrupted_documents()
        if count:
            logger.info("interrupted documents marked as failed", extra={"data": {"count": count}})
    except Exception:
        # the server must still start when the database is not reachable
        logger.exception("could not check for interrupted documents")

    # the same for reports that were being built when the server stopped
    try:
        count = report_service.fail_interrupted_reports()
        if count:
            logger.info("interrupted reports marked as failed", extra={"data": {"count": count}})
    except Exception:
        logger.exception("could not check for interrupted reports")
    yield


# 3b. FastAPI app
app = FastAPI(title=settings.app_name, lifespan=lifespan)


# 4. Middleware: middleware for logging requests and handling unhandled errors
@app.middleware("http")
async def log_requests(request: Request, call_next):
    request_id = str(uuid.uuid4())
    start_time = time.perf_counter()

    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled error", extra={"data": {"request_id": request_id}})
        response = JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": request_id},
        )

    duration_ms = round((time.perf_counter() - start_time) * 1000, 1)
    logger.info(
        "request",
        extra={
            "data": {
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            }
        },
    )
    response.headers["X-Request-ID"] = request_id
    return response


# 5. Register the routers
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(companies.router)
app.include_router(documents.router)
app.include_router(reports.router)