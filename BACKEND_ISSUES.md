# Backend Issues — found during Flutter GUI planning

Issues discovered while writing `GUI_PLAN.md` (Flutter client for this API), each verified
against the current `main` code. Severity reflects impact on the GUI / production use.
Per `GUI_PLAN.md` risk notes, the two items the product owner confirmed are coming soon
(**B3** progress/jobs, **B4** CORS) are marked *Planned* and include a proposed contract
the GUI can build against now.

| ID | Title | Severity | Status |
|---|---|---|---|
| B1 | `MAX_UPLOAD_BYTES` env var is not wired into the API-layer upload limit | High | Fixed (`fix/backend-issues`) |
| B2 | Error envelope is inconsistent across the three error paths | Medium | Fixed (`fix/backend-issues`) |
| B3 | Synchronous pipeline: no progress, cancel, or result re-download | High | **Planned** (PO confirmed) |
| B4 | No CORS support — browser clients (incl. Flutter Web) are blocked | Medium | **Planned** (PO confirmed) |
| B5 | Misconfiguration surfaces as opaque 500; `/healthz` is static | Medium | Fixed (`fix/backend-issues`) |
| B6 | No rate limiting / abuse protection on a paid-upstream endpoint | Low | Open |

---

## B1 — `MAX_UPLOAD_BYTES` is documented but does not control the API upload limit (bug)

**Evidence**

- `api/deps.py:58-59` — `get_audio_validator()` returns `AudioValidator()` with **no**
  `max_bytes`, so the HTTP layer always uses the hardcoded
  `DEFAULT_MAX_BYTES = 25 * 1024 * 1024` (`services/audio_validator.py:16`).
- `adapters/settings.py:44` loads `max_upload_bytes` from the `MAX_UPLOAD_BYTES` env var
  (documented in `README.md` and `.env.example`), but its **only** consumer is the Whisper
  adapter (`adapters/transcription/openai_whisper.py:96`).
- The API pre-read spool guard uses `validator.max_bytes` (`api/app.py:119-121, 143`).

**Impact**

- Raising `MAX_UPLOAD_BYTES` above 25 MiB (e.g. 50 MB) has **no effect**: the spool guard
  rejects with `413 audio_too_large` before the transcriber ever sees the bytes, even though
  the docs say the limit is configurable.
- Lowering it below 25 MiB (e.g. 5 MB) means the API fully receives and spools the oversized
  upload, and rejection happens later inside the transcriber — wasted bandwidth/disk and an
  error message citing a different limit than the API-level one.
- The two limits can diverge silently; GUI clients cannot know the real ceiling.

**Fix (small)**

```python
def get_audio_validator(
    settings: Annotated[OpenAISettings, Depends(get_openai_settings)],
) -> AudioValidator:
    return AudioValidator(max_bytes=settings.max_upload_bytes)
```

Add an API test that monkeypatches `MAX_UPLOAD_BYTES` below the default and asserts a 413
whose message cites the env limit (and one above the default that is still capped by the
spool guard if that remains the intent).

**Resolution:** new `api/settings.py` (`ApiSettings`, all-default env-driven fields) and
`get_audio_validator` now constructs `AudioValidator(max_bytes=settings.max_upload_bytes)`;
covered by `test_max_upload_bytes_env_caps_api_upload`.

---

## B2 — Error envelope is inconsistent across the three error paths

**Evidence** — the same endpoint can return three different JSON shapes:

1. Domain errors (`api/errors.py:49-53`): `{"detail": "<msg>", "code": "<code>"}`.
2. `HTTPException` raised in `api/app.py` — e.g. `400 "provide exactly one of 'file' or
   'text'"` (`app.py:188-191`), bilingual/options parse failures (`app.py:46-49, 99-103`):
   `{"detail": "<msg>"}` — **no `code`**.
3. FastAPI request validation (`RequestValidationError`, e.g. `format=docx`,
   `essentials_ratio=abc`): `{"detail": [ {loc, msg, type, ...}, ... ]}` — `detail` is an
   **array**, no `code`.

**Impact** — GUI clients cannot parse errors uniformly. `GUI_PLAN.md` §1.4 assumes
`{detail, code}` everywhere; cases 2 and 3 would fall through to a generic handler.

**Fix** — register handlers that normalize the other two paths into the same envelope, e.g.
`RequestValidationError` → `{"detail": "<first/combined msg>", "code": "options_validation"}`
and `StarletteHTTPException` → `{"detail": msg, "code": "http_error_<status>"}` (or a small
set of stable codes). Also document the full `code` → HTTP status table in the README so
clients don't have to reverse-engineer it from `api/errors.py`.

**Resolution:** new `InvalidRequestError` replaces the explicit `HTTPException` raises with
stable sub-codes — `invalid_source` (400), `options_validation` / `bilingual_invalid` (422);
handlers normalise `RequestValidationError` → `request_validation` (422) and
`StarletteHTTPException` → `http_error_<status>` into the same `{detail, code}` envelope.

---

## B3 — Synchronous pipeline: no progress, no cancel, no re-download (**Planned**)

**Current behavior** — `POST /notes` blocks for the entire pipeline (validate → transcribe →
generate → parse → render). With `LLM_TIMEOUT_SECONDS=120` and `LLM_MAX_RETRIES=2`
(`adapters/settings.py:45-46`), a request can legitimately run for several minutes.

**Consequences for clients**

- No way to show real progress — the GUI can only display upload progress plus an elapsed
  timer (`GUI_PLAN.md` R1).
- No cancel semantics: client disconnect does not stop the handler, so upstream LLM/Whisper
  tokens keep being spent after the user gave up; a retry after a timeout re-runs everything
  (duplicate cost, no idempotency).
- No result retrieval: the artifact exists only in the response body. There is no
  `GET /notes/{id}` / document store (backend `PLAN.md` risk #4), so re-downloading an old
  note is impossible; the GUI must persist copies locally (GUI_PLAN Phase 6).

**Proposed contract (so the GUI can target it now)**

- `POST /notes` → `202 Accepted` + `{"job_id": "..."}` (optionally keep synchronous mode
  behind `?wait=true` for CLI/simple clients).
- `GET /notes/jobs/{job_id}` → `{"status": "queued|transcribing|generating|rendering|done|failed", "error": {detail, code}?}`.
- `GET /notes/jobs/{job_id}/result` → artifact bytes with `Content-Type` + `Content-Disposition`
  (this also delivers the re-download / `DocumentStore` capability).
- `DELETE /notes/jobs/{job_id}` → cancel in-flight work.
- v1 can be an in-memory job store with a TTL; optional SSE endpoint later for stage events.

**GUI impact when it lands** — GUI_PLAN Phases 3/5 switch from "elapsed timer only" to real
stage progress + cancel; risk R1 and R5 can be closed.

---

## B4 — No CORS support (**Planned**)

**Evidence** — `create_app()` (`api/app.py:150-160`) adds no `CORSMiddleware`; every response
lacks `Access-Control-Allow-Origin`.

**Impact** — any browser-based client is blocked: Flutter Web builds of the GUI
(`GUI_PLAN.md` R4), a future web dashboard, or simply trying the API from a browser page.
Native mobile/desktop clients are unaffected.

**Fix** — env-driven origins (never hardcoded), wired in `create_app()`:

```python
# settings (pydantic-settings)
cors_allow_origins: list[str] = Field(default_factory=lambda: ["*"])  # dev default; tighten per env
# app
application.add_middleware(CORSMiddleware, allow_origins=settings.cors_allow_origins, ...)
```

Decide the production default (explicit origin list vs `*` for localhost dev) and note that
`multipart/form-data` POSTs themselves don't trigger preflight, but any client sending custom
headers will.

---

## B5 — Misconfiguration surfaces as an opaque 500; `/healthz` is static

**Evidence**

- `OPENAI_API_KEY` is required (`adapters/settings.py:37`). If missing/blank,
  `OpenAISettings()` raises `pydantic.ValidationError` inside the `Depends` chain
  (`api/deps.py:52-55`), which FastAPI turns into a bare `500 Internal Server Error` — no
  `{detail, code}` envelope, no actionable message.
- `GET /healthz` (`api/app.py:161-163`) returns `{"status": "ok"}` unconditionally, even when
  the server cannot serve a single note request.

**Impact** — operators (and the GUI's health badge) cannot distinguish "server up" from
"server up but unusable"; debugging a missing key means reading server logs.

**Fix** — validate settings at startup (fail fast with a clear log line), and/or add a
`GET /readyz` that reports configuration sanity; map configuration errors to
`503` with `code: "configuration_error"` inside the standard envelope (interacts with B2).

**Resolution:** `get_openai_settings` wraps the settings load in a new `ConfigurationError`
(mapped to 503, `code: configuration_error`); added `GET /readyz` (reports configuration
readiness without network access). `/healthz` intentionally remains a pure liveness probe.

---

## B6 — No rate limiting / abuse protection (low, operational)

`POST /notes` accepts up to 25 MB uploads and triggers **paid** upstream calls with no auth,
no rate limit, and no idempotency key. Fine for localhost/dev; before exposing the API beyond
a trusted network, add at least one of: per-IP rate limiting (e.g. `slowapi` or at the
reverse proxy), an idempotency key header (pairs with B3), and deployment-level auth.

---

## Nits / verified non-issues

- **Bilingual shorthand:** `primary:secondary` cannot express `mode: parallel|toggled`
  (only the JSON form can). GUI will always send the JSON form; consider documenting or
  extending the shorthand.
- **Filename header is safe:** `Content-Disposition` filename comes from `_slugify`
  (`services/lecture_processing.py:59-61`) which strips to `[a-z0-9-]` — no header-encoding
  hazard for non-Latin titles.
- **Options are honored:** `essentials_ratio` and `subject` are both reflected in the
  generation prompt (`adapters/generation/openai_notes.py:39-43, 128-136, 152-154`);
  `diagrams_enabled` strips diagram blocks service-side
  (`services/lecture_processing.py:217-228`). No dead knobs found.

## Suggested next steps

- **B1**, **B2** and **B5** are implemented on branch `fix/backend-issues` (gates green),
  pending review/merge.
- **B3/B4** are confirmed planned; once their contracts are fixed, update `GUI_PLAN.md`
  (R1, R4, R5) and the GUI's data layer to target the job endpoints instead of the
  elapsed-timer workaround.
- **B6** needs a deployment decision (rate-limiting tool, auth model, exposure scope)
  before implementation.
