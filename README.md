# AI-Powered PDF Summarization and Note Generation System

![CI](https://github.com/YOUR-USERNAME/ai-pdf-summarizer/actions/workflows/ci.yml/badge.svg)

A web application that turns long PDFs into a short summary, interactive revision notes and key terms, and lets you chat with the document. Upload a PDF, then read the summary, tick off and edit the notes, revise with flashcards, and ask questions. Every answer shows the pages it came from.

Built for students, researchers and professionals who need to review a lot of material quickly.

## Features

- Upload PDFs by drag and drop or file picker
- Text extraction with `pdfplumber`, cleaned up for hyphenation and line breaks
- AI summary, notes grouped under headings, and key terms, using Anthropic or OpenAI
- Offline fallback: if no API key is set, or the AI call fails, a sentence-ranking summarizer still produces a result
- Long documents are split into chunks, summarised in parallel, then merged
- Personal library with accounts, search, a Basic/AI filter and delete
- **Chat with the PDF**: ask anything. Answers cite page numbers and show the matching passages. With an AI key the assistant writes the answer from the document and, if the document does not cover the question, says so and adds a clearly labelled general-knowledge answer. Without a key it returns the best matching sentences from the document and never invents anything
- **Interactive notes**: tick points as reviewed (progress bar), star, edit, delete, add your own points and sections, filter by Starred or To review. Changes save automatically
- **Flashcards**: question and answer cards from an AI key, or fill-in-the-blank cards built from key terms offline. Flip, shuffle, mark Got it or Review again, keyboard shortcuts
- "Ask" button on every note point and key term sends it to the chat
- Copy any tab, download summary, notes (with ticks) and your Q&A as `.md`
- Uploaded PDF files are not kept. The extracted text is stored as page-tagged passages so you can chat with it, and it is deleted with the document

## Privacy

- The PDF file is not saved. The framework may spool a large upload to a temporary file, which is deleted when the request ends.
- The extracted text, summary, notes and chat are saved in your database, tied to your account, and removed when you delete the document.
- If an AI key is configured, parts of the document text and your questions are sent to that provider to write summaries and answers. Without a key nothing leaves your server.

## How it works

```mermaid
flowchart LR
    U[Browser] -->|PDF upload| A[FastAPI]
    A --> X[Text extraction]
    X --> C[Chunking]
    C --> L{LLM configured?}
    L -->|yes| M[Anthropic / OpenAI]
    L -->|no or failure| E[Extractive summarizer]
    M --> R[Summary, notes, key terms]
    E --> R
    R --> D[(Database)]
    R --> U
    X --> P[Page-tagged passages]
    P --> D
    U -->|question| Q[BM25 retrieval]
    D --> Q
    Q --> L2{LLM configured?}
    L2 -->|yes| M2[Answer with page citations]
    L2 -->|no| E2[Best matching sentences]
    M2 --> U
    E2 --> U
```

## Tech stack

| Layer | Choice |
| --- | --- |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 |
| Database | SQLite for development, PostgreSQL in Docker and production |
| Auth | scrypt password hashing, JWT bearer tokens |
| PDF | pdfplumber |
| AI | Anthropic or OpenAI SDK, selected by environment variables |
| Retrieval | Pure-Python BM25 over page-tagged passages, no extra packages or embedding model |
| Frontend | Plain HTML, CSS and JavaScript, served by the backend |
| Tooling | pytest, Docker, GitHub Actions |

## Quick start

### Option 1: Python

```bash
git clone https://github.com/YOUR-USERNAME/ai-pdf-summarizer.git
cd ai-pdf-summarizer

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r backend/requirements-dev.txt

cp .env.example .env              # Windows: copy .env.example .env
cd backend
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs are at http://127.0.0.1:8000/api/docs.

With no API key the app runs in basic mode. Add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` to `.env` for AI-written summaries.

### Option 2: Docker Compose (app + PostgreSQL)

```bash
cp .env.example .env
# set SECRET_KEY (see below) and, optionally, an API key
docker compose up --build
```

Generate a secret key:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Configuration

All settings are environment variables. See [`.env.example`](.env.example) for the full list.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | Set to `production` to enforce a strong `SECRET_KEY` and enable HSTS |
| `SECRET_KEY` | dev value | Signs login tokens. Required (32+ chars) in production |
| `DATABASE_URL` | SQLite file | Use a PostgreSQL URL in production |
| `LLM_PROVIDER` | `auto` | `auto`, `anthropic`, `openai` or `extractive` |
| `LLM_MODEL` | provider default | Override the model name |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | empty | Enables AI summaries |
| `MAX_UPLOAD_MB` / `MAX_PAGES` | 15 / 200 | Upload limits |
| `RATE_LIMIT_AUTH` / `RATE_LIMIT_UPLOAD` / `RATE_LIMIT_CHAT` | 10 / 10 / 30 | Requests per minute per IP, 0 disables |
| `CORS_ORIGINS` | empty | Only needed if the frontend lives on another domain |

## API

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/auth/signup` | Create an account (`email`, `password`) |
| POST | `/api/auth/login` | Form login, returns a bearer token |
| GET | `/api/auth/me` | Current user |
| POST | `/api/documents/upload` | Upload a PDF (`multipart`, field `file`) and get the summary |
| GET | `/api/documents` | List your documents |
| GET | `/api/documents/{id}` | One document |
| PUT | `/api/documents/{id}/notes` | Save edited notes (ticked, starred, added, removed) |
| GET | `/api/documents/{id}/chat` | Conversation history for a document |
| POST | `/api/documents/{id}/chat` | Ask a question (`message`), returns the answer with page sources |
| DELETE | `/api/documents/{id}/chat` | Clear the conversation |
| POST | `/api/documents/{id}/flashcards` | Generate flashcards |
| DELETE | `/api/documents/{id}` | Delete a document with its notes and chat |
| GET | `/api/health` | Health check (includes a database check) |
| GET | `/api/config` | Public settings used by the UI |

Interactive docs: `/api/docs`.

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── main.py            App factory, security headers, static files
│   │   ├── config.py          Environment-based settings
│   │   ├── database.py        Engine and sessions
│   │   ├── models.py          User, Document, DocumentChunk, ChatMessage
│   │   ├── schemas.py         Request and response models
│   │   ├── security.py        Password hashing and JWT
│   │   ├── deps.py            Current-user dependency
│   │   ├── ratelimit.py       Per-IP rate limiter
│   │   ├── routers/           auth, documents, chat, system
│   │   └── services/          extraction, summarizer, retrieval, chat, flashcards
│   ├── tests/
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/                  index.html, style.css, app.js
├── Dockerfile
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Tests

```bash
cd backend
pytest
```

The suite covers password hashing and tokens, PDF extraction (including scanned and corrupted files), chunking, both summarization engines (the AI calls are mocked), passage retrieval, offline chat answers, flashcards, note editing, and the full API flow with user isolation. CI runs it on every push and also builds the Docker image and checks `/api/health`.

## Deployment

The Docker image runs Gunicorn with Uvicorn workers on `$PORT`, as a non-root user, with a health check.

On Render, Railway, Fly.io or any Docker host:

1. Create a PostgreSQL database and set `DATABASE_URL` to its connection string.
2. Set `ENVIRONMENT=production` and a random `SECRET_KEY`.
3. Add `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` for AI summaries.
4. Set `FORWARDED_ALLOW_IPS=*` so rate limiting sees real client IPs behind the platform proxy.
5. Deploy. HTTPS is provided by the platform.

## Security notes

- Passwords are hashed with scrypt and salted. Login responds the same way for unknown emails and wrong passwords.
- Uploads are size-limited while streaming, checked for the PDF signature, and not kept after processing (the web framework may spool large uploads to a temporary file, which is deleted when the request ends).
- Document text is sent to the AI provider as untrusted data with instructions not to follow anything inside it.
- The frontend builds its DOM with `textContent`, and a strict Content Security Policy is sent on every page.
- The login token is kept in `sessionStorage`, so it is cleared when the tab closes.

## Limitations and roadmap

- Scanned PDFs are not supported yet. OCR (for example Tesseract) is the next step.
- Tables are extracted as plain text.
- Summaries run inside the upload request. For very large workloads, move them to a job queue such as Celery or RQ.
- The rate limiter is in-memory and per process. Use Redis if you run several replicas.
- Tables are created automatically at startup. Add Alembic migrations before changing the schema in production.
- Planned: multi-document comparison, Word export, more file formats.

## License

MIT. See [LICENSE](LICENSE).
