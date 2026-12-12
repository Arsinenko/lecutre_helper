# Flutter GUI Implementation Plan — Lecture Helper

Client-side Flutter app for the Lecture Helper REST API (`src/lecture_helper/api/app.py`).
The app submits lecture text or audio to `POST /notes`, waits through the (potentially
long) LLM pipeline, and lets the user view, save, and share the rendered HTML/PDF artifact.

**Scope note:** the backend currently exposes only `GET /healthz`, `GET /scalar`, and
`POST /notes` (synchronous, no job ids, no history endpoint, no auth). This plan builds a
GUI strictly against that contract; anything requiring new backend endpoints is listed as
optional/deferred.

---

## 1. API contract the GUI must honor

### 1.1 Endpoints

| Method | Path | Purpose | GUI usage |
|---|---|---|---|
| `GET` | `/healthz` | `{"status": "ok"}` | Settings screen: server reachability probe |
| `POST` | `/notes` | `multipart/form-data`, returns rendered bytes | The single core operation |

### 1.2 `POST /notes` request fields (all `multipart/form-data`)

| Field | Type | Default | Constraint (enforced client-side to avoid round-trips) |
|---|---|---|---|
| `file` | binary upload | — | **XOR with `text`**. Extensions: `mp3, mp4, m4a, wav, webm, ogg, opus, flac`; size `1 B … 25 MB` (`MAX_UPLOAD_BYTES`); declared mime must agree with extension |
| `text` | string | — | **XOR with `file`**; non-empty |
| `template` | string | `default` | Allowlist: `default`, `study_guide`, `print` |
| `format` | enum | `html` | `html` \| `pdf` |
| `language` | string | `en` | Regex `^[a-z]{2}(-[A-Za-z]{2,4})?$` |
| `bilingual` | string | — | Optional. Either `primary:secondary` (e.g. `es:en`) or JSON `{"primary_language","secondary_language","mode"}`; languages must differ and match the language regex |
| `subject` | string | — | Optional free text (domain subject) |
| `diagrams_enabled` | bool | `false` | Toggle |
| `essentials_ratio` | float | `0.5` | Slider `0.0 … 1.0` |

Sending both `file` and `text` (or neither) → `400 "provide exactly one of 'file' or 'text'"`.
The GUI must make this state structurally impossible (segmented input-mode toggle).

### 1.3 Response contract

- **200:** raw bytes; `Content-Type` = rendered media type; `Content-Disposition: attachment; filename="<slug>"` → GUI parses the filename for save/share.
- **Errors:** JSON `{"detail": "<message>", "code": "<machine_code>"}`.

### 1.4 Error mapping (status + `code` → user-facing message)

| HTTP | `code` | Meaning | GUI behavior |
|---|---|---|---|
| 400 | — (form shape) / `empty_transcript` / `audio_invalid` / `audio_empty` | Bad request; transcript unusable | Inline error on the offending input; keep form state |
| 413 | `audio_too_large` | > 25 MB | Shown only if client pre-check was bypassed; prompt to trim/compress |
| 415 | `audio_unsupported_extension` / `audio_unsupported_mime` / `audio_mime_mismatch` | Audio rejected | Inline error on file picker |
| 422 | `template_not_allowed` / validation detail | Options rejected | Highlight offending option widget |
| 502 | `transcription_failed` / `generation_failed` | Upstream LLM/Whisper failure | Retry action on progress screen; show `detail` |
| 500 | `rendering_failed` / `internal_error` | Server-side failure | Generic error + "copy details" |
| — | socket/timeout | No response | Distinguish "server unreachable" from "timed out" (see risk R2) |

---

## 2. Goals / non-goals

**Goals**

1. Cross-platform app (Android + iOS first; desktop and web best-effort) that drives the full
   text/audio → HTML/PDF flow.
2. Client-side validation that mirrors `AudioValidator`, `GenerationOptions`, and
   `BilingualSettings` rules so most 4xx errors never reach the server.
3. Robust long-running-request UX: indeterminate progress, elapsed timer, cancel, retry.
4. First-class artifact handling: in-app HTML preview (the output is self-contained HTML with
   inline JS/CSS), PDF viewer, save-to-device / share, correct filename from `Content-Disposition`.
5. Clean architecture mirroring the backend: domain → data → application → presentation,
   with every layer unit-testable and fakes used instead of network.

**Non-goals (v1)**

- No user accounts / auth (API has none).
- No server-side history (API has no store/`GET /notes/{id}`); history is local-only and optional (Phase 6).
- No editing of generated notes; the API returns a finished artifact only.
- No in-app transcription preview.

---

## 3. Recommended stack

| Concern | Choice | Rationale |
|---|---|---|
| Framework | Flutter stable / Dart 3 | Required |
| State management | `flutter_riverpod` (v2, code-gen optional) | Testable providers, easy async state machine, no BuildContext coupling |
| Routing | `go_router` | Deep-linkable screens, simple guards (e.g. block navigation while generating) |
| HTTP | `dio` | Multipart uploads with progress, `CancelToken`, interceptors, adapter-level mocking |
| File picking | `file_picker` | Audio extensions filter; returns path + name |
| HTML preview | `flutter_inappwebview` | Output relies on inline `<script>`/CSS (ScrollSpy, search, themes) → real WebView needed; one package for Android + iOS |
| PDF viewing | `pdfrx` | Lightweight, scrollable PDF rendering |
| Save / share | `path_provider` + `share_plus` | Save to app documents dir; share sheet; web fallback: anchor download |
| Local persistence (Phase 6) | `drift` (or `hive`) | Local history of submissions; settings via `shared_preferences` |
| Lints / quality | `flutter_lints` (+ `dart format`) | `flutter analyze` must be clean |
| Testing | `flutter_test`, `golden_toolkit`, `mocktail` | Unit (domain), mocked-adapter (data), widget + golden (presentation) |

---

## 4. Architecture & folder layout

Lives in a sibling directory to the Python package so the backend stays untouched:

```
gui/
  pubspec.yaml
  lib/
    main.dart
    app.dart                      # MaterialApp, router, theme
    core/
      config/                     # ApiConfig (base URL), constants
      errors/                     # AppFailure sealed hierarchy
      theme/                      # app themes (mirroring Slate/Forest/Cafe/Paper is a nice-to-have)
      utils/                      # validators, mime map, filename utils
    domain/                       # pure Dart, zero Flutter deps
      entities/                   # GenerationOptions, BilingualSettings, OutputFormat,
                                  # LectureSubmission (text | audio), RenderedArtifact
      failures/                   # ApiFailure(code, message, status) + typed subclasses
      repositories/               # abstract NotesRepository, HealthRepository
      validation/                 # mirrors backend rules (see Phase 1)
    data/
      dto/                        # wire-format JSON/multipart shapes
      api/                        # dio-based NotesApi, HealthApi
      mappers/                    # DTO ↔ entity, HTTP error → ApiFailure
      repositories/               # concrete repository implementations
    application/                  # Riverpod providers / controllers
      generation_controller.dart  # state machine: idle → validating → uploading → generating → success | failure | cancelled
      settings_controller.dart
      history_controller.dart     # Phase 6
    presentation/
      screens/                    # home, new_note, progress, result, settings, history
      widgets/                    # audio_drop_field, options_form, bilingual_field, ...
  test/
    domain/ data/ application/ presentation/
```

**Dependency rule (same spirit as the backend's Clean Architecture):**
`domain` imports nothing; `data`/`application` depend only on `domain` abstractions;
`presentation` depends only on `application` providers. Concrete `dio` never leaks past `data/`.

---

## 5. Phases

### Phase 0 — Flutter scaffold

**Branch:** `feat/gui-scaffold`

- `flutter create gui` (org e.g. `dev.lecturehelper`), platforms: android, ios (desktop/web deferred but enabled in CI later).
- Folder skeleton above (empty `lib/` layers + mirrored `test/`).
- `pubspec.yaml` with Phase-2–5 deps; `analysis_options.yaml` with `flutter_lints`.
- Smoke test: app boots to a placeholder `HomeScreen`.
- Gate: `flutter analyze` + `dart format --set-exit-if-changed .` + `flutter test` green.

### Phase 1 — Domain layer (logic first, no UI, no network)

**Branch:** `feat/gui-domain`

- Entities mirroring the backend Pydantic models 1:1:
  - `OutputFormat { html, pdf }`
  - `BilingualSettings(primaryLanguage, secondaryLanguage, mode)` — `mode ∈ {parallel, toggled}`
  - `GenerationOptions(language, bilingual?, domainSubject?, templateName, diagramsEnabled, essentialsRatio)`
  - `LectureSubmission` sealed: `TextSubmission(text)` | `AudioSubmission(fileName, bytes/stream, declaredMime)` — exactly-one invariant encoded in the type.
  - `RenderedArtifact(mediaType, fileName, bytes)`
- `AppFailure` sealed hierarchy + `ApiFailure(code, detail, httpStatus)`; mapping table from §1.4 as pure functions.
- **Validators mirroring backend rules** (pure Dart, unit-tested against the Python constants):
  - language regex `^[a-z]{2}(-[A-Za-z]{2,4})?$`
  - template allowlist `{default, study_guide, print}`
  - `essentialsRatio` range `0.0–1.0`
  - audio: extension allowlist, per-extension canonical mime map (mirrors `_EXT_TO_MIMES`), size `1 B … 25 MiB`, extension↔mime agreement
  - bilingual: `primary:secondary` parse + JSON parse, languages differ, regex check
- `NotesRepository` / `HealthRepository` abstract interfaces.
- **Tests:** validation parity cases (including the exact error `code`s the backend emits), entity invariants, failure mapping. No mocks of Flutter.

### Phase 2 — Data layer (HTTP against the contract)

**Branch:** `feat/gui-data`

- `dio` setup: base URL from config, generous timeout for generation (see R2), logging interceptor behind a debug flag.
- `NotesApi.createNotes(submission, options, {CancelToken, onUploadProgress})`:
  - multipart encoding with correct `Content-Type` per audio extension (use the Phase-1 mime map; `file_picker` mime guesses are not trustworthy).
  - parse `Content-Disposition` filename (handle quoted value; sanitize for the local filesystem).
  - surface upload progress (bytes sent / total) separately from generation wait.
- `HealthApi.ping()` → `GET /healthz`.
- Error interceptor: JSON `{detail, code}` → `ApiFailure`; dio/socket errors → typed connectivity/timeout/cancel failures.
- Repository implementations wiring API → entities.
- **Tests:** dio mock adapter (no network): happy path html + pdf, each §1.4 status with its `code`, filename header parsing, cancel propagation, oversize rejection *before* upload starts.

### Phase 3 — Application layer (state machine & settings)

**Branch:** `feat/gui-state`

- `GenerationController` (Riverpod `AsyncNotifier`-style state machine):
  - states: `idle → validating → uploading(progress) → generating(elapsed, cancellable) → success(artifact) | failure(ApiFailure) | cancelled`
  - pre-flight validation (Phase 1) before any bytes leave the device.
  - cancel via `CancelToken`; elapsed-time ticker; single-retry helper for transient 502s.
- `SettingsController`: API base URL (default `http://localhost:8000`), persisted with `shared_preferences`; health probe on change.
- Router setup (`go_router`): `/` home, `/new` composer, `/progress`, `/result`, `/settings`, optional `/history`.
- **Tests:** state machine transitions with a fake repository (success, each failure kind, cancel mid-upload vs mid-generation, retry); settings persistence.

### Phase 4 — Presentation: composer & progress

**Branch:** `feat/gui-composer-ui`

- **Home screen:** server health badge, "New notes" CTA, recent local submissions (Phase 6 hook).
- **New Note screen:**
  - Segmented input mode: **Text** (multiline field, char counter) | **Audio** (file picker card showing name, size, extension; pre-flight size/type errors inline; clear button). The mode toggle structurally guarantees the exactly-one rule.
  - Options panel (collapsible, defaults pre-filled):
    - template dropdown (`default`, `study_guide`, `print`)
    - format segmented control (`html` / `pdf`)
    - language text field + inline regex validation
    - bilingual field: quick `es:en` style input with helper text, plus advanced JSON editor
    - subject text field
    - diagrams switch (default off — mirrors backend default, see backend risk #3)
    - essentials-ratio slider `0–1` (default 0.5) with live value label
  - Submit button disabled until pre-flight validation passes; per-field error hints.
- **Progress screen:** indeterminate progress bar + phase label ("Uploading 3.2 MB / 25 MB" → "Generating notes…"), elapsed timer, Cancel button, failure view with `code` + `detail` + Retry.
- **Tests:** widget tests for validation gating and state-driven UI; golden tests for the composer in text/audio modes.

### Phase 5 — Presentation: result & artifact handling

**Branch:** `feat/gui-result-ui`

- **Result screen:**
  - `format=html` → embed the artifact bytes in `flutter_inappwebview` (`loadHTML`/data URI or temp file with `baseUrl: null`) so inline scripts/styles work; loading state; "open in external browser" fallback action.
  - `format=pdf` → `pdfrx` viewer.
  - Actions: **Save** (app documents dir via `path_provider`; on web, trigger browser download), **Share** (`share_plus` with the API-provided filename), **New** (reset to composer keeping settings).
  - Bilingual note: the artifact already contains the `data-lang-primary/secondary` toggling; no GUI work needed beyond informing the user.
- **Tests:** widget tests with fake artifact bytes; golden for HTML-loaded and PDF states; filename sanitization unit tests.

### Phase 6 — Optional: local history & theming

**Branch:** `feat/gui-history-theme`

- Local history (drift or hive): submission metadata (kind, filename/preview, options, timestamp, local artifact copy path). Explicitly **local-only** — the API stores nothing; label it as such in the UI.
- App theme switcher reusing the backend's four theme names (Slate / Forest / Cafe / Paper) as visual inspiration; persisted.
- **Tests:** repository CRUD with in-memory DB; controller tests.

### Phase 7 — Hardening & docs

**Branch:** `feat/gui-hardening`

- Integration-ish test pass: run the Flutter app's data layer against the real FastAPI app via `ASGITransport`-equivalent — in practice: a `docker compose up` smoke script plus one recorded-contract test suite.
- Platform matrix check: Android + iOS manual QA script; note desktop/web limitations (R3, R5).
- `gui/README.md`: run commands, base-URL configuration, screenshots.
- Final gates green: `flutter analyze`, `dart format --check`, `flutter test` (+ goldens).

---

## 6. Dependency graph

| Phase | Depends on |
|---|---|
| 0 | — |
| 1 | 0 |
| 2 | 1 |
| 3 | 1, 2 |
| 4 | 3 |
| 5 | 3 |
| 6 | 4, 5 |
| 7 | all |

Phases 4 and 5 are independent of each other (both depend only on 3) → parallelizable branches off `main` after Phase 3.

## 7. Acceptance checklist (definition of done)

- [ ] `flutter analyze`, `dart format --check`, `flutter test` green on every phase branch.
- [ ] Domain validators reject (client-side) every input the backend would answer 4xx for: wrong template, bad language regex, ratio out of range, oversize/unsupported/mismatched audio, both-or-neither input, identical bilingual languages.
- [ ] All §1.4 error codes produce a distinct, human-readable message with a sensible recovery action.
- [ ] Upload progress + elapsed generation timer + cancel work end-to-end against a slow fake.
- [ ] HTML artifact renders in-app (inline JS/CSS intact) and PDF artifact renders in-app; Save/Share use the API-provided filename.
- [ ] No secrets in the app; base URL configurable; nothing merges to `main` without explicit user approval (repo policy).
- [ ] External services mocked everywhere in tests (dio adapter fakes, no live API, no live LLM).

## 8. Risks / decisions to confirm

1. **No progress endpoint (R1):** `POST /notes` is synchronous; the GUI can only show upload progress + elapsed time. If real generation progress is ever wanted, the backend needs a job/id + polling or SSE endpoint — out of scope here.
2. **Timeout policy (R2):** backend `LLM_TIMEOUT_SECONDS` defaults to 120 s with up to 2 retries, so a request can legitimately take several minutes. Client must not apply a short default timeout; recommend: no timeout during the generating phase, cancel-only, and a UI hint after ~90 s.
3. **WebView reach (R3):** `flutter_inappwebview` covers Android/iOS well; desktop/web support is weaker. Fallback shipped in Phase 5: "open in external browser" (write artifact to a temp file / hand off URL).
4. **Flutter Web + CORS (R4):** if the GUI targets web, the API currently sets no CORS headers → the backend would need `CORSMiddleware` (small change, flagged for a future backend phase, not part of this plan).
5. **No server history (R5):** re-downloading an old artifact is impossible by design today; Phase 6 keeps local copies instead. If re-download matters, add a `DocumentStore`/`GET /notes/{id}` backend phase first (backend PLAN.md risk #4).
6. **MIME truthfulness (R6):** `file_picker`-provided mimes may be wrong; the GUI must derive `Content-Type` from the extension map (Phase 1) or the backend will answer 415 `audio_mime_mismatch`.
7. **25 MB uploads on mobile networks (R7):** show size before upload, warn above a threshold, and rely on upload progress + cancel rather than silent failure.
