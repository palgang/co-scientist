"""Releases: scripts/next_release.py, deploy/gcp/rollout.sh and the workflows that run them."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def next_release(bump: str, tags: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argv
        [sys.executable, str(ROOT / "scripts/next_release.py"), bump],
        input=tags,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("bump", "expected"), [("patch", "v0.9.3"), ("minor", "v0.10.0"), ("major", "v1.0.0")]
)
def test_the_next_release_follows_the_highest_version(bump: str, expected: str) -> None:
    result = next_release(bump, "v0.2.0\nv0.9.2\nv0.10.0-rc1\nnightly\nv0.9.1\n")
    assert result.stdout.split() == [expected, "v0.9.2"]


def test_versions_are_compared_as_numbers() -> None:
    assert next_release("patch", "v0.9.0\nv0.10.0\n").stdout.split() == ["v0.10.1", "v0.10.0"]


@pytest.mark.parametrize("bump", ["patch", "minor", "major"])
def test_the_first_release_is_v0_1_0(bump: str) -> None:
    assert next_release(bump, "").stdout.split() == ["v0.1.0"]


def test_an_unknown_bump_is_refused() -> None:
    result = next_release("huge", "v0.1.0\n")
    assert result.returncode != 0 and result.stdout == ""


# --- rollout.sh, with fake gcloud and docker commands that log their calls --------------------

FAKE = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >> "$CALLS"
case "$*" in
  "manifest inspect"*) exit "${IMAGE_MISSING:-0}" ;;
  *"run jobs describe"*) echo "${LIVE_JOB_IMAGE:-$WANT}" ;;
  *"run services describe"*) echo "$WANT" ;;
  *"run services update"*) exit "${SERVICE_FAILS:-0}" ;;
esac
"""
IMAGE = "europe-west4-docker.pkg.dev/my-project/co-scientist/app"


def rollout(tmp_path: Path, *args: str, **env: str) -> tuple[int, list[str]]:
    bash = shutil.which("bash")
    assert bash
    for name in ("gcloud", "docker"):
        fake = tmp_path / name
        fake.write_text(FAKE)
        fake.chmod(0o755)
    calls = tmp_path / "calls"
    calls.touch()
    result = subprocess.run(  # noqa: S603 - fixed argv
        [bash, str(ROOT / "deploy/gcp/rollout.sh"), *args],
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "PROJECT": "my-project",
            "CALLS": str(calls),
            "WANT": f"{IMAGE}:v0.2.0",
            **env,
        },
        capture_output=True,
        text=True,
    )
    return result.returncode, calls.read_text().splitlines()


def test_rollout_builds_a_new_release_and_moves_both_parts_to_it(tmp_path: Path) -> None:
    code, calls = rollout(tmp_path, "v0.2.0", IMAGE_MISSING="1")
    assert code == 0
    steps = [
        next(i for i, call in enumerate(calls) if want in call)
        for want in ("docker build", "docker push", "run jobs update", "run services update")
    ]
    assert steps == sorted(steps)
    assert all(f"{IMAGE}:v0.2.0" in calls[i] for i in steps)


def test_rollout_reuses_the_image_of_an_earlier_release(tmp_path: Path) -> None:
    code, calls = rollout(tmp_path, "v0.2.0")
    assert code == 0
    assert not any("docker build" in call or "docker push" in call for call in calls)


def test_rollout_changes_only_the_image(tmp_path: Path) -> None:
    _, calls = rollout(tmp_path, "v0.2.0")
    updates = [call for call in calls if " update " in call]
    assert len(updates) == 2
    for call in updates:
        flags = {word for word in call.split() if word.startswith("--")}
        assert flags == {"--project", "--quiet", "--region", "--image"}
    assert not any("iam" in call for call in calls)


def test_rollout_fails_when_a_part_does_not_run_the_release(tmp_path: Path) -> None:
    assert rollout(tmp_path, "v0.2.0", SERVICE_FAILS="1")[0] != 0
    assert rollout(tmp_path, "v0.2.0", LIVE_JOB_IMAGE=f"{IMAGE}:v0.1.0")[0] != 0


@pytest.mark.parametrize("args", [(), ("main",), ("v1.2",), ("v1.2.3-rc1",), ("v1.2.3;id",)])
def test_rollout_takes_only_a_release_version(tmp_path: Path, args: tuple[str, ...]) -> None:
    code, calls = rollout(tmp_path, *args)
    assert code != 0 and calls == []


# --- The workflows ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["release.yml", "deploy.yml"])
def test_inputs_reach_scripts_only_through_the_environment(name: str) -> None:
    for line in (WORKFLOWS / name).read_text().splitlines():
        if "${{" in line and "inputs." in line:
            key = line.split(":")[0].strip()
            assert key in {"BUMP", "TAG", "ref"}, line


def test_the_trust_covers_the_environment_and_branch_the_deploy_job_uses() -> None:
    setup = (ROOT / "deploy/gcp/github.sh").read_text()
    assert "environment: production" in (WORKFLOWS / "deploy.yml").read_text()
    for condition in (
        "assertion.repository_id == '$REPO_ID'",
        "assertion.environment == 'production'",
        "assertion.ref == 'refs/heads/main'",
    ):
        assert condition in setup
    assert "keys create" not in setup
