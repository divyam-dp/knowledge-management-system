from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.v1.endpoints import assistant as assistant_endpoint
from app.services import assistant_service


def make_chunk():
    return {
        "id": "doc-1:0",
        "document_id": "doc-1",
        "document_name": "policy.txt",
        "chunk_index": 0,
        "content": "Employees receive 20 days of leave.",
        "section_title": "Leave",
        "page_number": 1,
        "score": 0.9,
    }


@pytest.mark.asyncio
async def test_ask_assistant_generates_grounded_answer(monkeypatch):
    semantic_search = AsyncMock(return_value=[make_chunk()])
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        semantic_search,
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "_id": "doc-1",
                "organization_id": "org-1",
                "name": "policy.txt",
                "is_deleted": False,
            }
        ),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_level",
        AsyncMock(return_value="owner"),
    )

    create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Employees receive 20 days of leave [Source 1]."
                    )
                )
            ]
        )
    )
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=create)
        )
    )
    monkeypatch.setattr(assistant_service, "groq_client", fake_client)

    result = await assistant_service.ask_assistant(
        query="  How much leave is offered?  ",
        organization_id="org-1",
        user_id="user-1",
        top_k=3,
    )

    semantic_search.assert_awaited_once_with(
        query="How much leave is offered?",
        organization_id="org-1",
        user_id="user-1",
        top_k=3,
    )
    assert result["answer"] == (
        "Employees receive 20 days of leave [Source 1]."
    )
    assert result["sources"][0]["document_name"] == "policy.txt"
    assert result["sources"][0]["source_number"] == 1
    assert create.await_args.kwargs["model"] == (
        assistant_service.settings.GROQ_MODEL
    )


@pytest.mark.asyncio
async def test_ask_assistant_returns_fallback_without_chunks(monkeypatch):
    semantic_search = AsyncMock(return_value=[])
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        semantic_search,
    )
    fake_client = MagicMock()
    monkeypatch.setattr(assistant_service, "groq_client", fake_client)

    result = await assistant_service.ask_assistant(
        query="What is the leave policy?",
        organization_id="org-1",
        user_id="user-1",
    )

    assert result == {
        "answer": (
            "I couldn't find enough information "
            "in the available documents."
        ),
        "sources": [],
    }
    fake_client.chat.completions.create.assert_not_called()


@pytest.mark.asyncio
async def test_assistant_endpoint_uses_authenticated_org_and_user(monkeypatch):
    ask_assistant = AsyncMock(
        return_value={"answer": "Grounded answer", "sources": []}
    )
    monkeypatch.setattr(
        assistant_endpoint,
        "ask_assistant",
        ask_assistant,
    )

    result = await assistant_endpoint.ask(
        request=assistant_endpoint.AssistantAskRequest(
            query="  What is the leave policy?  ",
            top_k=4,
        ),
        current_user={
            "id": "user-1",
            "organization_id": "org-1",
        },
    )

    assert result == {"answer": "Grounded answer", "sources": []}
    ask_assistant.assert_awaited_once_with(
        query="What is the leave policy?",
        organization_id="org-1",
        user_id="user-1",
        top_k=4,
    )
