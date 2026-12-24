import pytest

from co_scientist.config import ConfigError, parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.model_config import SimilarityMethod
from co_scientist.models.run import Budget, LiteratureSourceKind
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
    plans = check_capabilities(config_for({"c": CLAUDE}, {"default": "c"}, {"source": "builtin"}))
    gen = plans[AgentName.GENERATION]
    assert gen.structured == StructuredMode.NATIVE
    assert gen.literature == LiteratureMode.BUILTIN
    assert not gen.web_fallback
    assert plans[AgentName.RANKING].literature == LiteratureMode.NONE
    assert plans[AgentName.RANKING].debate


def test_local_model_falls_back_to_client_tools() -> None:
    plans = check_capabilities(
        config_for({"l": LOCAL_TOOLS}, {"default": "l"}, {"source": "builtin"})
    )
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


EMBEDDER = {
    "provider": "openai_compatible",
    "model": "nomic-embed-text",
    "kind": "embedding",
    "base_url": "http://h/v1",
}


def test_auto_prefers_embeddings_when_one_is_configured() -> None:
    plans = check_capabilities(
        config_for({"c": CLAUDE, "e": EMBEDDER}, {"default": "c", "embedding": "e"})
    )
    proximity = plans[AgentName.PROXIMITY]
    assert proximity.similarity == SimilarityMethod.EMBEDDINGS
    assert "embeddings from 'e'" in "; ".join(proximity.notes)


def test_auto_without_an_embedding_profile_costs_no_model_calls() -> None:
    """`auto` must never start spending model calls on similarity by itself."""
    plans = check_capabilities(config_for({"c": CLAUDE}, {"default": "c"}))
    assert plans[AgentName.PROXIMITY].similarity == SimilarityMethod.TF_IDF


def test_model_judged_is_chosen_by_name_and_says_what_it_costs() -> None:
    plans = check_capabilities(
        config_for({"c": CLAUDE}, {"default": "c", "similarity": "model_judged"})
    )
    proximity = plans[AgentName.PROXIMITY]
    assert proximity.similarity == SimilarityMethod.MODEL_JUDGED
    assert "one extra model call per clustering" in "; ".join(proximity.notes)


def test_model_judged_beats_a_configured_embedding_profile() -> None:
    """An explicit choice is not overridden by the presence of an embedding profile."""
    plans = check_capabilities(
        config_for(
            {"c": CLAUDE, "e": EMBEDDER},
            {"default": "c", "embedding": "e", "similarity": "model_judged"},
        )
    )
    assert plans[AgentName.PROXIMITY].similarity == SimilarityMethod.MODEL_JUDGED


def test_embeddings_by_name_without_a_profile_is_refused() -> None:
    with pytest.raises(ConfigError, match="agents.embedding"):
        config_for({"c": CLAUDE}, {"default": "c", "similarity": "embeddings"})


def test_an_unknown_similarity_method_is_refused() -> None:
    with pytest.raises(ConfigError, match="is not a method"):
        config_for({"c": CLAUDE}, {"default": "c", "similarity": "vibes"})


LITERATURE_AGENTS = (AgentName.GENERATION, AgentName.REFLECTION, AgentName.EVOLUTION)


def test_default_is_scholarly_with_web_fallback_for_models_with_search() -> None:
    """specs/007 FR-001, FR-002, FR-018."""
    plans = check_capabilities(config_for({"c": CLAUDE}, {"default": "c"}))
    for agent in LITERATURE_AGENTS:
        plan = plans[agent]
        assert plan.literature_source == LiteratureSourceKind.SCHOLARLY_API
        assert plan.literature == LiteratureMode.CLIENT_TOOLS
        assert plan.web_fallback
        assert "web search fallback when scholarly search finds nothing" in plan.notes
    assert not plans[AgentName.RANKING].web_fallback


def test_web_fallback_unavailable_is_a_note_not_a_problem() -> None:
    """specs/007 FR-003."""
    plans = check_capabilities(config_for({"l": LOCAL_TOOLS}, {"default": "l"}))
    gen = plans[AgentName.GENERATION]
    assert gen.literature_source == LiteratureSourceKind.SCHOLARLY_API
    assert not gen.web_fallback
    assert not gen.problems
    assert "web search fallback unavailable: model has no built-in web search" in gen.notes


def test_local_corpus_gets_no_web_fallback_unless_configured(tmp_path) -> None:  # type: ignore[no-untyped-def]
    corpus = {"source": "local_corpus", "corpus_dir": str(tmp_path)}
    plans = check_capabilities(config_for({"c": CLAUDE}, {"default": "c"}, corpus))
    assert not plans[AgentName.GENERATION].web_fallback
    plans = check_capabilities(
        config_for({"c": CLAUDE}, {"default": "c"}, {**corpus, "fallback": "builtin"})
    )
    assert plans[AgentName.GENERATION].web_fallback
