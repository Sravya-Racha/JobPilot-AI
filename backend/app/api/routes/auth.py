import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import require_active_user
from app.core.config import settings
from app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    verify_password,
)
from app.db.session import get_db
from app.models.refresh_session import RefreshSession
from app.models.user import User
from app.schemas.auth import AccessTokenResponse, LoginRequest, RegisterRequest, UserRead
from app.services.notifications import create_registration_notification

router = APIRouter(prefix="/auth", tags=["authentication"])
REFRESH_COOKIE = "jobpilot_refresh"
_LOGIN_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid email or password",
    headers={"WWW-Authenticate": "Bearer"},
)


def _user_read(user: User) -> UserRead:
    return UserRead.model_validate(user, from_attributes=True)


def _token_response(user: User) -> AccessTokenResponse:
    access_token, expires_in = create_access_token(user.id)
    return AccessTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=_user_read(user),
    )


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE,
        path="/api/v1/auth",
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
    )


def _new_refresh_session(user_id: uuid.UUID, token: str, family_id: uuid.UUID | None = None) -> RefreshSession:
    return RefreshSession(
        user_id=user_id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hash_refresh_token(token),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


def _database_error() -> HTTPException:
    return HTTPException(status_code=503, detail="Authentication service is temporarily unavailable")


@router.post("/register", response_model=AccessTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccessTokenResponse:
    try:
        existing = await db.execute(select(User.id).where(User.email == payload.email))
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        user = User(
            email=payload.email,
            password_hash=await hash_password(payload.password),
            full_name=payload.full_name,
            role="candidate",
            is_active=True,
            is_verified=False,
        )
        refresh_token = new_refresh_token()
        db.add(user)
        await db.flush()
        db.add(_new_refresh_session(user.id, refresh_token))
        await create_registration_notification(db, user)
        await db.commit()
        await db.refresh(user)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_error() from exc
    _set_refresh_cookie(response, refresh_token)
    return _token_response(user)


@router.post("/login", response_model=AccessTokenResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> AccessTokenResponse:
    try:
        result = await db.execute(select(User).where(User.email == payload.email))
        user = result.scalar_one_or_none()
        if user is None:
            # Perform an Argon2 operation so unknown emails do not fail immediately.
            await hash_password(payload.password)
            raise _LOGIN_ERROR
        if not await verify_password(payload.password, user.password_hash) or not user.is_active:
            raise _LOGIN_ERROR
        refresh_token = new_refresh_token()
        db.add(_new_refresh_session(user.id, refresh_token))
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_error() from exc
    _set_refresh_cookie(response, refresh_token)
    return _token_response(user)


@router.post("/refresh", response_model=AccessTokenResponse)
async def refresh(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: AsyncSession = Depends(get_db),
) -> AccessTokenResponse:
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Refresh session is invalid")
    try:
        result = await db.execute(
            select(RefreshSession)
            .where(RefreshSession.token_hash == hash_refresh_token(refresh_token))
            .with_for_update()
        )
        session = result.scalar_one_or_none()
        if session is None:
            raise HTTPException(status_code=401, detail="Refresh session is invalid")
        now = datetime.now(timezone.utc)
        if session.revoked_at is not None:
            await db.execute(
                update(RefreshSession)
                .where(RefreshSession.family_id == session.family_id, RefreshSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await db.commit()
            raise HTTPException(status_code=401, detail="Refresh session is invalid")
        if session.expires_at <= now:
            session.revoked_at = now
            await db.commit()
            raise HTTPException(status_code=401, detail="Refresh session is expired")
        user = await db.get(User, session.user_id)
        if user is None or not user.is_active:
            session.revoked_at = now
            await db.commit()
            raise HTTPException(status_code=401, detail="Refresh session is invalid")
        next_token = new_refresh_token()
        replacement = _new_refresh_session(user.id, next_token, session.family_id)
        db.add(replacement)
        await db.flush()
        session.revoked_at = now
        session.replaced_by_id = replacement.id
        await db.commit()
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_error() from exc
    _set_refresh_cookie(response, next_token)
    return _token_response(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    db: AsyncSession = Depends(get_db),
) -> Response:
    try:
        if refresh_token:
            result = await db.execute(
                select(RefreshSession)
                .where(RefreshSession.token_hash == hash_refresh_token(refresh_token))
                .with_for_update()
            )
            session = result.scalar_one_or_none()
            if session is not None and session.revoked_at is None:
                session.revoked_at = datetime.now(timezone.utc)
                await db.commit()
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_error() from exc
    _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserRead)
async def get_me(user: User = Depends(require_active_user)) -> UserRead:
    return _user_read(user)
