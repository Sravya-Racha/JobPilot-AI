import logging
import ntpath
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.api.dependencies.auth import require_active_user
from app.core.config import settings
from app.db.session import get_db
from app.models.resume import Resume, ResumeParseResult
from app.models.user import User
from app.schemas.resume import (
    ResumeParseResultRead,
    ResumeRead,
    ResumeStatusRead,
    ResumeUploadResponse,
)
from app.schemas.matching import ResumeConfirmedData
from app.services.resume_storage import (
    InvalidResumeFile,
    ResumeTooLarge,
    ResumeStorageError,
    resume_storage,
)
from app.workers.resume_tasks import PARSER_VERSION, process_resume_task


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/resumes", tags=["resumes"])
_MIME_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _storage_unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Resume storage is temporarily unavailable")


async def _get_resume(db: AsyncSession, resume_id: uuid.UUID, user: User) -> Resume:
    result = await db.execute(select(Resume).where(Resume.id == resume_id))
    resume = result.scalar_one_or_none()
    if resume is None or (user.role != "admin" and resume.user_id != user.id):
        raise HTTPException(status_code=404, detail="Resume not found")
    return resume


async def _latest_parse_result(db: AsyncSession, resume_id: uuid.UUID) -> ResumeParseResult | None:
    result = await db.execute(
        select(ResumeParseResult)
        .where(ResumeParseResult.resume_id == resume_id)
        .order_by(ResumeParseResult.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


@router.post("", response_model=ResumeUploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_resume(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> ResumeUploadResponse:
    supplied_name = file.filename or ""
    filename = ntpath.basename(supplied_name.replace("/", "\\"))
    filename = "".join(char for char in filename if char >= " " and char != "\x7f").strip()
    if not filename or len(filename) > 255:
        raise HTTPException(status_code=400, detail="A valid filename of at most 255 characters is required")
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in _MIME_TYPES:
        raise HTTPException(status_code=415, detail="Only PDF and DOCX resumes are supported")
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != _MIME_TYPES[extension]:
        raise HTTPException(status_code=415, detail="The uploaded file MIME type does not match its extension")

    try:
        storage_key, file_size, checksum = await resume_storage.store_upload(file, extension)
    except ResumeTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except InvalidResumeFile as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ResumeStorageError as exc:
        logger.exception("Resume upload storage rejected the file")
        raise _storage_unavailable() from exc
    finally:
        await file.close()

    resume = Resume(
        user_id=user.id,
        original_filename=filename,
        storage_key=storage_key,
        file_format=extension,
        file_size=file_size,
        sha256=checksum,
        processing_status="pending",
    )
    try:
        db.add(resume)
        await db.commit()
        await db.refresh(resume)
    except IntegrityError as exc:
        await db.rollback()
        await resume_storage.delete(storage_key)
        raise HTTPException(status_code=409, detail="Resume could not be registered") from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        await resume_storage.delete(storage_key)
        raise HTTPException(status_code=503, detail="Resume database is temporarily unavailable") from exc

    try:
        task = process_resume_task.delay(str(resume.id))
        task_id = task.id
    except Exception as exc:
        logger.exception("Resume parsing could not be queued")
        resume.processing_status = "failed"
        db.add(
            ResumeParseResult(
                resume_id=resume.id,
                parser_version=PARSER_VERSION,
                processing_status="failed",
                error_code="queue_unavailable",
                error_message="Resume processing could not be queued. Please upload it again later.",
            )
        )
        try:
            await db.commit()
        except SQLAlchemyError as db_exc:
            await db.rollback()
            raise HTTPException(status_code=503, detail="Resume processing service is unavailable") from db_exc
        task_id = None

    return ResumeUploadResponse.model_validate(resume, from_attributes=True).model_copy(update={"task_id": task_id})


@router.get("", response_model=list[ResumeRead])
async def list_resumes(
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)
) -> list[Resume]:
    try:
        query = select(Resume)
        if user.role != "admin":
            query = query.where(Resume.user_id == user.id)
        result = await db.execute(query.order_by(Resume.uploaded_at.desc()))
        return list(result.scalars().all())
    except SQLAlchemyError as exc:
        raise _storage_unavailable() from exc


@router.get("/{resume_id}", response_model=ResumeRead)
async def get_resume(
    resume_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> Resume:
    try:
        return await _get_resume(db, resume_id, user)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise _storage_unavailable() from exc


@router.get("/{resume_id}/status", response_model=ResumeStatusRead)
async def get_resume_status(
    resume_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> ResumeStatusRead:
    try:
        resume = await _get_resume(db, resume_id, user)
        parsed = await _latest_parse_result(db, resume.id)
        return ResumeStatusRead(
            resume_id=resume.id,
            processing_status=resume.processing_status,
            uploaded_at=resume.uploaded_at,
            updated_at=resume.updated_at,
            error_code=parsed.error_code if parsed else None,
            error_message=parsed.error_message if parsed else None,
            parser_version=parsed.parser_version if parsed else None,
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise _storage_unavailable() from exc


@router.get("/{resume_id}/parsed-data", response_model=ResumeParseResultRead)
async def get_parsed_resume_data(
    resume_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> ResumeParseResult:
    try:
        resume = await _get_resume(db, resume_id, user)
        if resume.processing_status in {"pending", "processing"}:
            raise HTTPException(status_code=409, detail="Resume parsing is still in progress")
        parsed = await _latest_parse_result(db, resume.id)
        if parsed is None:
            raise HTTPException(status_code=404, detail="Resume parse result not found")
        return parsed
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise _storage_unavailable() from exc


@router.put("/{resume_id}/parsed-data/confirm")
async def confirm_parsed_resume_data(
    resume_id: uuid.UUID,
    payload: ResumeConfirmedData,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> dict[str, str]:
    if not payload.model_fields_set:
        raise HTTPException(status_code=422, detail="Confirm at least one reviewed resume field")
    try:
        resume = await _get_resume(db, resume_id, user)
        if resume.processing_status != "completed":
            raise HTTPException(status_code=409, detail="Only a successfully parsed resume can be confirmed")
        parsed = await _latest_parse_result(db, resume.id)
        if parsed is None or parsed.processing_status != "completed":
            raise HTTPException(status_code=404, detail="Completed resume data not found")
        confirmed = payload.model_dump(mode="json", exclude_unset=True)
        confirmed["confirmed_by_candidate"] = True
        parsed.confirmed_at = datetime.now(timezone.utc)
        confirmed["confirmed_at"] = parsed.confirmed_at.isoformat()
        parsed.confirmed_data = confirmed
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _storage_unavailable() from exc
    try:
        from app.workers.matching_tasks import evaluate_candidate_matches
        evaluate_candidate_matches.delay(str(user.id))
    except Exception:
        logger.exception("Confirmed resume data saved but matching could not be queued")
    return {"status": "confirmed", "resume_id": str(resume.id)}


@router.get("/{resume_id}/download")
async def download_resume(
    resume_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> Response:
    try:
        resume = await _get_resume(db, resume_id, user)
        content = await resume_storage.read(resume.storage_key)
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Resume file is unavailable") from exc
    except (SQLAlchemyError, ResumeStorageError) as exc:
        raise _storage_unavailable() from exc
    filename = quote(resume.original_filename, safe="")
    return Response(
        content=content,
        media_type=_MIME_TYPES[resume.file_format],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> Response:
    try:
        resume = await _get_resume(db, resume_id, user)
        storage_key = resume.storage_key
        await db.delete(resume)
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _storage_unavailable() from exc
    try:
        await resume_storage.delete(storage_key)
    except ResumeStorageError:
        logger.exception("Deleted resume row but private file cleanup failed")
    try:
        from app.workers.matching_tasks import evaluate_candidate_matches
        evaluate_candidate_matches.delay(str(user.id))
    except Exception:
        logger.exception("Resume deleted but candidate matching could not be queued")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
