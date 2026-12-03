"""Small, allowlisted adapters over existing JobPilot services."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.agents.runtime import workflow_session
from app.models.agent_workflow import AgentWorkflow
from app.models.candidate_profile import CandidateProfile
from app.models.job import Job
from app.models.match import CandidateJobMatch
from app.models.resume import Resume, ResumeParseResult
from app.schemas.agent import ProfileChangeProposal
from app.schemas.matching import ResumeConfirmedData
from app.services.match_persistence import evaluate_candidate_job, latest_confirmed_resume_data


class WorkflowCancelled(Exception):
    pass


async def ensure_not_cancelled(workflow_id: str) -> None:
    async with workflow_session() as db:
        workflow = await db.get(AgentWorkflow, uuid.UUID(workflow_id))
        if workflow is None or workflow.status == "cancelled":
            raise WorkflowCancelled


async def get_profile(user_id: str) -> dict[str, Any]:
    async with workflow_session() as db:
        profile = await db.scalar(select(CandidateProfile).where(CandidateProfile.user_id == uuid.UUID(user_id)))
        if profile is None:
            return {"available": False, "message": "No candidate profile has been created."}
        fields = (
            "full_name", "degree", "branch", "university", "graduation_year", "cgpa", "summary",
            "location", "skills", "projects", "internships", "work_experience", "certifications",
            "preferred_job_types", "preferred_locations", "experience_years", "nationality", "category",
        )
        return {"available": True, "profile": {key: getattr(profile, key, None) for key in fields}}


async def get_confirmed_resume(user_id: str) -> dict[str, Any]:
    async with workflow_session() as db:
        confirmed = await latest_confirmed_resume_data(db, uuid.UUID(user_id))
        if confirmed is None:
            return {"available": False, "message": "No candidate-confirmed resume information is available."}
        # Never expose raw parsed text or unconfirmed extraction output to the graph.
        return {"available": True, "confirmed_data": {key: value for key, value in confirmed.items() if not key.startswith("__")}}


async def search_discovered_jobs(user_id: str, job_ids: list[str]) -> dict[str, Any]:
    async with workflow_session() as db:
        query = (
            select(CandidateJobMatch, Job)
            .join(Job, Job.id == CandidateJobMatch.job_id)
            .where(CandidateJobMatch.user_id == uuid.UUID(user_id))
            .order_by(CandidateJobMatch.match_score.desc().nullslast(), CandidateJobMatch.evaluated_at.desc())
            .limit(10)
        )
        if job_ids:
            safe_ids = [uuid.UUID(value) for value in job_ids]
            query = query.where(Job.id.in_(safe_ids))
        rows = (await db.execute(query)).all()
        return {"jobs": [
            {"job_id": str(job.id), "title": job.title, "organization": job.organization,
             "location": job.location, "category": job.category, "application_url": job.application_url,
             "source_url": job.source_url, "eligibility_status": match.eligibility_status,
             "match_score": match.match_score, "matched_skills": match.matched_skills,
             "missing_skills": match.missing_skills, "explanations": match.explanations[:12]}
            for match, job in rows
        ], "source": "persisted candidate matches"}


async def trigger_discovery(user_id: str) -> dict[str, Any]:
    # The user scope is checked before this allowlisted enqueue operation. The
    # discovery service itself remains responsible for source/robots policies.
    from app.workers.discovery_tasks import discover_government, discover_technology
    try:
        technology = discover_technology.delay()
        government = discover_government.delay()
    except Exception as exc:
        raise RuntimeError("Discovery queue is unavailable") from exc
    return {"queued": True, "task_ids": [technology.id, government.id], "categories": ["technology", "government"]}

async def evaluate_jobs(user_id: str, job_ids: list[str]) -> dict[str, Any]:
    from app.services.match_persistence import build_match_response

    async with workflow_session() as db:
        if not job_ids:
            ids = list((await db.execute(
                select(Job.id).join(CandidateJobMatch, CandidateJobMatch.job_id == Job.id)
                .where(CandidateJobMatch.user_id == uuid.UUID(user_id))
                .order_by(Job.discovered_at.desc()).limit(10)
            )).scalars().all())
        else:
            ids = [uuid.UUID(value) for value in job_ids]
        results: list[dict[str, Any]] = []
        for job_id in ids:
            match, _changed = await evaluate_candidate_job(db, uuid.UUID(user_id), job_id)
            if match is not None:
                item = await build_match_response(db, match)
                results.append({"job_id": str(job_id), "eligibility_status": match.eligibility_status,
                                "match_score": match.match_score, "matched_skills": match.matched_skills,
                                "missing_skills": match.missing_skills,
                                "explanations": match.explanations[:12], "source_url": item.get("job", {}).get("source_url")})
        await db.commit()
        return {"evaluations": results, "evaluated_count": len(results)}


async def get_application_context(user_id: str, job_ids: list[str]) -> dict[str, Any]:
    if not job_ids:
        return {"available": False, "message": "Choose a job before preparing an application draft."}
    user_uuid = uuid.UUID(user_id)
    job_uuid = uuid.UUID(job_ids[0])
    async with workflow_session() as db:
        profile = await db.scalar(select(CandidateProfile).where(CandidateProfile.user_id == user_uuid))
        job = await db.scalar(select(Job).where(Job.id == job_uuid).options(selectinload(Job.source)))
        if profile is None or job is None:
            return {"available": False, "message": "A candidate profile and discovered job are required."}
        match = await db.scalar(select(CandidateJobMatch).where(CandidateJobMatch.user_id == user_uuid, CandidateJobMatch.job_id == job_uuid))
        return {
            "available": True,
            "candidate_name": profile.full_name,
            "candidate_summary": profile.summary,
            "candidate_skills": profile.skills or [],
            "job": {"id": str(job.id), "title": job.title, "organization": job.organization,
                    "application_url": job.application_url, "source_url": job.source_url,
                    "eligibility_status": match.eligibility_status if match else "NEEDS_REVIEW",
                    "match_score": match.match_score if match else None},
        }


async def application_draft(user_id: str, job_ids: list[str]) -> dict[str, Any]:
    context = await get_application_context(user_id, job_ids)
    if not context["available"]:
        return context
    job = context["job"]
    # A local draft only. It is never submitted or sent to a job board.
    body = f"Dear {job['organization']} hiring team,\n\nI am interested in the {job['title']} opportunity. {context['candidate_summary'] or 'My background and skills align with the role.'}\n\nRelevant skills: {', '.join(context['candidate_skills'][:12]) or 'Please see my candidate profile.'}\n\nSincerely,\n{context['candidate_name']}"
    return {"draft_type": "application_letter", "job": job, "draft": body,
            "notice": "Draft prepared for your review. No application was submitted."}


async def apply_approved_changes(user_id: str, profile_changes: dict[str, Any],
                                resume_changes: dict[str, Any]) -> dict[str, Any]:
    """Apply only allowlisted candidate-provided values after explicit approval."""
    user_uuid = uuid.UUID(user_id)
    async with workflow_session() as db:
        if profile_changes:
            proposed = ProfileChangeProposal.model_validate(profile_changes)
            profile = await db.scalar(select(CandidateProfile).where(CandidateProfile.user_id == user_uuid))
            if profile is None:
                return {"applied": False, "message": "Create a candidate profile before approving profile changes."}
            payload = proposed.model_dump(mode="python", exclude_unset=True)
            from app.schemas.profile import CandidateProfileCreate
            current = {key: getattr(profile, key) for key in CandidateProfileCreate.model_fields if key != "full_name"}
            current["full_name"] = profile.full_name
            CandidateProfileCreate.model_validate({**current, **payload})
            for key, value in payload.items():
                setattr(profile, key, value)
            await db.commit()
            try:
                from app.workers.matching_tasks import evaluate_candidate_matches
                evaluate_candidate_matches.delay(str(user_uuid))
            except Exception:
                pass
            return {"applied": True, "change_type": "profile", "fields": sorted(payload)}

        if resume_changes:
            proposed = ResumeConfirmedData.model_validate(resume_changes)
            result = await db.execute(
                select(ResumeParseResult).join(Resume, Resume.id == ResumeParseResult.resume_id)
                .where(Resume.user_id == user_uuid, ResumeParseResult.processing_status == "completed",
                       ResumeParseResult.confirmed_data.is_not(None))
                .order_by(ResumeParseResult.confirmed_at.desc().nullslast(), ResumeParseResult.created_at.desc())
                .limit(1)
            )
            parsed = result.scalar_one_or_none()
            if parsed is None:
                return {"applied": False, "message": "Confirm parsed resume information before approving a resume change."}
            changes = proposed.model_dump(mode="json", exclude_unset=True)
            updated = dict(parsed.confirmed_data or {})
            updated.update(changes)
            parsed.confirmed_data = updated
            parsed.confirmed_at = datetime.now(timezone.utc)
            updated["confirmed_by_candidate"] = True
            updated["confirmed_at"] = parsed.confirmed_at.isoformat()
            parsed.confirmed_data = updated
            await db.commit()
            try:
                from app.workers.matching_tasks import evaluate_candidate_matches
                evaluate_candidate_matches.delay(str(user_uuid))
            except Exception:
                pass
            return {"applied": True, "change_type": "confirmed_resume", "fields": sorted(changes)}
    return {"applied": False, "message": "No approved changes were provided."}
