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
    renew_job_lease,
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
PROCESSING_JOB_COLLECTION = "processing_jobs"

POLL_INTERVAL_SECONDS = 5
EMBEDDING_BATCH_SIZE = 16
LEASE_RENEW_INTERVAL_SECONDS = 60

def generate_worker_id() -> str:
    """Generate a unique worker identifier."""
    return (
        f"{socket.gethostname()}-"
        f"{os.getpid()}-"
        f"{uuid4().hex[:8]}"
    )

async def maintain_job_lease(
    job_id: str,
    worker_id: str,
    lease_lost: asyncio.Event,
) -> None:
    """Periodically renew the processing job lease."""

    while not lease_lost.is_set():
        await asyncio.sleep(LEASE_RENEW_INTERVAL_SECONDS)

        try:
            renewed = await renew_job_lease(
                job_id=job_id,
                worker_id=worker_id,
            )

            if not renewed:
                logger.error(
                    "JOB LEASE LOST | JOB: %s | WORKER: %s",
                    job_id,
                    worker_id,
                )
                lease_lost.set()
                return

            logger.debug(
                "JOB LEASE RENEWED | JOB: %s | WORKER: %s",
                job_id,
                worker_id,
            )

        except Exception:
            logger.exception(
                "JOB LEASE RENEWAL ERROR | JOB: %s | WORKER: %s",
                job_id,
                worker_id,
            )
            lease_lost.set()
            return

async def update_document_processing_status(
    document_id: str,
    processing_status: str,
) -> bool:
    """Update processing status only for non-deleted documents."""

    collection = get_database()[DOCUMENT_COLLECTION]

    result = await collection.update_one(
        {
            "_id": document_id,
            "is_deleted": {"$ne": True},
        },
        {
            "$set": {
                "processing_status": processing_status,
            }
        },
    )

    return result.matched_count == 1

async def process_document(
    document_id: str,
    job_id: str,
    worker_id: str,
    attempt_number: int,
    lease_lost: asyncio.Event,
) -> dict:
    """Extract, chunk, embed and store document content."""

    document = await get_document_by_id(document_id)

    if not document:
        raise ValueError(
            f"Document not found: {document_id}"
        )

    if document.get("is_deleted", False):
        raise ValueError(
            f"Cannot process deleted document: {document_id}"
        )

    organization_id = document.get("organization_id")

    if not organization_id:
        raise ValueError(
            "Document organization ID is missing."
        )

    filename = document.get("name", "Unknown document")
    storage_path = document.get("storage_path")

    if not storage_path:
        raise ValueError(
            "Document storage path is missing."
        )

    logger.info(
        "DOCUMENT EXTRACTION | STARTED | %s | ID: %s",
        filename,
        document_id,
    )

    # Run synchronous extraction outside the event loop.
    sections = await asyncio.to_thread(
        extract_text_structure,
        storage_path,
    )

    if not sections:
        raise ValueError(
            "No extractable content found in the document."
        )

    logger.info(
        "DOCUMENT EXTRACTION | SUCCESS | %s | SECTIONS: %s",
        filename,
        len(sections),
    )

    # Run synchronous chunking outside the event loop.
    chunks = await asyncio.to_thread(
        structure_aware_chunk,
        sections=sections,
        document_id=document_id,
    )

    if not chunks:
        raise ValueError(
            "No meaningful text chunks were generated."
        )

    logger.info(
        "DOCUMENT CHUNKING | SUCCESS | %s | CHUNKS: %s",
        filename,
        len(chunks),
    )

    embedded_chunks = []
    total_chunks = len(chunks)

    # Generate embeddings in batches to limit peak memory usage.
    for start in range(
        0,
        total_chunks,
        EMBEDDING_BATCH_SIZE,
    ):
        if lease_lost.is_set():
            raise RuntimeError(
                f"Worker lost lease while processing {job_id}."
            )

        batch_chunks = chunks[
            start:start + EMBEDDING_BATCH_SIZE
        ]

        batch_texts = [
            chunk["content"]
            for chunk in batch_chunks
        ]

        batch_embeddings = await asyncio.to_thread(
            encode_documents,
            batch_texts,
        )

        if len(batch_embeddings) != len(batch_chunks):
            raise RuntimeError(
                "Embedding count mismatch: "
                f"expected {len(batch_chunks)}, "
                f"received {len(batch_embeddings)}."
            )

        for chunk, embedding in zip(
            batch_chunks,
            batch_embeddings,
        ):
            if len(embedding) != EMBEDDING_DIMENSION:
                raise RuntimeError(
                    "Generated embedding dimension does not "
                    f"match {EMBEDDING_DIMENSION}."
                )

            embedded_chunks.append({
                **chunk,
                "embedding": embedding,
            })

        logger.info(
            "DOCUMENT EMBEDDING | %s | PROGRESS: %s/%s",
            filename,
            min(
                start + EMBEDDING_BATCH_SIZE,
                total_chunks,
            ),
            total_chunks,
        )

    if lease_lost.is_set():
        raise RuntimeError(
            f"Worker lost lease before storing chunks: {job_id}."
        )

    # Confirm ownership immediately before chunk replacement.
    renewed = await renew_job_lease(
        job_id=job_id,
        worker_id=worker_id,
    )

    if not renewed:
        lease_lost.set()
        raise RuntimeError(
            f"Worker no longer owns job {job_id}."
        )

    # Recheck document state before writing chunks.
    current_document = await get_document_by_id(document_id)

    if (
        not current_document
        or current_document.get("is_deleted", False)
    ):
        raise ValueError(
            f"Document was deleted during processing: {document_id}"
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
        job_id=job_id,
        worker_id=worker_id,
        attempt_number=attempt_number,
    )

    if stored_count != total_chunks:
        raise RuntimeError(
            f"Chunk storage mismatch: generated {total_chunks}, "
            f"stored {stored_count}."
        )

    logger.info(
        "CHUNK STORAGE | SUCCESS | %s | STORED: %s/%s",
        filename,
        stored_count,
        total_chunks,
    )

    return {
        "filename": filename,
        "section_count": len(sections),
        "chunk_count": total_chunks,
        "stored_count": stored_count,
    }

async def process_job(
    job: dict,
    worker_id: str,
) -> None:
    """Process one claimed document job."""

    job_id = job["id"]
    document_id = job["document_id"]

    lease_lost = asyncio.Event()
    heartbeat_task = None

    try:
        heartbeat_task = asyncio.create_task(
            maintain_job_lease(
                job_id=job_id,
                worker_id=worker_id,
                lease_lost=lease_lost,
            )
        )

        updated = await update_document_processing_status(
            document_id,
            "processing",
        )

        if not updated:
            raise ValueError(
                f"Document {document_id} does not exist "
                "or has been deleted."
            )

        logger.info(
            "DOCUMENT STATUS | ID: %s | PENDING -> PROCESSING",
            document_id,
        )

        result = await process_document(
            document_id=document_id,
            job_id=job_id,
            worker_id=worker_id,
            attempt_number=job["attempts"],
            lease_lost=lease_lost,
        )

        if lease_lost.is_set():
            raise RuntimeError(
                f"Worker lost lease while processing job {job_id}."
            )

        # Complete the job only while this worker owns its lease.
        completed = await mark_job_completed(
            job_id,
            worker_id,
        )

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
                "JOB FAILURE UPDATE REJECTED | JOB: %s | "
                "LEASE LOST OR WORKER NO LONGER OWNS JOB",
                job_id,
            )
            return

        collection = get_database()[
            PROCESSING_JOB_COLLECTION
        ]

        updated_job = await collection.find_one(
            {"id": job_id}
        )

        job_status = (
            updated_job.get("status", "unknown")
            if updated_job
            else "unknown"
        )

        document_status = (
            "failed"
            if job_status == "failed"
            else "pending"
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

    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()

            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass

async def run_worker() -> None:
    """Continuously poll and process pending document jobs."""

    worker_id = generate_worker_id()

    logger.info(
        "WORKER STARTED | ID: %s",
        worker_id,
    )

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
                    logger.info(
                        "WORKER STATUS | WAITING FOR UPLOADS"
                    )
                    waiting_logged = True

                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                continue

            waiting_logged = False

            logger.info(
                "JOB CLAIMED | JOB: %s | DOCUMENT: %s",
                job["id"],
                job["document_id"],
            )

            await process_job(
                job=job,
                worker_id=worker_id,
            )

    finally:
        await close_mongodb_connection()

        logger.info(
            "WORKER STOPPED | MongoDB connection closed"
        )

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | %(levelname)s | "
            "%(name)s | %(message)s"
        ),
    )

    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Document worker stopped.")