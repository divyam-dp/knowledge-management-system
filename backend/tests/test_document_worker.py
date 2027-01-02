from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.workers import document_worker


EMBEDDING = [0.1] * 384


def configure_worker(
    monkeypatch,
    *,
    chunks,
    embeddings,
    job=None,
    document=None,
    is_deleted=False,
):
    if job is None:
        job = {
            "id": "job-1",
            "document_id": "doc-1",
            "attempts": 1,
        }
    if document is None:
        document = {
            "_id": "doc-1",
            "name": "doc.txt",
            "storage_path": "/tmp/doc.txt",
            "organization_id": "org-1",
            "uploaded_by": "uploader-1",
            "owner_id": "owner-1",
            "created_by": "creator-1",
            "is_deleted": is_deleted,
        }
    sections = [{"type": "paragraph", "content": "source text"}]

    get_document = AsyncMock(return_value=document)
    update_job_stage = AsyncMock(return_value=True)
    set_document_processing_state = AsyncMock()
    extract = MagicMock(return_value=sections)
    chunk = MagicMock(return_value=chunks)
    encode = MagicMock(return_value=embeddings)
    replace = AsyncMock(return_value=len(chunks))
    count_document_chunks = AsyncMock(return_value=len(chunks))
    mark_job_completed = AsyncMock(return_value=True)
    get_processing_job_by_id = AsyncMock(
        return_value={**job, "worker_id": "worker-1", "status": "processing"}
    )
    is_job_cancelled = AsyncMock(return_value=False)
    cancel_owned_processing_job = AsyncMock()
    mark_job_failed = AsyncMock(return_value=True)
    renew_job_lease = AsyncMock(return_value=True)

    monkeypatch.setattr(
        document_worker,
        "get_document_by_id",
        get_document,
    )
    monkeypatch.setattr(
        document_worker,
        "update_job_stage",
        update_job_stage,
    )
    monkeypatch.setattr(
        document_worker,
        "set_document_processing_state",
        set_document_processing_state,
    )
    monkeypatch.setattr(
        document_worker,
        "extract_text_structure",
        extract,
    )
    monkeypatch.setattr(
        document_worker,
        "structure_aware_chunk",
        chunk,
    )
    monkeypatch.setattr(
        document_worker,
        "encode_documents",
        encode,
    )
    monkeypatch.setattr(
        document_worker,
        "replace_document_chunks",
        replace,
    )
    monkeypatch.setattr(
        document_worker,
        "count_document_chunks",
        count_document_chunks,
    )
    monkeypatch.setattr(
        document_worker,
        "mark_job_completed",
        mark_job_completed,
    )
    monkeypatch.setattr(
        document_worker,
        "get_processing_job_by_id",
        get_processing_job_by_id,
    )
    monkeypatch.setattr(
        document_worker,
        "is_job_cancelled",
        is_job_cancelled,
    )
    monkeypatch.setattr(
        document_worker,
        "cancel_owned_processing_job",
        cancel_owned_processing_job,
    )
    monkeypatch.setattr(
        document_worker,
        "mark_job_failed",
        mark_job_failed,
    )
    monkeypatch.setattr(
        document_worker,
        "renew_job_lease",
        renew_job_lease,
    )

    return SimpleNamespace(
        job=job,
        document=document,
        get_document=get_document,
        update_job_stage=update_job_stage,
        set_document_processing_state=set_document_processing_state,
        extract=extract,
        chunk=chunk,
        encode=encode,
        replace=replace,
        count_document_chunks=count_document_chunks,
        mark_job_completed=mark_job_completed,
        get_processing_job_by_id=get_processing_job_by_id,
        is_job_cancelled=is_job_cancelled,
        cancel_owned_processing_job=cancel_owned_processing_job,
        mark_job_failed=mark_job_failed,
        renew_job_lease=renew_job_lease,
    )


@pytest.mark.asyncio
async def test_process_job_generates_and_stores_embeddings(monkeypatch):
    chunks = [
        {
            "chunk_index": 0,
            "content": "alpha",
            "section_title": "A",
            "page_number": 1,
            "chunk_size": 5,
            "metadata": {"source_type": "document"},
        },
        {
            "chunk_index": 1,
            "content": "beta",
            "section_title": "B",
            "page_number": 2,
            "chunk_size": 4,
            "metadata": {"source_type": "document"},
        },
    ]
    embeddings = [EMBEDDING, [0.2] * 384]
    context = configure_worker(
        monkeypatch,
        chunks=chunks,
        embeddings=embeddings,
    )

    await document_worker.process_job(context.job, "worker-1")

    context.extract.assert_called_once_with("/tmp/doc.txt")
    context.chunk.assert_called_once()
    context.encode.assert_called_once_with(["alpha", "beta"])

    stored_chunks = context.replace.await_args.kwargs["chunks"]
    assert [stored["embedding"] for stored in stored_chunks] == embeddings
    assert [stored["content"] for stored in stored_chunks] == ["alpha", "beta"]
    assert [stored["chunk_index"] for stored in stored_chunks] == [0, 1]
    assert context.replace.await_args.kwargs["organization_id"] == "org-1"
    assert context.replace.await_args.kwargs["uploader_id"] == "uploader-1"
    assert context.replace.await_args.kwargs["job_id"] == "job-1"
    assert context.replace.await_args.kwargs["worker_id"] == "worker-1"
    assert context.replace.await_args.kwargs["attempt_number"] == 1

    context.mark_job_completed.assert_awaited_once_with("job-1", "worker-1")
    context.count_document_chunks.assert_awaited_once_with(
        "doc-1", organization_id="org-1"
    )


@pytest.mark.asyncio
async def test_process_job_rejects_embedding_count_mismatch(monkeypatch):
    chunks = [
        {"chunk_index": 0, "content": "alpha"},
        {"chunk_index": 1, "content": "beta"},
    ]
    context = configure_worker(
        monkeypatch,
        chunks=chunks,
        embeddings=[EMBEDDING],
    )

    # process_job catches errors internally; verify side effects instead.
    await document_worker.process_job(context.job, "worker-1")

    context.replace.assert_not_awaited()
    context.mark_job_failed.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_job_rejects_embedding_dimension_mismatch(
    monkeypatch,
):
    chunks = [{"chunk_index": 0, "content": "alpha"}]
    context = configure_worker(
        monkeypatch,
        chunks=chunks,
        embeddings=[[0.1] * 10],
    )

    await document_worker.process_job(context.job, "worker-1")

    context.replace.assert_not_awaited()
    context.mark_job_failed.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_job_handles_cancelled_job(monkeypatch):
    """A deleted document raises CANCELLED, which is handled gracefully."""
    context = configure_worker(
        monkeypatch,
        chunks=[{"chunk_index": 0, "content": "alpha"}],
        embeddings=[EMBEDDING],
        is_deleted=True,
    )

    await document_worker.process_job(context.job, "worker-1")

    context.replace.assert_not_awaited()
    context.is_job_cancelled.assert_awaited_once_with("job-1")


@pytest.mark.asyncio
async def test_process_job_handles_worker_lost_ownership(monkeypatch):
    """When the worker no longer owns the job, chunk replacement is skipped."""
    context = configure_worker(
        monkeypatch,
        chunks=[{"chunk_index": 0, "content": "alpha"}],
        embeddings=[EMBEDDING],
    )

    # Override get_processing_job_by_id to return a different worker
    monkeypatch.setattr(
        document_worker,
        "get_processing_job_by_id",
        AsyncMock(
            return_value={
                "id": "job-1",
                "worker_id": "other-worker",
                "status": "processing",
            }
        ),
    )

    await document_worker.process_job(context.job, "worker-1")

    context.replace.assert_not_awaited()
