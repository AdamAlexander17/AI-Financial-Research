# 1. Imports
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import auth, chat, companies, health
from app.core.config import settings
from app.core.logging import setup_logging

# 2. start logging system
setup_logging()
logger = logging.getLogger("app.requests")

# 3. FastAPI app 
app = FastAPI(title=settings.app_name)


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