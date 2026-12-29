import asyncio
import logging
import os
import signal
import socket
from datetime import datetime, timezone
from types import FrameType
from typing import Any, Callable
from uuid import uuid4

from app.db.mongodb import connect_to_mongodb, close_mongodb_connection, get_database
from app.repositories.processing_job_repository import (
    claim_next_job,
    renew_job_lease,
    mark_job_completed,
    mark_job_failed,
    cancel_owned_processing_job,
    recover_stale_jobs_on_startup,
    update_job_stage,
    is_job_cancelled,
    get_processing_job_by_id,
)
from app.repositories.document_repository import (
    get_document_by_id,
    set_document_processing_state,
)
from app.repositories.document_chunk_repository import (
    replace_document_chunks,
    get_document_chunks,
)
from app.services.document_extractor import extract_text_structure
from app.services.embedding_service import EMBEDDING_DIMENSION, encode_documents
from app.services.text_chunker import structure_aware_chunk

logger = logging.getLogger(__name__)

DOCUMENT_COLLECTION = "documents"
PROCESSING_JOB_COLLECTION = "processing_jobs"
POLL_INTERVAL_SECONDS = 1
EMBEDDING_BATCH_SIZE = 16
LEASE_RENEW_INTERVAL_SECONDS = 30

ACTIVE_JOB_STATUSES = {
    "processing",
    "extracting",
    "chunking",
    "embedding",
    "indexing",
}


def generate_worker_id() -> str:
    """Generate a unique worker identifier."""
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"


async def _ensure_active(job_id: str, worker_id: str, document_id: str) -> dict:
    job = await get_processing_job_by_id(job_id)
    if not job or job.get("worker_id") != worker_id:
        raise RuntimeError("WORKER_LOST_OWNERSHIP")
    if job.get("status") == "cancelled":
        raise RuntimeError("CANCELLED")
    doc = await get_document_by_id(document_id)
    if not doc or doc.get("is_deleted"):
        raise RuntimeError("CANCELLED")
    return doc


async def _set_stage(
    job_id: str,
    worker_id: str,
    document_id: str,
    stage: str,
    progress: int,
    organization_id: str | None,
) -> None:
    """Publish stage/progress to both the job and document for queue visibility."""
    if not await update_job_stage(job_id, worker_id, stage=stage):
        raise RuntimeError("WORKER_LOST_OWNERSHIP")
    await set_document_processing_state(
        document_id,
        organization_id=organization_id,
        status=stage,
        stage=stage,
        progress=progress,
        job_id=job_id,
    )


async def _lease_heartbeat(
    job_id: str,
    worker_id: str,
    lost_lease: asyncio.Event,
) -> None:
    """Renew the job lease periodically until the job completes or is cancelled."""
    while not lost_lease.is_set():
        try:
            renewed = await renew_job_lease(job_id, worker_id)
        except Exception:
            logger.exception(
                "LEASE RENEWAL ERROR | JOB: %s | WORKER: %s", job_id, worker_id
            )
            renewed = False
        if not renewed:
            logger.warning(
                "LEASE RENEWAL FAILED | JOB: %s | WORKER: %s", job_id, worker_id
            )
            lost_lease.set()
            return
        try:
            await asyncio.wait_for(
                lost_lease.wait(), timeout=LEASE_RENEW_INTERVAL_SECONDS
            )
        except asyncio.TimeoutError:
            continue


async def process_job(job: dict, worker_id: str) -> None:
    """Process one claimed document job through extraction, chunking and embedding."""

    job_id = job["id"]
    document_id = job["document_id"]
    attempt_number = int(job.get("attempts") or 1)
    organization_id: str | None = None
    lost_lease = asyncio.Event()
    heartbeat_task = asyncio.create_task(
        _lease_heartbeat(job_id, worker_id, lost_lease)
    )

    try:
        doc = await get_document_by_id(document_id)
        if not doc or doc.get("is_deleted"):
            raise RuntimeError("CANCELLED")
        organization_id = doc.get("organization_id")
        if not organization_id:
            raise ValueError("Document organization ID is missing.")
        storage_path = doc.get("storage_path")
        if not storage_path:
            raise ValueError("Document storage path is missing.")
        filename = doc.get("name", "Unknown document")

        await _set_stage(
            job_id, worker_id, document_id, "extracting", 10, organization_id
        )
        sections = await asyncio.to_thread(extract_text_structure, storage_path)
        if not sections:
            raise ValueError("No extractable content found in the document.")
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        await _set_stage(
            job_id, worker_id, document_id, "chunking", 30, organization_id
        )
        chunks = await asyncio.to_thread(
            structure_aware_chunk, sections=sections, document_id=document_id
        )
        if not chunks:
            raise ValueError(
                "No meaningful text chunks were generated from the document."
            )
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        await _set_stage(
            job_id, worker_id, document_id, "embedding", 55, organization_id
        )
        total_chunks = len(chunks)
        embedded_chunks: list[dict] = []
        for start in range(0, total_chunks, EMBEDDING_BATCH_SIZE):
            if lost_lease.is_set():
                return
            await _ensure_active(job_id, worker_id, document_id)
            batch = chunks[start : start + EMBEDDING_BATCH_SIZE]
            embeddings = await asyncio.to_thread(
                encode_documents, [chunk["content"] for chunk in batch]
            )
            if len(embeddings) != len(batch):
                raise RuntimeError("Embedding count mismatch.")
            for chunk, embedding in zip(batch, embeddings):
                if len(embedding) != EMBEDDING_DIMENSION:
                    raise RuntimeError(
                        "Generated embedding dimension does not match."
                    )
                embedded_chunks.append({**chunk, "embedding": embedding})
            progress = 55 + int(35 * min(start + EMBEDDING_BATCH_SIZE, total_chunks) / total_chunks)
            await set_document_processing_state(
                document_id,
                organization_id=organization_id,
                status="embedding",
                stage="embedding",
                progress=progress,
                job_id=job_id,
            )

        await _set_stage(
            job_id, worker_id, document_id, "indexing", 90, organization_id
        )
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        stored_count = await replace_document_chunks(
            document_id=document_id,
            chunks=embedded_chunks,
            organization_id=organization_id,
            uploader_id=(
                doc.get("uploaded_by")
                or doc.get("owner_id")
                or doc.get("created_by")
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

        # Verify chunks are actually persisted before marking completed.
        stored_chunks = await get_document_chunks(
            document_id,
            organization_id=organization_id,
        )
        if len(stored_chunks) != total_chunks:
            raise RuntimeError(
                f"Chunk persistence verification failed: expected "
                f"{total_chunks}, found {len(stored_chunks)}."
            )

        if not await mark_job_completed(job_id, worker_id):
            raise RuntimeError("WORKER_LOST_OWNERSHIP")

        await set_document_processing_state(
            document_id,
            organization_id=organization_id,
            status="completed",
            stage="completed",
            progress=100,
            job_id=job_id,
            chunk_count=stored_count,
            completed_at=datetime.now(timezone.utc),
        )
        logger.info(
            "DOCUMENT PROCESSING COMPLETED | %s | ID: %s | CHUNKS: %s",
            filename,
            document_id,
            stored_count,
        )

    except Exception as exc:
        message = str(exc)
        if message in {"CANCELLED", "WORKER_LOST_OWNERSHIP"}:
            if await is_job_cancelled(job_id):
                await set_document_processing_state(
                    document_id,
                    organization_id=organization_id,
                    status="cancelled",
                    stage="cancelled",
                    job_id=job_id,
                    completed_at=datetime.now(timezone.utc),
                )
                logger.info(
                    "JOB CANCELLED | JOB: %s | DOCUMENT: %s", job_id, document_id
                )
            elif message == "CANCELLED":
                await cancel_owned_processing_job(job_id, worker_id)
                await set_document_processing_state(
                    document_id,
                    organization_id=organization_id,
                    status="cancelled",
                    stage="cancelled",
                    job_id=job_id,
                    completed_at=datetime.now(timezone.utc),
                )
            else:
                logger.warning(
                    "JOB FAILURE UPDATE REJECTED | JOB: %s | "
                    "WORKER NO LONGER OWNS JOB",
                    job_id,
                )
            return

        logger.exception(
            "DOCUMENT PROCESSING FAILED | DOCUMENT: %s | JOB: %s",
            document_id,
            job_id,
        )
        if not await mark_job_failed(job_id, worker_id, message):
            logger.warning(
                "JOB FAILURE UPDATE REJECTED | JOB: %s | WORKER LOST OWNERSHIP",
                job_id,
            )
            return
        updated_job = await get_processing_job_by_id(job_id)
        if (updated_job or {}).get("status") == "retrying":
            await set_document_processing_state(
                document_id,
                organization_id=organization_id,
                status="queued",
                stage="queued",
                progress=0,
                job_id=job_id,
                error=message[:500],
                reset_timestamps=True,
            )
        else:
            await set_document_processing_state(
                document_id,
                organization_id=organization_id,
                status="failed",
                stage="failed",
                progress=0,
                job_id=job_id,
                error=message[:500],
                completed_at=datetime.now(timezone.utc),
                reset_timestamps=True,
            )
    finally:
        lost_lease.set()
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("HEARTBEAT TASK ERROR | JOB: %s", job_id)


async def run_worker_loop(
    worker_id: str | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Continuously poll and process pending document jobs until stopped.

    The caller owns the MongoDB connection lifecycle.
    """
    worker_id = worker_id or generate_worker_id()
    stop_event = stop_event or asyncio.Event()
    logger.info("WORKER STARTED | ID: %s", worker_id)

    waiting_logged = False
    try:
        recovered = await recover_stale_jobs_on_startup()
        if recovered:
            logger.info("WORKER RECOVERY | REQUEUED STALE JOBS: %s", recovered)

        while not stop_event.is_set():
            try:
                job = await claim_next_job(worker_id)
            except Exception:
                logger.exception("WORKER CLAIM ERROR | WORKER: %s", worker_id)
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=POLL_INTERVAL_SECONDS
                    )
                except asyncio.TimeoutError:
                    pass
                continue

            if job is None:
                if not waiting_logged:
                    logger.info("WORKER STATUS | WAITING FOR UPLOADS")
                    waiting_logged = True
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=POLL_INTERVAL_SECONDS
                    )
                except asyncio.TimeoutError:
                    pass
                continue

            waiting_logged = False
            logger.info(
                "JOB CLAIMED | JOB: %s | DOCUMENT: %s",
                job["id"],
                job["document_id"],
            )
            await process_job(job=job, worker_id=worker_id)
    finally:
        logger.info("WORKER STOPPED | ID: %s", worker_id)


async def run_worker() -> None:
    """Standalone worker entrypoint with signal-based graceful shutdown."""
    worker_id = generate_worker_id()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous_handlers: dict[
        signal.Signals,
        signal.Handlers | Callable[[int, FrameType | None], Any] | None,
    ] = {}
    shutdown_signals = [signal.SIGINT, signal.SIGTERM]
    sigbreak = getattr(signal, "SIGBREAK", None)
    if sigbreak is not None:
        shutdown_signals.append(sigbreak)

    def request_shutdown(signum: int, frame: FrameType | None) -> None:
        logger.info("WORKER SHUTDOWN REQUESTED | SIGNAL: %s", signum)
        loop.call_soon_threadsafe(stop_event.set)

    installed_signals = []
    for signum in shutdown_signals:
        try:
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, request_shutdown)
        except ValueError:
            previous_handlers.pop(signum, None)
            logger.warning("WORKER SHUTDOWN HANDLER UNAVAILABLE | SIGNAL: %s", signum)
        else:
            installed_signals.append(signum)

    try:
        await connect_to_mongodb()
        await run_worker_loop(worker_id=worker_id, stop_event=stop_event)
    finally:
        await close_mongodb_connection()
        for signum in installed_signals:
            signal.signal(signum, previous_handlers[signum])


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Document worker stopped.")
