"""The web UI is served by the team API behind the same identity check (specs/004 T001)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.contract.test_hosted_api import Env

UI = Path(__file__).parents[2] / "src" / "co_scientist" / "hosted" / "ui"
FILES = ["app.js", "api.js", "render.js", "styles.css"]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def test_the_shell_and_assets_need_a_signed_in_member(env: Env) -> None:
    for path in ["/", *[f"/ui/{f}" for f in FILES]]:
        assert env.call("GET", path, user=None).status_code == 401, path
        response = env.call("GET", path)
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == "no-cache"


def test_assets_have_the_right_types_and_a_strict_policy(env: Env) -> None:
    shell = env.call("GET", "/")
    assert shell.headers["content-type"].startswith("text/html")
    assert "script-src 'self'" in shell.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in shell.headers["content-security-policy"]
    assert env.call("GET", "/ui/app.js").headers["content-type"].startswith("text/javascript")
    assert env.call("GET", "/ui/styles.css").headers["content-type"].startswith("text/css")


def test_only_the_ui_files_are_served(env: Env) -> None:
    for path in ["/ui/../api.py", "/ui/missing.js", "/ui/%2e%2e/api.py", "/ui/index.html.bak"]:
        assert env.call("GET", path).status_code == 404, path


def test_the_api_is_unaffected(env: Env) -> None:
    assert env.call("GET", "/api/me").json()["email"] == "ann@lab.eu"


def test_the_ui_ships_in_the_package() -> None:
    for name in ["index.html", *FILES]:
        assert (UI / name).is_file(), name
