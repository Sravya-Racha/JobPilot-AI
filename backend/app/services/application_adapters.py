from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ManualHandoff:
    official_url: str
    submission_confirmed: bool = False
    message: str = "Continue on the official application portal. JobPilot has not submitted the application."


class ApplicationAdapter(Protocol):
    """Contract for explicitly supported application mechanisms."""
    def manual_handoff(self, official_url: str, payload_fingerprint: str) -> ManualHandoff: ...


class ManualApplicationAdapter:
    """Provides a safe official-link handoff and never automates portal actions."""
    def manual_handoff(self, official_url: str, payload_fingerprint: str) -> ManualHandoff:
        return ManualHandoff(official_url=official_url)


class StructuredPreparationAdapter:
    """Marks locally prepared form data as a candidate-reviewed draft."""
    def is_supported(self) -> bool:
        return True


def adapter_for(source: str) -> ApplicationAdapter:
    if source in {"manual", "structured"}:
        return ManualApplicationAdapter()
    raise ValueError("No supported application adapter is configured")
