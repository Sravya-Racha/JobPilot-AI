from typing import Any, TypedDict


class WorkflowState(TypedDict, total=False):
    workflow_id: str
    user_id: str
    user_role: str
    task: str
    job_ids: list[str]
    profile_changes: dict[str, Any]
    confirmed_resume_changes: dict[str, Any]
    intent: str
    llm_status: str
    tool_result: dict[str, Any]
    result: dict[str, Any]
    approval_id: str
    approval_type: str
    approval_approved: bool
    approval_decision: dict[str, Any]
    error_code: str
    cancelled: bool
