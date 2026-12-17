import json
from dataclasses import replace

import pytest

from app.config import get_settings
from app.services import summarizer
from app.services.summarizer import chunk_text, extractive_summary, split_sentences, summarize

from conftest import SAMPLE_PARAGRAPHS

TEXT = " ".join(SAMPLE_PARAGRAPHS)


def test_split_sentences():
    assert len(split_sentences("First one here. Second one here! Third one here?")) == 3


def test_extractive_summary_structure():
    result = extractive_summary(TEXT)
    assert result.engine == "extractive"
    assert 0 < len(result.summary) < len(TEXT)
    assert result.notes and all(n["heading"] and n["points"] for n in result.notes)
    assert "photosynthesis" in result.key_terms


def test_extractive_summary_handles_tiny_input():
    result = extractive_summary("Too short to rank.")
    assert result.summary == "Too short to rank."
    assert result.notes == []


def test_chunk_text_respects_limits():
    text = " ".join(f"Sentence number {i} talks about something useful." for i in range(400))
    chunks = chunk_text(text, size=2000, max_chunks=5)
    assert 1 < len(chunks) <= 5
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")


def test_chunk_text_single_chunk_for_short_text():
    assert chunk_text("short text", size=1000, max_chunks=4) == ["short text"]


def test_summarize_defaults_to_extractive_without_keys():
    assert summarize(TEXT).engine == "extractive"


def _llm_settings():
    return replace(get_settings(), llm_provider="anthropic", anthropic_api_key="test-key", chunk_chars=500, max_chunks=4)


def test_llm_path_parses_structured_json(monkeypatch):
    reply = json.dumps(
        {
            "summary": "Plants turn light into sugar.",
            "notes": [{"heading": "Light reactions", "points": ["Produce ATP", "Produce NADPH"]}],
            "key_terms": ["Calvin cycle", "Rubisco"],
        }
    )
    monkeypatch.setattr(summarizer, "_complete", lambda *args, **kwargs: f"```json\n{reply}\n```")
    result = summarize(TEXT, _llm_settings())
    assert result.engine == "anthropic"
    assert result.summary == "Plants turn light into sugar."
    assert result.notes[0]["points"] == ["Produce ATP", "Produce NADPH"]
    assert result.key_terms == ["Calvin cycle", "Rubisco"]


def test_llm_path_uses_map_reduce_for_long_documents(monkeypatch):
    calls = []

    def fake_complete(settings, provider, system, user, max_tokens):
        calls.append(system)
        return '{"summary": "Final.", "notes": [], "key_terms": []}' if system == summarizer.FINAL_SYSTEM else "partial"

    monkeypatch.setattr(summarizer, "_complete", fake_complete)
    result = summarize(TEXT * 3, _llm_settings())
    assert result.summary == "Final."
    assert calls.count(summarizer.CHUNK_SYSTEM) >= 2
    assert calls.count(summarizer.FINAL_SYSTEM) == 1


def test_llm_plain_text_reply_is_kept(monkeypatch):
    monkeypatch.setattr(summarizer, "_complete", lambda *a, **k: "Just a paragraph, not JSON.")
    result = summarize(TEXT, _llm_settings())
    assert result.summary == "Just a paragraph, not JSON."


def test_llm_failure_falls_back_to_extractive(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("API down")

    monkeypatch.setattr(summarizer, "_complete", boom)
    assert summarize(TEXT, _llm_settings()).engine == "extractive"
