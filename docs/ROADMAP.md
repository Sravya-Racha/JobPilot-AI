# JobPilot AI implementation roadmap

## Phase 1 — Candidate profile foundation
- [x] FastAPI, asynchronous SQLAlchemy, PostgreSQL/pgvector, versioned routes, and Compose foundation
- [x] Candidate profile model, validation schemas, CRUD API, ownership checks, and tests
- [x] Alembic migration chain and health endpoints

## Phase 2 — Authentication and authorization
- [x] User and refresh-session models, normalized unique email, and migrations
- [x] Argon2id password hashing, JWT access tokens, hashed rotating refresh tokens, and logout revocation
- [x] Candidate/admin role dependencies and owner-scoped profile access
- [x] Next.js registration, login, in-memory access state, refresh-cookie flow, and logout

## Phase 3 — Resume management and intelligent parsing
- [x] Private PDF/DOCX uploads with generated storage keys, type/size checks, and archive limits
- [x] Asynchronous extraction and user-scoped resume APIs
- [x] Review and explicit confirmation of extracted profile data
- [ ] Malware scanning and shared durable object storage remain deployment requirements

## Phase 4 — Dual job discovery
- [x] Greenhouse and Lever public ATS adapters and configurable JSON feeds
- [x] Configurable government JSON feed ingestion and evidence-backed recruitment fields
- [x] Source management, history, pagination, Celery discovery tasks, and dashboards
- [ ] Automated official-source verification and recruitment PDF/OCR ingestion remain future work

## Phase 5 — Eligibility and intelligent matching
- [x] Candidate-confirmed profile/resume facts and deterministic eligibility evaluation
- [x] Evidence-backed review states for unknown or unsupported criteria
- [x] Configurable match scoring, persistence, feedback, candidate-scoped APIs, and UI
- [ ] Semantic embedding ranking remains future work

## Phase 6 — LangGraph multi-agent orchestration
- [x] Typed workflow graph with constrained tools and deterministic fallback when Ollama is unavailable
- [x] PostgreSQL checkpoints, Celery execution, retries, cancellation, and idempotency
- [x] User-scoped workflow history and explicit approvals for profile/resume proposals and application preparation
- [x] No automatic external application submission

## Phase 7 — Application tracking and management
- [x] User-scoped application records, lifecycle events, drafts, history, and reminders
- [x] Explicit review/approval states and no external application-submission integration

## Phase 8 — Notifications and WhatsApp
- [x] In-app notifications, preferences, unread state, history, and frontend center
- [x] Development log-only email and optional SMTP provider
- [x] Consent-gated WhatsApp Cloud API adapter, templates, opt-out, signed status webhook, retries, and Celery outbox
- [ ] Live email/WhatsApp delivery requires external configuration; WhatsApp additionally requires approved templates and user consent

## Phase 9 — Production hardening and release readiness
- [x] Browser security headers, exact HTTPS production CORS validation, and liveness/readiness probes
- [x] Private Compose database/Redis network, non-root images, and production-mode frontend
- [x] Feed URL checks, dependency audit, Compose validation, backend/PostgreSQL tests, and migration drift checks
- [x] Security, deployment, operations, and testing documentation
- [ ] Distributed API rate limiting, structured metrics/tracing, and alert integration
- [ ] Malware scanning and shared durable resume object storage before multi-replica hosting
- [ ] CI security/dependency/image scanning and repeatable integration pipeline
- [ ] AWS infrastructure, backup restore drills, and production rollout/rollback

## Release boundary

The implementation is locally validated; it is not deployed to AWS or production. Ollama, SMTP, WhatsApp, and job sources are usable only when configured. No real email/WhatsApp delivery or external application submission is claimed by the repository. See `SECURITY.md`, `DEPLOYMENT.md`, `OPERATIONS_RUNBOOK.md`, and `TESTING.md` for release gates.
