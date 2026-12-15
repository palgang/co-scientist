from pathlib import Path

import pytest

from co_scientist.config import (
    ConfigError,
    apply_overrides,
    builtin_config,
    load_config,
    parse_config,
)
from co_scientist.models.base import AgentName
from co_scientist.models.model_config import ProviderName, StructuredOutputMode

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
