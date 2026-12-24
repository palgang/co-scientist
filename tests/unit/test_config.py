from pathlib import Path

import pytest

from co_scientist.config import (
    AppConfig,
    ConfigError,
    apply_overrides,
    builtin_config,
    load_config,
    parse_config,
)
from co_scientist.models.base import AgentName
from co_scientist.models.model_config import ProviderName, StructuredOutputMode
from co_scientist.models.run import LiteratureSettings, LiteratureSourceKind

MIXED = """
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"
defaults = { effort = "high" }

[models.local-llama]
provider = "openai_compatible"
base_url = "http://gpu-node-1.internal:8000/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
api_key_env = "VLLM_API_KEY"
capabilities = { structured_output = "native_json_schema", context_window = 131072 }

[models.local-embed]
provider = "openai_compatible"
kind = "embedding"
base_url = "http://gpu-node-1.internal:8001/v1"
model = "BAAI/bge-m3"

[agents]
default = "opus"
embedding = "local-embed"

[agents.ranking]
model = "local-llama"
effort = "low"

[literature]
source = "builtin"
"""


def test_parse_mixed_config(tmp_path: Path) -> None:
    path = tmp_path / "co-scientist.toml"
    path.write_text(MIXED)
    cfg = load_config(path)
    assert cfg.model_for(AgentName.GENERATION) == "opus"
    assert cfg.model_for(AgentName.RANKING) == "local-llama"
    llama = cfg.profiles["local-llama"]
    assert llama.provider == ProviderName.OPENAI_COMPATIBLE
    # override applied on top of adapter defaults
    assert llama.capabilities.structured_output == StructuredOutputMode.NATIVE_JSON_SCHEMA
    assert llama.capabilities.tool_calling is True
    assert llama.capabilities.context_window == 131072
    assert llama.pricing is None  # unknown price for local models
    assert cfg.profiles["opus"].pricing is not None
    assert cfg.settings_for(AgentName.GENERATION).effort == "high"
    assert cfg.settings_for(AgentName.RANKING).effort == "low"


def test_builtin_default_is_claude() -> None:
    cfg = builtin_config()
    assert {cfg.model_for(a) for a in AgentName} == {"opus"}
    assert cfg.profiles["opus"].model == "claude-opus-5-5"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"models": {}}, "at least one"),
        ({"models": {"m": {"provider": "nope", "model": "x"}}}, "provider must be one of"),
        (
            {"models": {"m": {"provider": "anthropic", "model": "x"}}, "agents": {"default": "zz"}},
            "unknown model",
        ),
        (
            {
                "models": {"m": {"provider": "anthropic", "model": "x"}},
                "agents": {"default": "m", "wizard": "m"},
            },
            "is not an agent",
        ),
        (
            {
                "models": {"m": {"provider": "anthropic", "model": "x"}},
                "agents": {"generation": "m"},
            },
            "no model and no default",
        ),
        (
            {
                "models": {
                    "m": {"provider": "anthropic", "model": "x"},
                    "e": {
                        "provider": "openai_compatible",
                        "model": "e",
                        "kind": "embedding",
                        "base_url": "http://h/v1",
                    },
                },
                "agents": {"default": "m", "ranking": "e"},
            },
            "embedding model",
        ),
        (
            {
                "models": {"m": {"provider": "anthropic", "model": "x"}},
                "agents": {"default": "m", "embedding": "m"},
            },
            'kind = "embedding"',
        ),
        (
            {
                "models": {
                    "m": {"provider": "openai_compatible", "model": "x", "base_url": "gpu:8000"}
                }
            },
            "base_url",
        ),
        (
            {"models": {"m": {"provider": "anthropic", "model": "x", "api_key": "sk-123"}}},
            "api_key",
        ),
        (
            {"models": {"m": {"provider": "anthropic", "model": "x"}}, "extra": 1},
            "unknown top-level",
        ),
        (
            {
                "models": {"m": {"provider": "anthropic", "model": "x"}},
                "agents": {"default": "m"},
                "literature": {"source": "local_corpus"},
            },
            "corpus_dir",
        ),
    ],
)
def test_config_errors(data: dict, message: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ConfigError, match=message):
        parse_config(data, "test.toml")


def test_cli_overrides() -> None:
    cfg = parse_config(
        {
            "models": {
                "opus": {"provider": "anthropic", "model": "claude-opus-5-5"},
                "local": {
                    "provider": "openai_compatible",
                    "model": "q",
                    "base_url": "http://localhost:11434/v1",
                },
            },
            "agents": {"default": "opus"},
        },
        "t",
    )
    updated = apply_overrides(cfg, ["evolution=local"], default_model="local")
    assert updated.model_for(AgentName.EVOLUTION) == "local"
    assert updated.model_for(AgentName.GENERATION) == "local"
    assert cfg.model_for(AgentName.GENERATION) == "opus"  # original untouched
    with pytest.raises(ConfigError):
        apply_overrides(cfg, ["evolution=missing"])
    with pytest.raises(ConfigError):
        apply_overrides(cfg, ["nonsense"])


def two_models(**agents: object) -> AppConfig:
    data = {
        "models": {
            "opus": {"provider": "anthropic", "model": "claude-opus-5-5"},
            "haiku": {"provider": "anthropic", "model": "claude-haiku-5-5"},
        },
        "agents": {"default": "opus", **agents},
    }
    return parse_config(data, "t")


def test_overrides_cannot_change_the_safety_model() -> None:
    """specs/009 FR-012."""
    with pytest.raises(ConfigError, match="safety"):
        apply_overrides(two_models(), ["safety=haiku"])
    updated = apply_overrides(two_models(), None, default_model="haiku")
    assert updated.model_for(AgentName.SAFETY) == "opus"
    assert updated.model_for(AgentName.GENERATION) == "haiku"
    configured = two_models(safety={"model": "opus", "max_tokens": 700})
    updated = apply_overrides(configured, None, default_model="haiku")
    assert updated.model_for(AgentName.SAFETY) == "opus"
    assert updated.settings_for(AgentName.SAFETY).max_tokens == 700


def test_no_secret_values_in_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VLLM_API_KEY", "super-secret")
    cfg = parse_config(
        {
            "models": {
                "m": {
                    "provider": "openai_compatible",
                    "model": "x",
                    "base_url": "http://h/v1",
                    "api_key_env": "VLLM_API_KEY",
                }
            },
            "agents": {"default": "m"},
        },
        "t",
    )
    assert "super-secret" not in cfg.model_dump_json()


LIT_MODELS = {"models": {"m": {"provider": "anthropic", "model": "x"}}, "agents": {"default": "m"}}


def _literature(**values: object) -> LiteratureSettings:
    return parse_config({**LIT_MODELS, "literature": values}, "t.toml").literature


def test_literature_defaults_to_scholarly_apis_with_web_fallback() -> None:
    """specs/007 FR-001, FR-012, FR-013."""
    lit = _literature()
    assert lit.source == LiteratureSourceKind.SCHOLARLY_API
    assert lit.effective_fallback == LiteratureSourceKind.BUILTIN
    assert lit.checks_dois
    assert lit.contact_email == ""
    assert lit.openalex_api_key_env == "OPENALEX_API_KEY"


@pytest.mark.parametrize(
    ("source", "fallback"),
    [
        ("builtin", LiteratureSourceKind.SCHOLARLY_API),
        ("scholarly_api", LiteratureSourceKind.BUILTIN),
        ("none", LiteratureSourceKind.NONE),
    ],
)
def test_unset_fallback_follows_the_source(source: str, fallback: LiteratureSourceKind) -> None:
    assert _literature(source=source).effective_fallback == fallback


def test_local_corpus_has_no_fallback_or_doi_checks_unless_asked(tmp_path: Path) -> None:
    lit = _literature(source="local_corpus", corpus_dir=str(tmp_path))
    assert lit.effective_fallback == LiteratureSourceKind.NONE
    assert not lit.checks_dois
    asked = _literature(source="local_corpus", corpus_dir=str(tmp_path), fallback="builtin")
    assert asked.effective_fallback == LiteratureSourceKind.BUILTIN
    assert asked.checks_dois
    assert _literature(source="none").checks_dois is False
    assert _literature(verify_dois=False).checks_dois is False


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"source": "builtin", "fallback": "builtin"}, "fallback cannot be 'builtin'"),
        ({"contact_email": "nobody"}, "contact_email"),
    ],
)
def test_literature_errors(values: dict, message: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ConfigError, match=message):
        parse_config({**LIT_MODELS, "literature": values}, "t.toml")
