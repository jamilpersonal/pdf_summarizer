"""Health check and public configuration."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.database import get_db

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "database unavailable"})
    return {"status": "ok", "version": __version__}


@router.get("/config")
def public_config():
    settings = get_settings()
    provider = settings.resolved_provider
    return {
        "max_upload_mb": settings.max_upload_mb,
        "ai_enabled": provider != "extractive",
        "provider": provider,
    }
