"""PDF text extraction."""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass

import pdfplumber

logger = logging.getLogger(__name__)


class PDFExtractionError(Exception):
    """Raised with a message that is safe to show to the user."""


@dataclass(frozen=True)
class ExtractedPDF:
    text: str
    page_count: int
    pages: tuple[str, ...] = ()  # cleaned text of each page, in order (index 0 is page 1)

    @property
    def word_count(self) -> int:
        return len(self.text.split())


def clean_text(raw: str) -> str:
    """Normalise extracted text: re-join hyphenated words, fix whitespace."""
    text = raw.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
    return text.strip()


def extract_pdf(data: bytes, max_pages: int = 200) -> ExtractedPDF:
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            page_count = len(pdf.pages)
            if page_count == 0:
                raise PDFExtractionError("This PDF has no pages.")
            if page_count > max_pages:
                raise PDFExtractionError(
                    f"This PDF has {page_count} pages. The limit is {max_pages} pages."
                )
            parts = []
            for page in pdf.pages:
                parts.append(page.extract_text() or "")
                # Release per-page caches immediately; otherwise memory grows with every page.
                page.flush_cache()
                page.close()
    except PDFExtractionError:
        raise
    except Exception as exc:
        logger.warning("PDF could not be read: %s", exc)
        raise PDFExtractionError(
            "Could not read this PDF. It may be corrupted or password-protected."
        ) from exc

    text = clean_text("\n\n".join(parts))
    if not text:
        raise PDFExtractionError(
            "No selectable text found. This looks like a scanned PDF, and scanned PDFs are not supported yet."
        )
    return ExtractedPDF(text=text, page_count=page_count, pages=tuple(clean_text(p) for p in parts))
