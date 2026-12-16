from fastapi import APIRouter

from app.core.config import settings

# Router every routes added here will be under the "health" tag
router = APIRouter(tags=["health"])

# Health check endpoint
@router.get("/health")
def health_check():
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "environment": settings.environment,
    }