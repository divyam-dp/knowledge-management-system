<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## Project

Enterprise Knowledge Assistant: a RAG application for multiple organizations.

Required: document-level permissions, background document processing, retrieval and answer evaluation, a bounded agent workflow, observability, caching/timeouts/retries, automated tests, containers, CI and health checks.

Targets: 50 concurrent queries, first token p95 under 3 s, errors under 1%, zero unauthorized retrieval.

## Working rules

- Read the relevant code before changing it. Don't guess.
- Keep the current stack and structure. No rewrites, new services or new dependencies without approval.
- Make the smallest change that solves the problem. One task at a time.
- Do not upgrade Next.js or any dependency unless asked. Decline upgrade reminders.
- For bugs: reproduce, find the root cause, then fix.
- Ask before migrations, deleting data, deploying or calling paid APIs in bulk.

## Security

- Check authentication and authorization on the server for every protected route and action.
- Filter by tenant and document permissions inside the retrieval query, before anything reaches the LLM.
- Include tenant, permissions and document version in cache keys.
- Treat uploaded documents and model output as untrusted input.
- Validate all input. Never read out, log or commit secrets, `.env` values or personal data.

## Reliability

- Set timeouts on external calls. Retry only safe operations, with a limit.
- Make document ingestion idempotent and record job status and failures.
- Limit agent steps. Require human approval for actions that change data.

## Definition of done

- A test covers the change. LLM calls are mocked in tests.
- Lint, type check, tests and build pass. Show the real output.
- Never delete, skip or weaken a test to make it pass.
- Report what changed and what you didn't verify.

## Commands and architecture

Not yet verified. Inspect the repo, fill in the stack, folder layout, data flow and exact install/run/test/build commands from config files, then replace this line. Don't invent anything.