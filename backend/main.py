from contextlib import asynccontextmanager
import logging
import re
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.db.mongodb import(
    connect_to_mongodb,
    close_mongodb_connection,
)

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    #Establish MongoDB Connection during startup
    await connect_to_mongodb()
    try:
        yield
    finally:
        await close_mongodb_connection()
    
app = FastAPI(
    title=settings.APP_NAME,
    description="An organizational knowledge and document management API",
    version="0.1.0",
    lifespan=lifespan,
)

@app.get("/")
def root():
    return {
        "message": "Knowledge Mangement System API",
        "database": "MongoDB Atlas",
        "status": "running",
    }

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=False,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=[
        "Authorization",
        "Content-Type",
    ],
)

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
