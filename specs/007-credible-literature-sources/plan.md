# Implementation Plan: Credible Literature Sources

**Branch**: `claude/project-thread-3m33eo` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

`[literature]` defaults to the scholarly APIs, and its fallback, when not set, follows from the
source: built-in web search for the scholarly APIs, the scholarly APIs for built-in web search (as
today) and none for a local corpus. Planning gives each literature agent a `web_fallback` flag when
its model has built-in web search. At run time the agent's literature kit wraps the scholarly
search: the first search in a step that fails or finds nothing adds the provider's built-in web
search tools to the tools offered for the rest of the step (the tool loop reads its tool list each
round) and records a note in the run's event log. In retrieve-then-generate mode the same happens
before the single call.

Each source carries a type, a retracted flag, an optional DOI and a DOI check result. The scholarly
source sets them from Europe PMC, arXiv and a new OpenAlex client; web hits are classified from
their address by a small fixed list; local corpus hits are `local`. A `CitationVerifier` interface,
implemented by a Crossref client, checks each cited DOI once per run (cached per DOI, shared by the
run's tasks) after Generation, Evolution and Reflection resolve their citations. Sources are shown
to models with their type and retraction flag. Full and deep reviews gain a required
`evidence_strength`, with new prompt versions. Every surface that lists a hypothesis's sources or
its reviews shows the new facts. New fields have defaults, so older workspaces read unchanged.
Decisions are in [research.md](./research.md); records in [data-model.md](./data-model.md); the
configuration and display contracts in [contracts/](./contracts/).

## Technical Context

**Language/Version**: Python 3.12; JavaScript ES2022 modules for the web UI (no build step)

**Primary Dependencies**: none new (`httpx` and `defusedxml` already used by the scholarly source)

**Storage**: SQLite workspace, records as validated JSON; new optional fields on `SourceRecord` and
`Review`; no table or schema version change

**Testing**: pytest with `httpx.MockTransport` for OpenAlex, Europe PMC, arXiv and Crossref
responses; `FakeModelProvider` and `ScriptedScientist`; `node --test` for rendering via
`tests/ui/test_ui_js.py`

**Target Platform**: CLI on Linux/macOS; hosted Cloud Run API and workers (specs/003, 004)

**Project Type**: single Python package with a CLI and a static web UI

**Performance Goals**: at most one Crossref request per distinct cited DOI per run; scholarly
services queried concurrently as today

**Constraints**: offline, deterministic tests; on-premises configurations make no scholarly or
Crossref request (FR-024 of 001); no provider-only capability required (constitution); secrets only
from the environment

**Scale/Scope**: about 5 hits per search, tens of cited DOIs per run

## Constitution Check

| Principle | How the plan complies | Status |
|---|---|---|
| I. Scientist in the loop | Labels, retraction flags, DOI checks and evidence strength inform the scientist; nothing is decided or hidden on their behalf. | Pass |
| II. Grounded and traceable | FR-020 unchanged; sources gain type, retraction, DOI and check result; reviews gain evidence strength; prompt versions change so provenance names the prompt. | Pass |
| III. Safety | No change to safety screening or withholding. | Pass |
| IV. Modularity | OpenAlex sits inside the existing `LiteratureSource` implementation; Crossref behind a new `CitationVerifier` interface with a fake in tests; prompts stay versioned files. The web search fallback uses the provider-neutral built-in tool specs, and is only offered to models that declare built-in web search, so no agent depends on it. | Pass |
| V. Test-first | Unit tests for classification, OpenAlex and Europe PMC parsing, Crossref checks and settings; contract tests for the agent context, tool loop and records; tests seen failing first. | Pass |
| VI. Observable, budgeted | Fallback use and DOI check failures are reported as task notes in the run's event log. No model calls added; budget and cost accounting unchanged. | Pass |
| VII. Simplicity | No new service, dependency or framework; one interface added because Crossref needs a test fake. | Pass |
| Technical constraints | Persisted records gain optional fields with defaults (documented as backwards-compatible; older app versions cannot read new records, see data-model.md). OpenAlex key read from an environment variable only. | Pass |

Sensitive changes (CLAUDE.md), called out in the PR: new external hosts `api.openalex.org` and
`api.crossref.org`; the default literature source now sends search queries to Europe PMC, arXiv and
OpenAlex instead of the model provider; an optional OpenAlex API key read from the environment;
persisted `SourceRecord` and `Review` gain fields.

Post-design re-check: unchanged, Pass.

## Project Structure

### Documentation (this feature)

```text
specs/007-credible-literature-sources/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md, tasks.md
├── checklists/requirements.md
└── contracts/config.md, contracts/display.md
```

### Source Code (repository root)

```text
src/co_scientist/models/run.py               # LiteratureSettings: defaults, effective fallback, DOI checks, contact, key env
src/co_scientist/models/telemetry.py         # SourceKind, DoiCheck; SourceRecord fields
src/co_scientist/models/review.py            # EvidenceStrength; Review.evidence_strength
src/co_scientist/providers/base.py           # SourceRef fields; CitationVerifier protocol
src/co_scientist/providers/registry.py       # AgentPlan.web_fallback; plan notes; tool list passed through
src/co_scientist/providers/tool_loop.py      # documents that tools are read each round
src/co_scientist/literature/__init__.py      # collector keeps type/DOI; render and hit JSON show type; build_verifier
src/co_scientist/literature/credibility.py   # URL and DOI classification, title matching (new)
src/co_scientist/literature/scholarly_api.py # OpenAlex, Europe PMC labels, interleave and de-duplicate
src/co_scientist/literature/crossref.py      # CrossrefVerifier (new)
src/co_scientist/literature/local_corpus.py  # local type
src/co_scientist/agents/base.py              # fallback in literature_kit; verify_citations
src/co_scientist/agents/{generation,evolution,reflection}.py
src/co_scientist/prompts/reflection_full.md, reflection_deep.md
src/co_scientist/supervisor/supervisor.py    # verifier per run
src/co_scientist/cli.py, export.py           # show type, retraction, DOI check, evidence strength
src/co_scientist/hosted/ui/render.js         # same in the web UI

tests/unit/test_credibility.py, test_crossref.py, test_scholarly_api.py (new), test_capabilities.py, test_config.py
tests/contract/test_agents_us1.py, test_memory_store.py, test_provider.py
tests/unit/test_references.py or test_lifecycle_and_export.py (display)
tests/ui/js/render.test.mjs, fixtures.mjs
tests/fixtures/scripted.py, recordings
```

**Structure Decision**: extend the existing literature package, agents and display surfaces; two
new modules inside `literature/`.

## Complexity Tracking

None.
