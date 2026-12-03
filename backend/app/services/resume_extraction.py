import re
from typing import Protocol

from app.schemas.resume import EducationEntry, ExtractedItem, ExtractedValue, ResumeStructuredData


class InformationExtractor(Protocol):
    def extract(self, text: str) -> ResumeStructuredData: ...


class LocalRuleBasedExtractor:
    """Evidence-first extraction that makes no network or LLM calls."""

    VERSION = "rules-1.0"

    LANGUAGES = (
        "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "C", "Go", "Golang",
        "Rust", "Ruby", "PHP", "Swift", "Kotlin", "Scala", "R", "SQL", "Bash",
    )
    FRAMEWORKS_TOOLS = (
        "React", "Next.js", "Angular", "Vue", "Node.js", "Express", "FastAPI", "Django",
        "Flask", "Spring", "ASP.NET", "PyTorch", "TensorFlow", "scikit-learn", "Pandas",
        "NumPy", "Docker", "Kubernetes", "PostgreSQL", "MySQL", "MongoDB", "Redis", "AWS",
        "Azure", "GCP", "Git", "Linux", "Terraform", "Jenkins",
    )
    SECTION_NAMES = {
        "summary": ("summary", "professional summary", "profile", "objective", "about me"),
        "education": ("education", "academic background", "academics", "qualifications"),
        "work_experience": ("experience", "work experience", "employment history", "professional experience"),
        "internships": ("internships", "internship", "intern experience"),
        "projects": ("projects", "selected projects", "personal projects"),
        "certifications": ("certifications", "certificates", "licenses"),
        "achievements": ("achievements", "awards", "honors", "accomplishments"),
        "skills": ("skills", "technical skills", "technologies", "toolkit"),
    }

    def extract(self, text: str) -> ResumeStructuredData:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        sections = self._sections(lines)
        return ResumeStructuredData(
            full_name=self._name(lines),
            email=self._email(text),
            phone=self._phone(lines),
            location=self._labeled_value(lines, r"location|city|address"),
            professional_summary=self._summary(sections.get("summary", [])),
            technical_skills=self._skills(lines, self.LANGUAGES + self.FRAMEWORKS_TOOLS),
            programming_languages=self._skills(lines, self.LANGUAGES),
            frameworks_and_tools=self._skills(lines, self.FRAMEWORKS_TOOLS),
            education=self._education(sections.get("education", [])),
            work_experience=self._section_items(sections.get("work_experience", [])),
            internships=self._section_items(sections.get("internships", [])),
            projects=self._section_items(sections.get("projects", [])),
            certifications=self._section_items(sections.get("certifications", [])),
            achievements=self._section_items(sections.get("achievements", [])),
        )

    def _sections(self, lines: list[str]) -> dict[str, list[str]]:
        reverse = {
            heading.lower().rstrip(": "): name
            for name, headings in self.SECTION_NAMES.items()
            for heading in headings
        }
        result: dict[str, list[str]] = {}
        active: str | None = None
        for line in lines:
            normalized = re.sub(r"\s+", " ", line.lower()).strip(" :|-•")
            if normalized in reverse:
                active = reverse[normalized]
                result.setdefault(active, [])
            elif active is not None:
                result[active].append(line)
        return result

    @staticmethod
    def _not_found() -> ExtractedValue:
        return ExtractedValue(status="not_found", confidence=0)

    @staticmethod
    def _value(value: str, evidence: str, confidence: float) -> ExtractedValue:
        clean = value.strip(" \t:|,-")
        if not clean:
            return LocalRuleBasedExtractor._not_found()
        if clean.lower() in {"n/a", "na", "not provided", "not applicable", "none"}:
            return ExtractedValue(status="not_provided", confidence=1.0, evidence=evidence[:1000])
        return ExtractedValue(value=clean, status="found", confidence=confidence, evidence=evidence[:1000])

    def _name(self, lines: list[str]) -> ExtractedValue:
        for line in lines[:5]:
            if "@" in line or re.search(r"\d", line) or len(line) > 100:
                continue
            candidate = re.sub(r"^(?:name|full name)\s*:\s*", "", line, flags=re.I).strip()
            words = candidate.split()
            if 2 <= len(words) <= 5 and re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ .'-]+", candidate):
                return self._value(candidate, line, 0.65)
        return self._not_found()

    def _email(self, text: str) -> ExtractedValue:
        match = re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text, flags=re.I)
        if match:
            evidence = next((line.strip() for line in text.splitlines() if match.group(0) in line), match.group(0))
            return self._value(match.group(0), evidence, 0.99)
        return self._labeled_value(text.splitlines(), r"email|e-mail")

    def _phone(self, lines: list[str]) -> ExtractedValue:
        labeled = self._labeled_value(lines, r"phone|mobile|tel(?:ephone)?")
        if labeled.status != "not_found":
            return labeled
        pattern = re.compile(r"(?<!\w)(?:\+\d{1,3}[ .()-]?)?(?:\(?\d{2,4}\)?[ .-]?)?\d{3,4}[ .-]?\d{3,6}(?!\w)")
        for line in lines[:20]:
            match = pattern.search(line)
            if match and 8 <= len(re.sub(r"\D", "", match.group(0))) <= 15:
                return self._value(match.group(0), line, 0.8)
        return self._not_found()

    def _labeled_value(self, lines: list[str], labels: str) -> ExtractedValue:
        pattern = re.compile(rf"^\s*(?:{labels})\s*[:|\-]\s*(.*?)\s*$", re.I)
        for line in lines[:40]:
            match = pattern.match(line)
            if match:
                return self._value(match.group(1), line, 0.9)
        return self._not_found()

    def _summary(self, lines: list[str]) -> ExtractedValue:
        evidence = " ".join(lines).strip()
        if not evidence:
            return self._not_found()
        return self._value(evidence[:2000], evidence[:1000], 0.75)

    def _skills(self, lines: list[str], vocabulary: tuple[str, ...]) -> list[ExtractedItem]:
        evidence_lines = lines[:]
        seen: set[str] = set()
        items: list[ExtractedItem] = []
        for skill in vocabulary:
            expression = re.compile(rf"(?<!\w){re.escape(skill)}(?!\w)", re.I)
            for line in evidence_lines:
                match = expression.search(line)
                if match and skill.casefold() not in seen:
                    seen.add(skill.casefold())
                    items.append(
                        ExtractedItem(value=skill, confidence=0.88, evidence=line[:1000])
                    )
                    break
        return items

    def _education(self, lines: list[str]) -> list[EducationEntry]:
        if not lines:
            return []
        evidence = " | ".join(lines)[:1500]
        text = "\n".join(lines)
        degree_match = re.search(
            r"\b(Ph\.?D\.?|Doctorate|Master(?:'s)?|M\.?Sc\.?|M\.?Tech\.?|MBA|Bachelor(?:'s)?|B\.?Sc\.?|B\.?Tech\.?|B\.?E\.?|BCA|MCA|Diploma)\b[^\n,;|]*",
            text,
            re.I,
        )
        university_line = next(
            (line for line in lines if re.search(r"university|college|institute|school", line, re.I)), None
        )
        branch_match = re.search(
            r"(?:branch|major|speciali[sz]ation|discipline|in)\s*[:\-]?\s*([^\n,;|]+)",
            text,
            re.I,
        )
        year_match = re.search(r"\b(?:19|20)\d{2}\b", text)
        grade_match = re.search(r"\b(?:CGPA|GPA|percentage|score)\s*[:\-]?\s*(\d{1,2}(?:\.\d{1,2})?\s*%?)|\b(\d{1,2}(?:\.\d{1,2})?\s*%)", text, re.I)
        degree = self._value(degree_match.group(0), degree_match.group(0), 0.75) if degree_match else self._not_found()
        university = self._value(university_line, university_line, 0.75) if university_line else self._not_found()
        branch = self._value(branch_match.group(1), branch_match.group(0), 0.65) if branch_match else self._not_found()
        year = self._value(year_match.group(0), year_match.group(0), 0.75) if year_match else self._not_found()
        grade = self._value(next(value for value in grade_match.groups() if value), grade_match.group(0), 0.8) if grade_match else self._not_found()
        return [EducationEntry(
            degree=degree,
            university=university,
            branch=branch,
            graduation_year=year,
            grade=grade,
            evidence=evidence,
            confidence=0.7,
        )]

    @staticmethod
    def _section_items(lines: list[str]) -> list[ExtractedItem]:
        items: list[ExtractedItem] = []
        seen: set[str] = set()
        for line in lines:
            value = line.strip(" \t•*-|;")
            normalized = value.casefold()
            if value and normalized not in seen:
                seen.add(normalized)
                items.append(ExtractedItem(value=value[:1000], confidence=0.65, evidence=line[:1000]))
            if len(items) >= 50:
                break
        return items


resume_extractor: InformationExtractor = LocalRuleBasedExtractor()
