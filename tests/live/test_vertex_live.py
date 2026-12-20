"""Opt-in calls to a real Vertex AI project (specs/002 T030): `pytest --live`.

Spends model credit. Needs the `vertex` extra, Google Application Default Credentials and
CO_SCIENTIST_LIVE_VERTEX_PROJECT. CO_SCIENTIST_LIVE_VERTEX_MODEL and _MODEL_REGION override the
non-Claude model and its location (Gemini 3 previews are served on the global endpoint only), and
CO_SCIENTIST_LIVE_VERTEX_CLAUDE_REGION the Claude location. The project needs Claude quota.
"""

from __future__ import annotations

import os

import pytest

from co_scientist.config import parse_config
from co_scientist.models.model_config import ModelSettings
from co_scientist.providers.base import Message
from co_scientist.providers.registry import ProviderRegistry

pytestmark = pytest.mark.live


def vertex_config():  # type: ignore[no-untyped-def]
    project = os.environ.get("CO_SCIENTIST_LIVE_VERTEX_PROJECT")
    if not project:
        pytest.skip("set CO_SCIENTIST_LIVE_VERTEX_PROJECT to run the Vertex live test")
    model = os.environ.get("CO_SCIENTIST_LIVE_VERTEX_MODEL", "google/gemini-3-flash-preview")
    model_region = os.environ.get("CO_SCIENTIST_LIVE_VERTEX_MODEL_REGION", "global")
    claude_region = os.environ.get("CO_SCIENTIST_LIVE_VERTEX_CLAUDE_REGION", "eu")
    return parse_config(
        {
            "models": {
                "claude": {
                    "provider": "anthropic",
                    "platform": "vertex",
                    "project_id": project,
                    "region": claude_region,
                    "model": "claude-haiku-5-5",
                },
                "other": {
                    "provider": "openai_compatible",
                    "platform": "vertex",
                    "project_id": project,
                    "region": model_region,
                    "model": model,
                },
            },
            "agents": {"default": "claude"},
        },
        "live",
    )


@pytest.mark.parametrize("profile", ["claude", "other"])
async def test_each_route_answers_with_usage(profile: str) -> None:
    app = vertex_config()
    registry = ProviderRegistry(app.profiles)
    try:
        response = await registry.get(profile).complete(
            "Reply with the single word OK.",
            [Message(role="user", text="ping")],
            [],
            ModelSettings(max_tokens=64),
            None,
        )
    finally:
        await registry.aclose()
    assert response.text.strip()
    assert response.usage_reported and response.usage.input_tokens > 0
    assert response.model
