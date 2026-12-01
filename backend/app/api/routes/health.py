import httpx
from fastapi import APIRouter
from sqlalchemy import text
from redis.asyncio import Redis

from app.core.config import settings
from app.db.session import engine

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    checks = {"database": "unknown", "redis": "unknown", "ollama": "not_checked"}
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "unavailable"

    try:
        client = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        await client.ping()
        await client.aclose()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "unavailable"

    try:
        async with httpx.AsyncClient(timeout=3) as client:
            response = await client.get(f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/tags")
            response.raise_for_status()
            data = response.json()
            models = [item.get("name") for item in data.get("models", [])]
            checks["ollama"] = "ok" if any(
                name and name.split(":")[0] == settings.OLLAMA_MODEL.split(":")[0]
                for name in models
            ) else "reachable_model_missing"
    except Exception:
        checks["ollama"] = "unavailable"

    overall = "ok" if checks["database"] == "ok" and checks["redis"] == "ok" else "degraded"
    return {"status": overall, "checks": checks, "llm_provider": settings.LLM_PROVIDER}
