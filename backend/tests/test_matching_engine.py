import uuid
from datetime import date, datetime, timezone

import pytest

from app.models.candidate_profile import CandidateProfile
from app.models.job import GovernmentRecruitment, Job
from app.services.matching_engine import (
    _score_components, build_candidate_facts, evaluate_eligibility, evaluate_match, normalize_skill,
)


def make_profile(**values):
    return CandidateProfile(id=uuid.uuid4(), user_id=uuid.uuid4(), full_name="Test Candidate", **values)


def make_job(**values):
    defaults = dict(
        id=uuid.uuid4(), title="Software Engineer", organization="Example", description="Role",
        source_id=uuid.uuid4(), external_job_id="job-1", source_url="https://jobs.example/job-1",
        category="technology", content_fingerprint="a" * 64, source_metadata={"retrieved_at": "2026-01-01T00:00:00Z"},
        required_skills=[], preferred_skills=[], status="open", discovered_at=datetime.now(timezone.utc),
    )
    defaults.update(values)
    return Job(**defaults)


def test_skill_aliases_normalize_without_fuzzy_matching():
    assert normalize_skill("JS") == normalize_skill("JavaScript")
    assert normalize_skill("K8s") == normalize_skill("Kubernetes")
    assert normalize_skill("PyThOn") == "python"
    assert normalize_skill("Java") != normalize_skill("JavaScript")


def test_required_skill_eligibility_distinguishes_unknown_from_absent():
    job = make_job(required_skills=["JavaScript"])
    unknown = build_candidate_facts(make_profile(skills=None))
    assert evaluate_eligibility(job, unknown)[0] == "NEEDS_REVIEW"
    absent = build_candidate_facts(make_profile(skills=[]))
    status, _, _, missing = evaluate_eligibility(job, absent)
    assert status == "INELIGIBLE" and missing == ["JavaScript"]
    present = build_candidate_facts(make_profile(skills=["JS"]))
    status, _, matched, _ = evaluate_eligibility(job, present)
    assert status == "ELIGIBLE" and matched == ["JavaScript"]


@pytest.mark.parametrize("year,cgpa,status", [(2024, "7.5", "ELIGIBLE"), (2023, "8", "INELIGIBLE"), (2025, "8", "INELIGIBLE"), (2024, "7.49", "INELIGIBLE")])
def test_graduation_and_cgpa_boundaries(year, cgpa, status):
    job = make_job(education_requirements={"graduation_year_min": 2024, "graduation_year_max": 2024, "min_cgpa": 7.5})
    facts = build_candidate_facts(make_profile(graduation_year=year, cgpa=cgpa))
    assert evaluate_eligibility(job, facts)[0] == status


def test_missing_mandatory_education_data_requires_review():
    job = make_job(education_requirements={"required_degree": "Bachelor of Technology"})
    facts = build_candidate_facts(make_profile(degree=None))
    status, criteria, *_ = evaluate_eligibility(job, facts)
    assert status == "NEEDS_REVIEW"
    assert next(row for row in criteria if row["criterion"] == "required_degree")["status"] == "unknown"


def government_job(deadline="2027-01-01", age_limit=None, relaxations=None, qualifications=None):
    job = make_job(category="government", application_deadline=datetime.fromisoformat(deadline).replace(tzinfo=timezone.utc) if deadline else None)
    details = GovernmentRecruitment(
        id=uuid.uuid4(), job_id=job.id, recruiting_body="Official Board",
        age_limit=age_limit, category_relaxations=relaxations,
        qualification_requirements=qualifications,
        application_deadline=job.application_deadline,
        official_notification_url="https://official.example/notice.pdf",
    )
    job.government_details = details
    return job, details


def test_government_age_is_inclusive_on_cutoff_and_uses_explicit_age_date():
    job, government = government_job(
        age_limit={"minimum_age": 18, "maximum_age": 30, "as_of": "2026-01-01"},
        qualifications=[{"degree": "Bachelor of Technology"}],
    )
    facts = build_candidate_facts(make_profile(degree="B.Tech", date_of_birth=date(1996, 1, 1)))
    assert evaluate_eligibility(job, facts, government, today=date(2026, 1, 1))[0] == "ELIGIBLE"


def test_government_category_relaxation_is_never_assumed():
    job, government = government_job(
        age_limit={"maximum_age": 30, "as_of": "2026-01-01"}, relaxations={"SC": {"years": 5}},
        qualifications=[{"degree": "Bachelor of Technology"}],
    )
    unknown_category = build_candidate_facts(make_profile(degree="B.Tech", date_of_birth=date(1991, 1, 1)))
    assert evaluate_eligibility(job, unknown_category, government, today=date(2026, 1, 1))[0] == "NEEDS_REVIEW"
    verified_category = build_candidate_facts(make_profile(degree="B.Tech", date_of_birth=date(1991, 1, 1), category="SC"))
    status, criteria, *_ = evaluate_eligibility(job, verified_category, government, today=date(2026, 1, 1))
    assert status == "ELIGIBLE"
    age_finding = next(item for item in criteria if item["criterion"] == "age_limit")
    assert age_finding["candidate_evidence"]["category"] == "SC"
    assert age_finding["job_evidence"]["category_relaxations"]["SC"]["years"] == 5
    other_category = build_candidate_facts(make_profile(degree="B.Tech", date_of_birth=date(1991, 1, 1), category="OBC"))
    assert evaluate_eligibility(job, other_category, government, today=date(2026, 1, 1))[0] == "INELIGIBLE"


def test_missing_age_cutoff_or_unstructured_qualification_requires_review():
    job, government = government_job(age_limit={"maximum_age": 30}, qualifications=["Engineering degree from a recognized institution"])
    facts = build_candidate_facts(make_profile(degree="B.Tech", date_of_birth=date(1995, 1, 1)))
    status, criteria, *_ = evaluate_eligibility(job, facts, government, today=date(2026, 1, 1))
    assert status == "NEEDS_REVIEW"
    assert any(item["status"] == "unknown" for item in criteria)


def test_government_deadline_passed_is_ineligible_and_missing_is_review():
    job, government = government_job(deadline="2025-12-31", qualifications=[{"degree": "B.Tech"}])
    facts = build_candidate_facts(make_profile(degree="B.Tech"))
    assert evaluate_eligibility(job, facts, government, today=date(2026, 1, 1))[0] == "INELIGIBLE"
    job.application_deadline = None
    government.application_deadline = None
    assert evaluate_eligibility(job, facts, government, today=date(2026, 1, 1))[0] == "NEEDS_REVIEW"


def test_confirmed_resume_is_fallback_and_never_overwrites_manual_values():
    profile = make_profile(skills=["Rust"], degree="Manual degree")
    facts = build_candidate_facts(profile, {"skills": ["Python"], "education": [{"degree": "Resume degree", "graduation_year": 2025}]})
    assert facts["skills"] == ["Rust"]
    assert facts["degree"] == "Manual degree"
    fallback = build_candidate_facts(make_profile(skills=None, degree=None), {"skills": ["Python"], "education": [{"degree": "Resume degree", "graduation_year": 2025}]})
    assert fallback["skills"] == ["Python"] and fallback["degree"] == "Resume degree"


def test_weighted_score_normalizes_only_available_dimensions():
    job = make_job(required_skills=["Python", "JavaScript"])
    facts = build_candidate_facts(make_profile(skills=["Python"]))
    score, components = _score_components(job, facts, "NEEDS_REVIEW")
    assert score == 50.0
    skill_component = next(row for row in components if row["dimension"] == "skills")
    assert skill_component["weight"] == 1.0
    assert all(row["data_available"] is False for row in components if row["dimension"] != "skills")


def test_preferred_skills_affect_score_but_not_eligibility():
    job = make_job(required_skills=["Python"], preferred_skills=["Docker"])
    facts = build_candidate_facts(make_profile(skills=["Python"]))
    evaluated = evaluate_match(job, facts)
    assert evaluated["eligibility_status"] == "ELIGIBLE"
    assert evaluated["missing_skills"] == []
    assert any(row["criterion"] == "preferred_skill:Docker" and not row["mandatory"] for row in evaluated["criteria"])
