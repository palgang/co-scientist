"""Source types, retractions, DOI checks and evidence strength where people read them (specs/007
FR-016, contracts/display.md)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from co_scientist import cli, export
from co_scientist.literature.credibility import source_facts
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.review import (
    EvidenceStrength,
    Review,
    Reviewer,
    ReviewKind,
    ReviewVerdict,
)
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.telemetry import DoiCheck, SourceKind, SourceRecord
from co_scientist.workspace import Workspace

SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


def test_source_facts() -> None:
    def record(**fields: object) -> SourceRecord:
        return SourceRecord(run_id="r", url="https://x.org", **fields)  # type: ignore[arg-type]

    assert source_facts(record()) == "type unknown"
    assert (
        source_facts(record(kind=SourceKind.PEER_REVIEWED, doi_check=DoiCheck.VERIFIED))
        == "peer-reviewed; DOI verified"
    )
    assert source_facts(record(kind=SourceKind.PREPRINT, retracted=True)) == "preprint; RETRACTED"
    assert source_facts(record(kind=SourceKind.WEB, doi_check=DoiCheck.MISMATCH)) == (
        "web page; DOI title mismatch"
    )
    assert source_facts(record(kind=SourceKind.LOCAL, doi_check=DoiCheck.NOT_FOUND)) == (
        "local document; DOI not found"
    )


def _run(memory: SQLiteMemory) -> tuple[Run, Hypothesis]:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=RunStatus.COMPLETED,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="o"
        ),
    )
    memory.put(run)
    sources = [
        SourceRecord(
            run_id=run.id,
            url="https://doi.org/10.1234/a",
            title="Checked paper",
            kind=SourceKind.PEER_REVIEWED,
            doi="10.1234/a",
            doi_check=DoiCheck.VERIFIED,
        ),
        SourceRecord(
            run_id=run.id,
            url="https://arxiv.org/abs/1",
            title="Withdrawn preprint",
            kind=SourceKind.PREPRINT,
            retracted=True,
        ),
        SourceRecord(run_id=run.id, url="https://old.example.org", title="Old record"),
    ]
    for s in sources:
        memory.put(s)
    h = Hypothesis(
        run_id=run.id,
        title="H",
        summary="S",
        citations=[s.id for s in sources],
        status=HypothesisStatus.RANKED,
        elo=1300.0,
        provenance=Provenance(agent=AgentName.GENERATION, method="literature"),
    )
    memory.put(h)
    for kind, strength in (
        (ReviewKind.INITIAL, None),
        (ReviewKind.FULL, EvidenceStrength.MODERATE),
    ):
        memory.put(
            Review(
                run_id=run.id,
                hypothesis_id=h.id,
                reviewer=Reviewer.REFLECTION,
                kind=kind,
                verdict=ReviewVerdict.PASS,
                scores=SCORES,
                critique=f"{kind.value} critique",
                evidence_strength=strength,
            )
        )
    return run, h


def test_markdown_export_shows_source_facts_and_evidence(memory: SQLiteMemory) -> None:
    run, _ = _run(memory)
    markdown = export.to_markdown(export.collect(memory, run.id))
    assert "- [Checked paper](https://doi.org/10.1234/a) (peer-reviewed; DOI verified)" in markdown
    assert "- [Withdrawn preprint](https://arxiv.org/abs/1) (preprint; RETRACTED)" in markdown
    assert "- [Old record](https://old.example.org) (type unknown)" in markdown
    assert "- full (pass, evidence: moderate): full critique" in markdown
    assert "- initial (pass): initial critique" in markdown


def test_json_export_carries_the_fields(memory: SQLiteMemory) -> None:
    run, _ = _run(memory)
    payload = json.loads(export.to_json(export.collect(memory, run.id)))
    kinds = {s["title"]: (s["kind"], s["retracted"], s["doi_check"]) for s in payload["sources"]}
    assert kinds["Checked paper"] == ("peer_reviewed", False, "verified")
    assert kinds["Withdrawn preprint"] == ("preprint", True, "not_checked")


def test_hypotheses_show_prints_source_facts_and_evidence(tmp_path: Path) -> None:
    path = tmp_path / "ws"
    path.mkdir()
    ws = Workspace.open(path)
    try:
        _, h = _run(ws.memory)
    finally:
        ws.close()
    result = CliRunner().invoke(
        cli.app, ["--workspace", str(path), "hypotheses", "show", h.id], env={"COLUMNS": "300"}
    )
    assert result.exit_code == 0, result.output
    assert "Checked paper https://doi.org/10.1234/a (peer-reviewed; DOI verified)" in result.output
    assert "Withdrawn preprint https://arxiv.org/abs/1 (preprint; RETRACTED)" in result.output
    assert "Old record https://old.example.org (type unknown)" in result.output
    assert "evidence: moderate" in result.output
    assert result.output.count("evidence:") == 1
