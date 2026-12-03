import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.resume import Resume, ResumeParseResult
from app.services.resume_extraction import resume_extractor
from app.services.resume_parsers import (
    PARSER_VERSION,
    DocumentParsingError,
    parse_document,
)
from app.services.resume_storage import resume_storage
from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)
_task_engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    poolclass=NullPool,
)
TaskSession = async_sessionmaker(_task_engine, expire_on_commit=False)


async def _process_resume(
    resume_id: uuid.UUID,
    task_id: str,
    session_factory: Callable = TaskSession,
    storage=resume_storage,
    parser=parse_document,
    extractor=resume_extractor,
) -> dict[str, str]:
    async with session_factory() as db:
        result = await db.execute(select(Resume).where(Resume.id == resume_id).with_for_update())
        resume = result.scalar_one_or_none()
        if resume is None:
            return {"resume_id": str(resume_id), "status": "not_found"}
        if resume.processing_status == "completed":
            return {"resume_id": str(resume_id), "status": "completed"}
        if resume.processing_status == "failed":
            return {"resume_id": str(resume_id), "status": "failed"}
        now = datetime.now(timezone.utc)
        if resume.processing_status == "processing" and resume.processing_task_id != task_id:
            started = resume.processing_started_at
            stale_before = now - timedelta(minutes=settings.RESUME_PROCESSING_STALE_MINUTES)
            if started and started > stale_before:
                return {"resume_id": str(resume_id), "status": "processing"}

        resume.processing_status = "processing"
        resume.processing_started_at = now
        resume.processing_task_id = task_id
        await db.commit()

        try:
            content = await storage.read(resume.storage_key)
            parsed_document = await asyncio.to_thread(parser, content, resume.file_format)
            structured = await asyncio.to_thread(extractor.extract, parsed_document.text)
        except DocumentParsingError as exc:
            resume.processing_status = "failed"
            resume.processing_task_id = None
            db.add(
                ResumeParseResult(
                    resume_id=resume.id,
                    extracted_text=None,
                    structured_data=None,
                    parser_version=PARSER_VERSION,
                    processing_status="failed",
                    error_code=exc.code,
                    error_message=str(exc)[:500],
                )
            )
            await db.commit()
            return {"resume_id": str(resume_id), "status": "failed"}
        except Exception:
            await db.rollback()
            raise

        db.add(
            ResumeParseResult(
                resume_id=resume.id,
                extracted_text=parsed_document.text,
                structured_data=structured.model_dump(mode="json"),
                parser_version=PARSER_VERSION,
                processing_status="completed",
                error_code=None,
                error_message=None,
                page_count=parsed_document.page_count,
                document_metadata=parsed_document.metadata,
            )
        )
        resume.processing_status = "completed"
        resume.processing_task_id = None
        await db.commit()
        try:
            from app.workers.matching_tasks import evaluate_candidate_matches
            evaluate_candidate_matches.delay(str(resume.user_id))
        except Exception:
            logger.exception("Resume parsed but candidate matching could not be queued")
        return {"resume_id": str(resume_id), "status": "completed"}


async def _reset_for_retry(resume_id: uuid.UUID, task_id: str) -> None:
    async with TaskSession() as db:
        result = await db.execute(
            select(Resume).where(Resume.id == resume_id, Resume.processing_task_id == task_id)
        )
        resume = result.scalar_one_or_none()
        if resume and resume.processing_status == "processing":
            resume.processing_status = "pending"
            resume.processing_task_id = None
            await db.commit()


async def _mark_terminal_failure(resume_id: uuid.UUID, task_id: str) -> None:
    async with TaskSession() as db:
        result = await db.execute(select(Resume).where(Resume.id == resume_id).with_for_update())
        resume = result.scalar_one_or_none()
        if (
            resume is None
            or resume.processing_status in {"completed", "failed"}
            or (resume.processing_status == "processing" and resume.processing_task_id != task_id)
        ):
            return
        resume.processing_status = "failed"
        resume.processing_task_id = None
        db.add(
            ResumeParseResult(
                resume_id=resume.id,
                extracted_text=None,
                structured_data=None,
                parser_version=PARSER_VERSION,
                processing_status="failed",
                error_code="processing_error",
                error_message="Resume processing failed. Please upload the document again.",
            )
        )
        await db.commit()


async def _run_and_dispose(resume_id: uuid.UUID, task_id: str) -> dict[str, str]:
    try:
        return await _process_resume(resume_id, task_id)
    finally:
        await _task_engine.dispose()


@celery_app.task(bind=True, name="app.workers.resume_tasks.process_resume", max_retries=3)
def process_resume_task(self, resume_id: str) -> dict[str, str]:
    task_id = self.request.id or str(uuid.uuid4())
    parsed_id = uuid.UUID(resume_id)
    try:
        return asyncio.run(_run_and_dispose(parsed_id, task_id))
    except Exception as exc:
        retries = self.request.retries or 0
        if retries < self.max_retries:
            try:
                asyncio.run(_reset_for_retry(parsed_id, task_id))
            except SQLAlchemyError:
                logger.exception("Could not reset resume processing state before retry")
            raise self.retry(exc=exc, countdown=min(5 * (2 ** retries), 30))
        try:
            asyncio.run(_mark_terminal_failure(parsed_id, task_id))
        except Exception:
            logger.exception("Could not persist terminal resume processing failure")
        raise
