# Security

## Current controls

- Passwords are Argon2id hashes; login failures use a generic response.
- Access tokens are short-lived signed JWTs. Refresh credentials are random opaque values, stored as SHA-256 hashes, rotated, and revocable by token family.
- Resume uploads use generated storage keys in private storage, are size/signature checked, and DOCX archives have expansion limits. Download and parse APIs are user scoped.
- Candidate records, workflows, applications, and notifications are scoped to the authenticated user. Admin-only operations check the admin role explicitly.
- External job feeds require HTTPS, redirects are disabled, and robots policy is checked. Public feed adapters are allowlisted.
- Configured feed URLs reject embedded credentials, private IP literals, and common local/internal hostnames.
- LLM workflows have a fixed tool allowlist, validated structured outputs, deterministic fallback and no application submission capability.
- WhatsApp delivery requires consent and configured provider credentials/templates. No credentials means the provider is disabled.
- API responses include baseline browser security headers; production responses add HSTS. Liveness and readiness probes are separated.

## Production requirements

1. Generate a unique `SECRET_KEY` (at least 32 random bytes) and provide credentials through an external secret manager. Never build secrets into an image or commit them.
2. Set `APP_ENV=production`, exact HTTPS `CORS_ORIGINS`, and a TLS-only public ingress. Ensure `AUTH_COOKIE_SECURE=true` when terminating TLS before the application.
3. Use managed/private PostgreSQL and Redis with TLS, network restrictions, authentication, backups and restore drills. Do not expose database/Redis listener ports publicly.
4. Give the application and worker least-privilege database/service access. Restrict admin account creation to trusted operational procedures; public registration always creates candidates.
5. Restrict and scan resume storage, encrypt persistent storage and backups, set retention, and control access to personally identifiable information. Current local storage is not malware-scanned and is not an object-storage implementation.
6. Configure rate limiting at ingress for registration, login, refresh, upload, webhook, and public APIs. An application-level distributed rate limiter is not currently implemented.
7. Configure log collection with access controls and retention. Avoid logging tokens, passwords, resume content, provider secrets, or sensitive notification bodies. Alert on repeated auth failures, provider failures, queue lag, and database errors.
8. Treat job feeds, resumes, extracted text and agent inputs as untrusted. Review third-party feed terms and validate all configured source URLs.
9. Set WhatsApp consent and approved provider templates before activation. Validate webhook signatures and use provider callbacks as the source of delivery confirmation.
10. Rotate secrets, revoke refresh sessions after suspected compromise, and review admin access periodically. Existing access JWTs remain valid until their short expiration; immediate access-token revocation is not implemented.

The feed URL guard does not pin DNS answers or block public-looking names that resolve to private addresses. Restrict configurable feeds to reviewed allowlisted domains at the network egress layer until DNS-aware destination enforcement is implemented.

## Reporting

Do not include credentials, access/refresh tokens, resume files, or private user data in issue reports. Report the affected endpoint, timestamp, and sanitized request identifiers. Rotate exposed credentials immediately.
