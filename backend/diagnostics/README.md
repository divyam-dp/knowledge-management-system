# Backend diagnostics

These are manual troubleshooting scripts, not pytest tests. Run them from
`backend/`, for example:

```powershell
python -m diagnostics.diagnose_vector_data
python -m diagnostics.diagnose_vector_search --help
```

Several scripts call `connect_to_mongodb()`, which may initialize indexes.
Only run them when the configured database is an approved diagnostic
environment. `view_document_chunks` is interactive and prints document chunk
content. `check_organization` runs its coroutine at module execution time.

Automated tests live in `backend/tests/` and can be run with:

```powershell
python -m pytest tests
```
