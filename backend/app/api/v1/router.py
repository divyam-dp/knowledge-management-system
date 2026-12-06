from fastapi import APIRouter

from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.documents import router as document_router
from app.api.v1.endpoints.folders import router as folder_router

api_router = APIRouter()

api_router.include_router(health_router)
api_router.include_router(document_router)
api_router.include_router(folder_router)