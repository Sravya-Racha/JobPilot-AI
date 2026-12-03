import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import require_active_user
from app.db.session import get_db
from app.models.agent_workflow import AgentApproval, AgentWorkflow, AgentWorkflowEvent
from app.models.user import User
from app.schemas.agent import (
    AgentApprovalDecision, AgentApprovalRead, AgentCancelRead, AgentWorkflowCreate,
    AgentWorkflowDetail, AgentWorkflowEventRead, AgentWorkflowPage, AgentWorkflowRead,
)

router = APIRouter(prefix="/agent/workflows", tags=["agent-workflows"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Agent workflow not found")


async def _owned_workflow(db: AsyncSession, workflow_id: uuid.UUID, user: User,
                          for_update: bool = False) -> AgentWorkflow:
    query = select(AgentWorkflow).where(AgentWorkflow.id == workflow_id, AgentWorkflow.user_id == user.id)
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    workflow = result.scalar_one_or_none()
    if workflow is None:
        raise _not_found()
    return workflow


@router.post("", response_model=AgentWorkflowRead, status_code=status.HTTP_202_ACCEPTED)
async def start_workflow(
    payload: AgentWorkflowCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
    idempotency_header: str | None = Header(default=None, alias="Idempotency-Key"),
) -> AgentWorkflow:
    idempotency_key = payload.idempotency_key or idempotency_header
    if payload.idempotency_key and idempotency_header and payload.idempotency_key != idempotency_header:
        raise HTTPException(status_code=422, detail="Idempotency key values do not match")
    if idempotency_key:
        existing_result = await db.execute(select(AgentWorkflow).where(
            AgentWorkflow.user_id == user.id, AgentWorkflow.idempotency_key == idempotency_key
        ))
        existing = existing_result.scalar_one_or_none()
        if existing is not None:
            return existing
    workflow = AgentWorkflow(user_id=user.id, task_text=payload.task, idempotency_key=idempotency_key,
                             input_data={
                                 "job_ids": [str(item) for item in payload.job_ids],
                                 "profile_changes": payload.profile_changes.model_dump(mode="json", exclude_unset=True) if payload.profile_changes else None,
                                 "confirmed_resume_changes": payload.confirmed_resume_changes.model_dump(mode="json", exclude_unset=True) if payload.confirmed_resume_changes else None,
                             }, status="queued")
    try:
        db.add(workflow)
        await db.commit()
        await db.refresh(workflow)
    except IntegrityError:
        await db.rollback()
        if idempotency_key:
            existing_result = await db.execute(select(AgentWorkflow).where(
                AgentWorkflow.user_id == user.id, AgentWorkflow.idempotency_key == idempotency_key
            ))
            existing = existing_result.scalar_one_or_none()
            if existing is not None:
                return existing
        raise HTTPException(status_code=409, detail="Workflow could not be created") from None
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Workflow service is temporarily unavailable") from exc
    try:
        from app.workers.agent_tasks import run_agent_workflow
        task = run_agent_workflow.delay(str(workflow.id))
        workflow.celery_task_id = task.id
        await db.commit()
        await db.refresh(workflow)
    except Exception as exc:
        workflow.status = "failed"
        workflow.error_code = "workflow_queue_unavailable"
        workflow.completed_at = datetime.now(timezone.utc)
        await db.commit()
        raise HTTPException(status_code=503, detail="Workflow could not be queued; retry with the same idempotency key") from exc
    return workflow


@router.get("", response_model=AgentWorkflowPage)
async def list_workflows(
    page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> AgentWorkflowPage:
    try:
        result = await db.execute(select(AgentWorkflow).where(AgentWorkflow.user_id == user.id).order_by(AgentWorkflow.created_at.desc()))
        rows = list(result.scalars().all())
        start = (page - 1) * page_size
        return AgentWorkflowPage(items=rows[start:start + page_size], page=page, page_size=page_size, total=len(rows))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Workflow history is temporarily unavailable") from exc


@router.get("/{workflow_id}", response_model=AgentWorkflowDetail)
async def get_workflow(
    workflow_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> AgentWorkflowDetail:
    try:
        workflow = await _owned_workflow(db, workflow_id, user)
        events = list((await db.execute(select(AgentWorkflowEvent).where(
            AgentWorkflowEvent.workflow_id == workflow.id
        ).order_by(AgentWorkflowEvent.created_at.asc()))).scalars().all())
        approvals = list((await db.execute(select(AgentApproval).where(
            AgentApproval.workflow_id == workflow.id
        ).order_by(AgentApproval.created_at.asc()))).scalars().all())
        return AgentWorkflowDetail(
            id=workflow.id, status=workflow.status, intent=workflow.intent, current_node=workflow.current_node,
            error_code=workflow.error_code, created_at=workflow.created_at, updated_at=workflow.updated_at,
            completed_at=workflow.completed_at, output=workflow.output_data,
            events=[AgentWorkflowEventRead.model_validate(item, from_attributes=True) for item in events],
            approvals=[AgentApprovalRead.model_validate(item, from_attributes=True) for item in approvals],
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Workflow status is temporarily unavailable") from exc


@router.get("/{workflow_id}/output")
async def get_workflow_output(
    workflow_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> dict:
    workflow = await _owned_workflow(db, workflow_id, user)
    if workflow.output_data is None:
        raise HTTPException(status_code=409, detail="Workflow output is not available yet")
    return workflow.output_data


@router.post("/{workflow_id}/resume", response_model=AgentWorkflowRead, status_code=status.HTTP_202_ACCEPTED)
async def resume_workflow(
    workflow_id: uuid.UUID, payload: AgentApprovalDecision,
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> AgentWorkflow:
    try:
        workflow = await _owned_workflow(db, workflow_id, user, for_update=True)
        if workflow.status not in {"waiting_approval", "retrying"}:
            raise HTTPException(status_code=409, detail="Workflow is not waiting for approval")
        result = await db.execute(select(AgentApproval).where(
            AgentApproval.id == payload.approval_id, AgentApproval.workflow_id == workflow.id
        ).with_for_update())
        approval = result.scalar_one_or_none()
        if approval is None:
            raise HTTPException(status_code=404, detail="Pending approval request not found")
        requested_status = "approved" if payload.decision == "approve" else "rejected"
        if approval.status == "pending":
            approval.status = requested_status
            approval.reviewed_by = user.id
            approval.reviewed_at = datetime.now(timezone.utc)
            approval.decision_notes = payload.notes
        elif approval.status != requested_status:
            raise HTTPException(status_code=409, detail="A different approval decision has already been recorded")
        workflow.status = "queued"
        workflow.error_code = None
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Approval could not be recorded") from exc
    try:
        from app.workers.agent_tasks import resume_agent_workflow
        task = resume_agent_workflow.delay(str(workflow.id), str(approval.id), payload.decision == "approve")
        workflow.celery_task_id = task.id
        await db.commit()
        await db.refresh(workflow)
        return workflow
    except Exception as exc:
        await db.rollback()
        workflow.status = "retrying"
        workflow.error_code = "workflow_resume_queue_unavailable"
        await db.commit()
        raise HTTPException(status_code=503, detail="Approved decision was recorded, but workflow resume could not be queued") from exc


@router.post("/{workflow_id}/cancel", response_model=AgentCancelRead)
async def cancel_workflow(
    workflow_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> AgentCancelRead:
    try:
        workflow = await _owned_workflow(db, workflow_id, user, for_update=True)
        if workflow.status in {"completed", "failed", "cancelled"}:
            raise HTTPException(status_code=409, detail="Workflow can no longer be cancelled")
        workflow.status = "cancelled"
        workflow.error_code = None
        workflow.completed_at = datetime.now(timezone.utc)
        workflow.current_node = "cancelled"
        db.add(AgentWorkflowEvent(workflow_id=workflow.id, node="cancelled", status="cancelled",
                                  summary="Workflow cancellation was requested by the authenticated user."))
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Workflow cancellation could not be recorded") from exc
    if workflow.celery_task_id:
        try:
            from app.workers.celery_app import celery_app
            celery_app.control.revoke(workflow.celery_task_id, terminate=False)
        except Exception:
            # Persisted cancellation is authoritative; running graph nodes also check it cooperatively.
            pass
    return AgentCancelRead(id=workflow.id, status=workflow.status, message="Workflow cancellation recorded")
