# Contract: Gateway Profiles and the Region Policy (`co-scientist.toml`)

Extends [the hypothesis engine's configuration contract](../../001-hypothesis-engine/contracts/config.md).
Everything there still holds; this contract adds gateway profiles and the `[region_policy]` table.
Field meanings are in [data-model.md](../data-model.md).

## Example: team deployment on Vertex AI, EU by default

```toml
[models.opus]                         # Claude through the Vertex gateway, EU multi-region
provider = "anthropic"
platform = "vertex"
project_id = "acme-coscientist"
region = "eu"
model = "claude-opus-5-5"
pricing = { input_per_mtok = 4.0, output_per_mtok = 20.0, cache_read_per_mtok = 0.2, endpoint_premium = 0.10 }
defaults = { effort = "high" }

[models.gemini-flash]                 # a non-Claude model through the same gateway and project
provider = "openai_compatible"
platform = "vertex"
project_id = "acme-coscientist"
region = "europe-west4"
model = "google/gemini-2.5-flash"
capabilities = { structured_output = "json_mode", tool_calling = true, context_window = 1048576 }
# no pricing: cost is reported as unknown; token and time budgets still apply

[models.us-only-model]                # a model GCP serves only outside the EU: allowed below
provider = "openai_compatible"
platform = "vertex"
project_id = "acme-coscientist"
region = "us-central1"
model = "meta/llama-4-maverick-17b-128e-instruct-maas"

[agents]
default = "opus"

[agents.generation]
model = "gemini-flash"

[agents.proximity]
model = "us-only-model"

[region_policy]
mode = "eu"                           # the only mode; omit the whole table for no policy
eu_hosts = []                         # hosts of non-gateway profiles that process in the EU
extra_eu_locations = []               # EU regions newer than the built-in list

[[region_policy.allow]]               # administrator opt-in, one model at one location
model = "meta/llama-4-maverick-17b-128e-instruct-maas"
location = "us-central1"
reason = "Not served in the EU; approved for non-sensitive runs"
```

Model IDs above are examples; which models each location serves is checked in the Vertex Model
Garden, not by this tool.

## Rules

**Gateway profiles**

- `platform = "vertex"` is valid for `provider = "anthropic"` and `provider = "openai_compatible"`.
- A gateway profile MUST set `project_id` and `region`. `region` is a Vertex location: `global`,
  `eu`, `us`, or a region such as `europe-west4`.
- A gateway profile MUST NOT set `api_key_env`. It authenticates with Google Application Default
  Credentials. Under a region policy it MUST NOT set `base_url` either; the host is derived from
  `region` (research R3).
- `openai_compatible` gateway profiles use Vertex model IDs with their publisher prefix
  (`google/…`, `meta/…`); the publisher is the part before the first `/`. Anthropic gateway profiles
  have publisher `anthropic`.
- `pricing.endpoint_premium` (fraction, default 0) raises the computed cost, for example `0.10`
  for Claude on `eu` or a region.
- Installing the `vertex` extra (`uv sync --extra vertex`, or `pip install
  "co-scientist[vertex]"`) is required to use gateway profiles; without it, `models check` names the
  extra.

**Region policy**

- Without a `[region_policy]` table nothing is refused; locations are still recorded.
- With `mode = "eu"`, every chat and embedding profile is classified before any model call:
  - a gateway profile by its `region`: EU when it is `eu` or in the built-in EU region list or
    `extra_eu_locations`; non-EU otherwise (including `global` and `us`);
  - any other profile by its endpoint host: EU only when the host is in `eu_hosts`; non-EU otherwise
    (including the provider's default public endpoint when `base_url` is unset).
- A non-EU profile is accepted only when a `[[region_policy.allow]]` entry matches its `model`
  and `location` exactly (for non-gateway profiles, `location` is the host). Otherwise
  `models check` and `run start` fail with exit code 5 and, for each refused profile:
  `region policy: profile 'NAME' routes model 'MODEL' to non-EU location 'LOCATION'; add a
  [[region_policy.allow]] entry to permit it`.
- Profiles that no agent uses are still checked, so a refused route cannot be switched on later by a
  `--model` override.
- No CLI option, run setting or environment variable relaxes the policy. `--model` and
  `--default-model` overrides are checked against it like the file's own assignments.

## `co-scientist models check` additions

For each profile in use: `route` (publisher, model, location), `region` (`eu`, `non-eu
(allow-listed)`, or `refused`), plus the existing capabilities, fallbacks and reachability. A failing
route shows the gateway's error message without credentials. Exit codes unchanged: 1 for an
unreachable endpoint, 5 for a capability or region-policy refusal.

## `co-scientist status` and `export` additions

When any call of the run used a non-EU route, `status` prints
`non-EU processing: MODEL at LOCATION (N calls)` per route, and both export formats include a
`non_eu_processing` section listing the same, and each affected hypothesis's provenance shows its
location.
