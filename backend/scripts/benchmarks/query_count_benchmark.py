"""Synthetic, in-memory query-count benchmark for KMS backend hot paths.

No .env file is read, and no MongoDB/Atlas/Redis/Groq/SMTP connection is made.
All results are synthetic fixture measurements, NOT production performance.

Run from backend/:
    ../.venv/Scripts/python.exe -B scripts/benchmarks/query_count_benchmark.py
"""

import asyncio
import os
import re
import sys
import time
from pathlib import Path

# Isolate from developer dotenv files before any app import.
os.environ["KMS_ENV_FILE"] = ""
os.environ.setdefault("MONGODB_URI", "mongodb://localhost:27017/kms-synthetic")
os.environ.setdefault("JWT_SECRET_KEY", "synthetic-benchmark-secret-not-a-real-key")
os.environ.setdefault("GROQ_API_KEY", "synthetic-benchmark-groq-placeholder")

BACKEND_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_DIR))

from app.core import permissions  # noqa: E402
from app.repositories import (  # noqa: E402
    document_chunk_repository as chunk_repo,
    document_repository as document_repo,
    organizations_join_request_repository as join_repo,
    organizations_member_repository as member_repo,
    resource_permission_repository as permission_repo,
)
from app.schemas.organizations import JoinRequestStatus, MembershipStatus  # noqa: E402


def _project(row, projection):
    if projection is None:
        return dict(row)
    return {k: v for k, v in row.items() if k in projection or k == "_id"}


def _matches(doc, query):
    for key, cond in query.items():
        if key == "$or":
            if not any(_matches(doc, branch) for branch in cond):
                return False
            continue
        value = doc.get(key)
        if isinstance(cond, dict):
            if "$in" in cond and value not in cond["$in"]:
                return False
            if "$regex" in cond:
                flags = re.IGNORECASE if cond.get("$options", "").lower() == "i" else 0
                if value is None or not re.search(cond["$regex"], str(value), flags):
                    return False
            if "$exists" in cond and (key in doc) != cond["$exists"]:
                return False
        elif value != cond:
            return False
    return True


class RecordingCursor:
    def __init__(self, db, op, docs, *, projection=None, limit=None, skip=0):
        self.db = db
        self.op = op
        self.collection = op["collection"]
        self.docs = docs
        self.projection = projection
        self.limit_value = limit
        self.skip_value = skip
        self.sort_value = None
        self.length_arg = None

    def sort(self, field, direction=1):
        self.sort_value = (field, direction)
        self.docs = sorted(
            self.docs,
            key=lambda d: d.get(field) if d.get(field) is not None else "",
            reverse=direction == -1,
        )
        return self

    def skip(self, offset):
        self.skip_value = offset
        return self

    def limit(self, n):
        self.limit_value = n
        return self

    async def to_list(self, length=None):
        self.length_arg = length
        caps = [x for x in (self.limit_value, length) if x is not None]
        cap = min(caps) if caps else None
        rows = self.docs[self.skip_value:]
        if cap is not None:
            rows = rows[:cap]
        rows = [_project(row, self.projection) for row in rows]
        self.db.materialized += len(rows)
        self.op["limit"] = self.limit_value
        self.op["to_list_length"] = length
        self.op["rows"] = len(rows)
        return rows


class RecordingCollection:
    def __init__(self, db, name, docs):
        self.db = db
        self.name = name
        self.docs = docs

    def find(self, query=None, projection=None):
        query = query or {}
        matched = [d for d in self.docs if _matches(d, query)]
        op = {
            "collection": self.name,
            "op": "find",
            "query": query,
            "projection": projection,
        }
        self.db.ops.append(op)
        return RecordingCursor(self.db, op, matched, projection=projection)

    async def find_one(self, query=None, projection=None):
        query = query or {}
        op = {
            "collection": self.name,
            "op": "find_one",
            "query": query,
            "projection": projection,
            "rows": 0,
        }
        self.db.ops.append(op)
        for doc in self.docs:
            if _matches(doc, query):
                self.db.materialized += 1
                op["rows"] = 1
                return _project(doc, projection)
        return None

    async def count_documents(self, query=None):
        query = query or {}
        count = sum(1 for d in self.docs if _matches(d, query))
        self.db.ops.append({
            "collection": self.name,
            "op": "count_documents",
            "query": query,
            "rows": count,
        })
        return count


class FakeDatabase:
    def __init__(self, data):
        self.ops = []
        self.materialized = 0
        self.collections = {
            name: RecordingCollection(self, name, docs)
            for name, docs in data.items()
        }

    def __getitem__(self, name):
        return self.collections[name]


def build_fixture(members=5000, requests=5000, chunks=2000):
    users = [
        {
            "_id": f"user-{i}",
            "status": "active",
            "email": f"member{i}@example.test",
            "full_name": f"Member {i}",
            "password_hash": "synthetic-hash-padding-" + "x" * 200,
        }
        for i in range(members)
    ]
    memberships = [
        {
            "_id": f"membership-{i}",
            "organization_id": "org-1",
            "user_id": f"user-{i}",
            "status": "active",
            "created_at": i,
            "role": "member",
        }
        for i in range(members)
    ]
    join_requests = [
        {
            "_id": f"request-{i}",
            "organization_id": "org-1",
            "user_id": f"user-{i}",
            "status": "pending",
            "created_at": i,
        }
        for i in range(requests)
    ]
    document_chunks = [
        {
            "id": f"doc-1:{i}",
            "document_id": "doc-1",
            "organization_id": "org-1",
            "chunk_index": i,
            "content": "synthetic chunk content " * 20,
            "embedding": [0.01] * 384,
        }
        for i in range(chunks)
    ]
    documents = [
        {
            "_id": f"doc-{i}",
            "organization_id": "org-1",
            "name": f"policy-{i}.txt",
            "is_deleted": False,
            "owner_id": "user-0",
        }
        for i in range(3)
    ]
    permissions_docs = [
        {
            "resource_type": "document",
            "resource_id": f"doc-{i}",
            "organization_id": "org-1",
            "user_id": "user-1",
            "permission": "viewer",
            "status": "active",
            "revoked_at": None,
        }
        for i in range(3)
    ]
    return {
        member_repo.COLLECTION_NAME: memberships,
        member_repo.USERS_COLLECTION: users,
        join_repo.COLLECTION_NAME: join_requests,
        chunk_repo.COLLECTION_NAME: document_chunks,
        document_repo.COLLECTION_NAME: documents,
        permission_repo.COLLECTION_NAME: permissions_docs,
    }


async def _emulated_baseline_membership_list(db, with_search=False, limit=50):
    """Reproduce the pre-4845f8c pattern: unbounded to_list + full user docs."""
    query = {"organization_id": "org-1", "status": "active"}
    if with_search:
        users = await db[member_repo.USERS_COLLECTION].find(
            {
                "status": "active",
                "$or": [
                    {"email": {"$regex": "member42", "$options": "i"}},
                    {"full_name": {"$regex": "member42", "$options": "i"}},
                ],
            }
        ).sort("created_at", 1).to_list(length=None)
        query["user_id"] = {"$in": [u["_id"] for u in users]}
    memberships = await db[member_repo.COLLECTION_NAME].find(query).sort(
        "created_at", 1
    ).to_list(length=None)
    page = memberships[:limit]
    user_ids = [m["user_id"] for m in page]
    await db[member_repo.USERS_COLLECTION].find(
        {"_id": {"$in": user_ids}, "status": "active"}
    ).to_list(length=None)
    return page


async def _emulated_baseline_join_request_list(db, limit=50):
    """Reproduce the pre-4845f8c join-request query pattern."""
    rows = await db[join_repo.COLLECTION_NAME].find(
        {"organization_id": "org-1", "status": "pending"}
    ).sort("created_at", 1).to_list(length=None)
    return rows[:limit]


async def measure(label, before_fn, after_fn):
    db_before = FakeDatabase(build_fixture())
    t0 = time.perf_counter()
    before_result = await before_fn(db_before)
    before_ms = (time.perf_counter() - t0) * 1000

    db_after = FakeDatabase(build_fixture())
    t0 = time.perf_counter()
    after_result = await after_fn(db_after)
    after_ms = (time.perf_counter() - t0) * 1000

    assert len(before_result) == len(after_result), label
    return {
        "operation": label,
        "before_queries": len(db_before.ops),
        "after_queries": len(db_after.ops),
        "before_rows": db_before.materialized,
        "after_rows": db_after.materialized,
        "before_ms": round(before_ms, 2),
        "after_ms": round(after_ms, 2),
        "after_ops": db_after.ops,
    }


async def main():
    async def before_members(db):
        return await _emulated_baseline_membership_list(db)

    async def after_members(db):
        member_repo.get_database = lambda: db
        return await member_repo.get_memberships_by_organization(
            "org-1",
            status=MembershipStatus.ACTIVE,
            limit=50,
            offset=0,
        )

    async def before_search(db):
        return await _emulated_baseline_membership_list(db, with_search=True)

    async def after_search(db):
        member_repo.get_database = lambda: db
        return await member_repo.get_memberships_by_organization(
            "org-1",
            status=MembershipStatus.ACTIVE,
            search="member42",
            limit=50,
            offset=0,
        )

    async def before_requests(db):
        return await _emulated_baseline_join_request_list(db)

    async def after_requests(db):
        join_repo.get_database = lambda: db
        return await join_repo.list_join_requests_by_organization(
            "org-1",
            status=JoinRequestStatus.PENDING,
            limit=50,
            offset=0,
        )

    async def before_chunks(db):
        chunk_repo.get_database = lambda: db
        chunks = await chunk_repo.get_document_chunks(
            "doc-1", organization_id="org-1"
        )
        return list(range(len(chunks)))

    async def after_chunks(db):
        chunk_repo.get_database = lambda: db
        count = await chunk_repo.count_document_chunks(
            "doc-1", organization_id="org-1"
        )
        return [0] * count

    results = [
        await measure("membership_listing_page_50", before_members, after_members),
        await measure("membership_search_page_50", before_search, after_search),
        await measure("join_request_listing_page_50", before_requests, after_requests),
        await measure("processing_status_chunk_count", before_chunks, after_chunks),
    ]

    print("SYNTHETIC IN-MEMORY BENCHMARK (NOT PRODUCTION PERFORMANCE)")
    print("| Operation | Before queries | After queries | Before rows | After rows | Before ms (synthetic) | After ms (synthetic) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in results:
        print(
            f"| {r['operation']} | {r['before_queries']} | {r['after_queries']} | "
            f"{r['before_rows']} | {r['after_rows']} | {r['before_ms']} | {r['after_ms']} |"
        )
    print("\nAfter-operation query details:")
    for r in results:
        print(f"- {r['operation']}: {r['after_ops']}")


if __name__ == "__main__":
    asyncio.run(main())
