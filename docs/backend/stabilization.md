# Backend stabilization

## Confirmed changes

- Required startup settings (`MONGODB_URI`, `JWT_SECRET_KEY`, and
  `GROQ_API_KEY`) now reject missing, blank, malformed, or placeholder values.
  **Behavior change:** a deployed `JWT_SECRET_KEY` shorter than 32 characters
  now causes startup validation to fail. `backend/.env.example` documents the
  configured settings without supplying real credentials.
- **Behavior change:** Groq requests now use an explicit 30-second timeout and
  at most one SDK retry, rather than relying on SDK defaults.
- MongoDB server selection and connection setup are bounded at 10 seconds;
  socket operations are bounded at 30 seconds. Failed startup connections are
  closed and cleared.
- `KMS_ENV_FILE` overrides the dotenv path; setting it to an empty string
  disables dotenv loading. Pytest sets this override before importing app
  modules and uses dummy settings, so pytest runs after this isolation change
  do not load `backend/.env`.
- Regression coverage exercises invalid and missing configuration, timeout
  settings, and a mocked assistant-provider failure.

## Audit notes

- The document worker has a three-attempt default cap, renews leases, requeues
  stale jobs on startup, and uses attempt/lease fencing for chunk writes.
  Manual retries reset the per-run attempt counter while retaining lifetime
  retry counters; no uncapped automatic retry loop was found.
- MongoDB failures are mapped to a 503 response, and assistant-provider
  failures are mapped to a 502 response. FastAPI error responses use the
  standard `detail` key; validation errors use FastAPI's standard detail list.
- Audit result: no confirmed API or business-logic defects were found. This
  does not mean the code was fully reviewed.
- Earlier pytest runs, before the `KMS_ENV_FILE` isolation change, may have
  loaded `backend/.env` through the settings singleton. Credentials are being
  rotated, so no action beyond rotation is required.

## Known limitations

- Automatic membership based on email domain remains disabled until an
  address-ownership verification method is selected and implemented.
- Cross-organization transfers remain blocked until destination-organization
  approval is implemented.
- MongoDB, Groq, and JWT credentials still require rotation where applicable.
- Atlas vector-index setup remains best-effort during API startup; a failure
  is logged and vector retrieval may remain unavailable until the index is
  fixed.
- Undeclared imports: `groq`
  (`backend/app/services/assistant_service.py`), `requests`
  (`backend/app/services/atlas_vector_index_service.py`), and
  `sentence-transformers` (`backend/app/services/embedding_service.py`) are
  not declared in `requirements.txt`. Track this as a separate dependency task.

See `docs/backend/security-known-limitations.md` and
`docs/security/credential-rotation.md` for related operational guidance.
