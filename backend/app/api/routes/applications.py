import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import require_active_user
from app.core.config import settings
from app.db.session import get_db
from app.models.application import ApplicationApproval, ApplicationDraft, ApplicationEvent, JobApplication
from app.models.candidate_profile import CandidateProfile
from app.models.job import Job
from app.models.match import CandidateJobMatch
from app.models.resume import Resume, ResumeParseResult
from app.models.user import User
from app.schemas.application import ApplicationCreate, ApplicationUpdate, DraftUpdate, StatusUpdate, ApplicationRead, ApplicationPage, ApplicationEventRead, ReviewRead, SubmitRead
from app.services.application_adapters import adapter_for
from app.services.notifications import create_notification
from app.services.application_lifecycle import TRANSITIONS, fingerprint, transition

router = APIRouter(prefix="/applications", tags=["applications"])

def _not_found():
    return HTTPException(status_code=404, detail="Application not found")

async def _owned(db: AsyncSession, application_id: uuid.UUID, user: User, lock=False):
    q = select(JobApplication).where(JobApplication.id == application_id, JobApplication.deleted_at.is_(None))
    if user.role != "admin": q = q.where(JobApplication.user_id == user.id)
    if lock: q = q.with_for_update()
    app = (await db.execute(q)).scalar_one_or_none()
    if app is None: raise _not_found()
    return app

async def _job(db, app):
    job = await db.get(Job, app.job_id)
    if job is None: raise HTTPException(409, "The linked job is no longer available")
    return job

async def _latest(db, app):
    return (await db.execute(select(ApplicationDraft).where(ApplicationDraft.application_id == app.id).order_by(ApplicationDraft.version.desc()).limit(1))).scalar_one_or_none()

async def _read(db, app):
    draft = await _latest(db, app)
    job = await _job(db, app)
    result = ApplicationRead.model_validate(app)
    from app.schemas.application import ApplicationDraftRead, ApplicationJobRead
    result.latest_draft = ApplicationDraftRead.model_validate(draft) if draft else None
    result.job = ApplicationJobRead.model_validate(job)
    return result

def _event(db, app, user, event_type, description, old=None, new=None, evidence=None):
    db.add(ApplicationEvent(application_id=app.id, event_type=event_type, previous_status=old, new_status=new,
        description=description, actor_user_id=user.id if user else None, evidence=evidence or {}))

async def _invalidate(db, app, user):
    approvals = await db.execute(select(ApplicationApproval).where(ApplicationApproval.application_id == app.id, ApplicationApproval.status.in_(["PENDING", "APPROVED"])) .with_for_update())
    for approval in approvals.scalars().all(): approval.status = "INVALIDATED"

async def _require_resume(db, user, resume_id):
    if resume_id is None: return None
    resume = (await db.execute(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id))).scalar_one_or_none()
    if resume is None: raise HTTPException(404, "Selected resume not found")
    if resume.processing_status != "completed": raise HTTPException(409, "Selected resume has not finished processing")
    return resume

@router.post("", response_model=ApplicationRead, status_code=status.HTTP_201_CREATED)
async def create_application(payload: ApplicationCreate, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can create applications")
    try:
        job = await db.get(Job, payload.job_id)
        if job is None: raise HTTPException(404, "Job not found")
        if job.status.lower() != "open": raise HTTPException(409, "Job is not open for applications")
        existing = (await db.execute(select(JobApplication.id).where(
            JobApplication.user_id == user.id, JobApplication.job_id == job.id, JobApplication.deleted_at.is_(None)
        ).limit(1))).scalar_one_or_none()
        if existing is not None and not payload.allow_duplicate:
            raise HTTPException(409, "An active application for this job already exists; set allow_duplicate explicitly to create another")
        resume = await _require_resume(db, user, payload.selected_resume_id)
        url = job.application_url or job.source_url
        parsed = urlparse(url or "")
        if parsed.scheme not in {"https", "http"} or not parsed.netloc: url = None
        app = JobApplication(user_id=user.id, job_id=job.id, selected_resume_id=resume.id if resume else None,
            application_url=url, notes=payload.notes, duplicate_allowed=payload.allow_duplicate,
            application_source="manual", status="SAVED")
        db.add(app); await db.flush()
        _event(db, app, user, "created", "Application saved for tracking.", new="SAVED")
        await db.commit(); await db.refresh(app)
        return await _read(db, app)
    except HTTPException: await db.rollback(); raise
    except IntegrityError:
        await db.rollback(); raise HTTPException(409, "An active application for this job already exists") from None
    except SQLAlchemyError as exc:
        await db.rollback(); raise HTTPException(503, "Application service is temporarily unavailable") from exc

@router.get("", response_model=ApplicationPage)
async def list_applications(status_filter: str | None = Query(None, alias="status"), db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    q = select(JobApplication).where(JobApplication.deleted_at.is_(None))
    if user.role != "admin": q = q.where(JobApplication.user_id == user.id)
    if status_filter:
        if status_filter not in TRANSITIONS: raise HTTPException(422, "Unsupported application status")
        q = q.where(JobApplication.status == status_filter)
    try:
        apps = list((await db.execute(q.order_by(JobApplication.updated_at.desc()))).scalars().all())
        return ApplicationPage(items=[await _read(db, a) for a in apps], total=len(apps))
    except SQLAlchemyError as exc: raise HTTPException(503, "Application list is temporarily unavailable") from exc

@router.get("/{application_id}", response_model=ApplicationRead)
async def get_application(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try: return await _read(db, await _owned(db, application_id, user))
    except HTTPException: raise
    except SQLAlchemyError as exc: raise HTTPException(503, "Application is temporarily unavailable") from exc

@router.put("/{application_id}", response_model=ApplicationRead)
async def update_application(application_id: uuid.UUID, payload: ApplicationUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can edit application details")
    try:
        app = await _owned(db, application_id, user, True)
        if app.status not in {"SAVED", "DRAFT", "PENDING_REVIEW", "APPROVED"}: raise HTTPException(409, "Application details cannot be edited in this status")
        if payload.selected_resume_id is not None:
            await _require_resume(db, user, payload.selected_resume_id)
        changed = app.selected_resume_id != payload.selected_resume_id or app.notes != payload.notes
        app.selected_resume_id = payload.selected_resume_id; app.notes = payload.notes
        if changed:
            await _invalidate(db, app, user)
            if app.status in {"PENDING_REVIEW", "APPROVED"}:
                old = app.status; app.status = "DRAFT"; _event(db, app, user, "approval_invalidated", "Application details changed; prior approval was invalidated.", old, "DRAFT")
        await db.commit(); await db.refresh(app); return await _read(db, app)
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Application could not be updated") from exc

@router.delete("/{application_id}", status_code=204)
async def delete_application(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can remove applications")
    try:
        app = await _owned(db, application_id, user, True)
        if app.status == "SUBMITTED": raise HTTPException(409, "Submitted applications cannot be deleted")
        app.deleted_at = datetime.now(timezone.utc)
        _event(db, app, user, "deleted", "Application removed from the active tracking list.", app.status, app.status)
        await db.commit(); return None
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Application could not be removed") from exc

@router.post("/{application_id}/draft", response_model=ApplicationRead, status_code=201)
async def prepare_draft(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can prepare drafts")
    try:
        app = await _owned(db, application_id, user, True)
        if app.status not in {"SAVED", "DRAFT"}: raise HTTPException(409, "A draft cannot be prepared in this status")
        profile = (await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == user.id))).scalar_one_or_none()
        answers = {"email": {"value": user.email, "source": "account", "confirmed": True}, "full_name": {"value": user.full_name, "source": "account", "confirmed": True}}
        if profile:
            for field in ("degree", "branch", "university", "graduation_year", "cgpa", "summary", "location", "skills", "projects", "internships", "work_experience", "certifications", "experience_years"):
                value = getattr(profile, field)
                if value is not None: answers[field] = {"value": jsonable_encoder(value), "source": "candidate_profile", "confirmed": True}
        if app.selected_resume_id:
            parse = (await db.execute(select(ResumeParseResult).where(ResumeParseResult.resume_id == app.selected_resume_id, ResumeParseResult.confirmed_at.is_not(None)).order_by(ResumeParseResult.created_at.desc()).limit(1))).scalar_one_or_none()
            if parse and parse.confirmed_data:
                for field, value in parse.confirmed_data.items(): answers.setdefault(field, {"value": value, "source": "confirmed_resume", "confirmed": True})
        facts = []
        for key, label in (("degree", "education"), ("skills", "skills"), ("work_experience", "work experience"), ("projects", "projects")):
            value = answers.get(key, {}).get("value")
            if value:
                rendered = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
                facts.append(f"{label.title()}: {rendered}")
        job = await _job(db, app)
        cover_letter = (f"Dear Hiring Team,\n\nI am interested in the {job.title} opportunity at {job.organization}.\n\n" +
            ("My candidate-confirmed information includes:\n" + "\n".join(facts) + "\n\n" if facts else "") +
            "I would welcome the opportunity to discuss my application.\n\nSincerely,\n" + user.full_name)
        answers["cover_letter"] = {"value": cover_letter, "source": "deterministic_template", "confirmed": False}
        prev = await _latest(db, app); draft = ApplicationDraft(application_id=app.id, version=(prev.version + 1 if prev else 1), answers=answers, cover_letter=cover_letter, validation_status="NEEDS_REVIEW")
        db.add(draft)
        if app.status == "SAVED": app.status = "DRAFT"
        _event(db, app, user, "draft_prepared", "Structured draft prepared from account, candidate profile, and confirmed resume data only.", "SAVED" if app.status == "DRAFT" else app.status, app.status)
        await db.commit(); await db.refresh(app); return await _read(db, app)
    except HTTPException: await db.rollback(); raise
    except IntegrityError: await db.rollback(); raise HTTPException(409, "Draft could not be prepared") from None
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Draft preparation is temporarily unavailable") from exc

@router.put("/{application_id}/draft", response_model=ApplicationRead)
async def edit_draft(application_id: uuid.UUID, payload: DraftUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can edit drafts")
    try:
        app = await _owned(db, application_id, user, True)
        draft = await _latest(db, app)
        if draft is None: raise HTTPException(409, "Prepare a draft before editing")
        if app.status not in {"DRAFT", "PENDING_REVIEW", "APPROVED"}: raise HTTPException(409, "Draft cannot be edited in this status")
        prior_answers = draft.answers or {}
        normalized_answers = {}
        for key, submitted in payload.answers.items():
            value = submitted.get("value") if isinstance(submitted, dict) and "value" in submitted else submitted
            prior = prior_answers.get(key)
            if isinstance(prior, dict) and prior.get("value") == value:
                normalized_answers[key] = prior
            else:
                normalized_answers[key] = {"value": value, "source": "candidate_edit", "confirmed": False}
        if payload.cover_letter is not None:
            prior_letter = prior_answers.get("cover_letter")
            if not isinstance(prior_letter, dict) or prior_letter.get("value") != payload.cover_letter:
                normalized_answers["cover_letter"] = {"value": payload.cover_letter, "source": "candidate_edit", "confirmed": False}
        draft.answers = normalized_answers; draft.cover_letter = payload.cover_letter; draft.validation_status = "NEEDS_REVIEW"
        await _invalidate(db, app, user)
        if app.status in {"PENDING_REVIEW", "APPROVED"}:
            old = app.status; app.status = "DRAFT"; _event(db, app, user, "approval_invalidated", "Draft changed; prior approval was invalidated.", old, "DRAFT")
        _event(db, app, user, "draft_edited", "Candidate edited the structured application draft.", app.status, app.status)
        await db.commit(); await db.refresh(app); return await _read(db, app)
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Draft could not be updated") from exc

@router.post("/{application_id}/review", response_model=ReviewRead)
async def request_review(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can request review")
    try:
        app = await _owned(db, application_id, user, True); draft = await _latest(db, app); job = await _job(db, app)
        if draft is None: raise HTTPException(409, "Prepare a draft before requesting review")
        if app.status not in {"DRAFT", "PENDING_REVIEW"}: raise HTTPException(409, "Application cannot enter review in this status")
        # Ensure every proposed answer retains source provenance, including candidate edits.
        if any(not isinstance(v, dict) or "source" not in v or "value" not in v for v in draft.answers.values()): raise HTTPException(422, "Every answer must include value and source provenance")
        fp = fingerprint(app, draft, job); now = datetime.now(timezone.utc)
        approval = ApplicationApproval(application_id=app.id, draft_id=draft.id, user_id=user.id, payload_fingerprint=fp, expires_at=now + timedelta(minutes=settings.APPLICATION_APPROVAL_TTL_MINUTES))
        db.add(approval)
        if app.status != "PENDING_REVIEW":
            old = app.status; app.status = "PENDING_REVIEW"; _event(db, app, user, "review_requested", "Exact draft payload submitted for candidate approval.", old, app.status, {"fingerprint": fp, "approval_id": str(approval.id)})
        await create_notification(db, user_id=user.id, category="approval_request", title="Application draft needs your approval",
            message=f"Review the exact draft for {job.title} before using the official portal.",
            dedupe_key=f"application-approval:{approval.id}", entity_type="application", entity_id=app.id, priority="high")
        await db.commit(); await db.refresh(approval)
        return ReviewRead(approval_id=approval.id, payload_fingerprint=fp, expires_at=approval.expires_at)
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Review request could not be recorded") from exc

@router.post("/{application_id}/approve", response_model=ApplicationRead)
async def approve(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only the candidate can approve this application")
    try:
        app = await _owned(db, application_id, user, True); draft = await _latest(db, app); job = await _job(db, app)
        if app.status != "PENDING_REVIEW" or draft is None: raise HTTPException(409, "Application has no pending review")
        approval = (await db.execute(select(ApplicationApproval).where(ApplicationApproval.application_id == app.id, ApplicationApproval.user_id == user.id, ApplicationApproval.status == "PENDING").order_by(ApplicationApproval.created_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
        if approval is None: raise HTTPException(409, "No pending approval request")
        now = datetime.now(timezone.utc)
        if approval.expires_at <= now:
            approval.status = "EXPIRED"; _event(db, app, user, "approval_expired", "Candidate approval window expired before a decision was recorded.", app.status, app.status, {"approval_id": str(approval.id)})
            await db.commit(); raise HTTPException(409, "Approval request expired; request a new review")
        if approval.payload_fingerprint != fingerprint(app, draft, job):
            approval.status = "INVALIDATED"; _event(db, app, user, "approval_invalidated", "Application payload no longer matches the reviewed version.", app.status, app.status, {"approval_id": str(approval.id)})
            await db.commit(); raise HTTPException(409, "Application changed after review; request a new review")
        approval.status = "APPROVED"; approval.decided_at = now; old = app.status; app.status = "APPROVED"
        _event(db, app, user, "approved", "Candidate explicitly approved the exact reviewed application payload.", old, app.status, {"fingerprint": approval.payload_fingerprint, "approval_id": str(approval.id)})
        await create_notification(db, user_id=user.id, category="application_update", title="Application draft approved",
            message=f"Your draft for {job.title} was approved. Continue on the official portal when ready.",
            dedupe_key=f"application-approved:{approval.id}", entity_type="application", entity_id=app.id, priority="normal")
        await db.commit(); await db.refresh(app); return await _read(db, app)
    except HTTPException: raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Approval could not be recorded") from exc

@router.post("/{application_id}/submit", response_model=SubmitRead)
async def submit(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if user.role != "candidate": raise HTTPException(403, "Only candidates can submit applications")
    try:
        app = await _owned(db, application_id, user, True); job = await _job(db, app); draft = await _latest(db, app)
        if app.status != "APPROVED" or draft is None: raise HTTPException(409, "Application must be reviewed and approved before handoff")
        required_fields = job.source_metadata.get("required_application_fields", []) if isinstance(job.source_metadata, dict) else []
        if not isinstance(required_fields, list): raise HTTPException(409, "Job application field requirements need manual review")
        missing_fields = [field for field in required_fields if not isinstance(field, str) or not (draft.answers.get(field, {}).get("value") if isinstance(draft.answers.get(field), dict) else draft.answers.get(field))]
        if missing_fields: raise HTTPException(409, "Draft is missing required application fields: " + ", ".join(str(field) for field in missing_fields[:20]))
        required_documents = job.source_metadata.get("required_documents", []) if isinstance(job.source_metadata, dict) else []
        if not isinstance(required_documents, list): raise HTTPException(409, "Job document requirements need manual review")
        unsupported_documents = [item for item in required_documents if item != "resume"]
        if unsupported_documents: raise HTTPException(409, "This job requires documents that JobPilot cannot validate; complete the process manually on the official portal")
        if "resume" in required_documents and await _require_resume(db, user, app.selected_resume_id) is None:
            raise HTTPException(409, "A candidate-owned resume is required for this application")
        if draft.validation_status in {"PREPARING", "INVALID"}: raise HTTPException(409, "Draft validation must complete before submission handoff")
        now = datetime.now(timezone.utc)
        if job.status.lower() != "open": raise HTTPException(409, "Job is no longer open")
        if job.application_deadline and job.application_deadline <= now: raise HTTPException(409, "Application deadline has passed")
        match = (await db.execute(select(CandidateJobMatch).where(CandidateJobMatch.user_id == user.id, CandidateJobMatch.job_id == job.id))).scalar_one_or_none()
        if match is None or match.eligibility_status != "ELIGIBLE": raise HTTPException(409, "Current eligibility must be ELIGIBLE before submission handoff")
        approval = (await db.execute(select(ApplicationApproval).where(ApplicationApproval.application_id == app.id, ApplicationApproval.user_id == user.id, ApplicationApproval.status == "APPROVED").order_by(ApplicationApproval.decided_at.desc()).limit(1).with_for_update())).scalar_one_or_none()
        if approval is None: raise HTTPException(409, "Application approval is missing or expired")
        if approval.expires_at <= now:
            approval.status = "EXPIRED"; _event(db, app, user, "approval_expired", "Approval expired before manual portal handoff.", app.status, app.status, {"approval_id": str(approval.id)})
            await db.commit(); raise HTTPException(409, "Application approval is missing or expired")
        if approval.payload_fingerprint != fingerprint(app, draft, job):
            approval.status = "INVALIDATED"; _event(db, app, user, "approval_invalidated", "Application payload no longer matches the approved version.", app.status, app.status, {"approval_id": str(approval.id)})
            await db.commit(); raise HTTPException(409, "Application changed after approval; review it again")
        url = job.application_url or job.source_url
        parsed = urlparse(url or "")
        if parsed.scheme not in {"https", "http"} or not parsed.netloc: raise HTTPException(409, "Official application URL is unavailable")
        # Manual adapter yields a handoff only; it never reports portal submission.
        handoff = adapter_for(app.application_source).manual_handoff(url, approval.payload_fingerprint)
        _event(db, app, user, "manual_handoff", "Candidate may continue on the official portal; no submission was performed or confirmed.", app.status, app.status, {"url": handoff.official_url, "submission_confirmed": handoff.submission_confirmed, "fingerprint": approval.payload_fingerprint})
        await db.commit()
        return SubmitRead(status=app.status, official_application_url=handoff.official_url, submission_confirmed=handoff.submission_confirmed, message=handoff.message)
    except HTTPException: raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Submission handoff could not be prepared") from exc

@router.post("/{application_id}/status", response_model=ApplicationRead)
async def update_status(application_id: uuid.UUID, payload: StatusUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    if payload.status == "SUBMITTED": raise HTTPException(409, "SUBMITTED requires confirmed evidence from a supported application adapter")
    if payload.status not in {"WITHDRAWN", "UNDER_REVIEW", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "EXPIRED"}: raise HTTPException(403, "This status can only be set by the application lifecycle")
    if user.role == "admin" and payload.status not in {"UNDER_REVIEW", "ASSESSMENT", "INTERVIEW", "OFFER", "REJECTED", "EXPIRED"}: raise HTTPException(403, "Insufficient permissions for this status")
    if user.role == "candidate" and payload.status != "WITHDRAWN": raise HTTPException(403, "Candidates may only withdraw an application")
    try:
        app = await _owned(db, application_id, user, True)
        if payload.status == "WITHDRAWN" and app.user_id != user.id: raise HTTPException(403, "Candidates may withdraw only their own applications")
        old = transition(app, payload.status, user.id, "Application status updated", payload.evidence)
        _event(db, app, user, "status_changed", "Application status changed with recorded evidence.", old, app.status, payload.evidence)
        await create_notification(db, user_id=app.user_id, category="application_update", title=f"Application status: {app.status.replace('_', ' ').title()}",
            message=f"Your application status changed from {old.replace('_', ' ').title()} to {app.status.replace('_', ' ').title()}.",
            dedupe_key=f"application-status:{app.id}:{app.updated_at.isoformat()}:{app.status}", entity_type="application", entity_id=app.id, priority="normal")
        await db.commit(); await db.refresh(app); return await _read(db, app)
    except ValueError as exc: await db.rollback(); raise HTTPException(409, str(exc)) from None
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Application status could not be updated") from exc

@router.get("/{application_id}/history", response_model=list[ApplicationEventRead])
async def history(application_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        app = await _owned(db, application_id, user)
        return list((await db.execute(select(ApplicationEvent).where(ApplicationEvent.application_id == app.id).order_by(ApplicationEvent.created_at.asc()))).scalars().all())
    except HTTPException: raise
    except SQLAlchemyError as exc: raise HTTPException(503, "Application history is temporarily unavailable") from exc
