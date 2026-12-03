from contextvars import ContextVar
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import AsyncSessionLocal

_workflow_sessions: ContextVar[async_sessionmaker[AsyncSession] | None] = ContextVar("workflow_sessions", default=None)


def set_workflow_sessions(factory: async_sessionmaker[AsyncSession]):
    return _workflow_sessions.set(factory)


def reset_workflow_sessions(token) -> None:
    _workflow_sessions.reset(token)


@asynccontextmanager
async def workflow_session():
    factory = _workflow_sessions.get() or AsyncSessionLocal
    async with factory() as db:
        yield db
