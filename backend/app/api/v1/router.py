from fastapi import APIRouter

from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.assistant import router as assistant_router
from app.api.v1.endpoints.documents import router as document_router
from app.api.v1.endpoints.folders import router as folder_router
from app.api.v1.endpoints.organizations import router as organization_router
from app.api.v1.endpoints.users import router as user_router
from app.api.v1.endpoints.memberships import router as membership_router
from app.api.v1.endpoints.join_requests import router as join_request_router
from app.api.v1.endpoints.auth import router as auth_router

api_router = APIRouter()

api_router.include_router(health_router)
api_router.include_router(assistant_router)
api_router.include_router(document_router)
api_router.include_router(folder_router)
api_router.include_router(organization_router)
api_router.include_router(user_router)
api_router.include_router(membership_router)
api_router.include_router(join_request_router)
api_router.include_router(auth_router)