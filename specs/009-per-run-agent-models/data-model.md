# Data model: Per-run, per-agent model selection

## TeamSettings (hosted record, `team/settings.json`)

| Field | Type | Rule |
|---|---|---|
| `allowed_models` | list of profile names, default `[]` | sorted, unique; every name saved must be an eligible Gemini profile or catalogue model; administrators only |

Changes are audited as `settings.update`, like every other setting.

## RunModels (part of RunMeta, `runs/{id}/meta.json`)

| Field | Type | Meaning |
|---|---|---|
| `chosen` | map agent → profile, default `{}` | the member's explicit choices |
| `default_model` | profile name or null | the deployment-wide default when the run was submitted |
| `defaults` | map agent → profile | each assignable agent's default when the run was submitted |

`RunMeta.models` is a `RunModels` or null; null for runs stored before this feature, which then use
the deployment's configuration as before. It is written once, on submission.

Effective model of an agent: `chosen[agent]`, else `defaults[agent]`. Once a run is planned, its
workspace `RunConfiguration` (assignments and profile definitions) is what every segment uses.

## SelectableModel (response only)

| Field | Type | Source |
|---|---|---|
| `name` | string | profile name; for a catalogue model, its model ID |
| `label` | string | last path segment of the model ID |
| `capabilities` | string | summary of the profile's declared capabilities, plus "processed outside the EU" and the catalogue's note where they apply |
| `price_known` | bool | whether the profile has pricing |

## Gemini catalogue (`src/co_scientist/gemini_models.toml`)

| Field | Meaning |
|---|---|
| `id` | Google's model ID, without `google/`; also the profile name |
| `locations` | Vertex locations that serve it, in order of preference |
| `input`, `output`, `cached` | USD per million tokens on the global endpoint; +10% elsewhere |
| `max_output` | output limit of one non-streaming request |
| `note` | optional: preview, retirement, access |

A chosen entry becomes an ordinary profile in the run's configuration, with the project of the
default model's profile if that is on Vertex, else of the first Gemini profile, else of the first
Vertex profile.

## Assignable agents

`supervisor`, `generation`, `reflection`, `ranking`, `proximity`, `evolution`, `meta_review`.
Not assignable: `safety`, the embedding model, `similarity`.
