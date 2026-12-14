import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.mongodb import (
    close_mongodb_connection,
    connect_to_mongodb,
    get_database,
)


def resolve_document_organization(
    owner_id: str | None,
    user_organization_map: dict[str, str],
    default_organization_id: str | None,
    folder_organization_id: str | None = None,
) -> str | None:
    return (
        user_organization_map.get(owner_id)
        or folder_organization_id
        or default_organization_id
    )


def resolve_effective_owner(
    record: dict,
    user_organization_map: dict[str, str],
    default_owner_id: str | None,
) -> str | None:
    candidates = [
        record.get("owner_id"),
        record.get("uploaded_by"),
        record.get("created_by"),
    ]

    for candidate in candidates:
        if candidate in user_organization_map:
            return candidate

    if default_owner_id:
        return default_owner_id

    return next(
        (candidate for candidate in candidates if candidate),
        None,
    )


def resolve_folder_organizations(
    folders: list[dict],
    user_organization_map: dict[str, str],
    default_organization_id: str | None,
) -> tuple[dict[str, str], list[str]]:
    organizations = {
        folder["_id"]: folder["organization_id"]
        for folder in folders
        if folder.get("organization_id")
    }

    pending = [
        folder
        for folder in folders
        if not folder.get("organization_id")
    ]

    changed = True

    while changed:
        changed = False

        for folder in pending:
            folder_id = folder["_id"]

            if folder_id in organizations:
                continue

            owner_id = folder.get("created_by")
            parent_folder_id = folder.get("parent_folder_id")

            organization_id = user_organization_map.get(owner_id)

            if organization_id is None and parent_folder_id in organizations:
                organization_id = organizations[parent_folder_id]

            if organization_id is None:
                organization_id = default_organization_id

            if organization_id is not None:
                organizations[folder_id] = organization_id
                changed = True

    unresolved = [
        folder["_id"]
        for folder in pending
        if folder["_id"] not in organizations
    ]

    return organizations, unresolved


async def migrate_documents(
    db,
    user_organization_map: dict[str, str],
    default_organization_id: str | None,
    default_owner_id: str | None,
    dry_run: bool,
) -> dict:
    now = datetime.now(timezone.utc)

    documents = await db["documents"].find(
        {"organization_id": {"$in": [None, ""]}},
    ).to_list(length=None)

    folders = await db["folders"].find(
        {"organization_id": {"$exists": True, "$nin": [None, ""]}},
        {"_id": 1, "organization_id": 1},
    ).to_list(length=None)

    folder_organization_map = {
        folder["_id"]: folder["organization_id"]
        for folder in folders
    }

    migrated = 0
    skipped = []

    for document in documents:
        document_id = document["_id"]
        owner_id = resolve_effective_owner(
            document,
            user_organization_map,
            default_owner_id,
        )
        organization_id = resolve_document_organization(
            owner_id=owner_id,
            user_organization_map=user_organization_map,
            default_organization_id=default_organization_id,
            folder_organization_id=folder_organization_map.get(
                document.get("folder_id")
            ),
        )

        if organization_id is None:
            skipped.append(document_id)
            continue

        if dry_run:
            migrated += 1
            continue

        update_fields = {
            "organization_id": organization_id,
            "ownership_migrated_at": now,
        }

        if default_owner_id and owner_id == default_owner_id:
            update_fields["owner_id"] = default_owner_id
            update_fields["uploaded_by"] = default_owner_id
            update_fields["created_by"] = default_owner_id

        await db["documents"].update_one(
            {"_id": document_id},
            {"$set": update_fields},
        )

        await db["document_chunks"].update_many(
            {"document_id": document_id},
            {
                "$set": {
                    "organization_id": organization_id,
                    "uploader_id": owner_id,
                }
            },
        )

        await db["processing_jobs"].update_many(
            {"document_id": document_id},
            {"$set": {"organization_id": organization_id}},
        )

        migrated += 1

    return {
        "migrated": migrated,
        "skipped": skipped,
    }


async def migrate_folders(
    db,
    user_organization_map: dict[str, str],
    default_organization_id: str | None,
    default_owner_id: str | None,
    dry_run: bool,
) -> dict:
    now = datetime.now(timezone.utc)

    folders = await db["folders"].find(
        {"organization_id": {"$in": [None, ""]}},
    ).to_list(length=None)

    organizations, unresolved = resolve_folder_organizations(
        folders=folders,
        user_organization_map=user_organization_map,
        default_organization_id=default_organization_id,
    )

    migrated = 0

    if not dry_run:
        for folder in folders:
            folder_id = folder["_id"]
            organization_id = organizations.get(folder_id)

            if organization_id is None:
                continue

            owner_id = resolve_effective_owner(
                folder,
                user_organization_map,
                default_owner_id,
            )

            update_fields = {
                "organization_id": organization_id,
                "ownership_migrated_at": now,
            }

            if default_owner_id and owner_id == default_owner_id:
                update_fields["owner_id"] = default_owner_id
                update_fields["created_by"] = default_owner_id

            await db["folders"].update_one(
                {"_id": folder_id},
                {"$set": update_fields},
            )

            migrated += 1
    else:
        migrated = len(organizations)

    return {
        "migrated": migrated,
        "skipped": unresolved,
    }


async def backfill_chunk_ownership(db, dry_run: bool) -> int:
    documents = await db["documents"].find(
        {"organization_id": {"$exists": True, "$nin": [None, ""]}},
        {"_id": 1, "organization_id": 1, "owner_id": 1,
         "uploaded_by": 1, "created_by": 1},
    ).to_list(length=None)

    updated = 0

    for document in documents:
        uploader_id = (
            document.get("uploaded_by")
            or document.get("owner_id")
            or document.get("created_by")
        )

        if dry_run:
            missing = await db["document_chunks"].count_documents(
                {
                    "document_id": document["_id"],
                    "organization_id": {"$in": [None, ""]},
                }
            )
            updated += missing
            continue

        result = await db["document_chunks"].update_many(
            {
                "document_id": document["_id"],
                "organization_id": {"$in": [None, ""]},
            },
            {
                "$set": {
                    "organization_id": document["organization_id"],
                    "uploader_id": uploader_id,
                }
            },
        )

        updated += result.modified_count

    return updated


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill organization and ownership metadata for legacy "
            "documents, folders, chunks, and processing jobs."
        ),
    )
    parser.add_argument(
        "--organization-id",
        default=None,
        help="Fallback organization for records whose owner is unknown.",
    )
    parser.add_argument(
        "--owner-id",
        default=None,
        help="Fallback owner for records whose owner is not a user.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report changes without writing them.",
    )
    args = parser.parse_args()

    await connect_to_mongodb()

    try:
        db = get_database()

        users = await db["users"].find(
            {"parent_organization_id": {"$exists": True, "$nin": [None, ""]}},
            {"_id": 1, "parent_organization_id": 1},
        ).to_list(length=None)

        user_organization_map = {
            user["_id"]: user["parent_organization_id"]
            for user in users
        }

        folder_result = await migrate_folders(
            db=db,
            user_organization_map=user_organization_map,
            default_organization_id=args.organization_id,
            default_owner_id=args.owner_id,
            dry_run=args.dry_run,
        )

        document_result = await migrate_documents(
            db=db,
            user_organization_map=user_organization_map,
            default_organization_id=args.organization_id,
            default_owner_id=args.owner_id,
            dry_run=args.dry_run,
        )

        chunk_count = await backfill_chunk_ownership(db, args.dry_run)

        print(f"Database: {db.name}")
        print(f"Dry run: {args.dry_run}")
        print(f"Documents migrated: {document_result['migrated']}")
        print(f"Folders migrated: {folder_result['migrated']}")
        print(f"Chunk records backfilled: {chunk_count}")

        if document_result["skipped"]:
            print(
                "Documents skipped (no organization): "
                f"{document_result['skipped'][:20]}"
            )

        if folder_result["skipped"]:
            print(
                "Folders skipped (no organization): "
                f"{folder_result['skipped'][:20]}"
            )
    finally:
        await close_mongodb_connection()


if __name__ == "__main__":
    asyncio.run(main())
