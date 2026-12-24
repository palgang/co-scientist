# Contract: Model Configuration (`co-scientist.toml`)

Model choices live in a TOML file: `--config PATH`, else `./co-scientist.toml`, else
`~/.config/co-scientist/config.toml`. The file declares named **model profiles** and assigns them to
agents. Field meanings are in [data-model.md](../data-model.md) (`ModelProfile`,
`AgentModelAssignment`). Credentials are never written in the file: a profile names the
environment variable that holds its key (`api_key_env`); the Anthropic adapter also accepts the
SDK's standard credential chain. Vertex AI gateway profiles and the optional `[region_policy]`
table are specified in
[`specs/002-vertex-model-gateway/contracts/config.md`](../../002-vertex-model-gateway/contracts/config.md).

## Example: mixed hosted and on-premises

```toml
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"
defaults = { effort = "high" }

[models.sonnet]
provider = "anthropic"
model = "claude-sonnet-5-5"
defaults = { effort = "medium" }

[models.local-llama]                  # on-prem vLLM server
provider = "openai_compatible"
base_url = "http://gpu-node-1.internal:8000/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
api_key_env = "VLLM_API_KEY"          # optional for servers without auth
capabilities = { structured_output = "native_json_schema", tool_calling = true, context_window = 131072 }
# no pricing: cost is reported as unknown; token and time budgets still apply

[models.ollama-qwen]                  # workstation Ollama
provider = "openai_compatible"
base_url = "http://localhost:11434/v1"
model = "qwen3:32b"
capabilities = { structured_output = "json_mode", tool_calling = true, context_window = 32768 }

[models.local-embed]
provider = "openai_compatible"
kind = "embedding"
base_url = "http://gpu-node-1.internal:8001/v1"
model = "BAAI/bge-m3"

[agents]
default = "opus"                      # used by any agent not listed below
embedding = "local-embed"             # Proximity embeddings; omit for TF-IDF
similarity = "auto"                   # auto | embeddings | model_judged | tf_idf

[agents.generation]
model = "opus"
effort = "high"

[agents.reflection]
model = "opus"

[agents.ranking]                      # many matches: cheaper model
model = "sonnet"

[agents.proximity]
model = "local-llama"

[agents.evolution]
model = "local-llama"

[literature]
source = "builtin"                    # builtin | scholarly_api | local_corpus | none
```

Since specs/007 the default `source` is `scholarly_api`, the fallback follows from the source, and
`verify_dois`, `contact_email` and `openalex_api_key_env` are added; see
[specs/007 contracts/config.md](../../007-credible-literature-sources/contracts/config.md).

## Example: fully on-premises (air-gapped)

```toml
[models.local-llama]
provider = "openai_compatible"
base_url = "http://gpu-node-1.internal:8000/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
capabilities = { structured_output = "native_json_schema", tool_calling = true }

[agents]
default = "local-llama"

[literature]
source = "local_corpus"
corpus_dir = "/data/papers"
```

## Rules

- Every agent resolves to exactly one chat profile: its own assignment, else `agents.default`.
  A missing default with an unassigned agent is a config error.
- Unknown keys, unknown profile names, an embedding profile assigned to a chat agent, and a
  `base_url` without a scheme are config errors reported with file and key.
- `agents.similarity` chooses how Proximity measures closeness. `auto` (the default) is embeddings
  when `agents.embedding` names an embedding profile and TF-IDF otherwise, so similarity costs
  model calls only when asked for by name. `embeddings` without such a profile is a config error.
  `model_judged` scores every pair with the model assigned to `agents.proximity`.
- `capabilities` overrides the adapter's defaults for that model. Adapter defaults: `anthropic`
  declares native structured output, tool calling, built-in web search and effort control;
  `openai_compatible` declares tool calling and `json_mode` only, so local models are treated
  conservatively unless the profile says more.
- CLI overrides for a single run: `--model generation=local-llama` (repeatable) and
  `--default-model NAME`. The resolved assignment is snapshotted into the run configuration.
- `co-scientist models check` validates the file, pings each endpoint with a minimal request, and
  prints each agent's resolved model, capabilities and the fallbacks it will use.
