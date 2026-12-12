# Implementation Plan — Lecture Helper

> Saved per harness policy at `/home/kim/.opencode/plan/PLAN.md`.
> Move/copy it to `<project>/PLAN.md` once implementation mode is enabled.

**Progress:** ✅ Phase 0 done (merged) · ✅ Phase 1 done (merged) · ✅ Phase 2 done (merged) · ✅ Phase 3 done (merged) · ✅ Phase 4 done (merged) · ✅ Phase 5 done (merged) · ✅ Phase 6 done (merged) · ✅ Phase 7 done (merged).

Repo state: only `AGENTS.md` exists. Greenfield Python 3.12 + `uv` project.

---

## Phase 0 — Project skeleton (no logic yet)

**Status:** ✅ DONE — merged into `main` (commits `47d786d` + merge `3f4f98e`). `uv sync`, `pytest`, `ruff check`, `ruff format --check`, `mypy` strict all green.

**Branch:** `chore/project-scaffold`

- `pyproject.toml`: `requires-python = ">=3.12,<3.13"`, deps:
  `fastapi`, `uvicorn[standard]`, `pydantic>=2`, `pydantic-settings`, `openai`,
  `markdown-it-py`, `mdit-py-plugins`, `jinja2`, `nh3`, `weasyprint`,
  dev group: `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy`.
- `[tool.ruff]`, `[tool.mypy] strict = true`, `[tool.pytest.ini_options] asyncio_mode = "auto"`.
- `.env.example` (never `.env`), `.gitignore`, `git init` + `main`.
- Package layout:

```
src/lecture_helper/
  domain/          # models, errors, protocols  ← Phase 1
  services/        # orchestration              ← Phase 2
  adapters/
    transcription/ # openai whisper             ← Phase 4
    generation/    # openai chat                ← Phase 4
    rendering/     # markdown-it + jinja + nh3 + weasyprint ← Phase 5
  api/             # fastapi wiring             ← Phase 6
  templates/       # jinja2 html/print templates
tests/
```

Verify: `uv sync`, `uv run pytest` (empty), `uv run ruff check .`, `uv run mypy .`.

---

## Phase 1 — Domain layer: models, errors, abstractions

**Status:** ✅ DONE — merged into `main` (commit `cc92a15`). Deviations: `Section.anchor` (slug pattern) instead of `id`; `LectureSource` is a discriminated `TypeAlias` union with module-level `LECTURE_SOURCE_ADAPTER` / `BLOCK_ADAPTER` `TypeAdapter`s; blocks carry typed payloads (`KeyBlock.items`, `TableBlock.markdown`, `FormulaBlock.latex`, `DiagramBlock.svg` + `caption`, `ExampleBlock.extra: bool`).

**Branch:** `feat/domain-abstractions` (Step 1 of Logic-First rule)

### 1.1 `domain/models.py` — pure Pydantic, zero third-party runtime deps beyond pydantic
- `OutputFormat` enum (`html`, `pdf`).
- `GenerationOptions`: `language`, `bilingual: BilingualSettings | None`, `domain_subject`,
  `template_name`, `diagrams_enabled`, `essentials_ratio`.
- `BilingualSettings`: `primary_language`, `secondary_language`, `mode`.
- `LectureSource`: union discriminator `text` | `audio` (`audio_ref` is an opaque handle, not bytes).
- `NoteDocument` — parsed intermediate AST: `title`, `unit`, `topic`, `executive_summary`,
  `sections[]` each with `blocks[]` typed as `KeyBlock | WarnBlock | ExampleBlock | FormulaBlock | TableBlock | DiagramBlock | ParagraphBlock`.
- `RenderedDocument`: `media_type`, `filename`, `payload: bytes`.

### 1.2 `domain/errors.py` — exception hierarchy
`LectureHelperError` base → `AudioValidationError` (mime/ext/size), `TemplateNotAllowedError`,
`TranscriptionFailedError`, `GenerationFailedError`, `EmptyTranscriptError`, `RenderingFailedError`.
Each carries a machine-readable `code` used later by the API error mapper.

### 1.3 `domain/interfaces.py` — `typing.Protocol` + `runtime_checkable` (also keep ABC variants only if needed for tests)
```python
class AudioTranscriber(Protocol):
    async def transcribe(self, audio_source: BinaryIO, *, filename: str) -> str: ...

class NoteGenerator(Protocol):
    async def generate_markdown(self, transcript: str, options: GenerationOptions) -> str: ...

class NoteParser(Protocol):
    def parse(self, markdown: str) -> NoteDocument: ...

class DocumentRenderer(Protocol):
    def render(self, markdown_content: str, template_name: str,
               output_format: OutputFormat) -> bytes: ...

class HTMLSanitizer(Protocol):
    def sanitize(self, html: str) -> str: ...

class TemplateRegistry(Protocol):
    def resolve(self, template_name: str) -> str:  # raises TemplateNotAllowedError
```

**Tests:** model validation/round-trip, enum coercion, error codes, `isinstance` protocol conformance of trivial fakes. No mocks of real libs.

---

## Phase 2 — Core orchestration against abstractions only

**Branch:** `feat/core-service`

- `services/audio_validator.py` — `AudioValidator` pure function/class: allowlist mimes (`audio/mpeg`, `audio/mp4`, `audio/webm`, `audio/wav`, `audio/ogg`, `audio/flac`), extension↔mime agreement, `max_bytes`, non-empty.
- `services/lecture_processing.py` — `LectureProcessingService(transcriber, generator, parser, renderer, validator, sanitizer, templates)`; flow:
  1. validate audio (if audio source) → 2. transcribe → 3. `generate_markdown` → 4. `parse` → validate structure (title/unit/topic present, ≥1 section) → 5. `render` → 6. sanitize html payload when format=html → 7. `RenderedDocument` + filename slug.
- `services/pipeline.py` — typed `Depends`-ready providers list (factory functions) declared here but concrete impls land in Phase 4-6.
- Business rules localized here: transcript too short → `EmptyTranscriptError`; diagram blocks stripped if `diagrams_enabled=False`; bilingual blocks require matching `data-*` pairing.

**Tests (fakes only, no network/filesystem/pdf):** happy path text→html and audio→pdf; validation rejections; generator error → mapped domain error; parser rejects malformed notes; sanitizer invoked exactly once for html and never for pdf payload bytes; template allowlist enforced before render is called.

---

## Phase 3 — Markdown directive dialect + sanitizer policy

**Status:** ✅ DONE — merged into `main` (commit `a913cc8` + merge `8e6f265`). Deviations/notes: `MarkdownNoteParser` inverts the Phase 2 serializer exactly (byte-exact payloads recovered via token `map` line ranges, CRLF normalized like markdown-it); shared `slugify_heading` keeps `Section.anchor` and HTML heading ids in sync; unknown `::: kind` → `<div class="callout generic">` / `ParagraphBlock`; nested directives degrade to prose; missing title/unit/topic → `GenerationFailedError(code="missing_metadata")` (empty values left to service validation); sanitizer keeps relative URLs (TOC anchors), never allowlists `xlink:href`, kills `javascript:`-style schemes on `href`/`xlink:href`.

**Branch:** `feat/markdown-dialect`

- `adapters/rendering/markdown_dialect.py`: markdown-it config enabling `mdit_py-plugins` containers/admonition-style directives so `::: key`, `::: warn`, `::: example extra`, `::: extra` map to `<div class="callout key">` etc.; tables, math-fence handling (`$$` / inline `\(...\)` → KaTeX-free static output or pre-rendered spans, zero CDN), heading anchors for TOC ids.
- `NoteParser` adapter implementing the Phase 1 protocol from that token stream → `NoteDocument` AST.
- `adapters/rendering/sanitizer.py`: `nh3` allowlist — semantic tags, `div/span/table/...`, inline `<svg>` primitives (`svg, g, path, rect, circle, line, polyline, polygon, text, tspan, defs, title, desc, marker, linearGradient, stop`), `class`, `id`, `data-*`, `viewBox`, geometry attrs; strip `script/iframe/img-src-url/style-url`, all `on*`, `href`/`xlink:href` external schemes, `src`.
- Caption contract: `<figcaption>` under SVG diagrams.

**Tests:** directive → expected AST + HTML; nested directives; SVG keeps geometry and drops `onload`; `data-trans-*` preserved; `javascript:` URLs killed; unknown `::: kind` → safe generic block.

---

## Phase 4 — OpenAI adapters (generation + transcription)

**Status:** ✅ DONE — merged into `main` (commit `6baea5a` + merge `f84aa4b`). Gates green (`pytest` 135 passed, `ruff check`, `ruff format --check`, `mypy` strict). Notes: `OpenAISettings` loads env vars via `pydantic-settings` (`SecretStr` API key + optional `OPENAI_DIAGRAM_MODEL`); `OpenAIWhisperTranscriber` enforces seek/size guards and sanitised filenames; `OpenAIChatNoteGenerator` encodes the LLM Output Contract with fence/JSON unwrapping and one deterministic repair pass; `OpenAIDiagramAgent` + `DiagramEnrichingNoteGenerator` preserve the `NoteGenerator` protocol surface and support AST merging via `merge_diagram_into_document`.

**Branch:** `feat/openai-adapter`

- `adapters/settings.py`: `pydantic-settings` — `OPENAI_API_KEY`, `OPENAI_BASE_URL`, model ids, `max_transcript_bytes`, timeouts, retry counts. No hardcoded secrets.
- `adapters/transcription/openai_whisper.py`: `OpenAIWhisperTranscriber(AudioTranscriber)`; accepts `BinaryIO`, size/seek guard, model from settings, decode to `str`; wraps SDK exceptions into `TranscriptionFailedError`.
- `adapters/generation/openai_notes.py`: `OpenAIChatNoteGenerator(NoteGenerator)`; system prompt encoding the **LLM Output Contract** (metadata header, cheat-sheet block, `::: key/warn/example extra`, tables, formulas, inline `<svg>` with captions, optional bilingual `data-*`); temperature/max tokens from options; JSON/markdown fence extraction; deterministic retry-on-schema-violation (one repair pass).
- `adapters/generation/diagram_agent.py` (optional sub-agent, same protocol surface): prompt that produces only `<svg>` + caption, merged into AST.

**Tests:** SDK client injected as fake/transport-level `httpx.MockTransport` → no live API; prompt contains contract markers; malformed model output retried then errors; API errors mapped; whisper payload limits.

---

## Phase 5 — Renderers: interactive HTML + PDF

**Status:** ✅ DONE — merged into `main` (commit `9152e3b`). Gates green (`pytest` 166 passed, `ruff check`, `ruff format --check`, `mypy` strict). Notes: `StaticTemplateRegistry` enforces an allowlist frozenset (`default`, `study_guide`, `print`) with idempotent resolution; `JinjaHTMLRenderer` renders self-contained HTML (4 CSS-variable themes, TOC+ScrollSpy+progress bar, "Solo lo esencial", client-side search, `localStorage` persistence, `data-widget` registry, `@media print`) and sanitizes LLM body HTML via `Nh3HTMLSanitizer` before template assembly; `WeasyPrintRenderer` reuses the same HTML + print CSS behind a `PDFEngine` seam with `local_only_url_fetcher` SSRF guard; `DispatchingDocumentRenderer` routes by `OutputFormat`.

**Branch:** `feat/interactive-html-renderer`, then `feat/pdf-renderer`

### 5.1 HTML
- `templates/base.html.j2` + theme partials (`Slate`, `Forest`, `Cafe`, `Paper`) using CSS variables; `templates/registry.py` builds the **template allowlist** frozenset → path traversal impossible.
- Self-contained assets: inlined CSS + vanilla JS (no CDN).
- Features as separate template include files, so each is testable:
  - TOC + ScrollSpy + progress bar (headings from Phase 3 anchor ids).
  - "Solo lo esencial" toggle → hides `.extra` blocks (`.callout.example.extra`, `.extra`).
  - Client-side full-text search: `<mark>` highlight, counter, next/prev.
  - Theme switcher + `A-`/`A+` font scaling persisted in `localStorage`.
  - Extensible domain widget slots: `data-widget="formula-calculator"` registry hook.
  - `@media print` block: hide nav/UI, high-contrast paper, `break-inside: avoid` on formulas/tables/callouts.

### 5.2 PDF
- `adapters/rendering/weasyprint_pdf.py`: `WeasyPrintRenderer(DocumentRenderer)` reusing the same HTML + print CSS; local-only external resolution (SSRF guard: disable remote fetching).
- `JinjaHTMLRenderer` implements the same protocol; single `DocumentRenderer`-family dispatch by `OutputFormat`.

**Tests:** renderer returns bytes with expected markers; `assert "<script src=" not in html`; localStorage/feature hooks present; template names `../../etc/passwd` rejected; PDF renderer wrapped behind fake (unit) plus one `@media print` CSS contract test; print CSS contains `break-inside`.

---

## Phase 6 — FastAPI layer

**Status:** ✅ DONE — merged into `main` (commits `19e8c71`, `a0cd357`). Gates green (`pytest` 178 passed, `ruff check`, `ruff format --check`, `mypy` strict). Notes: `api/deps.py` is the single concrete wiring seam; `api/errors.py` maps domain errors to 400/413/415/422/502/500; `POST /notes` enforces bounded upload spooling pre-read and returns `Content-Disposition`; `GET /healthz` and `GET /scalar` (`scalar-fastapi`) exposed; `python-multipart` and `scalar-fastapi` added.

**Branch:** `feat/api-layer`

- `api/deps.py` — `Depends` wiring of concrete adapters (the only place concretes are imported).
- Endpoints:
  - `POST /notes` `multipart/form-data`: `file` **or** `text`, plus `options` form fields (`template`, `format`, `language`, `bilingual`, `subject`).
  - `GET /notes/{id}` optional cached store (`FileSystemStore` behind a `DocumentStore` protocol added in Phase 1.3 if we want caching; otherwise synchronous response).
  - `GET /healthz`.
- `api/errors.py` — domain error → HTTP status map (400 validation, 413 size, 415 mime, 422 options, 502 upstream, 500 render).
- Request limits: upload size enforced pre-read (spooled temp file), audio extension/mime check delegated to `AudioValidator`.

**Tests:** `httpx.AsyncClient` + `ASGITransport` (no uvicorn): text→html 200; audio→pdf 200 with fake transcriber; unsupported mime 415; oversize 413; unknown template 422; upstream failure 502; response headers `Content-Disposition` filename.

---

## Phase 7 — Hardening, Docker & docs

**Status:** ✅ DONE — merged into `main` (commit `004dba5`). Gates green (`pytest` 209 passed, `ruff check`, `ruff format --check`, `mypy` strict). Notes: added E2E pipeline tests (`audio → PDF`, `text → HTML`) and AST boundary check for `services/`; fixed `MarkdownNoteParser` to preserve `html_block` bilingual elements; added 28-case adversarial XSS/SSRF sanitizer corpus; added `Dockerfile`, `docker-compose.yml`, `requirements.txt`, and `README.md` with `uv`, non-`uv` (`venv`/`pip`), and Docker run commands.

**Branch:** `chore/hardening-docs`

- End-to-end test with all-fake adapters (audio bytes → pdf bytes and text → html bytes).
- Property-ish tests for sanitizer on adversarial LLM output corpus.
- `Dockerfile` and `docker-compose.yml` (Python 3.12 + WeasyPrint system deps, healthcheck on `/healthz`, `.env` configuration).
- `requirements.txt` for non-`uv` (`pip`) installations.
- `README.md`: env vars, run commands in two variants (with `uv` and without `uv` via `venv`/`pip` + `requirements.txt`), Docker Compose usage, output examples.
- Optional: `tests/conftest.py` fixtures; logging with structured context (lecture id, language, format).

---

## Dependency graph (build order)

| Phase | Depends on | Status |
|---|---|---|
| 0 | — | ✅ merged |
| 1 | 0 | ✅ merged |
| 2 | 1 | ✅ merged |
| 3 | 1 | ✅ merged |
| 4 | 1 (+2 contracts) | ✅ merged |
| 5 | 1, 3 | ✅ merged |
| 6 | 2, 4, 5 | ✅ merged |
| 7 | all | ✅ merged |

Phases 3 and 4 are independent of each other → can be built in parallel branches off `main` after Phase 2.

## Acceptance checklist (definition of done)

- [x] `uv run pytest` green; every feature has a unit test; OpenAI/filesystem/PDF mocked.
- [x] `uv run mypy .` strict clean; `uv run ruff check .` + `ruff format --check .` clean.
- [x] Core services import **only** domain abstractions (grep-enforced review of `services/` imports).
- [x] HTML output self-contained: no external URL fetches; SVG allowlist preserved.
- [x] `@media print` rules drive both HTML print and PDF.
- [x] Secrets only from env; template names allowlisted.
- [x] Nothing merged to `main` without explicit user approval.

## Risks / decisions to confirm with user

1. **KaTeX/Math:** "zero external CDN" conflicts with KaTeX webfonts. Decision pending: pre-render formulas to inline SVG/MathML at build time, or ship self-hosted KaTeX assets. Recommend: MathML + SVG fallback generated in Phase 3.
2. **Whisper input:** file-upload vs URL vs chunked long audio. Recommend: upload-only, ≤25 MB, chunking deferred.
3. **SVG generation cost:** separate diagram sub-agent doubles tokens. Recommend: `diagrams_enabled` default `False`, enabled per domain (`economics`, `physics`, ...).
4. **Document store / caching:** adds a `DocumentStore` protocol; recommend Phase 6+ only if the user wants re-download/`GET` by id.
5. **Bilingual toggle:** `data-*` attribute convention (`data-lang-primary`, `data-lang-secondary`) needs a fixed contract before Phase 4 prompt design.
