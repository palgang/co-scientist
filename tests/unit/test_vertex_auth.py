"""Vertex hosts and the access-token helper (specs/002 T015, T016)."""

from __future__ import annotations

from typing import Any

import pytest

from co_scientist.models.model_config import ModelProfile
from co_scientist.providers.base import ProviderError
from co_scientist.providers.vertex_auth import (
    GoogleTokenSource,
    openai_base_url,
    vertex_api_root,
)


@pytest.mark.parametrize(
    ("location", "root"),
    [
        ("global", "https://aiplatform.googleapis.com/v1"),
        ("eu", "https://aiplatform.eu.rep.googleapis.com/v1"),
        ("us", "https://aiplatform.us.rep.googleapis.com/v1"),
        ("europe-west4", "https://europe-west4-aiplatform.googleapis.com/v1"),
    ],
)
def test_api_root_follows_location(location: str, root: str) -> None:
    assert vertex_api_root(location) == root


def test_openai_base_url_for_gateway_profile() -> None:
    profile = ModelProfile(
        name="g",
        provider="openai_compatible",  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region="europe-west4",
        model="google/gemini-2.5-flash",
    )
    assert openai_base_url(profile) == (
        "https://europe-west4-aiplatform.googleapis.com/v1/projects/proj/locations/"
        "europe-west4/endpoints/openapi"
    )


def test_openai_base_url_keeps_path_under_a_test_root() -> None:
    profile = ModelProfile(
        name="g",
        provider="openai_compatible",  # type: ignore[arg-type]
        platform="vertex",
        project_id="proj",
        region="eu",
        model="google/x",
        base_url="http://127.0.0.1:9/v1",
    )
    assert openai_base_url(profile) == (
        "http://127.0.0.1:9/v1/projects/proj/locations/eu/endpoints/openapi"
    )


class FakeCredentials:
    def __init__(self) -> None:
        self.token: str | None = None
        self.valid = False
        self.refreshes = 0

    def refresh(self, request: Any) -> None:
        self.refreshes += 1
        self.token = f"secret-token-{self.refreshes}"
        self.valid = True


async def test_token_refreshes_only_when_invalid() -> None:
    creds = FakeCredentials()
    source = GoogleTokenSource(credentials=creds)
    assert await source.token() == "secret-token-1"
    assert await source.token() == "secret-token-1"
    creds.valid = False  # expired
    assert await source.token() == "secret-token-2"
    assert creds.refreshes == 2


async def test_token_never_appears_in_repr() -> None:
    creds = FakeCredentials()
    source = GoogleTokenSource(credentials=creds)
    await source.token()
    assert "secret-token" not in repr(source)
    assert "secret-token" not in str(source)


async def test_missing_credentials_give_a_clear_non_retryable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import google.auth
    import google.auth.exceptions

    def no_credentials(**_: Any) -> Any:
        raise google.auth.exceptions.DefaultCredentialsError("no ADC found")

    monkeypatch.setattr(google.auth, "default", no_credentials)
    with pytest.raises(ProviderError, match="Application Default Credentials") as info:
        await GoogleTokenSource().token()
    assert info.value.retryable is False
