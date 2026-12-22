"""Automated comparison of repeated search-on and search-off runs (specs/008 US3)."""

from __future__ import annotations

import importlib.util
import json
import re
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
from co_scientist.models.model_config import ModelProfile
from co_scientist.models.run import Budget, Run, RunConfiguration, RunStatus, StopReason
from co_scientist.providers.base import Message, ModelResponse, ToolSpec
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import ProviderRegistry
from co_scientist.workspace import Workspace

SCRIPT = Path(__file__).parents[2] / "scripts" / "compare_runs.py"
SOURCE = "src_01MAACCX7354QGMXHMMC71XKSV"
ALPHA = ["copper lattice strain", "membrane voltage drift"]
BETA = ["river sediment transport", "orbital resonance capture"]


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("compare_runs", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ws(tmp_path: Path) -> Any:
    workspace = Workspace.open(tmp_path / "ws")
    yield workspace
    workspace.close()


def add_goal(ws: Workspace, text: str = "Explain X") -> ResearchGoal:
    goal = ResearchGoal(text=text)
    ws.memory.put(goal)
    return goal


def add_run(
    ws: Workspace, goal: ResearchGoal, search: bool, ideas: list[str], **changes: Any
) -> str:
    config = RunConfiguration(
        goal_id=goal.id, budget=Budget(max_iterations=1), default_model="opus"
    )
    if not search:
        config.literature_source = config.literature_source.off()
    values = {"status": RunStatus.COMPLETED, "stop_reason": StopReason.MAX_ITERATIONS, **changes}
    run = Run(goal_id=goal.id, config=config, **values)
    ws.memory.put(run)
    for rank, idea in enumerate(ideas):
        ws.memory.put(
            Hypothesis(
                run_id=run.id,
                title=idea,
                summary=f"{idea} [{SOURCE}]" if search else idea,
                citations=[SOURCE] if search else [],
                status=HypothesisStatus.RANKED,
                elo=1300.0 - rank,
                provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
            )
        )
    ws.memory.put(
        Hypothesis(
            run_id=run.id,
            summary="Scientist seed",
            author=HypothesisAuthor.SCIENTIST,
            status=HypothesisStatus.RANKED,
            elo=1500.0,
            provenance=Provenance(method="scientist_seed"),
        )
    )
    return run.id


def four_runs(ws: Workspace, goal: ResearchGoal, on: list[str], off: list[str]) -> list[str]:
    return [
        add_run(ws, goal, search, on if search else off) for search in (True, True, False, False)
    ]


def compare(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch, out: Path, runs: list[str], *extra: str
) -> int:
    argv = ["compare_runs.py", "--workspace", str(out.parent / "ws"), "--out", str(out), *extra]
    for run in runs:
        argv += ["--run", run]
    monkeypatch.setattr(sys, "argv", argv)
    return int(script.main())


def judge(monkeypatch: pytest.MonkeyPatch, drop_last: bool = False) -> list[str]:
    """Every provider scores 90 when the first list repeats the second, else 10."""
    prompts: list[str] = []

    def respond(system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        prompts.append(system)
        first, second = system.split("List 1:")[1].split("List 2:")
        items = re.findall(r"^\[(\d+)\] (.+)$", first, flags=re.M)
        matches = [
            {"hypothesis": int(n), "closest": 1, "overlap": 90 if title in second else 10}
            for n, title in items
        ]
        if drop_last:
            matches.pop()
        return ModelResponse(text=json.dumps({"matches": matches}), model="m")

    original = ProviderRegistry.__init__

    def patched(
        self: ProviderRegistry,
        profiles: dict[str, ModelProfile],
        factory: Any = None,
        region_policy: Any = None,
    ) -> None:
        original(self, profiles, lambda p: FakeModelProvider(p, responder=respond), region_policy)

    monkeypatch.setattr(ProviderRegistry, "__init__", patched)
    return prompts


# statistics -----------------------------------------------------------------------------------


def test_run_similarity_averages_closest_matches_in_both_directions(script: ModuleType) -> None:
    # Rows are run A, columns run B: A's best are 80 and 20, B's best are 80 and 30.
    assert script.closest_match_mean([[80.0, 10.0], [20.0, 30.0]]) == pytest.approx(
        ((80 + 30) / 2 + (80 + 30) / 2) / 2
    )
    assert script.closest_match_mean([[80.0, 0.0], [20.0, 0.0]]) == pytest.approx(
        ((80 + 20) / 2 + (80 + 0) / 2) / 2
    )


def test_gap_is_same_setting_minus_different_setting(script: ModuleType) -> None:
    similarity = {
        (0, 1): 90.0,
        (2, 3): 70.0,
        (0, 2): 40.0,
        (0, 3): 40.0,
        (1, 2): 50.0,
        (1, 3): 30.0,
    }
    assert script.gap(similarity, {0, 1}, 4) == pytest.approx((80.0, 40.0, 40.0))


@pytest.mark.parametrize(("goals", "expected"), [(1, 1 / 3), (4, 1 / 81)])
def test_probability_counts_every_relabelling(
    script: ModuleType, goals: int, expected: float
) -> None:
    clear = {(0, 1): 90.0, (2, 3): 90.0, (0, 2): 10.0, (0, 3): 10.0, (1, 2): 10.0, (1, 3): 10.0}
    assert script.probability([(clear, {0, 1}, 4)] * goals) == pytest.approx(expected)
    flat = dict.fromkeys(clear, 50.0)
    assert script.probability([(flat, {0, 1}, 4)] * goals) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("gap", "p", "reading"),
    [
        (12.0, 0.01, "materially change"),
        (4.0, 0.01, "slightly"),
        (4.0, 0.4, "No material effect found"),
        (12.0, 0.4, "Inconclusive"),
    ],
)
def test_readings(script: ModuleType, gap: float, p: float, reading: str) -> None:
    assert reading in script.reading(gap, p, 10.0)


# whole comparison -----------------------------------------------------------------------------


def test_wording_only_makes_no_model_call(
    script: ModuleType, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = judge(monkeypatch)
    runs = [
        run
        for text in ("Explain X", "Explain Y", "Explain Z")
        for run in four_runs(ws, add_goal(ws, text), ALPHA, BETA)
    ]
    out = tmp_path / "out"
    assert compare(script, monkeypatch, out, runs) == 0
    result = json.loads((out / "comparison.json").read_text())
    assert prompts == [] and result["ideas"] is None
    wording = result["wording"]
    assert wording["same_setting"] == pytest.approx(100.0)
    assert wording["different_setting"] == pytest.approx(0.0)
    assert wording["probability"] == pytest.approx(1 / 27)
    assert len(wording["goals"]) == 3
    first = (out / "comparison.json").read_bytes()
    assert compare(script, monkeypatch, out, runs) == 0
    assert (out / "comparison.json").read_bytes() == first
    assert "does not show that they are better" in (out / "comparison.md").read_text()


def test_ideas_are_judged_blind_in_both_directions(
    script: ModuleType, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = judge(monkeypatch)
    # One run has an extra hypothesis, which must not be used.
    goal = add_goal(ws)
    runs = four_runs(ws, goal, ALPHA, ALPHA)[:3] + [add_run(ws, goal, False, [*ALPHA, "extra one"])]
    out = tmp_path / "out"
    assert compare(script, monkeypatch, out, runs, "--judge", "opus") == 0
    result = json.loads((out / "comparison.json").read_text())
    assert len(prompts) == 12  # six pairs of runs, each in both directions
    assert result["ideas"]["gap"] == pytest.approx(0.0)
    assert result["ideas"]["same_setting"] == pytest.approx(90.0)
    assert result["judge"]["profile"] == "opus" and result["judge"]["calls"] == 12
    assert result["hypotheses_per_run"] == {goal.id: 2}
    text = "\n".join(prompts)
    for leak in (SOURCE, "extra one", "Scientist seed", "literature", *runs):
        assert leak not in text
    assert "No material effect found" in (out / "comparison.md").read_text()


def test_an_incomplete_judgement_is_an_error_not_a_zero(
    script: ModuleType,
    ws: Workspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    judge(monkeypatch, drop_last=True)
    out = tmp_path / "out"
    runs = four_runs(ws, add_goal(ws), ALPHA, BETA)
    assert compare(script, monkeypatch, out, runs, "--judge", "opus") == 1
    assert "did not match every hypothesis" in capsys.readouterr().out
    assert not out.exists()


def test_unusable_runs_are_refused_before_any_model_call(
    script: ModuleType,
    ws: Workspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prompts = judge(monkeypatch)
    goal, other = add_goal(ws), add_goal(ws, "Explain Y")
    runs = [
        add_run(ws, goal, True, ALPHA),
        add_run(ws, goal, True, ALPHA, stop_reason=StopReason.BUDGET),
        add_run(ws, goal, False, ALPHA),
        add_run(ws, goal, False, []),
        add_run(ws, other, True, ALPHA),
    ]
    out = tmp_path / "out"
    assert compare(script, monkeypatch, out, [*runs, runs[0]], "--judge", "opus") == 1
    printed = capsys.readouterr().out
    assert printed.count("stopped on its budget") == 1
    for reason in ("no ranked hypotheses", "needs at least two", "given more than once"):
        assert reason in printed
    assert compare(script, monkeypatch, out, runs[:3], "--judge", "nope") == 1
    assert "no model profile named 'nope'" in capsys.readouterr().out
    assert prompts == [] and not out.exists()
