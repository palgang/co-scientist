"""Who is calling the API (specs/003 research R6, FR-B10, FR-B11).

In GCP, Identity-Aware Proxy admits only the team list and adds a signed JWT header to every
request it forwards. The API verifies that JWT itself, so a request that did not come through IAP
(a misconfigured ingress, a direct call) is refused. A development identity exists for running on
one machine, and only with a local store: it can never be used against Cloud Storage.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from co_scientist.hosted.access import Identity

IAP_HEADER = "x-goog-iap-jwt-assertion"
IAP_ISSUER = "https://cloud.google.com/iap"
IAP_CERTS_URL = "https://www.gstatic.com/iap/verify/public_key"


class Unauthenticated(Exception):
    """No verified identity (HTTP 401)."""


ClaimsVerifier = Callable[[str, str], Mapping[str, Any]]


def google_iap_verifier(token: str, audience: str) -> Mapping[str, Any]:
    import google.auth.transport.requests
    from google.oauth2 import id_token

    claims: Mapping[str, Any] = id_token.verify_token(
        token,
        google.auth.transport.requests.Request(),
        audience=audience,
        certs_url=IAP_CERTS_URL,
    )
    return claims


class IapIdentity:
    def __init__(self, audience: str, verifier: ClaimsVerifier = google_iap_verifier) -> None:
        if not audience:
            raise ValueError("IAP audience is required (CO_SCIENTIST_IAP_AUDIENCE)")
        self.audience = audience
        self._verify = verifier

    def __call__(self, headers: Mapping[str, str]) -> Identity:
        token = headers.get(IAP_HEADER)
        if not token:
            raise Unauthenticated("missing IAP identity")
        try:
            claims = self._verify(token, self.audience)
        except Exception as exc:
            raise Unauthenticated(f"invalid IAP identity: {type(exc).__name__}") from exc
        if claims.get("iss") != IAP_ISSUER:
            raise Unauthenticated("invalid IAP identity: wrong issuer")
        email = str(claims.get("email") or "").lower()
        if not email:
            raise Unauthenticated("invalid IAP identity: no email")
        return Identity(email=email)


class DevIdentity:
    """A fixed user, for a single machine. Refused unless the store is local."""

    def __init__(self, email: str, store_is_local: bool) -> None:
        if not store_is_local:
            raise ValueError("a development identity is only allowed with a file:// store")
        self.email = email.lower()

    def __call__(self, headers: Mapping[str, str]) -> Identity:
        return Identity(email=headers.get("x-dev-user", self.email).lower())


IdentityResolver = Callable[[Mapping[str, str]], Identity]
