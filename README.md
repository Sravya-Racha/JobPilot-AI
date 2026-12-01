# JobPilot AI

Discover opportunities. Verify eligibility. Prepare applications. Never miss a deadline.

JobPilot AI is an autonomous job-intelligence platform with separate government-recruitment and technology-job discovery workflows, shared candidate intelligence, evidence-backed eligibility, resume management, deadline tracking, and human-approved application preparation.

## Technology stack
- Frontend: Next.js, TypeScript, Tailwind CSS
- Backend: FastAPI, SQLAlchemy 2, Pydantic
- Orchestration: LangGraph
- Database: PostgreSQL + pgvector
- Background jobs: Redis + Celery
- Browser automation: Playwright (for permitted workflows)
- Local LLM: Ollama (`qwen3:8b` by default); no silent paid API fallback
- Deployment: Docker Compose locally, AWS later

## Current status
Phase 1 repository foundation is being added. The initial milestone covers the service skeleton, local infrastructure, health checks, candidate profile API, and dashboard shell. Features will be delivered incrementally and tested before being marked complete.

## Local setup
1. Copy `.env.example` to `.env` and change local secrets.
2. Install Docker Desktop / Docker Engine with Compose.
3. Run `docker compose up --build`.
4. Open the dashboard at http://localhost:3000 and API docs at http://localhost:8000/docs.

Ollama runs on the host by default. Install Ollama and pull the configured model before enabling LLM workflows.

## Safety and integrity
- External job pages, messages, and documents are untrusted input.
- Eligibility decisions must be evidence-backed; unknown requirements remain unknown and require verification.
- Never fabricate candidate qualifications, work history, or job requirements.
- Human approval is mandatory before application submission, payments, sensitive uploads, and legal declarations.
- Respect source terms, robots.txt, rate limits, and access controls.

See `docs/ARCHITECTURE.md` and `docs/ROADMAP.md` for design and delivery phases.