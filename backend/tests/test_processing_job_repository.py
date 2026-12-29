from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import processing_job_repository as repo


@pytest.mark.asyncio
async def test_claim_next_job_attempts_to_claim_eligible_job(monkeypatch):
    collection = MagicMock()
    claimed_job = {"id": "job-test", "status": "processing"}
    collection.find_one_and_update = AsyncMock(return_value=claimed_job)
    db = MagicMock()
    db.__getitem__.return_value = collection
    recover = AsyncMock()
    monkeypatch.setattr(repo, "get_database", lambda: db)
    monkeypatch.setattr(repo, "recover_exhausted_jobs", recover)

    result = await repo.claim_next_job("worker-test")

    assert result == claimed_job
    recover.assert_awaited_once()
    collection.find_one_and_update.assert_awaited_once()
    query = collection.find_one_and_update.await_args.args[0]
    assert {"status": {"$in": ["pending", "queued", "retrying"]}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}} in query["$or"]


@pytest.mark.asyncio
async def test_cancel_document_processing_jobs_includes_every_active_status(monkeypatch):
    collection = MagicMock()
    collection.update_many = AsyncMock(
        return_value=MagicMock(modified_count=3)
    )
    db = MagicMock()
    db.__getitem__.return_value = collection
    monkeypatch.setattr(repo, "get_database", lambda: db)

    modified = await repo.cancel_document_processing_jobs(
        "doc-test",
        reason="Document moved to Recycle Bin",
    )

    assert modified == 3
    query = collection.update_many.await_args.args[0]
    assert query["document_id"] == "doc-test"
    assert set(query["status"]["$in"]) >= {
        "pending",
        "queued",
        "retrying",
        "processing",
        "extracting",
        "chunking",
        "embedding",
        "indexing",
    }
