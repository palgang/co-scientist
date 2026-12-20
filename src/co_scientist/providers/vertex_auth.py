"""Reaching the Vertex AI gateway: hosts from the location, and short-lived access tokens from
Google Application Default Credentials (specs/002 research R3, R4).

No key is ever configured or stored: the token is fetched from the environment's credential
chain (the attached service account on GCP, `gcloud auth application-default login` on a
workstation), refreshed when it expires, and only ever placed in a request header.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Protocol

from co_scientist.models.model_config import ModelProfile
from co_scientist.providers.base import ProviderError

CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
_MULTI_REGIONS = {"eu", "us"}


def vertex_host(location: str) -> str:
    """The same mapping the Anthropic SDK's Vertex client uses."""
    if location == "global":
        return "aiplatform.googleapis.com"
    if location in _MULTI_REGIONS:
        return f"aiplatform.{location}.rep.googleapis.com"
    return f"{location}-aiplatform.googleapis.com"


def vertex_api_root(location: str) -> str:
    return f"https://{vertex_host(location)}/v1"


def openai_base_url(profile: ModelProfile) -> str:
    """Vertex's OpenAI-compatible Chat Completions root for a gateway profile.

    `base_url`, when set (tests, or a deployment without a region policy), replaces only the
    API root; the project and location path always follow the profile.
    """
    root = (profile.base_url or vertex_api_root(profile.region or "")).rstrip("/")
    return f"{root}/projects/{profile.project_id}/locations/{profile.region}/endpoints/openapi"


class TokenSource(Protocol):
    async def token(self) -> str: ...


class GoogleTokenSource:
    """Access tokens from Application Default Credentials, refreshed when no longer valid."""

    def __init__(self, credentials: Any | None = None) -> None:
        self._credentials = credentials
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return "GoogleTokenSource(<application default credentials>)"

    __str__ = __repr__

    def _load(self) -> Any:
        try:
            import google.auth
            import google.auth.exceptions
        except ImportError as exc:  # pragma: no cover - depends on the installed extras
            raise ProviderError(
                "Vertex AI profiles need the 'vertex' extra: uv sync --extra vertex "
                '(or pip install "co-scientist[vertex]")',
                retryable=False,
            ) from exc
        try:
            credentials, _project = google.auth.default(scopes=[CLOUD_PLATFORM_SCOPE])
        except google.auth.exceptions.DefaultCredentialsError as exc:
            raise ProviderError(
                "no Google Application Default Credentials: attach a service account, or run "
                "`gcloud auth application-default login`",
                retryable=False,
            ) from exc
        return credentials

    def _refresh(self, credentials: Any) -> None:
        import google.auth.transport.requests

        credentials.refresh(google.auth.transport.requests.Request())

    async def token(self) -> str:
        return await asyncio.to_thread(self.token_sync)

    def token_sync(self) -> str:
        """The same, for synchronous callers (the hosted deployment's cloud API clients)."""
        with self._lock:
            if self._credentials is None:
                self._credentials = self._load()
            if not getattr(self._credentials, "valid", False) or not self._credentials.token:
                try:
                    self._refresh(self._credentials)
                except ProviderError:
                    raise
                except Exception as exc:
                    # The message of a refresh failure names the problem, never the token.
                    raise ProviderError(
                        f"could not refresh Google credentials: {type(exc).__name__}",
                        retryable=True,
                    ) from exc
            return str(self._credentials.token)
