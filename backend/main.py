
from contextlib import asynccontextmanager
import logging
import re
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
)
from app.repositories.document_repository import (
    recover_interrupted_permanent_deletions,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_to_mongodb()
    try:
        recovered = await recover_interrupted_permanent_deletions()
        if recovered:
            logger.info(
                "Recovered %d interrupted permanent deletion(s).",
                recovered,
            )
    except Exception:
        logger.exception("Permanent deletion recovery failed.")
    yield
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

@app.get("/")
def root():
    return {
        "message": "Knowledge Management System API",
        "database": "MongoDB Atlas",
        "status": "running",
    }
    
app.include_router(api_router, prefix="/api/v1")

app.include_router(
    api_router,
    prefix="/api/v1",
)

# Suppress access-log noise from the upload-queue polling endpoint (polled every
# ~2.5s while jobs are active). Only successful (2xx) GET /documents/upload-queue
# access lines are suppressed; errors, warnings, and every other API endpoint are
# still logged normally. CORS preflight handling is untouched.

_UPLOAD_QUEUE_ACCESS_RE = re.compile(r'/documents/upload-queue.*\s+2\d\d\b')


class _UploadQueueAccessFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not bool(_UPLOAD_QUEUE_ACCESS_RE.search(record.getMessage()))

logging.getLogger("uvicorn.access").addFilter(_UploadQueueAccessFilter())
