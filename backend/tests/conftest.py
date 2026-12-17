"""Test configuration: isolated database, no network, offline summarizer."""
import io
import os
import tempfile
import textwrap

# Environment must be set before the app is imported.
_tmp = tempfile.mkdtemp(prefix="pdfsummarizer-tests-")
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": f"sqlite:///{_tmp}/test.db",
        "SECRET_KEY": "test-secret-key-for-tests-only-0123456789",
        "LLM_PROVIDER": "extractive",
        "OPENAI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "MAX_UPLOAD_MB": "1",
        "RATE_LIMIT_AUTH": "0",
        "RATE_LIMIT_UPLOAD": "0",
        "RATE_LIMIT_CHAT": "0",
    }
)

import pytest  # noqa: E402

SAMPLE_PARAGRAPHS = [
    "Photosynthesis is the process by which green plants convert light energy into chemical energy. "
    "Chlorophyll in the chloroplasts absorbs sunlight, mostly in the blue and red wavelengths. "
    "The light reactions produce ATP and NADPH, which power the next stage of photosynthesis.",
    "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose. "
    "Rubisco is the enzyme that captures carbon dioxide during the Calvin cycle. "
    "Glucose produced by photosynthesis is used for growth or stored as starch in the plant.",
    "Environmental factors such as light intensity, temperature and carbon dioxide concentration "
    "affect the rate of photosynthesis. Plants in dry climates close their stomata to save water, "
    "which limits carbon dioxide intake and slows photosynthesis.",
    "Photosynthesis also releases oxygen, which supports most life on Earth. "
    "Scientists study photosynthesis to improve crop yields and to design artificial leaves. "
    "Understanding the Calvin cycle and the light reactions remains central to plant biology.",
]


def make_pdf(paragraphs=None, pages=1, blank=False) -> bytes:
    """Build a small text PDF (or a page with no text when blank=True)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for _ in range(pages):
        if blank:
            pdf.rect(50, 50, 200, 200)
        else:
            y = 800
            for paragraph in paragraphs or SAMPLE_PARAGRAPHS:
                for line in textwrap.wrap(paragraph, width=90):
                    pdf.drawString(50, y, line)
                    y -= 15
                y -= 10
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.fixture
def pdf_factory():
    return make_pdf


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client):
    """Create a fresh user and return Authorization headers for them."""
    import uuid

    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    password = "correct horse battery"
    assert client.post("/api/auth/signup", json={"email": email, "password": password}).status_code == 201
    login = client.post("/api/auth/login", data={"username": email, "password": password})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}
