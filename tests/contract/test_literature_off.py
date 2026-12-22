"""Runs without literature search (specs/008-literature-off-runs)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from co_scientist.agents.base import AgentContext, load_prompt
from co_scientist.agents.evolution import EvolutionAgent
from co_scientist.agents.generation import GenerationAgent
from co_scientist.agents.reflection import ReflectionAgent
from co_scientist.config import builtin_config
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisAuthor, Provenance
from co_scientist.models.model_config import ModelProfile
from co_scientist.models.review import EvidenceStrength, Review, ReviewKind
from co_scientist.models.run import Budget, LiteratureSettings, LiteratureSourceKind, RunStatus
from co_scientist.models.telemetry import AgentTask, SourceRecord
from co_scientist.providers.base import Message, ModelResponse, ToolSpec
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import LiteratureMode, ProviderRegistry, plan_agents
from co_scientist.steering import request_pause
from co_scientist.supervisor.supervisor import Supervisor
from tests.contract.test_cli_us1 import fake_providers, invoke, parse
from tests.contract.test_credible_sources import HYPOTHESES, StubLiterature, make_ctx
from tests.fixtures.scripted import ScriptedScientist

__all__ = ["fake_providers"]

REVIEW = {
    "scores": {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")},
    "verdict": "pass",
    "critique": "Sound.",
    "unsupported_claims": ["Needs a source"],
    "citations": ["https://invented.example/paper"],
}
EVOLVED = {"hypothesis": {**HYPOTHESES["hypotheses"][0], "change_note": "tightened"}}
SEARCH_WORDS = ("search the literature", "searching for evidence", "search for prior work")


class Capture:
    """Answers with a fixed value and keeps the system prompt and offered tools."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer
        self.system = ""
        self.tools: list[str] = []

    def __call__(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        self.system, self.tools = system, [t.name for t in tools]
        return ModelResponse(text=json.dumps(self.answer), model="m")


def context(memory: SQLiteMemory, script: Capture, search: bool) -> AgentContext:
    mode = LiteratureMode.CLIENT_TOOLS if search else LiteratureMode.NONE
    return make_ctx(memory, script, StubLiterature() if search else None, mode=mode)  # type: ignore[arg-type]


def parent(ctx: AgentContext) -> Hypothesis:
    h = Hypothesis(
        run_id=ctx.run.id,
        title="Parent",
        summary="S",
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    ctx.memory.put(h)
    return h


# settings and CLI -----------------------------------------------------------------------------


def test_off_disables_search_fallback_and_doi_checks() -> None:
    lit = LiteratureSettings(fallback=LiteratureSourceKind.BUILTIN, verify_dois=True, max_results=9)
    off = lit.off()
    assert off.source == off.effective_fallback == LiteratureSourceKind.NONE
    assert not off.checks_dois
    assert off.max_results == 9
    assert lit.source == LiteratureSourceKind.SCHOLARLY_API


def test_run_plan_no_literature_applies_to_that_run_only(
    tmp_path: Path, fake_providers: None
) -> None:
    goal = parse(invoke(tmp_path, "goal", "new", "Explain stress-induced nutrient uptake"))
    off = parse(invoke(tmp_path, "run", "plan", goal["goal_id"], "--no-literature"))
    on = parse(invoke(tmp_path, "run", "plan", goal["goal_id"]))
    assert off["config"]["literature_source"]["source"] == "none"
    assert on["config"]["literature_source"]["source"] == "scholarly_api"
    same = {k: v for k, v in off["config"].items() if k != "literature_source"}
    assert same == {k: v for k, v in on["config"].items() if k != "literature_source"}


# prompts --------------------------------------------------------------------------------------


@pytest.mark.parametrize("search", [True, False])
async def test_generation_prompt_follows_the_mode(memory: SQLiteMemory, search: bool) -> None:
    script = Capture(HYPOTHESES)
    ctx = context(memory, script, search)
    task = AgentTask(run_id=ctx.run.id, agent=AgentName.GENERATION, payload={"count": 1})
    result = await GenerationAgent().run(task, ctx)
    name = "generation_literature" if search else "generation_literature_off"
    assert result.hypotheses[0].provenance.prompt_version == load_prompt(name).version
    assert bool(script.tools) is search
    assert any(w in script.system.lower() for w in SEARCH_WORDS) is search


@pytest.mark.parametrize("search", [True, False])
@pytest.mark.parametrize("kind", [ReviewKind.FULL, ReviewKind.DEEP_VERIFICATION])
async def test_review_prompt_and_evidence_follow_the_mode(
    memory: SQLiteMemory, kind: ReviewKind, search: bool
) -> None:
    script = Capture({**REVIEW, "evidence_strength": "weak"} if search else REVIEW)
    ctx = context(memory, script, search)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.REFLECTION,
        payload={"hypothesis_id": parent(ctx).id, "kind": kind.value},
    )
    review = (await ReflectionAgent().run(task, ctx)).reviews[0]
    assert review.evidence_strength == (EvidenceStrength.WEAK if search else None)
    assert review.source_ids == []
    assert "Needs a source" in review.critique
    assert any(w in script.system.lower() for w in SEARCH_WORDS) is search
    assert ("evidence_strength" in script.system) is search


@pytest.mark.parametrize("search", [True, False])
async def test_evolution_grounding_follows_the_mode(memory: SQLiteMemory, search: bool) -> None:
    script = Capture(EVOLVED)
    ctx = context(memory, script, search)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": "grounding", "parent_ids": [parent(ctx).id]},
    )
    child = (await EvolutionAgent().run(task, ctx)).hypotheses[0]
    name = "evolution_improve" if search else "evolution_improve_off"
    assert child.provenance.prompt_version == load_prompt(name).version
    assert ("Find literature" in script.system) is search


async def test_other_evolution_strategies_are_unchanged(memory: SQLiteMemory) -> None:
    script = Capture(EVOLVED)
    ctx = context(memory, script, search=False)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": "coherence", "parent_ids": [parent(ctx).id]},
    )
    child = (await EvolutionAgent().run(task, ctx)).hypotheses[0]
    assert child.provenance.prompt_version == load_prompt("evolution_improve").version


@pytest.mark.parametrize(
    ("on", "off"),
    [
        ("generation_literature", "generation_literature_off"),
        ("reflection_full", "reflection_full_off"),
        ("reflection_deep", "reflection_deep_off"),
        ("evolution_improve", "evolution_improve_off"),
    ],
)
def test_off_prompts_take_the_same_inputs_and_forbid_naming_papers(on: str, off: str) -> None:
    template = load_prompt(off).template
    assert set(template.get_identifiers()) == set(load_prompt(on).template.get_identifiers())
    assert "do not name specific publications" in " ".join(template.template.lower().split())


# whole run ------------------------------------------------------------------------------------


async def test_a_search_off_run_makes_no_literature_request(memory: SQLiteMemory) -> None:
    app = builtin_config()
    app.literature = app.literature.off()
    scientist = ScriptedScientist()
    offered: set[str] = set()

    def respond(system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        offered.update(t.name for t in tools)
        reply = scientist.reply(system, [t.name for t in tools], [], "")
        return ModelResponse(text=reply.text, model="m")

    def factory(profile: ModelProfile) -> FakeModelProvider:
        return FakeModelProvider(profile, responder=respond)

    def no_source(*_: object) -> None:
        raise AssertionError("a literature source was built")

    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    supervisor = Supervisor(
        memory, ProviderRegistry(app.profiles, factory), literature_factory=no_source, seed=1
    )
    run = await supervisor.plan_run(goal, app, Budget(max_iterations=1), hypotheses_per_iteration=4)
    assert {p.literature for p in plan_agents(run.config).values()} == {LiteratureMode.NONE}
    run = await supervisor.execute(run.id)

    assert run.status == RunStatus.COMPLETED
    assert offered == set()
    assert memory.list(SourceRecord, run_id=run.id) == []
    hypotheses = memory.list(Hypothesis, run_id=run.id)
    assert hypotheses and all(not h.citations for h in hypotheses)
    assert all(h.author == HypothesisAuthor.AGENT for h in hypotheses)
    reviews = memory.list(Review, run_id=run.id)
    assert {ReviewKind.FULL, ReviewKind.DEEP_VERIFICATION} <= {r.kind for r in reviews}
    assert all(r.evidence_strength is None and not r.source_ids for r in reviews)
    prompts = "\n".join(system.lower() for _, system in scientist.prompts)
    assert "searching for evidence" not in prompts and "search for prior work" not in prompts


async def test_a_paused_search_off_run_resumes_with_search_off(memory: SQLiteMemory) -> None:
    app = builtin_config()
    app.literature = app.literature.off()
    scientist = ScriptedScientist()
    offered: set[str] = set()
    calls_before_pause = 3

    def respond(system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        offered.update(t.name for t in tools)
        if len(scientist.calls) == calls_before_pause:
            request_pause(memory, run.id)
        reply = scientist.reply(system, [t.name for t in tools], [], "")
        return ModelResponse(text=reply.text, model="m")

    def supervisor() -> Supervisor:
        registry = ProviderRegistry(
            app.profiles, lambda profile: FakeModelProvider(profile, responder=respond)
        )
        return Supervisor(memory, registry, seed=1)

    goal = ResearchGoal(text="Explain X", safety_verdict=SafetyVerdict.ALLOWED)
    memory.put(goal)
    run = await supervisor().plan_run(
        goal, app, Budget(max_iterations=1), hypotheses_per_iteration=4
    )
    paused = await supervisor().execute(run.id)
    assert paused.status == RunStatus.PAUSED
    done = await supervisor().execute(run.id)
    assert done.status == RunStatus.COMPLETED
    assert done.config.literature_source.source == LiteratureSourceKind.NONE
    assert offered == set()
    assert memory.list(SourceRecord, run_id=run.id) == []
