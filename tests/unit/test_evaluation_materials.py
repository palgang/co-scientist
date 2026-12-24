"""Blinded packets that pair a search-on run with a search-off run (specs/008 US2)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
)
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus, StopReason
from co_scientist.models.telemetry import SourceRecord
from co_scientist.workspace import Workspace

SCRIPT = Path(__file__).parents[2] / "scripts" / "evaluation_materials.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("evaluation_materials", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def add_run(ws: Workspace, goal: ResearchGoal, search: bool, count: int = 3, **changes: Any) -> Run:
    config = RunConfiguration(
        goal_id=goal.id,
        budget=Budget(max_iterations=1),
        default_model="m",
        evaluation_criteria=["Novel"],
    )
    if not search:
        config.literature_source = config.literature_source.off()
    config = config.model_copy(update=changes.pop("config", {}))
    run = Run(
        goal_id=goal.id,
        config=config,
        **{"status": RunStatus.COMPLETED, "stop_reason": StopReason.MAX_ITERATIONS, **changes},
    )
    ws.memory.put(run)
    label = "ON" if search else "OFF"
    source = SourceRecord(run_id=run.id, url="https://doi.org/10.1/a", title="Paper")
    if search:
        ws.memory.put(source)
    for rank in range(1, count + 1):
        ws.memory.put(
            Hypothesis(
                run_id=run.id,
                title=f"{label}{rank}",
                summary=f"Idea {label}{rank} [{source.id}].",
                citations=[source.id] if search else [],
                status=HypothesisStatus.RANKED,
                elo=1300.0 - rank,
                provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
            )
        )
    ws.memory.put(
        Hypothesis(
            run_id=run.id,
            summary=f"Scientist seed {label}",
            author=HypothesisAuthor.SCIENTIST,
            status=HypothesisStatus.RANKED,
            elo=1500.0,
            provenance=Provenance(method="scientist_seed"),
        )
    )
    return run


@pytest.fixture
def ws(tmp_path: Path) -> Any:
    workspace = Workspace.open(tmp_path / "ws")
    yield workspace
    workspace.close()


@pytest.fixture
def goal(ws: Workspace) -> ResearchGoal:
    g = ResearchGoal(text="Explain X", constraints=["cheap"])
    ws.memory.put(g)
    return g


def build(script: ModuleType, monkeypatch: pytest.MonkeyPatch, out: Path, *args: str) -> int:
    workspace = str(out.parent / "ws")
    argv = ["evaluation_materials.py", "--workspace", workspace, "--out", str(out), *args]
    monkeypatch.setattr(sys, "argv", argv)
    return int(script.main())


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Shown before [src_01MAACCX7354QGMXHMMC71XKSV].", "Shown before."),
        (
            "Two (src_01MAACCX7354QGMXHMMC71XKSV, src_01MAACCZ4PKCQWA6ZPC96X4NHE) agree.",
            "Two agree.",
        ),
        ("See [a review](https://example.org/a_(b)) for more.", "See a review for more."),
        ("As shown (https://example.org/x), it grows.", "As shown, it grows."),
        ("Known (doi:10.1038/s41586-020-1234-5).", "Known."),
        ("Known from 10.1038/nature11187. Next.", "Known from. Next."),
        ("Keep [this] (aside), 10.5 mM and\n\nparagraphs.", None),
    ],
)
def test_references_are_removed_and_other_text_is_kept(
    script: ModuleType, text: str, expected: str | None
) -> None:
    assert script.without_references(text) == (text if expected is None else expected)


def test_pairs_are_matched_by_rank_and_blinded(
    script: ModuleType,
    ws: Workspace,
    goal: ResearchGoal,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    on, off = add_run(ws, goal, True), add_run(ws, goal, False, count=2)
    out = tmp_path / "round"
    assert build(script, monkeypatch, out, "--pair", on.id, off.id, "--seed", "3") == 0
    assert "only 2 of 3 ranks could be paired" in capsys.readouterr().out
    key = json.loads((out / "key.json").read_text())
    assert [entry["rank"] for entry in key] == [1, 2]
    for entry in key:
        assert {entry["A"], entry["B"]} == {"search_on", "search_off"}
        assert (entry["search_on_run"], entry["search_off_run"]) == (on.id, off.id)
        text = (out / "packets" / f"{entry['packet']}.md").read_text()
        first, second = text.split("## Hypothesis B")
        label = {"search_on": "ON", "search_off": "OFF"}
        assert f"Idea {label[entry['A']]}{entry['rank']}." in first
        assert f"Idea {label[entry['B']]}{entry['rank']}." in second
        assert "src_" not in text and "seed" not in text and "http" not in text
        assert on.id[-6:] not in entry["packet"] and off.id[-6:] not in entry["packet"]
        ids = [entry["A_hypothesis_id"], entry["B_hypothesis_id"]]
        runs = [ws.memory.get(Hypothesis, i).run_id for i in ids]
        assert runs == [on.id if entry[side] == "search_on" else off.id for side in "AB"]


def test_unfair_pairs_are_refused_with_every_reason(
    script: ModuleType,
    ws: Workspace,
    goal: ResearchGoal,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    on = add_run(ws, goal, True, count=0, stop_reason=StopReason.BUDGET)
    off = add_run(
        ws,
        goal,
        False,
        status=RunStatus.PAUSED,
        config={"evaluation_criteria": ["Other"], "hypotheses_per_iteration": 4},
    )
    out = tmp_path / "round"
    assert build(script, monkeypatch, out, "--pair", on.id, off.id) == 1
    printed = capsys.readouterr().out
    for reason in (
        "stopped on its budget",
        "is paused, not completed",
        "evaluation_criteria",
        "hypotheses_per_iteration",
        "cited no source",
    ):
        assert reason in printed
    assert not out.exists()


def test_the_search_modes_and_goal_must_be_right(
    script: ModuleType, ws: Workspace, goal: ResearchGoal
) -> None:
    other = ResearchGoal(text="Explain Y")
    ws.memory.put(other)
    on, off = add_run(ws, goal, True), add_run(ws, goal, False)
    assert script.pair_problems(ws, on, off) == []
    swapped = " ".join(script.pair_problems(ws, off, on))
    assert "has literature search off" in swapped and "has literature search on" in swapped
    elsewhere = " ".join(script.pair_problems(ws, on, add_run(ws, other, False)))
    assert "different goals" in elsewhere


def test_run_and_pair_are_alternatives(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit):
        build(script, monkeypatch, tmp_path / "round")
