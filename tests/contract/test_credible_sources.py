"""Credible literature sources: agent-side contracts (specs/007-credible-literature-sources)."""

from __future__ import annotations

import json

import pytest

from co_scientist.agents.base import AgentContext, load_prompt
from co_scientist.agents.generation import GenerationAgent
from co_scientist.agents.reflection import ReflectionAgent
from co_scientist.literature import SourceCollector
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, Provenance
from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.models.review import EvidenceStrength, ReviewKind
from co_scientist.models.run import Budget, LiteratureSourceKind, Run, RunConfiguration
from co_scientist.models.telemetry import AgentTask, DoiCheck, SourceKind
from co_scientist.providers.base import (
    DoiResult,
    Message,
    ModelResponse,
    SourceRef,
    StopKind,
    ToolCall,
    ToolSpec,
)
from co_scientist.providers.fake import FakeModelProvider
from co_scientist.providers.registry import (
    AgentLLM,
    AgentPlan,
    InvalidOutputError,
    LiteratureMode,
    StructuredMode,
)

PROFILE = ModelProfile(name="opus", provider="anthropic", model="claude-opus-5-5")
HYPOTHESES = {
    "hypotheses": [
        {"title": "T1", "summary": "S1", "rationale": "R1", "experiment": "E1", "citations": []}
    ]
}


class StubLiterature:
    """A scholarly source that returns fixed hits, or fails."""

    name = "stub scholarly"

    def __init__(self, hits: list[SourceRef] | None = None, fail: bool = False) -> None:
        self.hits = hits or []
        self.fail = fail
        self.queries: list[str] = []

    async def search(self, query: str, limit: int) -> list[SourceRef]:
        self.queries.append(query)
        if self.fail:
            raise RuntimeError("service unavailable")
        return self.hits[:limit]

    async def fetch(self, ref: str) -> SourceRef:
        raise ValueError(ref)


class ToolScript:
    """Calls `literature_search` once, then answers; records the tool names of each call."""

    def __init__(self, answer: dict) -> None:  # type: ignore[type-arg]
        self.answer = answer
        self.offered: list[list[str]] = []

    def __call__(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse:
        self.offered.append([t.name for t in tools])
        if any(t.name == "literature_search" for t in tools) and len(messages) == 1:
            return ModelResponse(
                tool_calls=[ToolCall(id="c1", name="literature_search", arguments={"query": "q"})],
                stop=StopKind.TOOL_USE,
                model="m",
            )
        return ModelResponse(text=json.dumps(self.answer), model="m")


def make_ctx(
    memory: SQLiteMemory,
    script: ToolScript,
    literature: StubLiterature | None,
    mode: LiteratureMode = LiteratureMode.CLIENT_TOOLS,
    web_fallback: bool = True,
) -> AgentContext:
    goal = ResearchGoal(text="Explain X")
    memory.put(goal)
    run = Run(
        goal_id=goal.id,
        config=RunConfiguration(
            goal_id=goal.id, budget=Budget(max_iterations=1), default_model="o"
        ),
    )
    memory.put(run)
    provider = FakeModelProvider(PROFILE, responder=script)
    plan = AgentPlan(
        agent=AgentName.GENERATION,
        profile="opus",
        provider="anthropic",
        model="claude-opus-5-5",
        structured=StructuredMode.NATIVE,
        literature=mode,
        literature_source=LiteratureSourceKind.SCHOLARLY_API,
        debate=True,
        web_fallback=web_fallback,
    )
    return AgentContext(
        run=run,
        goal=goal,
        memory=memory,
        llm=AgentLLM(
            AgentName.GENERATION, PROFILE, provider, ModelSettings(), lambda _: None, run.id, "t"
        ),
        plan=plan,
        literature=literature,
        collector=SourceCollector(run.id),
    )


def generation_task(ctx: AgentContext) -> AgentTask:
    return AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.GENERATION,
        payload={"method": "literature_exploration", "count": 1},
    )


# US1: web search fallback at run time ---------------------------------------------------------


async def test_empty_scholarly_search_adds_web_search_for_the_rest_of_the_step(
    memory: SQLiteMemory,
) -> None:
    """FR-002: the next round offers built-in web search, and the event log says so."""
    script = ToolScript(HYPOTHESES)
    ctx = make_ctx(memory, script, StubLiterature(hits=[]))
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert "web_search" not in script.offered[0]
    assert {"literature_search", "web_search", "web_fetch"} <= set(script.offered[1])
    assert any("web search fallback enabled" in n for n in result.notes)


async def test_failing_scholarly_search_also_falls_back(memory: SQLiteMemory) -> None:
    script = ToolScript(HYPOTHESES)
    ctx = make_ctx(memory, script, StubLiterature(fail=True))
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert "web_search" in script.offered[1]
    assert any("web search fallback enabled" in n for n in result.notes)


async def test_scholarly_hits_mean_no_web_search(memory: SQLiteMemory) -> None:
    script = ToolScript(HYPOTHESES)
    hits = [SourceRef(url="https://doi.org/10.1/a", title="A")]
    ctx = make_ctx(memory, script, StubLiterature(hits=hits))
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert all("web_search" not in names for names in script.offered)
    assert not any("fallback" in n for n in result.notes)


async def test_no_web_search_without_the_fallback(memory: SQLiteMemory) -> None:
    """FR-003: a model without built-in web search keeps scholarly tools only."""
    script = ToolScript(HYPOTHESES)
    ctx = make_ctx(memory, script, StubLiterature(hits=[]), web_fallback=False)
    await GenerationAgent().run(generation_task(ctx), ctx)
    assert all("web_search" not in names for names in script.offered)


async def test_retrieve_then_generate_offers_web_search_when_nothing_was_found(
    memory: SQLiteMemory,
) -> None:
    script = ToolScript(HYPOTHESES)
    ctx = make_ctx(memory, script, StubLiterature(hits=[]), LiteratureMode.RETRIEVE_THEN_GENERATE)
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert script.offered[0] == ["web_search", "web_fetch"]
    assert any("web search fallback enabled" in n for n in result.notes)


# US2: source types reach the record and the model ----------------------------------------------


def test_collector_keeps_labels_and_classifies_web_hits() -> None:
    collector = SourceCollector("run_1")
    labelled = collector.add(
        SourceRef(
            url="https://doi.org/10.1234/a",
            title="A",
            kind=SourceKind.PEER_REVIEWED,
            retracted=True,
            doi="10.1234/a",
            retrieved_from="OpenAlex",
        )
    )
    assert labelled.retrieved_from == "OpenAlex"
    web = collector.add(SourceRef(url="https://blog.example.org/post", title="Blog"))
    preprint = collector.add(SourceRef(url="https://www.biorxiv.org/content/x", title="P"))
    doi_page = collector.add(SourceRef(url="https://doi.org/10.1038/abc", title="D"))
    assert (labelled.kind, labelled.retracted, labelled.doi) == (
        SourceKind.PEER_REVIEWED,
        True,
        "10.1234/a",
    )
    assert web.kind == SourceKind.WEB and web.doi is None
    assert preprint.kind == SourceKind.PREPRINT
    assert (doi_page.kind, doi_page.doi) == (SourceKind.UNKNOWN, "10.1038/abc")


def test_sources_shown_to_a_model_carry_their_type() -> None:
    """FR-014."""
    collector = SourceCollector("run_1")
    retracted = collector.add(
        SourceRef(url="https://x.org/1", title="Old", kind=SourceKind.PEER_REVIEWED, retracted=True)
    )
    collector.add(SourceRef(url="https://arxiv.org/abs/1", title="New", kind=SourceKind.PREPRINT))
    text = collector.render()
    assert f"[{retracted.id}] Old\nType: peer-reviewed; RETRACTED\n" in text
    assert "Type: preprint\n" in text


async def test_search_tool_results_carry_type_and_retraction(memory: SQLiteMemory) -> None:
    hits = [SourceRef(url="https://x.org/1", title="A", kind=SourceKind.PREPRINT, retracted=True)]
    ctx = make_ctx(memory, ToolScript(HYPOTHESES), StubLiterature(hits=hits))
    _tools, executors, _text = await ctx.literature_kit("q")
    [hit] = json.loads(await executors["literature_search"]({"query": "q"}))
    assert (hit["type"], hit["retracted"]) == ("preprint", True)


# US4: DOI checks on cited sources --------------------------------------------------------------


class StubVerifier:
    def __init__(self, results: dict[str, DoiResult] | None = None, fail: bool = False) -> None:
        self.results = results or {}
        self.fail = fail
        self.checked: list[tuple[str, str]] = []

    async def check(self, doi: str, title: str) -> DoiResult:
        self.checked.append((doi, title))
        if self.fail:
            raise RuntimeError("registry down")
        return self.results.get(doi, DoiResult(check=DoiCheck.NOT_FOUND))


CITED = [
    SourceRef(url="https://doi.org/10.1234/ok", title="Matching paper"),
    SourceRef(url="https://doi.org/10.1234/bad", title="Some paper"),
    SourceRef(url="https://blog.example.org/no-doi", title="Blog"),
]
UNCITED = SourceRef(url="https://doi.org/10.1234/uncited", title="Not cited")


def citing(urls: list[str]) -> dict:  # type: ignore[type-arg]
    return {
        "hypotheses": [
            {"title": "T", "summary": "S", "rationale": "R", "experiment": "E", "citations": urls}
        ]
    }


async def test_generation_records_doi_checks_on_cited_sources(memory: SQLiteMemory) -> None:
    verifier = StubVerifier(
        {
            "10.1234/ok": DoiResult(check=DoiCheck.VERIFIED, kind=SourceKind.PEER_REVIEWED),
            "10.1234/bad": DoiResult(check=DoiCheck.MISMATCH),
        }
    )
    script = ToolScript(citing([s.url for s in CITED]))
    ctx = make_ctx(memory, script, StubLiterature(hits=[*CITED, UNCITED]))
    ctx.verifier = verifier
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    by_url = {s.url: s for s in result.sources}
    ok = by_url["https://doi.org/10.1234/ok"]
    assert (ok.doi_check, ok.kind) == (DoiCheck.VERIFIED, SourceKind.PEER_REVIEWED)
    assert by_url["https://doi.org/10.1234/bad"].doi_check == DoiCheck.MISMATCH
    assert by_url["https://blog.example.org/no-doi"].doi_check == DoiCheck.NOT_CHECKED
    assert by_url["https://doi.org/10.1234/uncited"].doi_check == DoiCheck.NOT_CHECKED
    assert sorted(d for d, _ in verifier.checked) == ["10.1234/bad", "10.1234/ok"]


async def test_crossref_type_does_not_override_a_service_label(memory: SQLiteMemory) -> None:
    """FR-011: only web and unknown sources take Crossref's type."""
    labelled = SourceRef(
        url="https://doi.org/10.1234/ok", title="Matching paper", kind=SourceKind.PREPRINT
    )
    verifier = StubVerifier(
        {"10.1234/ok": DoiResult(check=DoiCheck.VERIFIED, kind=SourceKind.PEER_REVIEWED)}
    )
    ctx = make_ctx(memory, ToolScript(citing([labelled.url])), StubLiterature(hits=[labelled]))
    ctx.verifier = verifier
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert result.sources[0].kind == SourceKind.PREPRINT


async def test_a_failing_registry_does_not_fail_the_task(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, ToolScript(citing([CITED[0].url])), StubLiterature(hits=CITED))
    ctx.verifier = StubVerifier(fail=True)
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert result.hypotheses
    assert result.sources[0].doi_check == DoiCheck.NOT_CHECKED
    assert any("DOI check failed for 10.1234/ok" in n for n in result.notes)


async def test_without_a_verifier_nothing_is_checked(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, ToolScript(citing([CITED[0].url])), StubLiterature(hits=CITED))
    result = await GenerationAgent().run(generation_task(ctx), ctx)
    assert all(s.doi_check == DoiCheck.NOT_CHECKED for s in result.sources)


# US5: evidence strength in grounded reviews ----------------------------------------------------

SCORES = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}


def review_answer(**extra: object) -> dict:  # type: ignore[type-arg]
    return {
        "scores": SCORES,
        "verdict": "pass",
        "critique": "Supported by one preprint only.",
        "unsupported_claims": [],
        "citations": [],
        **extra,
    }


async def _review(memory: SQLiteMemory, kind: ReviewKind, answer: dict) -> tuple:  # type: ignore[type-arg]
    script = ToolScript(answer)
    ctx = make_ctx(memory, script, StubLiterature(hits=[]), web_fallback=False)
    ctx.plan.agent = AgentName.REFLECTION
    h = Hypothesis(
        run_id=ctx.run.id,
        title="H",
        summary="S",
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )
    memory.put(h)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.REFLECTION,
        payload={"hypothesis_id": h.id, "kind": kind.value},
    )
    result = await ReflectionAgent().run(task, ctx)
    provider = ctx.llm.provider
    assert isinstance(provider, FakeModelProvider)
    return result.reviews[0], provider.calls[0]["system"]


async def test_full_and_deep_reviews_record_evidence_strength(memory: SQLiteMemory) -> None:
    """FR-015."""
    for kind in (ReviewKind.FULL, ReviewKind.DEEP_VERIFICATION):
        review, system = await _review(memory, kind, review_answer(evidence_strength="weak"))
        assert review.evidence_strength == EvidenceStrength.WEAK
        assert "evidence_strength" in system or "evidence strength" in system.lower()
        assert "peer-reviewed" in system and "preprint" in system and "retracted" in system


async def test_a_grounded_review_without_evidence_strength_is_repaired_or_refused(
    memory: SQLiteMemory,
) -> None:
    """The field is required: a model that never gives it fails validation."""
    with pytest.raises(InvalidOutputError):
        await _review(memory, ReviewKind.FULL, review_answer())


async def test_initial_reviews_have_no_evidence_strength(memory: SQLiteMemory) -> None:
    review, _system = await _review(memory, ReviewKind.INITIAL, review_answer())
    assert review.evidence_strength is None


def test_grounded_prompt_versions_changed() -> None:
    assert load_prompt("reflection_full").version == "reflection_full@2"
    assert load_prompt("reflection_deep").version == "reflection_deep@2"
    assert load_prompt("reflection_initial").version == "reflection_initial@1"
