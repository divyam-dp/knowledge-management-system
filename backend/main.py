
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import settings
from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage MongoDB connection during application lifecycle."""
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
        "message": "Knowledge Management System API",
        "database": "MongoDB Atlas",
        "status": "running",
    }


# CORS configuration for the frontend.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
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


# Register API routes exactly once.
app.include_router(
    api_router,
    prefix="/api/v1",
)
