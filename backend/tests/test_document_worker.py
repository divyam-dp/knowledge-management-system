from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.workers import document_worker


EMBEDDING = [0.1] * 384


def configure_worker(monkeypatch, *, chunks, embeddings):
    document = {
        "_id": "doc-1",
        "name": "doc.txt",
        "storage_path": "/tmp/doc.txt",
        "organization_id": "org-1",
        "uploaded_by": "uploader-1",
        "owner_id": "owner-1",
        "created_by": "creator-1",
    }
    sections = [{"type": "paragraph", "content": "source text"}]

    get_document = AsyncMock(return_value=document)
    extract = MagicMock(return_value=sections)
    chunk = MagicMock(return_value=chunks)
    encode = MagicMock(return_value=embeddings)
    replace = AsyncMock(return_value=len(chunks))

    monkeypatch.setattr(
        document_worker,
        "get_document_by_id",
        get_document,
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

    return SimpleNamespace(
        get_document=get_document,
        extract=extract,
        chunk=chunk,
        encode=encode,
        replace=replace,
    )


@pytest.mark.asyncio
async def test_process_document_generates_and_stores_embeddings(monkeypatch):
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

    result = await document_worker.process_document("doc-1")

    assert result == {
        "filename": "doc.txt",
        "section_count": 1,
        "chunk_count": 2,
        "stored_count": 2,
    }
    context.encode.assert_called_once_with(["alpha", "beta"])

    stored_chunks = context.replace.await_args.kwargs["chunks"]
    assert [stored["embedding"] for stored in stored_chunks] == embeddings
    assert [stored["content"] for stored in stored_chunks] == ["alpha", "beta"]
    assert [
        stored["chunk_index"] for stored in stored_chunks
    ] == [0, 1]
    assert context.replace.await_args.kwargs["organization_id"] == "org-1"
    assert context.replace.await_args.kwargs["uploader_id"] == "uploader-1"


@pytest.mark.asyncio
async def test_process_document_rejects_embedding_count_mismatch(monkeypatch):
    chunks = [
        {"chunk_index": 0, "content": "alpha"},
        {"chunk_index": 1, "content": "beta"},
    ]
    context = configure_worker(
        monkeypatch,
        chunks=chunks,
        embeddings=[EMBEDDING],
    )

    with pytest.raises(RuntimeError, match="Embedding count mismatch"):
        await document_worker.process_document("doc-1")

    context.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_document_rejects_embedding_dimension_mismatch(
    monkeypatch,
):
    chunks = [{"chunk_index": 0, "content": "alpha"}]
    context = configure_worker(
        monkeypatch,
        chunks=chunks,
        embeddings=[[0.1] * 10],
    )

    with pytest.raises(RuntimeError, match="dimension"):
        await document_worker.process_document("doc-1")

    context.replace.assert_not_awaited()
