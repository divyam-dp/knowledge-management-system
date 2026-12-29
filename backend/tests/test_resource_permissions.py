
from unittest.mock import AsyncMock, MagicMock, call
from datetime import datetime, timezone

import pytest
from pymongo import ASCENDING, ReturnDocument

from app.repositories import resource_permission_repository as repository


# ============================================================
# HELPERS
# ============================================================

def make_permission(
    resource_id="doc-1",
    user_id="user-1",
    organization_id="org-1",
    permission="viewer",
    resource_type="document",
):
    return {
        "_id": "permission-1",
        "resource_id": resource_id,
        "user_id": user_id,
        "organization_id": organization_id,
        "permission": permission,
        "resource_type": resource_type,
        "granted_by": "admin-1",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }


def make_cursor(data):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=data)
    return cursor


def setup_collection(monkeypatch):
    collection = MagicMock()

    collection.find_one = AsyncMock(return_value=None)
    collection.find_one_and_update = AsyncMock(return_value=None)
    collection.update_one = AsyncMock()
    collection.delete_one = AsyncMock()
    collection.delete_many = AsyncMock()
    collection.create_index = AsyncMock()

    collection.find.return_value = make_cursor([])

    database = {
        repository.COLLECTION_NAME: collection
    }

    monkeypatch.setattr(
        repository,
        "get_database",
        lambda: database,
    )

    return collection


# ============================================================
# SERIALIZATION
# ============================================================

def test_serialize_permission_returns_none_for_missing_record():
    assert repository._serialize_permission(None) is None


def test_serialize_permission_converts_id():
    permission = make_permission()

    result = repository._serialize_permission(permission)

    assert result["id"] == "permission-1"
    assert "_id" not in result
    assert result["resource_id"] == "doc-1"


def test_serialize_permission_does_not_modify_original():
    permission = make_permission()

    repository._serialize_permission(permission)

    assert "_id" in permission
    assert "id" not in permission


# ============================================================
# GET RESOURCE PERMISSION
# ============================================================

@pytest.mark.asyncio
async def test_get_resource_permission_returns_permission(monkeypatch):
    collection = setup_collection(monkeypatch)

    permission = make_permission()

    collection.find_one.return_value = permission

    result = await repository.get_resource_permission(
        resource_id="doc-1",
        user_id="user-1",
        organization_id="org-1",
    )

    assert result["id"] == "permission-1"
    assert result["permission"] == "viewer"

    collection.find_one.assert_awaited_once_with({
        "resource_type": "document",
        "resource_id": "doc-1",
        "organization_id": "org-1",
        "user_id": "user-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    })


@pytest.mark.asyncio
async def test_get_resource_permission_returns_none_when_missing(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    collection.find_one.return_value = None

    result = await repository.get_resource_permission(
        resource_id="doc-1",
        user_id="user-1",
        organization_id="org-1",
    )

    assert result is None


# ============================================================
# GET ALL PERMISSIONS FOR RESOURCE
# ============================================================

@pytest.mark.asyncio
async def test_get_resource_permissions_returns_records(monkeypatch):
    collection = setup_collection(monkeypatch)

    permissions_data = [
        make_permission(user_id="user-1"),
        make_permission(user_id="user-2"),
    ]

    collection.find.return_value = make_cursor(permissions_data)

    result = await repository.get_resource_permissions(
        resource_id="doc-1",
        organization_id="org-1",
    )

    assert len(result) == 2
    assert result[0]["id"] == "permission-1"

    collection.find.assert_called_once_with({
        "resource_type": "document",
        "resource_id": "doc-1",
        "organization_id": "org-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    })


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "resource_id,organization_id",
    [
        ("", "org-1"),
        ("doc-1", ""),
        (None, "org-1"),
        ("doc-1", None),
    ],
)
async def test_get_resource_permissions_rejects_empty_identifiers(
    monkeypatch,
    resource_id,
    organization_id,
):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError):
        await repository.get_resource_permissions(
            resource_id=resource_id,
            organization_id=organization_id,
        )

    collection.find.assert_not_called()


# ============================================================
# GET USER RESOURCE PERMISSIONS
# ============================================================

@pytest.mark.asyncio
async def test_get_user_resource_permissions_returns_records(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    permissions_data = [
        make_permission(resource_id="doc-1"),
        make_permission(resource_id="doc-2"),
    ]

    collection.find.return_value = make_cursor(permissions_data)

    result = await repository.get_user_resource_permissions(
        user_id="user-1",
        organization_id="org-1",
    )

    assert len(result) == 2

    collection.find.assert_called_once_with({
        "user_id": "user-1",
        "organization_id": "org-1",
        "resource_type": "document",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    })


# ============================================================
# BATCH RESOURCE PERMISSION LOOKUP
# ============================================================

@pytest.mark.asyncio
async def test_batch_permission_lookup_returns_records(monkeypatch):
    collection = setup_collection(monkeypatch)

    permissions_data = [
        make_permission(resource_id="doc-1"),
        make_permission(
            resource_id="doc-2",
            permission="member",
        ),
    ]

    collection.find.return_value = make_cursor(permissions_data)

    result = await repository.get_user_resource_permissions_for_resources(
        resource_ids=["doc-1", "doc-2"],
        user_id="user-1",
        organization_id="org-1",
    )

    assert len(result) == 2
    assert result[0]["resource_id"] == "doc-1"
    assert result[1]["resource_id"] == "doc-2"

    collection.find.assert_called_once_with({
        "resource_type": "document",
        "resource_id": {"$in": ["doc-1", "doc-2"]},
        "organization_id": "org-1",
        "user_id": "user-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    })


@pytest.mark.asyncio
async def test_batch_permission_lookup_deduplicates_ids(monkeypatch):
    collection = setup_collection(monkeypatch)

    collection.find.return_value = make_cursor([])

    await repository.get_user_resource_permissions_for_resources(
        resource_ids=["doc-1", "doc-1", "doc-2"],
        user_id="user-1",
        organization_id="org-1",
    )

    collection.find.assert_called_once_with({
        "resource_type": "document",
        "resource_id": {"$in": ["doc-1", "doc-2"]},
        "organization_id": "org-1",
        "user_id": "user-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    })


@pytest.mark.asyncio
async def test_batch_permission_lookup_empty_ids_returns_empty(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    result = await repository.get_user_resource_permissions_for_resources(
        resource_ids=[],
        user_id="user-1",
        organization_id="org-1",
    )

    assert result == []
    collection.find.assert_not_called()


@pytest.mark.asyncio
async def test_batch_permission_lookup_rejects_invalid_ids(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError):
        await repository.get_user_resource_permissions_for_resources(
            resource_ids=["doc-1", "", "doc-2"],
            user_id="user-1",
            organization_id="org-1",
        )

    collection.find.assert_not_called()


@pytest.mark.asyncio
async def test_batch_permission_lookup_rejects_non_list_ids(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError):
        await repository.get_user_resource_permissions_for_resources(
            resource_ids="doc-1",
            user_id="user-1",
            organization_id="org-1",
        )

    collection.find.assert_not_called()


@pytest.mark.asyncio
async def test_batch_permission_lookup_rejects_missing_user(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError):
        await repository.get_user_resource_permissions_for_resources(
            resource_ids=["doc-1"],
            user_id="",
            organization_id="org-1",
        )

    collection.find.assert_not_called()


# ============================================================
# UPSERT RESOURCE PERMISSION
# ============================================================

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "permission",
    ["admin", "member", "viewer"],
)
async def test_upsert_resource_permission_accepts_valid_permission(
    monkeypatch,
    permission,
):
    collection = setup_collection(monkeypatch)

    expected = make_permission(permission=permission)

    collection.find_one_and_update.return_value = expected

    result = await repository.upsert_resource_permission(
        resource_id="doc-1",
        organization_id="org-1",
        user_id="user-1",
        permission=permission,
        granted_by="admin-1",
    )

    assert result["permission"] == permission

    collection.find_one_and_update.assert_awaited_once()

    args, kwargs = collection.find_one_and_update.call_args

    assert args[0] == {
        "resource_type": "document",
        "resource_id": "doc-1",
        "organization_id": "org-1",
        "user_id": "user-1",
    }

    assert kwargs["upsert"] is True
    assert kwargs["return_document"] == ReturnDocument.AFTER

    update = args[1]

    assert update["$set"]["permission"] == permission
    assert update["$set"]["granted_by"] == "admin-1"
    assert "created_at" in update["$setOnInsert"]
    assert "updated_at" in update["$set"]


@pytest.mark.asyncio
async def test_upsert_rejects_invalid_permission(monkeypatch):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError, match="Invalid document permission"):
        await repository.upsert_resource_permission(
            resource_id="doc-1",
            organization_id="org-1",
            user_id="user-1",
            permission="invalid",
            granted_by="admin-1",
        )

    collection.find_one_and_update.assert_not_awaited()


@pytest.mark.asyncio
async def test_upsert_rejects_empty_identifiers(monkeypatch):
    collection = setup_collection(monkeypatch)

    with pytest.raises(ValueError, match="identifiers"):
        await repository.upsert_resource_permission(
            resource_id="",
            organization_id="org-1",
            user_id="user-1",
            permission="viewer",
            granted_by="admin-1",
        )

    collection.find_one_and_update.assert_not_awaited()


# ============================================================
# REVOKE RESOURCE PERMISSION
# ============================================================

@pytest.mark.asyncio
async def test_revoke_resource_permission_returns_true(monkeypatch):
    collection = setup_collection(monkeypatch)

    collection.update_one.return_value = MagicMock(
        modified_count=1
    )

    result = await repository.revoke_resource_permission(
        resource_id="doc-1",
        user_id="user-1",
        organization_id="org-1",
    )

    assert result is True

    collection.update_one.assert_awaited_once()
    args, kwargs = collection.update_one.call_args
    assert args[0] == {
        "resource_type": "document",
        "resource_id": "doc-1",
        "organization_id": "org-1",
        "user_id": "user-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    }
    assert kwargs == {}


@pytest.mark.asyncio
async def test_revoke_resource_permission_returns_false_when_missing(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    collection.delete_one.return_value = MagicMock(
        deleted_count=0
    )

    result = await repository.revoke_resource_permission(
        resource_id="doc-1",
        user_id="user-1",
        organization_id="org-1",
    )

    assert result is False


# ============================================================
# DELETE ALL PERMISSIONS FOR RESOURCE
# ============================================================

@pytest.mark.asyncio
async def test_delete_resource_permissions_returns_deleted_count(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    collection.delete_many.return_value = MagicMock(
        deleted_count=3
    )

    result = await repository.delete_resource_permissions_for_resource(
        resource_id="doc-1",
        organization_id="org-1",
    )

    assert result == 3

    collection.delete_many.assert_awaited_once_with(
        {
            "resource_type": "document",
            "resource_id": "doc-1",
            "organization_id": "org-1",
        },
        session=None,
    )


@pytest.mark.asyncio
async def test_delete_resource_permissions_returns_zero_when_missing(
    monkeypatch,
):
    collection = setup_collection(monkeypatch)

    collection.delete_many.return_value = MagicMock(
        deleted_count=0
    )

    result = await repository.delete_resource_permissions_for_resource(
        resource_id="doc-1",
        organization_id="org-1",
    )

    assert result == 0


# ============================================================
# INDEX INITIALIZATION
# ============================================================

@pytest.mark.asyncio
async def test_initialize_resource_permission_indexes(monkeypatch):
    collection = setup_collection(monkeypatch)

    await repository.initialize_resource_permission_indexes()

    assert collection.create_index.await_count == 5

    calls = collection.create_index.await_args_list

    expected_indexes = [
        (
            [
                ("resource_type", ASCENDING),
                ("resource_id", ASCENDING),
                ("user_id", ASCENDING),
            ],
            {
                "unique": True,
                "name": "unique_resource_user_permission",
            },
        ),
        (
            [
                ("organization_id", ASCENDING),
                ("user_id", ASCENDING),
            ],
            {
                "name": "organization_user_permissions",
            },
        ),
        (
            [
                ("resource_type", ASCENDING),
                ("resource_id", ASCENDING),
            ],
            {
                "name": "resource_permissions_lookup",
            },
        ),
        (
            [
                ("resource_type", ASCENDING),
                ("resource_id", ASCENDING),
                ("organization_id", ASCENDING),
                ("user_id", ASCENDING),
            ],
            {
                "name": "document_acl_visibility_lookup",
            },
        ),
        (
            [
                ("recipient_organization_id", ASCENDING),
                ("user_id", ASCENDING),
                ("status", ASCENDING),
            ],
            {
                "name": "recipient_organization_user_permissions",
            },
        ),
    ]

    for actual, (expected_keys, expected_kwargs) in zip(
        calls,
        expected_indexes,
    ):
        assert actual.args[0] == expected_keys
        assert actual.kwargs == expected_kwargs
