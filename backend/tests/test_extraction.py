import pytest

from app.services.extraction import PDFExtractionError, clean_text, extract_pdf


def test_clean_text_rejoins_hyphenated_words_and_lines():
    raw = "The photo-\nsynthesis process\nneeds light.\n\n\n\nNext paragraph."
    assert clean_text(raw) == "The photosynthesis process needs light.\n\nNext paragraph."


def test_extract_text_pdf(pdf_factory):
    result = extract_pdf(pdf_factory(pages=2))
    assert result.page_count == 2
    assert "Calvin cycle" in result.text
    assert result.word_count > 50


def test_blank_pdf_is_reported_as_scanned(pdf_factory):
    with pytest.raises(PDFExtractionError, match="scanned"):
        extract_pdf(pdf_factory(blank=True))


def test_page_limit_is_enforced(pdf_factory):
    with pytest.raises(PDFExtractionError, match="limit"):
        extract_pdf(pdf_factory(pages=3), max_pages=2)


def test_corrupted_pdf_is_reported():
    with pytest.raises(PDFExtractionError, match="Could not read"):
        extract_pdf(b"%PDF-1.4 this is not really a pdf")
