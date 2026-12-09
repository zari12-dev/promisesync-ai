from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_session

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Simple check that the server is running."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
    }


@router.get("/health/ready")
def ready(session: Session = Depends(get_session)) -> dict[str, str]:
    """Also checks the database answers.

    Used as the deployment health check, and by the keep-alive ping: a free
    database pauses itself when nothing talks to it, so the ping has to reach
    the database rather than only the web process.
    """
    session.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}
