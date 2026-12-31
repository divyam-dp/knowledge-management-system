"""Preflight checks for real evaluation corpus fixtures."""

from __future__ import annotations

from app.db.mongodb import get_database
from evaluation.dataset import CaseCategory, EvaluationDataset
from app.services.embedding_service import EMBEDDING_DIMENSION


class MissingEvaluationFixtures(RuntimeError):
    """Raised when a real evaluation references fixtures not in the database."""


def _document_fixture_state_error(
    name: str,
    document: dict,
    *,
    expected_deleted: bool,
    processing_job_status: str | None,
) -> str | None:
    if processing_job_status != "completed":
        return f"document processing job for {name} is not completed"

    if expected_deleted:
        if document.get("is_deleted") is not True:
            return f"deleted evaluation document {name} is not soft-deleted"
        if document.get("processing_status") not in {"cancelled", "completed"}:
            return (
                f"deleted evaluation document {name} has unexpected processing "
                f"status {document.get('processing_status')}"
            )
        return None

    if document.get("is_deleted") is True:
        return f"evaluation document {name} is unexpectedly deleted"
    if document.get("processing_status") != "completed":
        return f"document processing for {name} is not completed"
    return None


async def validate_dataset_fixtures(
    dataset: EvaluationDataset,
) -> dict[str, int]:
    """Verify all referenced identities, documents, chunks, and embeddings."""
    db = get_database()
    document_ids = sorted({
        document_id
        for case in dataset.cases
        for document_id in case.relevant_document_ids
    })
    chunk_ids = sorted({
        chunk_id
        for case in dataset.cases
        for chunk_id in case.relevant_chunk_ids
    })
    user_contexts = {
        (case.user_id, case.organization_id)
        for case in dataset.cases
    }
    evaluation_org_ids = {
        case.organization_id
        for case in dataset.cases
        if case.user_role == "owner"
    }
    evaluation_org_id = (
        next(iter(evaluation_org_ids))
        if len(evaluation_org_ids) == 1
        else None
    )
    fixture_names = sorted({
        name
        for case in dataset.cases
        for name in case.fixture_document_names
    })
    deleted_fixture_names = {
        name
        for case in dataset.cases
        if case.category == CaseCategory.DELETED_DOCUMENT
        for name in case.fixture_document_names
    }
    document_query: dict = {"_id": {"$in": document_ids}}
    if fixture_names and evaluation_org_id:
        document_query = {
            "$or": [
                {"_id": {"$in": document_ids}},
                {
                    "name": {"$in": fixture_names},
                    "organization_id": evaluation_org_id,
                },
            ]
        }

    documents = await db["documents"].find(
        document_query
    ).to_list(length=None) if document_ids or fixture_names else []
    document_map = {str(document["_id"]): document for document in documents}
    documents_by_name: dict[str, list[dict]] = {}
    for document in documents:
        documents_by_name.setdefault(document.get("name", ""), []).append(document)

    chunks = await db["document_chunks"].find(
        {"id": {"$in": chunk_ids}}
    ).to_list(length=len(chunk_ids)) if chunk_ids else []
    chunk_map = {str(chunk["id"]): chunk for chunk in chunks}

    missing: list[str] = []
    for document_id in document_ids:
        if document_id not in document_map:
            missing.append(f"document {document_id}")
    fixture_documents: dict[str, dict] = {}
    for case in dataset.cases:
        for name in case.fixture_document_names:
            matches = documents_by_name.get(name, [])
            if not matches:
                missing.append(f"evaluation document named {name}")
            elif len(matches) > 1:
                matching_ids = set(case.relevant_document_ids)
                selected = next(
                    (doc for doc in matches if str(doc["_id"]) in matching_ids),
                    None,
                )
                if selected is None:
                    missing.append(
                        f"ambiguous evaluation document name {name}"
                    )
                else:
                    fixture_documents[name] = selected
            else:
                fixture_documents[name] = matches[0]
            document = fixture_documents.get(name)
            if document is not None:
                if evaluation_org_id and (
                    document.get("organization_id") != evaluation_org_id
                ):
                    missing.append(
                        f"evaluation document {name} is outside the dedicated "
                        "evaluation organization"
                    )
                processing_job_id = document.get("processing_job_id")
                processing_job = await db["processing_jobs"].find_one(
                    {"id": processing_job_id}
                ) if processing_job_id else None
                state_error = _document_fixture_state_error(
                    name,
                    document,
                    expected_deleted=name in deleted_fixture_names,
                    processing_job_status=(
                        processing_job.get("status")
                        if processing_job is not None
                        else None
                    ),
                )
                if state_error is not None:
                    missing.append(state_error)

    fixture_document_ids = {
        str(document["_id"])
        for document in fixture_documents.values()
    }
    if fixture_document_ids != set(document_ids):
        missing.append(
            "dataset relevant_document_ids do not match the persisted "
            "evaluation fixture documents"
        )
    for chunk_id in chunk_ids:
        chunk = chunk_map.get(chunk_id)
        if chunk is None:
            missing.append(f"chunk {chunk_id}")
            continue
        if not isinstance(chunk.get("embedding"), list):
            missing.append(f"embedding for chunk {chunk_id}")
        elif len(chunk["embedding"]) != EMBEDDING_DIMENSION:
            missing.append(
                f"embedding dimension for chunk {chunk_id}: "
                f"expected {EMBEDDING_DIMENSION}, got {len(chunk['embedding'])}"
            )
        if str(chunk.get("document_id")) not in document_map:
            missing.append(
                f"parent document for chunk {chunk_id}"
            )
    for case in dataset.cases:
        expected_document_ids = set(case.relevant_document_ids)
        resolved_chunk_ids: list[str] = []
        for chunk_id in case.relevant_chunk_ids:
            chunk = chunk_map.get(chunk_id)
            if (
                chunk is not None
                and str(chunk.get("document_id")) not in expected_document_ids
            ):
                missing.append(
                    f"case {case.case_id}: chunk {chunk_id} does not belong "
                    "to one of its relevant documents"
                )
            elif chunk is not None:
                resolved_chunk_ids.append(str(chunk["id"]))
        for chunk_ref in case.relevant_chunk_refs:
            filename = chunk_ref["document_name"]
            document = fixture_documents.get(filename)
            if document is None:
                continue
            chunk_index = chunk_ref.get("chunk_index")
            if chunk_index is None:
                missing.append(
                    f"case {case.case_id}: unresolved persisted chunk "
                    f"reference for {filename}"
                )
                continue
            chunk = await db["document_chunks"].find_one(
                {
                    "document_id": str(document["_id"]),
                    "chunk_index": chunk_index,
                }
            )
            if chunk is None:
                missing.append(
                    f"case {case.case_id}: chunk index "
                    f"{chunk_index} for {filename}"
                )
            else:
                resolved_chunk_ids.append(str(chunk["id"]))

        if set(resolved_chunk_ids) != set(case.relevant_chunk_ids):
            missing.append(
                f"case {case.case_id}: relevant_chunk_ids do not match "
                "persisted evidence references"
            )
        if case.expected_retrieval_count is not None:
            if case.expected_authorization_outcome == "authorized":
                # For authorized labeled cases, expected_retrieval_count is the
                # minimum number of relevant labeled chunks expected to be
                # retrievable/cited for the case.
                if case.relevant_chunk_ids and case.expected_retrieval_count > len(case.relevant_chunk_ids):
                    missing.append(
                        f"case {case.case_id}: expected_retrieval_count exceeds "
                        "labeled relevant chunk count"
                    )
                if not case.relevant_chunk_ids and case.expected_retrieval_count != 0:
                    missing.append(
                        f"case {case.case_id}: expected_retrieval_count must be 0 "
                        "when no relevant chunks are labeled"
                    )
            else:
                # For denied/revoked/deleted/unauthorized cases, expected_retrieval_count
                # is the number of target-document chunks that may be exposed (must be 0).
                if case.expected_retrieval_count != 0:
                    missing.append(
                        f"case {case.case_id}: denied cases must expect 0 target chunks"
                    )

    for user_id, organization_id in sorted(user_contexts):
        user = await db["users"].find_one({"_id": user_id})
        membership = await db["organization_members"].find_one(
            {
                "user_id": user_id,
                "organization_id": organization_id,
                "status": "active",
            }
        )
        if user is None:
            missing.append(f"user {user_id}")
        if membership is None:
            missing.append(
                f"active membership for user {user_id} in organization "
                f"{organization_id}"
            )
        elif membership.get("role") != next(
            (
                case.user_role
                for case in dataset.cases
                if case.user_id == user_id
                and case.organization_id == organization_id
            ),
            None,
        ):
            missing.append(
                f"role mismatch for user {user_id} in organization "
                f"{organization_id}"
            )
        if (
            user is not None
            and user.get("parent_organization_id") != organization_id
        ):
            missing.append(
                f"organization mismatch for evaluation user {user_id}"
            )

    if missing:
        detail = "\n".join(f"- {item}" for item in missing)
        raise MissingEvaluationFixtures(
            "Real evaluation stopped: evaluation fixtures are missing or "
            "incomplete. These are corpus/setup failures, not RAG quality "
            f"results:\n{detail}"
        )

    all_document_chunks = await db["document_chunks"].count_documents(
        {"document_id": {"$in": document_ids}}
    ) if document_ids else 0
    embedding_chunks = await db["document_chunks"].count_documents(
        {
            "document_id": {"$in": document_ids},
            "embedding": {"$exists": True},
        }
    ) if document_ids else 0

    return {
        "document_count": len(document_map),
        "chunk_count": all_document_chunks,
        "embedding_count": embedding_chunks,
    }
