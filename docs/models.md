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
| Embeddings | Model-judged similarity, then TF-IDF |

Adapter defaults are deliberately conservative for `openai_compatible`: tool calling and JSON mode
only. If your server supports guided decoding, say so in the profile's `capabilities` to get strict
schema output.

## Cost and budgets

Claude model prices are built in; any other model is "unknown price" unless the profile sets
`pricing`. Runs with unknown-price models still honour token, time and iteration budgets, and the
number of unpriced calls is reported.
