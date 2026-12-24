"""Static checks of the GCP deployment scripts (specs/003 T019)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

GCP = Path(__file__).parents[2] / "deploy" / "gcp"
SCRIPTS = ["env.sh", "deploy.sh", "team.sh", "teardown.sh", "rollout.sh", "github.sh"]

# What deploy.sh creates, the command that creates it, and the command that removes it.
RESOURCES = {
    "REPO": ("artifacts repositories create", "artifacts repositories delete"),
    "BUCKET": ("storage buckets create", "storage rm --recursive"),
    "JOB": ("run jobs create", "run jobs delete"),
    "SERVICE": ("run deploy", "run services delete"),
    "sa": ("iam service-accounts create", "iam service-accounts delete"),
    "WORKER_SA": ("projects add-iam-policy-binding", "projects remove-iam-policy-binding"),
}


def text(name: str) -> str:
    return " ".join((GCP / name).read_text().replace("\\\n", " ").split())


@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_parse(name: str) -> None:
    bash = shutil.which("bash")
    assert bash
    subprocess.run([bash, "-n", str(GCP / name)], check=True)  # noqa: S603 - fixed argv


@pytest.mark.parametrize("name", [name for name in SCRIPTS if name != "env.sh"])
def test_scripts_are_strict_and_share_the_names(name: str) -> None:
    body = (GCP / name).read_text()
    assert "set -euo pipefail" in body
    assert 'source "$HERE/env.sh"' in body
    assert (GCP / name).stat().st_mode & 0o111, "executable"


@pytest.mark.parametrize(("variable", "commands"), RESOURCES.items())
def test_teardown_removes_what_deploy_creates(variable: str, commands: tuple[str, str]) -> None:
    create, delete = commands
    deploy, teardown = text("deploy.sh"), text("teardown.sh")
    assert re.search(re.escape(create) + r"[^;|&]*\$\{?" + variable, deploy) or (
        create in deploy and f'"${variable}"' in deploy
    ), f"deploy.sh creates {variable} with {create}"
    assert delete in teardown and f"${variable}" in teardown, f"teardown.sh removes {variable}"


def test_the_service_is_private_and_scales_to_zero() -> None:
    deploy = text("deploy.sh")
    for flag in ("--min-instances 0", "--no-allow-unauthenticated", "--iap"):
        assert flag in deploy
    assert "allUsers" not in deploy and "allAuthenticatedUsers" not in deploy


def test_no_keys_or_secrets_are_created() -> None:
    every = " ".join(text(name) for name in SCRIPTS)
    assert "keys create" not in every
    assert "secrets create" not in every


def test_teardown_keeps_data_unless_asked() -> None:
    teardown = (GCP / "teardown.sh").read_text()
    assert re.search(r"if \$DELETE_DATA; then\s+[^\n]*\n\s+quietly gc storage rm", teardown)


def test_teardown_removes_the_github_access() -> None:
    setup, teardown = text("github.sh"), text("teardown.sh")
    assert "workload-identity-pools create" in setup
    assert 'workload-identity-pools delete "$POOL"' in teardown
    assert "$DEPLOYER_SA" in setup and "$DEPLOYER_SA" in teardown
