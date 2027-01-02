from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.api.v1.endpoints import assistant as assistant_endpoint
from app.services import assistant_service


def test_groq_client_uses_bounded_timeout_and_retries(monkeypatch):
    constructor = MagicMock(return_value=object())
    monkeypatch.setattr(assistant_service, "groq_client", None)
    monkeypatch.setattr(assistant_service, "AsyncGroq", constructor)

    assistant_service.get_groq_client()

    constructor.assert_called_once_with(
        api_key=assistant_service.settings.GROQ_API_KEY,
        timeout=assistant_service.GROQ_REQUEST_TIMEOUT_SECONDS,
        max_retries=assistant_service.GROQ_MAX_RETRIES,
    )


@pytest.mark.asyncio
async def test_assistant_endpoint_maps_generation_failure_to_502(monkeypatch):
    monkeypatch.setattr(
        assistant_endpoint,
        "ask_assistant",
        AsyncMock(side_effect=RuntimeError("mocked provider failure")),
    )

    with pytest.raises(assistant_endpoint.HTTPException) as exc_info:
        await assistant_endpoint.ask(
            assistant_endpoint.AssistantAskRequest(query="Question?"),
            current_user={"id": "user-1", "organization_id": "org-1"},
        )

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail == "Assistant service is temporarily unavailable."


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
        "get_documents_by_ids",
        AsyncMock(
            return_value=[
                {
                    "id": "doc-1",
                    "organization_id": "org-1",
                    "name": "policy.txt",
                    "is_deleted": False,
                }
            ]
        ),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_levels",
        AsyncMock(return_value={"doc-1": "owner"}),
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
async def test_assistant_reauthorizes_multiple_documents_in_one_batch(
    monkeypatch,
):
    chunks = [
        {**make_chunk(), "document_id": f"doc-{index}", "id": f"chunk-{index}"}
        for index in range(3)
    ]
    documents = [
        {
            "id": f"doc-{index}",
            "organization_id": "org-1",
            "is_deleted": False,
        }
        for index in range(3)
    ]
    get_documents = AsyncMock(return_value=documents)
    get_access_levels = AsyncMock(
        return_value={f"doc-{index}": "owner" for index in range(3)}
    )
    monkeypatch.setattr(
        assistant_service,
        "semantic_search",
        AsyncMock(return_value=chunks),
    )
    monkeypatch.setattr(
        assistant_service,
        "get_documents_by_ids",
        get_documents,
    )
    monkeypatch.setattr(
        assistant_service,
        "get_document_access_levels",
        get_access_levels,
    )
    create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content="Grounded [Source 1].")
                )
            ]
        )
    )
    monkeypatch.setattr(
        assistant_service,
        "groq_client",
        SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create)
            )
        ),
    )

    result = await assistant_service.ask_assistant(
        query="What is in the documents?",
        organization_id="org-1",
        user_id="user-1",
    )

    get_documents.assert_awaited_once_with(["doc-0", "doc-1", "doc-2"])
    get_access_levels.assert_awaited_once_with(
        current_user={"id": "user-1", "organization_id": "org-1"},
        documents=documents,
    )
    assert result["answer"] == "Grounded [Source 1]."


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
