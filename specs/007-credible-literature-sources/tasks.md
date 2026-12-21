# Tasks: Credible Literature Sources

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/)

**Tests**: written first for each story (Principle V).

## Format: `[ID] [P?] [Story] Description`

## Phase 1: Foundational (records and settings)

- [x] T001 Tests: `SourceRecord` gains `kind`, `retracted`, `doi`, `doi_check` and `Review` gains `evidence_strength`, all defaulted; a record stored without them loads with `unknown`/`False`/`None`/`not_checked`/`None`, in `tests/contract/test_memory_store.py`
- [x] T002 Implement `SourceKind`, `DoiCheck` in `src/co_scientist/models/telemetry.py`, `EvidenceStrength` in `src/co_scientist/models/review.py`; `SourceRef.kind/retracted/doi` in `src/co_scientist/providers/base.py`
- [x] T003 Tests: `[literature]` defaults (`scholarly_api`, fallback resolved per source), `builtin`/`builtin` refused, `verify_dois` auto rule, `contact_email` validation, `openalex_api_key_env` default, in `tests/unit/test_config.py`
- [x] T004 Implement `LiteratureSettings` changes in `src/co_scientist/models/run.py`

## Phase 2: US1 — Scholarly first, web fallback (P1)

- [x] T005 [US1] Tests: default config plans `scholarly_api` for Generation, Reflection, Evolution; `web_fallback` true for a model with built-in search, note "unavailable" without it and no problem; explicit `builtin` unchanged; local corpus has no fallback; `models list --json` rows carry `literature_source` and `web_fallback`, in `tests/unit/test_capabilities.py` and `tests/contract/test_cli_us1.py`
- [x] T006 [US1] Implement `AgentPlan.web_fallback` and notes in `src/co_scientist/providers/registry.py`; rows and table in `src/co_scientist/cli.py`
- [x] T007 [US1] Tests: tools an executor appends are offered on the next round (`run_tool_loop` via `AgentLLM.structured`), in `tests/contract/test_provider.py`
- [x] T008 [US1] Tests: client-tools search that errors or returns nothing adds the built-in tools once and records the note; no fallback without `web_fallback`; retrieve-then-generate with no hits offers the built-in tools, in `tests/contract/test_agents_us1.py`
- [x] T009 [US1] Implement the fallback in `AgentContext.literature_kit` (`src/co_scientist/agents/base.py`) and pass the tool list through in `AgentLLM.structured`
- [x] T010 [US1] Make tests that relied on the old default state their literature source or inject a source, so no test reaches the network

## Phase 3: US2 + US3 — Source types and OpenAlex (P1/P2)

- [x] T011 [P] [US2] Tests: URL classification (preprint hosts, publishers, subdomains, DOI prefixes, other DOIs unknown, other http web, file local), DOI extraction, Crossref type mapping, title matching, in `tests/unit/test_credibility.py`
- [x] T012 [US2] Implement `src/co_scientist/literature/credibility.py`
- [x] T013 [US2] [US3] Tests: Europe PMC preprint/peer-reviewed/retracted and DOI; arXiv preprint; OpenAlex parsing (type, host type, retraction, abstract rebuild, DOI, API key parameter only when set); interleaving and DOI de-duplication; one failing service (incl. 429) leaves the others, in `tests/unit/test_scholarly_api.py`
- [x] T014 [US2] [US3] Implement in `src/co_scientist/literature/scholarly_api.py`; `build_source` passes the key from the environment; local corpus hits typed `local`
- [x] T015 [US2] Tests: collector copies type/retraction/DOI and classifies web hits; `render` and search tool JSON show type and retraction, in `tests/contract/test_agents_us1.py`
- [x] T016 [US2] Implement in `src/co_scientist/literature/__init__.py`

## Phase 4: US4 — DOI checks (P2)

- [x] T017 [P] [US4] Tests: `CrossrefVerifier` verified / mismatch / not found / error → not checked; `mailto` only when set; one request per DOI under concurrency; type refinement for web/unknown only, in `tests/unit/test_crossref.py`
- [x] T018 [US4] Implement `CitationVerifier` in `src/co_scientist/providers/base.py` and `src/co_scientist/literature/crossref.py`; `build_verifier` honours `verify_dois`
- [x] T019 [US4] Tests: Generation, Evolution and Reflection record DOI checks on cited sources; no verifier → not checked; a failing verifier does not fail the task, in `tests/contract/test_agents_us1.py` / `test_agents_us2.py`
- [x] T020 [US4] Implement `AgentContext.verify_citations`, call it in the three agents, create the verifier per run in `src/co_scientist/supervisor/supervisor.py`

## Phase 5: US5 — Evidence strength (P2)

- [x] T021 [US5] Tests: full and deep reviews store `evidence_strength`; initial reviews do not; prompts are `@2` and mention source types and retraction, in `tests/contract/test_agents_us1.py`
- [x] T022 [US5] Implement the grounded review schema in `src/co_scientist/agents/reflection.py`; update `reflection_full.md`, `reflection_deep.md`; update `tests/fixtures/scripted.py` and recordings

## Phase 6: Display (US2, US4, US5)

- [x] T023 [P] Tests: `hypotheses show` and Markdown export show type, RETRACTED, DOI check and evidence strength; older records show "type unknown" and nothing else, in `tests/unit/test_lifecycle_and_export.py` / `tests/contract/test_cli_us3.py`
- [x] T024 Implement in `src/co_scientist/cli.py`, `src/co_scientist/export.py`
- [x] T025 [P] Tests: web UI sources list labels and RETRACTED badge, review evidence, in `tests/ui/js/render.test.mjs`
- [x] T026 Implement in `src/co_scientist/hosted/ui/render.js` (and `styles.css`)

## Phase 7: Polish

- [x] T027 Docs: `README.md`, `docs/models.md` (literature section, new hosts, OpenAlex key), 001 `contracts/config.md` and `data-model.md` pointers to this spec
- [x] T028 Full local sequence

## Dependencies

T001–T004 first. T005 → T006; T007 → T009; T008 → T009 → T010. T011 → T012 → (T013 → T014, T015 → T016). T017 → T018 → T019 → T020. T021 → T022. T023–T026 after T002 and T022. T027, T028 last.
