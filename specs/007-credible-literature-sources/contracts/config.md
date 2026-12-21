# Contract: `[literature]` configuration and planning

Extends [001 contracts/config.md](../../001-hypothesis-engine/contracts/config.md).

```toml
[literature]
source = "scholarly_api"          # default; builtin | scholarly_api | local_corpus | none
# fallback = "builtin"            # default for scholarly_api; see table
# verify_dois = true              # default: on when the source or fallback reaches the network
# contact_email = ""              # sent to Crossref as `mailto` when set
# openalex_api_key_env = "OPENALEX_API_KEY"   # variable read for an optional OpenAlex key
max_results = 5
```

## Fallback when not set

| `source` | Effective `fallback` | Meaning |
|---|---|---|
| `scholarly_api` | `builtin` | Web search for the rest of a step once a scholarly search fails or finds nothing, if the model has built-in web search |
| `builtin` | `scholarly_api` | As before: used when the model has no built-in web search |
| `local_corpus` | `none` | No fallback |
| `none` | `none` | No literature |

Rules:

- `source = "builtin"` with `fallback = "builtin"` is a configuration error (exit 2), as today.
- An explicit `fallback = "builtin"` with `local_corpus` enables the run-time web fallback.
- A model without built-in web search and an effective `builtin` fallback: the plan adds the note
  `web search fallback unavailable: model has no built-in web search`; not a problem, the run starts.
- With the fallback available, the note is `web search fallback when scholarly search finds nothing`.
- `contact_email`, when set, must contain `@` (exit 2 otherwise).
- `verify_dois` unset: on if `source` or the effective fallback is `scholarly_api` or `builtin`.

## `models list --json` / `models check --json` agent rows

Each row gains:

| Key | Value |
|---|---|
| `literature_source` | `builtin`, `scholarly_api`, `local_corpus` or `none`: the source the agent uses |
| `web_fallback` | `"available"`, `"unavailable"` or `null` (no web fallback configured for this agent) |

The table output shows the same in the `literature` column, e.g. `client_tools: scholarly_api +
web fallback`.

## Run-time event notes

| When | Note (prefixed with the agent name in the event log) |
|---|---|
| A scholarly search in a step fails or finds nothing and the fallback is enabled | `scholarly search found nothing for '<query>': web search fallback enabled` |
| A DOI check could not be completed | `DOI check failed for <doi>: <reason>` |
