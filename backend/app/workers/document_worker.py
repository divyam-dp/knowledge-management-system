import asyncio
import logging
import os
import socket
from uuid import uuid4

from app.db.mongodb import (
    connect_to_mongodb,
    close_mongodb_connection,
    get_database,
)
from app.repositories.processing_job_repository import (
    claim_next_job,
    mark_job_completed,
    mark_job_failed,
)

from app.repositories.document_repository import get_document_by_id
from app.repositories.document_chunk_repository import replace_document_chunks
from app.services.document_extractor import extract_text_structure
from app.services.embedding_service import (
    EMBEDDING_DIMENSION,
    encode_documents,
)
from app.services.text_chunker import structure_aware_chunk

logger = logging.getLogger(__name__)

DOCUMENT_COLLECTION = "documents"
POLL_INTERVAL_SECONDS = 5
EMBEDDING_BATCH_SIZE = 16


def generate_worker_id() -> str:
    # Generate a unique ID for this worker process.
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"


async def update_document_processing_status(
    document_id: str,
    processing_status: str,
) -> bool:
    # Update the processing status of a document.
    collection = get_database()[DOCUMENT_COLLECTION]

    result = await collection.update_one(
        {"_id": document_id},
        {"$set": {"processing_status": processing_status}},
    )

    return result.matched_count == 1


async def process_document(document_id: str) -> dict:
    # Retrieve document metadata.
    document = await get_document_by_id(document_id)

    if not document:
        raise ValueError(f"Document not found: {document_id}")

    organization_id = document.get("organization_id")

    if not organization_id:
        raise ValueError(
            "Document organization ID is missing."
        )

    filename = document.get("name", "Unknown document")
    storage_path = document.get("storage_path")

    if not storage_path:
        raise ValueError("Document storage path is missing.")

    logger.info(
        "DOCUMENT EXTRACTION | STARTED | %s | ID: %s",
        filename,
        document_id,
    )

    sections = extract_text_structure(storage_path)

    if not sections:
        raise ValueError("No extractable content found in the document.")

    logger.info(
        "DOCUMENT EXTRACTION | SUCCESS | %s | SECTIONS: %s",
        filename,
        len(sections),
    )

    chunks = structure_aware_chunk(
        sections=sections,
        document_id=document_id,
    )

    if not chunks:
        raise ValueError(
            "No meaningful text chunks were generated from the document."
        )

    logger.info(
        "DOCUMENT CHUNKING | SUCCESS | %s | CHUNKS GENERATED: %s",
        filename,
        len(chunks),
    )

    embedded_chunks = []

    total_chunks = len(chunks)

    for start in range(0, total_chunks, EMBEDDING_BATCH_SIZE):
        batch_chunks = chunks[start:start + EMBEDDING_BATCH_SIZE]
        batch_texts = [chunk["content"] for chunk in batch_chunks]

        batch_embeddings = await asyncio.to_thread(
            encode_documents,
            batch_texts,
        )

        if len(batch_embeddings) != len(batch_chunks):
            raise RuntimeError(
                f"Embedding count mismatch in batch: "
                f"expected {len(batch_chunks)}, "
                f"received {len(batch_embeddings)}."
            )

        for chunk, embedding in zip(batch_chunks, batch_embeddings):
            if len(embedding) != EMBEDDING_DIMENSION:
                raise RuntimeError(
                    "Generated embedding dimension does not match "
                    f"{EMBEDDING_DIMENSION}."
                )

        embedded_chunks.append({
            **chunk,
            "embedding": embedding,
        })

    logger.info(
        "DOCUMENT EMBEDDING | %s | PROGRESS: %s/%s",
        filename,
        min(start + EMBEDDING_BATCH_SIZE, total_chunks),
        total_chunks,
    )

    stored_count = await replace_document_chunks(
        document_id=document_id,
        chunks=embedded_chunks,
        organization_id=organization_id,
        uploader_id=(
            document.get("uploaded_by")
            or document.get("owner_id")
            or document.get("created_by")
        ),
    )

    if stored_count != len(chunks):
        raise RuntimeError(
            f"Chunk storage mismatch: generated {len(chunks)}, "
            f"stored {stored_count}."
        )

    logger.info(
        "CHUNK STORAGE | SUCCESS | %s | STORED: %s/%s",
        filename,
        stored_count,
        len(chunks),
    )

    return {
        "filename": filename,
        "section_count": len(sections),
        "chunk_count": len(chunks),
        "stored_count": stored_count,
    }

async def process_job(job: dict, worker_id: str) -> None:
    job_id = job["id"]
    document_id = job["document_id"]

    try:
        updated = await update_document_processing_status(
            document_id,
            "processing",
        )

        if not updated:
            raise ValueError(
                f"Document {document_id} does not exist in the documents collection."
            )

        logger.info(
            "DOCUMENT STATUS | ID: %s | PENDING -> PROCESSING",
            document_id,
        )

        result = await process_document(document_id)

        completed = await mark_job_completed(job_id, worker_id)

        if not completed:
            raise RuntimeError(
                f"Worker {worker_id} no longer owns job {job_id}."
            )

        updated = await update_document_processing_status(
            document_id,
            "completed",
        )

        if not updated:
            logger.error(
                "DOCUMENT STATUS UPDATE FAILED | ID: %s | "
                "JOB: %s ALREADY COMPLETED",
                document_id,
                job_id,
            )
            return

        logger.info(
            "DOCUMENT STATUS | ID: %s | PROCESSING -> COMPLETED",
            document_id,
        )

        logger.info(
            "JOB STATUS | ID: %s | PROCESSING -> COMPLETED",
            job_id,
        )

        logger.info(
            "DOCUMENT PROCESS | %s | ID: %s | "
            "EXTRACTED: %s SECTIONS | CHUNKED: %s | "
            "STORED: %s/%s | COMPLETED",
            result["filename"],
            document_id,
            result["section_count"],
            result["chunk_count"],
            result["stored_count"],
            result["chunk_count"],
        )

    except Exception as exc:
        logger.exception(
            "DOCUMENT PROCESSING FAILED | DOCUMENT: %s | JOB: %s",
            document_id,
            job_id,
        )

        failed = await mark_job_failed(
            job_id,
            worker_id,
            str(exc),
        )

        if not failed:
            logger.warning(
                "JOB FAILURE UPDATE FAILED | JOB: %s | "
                "WORKER MAY NO LONGER OWN THIS JOB",
                job_id,
            )
            return

        collection = get_database()["processing_jobs"]
        updated_job = await collection.find_one({"id": job_id})

        job_status = (
            updated_job.get("status", "unknown")
            if updated_job
            else "unknown"
        )

        document_status = (
            "failed" if job_status == "failed" else "pending"
        )

        updated = await update_document_processing_status(
            document_id,
            document_status,
        )

        if updated:
            logger.info(
                "DOCUMENT STATUS | ID: %s | PROCESSING -> %s",
                document_id,
                document_status.upper(),
            )
        else:
            logger.error(
                "DOCUMENT STATUS UPDATE FAILED | ID: %s | TARGET: %s",
                document_id,
                document_status.upper(),
            )

        if job_status == "pending":
            logger.warning(
                "JOB STATUS | ID: %s | FAILED ATTEMPT | "
                "PENDING RETRY",
                job_id,
            )
        elif job_status == "failed":
            logger.error(
                "JOB STATUS | ID: %s | FAILED FINAL | "
                "RETRIES EXHAUSTED | ERROR: %s",
                job_id,
                str(exc),
            )
        else:
            logger.error(
                "JOB STATUS | ID: %s | STATUS: %s",
                job_id,
                job_status.upper(),
            )

async def run_worker() -> None:
    worker_id = generate_worker_id()

    logger.info("WORKER STARTED | ID: %s", worker_id)

    await connect_to_mongodb()

    logger.info("MONGODB CONNECTED | SUCCESS")
    logger.info("DOCUMENT INDEXES | INITIALIZED")
    logger.info("PROCESSING JOB INDEXES | INITIALIZED")

    waiting_logged = False

    try:
        while True:
            job = await claim_next_job(worker_id)

            if job is None:
                if not waiting_logged:
                    logger.info("WORKER STATUS | WAITING FOR UPLOADS")
                    waiting_logged = True

                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                continue

            waiting_logged = False

            logger.info(
                "JOB CLAIMED | Job: %s | Document: %s",
                job["id"],
                job["document_id"],
            )

            await process_job(job, worker_id)

    finally:
        await close_mongodb_connection()
        logger.info("WORKER STOPPED | MongoDB connection closed")

if __name__ == "__main__":
    # Configure logging for the standalone worker process.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Document worker stopped.")
