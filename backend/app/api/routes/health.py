
from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Simple check that the server is running."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
    }
