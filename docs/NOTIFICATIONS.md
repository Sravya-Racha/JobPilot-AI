# Notifications and WhatsApp setup

Notifications are written to PostgreSQL before dispatch. The unique `(user_id, dedupe_key)` constraint prevents duplicate event records; the unique `(notification_id, channel)` constraint prevents duplicate channel rows. Celery drains queued deliveries and records provider references and status. Delivery is at-least-once around provider/database failures; provider idempotency support is not assumed.

## Email

`EMAIL_BACKEND` defaults to `log`. In this mode the worker logs the destination, subject, and body and marks the delivery `skipped` with a development-only note; it does not send email. Configure `EMAIL_BACKEND=smtp`, `SMTP_HOST`, and optionally `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS`, and `EMAIL_FROM` to enable SMTP delivery. Keep credentials in the deployment secret store or environment. Account creation enqueues a welcome message; this message is not an email verification link. Job, application, and reminder events use the same provider interface.

## WhatsApp Cloud API

WhatsApp remains disabled unless `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, and `WHATSAPP_TEMPLATE_NAME` are configured. Optionally set `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANGUAGE`, `WHATSAPP_APP_SECRET`, and `WHATSAPP_WEBHOOK_VERIFY_TOKEN`. The selected template must already be approved in the Meta business account and must accept two body text parameters: notification title and message. JobPilot does not create or claim template approval.

Users must opt in through the authenticated API using an E.164 phone number and explicit `consent: true`; opt-out revokes consent and removes the stored number. Do not put access tokens in frontend configuration. Configure Meta's delivery webhook to `POST /api/v1/notifications/webhooks/whatsapp`; requests are verified using `X-Hub-Signature-256` and `WHATSAPP_APP_SECRET`. The GET verification handshake uses `WHATSAPP_WEBHOOK_VERIFY_TOKEN`.

## Preferences and schedules

Preferences are stored per user. Category preferences default to enabled unless a category is explicitly set to `false`. Quiet hours use the user's IANA timezone and apply to non-urgent outbound notifications. The Celery beat process dispatches the outbox every `NOTIFICATION_DISPATCH_INTERVAL_SECONDS`, generates due reminders, and removes expired notifications. Application reminders reuse Phase 7's `application_reminders` rows. Government deadlines and examination dates are drawn from discovered job records and matched candidates.

## API

- `GET /api/v1/notifications?page=1&page_size=20&unread_only=false`
- `GET /api/v1/notifications/unread-count`
- `POST /api/v1/notifications/{notification_id}/read`
- `POST /api/v1/notifications/read-all`
- `GET` / `PUT /api/v1/notifications/preferences`
- `POST /api/v1/notifications/whatsapp/opt-in` with `{ "phone_number": "+14155552671", "consent": true }`
- `POST /api/v1/notifications/whatsapp/opt-out`
- `GET` / `POST /api/v1/notifications/webhooks/whatsapp`
