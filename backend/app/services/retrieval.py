"""Split a document into page-tagged passages and find the ones relevant to a question.

This is plain BM25 ranking with a light stemmer. It needs no extra packages and
no embedding model, so chat retrieval works the same offline and with an LLM.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from app.services.summarizer import STOPWORDS, split_sentences

CHUNK_TARGET = 900  # characters per passage, aim
CHUNK_MAX = 1400  # hard cap for a single passage

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]*")


@dataclass(frozen=True)
class Chunk:
    idx: int
    page: int
    text: str


def stem(word: str) -> str:
    """Very small suffix stripper so 'processes' and 'process' match."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    for suffix in ("ing", "edly", "ed", "es"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = (w.lower().strip("'-") for w in _TOKEN.findall(text))
    return [stem(w) for w in words if len(w) > 1 and w not in STOPWORDS]


def build_chunks(pages: Sequence[str], target: int = CHUNK_TARGET) -> list[Chunk]:
    """Cut each page into passages on sentence boundaries. A passage never spans pages."""
    chunks: list[Chunk] = []

    def flush(page_no: int, parts: list[str]) -> None:
        if parts:
            chunks.append(Chunk(idx=len(chunks), page=page_no, text=" ".join(parts)))

    for page_no, page_text in enumerate(pages, start=1):
        if not page_text.strip():
            continue
        current: list[str] = []
        length = 0
        for sentence in split_sentences(page_text) or [page_text]:
            while len(sentence) > CHUNK_MAX:  # one enormous "sentence"
                flush(page_no, current)
                current, length = [], 0
                flush(page_no, [sentence[:CHUNK_MAX]])
                sentence = sentence[CHUNK_MAX:]
            if current and length + len(sentence) + 1 > target:
                flush(page_no, current)
                current, length = [], 0
            current.append(sentence)
            length += len(sentence) + 1
        flush(page_no, current)
    return chunks


class Index:
    """BM25 index over a list of chunks. Cheap to build, so it is built per request."""

    K1 = 1.5
    B = 0.75

    def __init__(self, chunks: Sequence[Chunk]) -> None:
        self.chunks = list(chunks)
        self._tf = [Counter(tokenize(c.text)) for c in self.chunks]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 0.0
        df: Counter[str] = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(self.chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def search(self, query: str, k: int = 6) -> list[tuple[Chunk, float]]:
        terms = set(tokenize(query))
        if not terms or not self.chunks:
            return []
        scored: list[tuple[Chunk, float]] = []
        for chunk, tf, length in zip(self.chunks, self._tf, self._len):
            score = 0.0
            for term in terms:
                freq = tf.get(term)
                if not freq:
                    continue
                norm = freq + self.K1 * (1 - self.B + self.B * length / (self._avg or 1))
                score += self._idf.get(term, 0.0) * freq * (self.K1 + 1) / norm
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]
