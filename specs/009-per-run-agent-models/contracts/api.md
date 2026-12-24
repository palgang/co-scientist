# Contract: Hosted API additions

Extends [003 contracts/api.md](../../003-gcp-team-workers/contracts/api.md).

| Method and path | Who | Result |
|---|---|---|
| `GET /api/models` | any member | `{agents: [{agent, default, default_label}], models: [SelectableModel]}`; `models` is `[]` when nothing is allowed |
| `GET /api/admin/models` | admin | `{models: [SelectableModel + {allowed}], stale: [name], outside_policy: [label]}`: every eligible Gemini profile and catalogue model, allowed names the deployment no longer offers, and catalogue models the region policy refuses |
| `PUT /api/admin/models` | admin | body `{allowed: [name]}`; the same answer as GET; audited; `422 invalid_models` for a name that is neither an eligible profile nor a catalogue model |
| `POST /api/runs` | any member | accepts `models: {agent: profile}` (optional) |
| `GET /api/runs`, `GET /api/runs/{id}` | any member | run metadata carries `models` ([data-model.md](../data-model.md)) |
| `GET /api/settings` | any member | `allowed_models` only for administrators |
| `PUT /api/settings` | admin | without `allowed_models`, the stored list is kept; with it, new names must be eligible |
| `GET /api/runs/{id}/export?format=json` | any member | profiles without `project_id`, `base_url`, `api_key_env` |

A refused choice is `422`:

```json
{"error": "invalid_models",
 "message": "generation: 'x' is not one of the allowed models",
 "problems": [{"agent": "generation", "message": "'x' is not one of the allowed models"}]}
```

Messages, one per agent, the first that applies:

| Case | Message after the agent's name |
|---|---|
| `safety` | the safety screen always uses the deployment's model and cannot be changed |
| unknown agent, `embedding`, `similarity` | unknown agent; valid: … |
| not on the allow-list, or no longer an eligible profile | '…' is not one of the allowed models |
| missing capability | as in `models check` |
| region policy | model '…' is outside the deployment's region policy |

The choice is checked before the cap and concurrency limits. `503 config_error` when the
deployment's configuration cannot be read; the details go to the log only.

Status messages, and model IDs that are resource paths (tuned models), have project identifiers and URLs replaced.
