# JobPilot AI implementation roadmap

## Phase 1 — Foundation
- [x] Monorepo structure
- [x] FastAPI app and versioned health endpoint
- [x] Next.js dashboard shell
- [x] PostgreSQL/pgvector, Redis and worker Compose services
- [x] Initial candidate profile model and API
- [ ] Alembic revision and migration validation
- [ ] Authentication and authorization
- [ ] CI and full integration tests

## Phase 2 — Candidate and resume intelligence
- Candidate profile completion
- PDF/DOCX resume ingestion
- Ollama model health and generation abstraction
- LangGraph state/checkpoint foundation

## Phase 3 — Government recruitment ingestion
- WhatsApp Cloud API webhook
- Official source verification
- PDF extraction/OCR
- Structured recruitment extraction

## Phase 4 — Eligibility and government dashboard
- Deterministic eligibility rules
- Evidence and page references
- `NEEDS_VERIFICATION` handling
- Government job views

## Phase 5 — Technology job intelligence
- Approved public sources and feeds
- Career page monitoring
- Job extraction and employer verification
- Deduplication and matching

## Phase 6–9
- Resume optimization and versioning
- Application preparation with mandatory approval gates
- Deadline monitoring and notifications
- Security, observability and AWS deployment
