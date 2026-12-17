"""Request and response shapes."""
from __future__ import annotations

import json
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

if TYPE_CHECKING:  # avoid importing the database layer just for type hints
    from app.models import ChatMessage, Document


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --------------------------------------------------------------------------- #
# Notes. Points are objects so users can tick, star and edit them. Notes saved
# by earlier versions stored plain strings, which are still accepted.
# --------------------------------------------------------------------------- #

class NotePoint(BaseModel):
    text: str
    done: bool = False
    starred: bool = False


class NoteSection(BaseModel):
    heading: str
    points: list[NotePoint]

    @field_validator("points", mode="before")
    @classmethod
    def _coerce_points(cls, value):
        return [{"text": p} if isinstance(p, str) else p for p in (value or [])]


class NotePointIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=800)
    done: bool = False
    starred: bool = False


class NoteSectionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    heading: str = Field(min_length=1, max_length=200)
    points: list[NotePointIn] = Field(max_length=60)


class NotesUpdate(BaseModel):
    notes: list[NoteSectionIn] = Field(max_length=40)


class DocumentOut(BaseModel):
    id: int
    filename: str
    page_count: int
    word_count: int
    engine: str
    summary: str
    notes: list[NoteSection]
    key_terms: list[str]
    created_at: datetime

    @classmethod
    def from_document(cls, doc: "Document") -> "DocumentOut":
        return cls(
            id=doc.id,
            filename=doc.filename,
            page_count=doc.page_count,
            word_count=doc.word_count,
            engine=doc.engine,
            summary=doc.summary,
            notes=json.loads(doc.notes_json or "[]"),
            key_terms=json.loads(doc.key_terms_json or "[]"),
            created_at=doc.created_at,
        )


# --------------------------------------------------------------------------- #
# Chat and flashcards
# --------------------------------------------------------------------------- #

class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=1000)


class SourceOut(BaseModel):
    page: int
    text: str


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    sources: list[SourceOut]
    engine: str
    created_at: datetime

    @classmethod
    def from_message(cls, message: "ChatMessage") -> "ChatMessageOut":
        return cls(
            id=message.id,
            role=message.role,
            content=message.content,
            sources=json.loads(message.sources_json or "[]"),
            engine=message.engine or "",
            created_at=message.created_at,
        )


class ChatTurn(BaseModel):
    user: ChatMessageOut
    assistant: ChatMessageOut


class FlashcardOut(BaseModel):
    question: str
    answer: str
    page: int | None = None


class FlashcardsOut(BaseModel):
    engine: str
    cards: list[FlashcardOut]
