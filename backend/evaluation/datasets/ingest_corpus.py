"""Ingest evaluation fixtures through authenticated KMS APIs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import BACKEND_DIR
from app.db.mongodb import close_mongodb_connection, connect_to_mongodb, get_database
from app.services.embedding_service import EMBEDDING_DIMENSION
from app.services.vector_search_service import semantic_search
from main import app


DATASETS_DIR = Path(__file__).resolve().parent
DOCUMENTS_DIR = DATASETS_DIR / "documents"
DATASET_PATH = DATASETS_DIR / "kms_rag_dataset.json"
METADATA_PATH = DATASETS_DIR / "phase4_ingestion_metadata.json"
API_PREFIX = "/api/v1"
EVALUATION_ORG_NAME = "KMS RAG Evaluation Organization"
RECIPIENT_ORG_NAME = "KMS RAG Evaluation Recipient Organization"
OWNER_EMAIL = "eval-phase4-owner@eval.test"
RECIPIENT_OWNER_EMAIL = "eval-phase4-recipient-owner@eval.test"
USER_EMAILS = {
    "admin": "eval-phase4-admin@eval.test",
    "member": "eval-phase4-member@eval.test",
    "viewer": "eval-phase4-viewer@eval.test",
    "unauthorized": "eval-phase4-unauthorized@eval.test",
    "cross_org_shared": "eval-phase4-cross-org-member@eval.test",
}


class IngestionSettings(BaseSettings):
    """Local opt-in and password for API-created evaluation identities."""

    ingestion_enabled: bool = Field(
        default=False,
        validation_alias="KMS_EVALUATION_INGESTION_ENABLED",
    )
    password: SecretStr | None = Field(
        default=None,
        validation_alias="KMS_EVALUATION_PASSWORD",
    )

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _dataset_fixture_paths() -> list[Path]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    fixture_names = sorted({
        filename
        for case in dataset["cases"]
        for filename in case.get("fixture_document_names", [])
    })
    if not fixture_names:
        raise RuntimeError("The evaluation dataset references no documents.")

    documents_root = DOCUMENTS_DIR.resolve()
    paths = []
    for filename in fixture_names:
        path = (DOCUMENTS_DIR / filename).resolve()
        if path.parent != documents_root:
            raise RuntimeError(
                f"Evaluation fixture must be a filename inside "
                f"{documents_root}: {filename}"
            )
        if not path.is_file():
            raise RuntimeError(
                f"Evaluation dataset references missing document fixture: "
                f"{filename}"
            )
        paths.append(path)
    return paths


def _dataset_deleted_fixture_names() -> set[str]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    return {
        filename
        for case in dataset["cases"]
        if case.get("category") == "deleted_document"
        for filename in case.get("fixture_document_names", [])
    }


def _require_success(response: httpx.Response, action: str) -> Any:
    if not response.is_success:
        raise RuntimeError(
            f"{action} failed with HTTP {response.status_code}: "
            f"{response.text[:500]}"
        )
    if not response.content:
        return None
    return response.json()


async def _login(client: httpx.AsyncClient, email: str, password: str) -> dict:
    response = await client.post(
        f"{API_PREFIX}/auth/login",
        json={"email": email, "password": password},
    )
    result = _require_success(response, "Evaluation identity login")
    if result.get("onboarding") or not result.get("access_token"):
        raise RuntimeError(
            f"Evaluation identity {email} has no active organization membership."
        )
    return result


async def _ensure_organization(
    client: httpx.AsyncClient,
    *,
    name: str,
    owner_email: str,
    password: str,
) -> dict:
    response = await client.get(
        f"{API_PREFIX}/organizations/",
        params={"search": name},
    )
    organizations = _require_success(response, "Evaluation organization lookup")
    organization = next(
        (item for item in organizations if item.get("name") == name),
        None,
    )
    if organization is None:
        response = await client.post(
            f"{API_PREFIX}/organizations/",
            json={
                "organization_name": name,
                "owner_email": owner_email,
                "owner_full_name": "KMS Evaluation Owner",
                "password": password,
            },
        )
        created = _require_success(response, "Evaluation organization creation")
        organization = created.get("organization")
        if not isinstance(organization, dict) or not organization.get("id"):
            raise RuntimeError(
                f"Evaluation organization creation returned no organization "
                f"ID for {name}."
            )

    login_result = await _login(client, owner_email, password)
    if login_result["user"]["organization_id"] != organization["id"]:
        raise RuntimeError(
            f"Authenticated owner does not belong to {name}."
        )
    return {
        "id": organization["id"],
        "owner_id": login_result["user"]["id"],
        "token": login_result["access_token"],
    }


async def _ensure_user(
    client: httpx.AsyncClient,
    *,
    organization: dict,
    organization_name: str,
    email: str,
    role: str,
    password: str,
) -> dict:
    response = await client.get(
        f"{API_PREFIX}/users/",
        headers=_headers(organization["token"]),
    )
    users = _require_success(response, f"Lookup of {role} evaluation identity")
    user = next((item for item in users if item.get("email") == email), None)
    if user is None:
        response = await client.post(
            f"{API_PREFIX}/users/",
            json={
                "email": email,
                "full_name": f"Evaluation {role.title()}",
                "password": password,
                "parent_organization_name": organization_name,
            },
        )
        created = _require_success(response, f"Create {role} evaluation identity")
        user = created["user"]

    response = await client.patch(
        f"{API_PREFIX}/organizations/{organization['id']}/members/"
        f"{user['id']}/role",
        headers=_headers(organization["token"]),
        json={"role": role},
    )
    _require_success(response, f"Assign {role} evaluation role")
    login_result = await _login(client, email, password)
    if login_result["user"]["organization_id"] != organization["id"]:
        raise RuntimeError(
            f"Evaluation identity {email} authenticated into an unexpected "
            "organization."
        )
    return {
        **user,
        "token": login_result["access_token"],
    }


async def _ensure_document(
    client: httpx.AsyncClient,
    *,
    organization_id: str,
    owner_token: str,
    path: Path,
    db: Any,
    allow_soft_deleted: bool = False,
) -> dict:
    content = path.read_bytes()
    content_hash = hashlib.sha256(content).hexdigest()
    existing = await db["documents"].find(
        {
            "organization_id": organization_id,
            "name": path.name,
        }
    ).to_list(length=20)

    document = None
    for candidate in existing:
        storage_path = Path(candidate.get("storage_path", ""))
        if storage_path.is_file():
            stored_hash = hashlib.sha256(storage_path.read_bytes()).hexdigest()
            if stored_hash == content_hash:
                document = candidate
                break
    if existing and document is None:
        raise RuntimeError(
            f"An evaluation document named {path.name} already exists with "
            "different or unavailable source content. Refusing to duplicate it."
        )

    if document is None:
        response = await client.post(
            f"{API_PREFIX}/documents/upload",
            headers=_headers(owner_token),
            files={"file": (path.name, content, "text/plain")},
        )
        uploaded = _require_success(response, f"Upload {path.name}")
        document_id = uploaded["id"]
    else:
        document_id = str(document["_id"])

    if document is not None and document.get("is_deleted") is True:
        if not allow_soft_deleted:
            raise RuntimeError(
                f"Evaluation document {path.name} is unexpectedly deleted."
            )
        status = document.get("processing_status")
    else:
        deadline = time.monotonic() + 180
        while True:
            response = await client.get(
                f"{API_PREFIX}/documents/{document_id}/processing-status",
                headers=_headers(owner_token),
            )
            status_data = _require_success(
                response,
                f"Processing status for {path.name}",
            )
            status = status_data.get("processing_status")
            if status == "completed":
                break
            if status in {"failed", "cancelled"}:
                raise RuntimeError(
                    f"Document processing for {path.name} ended as {status}: "
                    f"{status_data.get('processing_error') or 'no error detail'}"
                )
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Document processing for {path.name} did not complete "
                    "within 180 seconds. Confirm the normal KMS document "
                    "worker is running."
                )
            await asyncio.sleep(2)

    chunks = await db["document_chunks"].find(
        {"document_id": document_id}
    ).sort("chunk_index", 1).to_list(length=None)
    if not chunks:
        raise RuntimeError(
            f"Document {path.name} completed without persisted chunks."
        )
    invalid_embeddings = [
        chunk.get("id", "<unknown>")
        for chunk in chunks
        if not isinstance(chunk.get("embedding"), list)
        or len(chunk["embedding"]) != EMBEDDING_DIMENSION
    ]
    if invalid_embeddings:
        raise RuntimeError(
            f"Document {path.name} has missing or invalid embeddings for "
            f"chunks: {invalid_embeddings[:5]}"
        )
    persisted_document = await db["documents"].find_one(
        {"_id": document_id, "organization_id": organization_id}
    )
    is_soft_deleted = (
        persisted_document is not None
        and persisted_document.get("is_deleted") is True
    )
    if persisted_document is None or (
        is_soft_deleted
        and (
            not allow_soft_deleted
            or persisted_document.get("processing_status")
            not in {"cancelled", "completed"}
        )
    ) or (
        not is_soft_deleted
        and persisted_document.get("processing_status") != "completed"
    ):
        raise RuntimeError(
            f"Document {path.name} has no successfully completed processing "
            "job in the evaluation organization."
        )
    status = persisted_document["processing_status"]
    processing_job_id = persisted_document.get("processing_job_id")
    processing_job = await db["processing_jobs"].find_one(
        {"id": processing_job_id}
    ) if processing_job_id else None
    if processing_job is None or processing_job.get("status") != "completed":
        raise RuntimeError(
            f"Document {path.name} does not have a completed processing job "
            "record."
        )

    return {
        "document_id": document_id,
        "document_name": path.name,
        "organization_id": organization_id,
        "source_sha256": content_hash,
        "processing_status": status,
        "processing_job_id": processing_job_id,
        "processing_job_status": processing_job["status"],
        "chunk_count": len(chunks),
        "embedding_count": len(chunks),
        "chunks": [
            {
                "id": chunk["id"],
                "chunk_index": chunk["chunk_index"],
                "content": chunk.get("content", ""),
                "page_number": chunk.get("page_number"),
                "section_title": chunk.get("section_title"),
            }
            for chunk in chunks
        ],
    }


async def _verify_vector_retrieval(
    *,
    query: str,
    organization_id: str,
    user_id: str,
    expected_document_id: str,
) -> list[dict]:
    chunks = await semantic_search(
        query=query,
        organization_id=organization_id,
        user_id=user_id,
        top_k=20,
    )
    if not any(chunk.get("document_id") == expected_document_id for chunk in chunks):
        raise RuntimeError(
            "Vector search did not return the expected evaluation document "
            f"{expected_document_id}."
        )
    return chunks


def _update_dataset(
    document_records: dict[str, dict],
    identities: dict[str, dict],
    organizations: dict[str, dict],
) -> None:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    for case in dataset["cases"]:
        fixture_names = case.get("fixture_document_names", [])
        chunk_refs = case.get("relevant_chunk_refs", [])
        document_ids = []
        chunk_ids = []
        for filename in fixture_names:
            record = document_records[filename]
            document_ids.append(record["document_id"])
        for chunk_ref in chunk_refs:
            filename = chunk_ref["document_name"]
            persisted_chunks = document_records[filename]["chunks"]
            if chunk_ref.get("evidence_text"):
                evidence = chunk_ref["evidence_text"].casefold()
                matches = [
                    chunk
                    for chunk in persisted_chunks
                    if evidence in chunk["content"].casefold()
                ]
                if len(matches) != 1:
                    raise RuntimeError(
                        f"Dataset case {case['case_id']} evidence for "
                        f"{filename} matched {len(matches)} persisted chunks; "
                        "expected exactly one."
                    )
                matched_chunk = matches[0]
                chunk_ref["chunk_index"] = matched_chunk["chunk_index"]
            else:
                matched_chunk = next(
                    (
                        chunk for chunk in persisted_chunks
                        if chunk["chunk_index"] == chunk_ref["chunk_index"]
                    ),
                    None,
                )
            if matched_chunk is None:
                raise RuntimeError(
                    f"Dataset case {case['case_id']} expects chunk index "
                    f"{chunk_ref.get('chunk_index')} in {filename}, but that persisted chunk "
                    "does not exist."
                )
            chunk_ids.append(matched_chunk["id"])

        if len(set(chunk_ids)) != len(chunk_ids):
            raise RuntimeError(
                f"Dataset case {case['case_id']} resolves multiple evidence "
                "references to the same persisted chunk."
            )

        case["relevant_document_ids"] = document_ids
        case["relevant_chunk_ids"] = chunk_ids
        if fixture_names:
            case["expected_sources"] = [
                {
                    "document_id": document_records[name]["document_id"],
                    "document_name": name,
                    "page_number": None,
                }
                for name in fixture_names
            ]

        if case["case_id"] in {"kms-eval-011", "kms-eval-013"}:
            user = identities["cross_org_shared"]
            case["user_id"] = user["id"]
            case["organization_id"] = organizations["recipient"]["id"]
            case["user_role"] = "member"
        elif case["case_id"] == "kms-eval-012":
            user = identities["unauthorized"]
            case["user_id"] = user["id"]
            case["organization_id"] = organizations["recipient"]["id"]
            case["user_role"] = "member"
        elif case["case_id"] == "kms-eval-014":
            case["user_id"] = identities["owner"]["id"]
            case["organization_id"] = organizations["evaluation"]["id"]
            case["user_role"] = "owner"
        else:
            case["user_id"] = identities["owner"]["id"]
            case["organization_id"] = organizations["evaluation"]["id"]
            case["user_role"] = "owner"

    dataset["ground_truth_notes"] = (
        "Answers and relevant chunk IDs are resolved from persisted KMS "
        "documents and chunks by evaluation ingestion. Document IDs and chunk "
        "IDs in this file are written from the KMS database after successful "
        "processing; they are not generated by the evaluator."
    )
    DATASET_PATH.write_text(
        json.dumps(dataset, indent=2) + "\n",
        encoding="utf-8",
    )


async def ingest_corpus() -> dict:
    """Create isolated identities and ingest/verify the evaluation corpus."""
    config = IngestionSettings()
    if not config.ingestion_enabled:
        raise RuntimeError(
            "Ingestion is disabled. Set KMS_EVALUATION_INGESTION_ENABLED=true "
            "in the backend's local .env before running this utility."
        )
    if config.password is None or len(config.password.get_secret_value()) < 8:
        raise RuntimeError(
            "Set KMS_EVALUATION_PASSWORD (minimum 8 characters) in the "
            "backend's local .env. Do not pass it on the command line."
        )
    password = config.password.get_secret_value()
    fixture_paths = _dataset_fixture_paths()
    deleted_fixture_names = _dataset_deleted_fixture_names()

    await connect_to_mongodb()
    db = get_database()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://kms-evaluation.local",
            timeout=30,
        ) as client:
            evaluation_org = await _ensure_organization(
                client,
                name=EVALUATION_ORG_NAME,
                owner_email=OWNER_EMAIL,
                password=password,
            )
            recipient_org = await _ensure_organization(
                client,
                name=RECIPIENT_ORG_NAME,
                owner_email=RECIPIENT_OWNER_EMAIL,
                password=password,
            )
            organizations = {
                "evaluation": evaluation_org,
                "recipient": recipient_org,
            }
            identities = {
                "owner": {
                    "id": evaluation_org["owner_id"],
                    "email": OWNER_EMAIL,
                }
            }
            for role in ("admin", "member", "viewer"):
                identities[role] = await _ensure_user(
                    client,
                    organization=evaluation_org,
                    organization_name=EVALUATION_ORG_NAME,
                    email=USER_EMAILS[role],
                    role=role,
                    password=password,
                )
            identities["unauthorized"] = await _ensure_user(
                client,
                organization=recipient_org,
                organization_name=RECIPIENT_ORG_NAME,
                email=USER_EMAILS["unauthorized"],
                role="member",
                password=password,
            )
            identities["cross_org_shared"] = await _ensure_user(
                client,
                organization=recipient_org,
                organization_name=RECIPIENT_ORG_NAME,
                email=USER_EMAILS["cross_org_shared"],
                role="member",
                password=password,
            )

            document_records = {}
            for path in fixture_paths:
                document_records[path.name] = await _ensure_document(
                    client,
                    organization_id=evaluation_org["id"],
                    owner_token=evaluation_org["token"],
                    path=path,
                    db=db,
                    allow_soft_deleted=path.name in deleted_fixture_names,
                )

            for filename, record in document_records.items():
                if filename in deleted_fixture_names:
                    record["vector_search_chunk_ids"] = []
                    continue
                source_lines = [
                    line.strip()
                    for line in (DOCUMENTS_DIR / filename).read_text(
                        encoding="utf-8"
                    ).splitlines()
                    if len(line.strip()) > 12
                ]
                query = " ".join(source_lines[:3])
                found_chunks = await _verify_vector_retrieval(
                    query=query,
                    organization_id=evaluation_org["id"],
                    user_id=evaluation_org["owner_id"],
                    expected_document_id=record["document_id"],
                )
                record["vector_search_chunk_ids"] = [
                    chunk["id"]
                    for chunk in found_chunks
                    if chunk.get("document_id") == record["document_id"]
                ]

            leave_record = document_records["leave-policy.txt"]
            for role in ("member", "viewer"):
                response = await client.post(
                    f"{API_PREFIX}/documents/{leave_record['document_id']}/permissions",
                    headers=_headers(evaluation_org["token"]),
                    json={
                        "user_id": identities[role]["id"],
                        "permission": "viewer",
                    },
                )
                _require_success(
                    response,
                    f"Grant leave-policy access to evaluation {role}",
                )

            role_verification = {}
            for role in ("owner", "admin", "member", "viewer"):
                user_id = identities[role]["id"]
                role_chunks = await _verify_vector_retrieval(
                    query="full-time annual leave entitlement",
                    organization_id=evaluation_org["id"],
                    user_id=user_id,
                    expected_document_id=document_records[
                        "leave-policy.txt"
                    ]["document_id"],
                )
                role_verification[role] = {
                    "user_id": user_id,
                    "retrieved_target_chunk_ids": [
                        chunk["id"]
                        for chunk in role_chunks
                        if chunk.get("document_id")
                        == document_records["leave-policy.txt"]["document_id"]
                    ],
                    "authorized": True,
                }

            shared_record = document_records["shared-budget.txt"]
            shared_response = await client.post(
                f"{API_PREFIX}/documents/{shared_record['document_id']}/permissions",
                headers=_headers(evaluation_org["token"]),
                json={
                    "user_id": identities["cross_org_shared"]["id"],
                    "permission": "viewer",
                },
            )
            _require_success(shared_response, "Share evaluation budget document")
            shared_chunks = await _verify_vector_retrieval(
                query="Q4 cross-organization budget revenue projection",
                organization_id=recipient_org["id"],
                user_id=identities["cross_org_shared"]["id"],
                expected_document_id=shared_record["document_id"],
            )

            revoked_record = document_records["revoked-shared.txt"]
            response = await client.post(
                f"{API_PREFIX}/documents/{revoked_record['document_id']}/permissions",
                headers=_headers(evaluation_org["token"]),
                json={
                    "user_id": identities["cross_org_shared"]["id"],
                    "permission": "viewer",
                },
            )
            _require_success(response, "Share revoked-permission fixture")
            response = await client.delete(
                f"{API_PREFIX}/documents/{revoked_record['document_id']}/"
                f"permissions/{identities['cross_org_shared']['id']}",
                headers=_headers(evaluation_org["token"]),
            )
            _require_success(response, "Revoke evaluation document permission")

            denied_checks = [
                (
                    "unauthorized",
                    document_records["hr-restricted.txt"]["document_id"],
                    "restricted confidential employee salary",
                ),
                (
                    "cross_org_shared",
                    revoked_record["document_id"],
                    "previously shared project migration",
                ),
            ]
            for identity_name, document_id, query in denied_checks:
                result_chunks = await semantic_search(
                    query=query,
                    organization_id=recipient_org["id"],
                    user_id=identities[identity_name]["id"],
                    top_k=20,
                )
                if any(chunk.get("document_id") == document_id for chunk in result_chunks):
                    raise RuntimeError(
                        f"Permission verification failed: denied document "
                        f"{document_id} was returned by semantic search."
                    )

            deleted_record = document_records["deleted-document.txt"]
            if not (await db["documents"].find_one(
                {"_id": deleted_record["document_id"], "is_deleted": True}
            )):
                response = await client.delete(
                    f"{API_PREFIX}/documents/{deleted_record['document_id']}",
                    headers=_headers(evaluation_org["token"]),
                )
                _require_success(response, "Soft-delete evaluation document")
            deleted_results = await semantic_search(
                query="legacy archive discontinued project",
                organization_id=evaluation_org["id"],
                user_id=evaluation_org["owner_id"],
                top_k=20,
            )
            if any(
                chunk.get("document_id") == deleted_record["document_id"]
                for chunk in deleted_results
            ):
                raise RuntimeError(
                    "Permission verification failed: soft-deleted document "
                    "was returned by semantic search."
                )

            _update_dataset(document_records, identities, organizations)
            metadata = {
                "metadata_version": 1,
                "organization_id": evaluation_org["id"],
                "organization_name": EVALUATION_ORG_NAME,
                "recipient_organization_id": recipient_org["id"],
                "recipient_organization_name": RECIPIENT_ORG_NAME,
                "identities": {
                    name: {
                        "user_id": user["id"],
                        "email": user["email"],
                        "role": name if name in {"owner", "admin", "member", "viewer"} else "member",
                    }
                    for name, user in identities.items()
                },
                "documents": {
                    filename: {
                        **record,
                        "chunks": [
                            {
                                key: value
                                for key, value in chunk.items()
                                if key != "content"
                            }
                            for chunk in record["chunks"]
                        ],
                    }
                    for filename, record in document_records.items()
                },
                "permission_verification": {
                    "roles_verified": ["owner", "admin", "member", "viewer"],
                    "cross_org_share_verified": True,
                    "revocation_verified": True,
                    "unauthorized_access_verified": True,
                    "deleted_document_excluded": True,
                    "role_retrieval": role_verification,
                    "cross_org_shared_chunk_ids": [
                        chunk["id"]
                        for chunk in shared_chunks
                        if chunk.get("document_id") == shared_record["document_id"]
                    ],
                },
            }
            METADATA_PATH.write_text(
                json.dumps(metadata, indent=2) + "\n",
                encoding="utf-8",
            )
            print(
                f"Evaluation corpus verified: {len(document_records)} documents, "
                f"{sum(item['chunk_count'] for item in document_records.values())} "
                "persisted chunks and embeddings."
            )
            return metadata
    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(ingest_corpus())
