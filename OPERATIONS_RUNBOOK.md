# Operations runbook

## Health and startup

- `GET /api/v1/health/live` reports process liveness without dependency calls.
- `GET /api/v1/health/ready` returns 200 only when PostgreSQL and Redis respond; otherwise it returns 503 with sanitized dependency states.
- `GET /api/v1/health` is retained for compatibility and includes optional Ollama reachability.
- Apply migrations as a release step, then start API, worker and one scheduler. Confirm the scheduler is not duplicated.

## Common incidents

### Readiness is degraded

Check database and Redis service status, network policies, credentials, and connection saturation. Review sanitized API logs. Restore dependency connectivity before restarting API tasks; do not delete or recreate persistent volumes as a diagnostic step.

### Celery queue is growing

Check worker health, Redis availability, task failures and Ollama timeouts. Scale workers only within database/provider capacity. Keep one beat scheduler. Resume/retry idempotent tasks through existing task/API behavior; do not manually mark external deliveries successful.

### Resume processing is failing

Check storage free space/permissions and worker errors. Preserve original files and database rows while investigating. Resume data is private PII; do not copy it into logs or incident tickets. Local storage requires a durable volume and is not shared by default across replicas.

### Notification provider errors

Check provider status, sanitized configuration presence, consent/preferences, retry counts and provider references. The development email provider only logs and does not send. WhatsApp delivery requires user opt-in, credentials and configured template; a provider reference is not proof of delivery unless the callback confirms it.

### Suspected account compromise

Rotate `SECRET_KEY` through the secret manager (this invalidates existing access tokens), revoke refresh sessions for affected accounts, inspect access logs, and notify affected users according to policy. Rotate database/provider credentials if exposed.

## Backups and recovery

Back up PostgreSQL and resume object/filesystem storage together under documented retention. Regularly restore into an isolated environment and verify Alembic state and file/database references. Never test recovery by deleting production volumes.

## Logging and escalation

Correlate requests/tasks using platform request IDs when available. Current application logs are standard Python/Celery logs; structured trace IDs, metrics, and alert integration are not yet built in. Escalate sustained readiness failure, suspected data exposure, migration failure, or provider delivery anomalies to the service owner.
