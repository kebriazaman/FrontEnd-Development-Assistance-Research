# Implementation audit against the proposal/defense workflow

This file records what the complete prototype implements after re-verification.

| Proposal requirement | Implemented module / evidence |
|---|---|
| Development-time assistant | `agent.py`, optional `desktop/app.py` tray UI |
| Actively keep code analysis current | `ProjectIndex.refresh_if_changed()` in the persistent agent |
| Capture frontend API responses during development | `monitor/mitm_addon.py` captures successful GET+JSON responses from the running frontend browser |
| Schema extraction/version history | `schema/extractor.py`, SQLite `endpoint_state` + `schema_history` |
| Detect add/remove/rename/move/type changes | `schema/diff.py` |
| Static + runtime mapping | Tree-sitter JS/JSX graph + runtime route/referer/API evidence |
| Endpoint → service → hook/state → component → props → JSX | `analysis/*`, `ProjectIndex`, explicit `PASSES_PROP`/`RECEIVES_PROP`, field/JSX edges |
| Focused affected-code extraction | `localization/locator.py`, `localization/packager.py` |
| LLM input: old/new schema, diff, affected code, evidence, constraints | `llm/prompt_builder.py`; also supplies redacted old/new payload samples and focused graph context |
| Model-independent LLM | `LLMProvider` + command provider; optional OpenAI Responses provider |
| Do not modify unrelated files | LLM allowlist + `CandidateWorkspace.apply()` path enforcement |
| Temporary working copy | `.fda/worktrees/<run>/candidate` |
| Static validation | JS/JSX AST parse + configurable lint/test/build commands |
| Limited validation refinement | `WorkflowOrchestrator` validation feedback loop |
| Stable UI baseline | reconstructed from unchanged frontend source + stored previous API payload before candidate code is accepted |
| Controlled browser environment | Playwright Python + API mocking |
| DOM regression | semantic important-element comparison |
| Data-binding validation | old/new field value visibility + broken-value/dangling-removal checks |
| State validation | loading / success / empty / error browser states |
| Visual regression | full-page screenshots, pixel threshold, diff image, field-removal warning handling |
| Runtime errors | new console errors, page exceptions, navigation failures, expected API-exercise check |
| Layout evidence | new horizontal overflow/off-screen important elements |
| Accessibility | axe-core comparison against baseline |
| LLM-assisted regression reasoning | deterministic report is sent to LLM for explanation/suggestions only |
| Regression refinement loop | failed regression → LLM feedback → new focused patch → validation → regression again |
| Final patch + regression report | `review_bundle.json` + `patch.diff` |
| Developer accepts/rejects/manually reviews | CLI `accept`/`decline` + PySide6 review UI; source remains untouched until accept |
| Reproducible experiment artifacts | per-run old/new payload/schema/diff/graph/prompts/responses/validation/regression/decision records |

## Important implementation-language adaptation

The approved proposal text is TypeScript-oriented. The finalized implementation decision for this research prototype is:

- **research/analyzer/regression framework:** Python
- **target frontend:** React JavaScript/JSX

Therefore the TypeScript-specific validation/type-interface steps are implemented with JavaScript/JSX AST/data-flow evidence plus ESLint/tests/build, while the research pipeline and contribution remain the same.

## Terminology

The module is best described academically as **hybrid frontend/UI-level regression evaluation**, not complete human-centered UX/usability evaluation. It detects measurable UI/interaction degradation through DOM, data, UI-state, visual/layout, runtime, accessibility, and automated-test evidence.
