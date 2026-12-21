# Data Model: Credible Literature Sources

Extends [001 data-model.md](../001-hypothesis-engine/data-model.md). All new fields are optional
with defaults, so stored records from earlier versions load unchanged (FR-017).

## SourceRecord (kind `source`)

| Field | Type | Default | Notes |
|---|---|---|---|
| kind | enum: `peer_reviewed`, `preprint`, `web`, `local`, `unknown` | `unknown` | Set when retrieved (research.md R3); a successful DOI check may refine `web`/`unknown` |
| retracted | bool | `false` | From Europe PMC or OpenAlex metadata |
| doi | string or null | null | Lower case, without `https://doi.org/` |
| doi_check | enum: `verified`, `mismatch`, `not_found`, `not_checked` | `not_checked` | Set when a hypothesis or review cites the source |
| retrieved_from | string | `""` | The search service: `Europe PMC`, `OpenAlex`, `arXiv` or `local corpus`; empty for provider web search |

## SourceRef (provider interface, not persisted)

Gains `kind` (null: classify from the URL), `retracted`, `doi` and `retrieved_from`, which the collector copies to
the `SourceRecord`.

## Review (kind `review`)

| Field | Type | Default | Notes |
|---|---|---|---|
| evidence_strength | enum: `strong`, `moderate`, `weak`, `none`, or null | null | Required from the model for full and deep reviews; null for other kinds and older records |

## LiteratureSettings (`[literature]`, part of RunConfiguration)

| Field | Type | Default | Notes |
|---|---|---|---|
| source | enum: builtin, scholarly_api, local_corpus, none | `scholarly_api` | Was `builtin` |
| fallback | enum or null | null | Null resolves per research.md R2; `builtin` with `source = builtin` refused |
| verify_dois | bool or null | null | Null: on when source or effective fallback is `scholarly_api` or `builtin` |
| contact_email | string | `""` | Sent to Crossref as `mailto` when set; must contain `@` |
| openalex_api_key_env | string | `OPENALEX_API_KEY` | Name of an environment variable; the key itself is never stored |
| corpus_dir, max_results | unchanged | | |

Runs planned before this feature stored `source` and `fallback` explicitly and keep them on
resume.

## AgentPlan (not persisted)

Gains `web_fallback: bool`, true when the agent's source is `scholarly_api` or `local_corpus`, the
effective fallback is `builtin`, and the model declares built-in web search.

## Compatibility

No migration and no schema version bump. Records written by this version include fields that
earlier versions reject, so opening a workspace with an older version after this one wrote to it is
not supported.
