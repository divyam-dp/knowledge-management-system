import logging

from fastapi import APIRouter, Depends, HTTPException, status
from typing import Annotated
from pydantic import BaseModel, StringConstraints, Field

from app.core.dependencies import get_current_user
from app.services.assistant_service import ask_assistant

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/assistant",
    tags=["Assistant"],
)

class AssistantAskRequest(BaseModel):
    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=4000,
        ),
    ]
    top_k: int = Field(default=5, ge=1, le=20)

@router.post("/ask")
async def ask(
    request: AssistantAskRequest,
    current_user: dict = Depends(get_current_user),
):
    query = request.query

    if not query:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query cannot be empty.",
        )

    try:
        return await ask_assistant(
            query=query,
            organization_id=current_user["organization_id"],
            user_id=current_user["id"],
            top_k=request.top_k,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception(
            "Assistant request failed for user %s",
            current_user["id"],
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Assistant service is temporarily unavailable.",
        ) from exc