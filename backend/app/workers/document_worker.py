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
    renew_job_lease,
    update_job_stage,
    is_job_cancelled,
    get_processing_job_by_id,
)

from app.repositories.document_repository import get_document_by_id
from app.repositories.document_repository import get_document_by_id, set_document_processing_state
from app.repositories.document_chunk_repository import replace_document_chunks
from app.services.document_extractor import extract_text_structure
from app.services.embedding_service import EMBEDDING_DIMENSION, encode_documents
from app.services.text_chunker import structure_aware_chunk

logger = logging.getLogger(__name__)

DOCUMENT_COLLECTION = "documents"
PROCESSING_JOB_COLLECTION = "processing_jobs"
POLL_INTERVAL_SECONDS = 3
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
    
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"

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

async def _ensure_active(job_id: str, worker_id: str, document_id: str) -> dict:
    job = await get_processing_job_by_id(job_id)
    if not job or job.get("worker_id") != worker_id:
        raise RuntimeError(f"Worker {worker_id} no longer owns job {job_id}.")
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
        stage: str,
        progress: int | None = None,
    ) -> None:
        doc = await _ensure_active(job_id, worker_id, document_id)
        now = datetime.now(timezone.utc)
        ok = await update_job_stage(job_id, worker_id, stage=stage, status=stage)
        if not ok:
            raise RuntimeError(f"Worker {worker_id} no longer owns job {job_id}.")
        await set_document_processing_state(
        document_id,
        organization_id=doc.get("organization_id"),
        status=stage,
        stage=stage,
        progress=progress,
        job_id=job_id,
        started_at=now,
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
# Renew the job lease well before the default (300s) lease TTL expires so
# long-running extraction, embedding, or indexing operations keep ownership.
_LEASE_HEARTBEAT_INTERVAL_SECONDS = 30

async def _lease_heartbeat(
    job_id: str, worker_id: str, lost_lease: asyncio.Event
) -> None:
    """Renew the job lease periodically while the job runs.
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
    Sets ``lost_lease`` when renewal fails (worker no longer owns the job or
    the lease expired) so the owning worker stops work and never publishes
    stale chunks or overwrites terminal state.
    """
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
        # Wait for the next renewal, but wake immediately if lost_lease is set.
        try:
            await asyncio.wait_for(
                lost_lease.wait(), timeout=_LEASE_HEARTBEAT_INTERVAL_SECONDS
            )
        except asyncio.TimeoutError:
            continue  # time to renew the lease again

async def process_job(
    job: dict,
    worker_id: str,
) -> None:
    """Process one claimed document job."""

    job_id = job["id"]
    document_id = job["document_id"]
    organization_id: str | None = None
    lost_lease = asyncio.Event()
    heartbeat_task: asyncio.Task | None = None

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
        # Renew the lease periodically while the job runs so long-running
        # extraction, embedding, or indexing operations do not lose ownership.
        heartbeat_task = asyncio.create_task(
            _lease_heartbeat(job_id, worker_id, lost_lease)
        )

        await _set_stage(job_id, worker_id, document_id, "extracting", progress=10)
        doc = await get_document_by_id(document_id)
        if not doc:
            raise ValueError(f"Document not found: {document_id}")
        organization_id = doc.get("organization_id")
        if not organization_id:
            raise ValueError("Document organization ID is missing.")
        storage_path = doc.get("storage_path")
        filename = doc.get("name", "Unknown document")
        if not storage_path:
            raise ValueError("Document storage path is missing.")

        sections = extract_text_structure(storage_path)
        if not sections:
            raise ValueError("No extractable content found in the document.")
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        await _set_stage(job_id, worker_id, document_id, "chunking", progress=25)
        chunks = structure_aware_chunk(sections=sections, document_id=document_id)
        if not chunks:
            raise ValueError("No meaningful text chunks were generated from the document.")
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        await _set_stage(job_id, worker_id, document_id, "embedding", progress=40)
        texts = [chunk["content"] for chunk in chunks]
        embeddings = await asyncio.to_thread(encode_documents, texts)
        if len(embeddings) != len(chunks):
            raise RuntimeError(f"Embedding count mismatch: generated {len(chunks)} chunks, encoded {len(embeddings)} embeddings.")
        if any(len(embedding) != EMBEDDING_DIMENSION for embedding in embeddings):
            raise RuntimeError(f"Generated embedding dimension does not match {EMBEDDING_DIMENSION}.")
        embedded_chunks = [{**chunk, "embedding": embedding} for chunk, embedding in zip(chunks, embeddings)]
        if lost_lease.is_set():
            return
        await _ensure_active(job_id, worker_id, document_id)

        # Publish chunks and mark the job completed inside a transaction so a
        # cancelled, deleted, or ownership-lost job cannot publish stale chunks.
        published = await _publish_chunks_and_complete(
            job_id=job_id,
            worker_id=worker_id,
            document_id=document_id,
            organization_id=organization_id,
            embedded_chunks=embedded_chunks,
            doc=doc,
            lost_lease=lost_lease,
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
        if not published:
            # Ownership lost or cancellation detected: do not mark complete.
            return

        await set_document_processing_state(
            document_id,
            organization_id=organization_id,
            status="completed",
            stage="completed",
            progress=100,
            job_id=job_id,
            completed_at=datetime.now(timezone.utc),
        )
        logger.info("DOCUMENT PROCESS | %s | ID: %s | CHUNKS: %s | COMPLETED", filename, document_id, len(embedded_chunks))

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
        if await is_job_cancelled(job_id):
            logger.info("JOB CANCELLED | JOB: %s | DOCUMENT: %s", job_id, document_id)
            return
        if str(exc) == "CANCELLED":
            cancelled = await cancel_owned_processing_job(job_id, worker_id)
            if cancelled:
                logger.warning(
                    "JOB CANCELLED | JOB: %s | DOCUMENT: %s | DOCUMENT MISSING OR DELETED",
                    job_id,
                    document_id,
                )
            elif await is_job_cancelled(job_id):
                logger.info("JOB CANCELLED | JOB: %s | DOCUMENT: %s", job_id, document_id)
            else:
                logger.warning(
                    "JOB CANCELLATION UPDATE FAILED | JOB: %s | WORKER: %s",
                    job_id,
                    worker_id,
                )
            return
        logger.exception("DOCUMENT PROCESSING FAILED | DOCUMENT: %s | JOB: %s", document_id, job_id)
        failed = await mark_job_failed(job_id, worker_id, str(exc))
        if not failed:
            logger.warning("JOB FAILURE UPDATE FAILED | JOB: %s | WORKER MAY NO LONGER OWN THIS JOB", job_id)
            return
        updated_job = await get_processing_job_by_id(job_id)
        job_status = (updated_job or {}).get("status", "failed")
        if job_status in {"pending", "queued", "retrying"}:
            await set_document_processing_state(
                document_id,
                organization_id=organization_id,
                status="queued",
                stage="queued",
                progress=0,
                job_id=job_id,
                error=str(exc)[:500],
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
                error=str(exc)[:500],
                completed_at=datetime.now(timezone.utc),
                reset_timestamps=True,
            )
    finally:
        # Cleanly stop and await the heartbeat task; never orphan it.
        if heartbeat_task is not None:
            lost_lease.set()
            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("HEARTBEAT TASK ERROR | JOB: %s", job_id)
    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()

            try:
                await heartbeat_task
            except asyncio.CancelledError:
                pass

async def _publish_chunks_and_complete(
    job_id: str,
    worker_id: str,
    document_id: str,
    organization_id: str,
    embedded_chunks: list[dict],
    doc: dict,
    lost_lease: asyncio.Event,
) -> bool:
    """Atomically publish chunks and mark the job completed within a transaction.

    Returns True when chunks are published and the job is marked completed.
    Returns False if ownership was lost or the job was cancelled, in which case
    no chunks are published and the job is not marked completed or failed by
    this worker (a worker that lost ownership must not overwrite terminal state).
    """
    database = get_database()
    session = database.client.start_session()
    try:
        await session.start_transaction()
        try:
            job = await get_processing_job_by_id(job_id, session=session)
            if not job or job.get("worker_id") != worker_id:
                logger.warning("OWNERSHIP LOST BEFORE PUBLISH | JOB: %s", job_id)
                await session.abort_transaction()
                return False
            if job.get("status") == "cancelled":
                logger.warning("JOB CANCELLED BEFORE PUBLISH | JOB: %s", job_id)
                await session.abort_transaction()
                return False
            if lost_lease.is_set():
                await session.abort_transaction()
                return False

            stored_count = await replace_document_chunks(
                document_id=document_id,
                chunks=embedded_chunks,
                organization_id=organization_id,
                uploader_id=(doc.get("uploaded_by") or doc.get("owner_id") or doc.get("created_by")),
                session=session,
            )
            if stored_count != len(embedded_chunks):
                await session.abort_transaction()
                return False

            completed = await mark_job_completed(job_id, worker_id, session=session)
            if not completed:
                logger.warning("COMPLETION REJECTED | JOB: %s | WORKER LOST OWNERSHIP", job_id)
                await session.abort_transaction()
                return False

            await session.commit_transaction()
            return True
        except Exception:
            await session.abort_transaction()
            raise
    finally:
        await session.end_session()
>>>>>>> origin/feature/rag-implementation

async def run_worker() -> None:
    """Continuously poll and process pending document jobs."""

    worker_id = generate_worker_id()
    logger.info(
        "WORKER STARTED | ID: %s",
        worker_id,
    )
    logger.info("WORKER STARTED | ID: %s", worker_id)
    shutdown_requested = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous_handlers: dict[
        signal.Signals,
        signal.Handlers | Callable[[int, FrameType | None], Any] | None,
    ] = {}
    shutdown_signals = [signal.SIGINT, signal.SIGTERM]
    sigbreak = getattr(signal, "SIGBREAK", None)
    if sigbreak is not None:
        shutdown_signals.append(sigbreak)

    def handle_shutdown_request(signum: int, frame: FrameType | None) -> None:
        frame_name = frame.f_code.co_name if frame is not None else "unknown"
        logger.info(
            "WORKER SHUTDOWN REQUESTED | SIGNAL: %s | SOURCE: %s",
            signum,
            frame_name,
        )
        shutdown_requested.set()

    def request_shutdown(signum: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(handle_shutdown_request, signum, frame)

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

    waiting_logged = False
    try:
        await connect_to_mongodb()
        recovered = await recover_stale_jobs_on_startup()
        if recovered:
            logger.info("WORKER RECOVERY | REQUEUED STALE JOBS: %s", recovered)

        while not shutdown_requested.is_set():
            job = await claim_next_job(worker_id)
            if job is None:
                if not waiting_logged:
                    logger.info(
                        "WORKER STATUS | WAITING FOR UPLOADS"
                    )
                    waiting_logged = True
                try:
                    await asyncio.wait_for(
                        shutdown_requested.wait(),
                        timeout=POLL_INTERVAL_SECONDS,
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
    logger.info("JOB CLAIMED | Job: %s | Document: %s", job["id"], job["document_id"])
    # Drain a claimed job before shutdown so its lease and heartbeat remain valid.
    await process_job(job, worker_id)
    finally:
        try:
            for signum in installed_signals:
                signal.signal(signum, previous_handlers[signum])
        finally:
            await close_mongodb_connection()
            logger.info("WORKER STOPPED | MongoDB connection closed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("Document worker stopped.")