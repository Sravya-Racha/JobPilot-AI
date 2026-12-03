# Validation guide

## Backend

From `backend`, configure a test `DATABASE_URL` and run `pytest`. Unit/API tests use isolated async-session test doubles; PostgreSQL integration tests are separately marked/skipped when PostgreSQL is unavailable. For database validation, run PostgreSQL, apply `alembic upgrade head`, run `alembic check`, and execute the PostgreSQL integration test module.

## Frontend

From `frontend`, run `npm ci`, `npm run build`, and `npm run lint`. Production Docker builds also run the Next.js production build.

## Containers and migrations

Run `docker compose config -q` to validate Compose interpolation/configuration. Use `docker compose ps` and service health checks to inspect running services. `alembic history` shows migration lineage; `alembic upgrade head` applies pending schema changes and `alembic check` checks metadata drift against the connected database.

## End-to-end smoke checks

Against an isolated environment, register a candidate, create/read/update/delete a profile, upload and remove a test resume, inspect candidate-scoped jobs/matches/applications, exercise agent approval without submission, and verify notification preferences and unread state. Confirm a second user cannot access the first user’s records. Use mocked email/WhatsApp providers; never send real WhatsApp messages in ordinary tests.

## Test safety

Use disposable test databases and explicit test credentials. Do not use production data, do not run destructive volume commands, and do not report a test as passed unless its command completed successfully. A Docker Compose configuration check is not evidence that all services started or that a live integration flow passed.
