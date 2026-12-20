"""Readable source references in text, export and CLI (specs/005, issue #40)."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from co_scientist import cli, export, references
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus
from co_scientist.models.telemetry import SourceRecord
from co_scientist.models.tournament import MetaReview, ResearchDirection
from co_scientist.workspace import Workspace

KNOWN = "src_01MAACCX7354QGMXHMMC71XKSV"
UNTITLED = "src_01MAACCZ4PKCQWA6ZPC96X4NHE"
NO_LINK = "src_01MAACFTBHA1HYXYX8Y167M9GX"
UNKNOWN = "src_01MAACFTBHPEKX7RMG8NGKVVRY"
SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


def _sources() -> dict[str, SourceRecord]:
    records = [
        SourceRecord(
            id=KNOWN, run_id="run_x", url="https://doi.org/10.1/a", title="Root [suberin] paper"
        ),
        SourceRecord(id=UNTITLED, run_id="run_x", url="https://example.org/b"),
        SourceRecord(id=NO_LINK, run_id="run_x", url="javascript:alert(1)", title="Odd source"),
    ]
    return {r.id: r for r in records}


# helper ------------------------------------------------------------------------------------


def test_only_well_formed_source_ids_are_found() -> None:
    text = f"see {KNOWN}, src_1, src_{'a' * 26}, x{UNKNOWN} and ({UNKNOWN})"
    assert references.source_ids_in(text) == [KNOWN, UNKNOWN]


def test_markdown_style_links_known_ids_and_marks_unknown_ones() -> None:
    text = f"Supported [{KNOWN}, {UNTITLED}] but not {UNKNOWN}."
    out = references.link_sources(text, _sources(), "markdown")
    assert out == (
        r"Supported [[Root \[suberin\] paper](https://doi.org/10.1/a), "
        "[https://example.org/b](https://example.org/b)] but not unavailable source."
    )


def test_a_source_without_an_http_url_is_shown_without_a_link() -> None:
    assert references.link_sources(NO_LINK, _sources(), "markdown") == "Odd source"
    assert references.link_sources(NO_LINK, _sources(), "plain") == "Odd source"


def test_markdown_links_survive_parentheses_and_spaces_in_urls() -> None:
    wiki = SourceRecord(
        id=KNOWN, run_id="run_x", url="https://en.wikipedia.org/wiki/Foo_(bar) x", title="Foo"
    )
    out = references.link_sources(f"see {KNOWN}.", {KNOWN: wiki}, "markdown")
    assert out == "see [Foo](https://en.wikipedia.org/wiki/Foo_%28bar%29%20x)."


def test_plain_style_shows_title_and_url() -> None:
    text = f"e.g., {KNOWN}, {UNKNOWN}"
    out = references.link_sources(text, _sources(), "plain")
    assert out == "e.g., Root [suberin] paper (https://doi.org/10.1/a), unavailable source"


def test_text_without_ids_is_unchanged() -> None:
    text = "No sources [here], src_1 stays."
    assert references.link_sources(text, _sources(), "markdown") == text


def test_truncation_never_splits_a_source_id() -> None:
    text = "abc " + KNOWN + " tail"
    assert references.truncate(text, 10) == "abc " + KNOWN
    assert references.truncate(text, 2) == "ab"
    assert references.truncate(text, 100) == text


# Markdown export ---------------------------------------------------------------------------


def _run_with_references(memory: SQLiteMemory) -> tuple[Run, Hypothesis]:
    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        status=RunStatus.COMPLETED,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
        ),
    )
    memory.put(run)
    for record in _sources().values():
        memory.put(record.model_copy(update={"run_id": run.id}))
    h = Hypothesis(
        run_id=run.id,
        title=f"Suberin per {KNOWN}",
        summary=f"Suberin shifts uptake [{KNOWN}, {UNTITLED}].",
        rationale=f"Assumption 1 (Supported): roots adapt (e.g., {KNOWN}, {UNKNOWN}).",
        experiment=f"Measure flux as in {UNTITLED}.",
        citations=[KNOWN, UNKNOWN],
        status=HypothesisStatus.RANKED,
        elo=1300.0,
        provenance=Provenance(agent=AgentName.GENERATION, method="literature"),
    )
    memory.put(h)
    memory.put(
        Review(
            run_id=run.id,
            hypothesis_id=h.id,
            reviewer=Reviewer.REFLECTION,
            kind=ReviewKind.INITIAL,
            verdict=ReviewVerdict.PASS,
            scores=SCORES,
            critique="x" * 394 + " " + KNOWN,
        )
    )
    memory.put(
        MetaReview(
            run_id=run.id,
            iteration=1,
            kind="overview",
            content=f"Overview citing {KNOWN}.",
            directions=[
                ResearchDirection(
                    title=f"Barriers {UNKNOWN}",
                    summary=f"Direction from {UNTITLED}.",
                    hypothesis_ids=[h.id],
                    next_experiments=[f"Replicate {KNOWN}"],
                )
            ],
        )
    )
    return run, h


def test_markdown_export_shows_no_source_ids(memory: SQLiteMemory) -> None:
    run, _ = _run_with_references(memory)
    data = export.collect(memory, run.id)
    markdown = export.to_markdown(data)

    assert "src_" not in markdown
    assert r"[Root \[suberin\] paper](https://doi.org/10.1/a)" in markdown
    assert "[https://example.org/b](https://example.org/b)" in markdown
    assert "(e.g., [Root" in markdown
    assert "unavailable source" in markdown
    # The structured citation list marks the unretrieved id without showing it.
    assert "- unavailable source (unverified: not retrieved during the run)" in markdown
    # The truncated review keeps the whole reference.
    assert "x" * 394 + " [Root" in markdown
    assert "Replicate [Root" in markdown


def test_json_export_keeps_stored_records(memory: SQLiteMemory) -> None:
    run, h = _run_with_references(memory)
    payload = json.loads(export.to_json(export.collect(memory, run.id)))
    stored = next(x for x in payload["hypotheses"] if x["id"] == h.id)
    assert stored["summary"] == h.summary
    assert stored["citations"] == [KNOWN, UNKNOWN]


# Command line ------------------------------------------------------------------------------


def test_hypotheses_show_prints_titles_and_urls(tmp_path: Path) -> None:
    path = tmp_path / "ws"
    path.mkdir()
    ws = Workspace.open(path)
    try:
        _, h = _run_with_references(ws.memory)
    finally:
        ws.close()
    result = CliRunner().invoke(
        cli.app, ["--workspace", str(path), "hypotheses", "show", h.id], env={"COLUMNS": "300"}
    )
    assert result.exit_code == 0, result.output
    text = result.output.split("Sources")[0]
    assert "src_" not in text
    assert "Root [suberin] paper (https://doi.org/10.1/a)" in text
    assert "unavailable source" in text

    as_json = CliRunner().invoke(
        cli.app, ["--workspace", str(path), "--json", "hypotheses", "show", h.id]
    )
    assert json.loads(as_json.output)["hypothesis"]["summary"] == h.summary
