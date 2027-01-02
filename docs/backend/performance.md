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
  `(organization_id, is_deleted, created_at desc, _id desc)` for active lists,
  `(organization_id, is_deleted, deleted_at desc, _id desc)` for the bin, and
  `(organization_id, name, is_deleted, created_at desc, _id desc)` for name
  lookup.
- **Folder contents:** filters use `organization_id`, `parent_folder_id` or
  `folder_id`, and deletion state; results sort by `name`. Existing indexes
  cover organization/parent and organization/deletion, but not the complete
  filter-plus-sort. Candidate indexes:
  `(organization_id, parent_folder_id, is_deleted, name)` and
  `(organization_id, folder_id, is_deleted, name)`. Deleted-folder listing
  sorts on `deleted_at`, which is not in the current deletion indexes.
- **Memberships:** point lookups use `(organization_id, user_id)` or
  `(user_id, active status)` and have matching unique/partial indexes. Member
  listing filters `(organization_id, status)` and sorts by `created_at`;
  the current `(organization_id, status)` index does not include that sort
  field. Candidate: `(organization_id, status, created_at)`.
- **Join requests:** `(organization_id, status, created_at)` and
  `(user_id, created_at)` are already declared and align with list filters and
  sorts.
- **Resource permissions:** resource/user visibility lookups have compound
  indexes. Outgoing and incoming activity lists filter organization/resource
  type and sort by `shared_at`; the current indexes do not fully cover these
  list shapes. Candidate indexes are
  `(organization_id, resource_type, shared_at)` and
  `(recipient_organization_id, resource_type, shared_at)`. The active-user
  `$or` lookup may also benefit from a user-scoped compound index. Verify with
  representative explain plans before adopting.
- **Chunks:** chunk count filters on `(document_id, organization_id)`, covered
  by the existing organization/document index. Ordered chunk retrieval also
  sorts by `chunk_index`; an explain plan should determine whether the current
  document/chunk-index index is sufficient or a combined index is warranted.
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
