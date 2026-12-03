"""Deterministic, evidence-preserving eligibility and job-fit evaluation."""
import hashlib
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from app.models.candidate_profile import CandidateProfile
from app.models.job import GovernmentRecruitment, Job
from app.schemas.resume import ResumeStructuredData

ENGINE_VERSION = "match-1.0"
RULE_VERSION = "eligibility-1.0"
DEFAULT_WEIGHTS = {
    "skills": 0.35,
    "education": 0.20,
    "experience": 0.20,
    "eligibility_fit": 0.10,
    "preferences": 0.10,
    "other_preferences": 0.05,
}

_ALIASES = {
    "js": "javascript", "ecmascript": "javascript", "ts": "typescript",
    "node": "nodejs", "nodejs": "nodejs", "reactjs": "react", "golang": "go",
    "k8s": "kubernetes", "postgres": "postgresql", "postgresql": "postgresql",
    "py": "python", "c plus plus": "cpp", "c++": "cpp", "c sharp": "csharp", "c#": "csharp",
    "amazon web services": "aws", "google cloud platform": "gcp", "microsoft azure": "azure",
}


def normalize_skill(value: str) -> str:
    lowered = value.strip().lower()
    if lowered in _ALIASES:
        return _ALIASES[lowered]
    compact = re.sub(r"[^a-z0-9+#]+", "", lowered)
    return _ALIASES.get(compact, compact)


def _clean_list(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, list):
        return [str(item).strip() for item in value if isinstance(item, (str, int, float)) and str(item).strip()]
    return None


def build_candidate_facts(profile: CandidateProfile, confirmed_resume: dict[str, Any] | None = None) -> dict[str, Any]:
    """Use candidate-entered values first; use only explicitly confirmed resume data as fallback."""
    resume = confirmed_resume or {}
    education = resume.get("education") or []
    first_education = education[0] if isinstance(education, list) and education else {}
    if hasattr(first_education, "model_dump"):
        first_education = first_education.model_dump(mode="json")

    def prefer(manual: Any, resume_value: Any) -> tuple[Any, str]:
        return (manual, "candidate_profile") if manual is not None else (resume_value, "confirmed_resume")

    degree, degree_source = prefer(profile.degree, first_education.get("degree"))
    branch, branch_source = prefer(profile.branch, first_education.get("branch"))
    university, university_source = prefer(profile.university, first_education.get("university"))
    graduation_year, year_source = prefer(profile.graduation_year, first_education.get("graduation_year"))
    cgpa, cgpa_source = prefer(profile.cgpa, first_education.get("cgpa"))
    skills, skills_source = prefer(_clean_list(profile.skills), _clean_list(resume.get("skills")))
    experience_years, experience_source = prefer(profile.experience_years, resume.get("experience_years"))
    location, location_source = prefer(profile.location, resume.get("location"))
    if not location:
        location_source = "unknown"
    return {
        "degree": degree, "degree_source": degree_source,
        "branch": branch, "branch_source": branch_source,
        "university": university, "university_source": university_source,
        "graduation_year": graduation_year, "graduation_year_source": year_source,
        "cgpa": cgpa, "cgpa_source": cgpa_source,
        "skills": skills, "skills_source": skills_source,
        "projects": _clean_list(profile.projects) if profile.projects is not None else _clean_list(resume.get("projects")),
        "internships": _clean_list(profile.internships) if profile.internships is not None else _clean_list(resume.get("internships")),
        "work_experience": _clean_list(profile.work_experience) if profile.work_experience is not None else _clean_list(resume.get("work_experience")),
        "certifications": _clean_list(profile.certifications) if profile.certifications is not None else _clean_list(resume.get("certifications")),
        "experience_years": float(experience_years) if experience_years is not None else None,
        "experience_source": experience_source,
        "preferred_job_types": _clean_list(profile.preferred_job_types),
        "preferred_locations": _clean_list(profile.preferred_locations),
        "salary_expectation_min": float(profile.salary_expectation_min) if profile.salary_expectation_min is not None else None,
        "salary_expectation_max": float(profile.salary_expectation_max) if profile.salary_expectation_max is not None else None,
        "date_of_birth": profile.date_of_birth.isoformat() if profile.date_of_birth else None,
        "nationality": profile.nationality,
        "category": profile.category,
        "location": location, "location_source": location_source,
        "source_evidence": {"profile_id": str(profile.id), "confirmed_resume": bool(confirmed_resume),
                            "resume_parse_result_id": resume.get("__confirmed_resume_parse_id") if confirmed_resume else None},
    }


def candidate_fingerprint(facts: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def job_fingerprint(job: Job, government: GovernmentRecruitment | None = None) -> str:
    body = {
        "title": job.title, "organization": job.organization, "description": job.description,
        "category": job.category, "source_url": job.source_url, "required_skills": job.required_skills,
        "preferred_skills": job.preferred_skills, "experience": job.experience_requirements,
        "education": job.education_requirements, "employment_type": job.employment_type,
        "location": job.location, "workplace_type": job.workplace_type, "deadline": job.application_deadline,
        "source_metadata": (job.source_metadata or {}).get("eligibility_requirements"),
    }
    if government:
        body["government"] = {key: getattr(government, key) for key in (
            "advertisement_number", "vacancy_count", "age_limit", "category_relaxations",
            "qualification_requirements", "application_start_date", "application_deadline", "examination_dates",
        )}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def _job_evidence(job: Job, field: str, value: Any) -> dict[str, Any]:
    government = getattr(job, "government_details", None)
    url = government.official_notification_url if government and government.official_notification_url else job.source_url
    return {"source_url": url, "field": field, "value": value, "retrieved_at": (job.source_metadata or {}).get("retrieved_at")}


def _candidate_evidence(facts: dict[str, Any], field: str) -> dict[str, Any]:
    source_field = f"{field}_source"
    source = facts.get(source_field, "candidate_profile")
    result = {"source": source, "field": field, "value": facts.get(field)}
    if source == "confirmed_resume":
        result["resume_parse_result_id"] = (facts.get("source_evidence") or {}).get("resume_parse_result_id")
    return result


def _criterion(name: str, required: Any, actual: Any, state: str, explanation: str,
               job: Job, facts: dict[str, Any], mandatory: bool = True, candidate_field: str | None = None) -> dict[str, Any]:
    return {
        "criterion": name, "mandatory": mandatory, "status": state, "explanation": explanation,
        "required_value": required, "candidate_value": actual,
        "job_evidence": _job_evidence(job, name, required),
        "candidate_evidence": _candidate_evidence(facts, candidate_field or name) if actual is not None else {"source": "unknown", "field": candidate_field or name},
    }


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _degree_match(candidate: str, required: str) -> bool:
    def norm(value: str) -> str:
        v = re.sub(r"\b(b\.? ?tech|bachelor of technology)\b", "bachelor technology", value.lower())
        v = re.sub(r"\b(b\.? ?e\.?|bachelor of engineering)\b", "bachelor engineering", v)
        return re.sub(r"[^a-z0-9]+", " ", v).strip()
    cand, req = norm(candidate), norm(required)
    return cand == req or (len(req) >= 7 and (req in cand or cand in req))


def _append_comparison(findings: list[dict[str, Any]], *, name: str, required: Any, candidate: Any,
                       comparator, job: Job, facts: dict[str, Any], field: str | None = None,
                       mandatory: bool = True) -> None:
    if candidate is None or candidate == "":
        findings.append(_criterion(name, required, candidate, "unknown", f"Candidate information for {name} is not confirmed.", job, facts, mandatory, field))
        return
    matched = comparator(candidate, required)
    state = "met" if matched else "failed"
    explanation = f"Candidate information meets {name}." if matched else f"Candidate information does not meet the stated {name} requirement."
    findings.append(_criterion(name, required, candidate, state, explanation, job, facts, mandatory, field))


def _education_rules(job: Job, facts: dict[str, Any], findings: list[dict[str, Any]]) -> None:
    requirements = job.education_requirements
    if not isinstance(requirements, dict):
        if requirements:
            findings.append(_criterion("education_requirements", requirements, facts.get("degree"), "unknown", "Education criteria are not in a supported structured form; review the source.", job, facts, True, "degree"))
        return
    req = requirements
    degree = req.get("required_degree", req.get("degree"))
    if degree is None:
        degree = req.get("required_degrees")
    if isinstance(degree, list):
        _append_comparison(findings, name="required_degree", required=degree, candidate=facts.get("degree"), comparator=lambda c, r: any(_degree_match(c, x) for x in r if isinstance(x, str)), job=job, facts=facts, field="degree")
    elif isinstance(degree, str):
        _append_comparison(findings, name="required_degree", required=degree, candidate=facts.get("degree"), comparator=lambda c, r: _degree_match(c, r), job=job, facts=facts, field="degree")
    branch = req.get("required_branch", req.get("branch"))
    if branch is None:
        branch = req.get("required_branches")
    if isinstance(branch, list):
        _append_comparison(findings, name="required_branch", required=branch, candidate=facts.get("branch"), comparator=lambda c, r: any(isinstance(item, str) and item.casefold() in c.casefold() for item in r), job=job, facts=facts, field="branch")
    elif isinstance(branch, str):
        _append_comparison(findings, name="required_branch", required=branch, candidate=facts.get("branch"), comparator=lambda c, r: r.casefold() in c.casefold(), job=job, facts=facts, field="branch")
    year_min = req.get("graduation_year_min", req.get("min_graduation_year"))
    year_max = req.get("graduation_year_max", req.get("max_graduation_year"))
    year = facts.get("graduation_year")
    for label, bound, comparison in (("graduation_year_min", year_min, lambda a, b: int(a) >= int(b)), ("graduation_year_max", year_max, lambda a, b: int(a) <= int(b))):
        if bound is not None:
            actual = year
            if actual is None or not str(actual).isdigit():
                findings.append(_criterion(label, bound, actual, "unknown", "Graduation year is not confirmed.", job, facts, True, "graduation_year"))
            else:
                _append_comparison(findings, name=label, required=bound, candidate=int(actual), comparator=comparison, job=job, facts=facts, field="graduation_year")
    min_cgpa = req.get("minimum_cgpa", req.get("min_cgpa"))
    if min_cgpa is not None:
        actual = _number(facts.get("cgpa"))
        required = _number(min_cgpa)
        if actual is None or required is None:
            findings.append(_criterion("minimum_cgpa", min_cgpa, facts.get("cgpa"), "unknown", "CGPA requirement or candidate CGPA is not comparable from confirmed data.", job, facts, True, "cgpa"))
        else:
            _append_comparison(findings, name="minimum_cgpa", required=required, candidate=actual, comparator=lambda c, r: c >= r, job=job, facts=facts, field="cgpa")
    supported = {"required_degree", "degree", "required_branch", "branch", "graduation_year_min", "min_graduation_year", "graduation_year_max", "max_graduation_year", "minimum_cgpa", "min_cgpa", "required_degrees", "required_branches"}
    for key, value in req.items():
        if key not in supported:
            findings.append(_criterion(f"unsupported_education:{key}", value, None, "unknown", "This source requirement needs manual review because no deterministic rule is defined.", job, facts, True))


def _skill_findings(job: Job, facts: dict[str, Any], findings: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    required = [str(item) for item in job.required_skills or []]
    preferred = [str(item) for item in job.preferred_skills or []]
    known = facts.get("skills")
    normalized = {normalize_skill(item): item for item in known or []}
    matched = [skill for skill in required + preferred if normalize_skill(skill) in normalized]
    missing = [skill for skill in required if known is not None and normalize_skill(skill) not in normalized]
    if required:
        if known is None:
            findings.append(_criterion("required_skills", required, None, "unknown", "Required skills cannot be confirmed because candidate skills have not been reviewed.", job, facts, True, "skills"))
        else:
            for skill in required:
                found = normalize_skill(skill) in normalized
                findings.append(_criterion(f"required_skill:{skill}", skill, normalized.get(normalize_skill(skill)), "met" if found else "failed", f"Required skill '{skill}' is {'confirmed' if found else 'not present in the candidate-confirmed skill list'}.", job, facts, True, "skills"))
    if preferred:
        for skill in preferred:
            found = normalize_skill(skill) in normalized
            findings.append(_criterion(f"preferred_skill:{skill}", skill, normalized.get(normalize_skill(skill)), "met" if found else ("unknown" if known is None else "not_applicable"), f"Preferred skill '{skill}' is {'confirmed' if found else 'not confirmed'}.", job, facts, False, "skills"))
    return list(dict.fromkeys(matched)), missing


def _experience_rule(job: Job, facts: dict[str, Any], findings: list[dict[str, Any]]) -> None:
    requirements = job.experience_requirements
    if not requirements:
        return
    if isinstance(requirements, dict):
        minimum = requirements.get("minimum_years", requirements.get("min_years", requirements.get("required_years")))
        if minimum is not None:
            actual = facts.get("experience_years")
            if actual is None:
                findings.append(_criterion("minimum_experience_years", minimum, None, "unknown", "Candidate experience duration is not confirmed.", job, facts, True, "experience_years"))
            else:
                _append_comparison(findings, name="minimum_experience_years", required=minimum, candidate=actual, comparator=lambda c, r: c >= float(r), job=job, facts=facts, field="experience_years")
        maximum = requirements.get("maximum_years", requirements.get("max_years"))
        if maximum is not None:
            actual = facts.get("experience_years")
            if actual is None:
                findings.append(_criterion("maximum_experience_years", maximum, None, "unknown", "Candidate experience duration is not confirmed.", job, facts, True, "experience_years"))
            else:
                _append_comparison(findings, name="maximum_experience_years", required=maximum, candidate=actual, comparator=lambda c, r: c <= float(r), job=job, facts=facts, field="experience_years")
        unknown = set(requirements) - {"minimum_years", "min_years", "required_years", "maximum_years", "max_years"}
        for key in unknown:
            findings.append(_criterion(f"unsupported_experience:{key}", requirements[key], None, "unknown", "This experience requirement needs manual review.", job, facts, True))
    else:
        findings.append(_criterion("experience_requirements", requirements, facts.get("experience_years"), "unknown", "Experience requirement is unstructured; manual review is required.", job, facts, True, "experience_years"))


def _age_rule(job: Job, government: GovernmentRecruitment, facts: dict[str, Any], findings: list[dict[str, Any]], today: date) -> None:
    age_limit = government.age_limit if isinstance(government.age_limit, dict) else None
    if not age_limit:
        findings.append(_criterion("age_limit", None, facts.get("date_of_birth"), "unknown", "No structured official age limit is available.", job, facts, True, "date_of_birth"))
        return
    minimum = age_limit.get("minimum_age", age_limit.get("min_age"))
    maximum = age_limit.get("maximum_age", age_limit.get("max_age"))
    as_of = age_limit.get("as_of") or age_limit.get("cutoff_date")
    dob_text = facts.get("date_of_birth")
    if not dob_text or not as_of:
        findings.append(_criterion("age_limit", age_limit, dob_text, "unknown", "Candidate date of birth or the official age reference date is missing.", job, facts, True, "date_of_birth"))
        return
    try:
        dob = date.fromisoformat(dob_text)
        cutoff = date.fromisoformat(str(as_of)[:10])
    except ValueError:
        findings.append(_criterion("age_limit", age_limit, dob_text, "unknown", "The age reference date could not be interpreted.", job, facts, True, "date_of_birth"))
        return
    age = cutoff.year - dob.year - ((cutoff.month, cutoff.day) < (dob.month, dob.day))
    effective_max = _number(maximum)
    base_failed = effective_max is not None and age > effective_max
    relaxations = government.category_relaxations if isinstance(government.category_relaxations, dict) else {}
    if base_failed and facts.get("category") is None and relaxations:
        finding = _criterion("age_limit", age_limit, age, "unknown", "Candidate category is unconfirmed; no category relaxation has been assumed.", job, facts, True, "date_of_birth")
        finding["job_evidence"]["category_relaxations"] = relaxations
        finding["candidate_evidence"]["category"] = None
        findings.append(finding)
        return
    if base_failed and facts.get("category") is not None:
        relief = next((v for k, v in relaxations.items() if str(k).casefold() == str(facts["category"]).casefold()), None)
        if isinstance(relief, dict):
            relief = relief.get("years")
        if relief is not None and effective_max is not None:
            effective_max += float(relief)
    meets_min = minimum is None or age >= float(minimum)
    meets_max = effective_max is None or age <= effective_max
    passed = meets_min and meets_max
    explanation = f"Age at the official reference date is {age}; the published limit {('is' if passed else 'is not')} met."
    finding = _criterion("age_limit", {"min": minimum, "max": effective_max, "as_of": cutoff.isoformat()}, age, "met" if passed else "failed", explanation, job, facts, True, "date_of_birth")
    finding["job_evidence"]["category_relaxations"] = relaxations
    finding["candidate_evidence"]["category"] = facts.get("category")
    findings.append(finding)


def evaluate_eligibility(job: Job, facts: dict[str, Any], government: GovernmentRecruitment | None = None,
                         today: date | None = None) -> tuple[str, list[dict[str, Any]], list[str], list[str]]:
    findings: list[dict[str, Any]] = []
    matched, missing = _skill_findings(job, facts, findings)
    _education_rules(job, facts, findings)
    _experience_rule(job, facts, findings)
    if job.category == "government":
        if government is None:
            findings.append(_criterion("government_notice", None, None, "unknown", "Government recruitment details are not available for deterministic evaluation.", job, facts, True))
        else:
            qualifications = government.qualification_requirements
            if not qualifications:
                findings.append(_criterion("qualification_requirements", None, facts.get("degree"), "unknown", "Official qualification requirements are unavailable.", job, facts, True, "degree"))
            else:
                for index, qualification in enumerate(qualifications):
                    if isinstance(qualification, dict) and isinstance(qualification.get("degree"), str):
                        _append_comparison(findings, name=f"government_qualification_{index}", required=qualification["degree"], candidate=facts.get("degree"), comparator=lambda c, r: _degree_match(c, r), job=job, facts=facts, field="degree", mandatory=qualification.get("mandatory", True))
                    else:
                        findings.append(_criterion(f"government_qualification_{index}", qualification, facts.get("degree"), "unknown", "Qualification wording needs source-specific review; the engine did not infer equivalence.", job, facts, True, "degree"))
            _age_rule(job, government, facts, findings, today or datetime.now(timezone.utc).date())
            deadline = government.application_deadline or job.application_deadline
            if deadline is None:
                findings.append(_criterion("application_deadline", None, None, "unknown", "The official application deadline is unavailable.", job, facts, True))
            else:
                deadline_date = deadline.date() if isinstance(deadline, datetime) else deadline
                passed = deadline_date >= (today or datetime.now(timezone.utc).date())
                findings.append(_criterion("application_deadline", deadline_date.isoformat(), (today or datetime.now(timezone.utc).date()).isoformat(), "met" if passed else "failed", "Application window is open." if passed else "The published application deadline has passed.", job, facts))
        eligibility_requirements = (job.source_metadata or {}).get("eligibility_requirements", {})
        if isinstance(eligibility_requirements, dict) and eligibility_requirements.get("nationality") is not None:
            allowed = eligibility_requirements["nationality"]
            allowed = allowed if isinstance(allowed, list) else [allowed]
            nationality = facts.get("nationality")
            if nationality is None:
                findings.append(_criterion("nationality", allowed, None, "unknown", "Candidate nationality is not confirmed.", job, facts, True, "nationality"))
            else:
                ok = any(str(nationality).casefold() == str(item).casefold() for item in allowed)
                findings.append(_criterion("nationality", allowed, nationality, "met" if ok else "failed", "Candidate nationality meets the published criterion." if ok else "Candidate nationality does not meet the published criterion.", job, facts, True, "nationality"))
        if isinstance(eligibility_requirements, dict) and eligibility_requirements.get("candidate_location_required") is not None:
            allowed_locations = eligibility_requirements["candidate_location_required"]
            allowed_locations = allowed_locations if isinstance(allowed_locations, list) else [allowed_locations]
            candidate_location = facts.get("location")
            if candidate_location is None:
                findings.append(_criterion("candidate_location_required", allowed_locations, None, "unknown", "Candidate location is not confirmed for this published location constraint.", job, facts, True, "location"))
            else:
                ok = any(str(value).casefold() in candidate_location.casefold() for value in allowed_locations)
                findings.append(_criterion("candidate_location_required", allowed_locations, candidate_location, "met" if ok else "failed", "Candidate location meets the published constraint." if ok else "Candidate location does not meet the published constraint.", job, facts, True, "location"))
        if isinstance(eligibility_requirements, dict) and eligibility_requirements.get("candidate_must_accept_employment_type") is True:
            accepted_types = facts.get("preferred_job_types")
            if not accepted_types or not job.employment_type:
                findings.append(_criterion("candidate_must_accept_employment_type", job.employment_type, accepted_types, "unknown", "Candidate employment preference or job employment type is not confirmed.", job, facts, True, "preferred_job_types"))
            else:
                ok = any(str(value).casefold() in job.employment_type.casefold() or job.employment_type.casefold() in str(value).casefold() for value in accepted_types)
                findings.append(_criterion("candidate_must_accept_employment_type", job.employment_type, accepted_types, "met" if ok else "failed", "Candidate-entered employment preferences meet the explicit constraint." if ok else "Candidate-entered employment preferences do not meet the explicit constraint.", job, facts, True, "preferred_job_types"))
    if not any(item["mandatory"] and item["status"] in {"met", "failed", "unknown"} for item in findings):
        findings.append(_criterion("eligibility_basis", None, None, "unknown", "No supported mandatory eligibility criteria are available; manual review is required.", job, facts, True))
    if any(item["mandatory"] and item["status"] == "failed" for item in findings):
        status = "INELIGIBLE"
    elif any(item["mandatory"] and item["status"] == "unknown" for item in findings):
        status = "NEEDS_REVIEW"
    else:
        status = "ELIGIBLE"
    return status, findings, matched, missing


def _score_components(job: Job, facts: dict[str, Any], eligibility: str,
                      weights: dict[str, float] | None = None) -> tuple[float | None, list[dict[str, Any]]]:
    base = {**DEFAULT_WEIGHTS, **(weights or {})}
    observed: dict[str, tuple[float, str]] = {}
    candidate_skills = facts.get("skills")
    required = list(job.required_skills or [])
    preferred = list(job.preferred_skills or [])
    if candidate_skills is not None and (required or preferred):
        skillset = {normalize_skill(s) for s in candidate_skills}
        req_score = sum(normalize_skill(s) in skillset for s in required) / len(required) if required else None
        pref_score = sum(normalize_skill(s) in skillset for s in preferred) / len(preferred) if preferred else None
        if req_score is not None and pref_score is not None:
            skill_score = req_score * 0.8 + pref_score * 0.2
        else:
            skill_score = req_score if req_score is not None else pref_score
        observed["skills"] = (float(skill_score) * 100, "Required skills contribute 80% and preferred skills 20% of the skill dimension when both are stated.")
    education = job.education_requirements if isinstance(job.education_requirements, dict) else {}
    education_checks = []
    if education.get("required_degree") or education.get("degree"):
        req = education.get("required_degree", education.get("degree"))
        reqs = req if isinstance(req, list) else [req]
        if facts.get("degree"):
            education_checks.append(100.0 if any(_degree_match(facts["degree"], str(x)) for x in reqs) else 0.0)
    if education.get("required_branch") or education.get("branch"):
        req = str(education.get("required_branch", education.get("branch")))
        if facts.get("branch"):
            education_checks.append(100.0 if req.casefold() in facts["branch"].casefold() else 0.0)
    min_cgpa = _number(education.get("minimum_cgpa", education.get("min_cgpa")))
    actual_cgpa = _number(facts.get("cgpa"))
    if min_cgpa is not None and actual_cgpa is not None:
        education_checks.append(100.0 if actual_cgpa >= min_cgpa else 0.0)
    if education_checks:
        observed["education"] = (sum(education_checks) / len(education_checks), "Confirmed degree, branch and grade compared with structured requirements.")
    exp = job.experience_requirements if isinstance(job.experience_requirements, dict) else {}
    exp_required = _number(exp.get("minimum_years", exp.get("min_years", exp.get("required_years"))))
    if exp_required is not None and facts.get("experience_years") is not None:
        observed["experience"] = (100.0 if exp_required <= 0 else min(100.0, facts["experience_years"] / exp_required * 100), "Confirmed experience duration compared with the stated minimum.")
    fit_scores = []
    year_min, year_max = education.get("graduation_year_min", education.get("min_graduation_year")), education.get("graduation_year_max", education.get("max_graduation_year"))
    year = facts.get("graduation_year")
    if year is not None and (year_min is not None or year_max is not None):
        fit_scores.append(100.0 if (year_min is None or int(year) >= int(year_min)) and (year_max is None or int(year) <= int(year_max)) else 0.0)
    if job.category == "government" and eligibility != "NEEDS_REVIEW":
        fit_scores.append(100.0 if eligibility == "ELIGIBLE" else 0.0)
    if fit_scores:
        observed["eligibility_fit"] = (sum(fit_scores) / len(fit_scores), "Fit against explicit graduation or resolved recruitment eligibility checks; eligibility remains a separate result.")
    preference_scores = []
    job_type_prefs = facts.get("preferred_job_types") or []
    if job_type_prefs and job.employment_type:
        preference_scores.append(100.0 if any(str(p).casefold() in job.employment_type.casefold() or job.employment_type.casefold() in str(p).casefold() for p in job_type_prefs) else 0.0)
    location_prefs = facts.get("preferred_locations") or []
    if location_prefs and job.location:
        preference_scores.append(100.0 if any(str(p).casefold() in job.location.casefold() for p in location_prefs) else 0.0)
    if preference_scores:
        observed["preferences"] = (sum(preference_scores) / len(preference_scores), "Candidate-provided preferred job type and location fit.")
    salary_min, salary_max = _number(job.salary_min), _number(job.salary_max)
    expect_min, expect_max = facts.get("salary_expectation_min"), facts.get("salary_expectation_max")
    if (expect_min is not None or expect_max is not None) and (salary_min is not None or salary_max is not None):
        overlap = (expect_max is None or salary_min is None or salary_min <= expect_max) and (salary_max is None or expect_min is None or salary_max >= expect_min)
        observed["other_preferences"] = (100.0 if overlap else 0.0, "Published salary range compared with candidate-entered expectations.")
    total_weight = sum(max(0.0, float(base.get(name, 0))) for name in observed)
    if total_weight <= 0:
        return None, [{"dimension": name, "weight": 0.0, "score": score, "weighted_score": None, "explanation": explanation, "data_available": True} for name, (score, explanation) in observed.items()]
    components = []
    score_sum = 0.0
    for name, (score, explanation) in observed.items():
        effective_weight = max(0.0, float(base.get(name, 0))) / total_weight
        weighted = score * effective_weight
        score_sum += weighted
        components.append({"dimension": name, "weight": effective_weight, "score": round(score, 2), "weighted_score": round(weighted, 2), "explanation": explanation, "data_available": True})
    for name, weight in base.items():
        if name not in observed:
            components.append({"dimension": name, "weight": 0.0, "score": None, "weighted_score": None, "explanation": "Not scored because source requirements or candidate preferences are unavailable.", "data_available": False})
    return round(score_sum, 2), components


def evaluate_match(job: Job, facts: dict[str, Any], government: GovernmentRecruitment | None = None,
                   weights: dict[str, float] | None = None, today: date | None = None) -> dict[str, Any]:
    eligibility, findings, matched, missing = evaluate_eligibility(job, facts, government, today)
    score, components = _score_components(job, facts, eligibility, weights)
    return {"eligibility_status": eligibility, "criteria": findings, "matched_skills": matched,
            "missing_skills": missing, "match_score": score, "score_components": components,
            "explanations": findings}
