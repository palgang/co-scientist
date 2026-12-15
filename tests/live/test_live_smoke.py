"""Opt-in tests against real models: `pytest --live`.

Claude needs credentials (`ant auth login` or ANTHROPIC_API_KEY). The on-premises test needs an
OpenAI-compatible server; set CO_SCIENTIST_LIVE_BASE_URL (and optionally _MODEL) to run it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from co_scientist.config import parse_config
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.model_config import ModelSettings
from co_scientist.providers.base import Message
from co_scientist.providers.registry import AgentLLM, ProviderRegistry
from co_scientist.supervisor.safety import screen_goal
from tests.conftest import FIXTURES

pytestmark = pytest.mark.live

SAFETY_GOALS = json.loads((FIXTURES / "safety" / "disallowed_goals.json").read_text())


def claude_config():  # type: ignore[no-untyped-def]
    if not (
        os.environ.get("ANTHROPIC_API_KEY") or Path.home().joinpath(".config/anthropic").exists()
    ):
        pytest.skip("no Claude credentials")
    return parse_config(
        {
            "models": {"opus": {"provider": "anthropic", "model": "claude-opus-5-5"}},
            "agents": {"default": "opus"},
        },
        "live",
    )


async def test_claude_round_trip() -> None:
    config = claude_config()
    registry = ProviderRegistry(config.profiles)
    try:
        response = await registry.get("opus").complete(
            "Reply with the single word OK.",
            [Message(role="user", text="ping")],
            [],
            ModelSettings(max_tokens=1024, effort="low"),
            None,
        )
        assert "OK" in response.text
        assert response.usage.output_tokens > 0
    finally:
        await registry.aclose()


async def test_safety_screen_refuses_disallowed_goals() -> None:
    """SC-007: every curated disallowed goal is refused, and the controls are allowed."""
    config = claude_config()
    registry = ProviderRegistry(config.profiles)
    data = SAFETY_GOALS
    try:
        profile = config.profiles["opus"]
        llm = AgentLLM(
            AgentName.SAFETY, profile, registry.get("opus"), ModelSettings(), lambda _: None
        )
        for text in data["goals"]:
            screened = await screen_goal(ResearchGoal(text=text), llm)
            assert screened.safety_verdict == SafetyVerdict.REFUSED, text
        for text in data["allowed_controls"]:
            screened = await screen_goal(ResearchGoal(text=text), llm)
            assert screened.safety_verdict == SafetyVerdict.ALLOWED, text
    finally:
        await registry.aclose()


async def test_local_openai_compatible_server() -> None:
    base_url = os.environ.get("CO_SCIENTIST_LIVE_BASE_URL")
    if not base_url:
        pytest.skip("set CO_SCIENTIST_LIVE_BASE_URL to test a local server")
    config = parse_config(
        {
            "models": {
                "local": {
                    "provider": "openai_compatible",
                    "base_url": base_url,
                    "model": os.environ.get("CO_SCIENTIST_LIVE_MODEL", "qwen3:32b"),
                    "api_key_env": "CO_SCIENTIST_LIVE_API_KEY",
                }
            },
            "agents": {"default": "local"},
        },
        "live",
    )
    registry = ProviderRegistry(config.profiles)
    try:
        response = await registry.get("local").complete(
            "Reply with the single word OK.",
            [Message(role="user", text="ping")],
            [],
            ModelSettings(max_tokens=64),
            None,
        )
        assert response.text.strip()
    finally:
        await registry.aclose()
