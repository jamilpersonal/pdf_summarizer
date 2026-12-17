"""Upload a PDF, read results, edit notes, delete."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user, get_owned_document
from app.models import Document, DocumentChunk, User
from app.ratelimit import RateLimiter
from app.schemas import DocumentOut, NotesUpdate
from app.services.extraction import PDFExtractionError, extract_pdf
from app.services.retrieval import build_chunks
from app.services.summarizer import summarize

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/api/documents", tags=["documents"])
upload_limiter = RateLimiter("upload", settings.rate_limit_upload)

_CHUNK = 1024 * 1024


def _read_limited(upload: UploadFile, limit: int) -> bytes:
    """Read the upload in chunks and stop as soon as it exceeds the size limit."""
    data = bytearray()
    while True:
        block = upload.file.read(_CHUNK)
        if not block:
            break
        data.extend(block)
        if len(data) > limit:
            raise HTTPException(
                status_code=413,
                detail=f"That file is too large. The limit is {settings.max_upload_mb} MB.",
            )
    return bytes(data)


_get_owned = get_owned_document


@router.post("/upload", response_model=DocumentOut, status_code=201, dependencies=[Depends(upload_limiter)])
def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    data = _read_limited(file, settings.max_upload_bytes)
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="That file is not a PDF.")

    try:
        extracted = extract_pdf(data, max_pages=settings.max_pages)
    except PDFExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    result = summarize(extracted.text)
    doc = Document(
        owner_id=user.id,
        filename=Path(file.filename or "document.pdf").name[:255],
        page_count=extracted.page_count,
        word_count=extracted.word_count,
        engine=result.engine,
        summary=result.summary,
        notes_json=json.dumps(result.notes),
        key_terms_json=json.dumps(result.key_terms),
        # The passages let the user chat with the document. The PDF file itself is not kept.
        chunks=[DocumentChunk(idx=c.idx, page=c.page, text=c.text) for c in build_chunks(extracted.pages)],
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    logger.info("document %s processed (%s pages, engine=%s)", doc.id, doc.page_count, doc.engine)
    return DocumentOut.from_document(doc)


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    docs = db.scalars(
        select(Document)
        .where(Document.owner_id == user.id)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(500)
    )
    return [DocumentOut.from_document(d) for d in docs]


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return DocumentOut.from_document(_get_owned(db, user, doc_id))


@router.put("/{doc_id}/notes", response_model=DocumentOut)
def update_notes(
    doc_id: int,
    payload: NotesUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Replace the notes with the user's edited version (ticked, starred, edited, added, removed)."""
    doc = _get_owned(db, user, doc_id)
    doc.notes_json = json.dumps([section.model_dump() for section in payload.notes])
    db.commit()
    db.refresh(doc)
    return DocumentOut.from_document(doc)


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.delete(_get_owned(db, user, doc_id))
    db.commit()
    return Response(status_code=204)
