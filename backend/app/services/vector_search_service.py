
import asyncio
import logging

from app.db.mongodb import get_database
from app.core.permissions import get_document_access_levels
from app.schemas.organizations import MembershipStatus, OrgRole
from app.services.embedding_service import encode_query
from app.repositories.organizations_member_repository import get_membership
from app.repositories.resource_permission_repository import (
    list_active_permissions_for_user,
)


logger = logging.getLogger(__name__)

CHUNK_COLLECTION = "document_chunks"
DOCUMENT_COLLECTION = "documents"
INDEX_NAME = "document_chunks_vector_index"

DEFAULT_TOP_K = 5
MAX_TOP_K = 20
NUM_CANDIDATES_MULTIPLIER = 20
EMBEDDING_DIMENSION = 384


async def semantic_search(
    query: str,
    organization_id: str,
    user_id: str,
    top_k: int = DEFAULT_TOP_K,
) -> list[dict]:
    """
    Retrieve semantically relevant chunks only from documents
    the current user is authorized to access.
    """

    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if (
        not isinstance(organization_id, str)
        or not organization_id.strip()
        or not isinstance(user_id, str)
        or not user_id.strip()
    ):
        raise ValueError("organization_id and user_id are required.")

    if not isinstance(top_k, int) or isinstance(top_k, bool):
        raise ValueError("top_k must be an integer.")

    if top_k < 1 or top_k > MAX_TOP_K:
        raise ValueError(
            f"top_k must be between 1 and {MAX_TOP_K}."
        )

    organization_id = organization_id.strip()
    user_id = user_id.strip()
    query = query.strip()

    # Validate active membership before expensive vector-search operations.
    membership = await get_membership(
        organization_id=organization_id,
        user_id=user_id,
    )
    if (
        membership is None
        or membership.get("status") != MembershipStatus.ACTIVE.value
        or membership.get("role")
        not in {
            OrgRole.OWNER.value,
            OrgRole.ADMIN.value,
            OrgRole.MEMBER.value,
            OrgRole.VIEWER.value,
        }
    ):
        return []

    db = get_database()
    chunk_collection = db[CHUNK_COLLECTION]
    document_collection = db[DOCUMENT_COLLECTION]

    # Stage 1: Generate query embedding.
    query_embedding = await asyncio.to_thread(
        encode_query,
        query,
    )

    logger.info(
        "RAG | QUERY EMBEDDING GENERATED | DIMENSION: %s",
        len(query_embedding),
    )

    if len(query_embedding) != EMBEDDING_DIMENSION:
        raise RuntimeError(
            "Query embedding dimension does not match "
            "the configured vector index."
        )

    logger.info(
        "RAG | QUERY EMBEDDING VALIDATED | DIMENSION: %s",
        EMBEDDING_DIMENSION,
    )

    # Stage 2: Retrieve candidate chunks.
    candidate_limit = min(
        max(top_k * NUM_CANDIDATES_MULTIPLIER, 100),
        400,
    )

    pipeline = [
        {
            "$vectorSearch": {
                "index": INDEX_NAME,
                "path": "embedding",
                "queryVector": query_embedding,
                "numCandidates": max(candidate_limit * 10, 1000),
                "limit": candidate_limit,
                "filter": {
                    "organization_id": organization_id,
                },
            }
        },
        {
            "$project": {
                "_id": 0,
                "id": 1,
                "document_id": 1,
                "chunk_index": 1,
                "content": 1,
                "source_text": 1,
                "section_title": 1,
                "page_number": 1,
                "metadata": 1,
                "organization_id": 1,
                "score": {
                    "$meta": "vectorSearchScore",
                },
            }
        },
    ]

    logger.info(
        "RAG | VECTOR SEARCH STARTED | ORGANIZATION: %s | "
        "INDEX: %s | CANDIDATE LIMIT: %s",
        organization_id,
        INDEX_NAME,
        candidate_limit,
    )

    cursor = await chunk_collection.aggregate(pipeline)
    candidates = await cursor.to_list(length=candidate_limit)

    direct_permissions = await list_active_permissions_for_user(
        user_id,
        organization_id,
    )
    shared_documents_by_organization: dict[str, set[str]] = {}
    for permission in direct_permissions:
        source_organization_id = permission.get("organization_id")
        document_id = permission.get("resource_id")
        if (
            source_organization_id
            and source_organization_id != organization_id
            and document_id
        ):
            shared_documents_by_organization.setdefault(
                source_organization_id,
                set(),
            ).add(document_id)

    for source_organization_id, shared_document_ids in (
        shared_documents_by_organization.items()
    ):
        shared_pipeline = [
            {
                "$vectorSearch": {
                    "index": INDEX_NAME,
                    "path": "embedding",
                    "queryVector": query_embedding,
                    "numCandidates": max(candidate_limit * 10, 1000),
                    "limit": candidate_limit,
                    "filter": {
                        "organization_id": source_organization_id,
                    },
                }
            },
            {
                "$match": {
                    "document_id": {
                        "$in": sorted(shared_document_ids),
                    },
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "id": 1,
                    "document_id": 1,
                    "chunk_index": 1,
                    "content": 1,
                    "source_text": 1,
                    "section_title": 1,
                    "page_number": 1,
                    "metadata": 1,
                    "organization_id": 1,
                    "score": {"$meta": "vectorSearchScore"},
                }
            },
        ]
        shared_cursor = await chunk_collection.aggregate(shared_pipeline)
        candidates.extend(
            await shared_cursor.to_list(length=candidate_limit)
        )

    candidates.sort(
        key=lambda chunk: float(chunk.get("score") or 0),
        reverse=True,
    )

    logger.info(
        "RAG | VECTOR SEARCH COMPLETED | CANDIDATES: %s",
        len(candidates),
    )

    if not candidates:
        logger.warning(
            "SEMANTIC SEARCH | ZERO CANDIDATES | "
            "ORGANIZATION: %s | INDEX: %s",
            organization_id,
            INDEX_NAME,
        )
        return []

    # Stage 3: Resolve parent documents.
    document_ids = list({
        chunk["document_id"]
        for chunk in candidates
        if chunk.get("document_id")
    })
    source_organization_ids = list(
        {
            chunk.get("organization_id") or organization_id
            for chunk in candidates
            if chunk.get("document_id")
        }
    )

    documents_cursor = document_collection.find(
        {
            "_id": {"$in": document_ids},
            "organization_id": {"$in": source_organization_ids},
            "is_deleted": {"$ne": True},
        }
    )

    documents = await documents_cursor.to_list(
        length=len(document_ids)
    )

    logger.info(
        "RAG | PARENT DOCUMENT RESOLUTION | "
        "UNIQUE DOCUMENT IDS: %s | FOUND: %s",
        len(document_ids),
        len(documents),
    )

    if not documents:
        logger.warning(
            "SEMANTIC SEARCH | NO PARENT DOCUMENTS FOUND | "
            "ORGANIZATION: %s",
            organization_id,
        )
        return []

    # Stage 4: Batch authorization using the existing permission service.
    current_user = {
        "id": user_id,
        "organization_id": organization_id,
    }

    document_map = {
        document["_id"]: document
        for document in documents
    }

    access_levels = await get_document_access_levels(
        current_user=current_user,
        documents=documents,
    )

    authorized_chunks = []
    permission_allowed = 0
    permission_denied = 0
    missing_documents = 0

    for chunk in candidates:
        document_id = chunk.get("document_id")

        if not document_id:
            missing_documents += 1
            continue

        document = document_map.get(document_id)

        if document is None:
            missing_documents += 1
            continue

        access_level = access_levels.get(document_id)

        if access_level not in {"owner", "admin", "member", "viewer"}:
            permission_denied += 1
            continue

        permission_allowed += 1

        chunk["document_name"] = document.get("name")
        chunk["filename"] = document.get("name")
        # Older chunks store the extracted passage in `content`; newer
        # consumers use the explicit source_text field. Fall back without
        # changing the persisted chunk schema.
        chunk["source_text"] = chunk.get("source_text") or chunk.get("content")
        chunk["organization_id"] = (
            chunk.get("organization_id")
            or document.get("organization_id")
        )
        authorized_chunks.append(chunk)

        if len(authorized_chunks) >= top_k:
            break

    logger.info(
        "SEMANTIC SEARCH | CANDIDATES: %s | AUTHORIZED: %s",
        len(candidates),
        len(authorized_chunks),
    )

    logger.info(
        "RAG | BATCH PERMISSION FILTERING | "
        "ALLOWED: %s | DENIED: %s | MISSING DOCUMENTS: %s | "
        "RETURNED: %s",
        permission_allowed,
        permission_denied,
        missing_documents,
        len(authorized_chunks),
    )

    return authorized_chunks
