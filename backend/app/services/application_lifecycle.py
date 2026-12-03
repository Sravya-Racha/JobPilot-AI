import hashlib
import json
from datetime import datetime, timezone

TRANSITIONS = {
    "SAVED": {"DRAFT", "WITHDRAWN", "EXPIRED"},
    "DRAFT": {"PENDING_REVIEW", "WITHDRAWN", "EXPIRED"},
    "PENDING_REVIEW": {"DRAFT", "APPROVED", "WITHDRAWN", "EXPIRED"},
    "APPROVED": {"DRAFT", "WITHDRAWN", "EXPIRED"},
    "SUBMITTED": {"UNDER_REVIEW", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"},
    "UNDER_REVIEW": {"ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN", "EXPIRED"},
    "ASSESSMENT": {"UNDER_REVIEW", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN", "EXPIRED"},
    "INTERVIEW": {"UNDER_REVIEW", "ASSESSMENT", "OFFER", "REJECTED", "WITHDRAWN"},
    "OFFER": {"WITHDRAWN"}, "REJECTED": set(), "WITHDRAWN": set(), "EXPIRED": set(),
}

def fingerprint(application, draft, job) -> str:
    payload = {"application_id": str(application.id), "user_id": str(application.user_id), "job_id": str(application.job_id),
        "resume_id": str(application.selected_resume_id) if application.selected_resume_id else None,
        "application_url": application.application_url, "job_url": job.application_url or job.source_url,
        "draft_id": str(draft.id), "draft_version": draft.version, "answers": draft.answers,
        "cover_letter": draft.cover_letter, "resume_reference": draft.customized_resume_reference}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()

def transition(application, target: str, actor_id, description: str, evidence=None):
    if target not in TRANSITIONS.get(application.status, set()):
        raise ValueError(f"Cannot transition application from {application.status} to {target}")
    old = application.status
    application.status = target
    application.updated_at = datetime.now(timezone.utc)
    return old
