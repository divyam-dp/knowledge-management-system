import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.security import hash_password
from app.db.mongodb import (
    close_mongodb_connection,
    connect_to_mongodb,
    get_database,
)
from app.repositories.document_chunk_repository import (
    replace_document_chunks,
)
from app.services.embedding_service import encode_documents
from app.schemas.organizations import (
    JoinRequestStatus,
    MembershipStatus,
    OrgRole,
    OrgStatus,
)
from app.schemas.users import UserStatus
from app.storage.local_storage import STORAGE_DIR

QA_PASSWORD = "KmsTest!2026"

RESET_COLLECTIONS = (
    "document_chunks",
    "documents",
    "folders",
    "processing_jobs",
    "organization_join_requests",
    "organization_members",
    "organizations",
    "users",
)

ORGANIZATIONS = [
    {
        "_id": "qa-org-acme",
        "name": "Acme QA",
        "owner_user_id": "qa-user-owner-a",
        "status": OrgStatus.ACTIVE.value,
    },
    {
        "_id": "qa-org-beta",
        "name": "Beta QA",
        "owner_user_id": "qa-user-owner-b",
        "status": OrgStatus.ACTIVE.value,
    },
]

USERS = [
    ("qa-user-owner-a", "owner.a@acme.test", "Acme Owner", "qa-org-acme"),
    ("qa-user-admin-a", "admin.a@acme.test", "Acme Admin", "qa-org-acme"),
    ("qa-user-member-a", "member.a@acme.test", "Acme Member", "qa-org-acme"),
    ("qa-user-viewer-a", "viewer.a@acme.test", "Acme Viewer", "qa-org-acme"),
    ("qa-user-owner-b", "owner.b@beta.test", "Beta Owner", "qa-org-beta"),
    ("qa-user-member-b", "member.b@beta.test", "Beta Member", "qa-org-beta"),
    ("qa-user-applicant", "applicant@qa.test", "QA Applicant", None),
]

MEMBERSHIPS = [
    ("qa-user-owner-a", "qa-org-acme", OrgRole.OWNER, "ACME-0001"),
    ("qa-user-admin-a", "qa-org-acme", OrgRole.ADMIN, "ACME-0002"),
    ("qa-user-member-a", "qa-org-acme", OrgRole.MEMBER, "ACME-0003"),
    ("qa-user-viewer-a", "qa-org-acme", OrgRole.VIEWER, "ACME-0004"),
    ("qa-user-owner-b", "qa-org-beta", OrgRole.OWNER, "BETA-0001"),
    ("qa-user-member-b", "qa-org-beta", OrgRole.MEMBER, "BETA-0002"),
]

FOLDERS = [
    {
        "_id": "qa-folder-policies",
        "name": "Policies",
        "parent_folder_id": None,
        "organization_id": "qa-org-acme",
        "created_by": "qa-user-owner-a",
        "owner_id": "qa-user-owner-a",
    },
    {
        "_id": "qa-folder-hr",
        "name": "HR",
        "parent_folder_id": "qa-folder-policies",
        "organization_id": "qa-org-acme",
        "created_by": "qa-user-admin-a",
        "owner_id": "qa-user-admin-a",
    },
    {
        "_id": "qa-folder-beta",
        "name": "Guides",
        "parent_folder_id": None,
        "organization_id": "qa-org-beta",
        "created_by": "qa-user-owner-b",
        "owner_id": "qa-user-owner-b",
    },
]

DOCUMENTS = [
    {
        "_id": "qa-doc-handbook",
        "name": "employee-handbook.txt",
        "description": "QA handbook owned by the member.",
        "folder_id": None,
        "organization_id": "qa-org-acme",
        "owner_id": "qa-user-member-a",
        "created_by": "qa-user-member-a",
        "uploaded_by": "qa-user-member-a",
        "content": "Acme employee handbook.\n\nAll employees receive 20 days of leave per year.",
        "is_deleted": False,
    },
    {
        "_id": "qa-doc-policy",
        "name": "security-policy.txt",
        "description": "QA policy owned by the owner.",
        "folder_id": "qa-folder-policies",
        "organization_id": "qa-org-acme",
        "owner_id": "qa-user-owner-a",
        "created_by": "qa-user-owner-a",
        "uploaded_by": "qa-user-owner-a",
        "content": "Security policy.\n\nUse strong passwords and enable MFA.",
        "is_deleted": False,
    },
    {
        "_id": "qa-doc-binned",
        "name": "old-notes.txt",
        "description": "QA document in the bin.",
        "folder_id": None,
        "organization_id": "qa-org-acme",
        "owner_id": "qa-user-member-a",
        "created_by": "qa-user-member-a",
        "uploaded_by": "qa-user-member-a",
        "content": "Old notes that were moved to the bin.",
        "is_deleted": True,
    },
    {
        "_id": "qa-doc-beta",
        "name": "beta-guide.txt",
        "description": "QA guide owned by another organization.",
        "folder_id": "qa-folder-beta",
        "organization_id": "qa-org-beta",
        "owner_id": "qa-user-member-b",
        "created_by": "qa-user-member-b",
        "uploaded_by": "qa-user-member-b",
        "content": "Beta guide.\n\nThis content belongs to a different organization.",
        "is_deleted": False,
    },
]

CHUNKS = {
    "qa-doc-handbook": [
        {
            "chunk_index": 0,
            "content": "Acme employee handbook.",
            "section_title": "Handbook",
            "page_number": None,
            "chunk_size": 23,
            "metadata": {"source_type": "document"},
        },
        {
            "chunk_index": 1,
            "content": "All employees receive 20 days of leave per year.",
            "section_title": "Leave",
            "page_number": None,
            "chunk_size": 49,
            "metadata": {"source_type": "document"},
        },
    ],
    "qa-doc-beta": [
        {
            "chunk_index": 0,
            "content": "Beta guide. This content belongs to a different organization.",
            "section_title": "Guide",
            "page_number": None,
            "chunk_size": 58,
            "metadata": {"source_type": "document"},
        },
    ],
}


def write_document_file(document: dict, now: datetime) -> dict:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)

    storage_filename = f"{document['_id']}.txt"
    storage_path = STORAGE_DIR / storage_filename
    content = document["content"].encode("utf-8")
    storage_path.write_bytes(content)

    return {
        "storage_filename": storage_filename,
        "storage_path": str(storage_path),
        "size": len(content),
        "content_type": "text/plain",
        "created_at": now,
        "updated_at": now,
    }


async def reset_database(force: bool) -> None:
    db = get_database()

    if not force and "qa" not in db.name.lower():
        raise SystemExit(
            f"Refusing to reset non-QA database '{db.name}'. "
            "Use --force to override."
        )

    for collection_name in RESET_COLLECTIONS:
        await db[collection_name].delete_many({})


async def seed_database() -> None:
    db = get_database()
    now = datetime.now(timezone.utc)
    password_hash = hash_password(QA_PASSWORD)

    organizations = [
        {
            **organization,
            "created_at": now,
            "updated_at": now,
        }
        for organization in ORGANIZATIONS
    ]
    await db["organizations"].insert_many(organizations)

    users = [
        {
            "_id": user_id,
            "email": email,
            "full_name": full_name,
            "password_hash": password_hash,
            "parent_organization_id": organization_id,
            "status": UserStatus.ACTIVE.value,
            "created_at": now,
            "updated_at": now,
        }
        for user_id, email, full_name, organization_id in USERS
    ]
    await db["users"].insert_many(users)

    memberships = [
        {
            "_id": f"qa-membership-{user_id}",
            "user_id": user_id,
            "organization_id": organization_id,
            "employee_id": employee_id,
            "role": role.value,
            "status": MembershipStatus.ACTIVE.value,
            "joined_at": now,
            "left_at": None,
            "created_at": now,
            "updated_at": now,
        }
        for user_id, organization_id, role, employee_id in MEMBERSHIPS
    ]
    await db["organization_members"].insert_many(memberships)

    folders = [
        {
            **folder,
            "created_at": now,
            "updated_at": now,
            "is_deleted": False,
        }
        for folder in FOLDERS
    ]
    await db["folders"].insert_many(folders)

    documents = []

    for document in DOCUMENTS:
        file_metadata = write_document_file(document, now)
        deleted_at = now if document["is_deleted"] else None

        documents.append(
            {
                "_id": document["_id"],
                "name": document["name"],
                "description": document["description"],
                "folder_id": document["folder_id"],
                "organization_id": document["organization_id"],
                "created_by": document["created_by"],
                "owner_id": document["owner_id"],
                "uploaded_by": document["uploaded_by"],
                "status": "active",
                "processing_status": "completed",
                "is_deleted": document["is_deleted"],
                "deleted_at": deleted_at,
                "deleted_by": (
                    document["uploaded_by"]
                    if document["is_deleted"]
                    else None
                ),
                **file_metadata,
            }
        )

    await db["documents"].insert_many(documents)
    await db["documents"].update_many(
        {"is_deleted": False},
        {"$unset": {"deleted_at": "", "deleted_by": ""}},
    )

    for document_id, chunks in CHUNKS.items():
        document = next(
            item for item in documents if item["_id"] == document_id
        )

        texts = [chunk["content"] for chunk in chunks]
        embeddings = await asyncio.to_thread(encode_documents, texts)

        if len(embeddings) != len(chunks):
            raise RuntimeError(
                f"Embedding count mismatch for {document_id}: "
                f"chunks {len(chunks)}, embeddings {len(embeddings)}."
            )

        embedded_chunks = [
            {**chunk, "embedding": embedding}
            for chunk, embedding in zip(chunks, embeddings)
        ]

        await replace_document_chunks(
            document_id=document_id,
            chunks=embedded_chunks,
            organization_id=document["organization_id"],
            uploader_id=document["uploaded_by"],
        )

    await db["organization_join_requests"].insert_one(
        {
            "_id": "qa-join-request",
            "user_id": "qa-user-applicant",
            "organization_id": "qa-org-acme",
            "message": "QA applicant requesting access to Acme QA.",
            "status": JoinRequestStatus.PENDING.value,
            "reviewed_by": None,
            "reviewed_at": None,
            "created_at": now,
            "updated_at": now,
        }
    )


def print_summary() -> None:
    print(f"QA password for all seeded users: {QA_PASSWORD}")
    print("Organizations:")
    print("  Acme QA: qa-org-acme")
    print("  Beta QA: qa-org-beta")
    print("Users:")
    for _, email, _, organization_id in USERS:
        print(f"  {email} -> {organization_id}")
    print("Roles:")
    for user_id, organization_id, role, _ in MEMBERSHIPS:
        print(f"  {user_id} -> {organization_id} ({role.value})")
    print("Documents:")
    for document in DOCUMENTS:
        print(f"  {document['_id']} -> {document['name']}")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed or reset deterministic KMS QA data.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete existing QA records before seeding.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow resetting a database whose name does not contain 'qa'.",
    )
    parser.add_argument(
        "--reset-only",
        action="store_true",
        help="Delete QA records without seeding.",
    )
    args = parser.parse_args()

    await connect_to_mongodb()

    try:
        if args.reset or args.reset_only:
            await reset_database(args.force)

        if not args.reset_only:
            await seed_database()
            print_summary()
        else:
            print("QA records deleted.")
    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
