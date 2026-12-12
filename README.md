# Lecture Helper

Python 3.12 REST API that turns academic lecture text or audio into structured, self-contained interactive HTML study guides or print-ready PDF documents.

## Features

- **Inputs:** Raw text or audio upload (`mp3`, `mp4`, `m4a`, `wav`, `webm`, `ogg`, `opus`, `flac` up to 25 MB).
- **LLM Processing:** OpenAI-compatible chat completions and Whisper transcription with structured Markdown directives (`::: summary`, `::: key`, `::: warn`, `::: example extra`, `::: table`, `::: diagram`).
- **Interactive HTML Output (zero external CDN):**
  - Sidebar TOC with ScrollSpy and reading progress bar
  - **Solo lo esencial** toggle (hides `.extra` examples/anecdotes)
  - Client-side full-text search with `<mark>` highlighting and navigation
  - 4 CSS-variable themes (`Slate`, `Forest`, `Cafe`, `Paper`) + `A-`/`A+` font scaling saved in `localStorage`
  - Optional bilingual view (`data-lang-primary` / `data-lang-secondary`)
  - Extensible domain widget registry (`data-widget="formula-calculator"`)
- **Print-Ready PDF Output:** Rendered via WeasyPrint using `@media print` rules with SSRF protection (external resource fetching disabled) and `nh3` HTML sanitization.
- **API Docs:** Scalar interactive API reference at `/scalar` and OpenAPI Swagger UI at `/docs`.

## Environment Variables

Copy `.env.example` to `.env` (never commit `.env`):

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | Yes | — | API key for OpenAI-compatible endpoint |
| `OPENAI_BASE_URL` | No | `https://api.openai.com/v1` | Base URL for chat + Whisper API |
| `OPENAI_CHAT_MODEL` | No | `gpt-4o` | Chat completion model ID |
| `OPENAI_WHISPER_MODEL` | No | `whisper-1` | Audio transcription model ID |
| `OPENAI_DIAGRAM_MODEL` | No | `OPENAI_CHAT_MODEL` | Optional model ID for SVG diagram generation |
| `MAX_TRANSCRIPT_BYTES` | No | `1048576` | Maximum transcript size in bytes |
| `MAX_UPLOAD_BYTES` | No | `26214400` | Maximum audio upload size in bytes (25 MB) |
| `LLM_TIMEOUT_SECONDS` | No | `120` | Upstream request timeout in seconds |
| `LLM_MAX_RETRIES` | No | `2` | Upstream client retry count |

## Running Locally

### Option 1: With `uv` (Recommended)

```bash
uv sync
uv run uvicorn lecture_helper.api.app:app --host 0.0.0.0 --port 8000 --reload
```

Run checks with `uv`:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy .
```

### Option 2: Without `uv` (`venv` + `pip` + `requirements.txt`)

Requires **Python 3.12** and WeasyPrint system libraries (`libcairo2`, `libpango-1.0-0`, `libpangocairo-1.0-0`, `libgdk-pixbuf-2.0-0`).

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install --no-deps -e .
uvicorn lecture_helper.api.app:app --host 0.0.0.0 --port 8000 --reload
```

Run tests without `uv` (after installing dev tools `pip install pytest pytest-asyncio httpx ruff mypy`):

```bash
pytest
ruff check .
ruff format --check .
mypy .
```

### Option 3: Docker & Docker Compose

Make sure `.env` exists (copied from `.env.example` with `OPENAI_API_KEY` set), then run:

```bash
docker compose up --build
```

Or build and run with `docker` directly:

```bash
docker build -t lecture-helper .
docker run --rm -p 8000:8000 --env-file .env lecture-helper
```

## API Usage Examples

- Health check (liveness): `GET http://localhost:8000/healthz`
- Readiness check (configuration sanity, no network): `GET http://localhost:8000/readyz`
- Scalar API Reference: `http://localhost:8000/scalar`
- All error responses share one envelope: `{"detail": "<message>", "code": "<machine_code>"}`
  (e.g. `invalid_source` 400, `audio_too_large` 413, `audio_unsupported_mime` 415,
  `options_validation` / `template_not_allowed` 422, `transcription_failed` /
  `generation_failed` 502, `rendering_failed` 500, `configuration_error` 503).

### Text → Interactive HTML

```bash
curl -X POST http://localhost:8000/notes \
  -F "text=Today we study supply and demand curves and market equilibrium..." \
  -F "format=html" \
  -F "template=default" \
  -F "language=en" \
  -F "subject=Economics" \
  -o study-notes.html
```

### Audio → Print-Ready PDF (with Bilingual Mode)

```bash
curl -X POST http://localhost:8000/notes \
  -F "file=@lecture01.mp3;type=audio/mpeg" \
  -F "format=pdf" \
  -F "template=print" \
  -F "bilingual=es:en" \
  -F "diagrams_enabled=true" \
  -o study-notes.pdf
```
