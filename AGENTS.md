# Project Guidelines & AI Agent Instructions (`agents.md`)

## ⚠️ Active Worktree Instructions (session-local — read first)

> **Temporary guidance for the current agent session only. Delete this section before requesting or performing any merge to `main`.**

- **Assigned agent:** OpenCode
- **Phase:** Phase 3 — Markdown directive dialect + sanitizer policy (see `PLAN.md`)
- **Branch / worktree:** `feat/markdown-dialect` @ `/home/kim/.local/share/opencode/worktree/2fef6c/feat/markdown-dialect`
- Work **only** inside this worktree and on this branch. Do not check out, modify, or delete `main` or any other branch or worktree.
- Do not merge, rebase, or cherry-pick anywhere. Commit only to `feat/markdown-dialect`.
- All rules below still apply (quality gates: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`; file tools only; never commit to `main`).
- **Merging to `main` happens only when the user explicitly requests it.** When that request arrives: remove this section, commit the removal on this branch, and then follow the project's merge workflow.

## 1. Project Overview

This project is a Python-based REST API designed to generate rich, structured study notes (summaries) from academic lectures.

* **Inputs:** Lectures can be submitted either as raw text or audio files (which are transcribed into text), along with optional generation parameters (target language, bilingual translation mode, subject domain, template choice).

* **Processing:** The text is processed by an LLM via an OpenAI-compatible API to produce a structured summary in Markdown (`.md`) with semantic annotations/extensions (callouts, formulas, tables, executive summaries, and vector diagrams).

* **Output:** The generated Markdown is rendered into standalone interactive HTML documents or print-ready PDF documents using customizable templates.

## 2. Target Output Capabilities & Feature Requirements

Based on the reference study guide specification, the system must support the following content and rendering capabilities:

### A. Semantic Content Structure (LLM Output Contract)
The LLM generation pipeline must structure notes using standardized semantic blocks (e.g., via custom Markdown containers/directives or structured intermediate JSON/AST):
* **Metadata Header:** Course/Subject title, Lecture/Unit number, and main topic title.
* **Executive Summary ("Cheat Sheet"):** High-level summary tables and core formulas placed at the very beginning for rapid review.
* **Semantic Callout Blocks:**
  * *Core Rules / Definitions* (`.key` — highlighted key takeaways).
  * *Warnings / Nuances* (`.warn` — edge cases, common pitfalls, contraintuitive points).
  * *Examples / Analogies* (`.ex.extra` — real-world cases, professor anecdotes, analogies).
* **Formulas & Comparative Tables:** Clean mathematical notation and structured comparison tables.
* **Inline Vector Diagrams (SVG):** Capability for the LLM (or a specialized diagram sub-agent) to generate clean, thematic-variable-aware inline `<svg>` charts/graphs (e.g., supply/demand curves) with descriptive captions.
* **Bilingual / Dual-Language Support (Optional):** Ability to generate parallel translations (e.g., primary lecture language + secondary study language via `data-*` attributes) for instant client-side language toggling.

### B. Interactive HTML Template Features
The standalone HTML output templates must provide a rich, self-contained (zero external CDN dependencies) study experience:
* **Table of Contents & ScrollSpy:** Fixed sidebar (responsive top bar on mobile) with active section highlighting and reading progress bar.
* **"Essentials Only" / Review Mode (`Solo lo esencial`):** A toggle button that hides `.extra` blocks (examples, analogies, verbose explanations), leaving only definitions, rules, formulas, and summary tables.
* **Client-Side Full-Text Search:** Instant term search with text highlighting (`<mark>`), match counter, and next/previous navigation.
* **Appearance & Accessibility Controls:** Theme switcher (e.g., Slate, Forest, Cafe, Paper) using CSS variables, plus font-size scaling (`A-` / `A+`) persisted in `localStorage`.
* **Interactive Domain Widgets (Extensible):** Support for embedding optional interactive practice widgets (e.g., formula calculators) when relevant to the lecture topic.
* **Print Optimization (`@media print`):** Dedicated print stylesheet that hides navigation/UI controls, switches to a high-contrast light paper theme, and prevents page breaks inside formulas, tables, and callout boxes (also leveraged during PDF generation).

## 3. Technology Stack & Environment

* **Python Version:** **Python 3.12** (Strictly pinned. Chosen as the most stable LTS-equivalent version with full, mature wheel support for audio processing, PDF rendering, and async libraries).

* **Package & Environment Manager:** `uv` (All dependency management and command execution must go through `uv`).

### Core Libraries

* **Web Framework:** `fastapi` + `uvicorn` (for high-performance async API endpoints and automatic OpenAPI docs).

* **Data Validation & Settings:** `pydantic` (v2) + `pydantic-settings` (strict typing, input validation, and `.env` configuration).

* **LLM & Transcription Client:** `openai` (official async client configured with a custom `base_url` for OpenAI-compatible APIs, handling both chat completions and Whisper audio transcriptions).

* **Markdown & Templating:** `markdown-it-py` + `mdit-py-plugins` (for parsing custom directive blocks like `::: key`, `::: warn`, `::: example`) + `jinja2` (for applying interactive HTML and print templates).

* **HTML Sanitization:** `nh3` (fast Rust-based HTML sanitizer configured with an allowlist for safe tags, `<svg>` elements, and `data-*` translation attributes).

* **PDF Generation:** `weasyprint` (for converting templated HTML/CSS into clean, printable PDFs utilizing `@media print` rules).

* **Testing & Linting:** `pytest`, `pytest-asyncio`, `httpx` (for async API testing), `ruff` (for fast linting and formatting), and `mypy` (for strict static type checking).

## 4. File Operations and Terminal Commands

* **Priority of File Tools:** To read, create, and modify files, **always** use dedicated file tools (`read`, `write`, and `edit`/`patch`/`replace`), rather than shell commands (`cat`, `sed`, `awk`, `echo >`, `python -c`, etc.).

* **Allowed Build, Test, and Check Commands:** Running **only** the following commands (via `uv`) is permitted:

  * `uv run pytest` (running unit and integration tests)

  * `uv run ruff check .` / `uv run ruff format --check .` (linting and formatting verification)

  * `uv run mypy .` (static type verification)

  * `uv sync` (syncing locked dependencies when `pyproject.toml` is updated)

* **Prohibition of Unauthorized Commands:** Do not execute arbitrary shell commands, system installers (`apt`, `brew`, `pip`), background servers (`uvicorn`), or ad-hoc scripts without an explicit request from the user.

## 5. Architecture & Design Principles

The codebase must follow **Clean Architecture** and **Dependency Inversion** principles.

1. **Abstractions First (Interfaces/Protocols):**

   * Core business logic must depend *only* on abstract interfaces (using Python's `abc.ABC` or `typing.Protocol`), never on concrete third-party libraries.

   * Required core abstractions:

     * `AudioTranscriber` (e.g., `async def transcribe(audio_source: BinaryIO) -> str`)

     * `NoteGenerator` (e.g., `async def generate_markdown(transcript: str, options: GenerationOptions) -> str`)

     * `DocumentRenderer` (e.g., `def render(markdown_content: str, template_name: str, output_format: OutputFormat) -> bytes`)

2. **Logic Before Implementation:**

   * **Step 1:** Define domain models (Pydantic schemas for generation options, bilingual settings, section structures), custom exceptions, and abstract interfaces.

   * **Step 2:** Write the core orchestration/use-case services (e.g., `LectureProcessingService`) using only the abstractions.

   * **Step 3:** Write unit tests against the core logic using mock/fake implementations of the abstractions.

   * **Step 4:** Implement concrete adapters (OpenAI API client, Markdown directive parser + Jinja2/WeasyPrint renderers) and wire them together via FastAPI dependency injection (`Depends`).

## 6. Security & Code Quality Standards

* **Input Validation & Sanitization:**

  * Strictly validate uploaded audio file MIME types, extensions, and maximum file sizes before processing.

  * Sanitize all HTML generated from LLM Markdown outputs using `nh3` with a strict allowlist (permitting safe semantic HTML, inline `<svg>` primitives, and `data-*` localization attributes, while stripping `<script>`, `<iframe>`, event handlers `onload`/`onclick`, and external resource URLs to prevent XSS and WeasyPrint SSRF vulnerabilities).

  * Prevent path traversal attacks when selecting templates by validating template names against an explicit allowlist.

* **Secrets Management:** Never hardcode API keys, base URLs, or credentials. Load all sensitive configurations strictly via `pydantic-settings` from environment variables.

* **Type Safety:** Every function, method, and class attribute must have complete Python type annotations. Code must pass `mypy` in strict mode.

* **Testability:** Every new feature or bug fix must include corresponding unit tests. External APIs (OpenAI) and filesystem/PDF engines must be mocked in unit tests.

## 7. Git & Development Workflow

* **Branching Strategy:** Never commit directly to `main`.

* **Feature Workflow:**

  1. Create a new descriptive branch from `main` for every new feature or task (e.g., `feat/domain-abstractions`, `feat/openai-adapter`, `feat/interactive-html-renderer`).

  2. Implement changes adhering to the *Logic First* rule and ensure all tests, type checks, and linters pass.

  3. Present the completed work and test results to the user for review.

  4. **Merge Policy:** Merge into `main` **only after explicit user approval**.