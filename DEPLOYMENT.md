# Deployment guide

## Deployment status

`docker-compose.yml` is a convenient local stack, not a complete public production topology. It uses local PostgreSQL/Redis containers and `.env`, and keeps their ports private to the Compose network. Do not expose this Compose stack directly to the internet. The backend and frontend images build and run as non-root users; the frontend uses Next.js production mode.

## Configuration

Provision secrets outside the repository. Configure `APP_ENV=production`, `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `CORS_ORIGINS` (exact browser origins), `AUTH_COOKIE_SECURE=true`, `LLM_PROVIDER=ollama`, and the reachable `OLLAMA_BASE_URL`/`OLLAMA_MODEL`. Add SMTP or WhatsApp settings only when explicitly configured. Keep the refresh cookie HttpOnly and serve the application over HTTPS. Never put secret values in frontend `NEXT_PUBLIC_*` variables.

## AWS deployment outline

1. Build backend and frontend images in CI; scan dependencies and images, tag immutable image digests, and publish to a private ECR repository.
2. Run the API, Celery worker, and one Celery beat scheduler as separate ECS services/tasks (or equivalent). Put them in private subnets. Put an ALB/WAF in front of the API and frontend; enforce TLS and rate limits.
3. Use RDS PostgreSQL with the required pgvector extension and automated backups, plus private ElastiCache Redis. Apply least-privilege security groups and TLS where supported.
4. Store API/database/provider secrets in Secrets Manager and grant task roles only required secret access. Do not inject secrets into the frontend build.
5. Provide private durable resume storage (for example, a dedicated encrypted S3 bucket with narrowly scoped IAM, lifecycle rules and malware scanning). The current application uses local filesystem storage; an S3 adapter is not implemented, so production multi-replica resume storage requires that implementation first.
6. Run Alembic as a one-off release task after backup and before new application tasks. Do not have every API replica migrate at startup. Confirm the migration head and perform a smoke test before shifting traffic.
7. Configure Ollama on a private reachable host/service or keep agent LLM workflows disabled until available. There is no silent paid provider fallback.
8. Configure centralized logs, metrics/alarms, database restore procedures, worker concurrency, queue alarms, and an incident contact/runbook before production traffic.

## Release checklist

- [ ] Production secrets set in secret manager; no local placeholder values.
- [ ] TLS, exact CORS origins, secure cookie and trusted proxy behavior verified.
- [ ] Database backup completed and restore tested; resume storage is durable and private.
- [ ] Alembic upgrade reviewed and run once; application health and core flows smoke-tested.
- [ ] API, worker, and scheduler have health/restart/scale policies; exactly one beat scheduler is active.
- [ ] Ollama is reachable or LLM-dependent features are operationally disabled.
- [ ] Email/WhatsApp providers are configured and tested in non-production; WhatsApp has consent and approved templates.
- [ ] Monitoring, alert routing, log retention, incident response and rollback plan verified.
- [ ] Human approval remains required; no automated application submission is enabled.
