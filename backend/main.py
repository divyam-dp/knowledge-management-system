import asyncio
from contextlib import asynccontextmanager
import logging
import re
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from pymongo.errors import ConnectionFailure

from app.api.v1.router import api_router
from app.core.config import settings
from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
)
from app.repositories.document_repository import (
    recover_interrupted_permanent_deletions,
)
from app.services.atlas_vector_index_service import (
    ensure_vector_search_index,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_to_mongodb()

    # Ensure Atlas vector search index exists before serving requests.
    try:
        await asyncio.get_running_loop().run_in_executor(
            None, ensure_vector_search_index
        )
        logger.info("Atlas vector search index verified.")
    except Exception:
        logger.exception(
            "Vector search index setup failed — RAG retrieval "
            "will be unavailable until the index is created."
        )

    # Recover interrupted permanent deletions.
    try:
        recovered = await recover_interrupted_permanent_deletions()
        if recovered:
            logger.info(
                "Recovered %d interrupted permanent deletion(s).",
                recovered,
            )
    except Exception:
        logger.exception("Permanent deletion recovery failed.")

    try:
        yield
    finally:
        await close_mongodb_connection()


app = FastAPI(
    title=settings.APP_NAME,
    description="An original knowledge and documentation repository API",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Convert MongoDB infrastructure failures (DNS resolution, network timeouts,
# server-selection timeouts) into a controlled 503 Service Unavailable instead
# of an unhandled 500. ConnectionFailure is the base class of
# ServerSelectionTimeoutError, so both are handled here. This applies to every
# endpoint, including the authentication dependency that looks up users.
@app.exception_handler(ConnectionFailure)
async def mongodb_connection_failure_handler(
    request: Request, exc: ConnectionFailure
) -> JSONResponse:
    logger.exception("MongoDB unavailable: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "Database service is temporarily unavailable. Please try again later.",
        },
    )


@app.get("/")
def root():
    return {
        "message": "Knowledge Management System API",
        "database": "MongoDB Atlas",
        "status": "running",
    }
    
app.include_router(api_router, prefix="/api/v1")

# Suppress access-log noise from the upload-queue polling endpoint (polled every
# ~2.5s while jobs are active). Only successful (2xx) GET /documents/upload-queue
# access lines are suppressed; errors, warnings, and every other API endpoint are
# still logged normally. CORS preflight handling is untouched.

_UPLOAD_QUEUE_ACCESS_RE = re.compile(r'/documents/upload-queue.*\s+2\d\d\b')


class _UploadQueueAccessFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not bool(_UPLOAD_QUEUE_ACCESS_RE.search(record.getMessage()))

logging.getLogger("uvicorn.access").addFilter(_UploadQueueAccessFilter())
