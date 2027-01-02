from unittest.mock import AsyncMock

import pytest

from app.api.v1.endpoints import documents as documents_endpoint


@pytest.mark.asyncio
async def test_processing_status_counts_chunks_without_loading_them(monkeypatch):
    monkeypatch.setattr(
        documents_endpoint,
        "get_document_by_id",
        AsyncMock(
            return_value={
                "id": "doc-1",
                "organization_id": "org-1",
                "is_deleted": False,
            }
        ),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "ensure_can_read_document",
        AsyncMock(),
    )
    monkeypatch.setattr(
        documents_endpoint,
        "get_job_for_document",
        AsyncMock(return_value={"status": "completed"}),
    )
    count_chunks = AsyncMock(return_value=123)
    monkeypatch.setattr(
        documents_endpoint,
        "count_document_chunks",
        count_chunks,
    )

    result = await documents_endpoint.get_document_processing_status(
        "doc-1",
        current_user={"id": "user-1", "organization_id": "org-1"},
    )

    count_chunks.assert_awaited_once_with(
        "doc-1",
        organization_id="org-1",
    )
    assert result["chunk_count"] == 123
