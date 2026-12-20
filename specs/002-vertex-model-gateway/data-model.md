# Data Model: Model Gateway on Vertex AI with a Region Allow-List

Changes to the records in [the hypothesis engine's data model](../001-hypothesis-engine/data-model.md).
Every new field is optional with a default, and records are stored as JSON in the `records` table,
so workspaces written before this feature load unchanged and the schema version stays 1. A
workspace written by this version opens in an older version too (unknown JSON fields are ignored
on read: **to confirm** in T004, otherwise documented as one-way).

## ModelProfile (changed)

| Field | Change |
|---|---|
| `platform` | `"vertex"` now also valid for `openai_compatible` |
| `region` | For `platform = "vertex"`: the Vertex location; required |
| `project_id` | Required for `platform = "vertex"` |
| `api_key_env` | Must be unset for `platform = "vertex"` |
| `pricing.endpoint_premium` | New, float ≥ 0, default 0; cost × (1 + premium) |

Derived (not stored): `publisher` (`anthropic`, or the prefix of an `openai_compatible` model ID),
`location` (gateway: `region`; others: endpoint host), `gateway_host` (research R3).

## RegionPolicy (new, configuration only)

| Field | Type | Rule |
|---|---|---|
| `mode` | `"eu"` | The only mode |
| `eu_hosts` | list of host names | Non-gateway endpoints that process in the EU |
| `extra_eu_locations` | list of Vertex locations | Added to the built-in EU list |
| `allow` | list of `RegionAllowEntry` | Administrator opt-ins |

`RegionAllowEntry`: `model` (exact model ID), `location` (exact Vertex location or host),
`reason` (free text, required, shown by `models check`).

Classification of a profile: `RegionClass` = `eu` | `non_eu`; a `non_eu` profile is
`allowed` when an entry matches, else `refused`.

## ModelCallRecord (changed)

| Field | Type | Meaning |
|---|---|---|
| `publisher` | str \| None | Publisher of the model on the gateway |
| `requested_model` | str \| None | The profile's model ID; `model` keeps the served model |
| `location` | str \| None | Vertex location, or endpoint host for non-gateway profiles |
| `region_class` | `"eu"` \| `"non_eu"` \| None | None when no policy and location unknown |
| `usage_reported` | bool, default true | False when the response carried no usage |

## Provenance (changed)

| Field | Type | Meaning |
|---|---|---|
| `location` | str \| None | Location of the call that produced the hypothesis |
| `region_class` | `"eu"` \| `"non_eu"` \| None | Its classification |

## Run status and export (derived)

`non_eu_processing`: list of `{model, location, calls}` aggregated from the run's
`ModelCallRecord`s with `region_class = "non_eu"`. Empty for EU-only runs. Not stored separately.
