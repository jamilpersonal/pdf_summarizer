"""Chat with a document, and flashcards generated from it."""
from __future__ import annotations

import json
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.deps import get_current_user, get_owned_document
from app.models import ChatMessage, DocumentChunk, User
from app.ratelimit import RateLimiter
from app.schemas import ChatMessageOut, ChatRequest, ChatTurn, FlashcardOut, FlashcardsOut
from app.services.chat import answer_question
from app.services.flashcards import make_flashcards
from app.services.retrieval import Chunk

settings = get_settings()

router = APIRouter(prefix="/api/documents", tags=["chat"])
chat_limiter = RateLimiter("chat", settings.rate_limit_chat)

MAX_MESSAGES_PER_DOCUMENT = 500
HISTORY_FOR_MODEL = 8


def _load_chunks(db: Session, doc_id: int) -> list[Chunk]:
    rows = db.scalars(
        select(DocumentChunk).where(DocumentChunk.document_id == doc_id).order_by(DocumentChunk.idx)
    )
    return [Chunk(idx=r.idx, page=r.page, text=r.text) for r in rows]


@router.get("/{doc_id}/chat", response_model=list[ChatMessageOut])
def get_chat(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_owned_document(db, user, doc_id)
    rows = db.scalars(
        select(ChatMessage).where(ChatMessage.document_id == doc.id).order_by(ChatMessage.id).limit(MAX_MESSAGES_PER_DOCUMENT)
    )
    return [ChatMessageOut.from_message(m) for m in rows]


@router.post("/{doc_id}/chat", response_model=ChatTurn, dependencies=[Depends(chat_limiter)])
def ask(
    doc_id: int,
    payload: ChatRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = get_owned_document(db, user, doc_id)
    chunks = _load_chunks(db, doc.id)
    if not chunks:
        raise HTTPException(
            status_code=409,
            detail="This document was added before chat existed. Upload it again to chat with it.",
        )
    stored = db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.document_id == doc.id)) or 0
    if stored >= MAX_MESSAGES_PER_DOCUMENT:
        raise HTTPException(status_code=409, detail="This chat is full. Clear it to keep asking questions.")

    recent = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.document_id == doc.id)
        .order_by(ChatMessage.id.desc())
        .limit(HISTORY_FOR_MODEL)
    ).all()
    history = [{"role": m.role, "content": m.content} for m in reversed(recent)]

    result = answer_question(
        payload.message,
        history,
        chunks,
        doc.summary,
        json.loads(doc.key_terms_json or "[]"),
    )

    question = ChatMessage(document_id=doc.id, role="user", content=payload.message)
    reply = ChatMessage(
        document_id=doc.id,
        role="assistant",
        content=result.text,
        sources_json=json.dumps([asdict(s) for s in result.sources]),
        engine=result.engine,
    )
    db.add(question)
    db.flush()  # the user message gets the lower id
    db.add(reply)
    db.commit()
    db.refresh(question)
    db.refresh(reply)
    return ChatTurn(user=ChatMessageOut.from_message(question), assistant=ChatMessageOut.from_message(reply))


@router.delete("/{doc_id}/chat", status_code=204)
def clear_chat(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_owned_document(db, user, doc_id)
    for message in db.scalars(select(ChatMessage).where(ChatMessage.document_id == doc.id)):
        db.delete(message)
    db.commit()
    return Response(status_code=204)


@router.post("/{doc_id}/flashcards", response_model=FlashcardsOut, dependencies=[Depends(chat_limiter)])
def flashcards(doc_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = get_owned_document(db, user, doc_id)
    cards, engine = make_flashcards(
        _load_chunks(db, doc.id),
        doc.summary,
        json.loads(doc.notes_json or "[]"),
        json.loads(doc.key_terms_json or "[]"),
    )
    return FlashcardsOut(engine=engine, cards=[FlashcardOut(**asdict(c)) for c in cards])
