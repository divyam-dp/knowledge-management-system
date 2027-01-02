# Backend performance review

## Baseline

On `feature/performance-optimization`, before performance changes:

- `pytest tests -q`: **217 passed**
- `pytest -q`: **317 passed**

## Queries changed

- Assistant reauthorization previously loaded each distinct parent document and
  performed an access-level lookup separately. It now batches the `_id` lookup
  and calls the existing batch ACL resolver once. ACL checks still run before
  any source content is sent to the model.
- Processing-status and worker persistence verification only needed the chunk
  count but materialized every chunk (including content and embeddings). Both
  now use `count_documents` with `document_id` and `organization_id`.
- Organization membership and join-request listings accept `limit` (default 50,
  maximum 200) and `offset` (default 0). Their JSON response remains a list
  containing only the requested page. `X-Has-More` indicates whether another
  page exists; `X-Next-Offset` is present only when it does. Repositories fetch
  at most `limit + 1` rows to determine this without an unbounded read.
- Membership search reads at most 1,001 matching active user IDs. If more than
  1,000 match, it returns an explicit error asking the caller to narrow the
  search instead of silently omitting users. User membership history is
  unchanged.

## Frontend pagination limitation

The sibling frontend checkout `kms-frontend/frontend/src` calls the
organization member and join-request endpoints without `limit` or `offset`. Its API helper reads
the JSON body and content type but does not read `X-Has-More` or
`X-Next-Offset`. The frontend does not page; admins see the first 50 rows.

Regression tests include:

- `test_assistant_reauthorizes_multiple_documents_in_one_batch`
- `test_count_document_chunks_uses_document_and_organization_filter`
- `test_processing_status_counts_chunks_without_loading_them`
- `test_document_batch_lookup_uses_id_index_and_deduplicates`
- `test_organization_members_query_is_indexed_and_paginated`
- `test_membership_pages_cover_all_rows_without_gaps_or_duplicates`
- `test_membership_search_pages_are_bounded_and_complete`
- `test_membership_search_rejects_more_than_documented_user_cap`
- `test_organization_join_request_query_is_indexed_and_paginated`
- `test_join_request_pages_cover_all_rows_without_gaps_or_duplicates`
- `test_admin_join_request_listing_rejects_invalid_pagination`
- `test_admin_join_request_listing_sets_pagination_headers`
- `test_membership_listing_sets_pagination_headers`
- `test_admin_join_request_listing_forwards_page_parameters`
- `test_membership_listing_forwards_page_parameters`

## Query inventory

MongoDB call sites under `backend/app/repositories` and `backend/app/services`.
Each entry lists method and source line numbers; these are source call sites,
not counts of runtime invocations. Aggregation-pipeline `$count` stages are
included under `aggregate`. No `count_documents`, `estimated_document_count`,
or `.count()` call existed before the chunk-count change.

| File | Calls |
| --- | --- |
| `app/repositories/document_chunk_repository.py` | `update_one`: 168; `find`: 196, 277; `count_documents`: 298 |
| `app/repositories/document_repository.py` | `find_one`: 222, 273, 432, 640, 709, 739, 902, 1079, 1148; `aggregate`: 315, 375, 541, 585, 617; `update_one`: 415, 684, 775, 808, 851, 872, 963, 1062, 1094, 1181; `find_one_and_update`: 474; `find`: 1003, 1120 |
| `app/repositories/folder_repository.py` | `find`: 67, 198, 219, 355; `find_one`: 96, 119, 144, 256, 281, 332, 380, 459, 487, 489; `update_one`: 169, 317, 424 |
| `app/repositories/organizations_join_request_repository.py` | `find_one`: 76, 86, 131; `find`: 154, 168; `find_one_and_update`: 191 |
| `app/repositories/organizations_member_repository.py` | `find_one`: 87, 92, 120, 132, 183, 188, 216, 228, 293, 302, 417, 425, 445, 511, 524, 535, 608, 618, 668, 680, 697, 722, 772; `find_one_and_update`: 240, 480, 557, 781; `find`: 329, 354, 385; `update_one`: 577, 751, 819 |
| `app/repositories/organizations_repository.py` | `find_one`: 63; `update_one`: 81 |
| `app/repositories/processing_job_repository.py` | `update_many`: 67, 133, 147, 359; `find_one`: 116, 119, 288, 442; `find`: 125; `find_one_and_update`: 191, 329, 413; `update_one`: 232, 261, 294, 304, 380 |
| `app/repositories/resource_permission_repository.py` | `find_one`: 132; `find`: 150, 184, 238, 343, 362, 382; `find_one_and_update`: 270; `update_one`: 316 |
| `app/repositories/user_repository.py` | `find_one`: 64, 81; `update_one`: 101 |
| `app/services/document_sharing_service.py` | `find`: 46, 56, 60 |
| `app/services/join_requests_service.py` | `find`: 69, 93; `find_one`: 183; `update_one`: 194, 226, 251, 262 |
| `app/services/organizations_service.py` | `find_one`: 42, 56, 221, 235, 250; `update_one`: 137, 298 |
| `app/services/users_service.py` | `find_one`: 25, 80 |
| `app/services/vector_search_service.py` | `aggregate`: 151, 211; `find`: 249 |

## Hot-path filters, sorts, and index review

Existing index declarations are in repository initialization functions; they
are not created by this review against a live database.

- **Documents:** active lists match `organization_id` and active/deleted state,
  then sort by `created_at` and `_id`; document name lookups also match `name`.
  Existing indexes include `(organization_id, is_deleted)`, `(name)`,
  `(organization_id, folder_id)`, and `(is_deleted, created_at)`. Candidate
  indexes to validate with explain plans:
  `(organization_id, is_deleted, created_at desc, _id desc)` for active lists
  (**unvalidated**),
  `(organization_id, is_deleted, deleted_at desc, _id desc)` for the bin
  (**unvalidated**), and
  `(organization_id, name, is_deleted, created_at desc, _id desc)` for name
  lookup (**unvalidated**).
- **Folder contents:** filters use `organization_id`, `parent_folder_id` or
  `folder_id`, and deletion state; results sort by `name`. Existing indexes
  cover organization/parent and organization/deletion, but not the complete
  filter-plus-sort. Candidate indexes (**unvalidated**):
  `(organization_id, parent_folder_id, is_deleted, name)` and
  `(organization_id, folder_id, is_deleted, name)`. Deleted-folder listing
  sorts on `deleted_at`, which is not in the current deletion indexes
  (**unvalidated** candidate: `(organization_id, is_deleted, deleted_at desc)`).
- **Memberships:** point lookups use `(organization_id, user_id)` or
  `(user_id, active status)` and have matching unique/partial indexes. Member
  listing filters `(organization_id, status)` and sorts by `created_at`;
  the current `(organization_id, status)` index does not include that sort
  field. Candidate: `(organization_id, status, created_at)` (**unvalidated**).
- **Join requests:** `(organization_id, status, created_at)` and
  `(user_id, created_at)` are already declared and align with list filters and
  sorts.
- **Resource permissions:** resource/user visibility lookups have compound
  indexes. Outgoing and incoming activity lists filter organization/resource
  type and sort by `shared_at`; the current indexes do not fully cover these
  list shapes. Candidate indexes are
  `(organization_id, resource_type, shared_at)` and
  `(recipient_organization_id, resource_type, shared_at)` (**unvalidated**).
  The active-user `$or` lookup may also benefit from a user-scoped compound
  index (**unvalidated**). Verify with representative explain plans before
  adopting.
- **Chunks:** chunk count filters on `(document_id, organization_id)`, covered
  by the existing organization/document index. Ordered chunk retrieval also
  sorts by `chunk_index`; an explain plan should determine whether the current
  document/chunk-index index is sufficient or a combined index is warranted
  (**unvalidated** candidate: `(document_id, organization_id, chunk_index)`).
- **Jobs:** status/lease, status/created, document ID, and
  organization/user/created indexes are declared for queue paths.
- **Users and organizations:** email, parent organization, organization status,
  and owner fields have indexes. Case-insensitive regex searches on names or
  email are not made index-friendly by these definitions; consider normalized
  search keys or collation only as a separately tested design change.

These are recommendations, not confirmed missing indexes in production:
runtime cardinality and query plans were not inspected, and no live database
was contacted. Existing index definitions mean no separate index script was
needed or added.

## Vector retrieval

`top_k` is restricted to 1–20. Each vector query retrieves 100–400 candidates
with `numCandidates` 1,000–4,000. Shared-document retrieval performs a query per
source organization and filters to shared document IDs; parent documents are
batch-loaded, ACL filtering occurs before the final `top_k` chunks are
returned, and the assistant performs a second batch authorization before
building model context.

Potential tuning (not applied): benchmark per-source-organization query fanout
and evaluate pushing shared-document filters into vector search. Any such
change can alter candidate recall or ranking and needs result-equivalence and
ACL tests first.

## Caching and limitations

No cache was added. Permission and membership state can change through several
write paths; reliable invalidation has not been demonstrated, and returning
cached data before authorization would be unsafe. Redis remains out of scope.

Index recommendations need production-like explain plans before
implementation. No live MongoDB/Atlas query plans or latency measurements were
collected.

## Audit of existing commits

Static review of `git diff --ignore-cr-at-eol 42f7e5f..HEAD` (four commits:
`190abbe`, `4845f8c`, `01cc885`, `68490da`). No live database was contacted.

- `190abbe` (batched assistant document/ACL lookups): replaces one
  `get_document_by_id` and one `get_document_access_level` per distinct
  document with one `get_documents_by_ids` (`_id` `$in`, deduplicated) and one
  `get_document_access_levels` call. ACL resolution still runs before any
  retrieved content reaches model context. No behavior regression found.
- `4845f8c` (admin listing pagination): both endpoints and both repositories
  use default `limit=50`, `max=200`, `offset=0`; `build_page` is shared, so
  pagination logic is not duplicated. `Response` header injection is repeated
  in two endpoints (six lines each), which is minor and left as-is. Search
  reads at most `MAX_MEMBERSHIP_SEARCH_USERS + 1` (1,001) active user IDs and
  returns HTTP 400 above 1,000 rather than silently truncating.
- `01cc885` (chunk counting): `count_document_chunks` uses `count_documents`
  with `document_id` and `organization_id` for processing status and worker
  persistence verification; `get_document_chunks` is unchanged for callers
  that need chunk content.
- `68490da` (documentation only).

Bounded-read exception that remains unchanged: `get_user_membership_history`
at `backend/app/repositories/organizations_member_repository.py:416-430` still
calls `to_list(length=None)` on line 425. A `git grep` across `backend/app`
found no callers, so it is recorded here and left unchanged. The other two
`to_list(length=None)` calls are `get_document_chunks`
(`backend/app/repositories/document_chunk_repository.py:284`, callers need
content/embeddings) and `get_user_resource_permissions_for_resources`
(`backend/app/repositories/resource_permission_repository.py:240`, bounded by
the `$in` resource ID list).

No credentials, external connections, index changes, or test weakenings were
found in the four commits.


## Static MongoDB call inventory (Step 2, unvalidated)

Generated by static AST inspection of `backend/app` (no database connection, no runtime counts). All `find`, `find_one`, `aggregate`, `update_one`, `update_many`, `find_one_and_update`, `find_one_and_delete`, `count_documents`, `insert_one`, `insert_many`, `delete_one`, `delete_many`, `replace_one`, and `create_index` call sites are listed, with chained cursor operations where present. "none" means no explicit argument at that call site, not that a runtime value is absent.

| File:line | Method | Filter / pipeline / update | Sort | Projection | Skip | Limit | to_list |
| --- | --- | --- | --- | --- | --- | --- | --- |
| backend/app/api/v1/endpoints/auth.py:46 | find_one | {"email": email} | none | none | none | none | none |
| backend/app/api/v1/endpoints/auth.py:109 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/api/v1/endpoints/auth.py:84 | find_one | { "user_id": user["_id"], "organization_id": organization_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/api/v1/endpoints/organizations.py:82 | find | query, { "_id": 1, "name": 1, } | none | { "_id": 1, "name": 1, } | none | none | to_list(length=100) |
| backend/app/api/v1/endpoints/users.py:41 | find | { "parent_organization_id": current_user["organization_id"] } | none | none | none | none | to_list(length=100) |
| backend/app/api/v1/endpoints/users.py:58 | find_one | { "employee_id": employee_id, "organization_id": current_user["organization_id"], "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:72 | find_one | { "_id": membership["user_id"], "parent_organization_id": current_user["organization_id"], } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:96 | find_one | { "_id": user_id, "parent_organization_id": current_user["organization_id"], } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:151 | find_one | { "_id": user_id, "parent_organization_id": organization_id, } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:164 | find_one | { "user_id": user_id, "organization_id": organization_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:178 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:200 | update_one | { "_id": user_id, "parent_organization_id": organization_id, }, { "$set": { "status": status_value.value, "updated_at": datetime.now(timezone.utc), } } | none | none | none | none | none |
| backend/app/api/v1/endpoints/users.py:213 | find_one | { "_id": user_id, "parent_organization_id": organization_id, } | none | none | none | none | none |
| backend/app/core/dependencies.py:56 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/core/dependencies.py:70 | find_one | { "user_id": user_id, "organization_id": organization_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/core/dependencies.py:90 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/core/dependencies.py:147 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/core/dependencies.py:161 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/core/dependencies.py:221 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:277 | find | { "document_id": document_id, "organization_id": organization_id, } | "chunk_index", ASCENDING | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:46 | create_index | [("id", ASCENDING)], unique=True, name="chunk_id_unique" | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:52 | create_index | [("document_id", ASCENDING), ("chunk_index", ASCENDING)], unique=True, name="document_chunk_index_unique" | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:58 | create_index | [("document_id", ASCENDING)], name="chunk_document_lookup" | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:63 | create_index | [("organization_id", ASCENDING), ("document_id", ASCENDING)], name="chunk_organization_document_lookup" | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:196 | find | { "document_id": document_id, "organization_id": organization_id, "id": {"$in": chunk_ids}, }, { "id": 1, "created_at": 1, }, session=session | none | { "id": 1, "created_at": 1, } | none | none | none |
| backend/app/repositories/document_chunk_repository.py:298 | count_documents | { "document_id": document_id, "organization_id": organization_id, } | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:321 | delete_many | { "document_id": document_id, "organization_id": organization_id, }, session=session | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:168 | update_one | { "id": job_id, "document_id": document_id, "status": "processing", "worker_id": worker_id, "attempts": attempt_number, "lease_expires_at": { "$gt": ownership_time, }, }, { "$inc": { "chunk_write_fence": 1, }, "$set": { "updated_at": ownership_time, }, }, session=session | none | none | none | none | none |
| backend/app/repositories/document_chunk_repository.py:225 | delete_many | { "document_id": document_id, "organization_id": organization_id, "id": {"$nin": chunk_ids}, }, session=session | none | none | none | none | none |
| backend/app/repositories/document_repository.py:1003 | find | { "is_deleted": True, "permanent_delete_in_progress": True, "$or": [ {"permanent_delete_started_at": {"$lte": lease_cutoff}}, {"permanent_delete_started_at": {"$exists": False}}, ], }, {"_id": 1, "organization_id": 1} | none | {"_id": 1, "organization_id": 1} | none | limit | none |
| backend/app/repositories/document_repository.py:1120 | find | query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:35 | create_index | [("name", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:36 | create_index | [("created_by", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:37 | create_index | [("folder_id", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:38 | create_index | [("organization_id", ASCENDING), ("folder_id", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:41 | create_index | [("organization_id", ASCENDING), ("is_deleted", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:44 | create_index | [("status", ASCENDING), ("created_at", DESCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:47 | create_index | [("is_deleted", ASCENDING), ("created_at", DESCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:50 | create_index | [("organization_id", ASCENDING), ("processing_status", ASCENDING), ("created_at", DESCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:53 | create_index | [("processing_job_id", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/document_repository.py:222 | find_one | query, {"_id": 1} | none | {"_id": 1} | none | none | none |
| backend/app/repositories/document_repository.py:245 | insert_one | document | none | none | none | none | none |
| backend/app/repositories/document_repository.py:256 | delete_one | {"_id": document_id} | none | none | none | none | none |
| backend/app/repositories/document_repository.py:273 | find_one | query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:315 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/repositories/document_repository.py:375 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/repositories/document_repository.py:415 | update_one | query, { "$set": { "name": new_name, } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:432 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:541 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/repositories/document_repository.py:585 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/repositories/document_repository.py:617 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/repositories/document_repository.py:640 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:684 | update_one | restore_query, { "$set": { "is_deleted": False, "status": "active", }, "$unset": { "deleted_at": "", "deleted_by": "", }, } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:709 | find_one | restored_query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:739 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:775 | update_one | claim_query, { "$set": { "permanent_delete_in_progress": True, "permanent_delete_started_at": now, "permanent_delete_token": deletion_token, }, "$unset": { "permanent_delete_file_deleted_at": "", "permanent_delete_failure_at": "", }, } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:1062 | update_one | query, { "$set": { "folder_id": destination_folder_id, } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:1079 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/document_repository.py:1094 | update_one | {"_id": document_id}, { "$set": { "processing_status": "completed", "processing_summary": processing_summary, "processing_summary_logged": False, } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:1148 | find_one | query, {"processing_status": 1} | none | {"processing_status": 1} | none | none | none |
| backend/app/repositories/document_repository.py:1181 | update_one | query, update | none | none | none | none | none |
| backend/app/repositories/document_repository.py:474 | find_one_and_update | query, {"$set": update_fields}, return_document=ReturnDocument.AFTER, session=session | none | none | none | none | none |
| backend/app/repositories/document_repository.py:872 | update_one | { "_id": document_id, "permanent_delete_token": deletion_token, }, { "$set": { "permanent_delete_file_deleted_at": datetime.now( timezone.utc ), } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:902 | find_one | { "_id": document_id, "organization_id": document_org_id, "is_deleted": True, "permanent_delete_token": deletion_token, }, session=session | none | none | none | none | none |
| backend/app/repositories/document_repository.py:934 | delete_one | { "_id": document_id, "organization_id": document_org_id, "is_deleted": True, "permanent_delete_token": deletion_token, }, session=session | none | none | none | none | none |
| backend/app/repositories/document_repository.py:808 | update_one | { "_id": document_id, "is_deleted": True, "permanent_delete_token": deletion_token, }, { "$set": { "permanent_delete_started_at": datetime.now( timezone.utc ), } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:851 | update_one | { "_id": document_id, "permanent_delete_token": deletion_token, }, { "$unset": { "permanent_delete_in_progress": "", "permanent_delete_started_at": "", "permanent_delete_token": "", "permanent_delete_file_deleted_at": "", "permanent_delete_failure_at": "", } } | none | none | none | none | none |
| backend/app/repositories/document_repository.py:963 | update_one | { "_id": document_id, "permanent_delete_token": deletion_token, }, { "$set": { "permanent_delete_failure_at": datetime.now( timezone.utc ), } } | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:67 | find | query | "name", ASCENDING | none | none | none | none |
| backend/app/repositories/folder_repository.py:198 | find | child_folder_query | "name", ASCENDING | none | none | none | none |
| backend/app/repositories/folder_repository.py:219 | find | document_query | "name", ASCENDING | none | none | none | none |
| backend/app/repositories/folder_repository.py:355 | find | query | "deleted_at", -1 | none | none | none | none |
| backend/app/repositories/folder_repository.py:13 | create_index | [("parent_folder_id", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:17 | create_index | [("organization_id", ASCENDING), ("parent_folder_id", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:21 | create_index | [("organization_id", ASCENDING), ("is_deleted", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:25 | create_index | [("is_deleted", ASCENDING)] | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:42 | insert_one | folder | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:96 | find_one | query, {"_id": 1} | none | {"_id": 1} | none | none | none |
| backend/app/repositories/folder_repository.py:119 | find_one | query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:144 | find_one | query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:169 | update_one | query, { "$set":{ "name" : new_name, "updated_at": datetime.now(timezone.utc), } } | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:256 | find_one | query, {"_id": 1} | none | {"_id": 1} | none | none | none |
| backend/app/repositories/folder_repository.py:281 | find_one | query, {"_id": 1} | none | {"_id": 1} | none | none | none |
| backend/app/repositories/folder_repository.py:317 | update_one | query, { "$set": update_fields, } | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:332 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:380 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:424 | update_one | restore_query, { "$set": { "is_deleted": False, "updated_at": now, }, "$unset": { "deleted_at": "", "deleted_by": "", }, } | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:459 | find_one | find_query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:487 | find_one | child_query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:489 | find_one | document_query | none | none | none | none | none |
| backend/app/repositories/folder_repository.py:505 | delete_one | delete_query | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:162 | find | query | "created_at", ASCENDING | none | offset | limit + 1 | none |
| backend/app/repositories/organizations_join_request_repository.py:184 | find | {"user_id": user_id} | "created_at", -1 | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:35 | create_index | [ ("organization_id", ASCENDING), ("user_id", ASCENDING), ], unique=True, partialFilterExpression={ "status": JoinRequestStatus.PENDING.value }, name="unique_pending_join_request" | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:47 | create_index | [ ("organization_id", ASCENDING), ("status", ASCENDING), ("created_at", ASCENDING), ], name="organization_join_request_status" | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:56 | create_index | [ ("user_id", ASCENDING), ("created_at", ASCENDING), ], name="user_join_request_history" | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:77 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:87 | find_one | { "organization_id": organization_id, "user_id": user_id, "status": JoinRequestStatus.PENDING.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:132 | find_one | { "_id": request_id, "organization_id": organization_id, } | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:207 | find_one_and_update | { "_id": request_id, "organization_id": organization_id, "status": JoinRequestStatus.PENDING.value, }, { "$set": { "status": status.value, "reviewed_by": reviewer_id, "reviewed_at": now, "updated_at": now, } }, return_document=True | none | none | none | none | none |
| backend/app/repositories/organizations_join_request_repository.py:115 | insert_one | join_request | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:367 | find | query | "created_at", ASCENDING | none | offset | limit + 1 | none |
| backend/app/repositories/organizations_member_repository.py:386 | find | user_query, {"_id": 1, "email": 1, "full_name": 1} | none | {"_id": 1, "email": 1, "full_name": 1} | none | len(user_ids) | none |
| backend/app/repositories/organizations_member_repository.py:424 | find | {"user_id": user_id} | "joined_at", ASCENDING | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:33 | create_index | [("user_id", ASCENDING)], unique=True, partialFilterExpression={ "status": MembershipStatus.ACTIVE.value }, name="unique_active_user_membership" | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:42 | create_index | [("organization_id", ASCENDING), ("user_id", ASCENDING)], unique=True, name="unique_organization_user_membership" | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:48 | create_index | [("organization_id", ASCENDING), ("status", ASCENDING)], name="organization_membership_status" | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:53 | create_index | [("user_id", ASCENDING), ("joined_at", ASCENDING)], name="user_membership_history" | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:59 | create_index | [ ("organization_id", ASCENDING), ("employee_id", ASCENDING), ], unique=True, partialFilterExpression={ "employee_id": {"$type": "string"} }, name="unique_organization_employee_id" | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:89 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:94 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:122 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:134 | find_one | { "organization_id": organization_id, "user_id": user_id, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:185 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:190 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:218 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:230 | find_one | { "organization_id": organization_id, "user_id": user_id, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:242 | find_one_and_update | { "_id": existing_membership["_id"], "organization_id": organization_id, "user_id": user_id, "status": {"$ne": MembershipStatus.ACTIVE.value}, }, { "$set": { "employee_id": ( employee_id if employee_id is not None else existing_membership.get("employee_id") ), "role": role.value, "status": MembershipStatus.ACTIVE.value, "joined_at": now, "left_at": None, "updated_at": now, } }, return_document=True | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:295 | find_one | query | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:304 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:455 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:463 | find_one | { "organization_id": organization_id, "user_id": acting_user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:483 | find_one | { "organization_id": organization_id, "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:518 | find_one_and_update | { "organization_id": organization_id, "user_id": user_id, "status": MembershipStatus.ACTIVE.value, "role": {"$in": allowed_target_roles}, }, { "$set": { "role": new_role.value, "updated_at": _utc_now(), } }, return_document=True | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:549 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:562 | find_one | { "organization_id": organization_id, "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:573 | find_one | { "organization_id": organization_id, "user_id": acting_user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:595 | find_one_and_update | { "_id": membership["_id"], "organization_id": organization_id, "user_id": user_id, "status": MembershipStatus.ACTIVE.value, }, { "$set": { "status": MembershipStatus.REMOVED.value, "left_at": now, "updated_at": now, } }, return_document=True | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:615 | update_one | { "_id": user_id, "parent_organization_id": organization_id, }, { "$set": { "parent_organization_id": None, "updated_at": now, } } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:646 | find_one | {"_id": organization_id} | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:656 | find_one | { "organization_id": organization_id, "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:163 | insert_one | membership | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:339 | find | { "status": "active", "$or": [ {"email": {"$regex": escaped_search, "$options": "i"}}, { "full_name": { "$regex": escaped_search, "$options": "i", } }, ], }, {"_id": 1} | none | {"_id": 1} | none | MAX_MEMBERSHIP_SEARCH_USERS + 1 | to_list(length=MAX_MEMBERSHIP_SEARCH_USERS + 1) |
| backend/app/repositories/organizations_member_repository.py:706 | find_one | {"_id": user_id}, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:718 | find_one | {"_id": new_organization_id}, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:735 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, }, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:760 | find_one | {"_id": old_organization_id}, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:789 | update_one | { "_id": current_membership["_id"], "status": MembershipStatus.ACTIVE.value, }, { "$set": { "status": MembershipStatus.INACTIVE.value, "left_at": now, "updated_at": now, } }, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:810 | find_one | { "organization_id": new_organization_id, "user_id": user_id, }, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:857 | update_one | { "_id": user_id, "parent_organization_id": old_organization_id, }, { "$set": { "parent_organization_id": new_organization_id, "updated_at": now, } }, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:819 | find_one_and_update | { "_id": existing_destination_membership["_id"], }, { "$set": { "employee_id": new_employee_id, "role": new_role.value, "status": MembershipStatus.ACTIVE.value, "joined_at": now, "left_at": None, "updated_at": now, } }, return_document=True, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_member_repository.py:851 | insert_one | destination_membership, session=session | none | none | none | none | none |
| backend/app/repositories/organizations_repository.py:14 | create_index | [("owner_user_id", ASCENDING)], name="organization_owner" | none | none | none | none | none |
| backend/app/repositories/organizations_repository.py:19 | create_index | [("status", ASCENDING)], name="organization_status" | none | none | none | none | none |
| backend/app/repositories/organizations_repository.py:49 | insert_one | organization | none | none | none | none | none |
| backend/app/repositories/organizations_repository.py:63 | find_one | { "_id": organization_id, } | none | none | none | none | none |
| backend/app/repositories/organizations_repository.py:81 | update_one | {"_id": organization_id}, { "$set": { "status": status.value, "updated_at": datetime.now(timezone.utc), } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:125 | find | {"organization_id": organization_id, "created_by": user_id} | "created_at", DESCENDING | none | none | max(1, min(limit, 100)) | none |
| backend/app/repositories/processing_job_repository.py:14 | create_index | [("id", ASCENDING)], unique=True, name="processing_job_id_unique" | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:15 | create_index | [("status", ASCENDING), ("created_at", ASCENDING)], name="processing_job_status_created" | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:16 | create_index | [("status", ASCENDING), ("lease_expires_at", ASCENDING)], name="processing_job_lease" | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:17 | create_index | [("document_id", ASCENDING)], name="processing_job_document" | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:18 | create_index | [("organization_id", ASCENDING), ("created_by", ASCENDING), ("created_at", DESCENDING)], name="processing_job_org_user_created" | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:52 | insert_one | job | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:67 | update_many | { "document_id": document_id, "status": { "$in": [ "pending", "queued", "retrying", "processing", "extracting", "chunking", "embedding", "indexing", ] }, }, { "$set": { "status": "cancelled", "cancelled_at": now, "cancellation_reason": reason[:500], "updated_at": now, "worker_id": None, "lease_expires_at": None, } }, session=session | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:108 | delete_many | {"document_id": document_id}, session=session | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:116 | find_one | {"id": job_id}, session=session | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:119 | find_one | {"document_id": document_id}, sort=[("created_at", DESCENDING)] | [("created_at", DESCENDING)] | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:133 | update_many | { "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "lease_expires_at": {"$lte": now}, "$expr": {"$gte": ["$attempts", "$max_attempts"]}, }, {"$set": {"status": "failed", "stage": "failed", "updated_at": now, "worker_id": None, "lease_expires_at": None, "last_error": "Worker lease expired; maximum attempts reached"}} | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:147 | update_many | { "status": { "$in": [ "processing", "extracting", "chunking", "embedding", "indexing", ] }, "lease_expires_at": {"$lte": now}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}, }, { "$set": { "status": "queued", "stage": "queued", "updated_at": now, "worker_id": None, "lease_expires_at": None, } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:191 | find_one_and_update | { "$or": [ {"status": {"$in": ["pending", "queued", "retrying"]}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}}, {"status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "lease_expires_at": {"$lte": now}, "$expr": {"$lt": ["$attempts", "$max_attempts"]}}, ] }, { "$set": { "status": "processing", "stage": "extracting", "worker_id": worker_id, "started_at": now, "updated_at": now, "lease_expires_at": lease_expires_at, "last_error": None, }, "$inc": {"attempts": 1}, }, sort=[("created_at", ASCENDING)], return_document=ReturnDocument.AFTER | [("created_at", ASCENDING)] | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:232 | update_one | { "id": job_id, "status": { "$in": [ "processing", "extracting", "chunking", "embedding", "indexing", ] }, "worker_id": worker_id, "lease_expires_at": {"$gt": now}, }, { "$set": { "lease_expires_at": now + timedelta(seconds=lease_seconds), "updated_at": now, } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:261 | update_one | { "id": job_id, "status": { "$in": [ "processing", "extracting", "chunking", "embedding", "indexing", ] }, "worker_id": worker_id, "lease_expires_at": {"$gt": now}, }, { "$set": { "stage": stage, "status": status or "processing", "updated_at": now, "lease_expires_at": lease_expires_at, } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:288 | find_one | {"id": job_id}, {"status": 1} | none | {"status": 1} | none | none | none |
| backend/app/repositories/processing_job_repository.py:294 | update_one | {"id": job_id, "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "worker_id": worker_id}, {"$set": {"status": "completed", "stage": "completed", "completed_at": now, "updated_at": now, "worker_id": None, "lease_expires_at": None, "last_error": None}}, session=session | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:304 | update_one | {"id": job_id, "status": {"$in": ["processing", "extracting", "chunking", "embedding", "indexing"]}, "worker_id": worker_id}, [ { "$set": { "status": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, "failed", "retrying"]}, "stage": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, "failed", "queued"]}, "updated_at": now, "worker_id": None, "lease_expires_at": None, "last_error": str(error)[:2000], "completed_at": {"$cond": [{"$gte": ["$attempts", "$max_attempts"]}, now, None]}, } } ], session=session | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:329 | find_one_and_update | query, {"$set": {"status": "cancelled", "stage": "cancelled", "cancelled_at": now, "updated_at": now, "worker_id": None, "lease_expires_at": None}}, return_document=ReturnDocument.AFTER | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:359 | update_many | { "organization_id": organization_id, "status": {"$in": cancellable_statuses}, }, { "$set": { "status": "cancelled", "stage": "cancelled", "cancelled_at": now, "cancellation_reason": reason[:500], "updated_at": now, "worker_id": None, "lease_expires_at": None, } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:380 | update_one | { "id": job_id, "worker_id": worker_id, "status": { "$in": [ "processing", "extracting", "chunking", "embedding", "indexing", ] }, }, { "$set": { "status": "cancelled", "stage": "cancelled", "cancelled_at": now, "updated_at": now, "worker_id": None, "lease_expires_at": None, } } | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:413 | find_one_and_update | query, [ { "$set": { "status": "queued", "stage": "queued", "updated_at": now, "started_at": None, "completed_at": None, "cancelled_at": None, "worker_id": None, "lease_expires_at": None, "last_error": None, # Preserve retry history: fold current attempts into lifetime # counters before resetting the per-job attempt counter. "lifetime_attempts": {"$add": ["$lifetime_attempts", "$attempts"]}, "lifetime_retries": {"$add": ["$lifetime_retries", 1]}, "attempts": 0, } } ], return_document=ReturnDocument.AFTER | none | none | none | none | none |
| backend/app/repositories/processing_job_repository.py:442 | find_one | query, sort=[("created_at", DESCENDING)] | [("created_at", DESCENDING)] | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:150 | find | { "resource_type": resource_type, "resource_id": resource_id, "organization_id": organization_id, **_active_permission_query(), } | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:184 | find | query | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:238 | find | query | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:343 | find | { "resource_type": RESOURCE_TYPE_DOCUMENT, "organization_id": organization_id, } | "shared_at", -1 | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:362 | find | { "resource_type": RESOURCE_TYPE_DOCUMENT, "recipient_organization_id": organization_id, } | "shared_at", -1 | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:382 | find | { "resource_type": RESOURCE_TYPE_DOCUMENT, "user_id": user_id, **_active_permission_query(), "$or": [ {"recipient_organization_id": recipient_organization_id}, { "recipient_organization_id": {"$exists": False}, "organization_id": recipient_organization_id, }, ], } | "shared_at", -1 | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:38 | create_index | [ ("resource_type", ASCENDING), ("resource_id", ASCENDING), ("user_id", ASCENDING), ], unique=True, name="unique_resource_user_permission" | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:49 | create_index | [ ("organization_id", ASCENDING), ("user_id", ASCENDING), ], name="organization_user_permissions" | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:58 | create_index | [ ("resource_type", ASCENDING), ("resource_id", ASCENDING), ], name="resource_permissions_lookup" | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:67 | create_index | [ ("resource_type", ASCENDING), ("resource_id", ASCENDING), ("organization_id", ASCENDING), ("user_id", ASCENDING), ], name="document_acl_visibility_lookup" | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:76 | create_index | [ ("recipient_organization_id", ASCENDING), ("user_id", ASCENDING), ("status", ASCENDING), ], name="recipient_organization_user_permissions" | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:132 | find_one | query | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:270 | find_one_and_update | { "resource_type": resource_type, "resource_id": resource_id, "organization_id": organization_id, "user_id": user_id, }, { "$set": { "organization_id": organization_id, "permission": permission, "granted_by": granted_by, "recipient_organization_id": ( recipient_organization_id or organization_id ), "recipient_email": recipient_email, "status": "active", "shared_at": now, "revoked_at": None, "revoked_by": None, "updated_at": now, }, "$setOnInsert": { "_id": str(uuid4()), "created_at": now, }, }, upsert=True, return_document=ReturnDocument.AFTER | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:316 | update_one | { "resource_type": resource_type, "resource_id": resource_id, "organization_id": organization_id, "user_id": user_id, **_active_permission_query(), }, { "$set": { "status": "revoked", "revoked_at": now, "revoked_by": revoked_by, "updated_at": now, } } | none | none | none | none | none |
| backend/app/repositories/resource_permission_repository.py:418 | delete_many | { "resource_type": resource_type, "resource_id": resource_id, "organization_id": organization_id, }, session=session | none | none | none | none | none |
| backend/app/repositories/user_repository.py:20 | create_index | [("email", ASCENDING)], unique=True, name="unique_user_email" | none | none | none | none | none |
| backend/app/repositories/user_repository.py:27 | create_index | [("parent_organization_id", ASCENDING)], name="user_parent_organization" | none | none | none | none | none |
| backend/app/repositories/user_repository.py:51 | insert_one | user | none | none | none | none | none |
| backend/app/repositories/user_repository.py:64 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/repositories/user_repository.py:81 | find_one | {"email": normalized_email} | none | none | none | none | none |
| backend/app/repositories/user_repository.py:101 | update_one | {"_id": user_id}, { "$set": { "status": status.value, "updated_at": datetime.now(timezone.utc), } } | none | none | none | none | none |
| backend/app/services/document_sharing_service.py:46 | find | {"_id": {"$in": document_ids}} | none | none | none | none | to_list(length=len(document_ids)) |
| backend/app/services/document_sharing_service.py:56 | find | {"_id": {"$in": user_ids}}, {"_id": 1, "email": 1, "full_name": 1} | none | {"_id": 1, "email": 1, "full_name": 1} | none | none | to_list(length=len(user_ids)) |
| backend/app/services/document_sharing_service.py:60 | find | {"_id": {"$in": organization_ids}}, {"_id": 1, "name": 1} | none | {"_id": 1, "name": 1} | none | none | to_list(length=len(organization_ids)) |
| backend/app/services/join_requests_service.py:73 | find | {"_id": {"$in": user_ids}}, {"_id": 1, "email": 1, "full_name": 1} | none | {"_id": 1, "email": 1, "full_name": 1} | none | none | to_list(length=len(user_ids)) |
| backend/app/services/join_requests_service.py:97 | find | {"_id": {"$in": organization_ids}}, {"_id": 1, "name": 1} | none | {"_id": 1, "name": 1} | none | none | to_list(length=len(organization_ids)) |
| backend/app/services/join_requests_service.py:187 | find_one | {"_id": requester_id} | none | none | none | none | none |
| backend/app/services/join_requests_service.py:198 | update_one | {"_id": requester_id}, { "$set": { "parent_organization_id": organization_id, "updated_at": now, } } | none | none | none | none | none |
| backend/app/services/join_requests_service.py:255 | update_one | {"_id": membership["id"]}, { "$set": { "status": MembershipStatus.REMOVED.value, "updated_at": _utc_now(), } } | none | none | none | none | none |
| backend/app/services/join_requests_service.py:230 | update_one | {"_id": requester_id}, { "$set": { "parent_organization_id": None, "updated_at": _utc_now(), } } | none | none | none | none | none |
| backend/app/services/join_requests_service.py:266 | update_one | {"_id": requester_id}, { "$set": { "parent_organization_id": None, "updated_at": _utc_now(), } } | none | none | none | none | none |
| backend/app/services/organizations_service.py:42 | find_one | { "name": { "$regex": f"^{re.escape(organization_name)}$", "$options": "i", } } | none | none | none | none | none |
| backend/app/services/organizations_service.py:56 | find_one | {"email": normalized_email} | none | none | none | none | none |
| backend/app/services/organizations_service.py:221 | find_one | { "name": { "$regex": f"^{re.escape(organization_name)}$", "$options": "i", } } | none | none | none | none | none |
| backend/app/services/organizations_service.py:235 | find_one | {"_id": user_id} | none | none | none | none | none |
| backend/app/services/organizations_service.py:250 | find_one | { "user_id": user_id, "status": MembershipStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/services/organizations_service.py:126 | insert_one | organization, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:156 | insert_one | membership, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:293 | insert_one | organization, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:298 | update_one | { "_id": user_id, "parent_organization_id": None, "status": UserStatus.ACTIVE.value, }, { "$set": { "parent_organization_id": organization_id, "updated_at": now, } }, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:318 | insert_one | membership, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:132 | insert_one | user_document, session=session | none | none | none | none | none |
| backend/app/services/organizations_service.py:137 | update_one | { "_id": user_id, "parent_organization_id": None, }, { "$set": { "parent_organization_id": organization_id, "updated_at": now, } }, session=session | none | none | none | none | none |
| backend/app/services/users_service.py:25 | find_one | {"email": user_data.email} | none | none | none | none | none |
| backend/app/services/users_service.py:80 | find_one | { "_id": organization_id, "status": OrgStatus.ACTIVE.value, } | none | none | none | none | none |
| backend/app/services/users_service.py:47 | insert_one | user | none | none | none | none | none |
| backend/app/services/users_service.py:129 | insert_one | user, session=session | none | none | none | none | none |
| backend/app/services/users_service.py:131 | insert_one | membership, session=session | none | none | none | none | none |
| backend/app/services/vector_search_service.py:249 | find | { "_id": {"$in": document_ids}, "organization_id": {"$in": source_organization_ids}, "is_deleted": {"$ne": True}, } | none | none | none | none | none |
| backend/app/services/vector_search_service.py:151 | aggregate | pipeline=pipeline | none | none | none | none | none |
| backend/app/services/vector_search_service.py:211 | aggregate | pipeline=shared_pipeline | none | none | none | none | none |

Total call sites: 222

## MongoDB client configuration (Step 2, static)

`backend/app/db/mongodb.py:15-20` constructs a single module-level
`AsyncMongoClient` with:

- `serverSelectionTimeoutMS=10000` (10 s)
- `connectTimeoutMS=10000` (10 s)
- `socketTimeoutMS=30000` (30 s)
- `maxPoolSize`, `minPoolSize`, `maxIdleTimeMS`, `waitQueueTimeoutMS`: not set
  (PyMongo/AsyncMongoClient defaults: `maxPoolSize=100`, `minPoolSize=0`)

No change made: there is no measured pool saturation or timeout failure to
justify tuning. The client is created once at startup and reused via
`get_database()` (`backend/app/db/mongodb.py:155-162`).

## Explain-plan commands for the user to run (Step 2, unvalidated)

Run these against a **copy** of production-like data. No connection or index
operation was performed by this review. Every index recommendation above is
**unvalidated** until these plans are inspected.

```javascript
// Membership listing (default page, limit+1 = 51)
db.organization_members.find({organization_id: "<org>", status: "active"})
  .sort({created_at: 1}).limit(51).explain("executionStats")

// Membership search user-ID cap
db.users.find({status: "active", $or: [
  {email: /<search>/i}, {full_name: /<search>/i}
]}, {_id: 1}).limit(1001).explain("executionStats")

// Membership profile enrichment
db.users.find({_id: {$in: ["<user-id>"]}, status: "active"},
  {_id: 1, email: 1, full_name: 1}).limit(50).explain("executionStats")

// Join-request listing
db.organization_join_requests.find({organization_id: "<org>", status: "pending"})
  .sort({created_at: 1}).limit(51).explain("executionStats")

// Document listing
db.documents.find({organization_id: "<org>", is_deleted: false})
  .sort({created_at: -1, _id: -1}).limit(50).explain("executionStats")

// Folder contents
db.documents.find({organization_id: "<org>", folder_id: "<folder>", is_deleted: false})
  .sort({name: 1}).limit(1000).explain("executionStats")

// Resource permissions (batch ACL)
db.resource_permissions.find({resource_type: "document",
  resource_id: {$in: ["<doc-id>"]}, user_id: "<user-id>",
  status: {$ne: "revoked"}, revoked_at: null}).explain("executionStats")

// Chunk count / ordered chunk retrieval
db.document_chunks.countDocuments({document_id: "<doc>", organization_id: "<org>"})
db.document_chunks.find({document_id: "<doc>", organization_id: "<org>"})
  .sort({chunk_index: 1}).explain("executionStats")

// Processing-job claim eligibility (read-only explain of the claim filter)
db.processing_jobs.find({$or: [
  {status: {$in: ["pending", "queued", "retrying"]}},
  {status: {$in: ["processing", "extracting", "chunking", "embedding", "indexing"]},
   lease_expires_at: {$lte: new Date()}}
]}).sort({created_at: 1}).explain("executionStats")
```
