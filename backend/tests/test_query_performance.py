from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories import (
    document_repository as documents,
    organizations_join_request_repository as join_requests,
)
from app.repositories import organizations_member_repository as memberships
from app.schemas.organizations import JoinRequestStatus, MembershipStatus


def _cursor(items):
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=items)
    return cursor


def _paged_cursor(items, to_list_lengths=None):
    class Cursor:
        def __init__(self):
            self.offset = 0
            self.limit_value = None

        def sort(self, *_args):
            return self

        def skip(self, offset):
            self.offset = offset
            return self

        def limit(self, limit):
            self.limit_value = limit
            return self

        async def to_list(self, length):
            if to_list_lengths is not None:
                to_list_lengths.append(length)
            end = self.offset + min(self.limit_value, length)
            return items[self.offset:end]

    return Cursor()


@pytest.mark.asyncio
async def test_document_batch_lookup_uses_id_index_and_deduplicates(monkeypatch):
    cursor = _cursor([{"_id": "doc-1", "name": "one.txt"}])
    collection = MagicMock()
    collection.find.return_value = cursor
    monkeypatch.setattr(
        documents,
        "get_database",
        lambda: {documents.COLLECTION_NAME: collection},
    )

    result = await documents.get_documents_by_ids(
        ["doc-1", "doc-1", "doc-2"]
    )

    collection.find.assert_called_once_with(
        {"_id": {"$in": ["doc-1", "doc-2"]}}
    )
    cursor.to_list.assert_awaited_once_with(length=2)
    assert result == [{"name": "one.txt", "id": "doc-1"}]


@pytest.mark.asyncio
async def test_organization_members_query_is_indexed_and_paginated(monkeypatch):
    membership_cursor = _cursor(
        [
            {
                "_id": "membership-1",
                "user_id": "user-1",
                "organization_id": "org-1",
                "status": "active",
                "created_at": "2027-01-01",
            }
        ]
    )
    users_cursor = _cursor(
        [{"_id": "user-1", "status": "active", "email": "user@example.test"}]
    )
    member_collection = MagicMock()
    member_collection.find.return_value = membership_cursor
    user_collection = MagicMock()
    user_collection.find.return_value = users_cursor
    monkeypatch.setattr(
        memberships,
        "get_database",
        lambda: {
            memberships.COLLECTION_NAME: member_collection,
            memberships.USERS_COLLECTION: user_collection,
        },
    )

    result = await memberships.get_memberships_by_organization(
        "org-1",
        status=MembershipStatus.ACTIVE,
    )

    member_collection.find.assert_called_once_with(
        {"organization_id": "org-1", "status": "active"}
    )
    membership_cursor.sort.assert_called_once_with("created_at", 1)
    membership_cursor.skip.assert_called_once_with(0)
    membership_cursor.limit.assert_called_once_with(51)
    membership_cursor.to_list.assert_awaited_once_with(length=51)
    user_collection.find.assert_called_once_with(
        {"_id": {"$in": ["user-1"]}, "status": "active"},
        {"_id": 1, "email": 1, "full_name": 1},
    )
    users_cursor.limit.assert_called_once_with(1)
    users_cursor.to_list.assert_awaited_once_with(length=1)
    assert len(result) == 1


@pytest.mark.asyncio
async def test_membership_enrichment_projects_only_profile_fields(monkeypatch):
    membership_cursor = _cursor(
        [
            {
                "_id": "membership-1",
                "user_id": "user-1",
                "organization_id": "org-1",
                "status": "active",
                "created_at": "2027-01-01",
                "role": "member",
                "employee_id": "E-1",
            }
        ]
    )
    users_cursor = _cursor(
        [
            {
                "_id": "user-1",
                "email": "user@example.test",
                "full_name": "Test User",
            }
        ]
    )
    member_collection = MagicMock()
    member_collection.find.return_value = membership_cursor
    user_collection = MagicMock()
    user_collection.find.return_value = users_cursor
    monkeypatch.setattr(
        memberships,
        "get_database",
        lambda: {
            memberships.COLLECTION_NAME: member_collection,
            memberships.USERS_COLLECTION: user_collection,
        },
    )

    result = await memberships.get_memberships_by_organization(
        "org-1",
        status=MembershipStatus.ACTIVE,
    )

    user_collection.find.assert_called_once_with(
        {"_id": {"$in": ["user-1"]}, "status": "active"},
        {"_id": 1, "email": 1, "full_name": 1},
    )
    assert result == [
        {
            "id": "membership-1",
            "user_id": "user-1",
            "organization_id": "org-1",
            "status": "active",
            "created_at": "2027-01-01",
            "role": "member",
            "employee_id": "E-1",
            "email": "user@example.test",
            "full_name": "Test User",
        }
    ]


@pytest.mark.asyncio
async def test_organization_join_request_query_is_indexed_and_paginated(
    monkeypatch,
):
    cursor = _cursor([])
    collection = MagicMock()
    collection.find.return_value = cursor
    monkeypatch.setattr(
        join_requests,
        "get_database",
        lambda: {join_requests.COLLECTION_NAME: collection},
    )

    result = await join_requests.list_join_requests_by_organization(
        "org-1",
        status=JoinRequestStatus.PENDING,
    )

    collection.find.assert_called_once_with(
        {"organization_id": "org-1", "status": "pending"}
    )
    cursor.sort.assert_called_once_with("created_at", 1)
    cursor.skip.assert_called_once_with(0)
    cursor.limit.assert_called_once_with(51)
    cursor.to_list.assert_awaited_once_with(length=51)
    assert result == []


@pytest.mark.asyncio
async def test_membership_pages_cover_all_rows_without_gaps_or_duplicates(
    monkeypatch,
):
    rows = [
        {
            "_id": f"membership-{index}",
            "user_id": f"user-{index}",
            "organization_id": "org-1",
            "status": "active",
            "created_at": index,
        }
        for index in range(5)
    ]
    users = [
        {
            "_id": f"user-{index}",
            "status": "active",
            "email": f"user-{index}@example.test",
        }
        for index in range(5)
    ]
    member_collection = MagicMock()
    member_collection.find.side_effect = lambda _query: _paged_cursor(rows)
    user_collection = MagicMock()

    def find_users(query, projection=None, *_args):
        assert projection == {"_id": 1, "email": 1, "full_name": 1}
        requested = set(query["_id"]["$in"])
        return _paged_cursor([user for user in users if user["_id"] in requested])

    user_collection.find.side_effect = find_users
    monkeypatch.setattr(
        memberships,
        "get_database",
        lambda: {
            memberships.COLLECTION_NAME: member_collection,
            memberships.USERS_COLLECTION: user_collection,
        },
    )

    first_page = await memberships.get_memberships_by_organization(
        "org-1",
        limit=2,
        offset=0,
    )
    second_page = await memberships.get_memberships_by_organization(
        "org-1",
        limit=2,
        offset=2,
    )
    final_page = await memberships.get_memberships_by_organization(
        "org-1",
        limit=2,
        offset=4,
    )

    page_ids = [
        item["id"]
        for page in (first_page, second_page, final_page)
        for item in page
    ]
    assert page_ids == [f"membership-{index}" for index in range(5)]
    assert [len(first_page), len(second_page), len(final_page)] == [2, 2, 1]
    assert first_page.has_more is True
    assert first_page.next_offset == 2
    assert final_page.has_more is False


@pytest.mark.asyncio
async def test_join_request_pages_cover_all_rows_without_gaps_or_duplicates(
    monkeypatch,
):
    rows = [
        {
            "_id": f"request-{index}",
            "organization_id": "org-1",
            "user_id": f"user-{index}",
            "status": "pending",
            "created_at": index,
        }
        for index in range(5)
    ]
    collection = MagicMock()
    collection.find.side_effect = lambda _query: _paged_cursor(rows)
    monkeypatch.setattr(
        join_requests,
        "get_database",
        lambda: {join_requests.COLLECTION_NAME: collection},
    )

    first_page = await join_requests.list_join_requests_by_organization(
        "org-1",
        status=JoinRequestStatus.PENDING,
        limit=2,
        offset=0,
    )
    second_page = await join_requests.list_join_requests_by_organization(
        "org-1",
        status=JoinRequestStatus.PENDING,
        limit=2,
        offset=2,
    )
    final_page = await join_requests.list_join_requests_by_organization(
        "org-1",
        status=JoinRequestStatus.PENDING,
        limit=2,
        offset=4,
    )

    page_ids = [
        item["id"]
        for page in (first_page, second_page, final_page)
        for item in page
    ]
    assert page_ids == [f"request-{index}" for index in range(5)]
    assert [len(first_page), len(second_page), len(final_page)] == [2, 2, 1]
    assert first_page.has_more is True
    assert first_page.next_offset == 2
    assert final_page.has_more is False


@pytest.mark.asyncio
async def test_membership_search_pages_are_bounded_and_complete(monkeypatch):
    rows = [
        {
            "_id": f"membership-{index}",
            "user_id": f"user-{index}",
            "organization_id": "org-1",
            "status": "active",
            "created_at": index,
        }
        for index in range(5)
    ]
    users = [
        {
            "_id": f"user-{index}",
            "status": "active",
            "email": f"user-{index}@example.test",
        }
        for index in range(5)
    ]
    to_list_lengths = []
    membership_collection = MagicMock()
    membership_collection.find.side_effect = lambda _query: _paged_cursor(
        rows,
        to_list_lengths,
    )
    user_collection = MagicMock()

    class TrackedCursor:
        def __init__(self, items):
            self.items = items
            self.limit_value = None

        def limit(self, limit):
            self.limit_value = limit
            return self

        async def to_list(self, length):
            to_list_lengths.append(length)
            return self.items[:length]

    def find_users(query, projection=None, *_args):
        if "$or" in query:
            assert projection == {"_id": 1}
            return TrackedCursor(users)
        assert projection == {"_id": 1, "email": 1, "full_name": 1}
        user_ids = set(query["_id"]["$in"])
        return TrackedCursor([user for user in users if user["_id"] in user_ids])

    user_collection.find.side_effect = find_users
    monkeypatch.setattr(
        memberships,
        "get_database",
        lambda: {
            memberships.COLLECTION_NAME: membership_collection,
            memberships.USERS_COLLECTION: user_collection,
        },
    )

    pages = [
        await memberships.get_memberships_by_organization(
            "org-1",
            search="user",
            limit=2,
            offset=offset,
        )
        for offset in (0, 2, 4)
    ]

    assert [
        item["id"]
        for page in pages
        for item in page
    ] == [f"membership-{index}" for index in range(5)]
    assert [len(page) for page in pages] == [2, 2, 1]
    assert all(length is not None for length in to_list_lengths)
    assert to_list_lengths.count(memberships.MAX_MEMBERSHIP_SEARCH_USERS + 1) == 3


@pytest.mark.asyncio
async def test_membership_search_rejects_more_than_documented_user_cap(
    monkeypatch,
):
    class SearchCursor:
        def __init__(self):
            self.requested_limit = None

        def limit(self, limit):
            self.requested_limit = limit
            return self

        async def to_list(self, length):
            assert length is not None
            return [
                {"_id": f"user-{index}"}
                for index in range(length)
            ]

    search_cursor = SearchCursor()
    users = MagicMock()
    users.find.return_value = search_cursor
    memberships_collection = MagicMock()
    monkeypatch.setattr(
        memberships,
        "get_database",
        lambda: {
            memberships.COLLECTION_NAME: memberships_collection,
            memberships.USERS_COLLECTION: users,
        },
    )

    with pytest.raises(ValueError, match="more than 1000 active users"):
        await memberships.get_memberships_by_organization(
            "org-1",
            search="user",
        )

    assert search_cursor.requested_limit == (
        memberships.MAX_MEMBERSHIP_SEARCH_USERS + 1
    )
    memberships_collection.find.assert_not_called()
