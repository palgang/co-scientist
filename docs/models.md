# Choosing models for each agent

Co-Scientist reaches every model through one provider-neutral interface, so each agent's model is
a configuration choice. See [`contracts/config.md`](../specs/001-hypothesis-engine/contracts/config.md)
for the full file format and [`examples/config/`](../examples/config/) for ready-made files.

## Providers

| `provider` | Reaches | Notes |
|---|---|---|
| `anthropic` | Claude, directly or through Amazon Bedrock (`platform = "bedrock"`) or Google Vertex AI (`platform = "vertex"`) | Native JSON schema output, effort control and built-in web search |
| `openai_compatible` | OpenAI, and any server speaking the OpenAI Chat Completions API: vLLM, SGLang, Ollama, LM Studio, llama.cpp server, Hugging Face TGI, LocalAI | Set `base_url`; also serves embedding profiles (`kind = "embedding"`) |
| `gemini` | Google Gemini (install the `gemini` extra) | Text and JSON output; no tool calling, so literature grounding uses retrieve-then-generate |

`anthropic` and `openai_compatible` also take `platform = "vertex"`: see
[Vertex AI as the model gateway](#vertex-ai-as-the-model-gateway).

Credentials are never written in the configuration file: a profile names the environment variable
holding its key (`api_key_env`), and the Anthropic adapter also accepts the SDK's standard
credential chain (`ant auth login` or `ANTHROPIC_API_KEY`).

## Capabilities and fallbacks

Each profile declares what its model can do. `co-scientist models check` prints the resolved model
for every agent, the fallbacks it will use, and whether each endpoint answers. Before a run starts,
the same check runs and refuses (exit code 5) when an agent's model is missing something with no
fallback.

| Missing capability | Fallback |
|---|---|
| Native JSON schema output | The schema goes in the prompt; output is validated, with one repair attempt |
| Built-in web search | The configured `LiteratureSource` is offered as a client-side tool |
| Tool calling | Retrieve-then-generate: sources are fetched first and put in the prompt |
| 32k+ context (ranking) | Debate matches become single-turn comparisons, recorded as such |
| Embeddings | TF-IDF, unless `agents.similarity` asks for model-judged scoring |

## Similarity for the Proximity agent

The Proximity agent groups near-identical hypotheses so they do not crowd the tournament, and names
the directions in the research overview. How it measures closeness is `agents.similarity`:

| `agents.similarity` | What it does | Model calls |
|---|---|---|
| `auto` (default) | Embeddings when `agents.embedding` names an embedding profile, TF-IDF otherwise | Only with an embedding profile |
| `embeddings` | Cosine similarity over embeddings; refuses the configuration if no embedding profile is set | One embedding call per clustering |
| `model_judged` | The Proximity agent's own model scores every pair in one structured call | One call per clustering |
| `tf_idf` | Lexical overlap, computed locally | None |

```toml
[agents]
default = "opus"
similarity = "model_judged"       # judged by the model assigned to proximity

[agents.proximity]
model = "local-llama"             # ... which can be a local one
```

`model_judged` is the option for a deployment with no embedding endpoint where lexical overlap is
too blunt: two hypotheses can describe one mechanism in different vocabularies, which TF-IDF scores
as unrelated. It costs one extra call per clustering, judged by whichever model `agents.proximity`
assigns, so it works on-premises like every other agent. The model only scores the pairs; the
grouping itself is computed from those scores, so a bad answer cannot invent a grouping the
thresholds would not produce. Above 16 hypotheses in one clustering, or on any model failure or
partial answer, it falls back to TF-IDF and says so in the run's notes.

`auto` never starts spending model calls on similarity by itself: a run gets model-judged scoring
only when it is asked for by name.

Adapter defaults are deliberately conservative for `openai_compatible`: tool calling and JSON mode
only. If your server supports guided decoding, say so in the profile's `capabilities` to get strict
schema output.

## Vertex AI as the model gateway

A team on Google Cloud can reach every model through Vertex AI in one GCP project, with the
project's service identity and no API keys (specs/002). Claude goes through the `anthropic`
adapter; Gemini and the Model Garden's managed partner and open models go through
`openai_compatible`, which calls Vertex's OpenAI-compatible route. Install the `vertex` extra
(`uv sync --extra vertex`) and provide Google Application Default Credentials: the attached
service account on GCP, or `gcloud auth application-default login` on a workstation. The
identity needs `roles/aiplatform.user`, and each model must be enabled in the Model Garden.

```toml
[models.opus]
provider = "anthropic"
platform = "vertex"
project_id = "your-gcp-project"
region = "eu"                          # the EU multi-region
model = "claude-opus-5-5"
pricing = { input_per_mtok = 4.0, output_per_mtok = 20.0, endpoint_premium = 0.10 }

[models.gemini-flash]
provider = "openai_compatible"
platform = "vertex"
project_id = "your-gcp-project"
region = "global"                      # Gemini 3 previews: global endpoint only
model = "google/gemini-3-flash-preview" # Vertex model IDs carry their publisher
```

- A Vertex profile needs `project_id` and `region` (a Vertex location: `global`, `eu`, `us` or a
  region such as `europe-west4`) and takes no `api_key_env`. The host follows from `region`.
- Newer Claude models are served on `global` and the multi-regions (`eu`, `us`), not on single
  regions. Multi-region and regional Claude endpoints cost 10% more than global: set
  `pricing.endpoint_premium = 0.10` so recorded costs include it.
- Claude on Vertex has built-in web search but no built-in web fetch; the adapter leaves web fetch
  out and the call log lists it under dropped settings.
- A new project starts with no Claude quota on Vertex: calls fail with HTTP 429 "Quota exceeded"
  until a quota increase for the model and location is granted (Vertex AI quotas page in the
  console). Which models a location serves is listed in the Model Garden; a 404 "Publisher model
  ... was not found" means that location does not serve that model.
- Every call records its publisher, the model requested and served, and its location.
  [`examples/config/vertex-eu.toml`](../examples/config/vertex-eu.toml) is a ready-made file.

### Keeping calls in the EU (optional)

EU locations are the recommended default. To enforce them, add a `[region_policy]` table: every
route outside the EU (including `global` and `us`) is then refused by `models check` and
`run start` (exit code 5) unless an administrator allow-lists that model at that location.

```toml
[region_policy]
mode = "eu"
eu_hosts = []                          # hosts of non-Vertex profiles that process in the EU

[[region_policy.allow]]
model = "meta/llama-4-maverick-17b-128e-instruct-maas"
location = "us-east5"
reason = "Not served in the EU; approved for non-sensitive runs"
```

No command-line option or run setting relaxes the policy. A run that used an allow-listed non-EU
route says so in `status`, in its export and in the provenance of the hypotheses it produced. The
full rules are in [the gateway configuration contract](../specs/002-vertex-model-gateway/contracts/config.md).

### Vertex AI in a team deployment

In the [team deployment](../deploy/gcp/README.md), workers call Vertex AI as their own service
account (`co-scientist-worker`, with `roles/aiplatform.user`), so the configuration needs no
credentials at all. Pass the configuration file to `deploy.sh --config`; it is stored in the
deployment's bucket as `team/co-scientist.toml` and read by every worker, so `models check` and
the region policy apply to the deployment exactly as they do locally. Set each profile's
`project_id` to the deployment's project.

## Cost and budgets

Claude model prices are built in; any other model is "unknown price" unless the profile sets
`pricing`. Runs with unknown-price models still honour token, time and iteration budgets, and the
number of unpriced calls is reported. A call whose endpoint returns no token usage is charged a
conservative estimate, about one token per three characters of the prompt plus the call's full
`max_tokens` (or the model's output ceiling), so it still counts against token and cost budgets.
