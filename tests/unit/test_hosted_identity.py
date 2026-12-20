"""IAP identity and the development identity (specs/003 T008)."""

from typing import Any

import pytest

from co_scientist.hosted.identity import IAP_HEADER, DevIdentity, IapIdentity, Unauthenticated


def verifier(claims: dict[str, Any]):  # type: ignore[no-untyped-def]
    def verify(token: str, audience: str) -> dict[str, Any]:
        if token != "good" or audience != "/projects/1/locations/eu/services/api":
            raise ValueError("bad token")
        return claims

    return verify


AUD = "/projects/1/locations/eu/services/api"
GOOD = {"iss": "https://cloud.google.com/iap", "email": "Ann@Lab.eu"}


def test_valid_iap_jwt_gives_identity() -> None:
    who = IapIdentity(AUD, verifier(GOOD))({IAP_HEADER: "good"})
    assert who.email == "ann@lab.eu"


@pytest.mark.parametrize(
    ("headers", "claims"),
    [
        ({}, GOOD),
        ({IAP_HEADER: "forged"}, GOOD),
        ({IAP_HEADER: "good"}, {**GOOD, "iss": "https://evil.example"}),
        ({IAP_HEADER: "good"}, {"iss": "https://cloud.google.com/iap"}),
    ],
)
def test_invalid_identity_refused(headers: dict[str, str], claims: dict[str, Any]) -> None:
    with pytest.raises(Unauthenticated):
        IapIdentity(AUD, verifier(claims))(headers)


def test_wrong_audience_refused() -> None:
    with pytest.raises(Unauthenticated):
        IapIdentity("/projects/2/other", verifier(GOOD))({IAP_HEADER: "good"})


def test_audience_required() -> None:
    with pytest.raises(ValueError):
        IapIdentity("")


def test_dev_identity_only_with_local_store() -> None:
    with pytest.raises(ValueError, match="file://"):
        DevIdentity("me@x.eu", store_is_local=False)
    who = DevIdentity("Me@x.eu", store_is_local=True)
    assert who({}).email == "me@x.eu"
    assert who({"x-dev-user": "other@x.eu"}).email == "other@x.eu"
