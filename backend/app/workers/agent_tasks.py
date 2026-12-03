import asyncio
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.agents.graph import invoke_workflow
from app.agents.runtime import reset_workflow_sessions, set_workflow_sessions
from app.agents.state import WorkflowState
from app.agents.tools import WorkflowCancelled
from app.core.config import settings
from app.models.agent_workflow import AgentApproval, AgentWorkflow, AgentWorkflowEvent
from app.models.user import User
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


async def _execute(workflow_id: str, resume: dict | None = None, retry_count: int = 0):
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    session_token = set_workflow_sessions(sessions)
    try:
        async with sessions() as db:
            workflow = await db.get(AgentWorkflow, uuid.UUID(workflow_id))
            if workflow is None or workflow.status == "cancelled":
                return {"status": "cancelled" if workflow else "missing"}
            workflow.status = "running"
            workflow.current_node = "supervisor" if resume is None else "human_approval"
            workflow.retry_count = retry_count
            workflow.error_code = None
            db.add(AgentWorkflowEvent(
                workflow_id=workflow.id, node=workflow.current_node, status="running",
                summary="Workflow execution started." if retry_count == 0 else "Workflow execution resumed or retried.",
            ))
            await db.commit()
            task = workflow.task_text
            user_id = str(workflow.user_id)
            user = await db.get(User, workflow.user_id)
            if user is None or not user.is_active:
                workflow.status = "failed"
                workflow.error_code = "account_inactive"
                workflow.completed_at = datetime.now(timezone.utc)
                await db.commit()
                return {"status": "failed", "error_code": "account_inactive"}
            user_role = user.role
            job_ids = list((workflow.input_data or {}).get("job_ids", []))
            profile_changes = (workflow.input_data or {}).get("profile_changes") or {}
            resume_changes = (workflow.input_data or {}).get("confirmed_resume_changes") or {}

        initial: WorkflowState = {"workflow_id": workflow_id, "user_id": user_id, "task": task,
                                  "user_role": user_role, "job_ids": job_ids, "profile_changes": profile_changes,
                                  "confirmed_resume_changes": resume_changes}
        state = await invoke_workflow(initial, resume=resume)
        interrupts = state.get("__interrupt__", [])
        async with sessions() as db:
            workflow = await db.get(AgentWorkflow, uuid.UUID(workflow_id))
            if workflow is None:
                return {"status": "missing"}
            if workflow.status == "cancelled":
                return {"status": "cancelled"}
            if interrupts:
                workflow.status = "waiting_approval"
                workflow.output_data = {"approval_required": True, "interrupt": "An explicit authenticated user decision is required."}
                workflow.current_node = "human_approval"
                db.add(AgentWorkflowEvent(workflow_id=workflow.id, node="human_approval", status="waiting_approval",
                    summary="Workflow paused and saved until the authenticated user approves or rejects the requested action."))
            else:
                workflow.status = "completed"
                workflow.output_data = state.get("result", {"summary": "Workflow completed."})
                workflow.intent = state.get("intent", workflow.intent)
                workflow.current_node = "completed"
                workflow.completed_at = datetime.now(timezone.utc)
            await db.commit()
        return {"status": "waiting_approval" if interrupts else "completed"}
    except WorkflowCancelled:
        return {"status": "cancelled"}
    finally:
        await engine.dispose()
        reset_workflow_sessions(session_token)


async def _mark_retry(workflow_id: str, retry_count: int, maximum: int) -> None:
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as db:
            workflow = await db.get(AgentWorkflow, uuid.UUID(workflow_id))
            if workflow is not None and workflow.status != "cancelled":
                workflow.status = "retrying" if retry_count < maximum else "failed"
                workflow.error_code = "workflow_execution_failed"
                workflow.retry_count = retry_count + 1
                if retry_count >= maximum:
                    workflow.completed_at = datetime.now(timezone.utc)
                await db.commit()
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="app.workers.agent_tasks.run_agent_workflow", max_retries=3,
                soft_time_limit=600, time_limit=660)
def run_agent_workflow(self, workflow_id: str):
    try:
        return asyncio.run(_execute(workflow_id, retry_count=self.request.retries or 0))
    except Exception as exc:
        logger.exception("Agent workflow execution failed for %s", workflow_id)
        retry_count = self.request.retries or 0
        asyncio.run(_mark_retry(workflow_id, retry_count, self.max_retries))
        if retry_count < self.max_retries:
            raise self.retry(exc=exc, countdown=min(5 * (2 ** retry_count), 60))
        return {"status": "failed", "error_code": "workflow_execution_failed"}


@celery_app.task(bind=True, name="app.workers.agent_tasks.resume_agent_workflow", max_retries=3,
                soft_time_limit=600, time_limit=660)
def resume_agent_workflow(self, workflow_id: str, approval_id: str, approved: bool):
    try:
        return asyncio.run(_execute(workflow_id, resume={"approval_id": approval_id, "approved": approved},
                                    retry_count=self.request.retries or 0))
    except Exception as exc:
        logger.exception("Agent workflow resume failed for %s", workflow_id)
        retry_count = self.request.retries or 0
        asyncio.run(_mark_retry(workflow_id, retry_count, self.max_retries))
        if retry_count < self.max_retries:
            raise self.retry(exc=exc, countdown=min(5 * (2 ** retry_count), 60))
        return {"status": "failed", "error_code": "workflow_execution_failed"}

