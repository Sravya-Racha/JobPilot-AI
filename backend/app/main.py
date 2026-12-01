from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.api.routes.health import router as health_router
from app.api.routes.profiles import router as profiles_router

app = FastAPI(title=settings.APP_NAME, version="0.1.0", description="JobPilot AI API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(health_router, prefix="/api/v1")
app.include_router(profiles_router, prefix="/api/v1")


@app.get("/", tags=["root"])
async def root():
    return {"name": settings.APP_NAME, "status": "running", "docs": "/docs"}
