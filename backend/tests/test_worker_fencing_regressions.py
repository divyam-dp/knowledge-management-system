"""Worker claim, lease, and completion fencing regressions."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import processing_job_repository as repo


def _collection(result=None):
    collection = MagicMock()
    collection.find_one_and_update = AsyncMock(return_value=result)
    collection.update_one = AsyncMock(
        return_value=MagicMock(modified_count=0, matched_count=0)
    )
    collection.update_many = AsyncMock(
        return_value=MagicMock(modified_count=0)
    )
    return collection


@pytest.mark.asyncio
async def test_claim_next_job_sets_worker_lease_and_increments_attempts(
    monkeypatch,
):
    collection = _collection({"id": "job-1"})
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})
    monkeypatch.setattr(repo, "recover_exhausted_jobs", AsyncMock(return_value=0))

    result = await repo.claim_next_job("worker-1", lease_seconds=120)

    assert result == {"id": "job-1"}
    query, update = collection.find_one_and_update.await_args.args
    assert query["$or"][0]["status"] == {
        "$in": ["pending", "queued", "retrying"]
    }
    assert "$lte" in query["$or"][1]["lease_expires_at"]
    assert query["$or"][0]["$expr"] == {"$lt": ["$attempts", "$max_attempts"]}
    assert update["$set"]["worker_id"] == "worker-1"
    assert update["$set"]["status"] == "processing"
    assert update["$inc"] == {"attempts": 1}
    assert collection.find_one_and_update.await_args.kwargs["sort"] == [
        ("created_at", 1)
    ]
    assert collection.find_one_and_update.await_args.kwargs["return_document"] == (
        repo.ReturnDocument.AFTER
    )


@pytest.mark.asyncio
async def test_renew_job_lease_requires_current_worker_and_live_lease(
    monkeypatch,
):
    collection = _collection()
    collection.update_one.return_value = MagicMock(modified_count=1)
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})

    assert await repo.renew_job_lease("job-1", "worker-1") is True

    query, update = collection.update_one.await_args.args
    assert query["id"] == "job-1"
    assert query["worker_id"] == "worker-1"
    assert "$gt" in query["lease_expires_at"]
    assert "processing" in query["status"]["$in"]
    assert "$set" in update and "lease_expires_at" in update["$set"]

    collection.update_one.return_value = MagicMock(modified_count=0)
    assert await repo.renew_job_lease("job-1", "stale-worker") is False


@pytest.mark.asyncio
async def test_update_job_stage_fenced_by_worker_and_lease(monkeypatch):
    collection = _collection()
    collection.update_one.return_value = MagicMock(matched_count=1)
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})

    assert await repo.update_job_stage("job-1", "worker-1", stage="chunking") is True

    query, update = collection.update_one.await_args.args
    assert query["id"] == "job-1"
    assert query["worker_id"] == "worker-1"
    assert "$gt" in query["lease_expires_at"]
    assert update["$set"]["stage"] == "chunking"

    collection.update_one.return_value = MagicMock(matched_count=0)
    assert await repo.update_job_stage("job-1", "stale-worker", stage="chunking") is False


@pytest.mark.asyncio
async def test_mark_job_completed_rejects_stale_worker(monkeypatch):
    collection = _collection()
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})

    assert await repo.mark_job_completed("job-1", "stale-worker") is False

    query, update = collection.update_one.await_args.args
    assert query["id"] == "job-1"
    assert query["worker_id"] == "stale-worker"
    assert update["$set"]["status"] == "completed"

    collection.update_one.return_value = MagicMock(modified_count=1)
    assert await repo.mark_job_completed("job-1", "worker-1") is True


@pytest.mark.asyncio
async def test_mark_job_failed_retries_until_max_attempts(monkeypatch):
    collection = _collection()
    collection.update_one.return_value = MagicMock(modified_count=1)
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})

    assert await repo.mark_job_failed("job-1", "worker-1", "boom") is True

    query, pipeline = collection.update_one.await_args.args
    assert query["id"] == "job-1"
    assert query["worker_id"] == "worker-1"
    cond = pipeline[0]["$set"]["status"]
    assert cond == {
        "$cond": [
            {"$gte": ["$attempts", "$max_attempts"]},
            "failed",
            "retrying",
        ]
    }


@pytest.mark.asyncio
async def test_recover_exhausted_jobs_fails_expired_leases(monkeypatch):
    collection = _collection()
    collection.update_many.return_value = MagicMock(modified_count=2)
    monkeypatch.setattr(repo, "get_database", lambda: {repo.COLLECTION_NAME: collection})

    assert await repo.recover_exhausted_jobs() == 2

    query, update = collection.update_many.await_args.args
    assert "$lte" in query["lease_expires_at"]
    assert query["$expr"] == {"$gte": ["$attempts", "$max_attempts"]}
    assert update["$set"]["status"] == "failed"
    assert update["$set"]["worker_id"] is None
