# Architecture overview

JobPilot AI starts as a modular monolith. Government and technology discovery remain separate bounded workflows and share candidate, eligibility, matching, resume, application, deadline and notification services.

External content (web pages, messages, PDFs) is untrusted. Agents use constrained tools and validated schemas. The LLM does not determine hard eligibility rules. Missing or unsupported requirements produce a review state (`NEEDS_REVIEW`); eligibility is deterministic and evidence based.

Application submission, payments, sensitive uploads and legal declarations require explicit human approval.

## Production operation

The API, PostgreSQL, Redis, Celery worker, Celery beat scheduler, and Next.js frontend are separate local Compose services. Compose is a development topology; it is not a public production deployment or an AWS deployment. The API and worker use private local resume storage, so horizontally scaled deployments require a shared durable private storage adapter before serving uploads. Alembic migrations are a controlled release step and must be run once, not independently by each replica. `/api/v1/health/live` is process liveness, `/api/v1/health/ready` checks PostgreSQL and Redis, and the legacy `/api/v1/health` retains its optional Ollama check.

Access JWTs expire quickly, while opaque refresh sessions are hashed at rest and rotated/revoked in PostgreSQL. There is no immediate JWT denylist. Operational rate limiting, structured distributed tracing/metrics, resume malware scanning, and object-storage integration are not currently implemented and must be supplied or completed before a public production launch. The job-feed SSRF guard rejects private IP literals and known local/internal hostnames, but does not pin DNS answers; use network egress allowlists for configured feeds.

## Agent orchestration

The authenticated workflow API persists a per-user `AgentWorkflow`, append-only visible node events, and explicit approval records. Celery runs workflows; LangGraph checkpoints share PostgreSQL with application data through its Postgres checkpointer. Workflow thread IDs are the server-generated workflow UUIDs. Worker sessions use a per-task `NullPool` factory so retries and separate task event loops do not reuse async connections.

The supervisor accepts only a Pydantic-validated intent enum. Ollama (`qwen3:8b` by default) classifies the request and summarizes structured service results; unavailable or malformed responses fall back to deterministic intent routing and summaries. The model never chooses tools, grants access, or supplies eligibility evidence. Existing profile, confirmed-resume, discovery, eligibility, and match services remain the source of truth.

The graph exposes a fixed tool allowlist. Profile and resume reads are scoped to the authenticated user, and resume reads include only candidate-confirmed fields. Job results are constrained to that user's persisted matches. Candidate-provided profile and confirmed-resume change proposals are validated, checkpointed, and applied only after an authenticated API approval. Application preparation creates a local draft after approval; no workflow can submit it. Future-submission approvals are auditable intent records only.

### Workflow API

- `POST /api/v1/agent/workflows` — start an idempotent workflow (`Idempotency-Key` supported); optionally include up to ten job IDs and either a validated `profile_changes` or `confirmed_resume_changes` proposal.
- `GET /api/v1/agent/workflows` — list the authenticated user's workflow history.
- `GET /api/v1/agent/workflows/{workflow_id}` — inspect status, visible activity, output, and approval requests.
- `GET /api/v1/agent/workflows/{workflow_id}/output` — retrieve persisted output.
- `POST /api/v1/agent/workflows/{workflow_id}/resume` — record explicit `approve` or `reject` decision and resume the checkpointed graph.
- `POST /api/v1/agent/workflows/{workflow_id}/cancel` — request safe cancellation; running nodes check persisted cancellation cooperatively.

The UI exposes concise action summaries and evidence only. Internal reasoning, raw resume extraction, and arbitrary tool execution are not exposed.
