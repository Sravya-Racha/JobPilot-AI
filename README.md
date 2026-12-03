# JobPilot AI

Discover opportunities. Verify eligibility. Prepare applications. Never miss a deadline.

JobPilot AI is a job-intelligence platform with separate government-recruitment and technology-job discovery workflows, shared candidate intelligence, evidence-backed eligibility, resume management, deadline tracking, notifications, and human-approved application preparation.

## Technology stack
- Frontend: Next.js, TypeScript, Tailwind CSS
- Backend: FastAPI, SQLAlchemy 2, Pydantic
- Orchestration: LangGraph
- Database: PostgreSQL + pgvector
- Background jobs: Redis + Celery
- Browser automation: not currently integrated; any future use is limited to permitted workflows
- Local LLM: Ollama (`qwen3:8b` by default); no silent paid API fallback
- Deployment: Docker Compose locally, AWS later

## Current status
The repository includes candidate profiles, authentication, private resume management, dual job discovery, evidence-backed eligibility/matching, a LangGraph agent workspace, application tracking, and in-app/email/consented WhatsApp notification paths. Email defaults to development log-only mode unless SMTP is configured. WhatsApp is disabled until provider configuration, an approved template, and user consent are present; delivery depends on provider confirmation callbacks. Discovery consumes explicitly configured public ATS/JSON feeds; it does not scrape arbitrary career pages or assert eligibility. Human approval is required for application submission and the platform does not submit applications.

## Local setup
1. Copy `.env.example` to `.env` and change local secrets.
2. Install Docker Desktop / Docker Engine with Compose.
3. Run `docker compose up --build`. This local stack keeps PostgreSQL and Redis private to the Compose network; use a database client inside the container network if needed. The frontend image runs the Next.js production server.
4. Open the dashboard at http://localhost:3000 and API docs at http://localhost:8000/docs.

Database schema changes are managed with Alembic from the `backend` directory. Apply pending migrations with `alembic upgrade head` after installing `backend/requirements.txt` and configuring `DATABASE_URL`. Compose intentionally does not migrate automatically: back up the database and run migrations as a controlled release step.

Ollama runs on the host by default. Install Ollama and pull the configured model before enabling LLM workflows.

## Safety and integrity
- External job pages, messages, and documents are untrusted input.
- Eligibility decisions must be evidence-backed; unknown requirements remain unknown and require verification.
- Never fabricate candidate qualifications, work history, or job requirements.
- Human approval is mandatory before application submission, payments, sensitive uploads, and legal declarations.
- Respect source terms, robots.txt, rate limits, and access controls.

See `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` for design and delivery phases.

## Production readiness

This repository is not a turnkey production deployment. Before exposing it publicly, complete the release and operations checks in [SECURITY.md](SECURITY.md), [DEPLOYMENT.md](DEPLOYMENT.md), [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md), and [TESTING.md](TESTING.md). In particular, supply unique secrets through a secret manager, terminate TLS at a trusted ingress, configure exact CORS origins, back up PostgreSQL and resume storage, and validate provider and source configuration. Ollama remains the configured local LLM; no paid API fallback is configured.

### Job discovery sources
Administrators configure public sources through `POST /api/v1/jobs/sources`, then enable them and trigger a discovery run. Greenhouse sources require `config_metadata.board_token`; Lever requires `config_metadata.site`; JSON feeds may configure `items_key` and `next_key`. Administrators must review government sources and configure only official public JSON feeds; automated official-source verification and PDF/OCR ingestion are not implemented. Credentials are rejected in source metadata. The jobs dashboard is available at `/jobs`.

### Eligibility and matching
Candidates can edit their matching fields at `/profile`, confirm reviewed resume fields at `/resumes`, and view recommendations at `/matches`. Candidate profile values take precedence over confirmed resume values; unconfirmed extraction is excluded. Eligibility is separate from the configurable match score. Configure score weights with the `MATCH_SCORE_WEIGHTS` JSON environment setting. Missing mandatory facts or unsupported source wording produce `NEEDS_REVIEW`; the engine does not infer category relaxations or eligibility from unstructured text.

### Agent workspace
Use `/agents` to run profile, confirmed-resume, job-discovery, eligibility, matching, and application-preparation workflows. The workflow API is under `/api/v1/agent/workflows`; history and results are scoped to the authenticated user. LangGraph checkpoints are stored in PostgreSQL, and long-running work runs through Celery. Resume/profile proposals and application drafts pause for an authenticated approval. Approval of profile/resume proposals applies only the explicitly supplied, schema-validated fields. Application submission is not implemented.
