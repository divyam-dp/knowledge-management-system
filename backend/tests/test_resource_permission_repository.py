from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import resource_permission_repository as repository


@pytest.mark.asyncio
async def test_batch_lookup_queries_user_permissions_for_resources(
    monkeypatch,
):
    cursor = MagicMock()
    cursor.to_list = AsyncMock(
        return_value=[
            {
                "_id": "perm-1",
                "resource_id": "doc-1",
                "organization_id": "org-1",
                "resource_type": "document",
                "user_id": "user-1",
                "permission": "viewer",
                "granted_by": "owner-1",
                "created_at": "now",
                "updated_at": "now",
            }
        ]
    )
    collection = MagicMock()
    collection.find = MagicMock(return_value=cursor)

    db = MagicMock()
    db.__getitem__.return_value = collection
    monkeypatch.setattr(repository, "get_database", lambda: db)

    result = await repository.get_user_resource_permissions_for_resources(
        resource_ids=["doc-1", "doc-2"],
        user_id="user-1",
        organization_id="org-1",
    )

    query = collection.find.call_args.args[0]
    assert query == {
        "resource_type": "document",
        "resource_id": {"$in": ["doc-1", "doc-2"]},
        "organization_id": "org-1",
        "user_id": "user-1",
        "status": {"$ne": "revoked"},
        "revoked_at": None,
    }
    cursor.to_list.assert_awaited_once_with(length=None)
    assert result[0]["id"] == "perm-1"
    assert result[0]["resource_id"] == "doc-1"
    assert "_id" not in result[0]


@pytest.mark.asyncio
async def test_batch_lookup_returns_empty_for_no_resources():
    result = await repository.get_user_resource_permissions_for_resources(
        resource_ids=[],
        user_id="user-1",
        organization_id="org-1",
    )

    assert result == []
