"""Regression tests for the PR 2 review follow-ups: similarity, metering, budget reserve,
current clusters, iteration-scoped feedback and evolution citations."""

from __future__ import annotations

from co_scientist.agents.evolution import EvolutionAgent, Strategy
from co_scientist.agents.meta_review import FEEDBACK, MetaReviewAgent
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.model_config import ModelProfile, Pricing
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import Budget, LiteratureSettings, LiteratureSourceKind
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, SourceRecord
from co_scientist.models.tournament import Cluster, current_clusters
from co_scientist.providers.base import SourceRef
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse
from co_scientist.providers.registry import EmbeddingClient, LiteratureMode, plan_agents
from co_scientist.similarity import EmbeddingSimilarity, TfidfSimilarity, cosine
from co_scientist.supervisor.budget import OVERRUN_TOLERANCE, BudgetTracker
from tests.contract.test_agents_us2 import SCORES, add_hypothesis, make_ctx


def _h(summary: str) -> Hypothesis:
    return Hypothesis(
        run_id="run_x",
        title=summary.split()[0],
        summary=summary,
        provenance=Provenance(agent=AgentName.GENERATION, method="debate"),
    )


# similarity ------------------------------------------------------------------
async def test_sparse_tfidf_matches_dense_cosine() -> None:
    from sklearn.feature_extraction.text import TfidfVectorizer

    hyps = [
        _h("Membrane transport rises under stress"),
        _h("Membrane transport increases under nutrient stress"),
        _h("A kinase signalling cascade regulates uptake"),
    ]
    matrix = await TfidfSimilarity().similarities(hyps)
    texts = [f"{h.title}\n{h.summary}\n{h.rationale}" for h in hyps]
    dense = TfidfVectorizer(stop_words="english").fit_transform(texts).toarray().tolist()
    for i in range(3):
        for j in range(3):
            assert abs(matrix[i][j] - cosine(dense[i], dense[j])) < 1e-9


async def test_embedding_calls_are_metered() -> None:
    profile = ModelProfile(
        name="emb",
        provider="openai_compatible",
        model="bge",
        kind="embedding",
        base_url="http://127.0.0.1:1/v1",
        pricing=Pricing(input_per_mtok=1_000_000, output_per_mtok=0),
    )
    calls: list[ModelCallRecord] = []
    client = EmbeddingClient(
        AgentName.PROXIMITY, profile, FakeModelProvider(profile, []), calls.append, "run_x", "t1"
    )
    hyps = [_h("alpha beta"), _h("gamma delta epsilon")]
    matrix = await EmbeddingSimilarity(client).similarities(hyps)
    assert len(matrix) == 2 and abs(matrix[0][0] - 1.0) < 1e-9
    assert len(calls) == 1
    call = calls[0]
    assert call.agent == AgentName.PROXIMITY and call.model_profile == "emb"
    assert call.run_id == "run_x" and call.task_id == "t1"
    assert call.input_tokens > 0
    assert call.estimated_cost_usd == call.input_tokens  # priced at 1 USD per token


# budget ----------------------------------------------------------------------
def test_normal_work_leaves_the_finalization_reserve() -> None:
    limit = 100_000
    t = BudgetTracker(Budget(max_tokens=limit))
    t.finish("warm", "generation", 10_000, 0.0)
    t.finish("warm-meta", "meta_review", 5_000, 0.0)
    reserve, _ = t.finalization_reserve()
    assert reserve == 10_000  # two meta-review calls
    started = [i for i in range(50) if t.can_start(f"t{i}", "generation")]
    assert len(started) * 10_000 <= limit * (1 + OVERRUN_TOLERANCE) - reserve
    for i in started:
        t.record(10_000, 0.0)
        t.finish(f"t{i}", "generation", 10_000, 0.0)
    assert not t.can_start("late", "generation")
    # The closing calls still fit, inside the limit plus tolerance.
    assert t.can_start("feedback", "meta_review", finalizing=True, headroom_calls=1)
    t.record(5_000, 0.0)
    t.finish("feedback", "meta_review", 5_000, 0.0)
    assert t.can_start("overview", "meta_review", finalizing=True)
    t.record(5_000, 0.0)
    assert t.usage.tokens <= limit * (1 + OVERRUN_TOLERANCE)


def test_reserve_is_bounded_by_a_share_of_the_limit() -> None:
    t = BudgetTracker(Budget(max_tokens=10_000))
    reserve, _ = t.finalization_reserve()
    assert reserve == 2_000  # 20% cap, not 2 x the 8k default estimate


def test_finalizing_call_may_start_after_the_limit_if_it_fits_the_tolerance() -> None:
    t = BudgetTracker(Budget(max_tokens=100_000))
    t.finish("warm", "meta_review", 2_000, 0.0)
    t.record(100_000, 0.0)
    assert t.exhausted() == "tokens"
    assert not t.can_start("x", "generation")
    assert t.can_start("overview", "meta_review", finalizing=True)
    t.release("overview")
    t.record(4_000, 0.0)
    assert not t.can_start("overview", "meta_review", finalizing=True)


def test_unseen_agent_is_estimated_from_seen_agents() -> None:
    t = BudgetTracker(Budget(max_tokens=100_000))
    t.finish("a", "generation", 300, 0.0)
    t.finish("b", "reflection", 100, 0.0)
    assert t.estimate("meta_review")[0] == 200


# clusters --------------------------------------------------------------------
def test_current_clusters_ignores_superseded_groupings() -> None:
    a, b, c = _h("a"), _h("b"), _h("c")
    old = Cluster(run_id="run_x", member_ids=[a.id, b.id], duplicate_pairs=[(a.id, b.id)])
    new_ab = Cluster(run_id="run_x", member_ids=[a.id])
    new_b = Cluster(run_id="run_x", member_ids=[b.id])
    gone = Cluster(run_id="run_x", member_ids=[c.id], label="withdrawn")
    for h, cluster in ((a, new_ab), (b, new_b), (c, gone)):
        h.status = HypothesisStatus.RANKED
        h.cluster_id = cluster.id
    c.status = HypothesisStatus.REJECTED
    current = current_clusters([old, new_ab, new_b, gone], [a, b, c])
    assert [cl.id for cl in current] == [new_ab.id, new_b.id]


# meta-review -----------------------------------------------------------------
async def test_feedback_reads_only_the_iterations_records(memory: SQLiteMemory) -> None:
    response = RecordedResponse(json={"content": "Feedback."})
    ctx = make_ctx(memory, AgentName.META_REVIEW, [response])
    a = add_hypothesis(memory, ctx.run, "A", "Mechanism A", elo=1300)
    for iteration, critique in ((0, "an old issue already fixed"), (1, "a fresh issue")):
        memory.put(
            Review(
                run_id=ctx.run.id,
                hypothesis_id=a.id,
                reviewer=Reviewer.REFLECTION,
                kind=ReviewKind.FULL,
                verdict=ReviewVerdict.PASS,
                scores=SCORES,
                critique=critique,
                iteration=iteration,
            )
        )
    task = AgentTask(
        run_id=ctx.run.id, agent=AgentName.META_REVIEW, payload={"kind": FEEDBACK, "iteration": 1}
    )
    await MetaReviewAgent().run(task, ctx)
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert "a fresh issue" in system
    assert "an old issue already fixed" not in system


# evolution -------------------------------------------------------------------
def _evolved(citations: list[str]) -> RecordedResponse:
    return RecordedResponse(
        json={
            "hypothesis": {
                "title": "Child",
                "summary": "An evolved mechanism",
                "rationale": "Keeps the evidence",
                "experiment": "An assay",
                "citations": citations,
                "change_note": "simplified",
            }
        }
    )


async def test_non_grounding_evolution_keeps_parent_citations(memory: SQLiteMemory) -> None:
    source = SourceRecord(run_id="placeholder", url="https://paper.example/1", title="Paper 1")
    ctx = make_ctx(memory, AgentName.EVOLUTION, [_evolved([source.id, "https://made.up/x"])])
    source.run_id = ctx.run.id
    memory.put(source)
    parent = add_hypothesis(memory, ctx.run, "Parent", "A mechanism", elo=1300)
    parent.citations = [source.id]
    memory.put(parent)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": Strategy.SIMPLIFICATION.value, "parent_ids": [parent.id]},
    )
    result = await EvolutionAgent().run(task, ctx)
    child = result.hypotheses[0]
    assert child.citations == [source.id]
    assert child.provenance.source_ids == [source.id]
    system = ctx.llm.provider.calls[0]["system"]  # type: ignore[attr-defined]
    assert source.id in system and "https://paper.example/1" in system


class OneHitSource:
    name = "test corpus"

    async def search(self, query: str, limit: int) -> list[SourceRef]:
        return [SourceRef(url="https://paper.example/2", title="Paper 2", excerpt="evidence")]

    async def fetch(self, ref: str) -> SourceRef:
        return SourceRef(url=ref, title="Paper 2", excerpt="evidence")


async def test_grounding_evolution_cites_retrieved_literature(memory: SQLiteMemory) -> None:
    ctx = make_ctx(memory, AgentName.EVOLUTION, [_evolved(["https://paper.example/2"])])
    ctx.plan.literature = LiteratureMode.RETRIEVE_THEN_GENERATE
    ctx.literature = OneHitSource()
    parent = add_hypothesis(memory, ctx.run, "Parent", "A mechanism", elo=1300)
    task = AgentTask(
        run_id=ctx.run.id,
        agent=AgentName.EVOLUTION,
        payload={"strategy": Strategy.GROUNDING.value, "parent_ids": [parent.id]},
    )
    result = await EvolutionAgent().run(task, ctx)
    child = result.hypotheses[0]
    assert len(child.citations) == 1
    record = next(s for s in result.sources if s.id == child.citations[0])
    assert record.url == "https://paper.example/2"


def test_evolution_gets_a_literature_plan() -> None:
    from co_scientist.models.run import RunConfiguration

    config = RunConfiguration(
        goal_id="goal_x",
        budget=Budget(max_iterations=1),
        default_model="local",
        literature_source=LiteratureSettings(source=LiteratureSourceKind.SCHOLARLY_API),
        profiles={
            "local": ModelProfile(
                name="local",
                provider="openai_compatible",
                model="m",
                base_url="http://127.0.0.1:1/v1",
            )
        },
    )
    plan = plan_agents(config)[AgentName.EVOLUTION]
    assert plan.literature_source == LiteratureSourceKind.SCHOLARLY_API
    assert plan.literature != LiteratureMode.NONE
