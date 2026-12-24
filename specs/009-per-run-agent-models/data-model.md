# Data model: Per-run, per-agent model selection

## TeamSettings (hosted record, `team/settings.json`)

| Field | Type | Rule |
|---|---|---|
| `allowed_models` | list of profile names, default `[]` | sorted, unique; every name saved must be an eligible Gemini profile; administrators only |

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
| `name` | string | profile name |
| `label` | string | last path segment of the model ID |
| `capabilities` | string | summary of the profile's declared capabilities |
| `price_known` | bool | whether the profile has pricing |

## Assignable agents

`supervisor`, `generation`, `reflection`, `ranking`, `proximity`, `evolution`, `meta_review`.
Not assignable: `safety`, the embedding model, `similarity`.
