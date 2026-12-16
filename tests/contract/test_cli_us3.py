"""CLI contracts for scientist steering (contracts/cli.md, User Story 3)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from co_scientist import cli
from co_scientist.models.model_config import ModelProfile
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import ProviderRegistry
from tests.conftest import FIXTURES

RECORDINGS = FIXTURES / "recordings" / "us1" / "recordings.json"
runner = CliRunner()


@pytest.fixture
def fake_providers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    original = ProviderRegistry.__init__

    def patched(
        self: ProviderRegistry, profiles: dict[str, ModelProfile], factory: Any = None
    ) -> None:
        original(
            self, profiles, factory=lambda profile: FakeModelProvider.from_file(profile, RECORDINGS)
        )

    monkeypatch.setattr(ProviderRegistry, "__init__", patched)
    yield


def invoke(tmp_path: Path, *args: str, json_output: bool = True) -> Any:
    base = ["--workspace", str(tmp_path / "ws")]
    if json_output:
        base.append("--json")
    return runner.invoke(cli.app, [*base, *args])


def parse(result: Any) -> Any:
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def planned_run(tmp_path: Path) -> str:
    goal = parse(invoke(tmp_path, "goal", "new", "Explain stress-induced nutrient uptake"))
    run = parse(
        invoke(
            tmp_path, "run", "plan", goal["goal_id"], "--max-iterations", "1", "--hypotheses", "4"
        )
    )
    return str(run["id"])


def test_hypotheses_add_from_options(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    added = parse(
        invoke(
            tmp_path,
            "hypotheses",
            "add",
            run_id,
            "--summary",
            "Transporter phosphorylation gates uptake.",
            "--rationale",
            "Kinase activity rises under stress.",
            "--experiment",
            "Phospho-mutant rescue.",
            "--title",
            "Phospho-gating",
        )
    )
    assert added["author"] == "scientist"
    assert added["status"] == "new"
    assert added["provenance"]["method"] == "scientist"
    assert added["provenance"]["agent"] is None
    assert added["title"] == "Phospho-gating"

    shown = parse(invoke(tmp_path, "hypotheses", "show", added["id"]))
    assert shown["hypothesis"]["summary"].startswith("Transporter phosphorylation")


def test_hypotheses_add_from_file(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    source = tmp_path / "idea.md"
    source.write_text("# Uptake by stress kinases\nA kinase cascade opens the transporter.\n")
    added = parse(invoke(tmp_path, "hypotheses", "add", run_id, "--file", str(source)))
    assert added["title"] == "Uptake by stress kinases"
    assert added["summary"] == "A kinase cascade opens the transporter."


def test_hypotheses_add_requires_one_source(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    result = invoke(tmp_path, "hypotheses", "add", run_id)
    assert result.exit_code == 1
    assert "exactly one of --summary or --file" in result.output

    both = invoke(
        tmp_path, "hypotheses", "add", run_id, "--summary", "x", "--file", str(tmp_path / "f.md")
    )
    assert both.exit_code == 1


def test_review_add_records_scores_and_verdict(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    added = parse(invoke(tmp_path, "hypotheses", "add", run_id, "--summary", "An idea."))
    review = parse(
        invoke(
            tmp_path,
            "review",
            "add",
            added["id"],
            "--verdict",
            "pass",
            "--critique",
            "Plausible and testable.",
            "--score",
            "novelty=5",
            "--score",
            "testability=4",
        )
    )
    assert review["reviewer"] == "scientist"
    assert review["kind"] == "scientist"
    assert review["verdict"] == "pass"
    assert review["scores"] == {"novelty": 5, "testability": 4}

    shown = parse(invoke(tmp_path, "hypotheses", "show", added["id"]))
    assert [r["reviewer"] for r in shown["reviews"]] == ["scientist"]


def test_review_add_rejects_a_bad_score(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    added = parse(invoke(tmp_path, "hypotheses", "add", run_id, "--summary", "An idea."))
    result = invoke(
        tmp_path, "review", "add", added["id"], "--verdict", "pass", "--score", "novelty=high"
    )
    assert result.exit_code == 1
    assert "criterion=N" in result.output

    out_of_range = invoke(
        tmp_path, "review", "add", added["id"], "--verdict", "pass", "--score", "novelty=9"
    )
    assert out_of_range.exit_code == 1


def test_unsafe_review_withholds_the_hypothesis(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    added = parse(invoke(tmp_path, "hypotheses", "add", run_id, "--summary", "An idea."))
    outcome = parse(
        invoke(tmp_path, "review", "add", added["id"], "--verdict", "unsafe", "--critique", "No.")
    )
    assert outcome["pending"] is False
    assert "withheld" in outcome["outcome"]

    shown = parse(invoke(tmp_path, "hypotheses", "show", added["id"]))
    assert shown["hypothesis"]["status"] == "withheld"


def test_hypotheses_mark(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    added = parse(invoke(tmp_path, "hypotheses", "add", run_id, "--summary", "An idea."))
    preferred = parse(invoke(tmp_path, "hypotheses", "mark", added["id"], "--preferred"))
    assert preferred["outcome"] == "marked preferred"

    rejected = parse(invoke(tmp_path, "hypotheses", "mark", added["id"], "--rejected"))
    assert "removed from the tournament" in rejected["outcome"]
    shown = parse(invoke(tmp_path, "hypotheses", "show", added["id"]))
    assert shown["hypothesis"]["status"] == "rejected"
    assert shown["hypothesis"]["scientist_mark"] == "rejected"

    both = invoke(tmp_path, "hypotheses", "mark", added["id"], "--preferred", "--rejected")
    assert both.exit_code == 1
    assert "exactly one of --preferred or --rejected" in both.output


def test_pause_requires_a_running_run(tmp_path: Path, fake_providers: None) -> None:
    run_id = planned_run(tmp_path)
    result = invoke(tmp_path, "run", "pause", run_id)
    assert result.exit_code == 1
    assert "only a running run can pause" in result.output


def test_steering_rejects_an_unknown_id(tmp_path: Path, fake_providers: None) -> None:
    planned_run(tmp_path)
    missing = invoke(tmp_path, "hypotheses", "mark", "hyp_NOPE", "--preferred")
    assert missing.exit_code == 1
    assert "not found" in missing.output
