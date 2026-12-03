import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.candidate_profile import CandidateProfile
from app.models.job import GovernmentRecruitment, Job
from app.models.match import CandidateJobMatch, EligibilityEvaluation, MatchScoreBreakdown
from app.models.resume import Resume, ResumeParseResult
from app.services.matching_engine import (
    ENGINE_VERSION,
    RULE_VERSION,
    build_candidate_facts,
    candidate_fingerprint,
    evaluate_match,
    job_fingerprint,
)
from app.services.notifications import create_notification


async def latest_confirmed_resume_data(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any] | None:
    result = await db.execute(
        select(ResumeParseResult)
        .join(Resume, Resume.id == ResumeParseResult.resume_id)
        .where(Resume.user_id == user_id, ResumeParseResult.processing_status == "completed", ResumeParseResult.confirmed_data.is_not(None))
        .order_by(ResumeParseResult.confirmed_at.desc().nullslast(), ResumeParseResult.created_at.desc())
        .limit(1)
    )
    parsed = result.scalar_one_or_none()
    if parsed is None:
        return None
    return {**parsed.confirmed_data, "__confirmed_resume_parse_id": str(parsed.id)}


async def evaluate_candidate_job(db: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID) -> tuple[CandidateJobMatch | None, bool]:
    profile_result = await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == user_id))
    profile = profile_result.scalar_one_or_none()
    if profile is None:
        return None, False
    job_result = await db.execute(
        select(Job).where(Job.id == job_id).options(selectinload(Job.government_details))
    )
    job = job_result.scalar_one_or_none()
    if job is None:
        return None, False
    confirmed_resume = await latest_confirmed_resume_data(db, user_id)
    facts = build_candidate_facts(profile, confirmed_resume)
    candidate_hash = candidate_fingerprint(facts)
    job_hash = job_fingerprint(job, job.government_details)
    key = hashlib.sha256(f"{candidate_hash}:{job_hash}:{RULE_VERSION}:{ENGINE_VERSION}".encode()).hexdigest()

    evaluated = evaluate_match(job, facts, job.government_details, settings.MATCH_SCORE_WEIGHTS)
    existing_result = await db.execute(
        select(CandidateJobMatch)
        .where(CandidateJobMatch.user_id == user_id, CandidateJobMatch.job_id == job_id)
        .with_for_update()
    )
    match = existing_result.scalar_one_or_none()
    if match and match.current_evaluation_key == key:
        return match, False

    criteria = evaluated["criteria"]
    evidence = [
        {"criterion": item["criterion"], "job": item["job_evidence"], "candidate": item["candidate_evidence"]}
        for item in criteria
    ]
    if match is None:
        match = CandidateJobMatch(
            user_id=user_id, job_id=job_id,
            eligibility_status=evaluated["eligibility_status"], match_score=evaluated["match_score"],
            matched_skills=evaluated["matched_skills"], missing_skills=evaluated["missing_skills"],
            explanations=evaluated["explanations"], score_components=evaluated["score_components"],
            candidate_fingerprint=candidate_hash, job_fingerprint=job_hash,
            current_evaluation_key=key, engine_version=ENGINE_VERSION,
        )
        db.add(match)
        await db.flush()
    match.eligibility_status = evaluated["eligibility_status"]
    match.match_score = evaluated["match_score"]
    match.matched_skills = evaluated["matched_skills"]
    match.missing_skills = evaluated["missing_skills"]
    match.explanations = evaluated["explanations"]
    match.score_components = evaluated["score_components"]
    match.candidate_fingerprint = candidate_hash
    match.job_fingerprint = job_hash
    match.current_evaluation_key = key
    match.engine_version = ENGINE_VERSION

    evaluation_result = await db.execute(
        select(EligibilityEvaluation).where(
            EligibilityEvaluation.match_id == match.id,
            EligibilityEvaluation.evaluation_key == key,
        )
    )
    evaluation = evaluation_result.scalar_one_or_none()
    if evaluation is None:
        evaluation = EligibilityEvaluation(
            match_id=match.id,
            status=evaluated["eligibility_status"],
            criteria=criteria,
            evidence=evidence,
            candidate_fingerprint=candidate_hash,
            job_fingerprint=job_hash,
            rule_version=RULE_VERSION,
            evaluation_key=key,
        )
        db.add(evaluation)
        await db.flush()
        for component in evaluated["score_components"]:
            db.add(MatchScoreBreakdown(evaluation_id=evaluation.id, **component))
    if evaluated["eligibility_status"] == "ELIGIBLE":
        await create_notification(db, user_id=user_id, category="job_recommendation",
            title=f"New job recommendation: {job.title}",
            message=f"{job.title} at {job.organization} is eligible under the currently available criteria.",
            dedupe_key=f"match-recommendation:{match.id}:{key}", entity_type="job", entity_id=job.id, priority="normal")
    else:
        await create_notification(db, user_id=user_id, category="eligibility_result",
            title=f"Eligibility updated: {job.title}",
            message=f"Eligibility for {job.title} is {evaluated['eligibility_status'].replace('_', ' ').lower()}.",
            dedupe_key=f"eligibility-result:{match.id}:{key}", entity_type="job", entity_id=job.id, priority="low")
    return match, True


async def build_match_response(db: AsyncSession, match: CandidateJobMatch) -> dict[str, Any]:
    evaluation_result = await db.execute(
        select(EligibilityEvaluation)
        .where(EligibilityEvaluation.match_id == match.id, EligibilityEvaluation.evaluation_key == match.current_evaluation_key)
    )
    evaluation = evaluation_result.scalar_one_or_none()
    job_result = await db.execute(
        select(Job).where(Job.id == match.job_id).options(selectinload(Job.government_details))
    )
    job = job_result.scalar_one()
    return {
        "id": match.id,
        "job": job,
        "eligibility_status": match.eligibility_status,
        "match_score": match.match_score,
        "matched_skills": match.matched_skills,
        "missing_skills": match.missing_skills,
        "explanations": match.explanations,
        "score_components": match.score_components,
        "candidate_review_status": match.candidate_review_status,
        "evaluated_at": match.evaluated_at,
        "engine_version": match.engine_version,
        "evaluation_id": evaluation.id if evaluation else uuid.UUID(int=0),
        "rule_version": evaluation.rule_version if evaluation else RULE_VERSION,
        "criteria": evaluation.criteria if evaluation else match.explanations,
    }
