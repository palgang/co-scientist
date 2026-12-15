import pytest

from co_scientist.config import parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.run import Budget
from co_scientist.providers.registry import (
    CapabilityError,
    LiteratureMode,
    StructuredMode,
    check_capabilities,
    plan_agents,
)
from co_scientist.supervisor.supervisor import run_configuration


def config_for(models: dict, agents: dict, literature: dict | None = None):  # type: ignore[no-untyped-def, type-arg]
    app = parse_config({"models": models, "agents": agents, "literature": literature or {}}, "t")
    return run_configuration(ResearchGoal(text="g"), app, Budget(max_iterations=1))


CLAUDE = {"provider": "anthropic", "model": "claude-opus-5-5"}
LOCAL_TOOLS = {"provider": "openai_compatible", "model": "llama", "base_url": "http://h/v1"}
LOCAL_NO_TOOLS = {
    "provider": "openai_compatible",
    "model": "small",
    "base_url": "http://h/v1",
    "capabilities": {"tool_calling": False, "structured_output": "none", "context_window": 16000},
}


def test_claude_uses_native_output_and_builtin_search() -> None:
    plans = check_capabilities(config_for({"c": CLAUDE}, {"default": "c"}))
    gen = plans[AgentName.GENERATION]
    assert gen.structured == StructuredMode.NATIVE
    assert gen.literature == LiteratureMode.BUILTIN
    assert plans[AgentName.RANKING].literature == LiteratureMode.NONE
    assert plans[AgentName.RANKING].debate


def test_local_model_falls_back_to_client_tools() -> None:
    plans = check_capabilities(config_for({"l": LOCAL_TOOLS}, {"default": "l"}))
    gen = plans[AgentName.GENERATION]
    assert gen.structured == StructuredMode.JSON_MODE
    assert gen.literature == LiteratureMode.CLIENT_TOOLS
    assert any("scholarly_api" in n for n in gen.notes)


def test_model_without_tools_uses_retrieve_then_generate() -> None:
    plans = check_capabilities(config_for({"s": LOCAL_NO_TOOLS}, {"default": "s"}))
    gen = plans[AgentName.GENERATION]
    assert gen.structured == StructuredMode.PROMPTED
    assert gen.literature == LiteratureMode.RETRIEVE_THEN_GENERATE
    assert not plans[AgentName.RANKING].debate  # 16k context: single-turn only


def test_no_fallback_refuses() -> None:
    cfg = config_for(
        {"l": LOCAL_TOOLS}, {"default": "l"}, {"source": "builtin", "fallback": "none"}
    )
    with pytest.raises(CapabilityError, match="no built-in web search"):
        check_capabilities(cfg)


def test_tiny_context_refuses() -> None:
    tiny = {**LOCAL_TOOLS, "capabilities": {"context_window": 4096}}
    cfg = config_for({"t": tiny, "c": CLAUDE}, {"default": "c", "reflection": "t"})
    plans = plan_agents(cfg)
    assert plans[AgentName.REFLECTION].problems
    assert not plans[AgentName.GENERATION].problems
    with pytest.raises(CapabilityError, match="reflection"):
        check_capabilities(cfg)


def test_literature_none_is_allowed() -> None:
    plans = check_capabilities(config_for({"l": LOCAL_TOOLS}, {"default": "l"}, {"source": "none"}))
    assert plans[AgentName.GENERATION].literature == LiteratureMode.NONE
