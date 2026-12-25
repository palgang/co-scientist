"""Supervisor: plans a run and drives agents through the task queue (FR-003, FR-013-FR-015)."""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from co_scientist.agents.base import Agent, AgentContext, AgentResult, load_prompt
from co_scientist.agents.evolution import MULTI_PARENT, EvolutionAgent, Strategy
from co_scientist.agents.generation import GenerationAgent
from co_scientist.agents.meta_review import FEEDBACK, OVERVIEW, MetaReviewAgent, StalePromptError
from co_scientist.agents.proximity import ProximityAgent
from co_scientist.agents.ranking import RankingAgent
from co_scientist.agents.reflection import ReflectionAgent
from co_scientist.config import AppConfig
from co_scientist.literature import SourceCollector, build_source, build_verifier
from co_scientist.memory.store import ContextMemory, NotFoundError
from co_scientist.models.base import AgentName, utcnow
from co_scientist.models.control import ControlAction
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
    ScientistMark,
)
from co_scientist.models.model_config import ModelKind, ModelSettings, SimilarityMethod
from co_scientist.models.review import Review, ReviewKind, ReviewVerdict
from co_scientist.models.run import (
    Budget,
    BudgetRaise,
    LiteratureSettings,
    LiteratureSourceKind,
    Run,
    RunConfiguration,
    RunStatus,
    StopReason,
)
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.models.tournament import (
    Cluster,
    MatchFormat,
    MetaReview,
    TournamentMatch,
    current_clusters,
)
from co_scientist.providers.base import (
    CitationVerifier,
    LiteratureSource,
    ProviderError,
    RefusalError,
)
from co_scientist.providers.registry import (
    AgentLLM,
    AgentPlan,
    CallRecorder,
    EmbeddingClient,
    ProviderRegistry,
    check_capabilities,
)
from co_scientist.ranking import elo
from co_scientist.ranking.pairing import Contender, converged, select_pairs, top_ids
from co_scientist.similarity import (
    EmbeddingSimilarity,
    ModelJudgedSimilarity,
    SimilarityBackend,
    TfidfSimilarity,
)
from co_scientist.steering import apply_control, pending_controls
from co_scientist.supervisor.budget import BudgetTracker
from co_scientist.supervisor.safety import screen_goal
from co_scientist.supervisor.task_queue import TaskQueue

GENERATION_BATCH = 3


def _dearest_token(config: RunConfiguration) -> float:
    """The highest price per output token among the run's profiles, or 0 if none has pricing.

    Used to reserve something for a task before that agent has produced a priced call. The
    dearest profile is the conservative choice: reserving too little is what lets concurrent
    tasks overshoot a cost budget, and reserving too much only delays a task.
    """
    prices = [p.pricing.output_per_mtok / 1_000_000 for p in config.profiles.values() if p.pricing]
    return max(prices, default=0.0)


GENERATION_METHODS = ("literature_exploration", "debate")
EVOLUTION_CYCLE = (
    Strategy.GROUNDING,
    Strategy.COMBINATION,
    Strategy.COHERENCE,
    Strategy.OUT_OF_BOX,
    Strategy.SIMPLIFICATION,
    Strategy.INSPIRATION,
)

EventHook = Callable[[str], None]


class GoalRefusedError(Exception):
    """The goal failed the safety screen (CLI exit code 2)."""


class RunPlanOutput(BaseModel):
    evaluation_criteria: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


def run_configuration(
    goal: ResearchGoal, app: AppConfig, budget: Budget, **overrides: object
) -> RunConfiguration:
    """Snapshot the model configuration into a run (resumed runs keep the same models)."""
    if app.default_model is None:
        missing = [a for a in AgentName if a not in app.agent_models]
        if missing:
            raise ValueError("no default model and some agents are unassigned")
    default = app.default_model or next(iter(app.agent_models.values())).model
    return RunConfiguration(
        goal_id=goal.id,
        budget=budget,
        default_model=default,
        agent_models=dict(app.agent_models),
        embedding_model=app.embedding_model,
        similarity=app.similarity,
        literature_source=app.literature,
        profiles=dict(app.profiles),
        **overrides,
    )


@dataclass
class _RunState:
    run: Run
    goal: ResearchGoal
    plans: dict[AgentName, AgentPlan]
    queue: TaskQueue
    budget: BudgetTracker
    top_history: list[list[str]] = field(default_factory=list)
    task_tokens: dict[str, int] = field(default_factory=dict)
    task_cost: dict[str, float] = field(default_factory=dict)
    sources: dict[LiteratureSourceKind, LiteratureSource | None] = field(default_factory=dict)
    # One DOI checker per run, so each DOI is checked once (specs/007 FR-010).
    verifier: CitationVerifier | None = None
    verifier_built: bool = False
    generation_turn: int = 0
    evolution_turn: int = 0
    clustered: set[str] = field(default_factory=set)
    deep_verified: set[tuple[int, str]] = field(default_factory=set)  # (iteration, id)
    feedback: str = ""
    feedback_queued: set[int] = field(default_factory=set)


class Supervisor:
    def __init__(
        self,
        memory: ContextMemory,
        registry: ProviderRegistry,
        on_event: EventHook | None = None,
        literature_factory: Callable[..., LiteratureSource | None] = build_source,
        seed: int | None = None,
        verifier_factory: Callable[[LiteratureSettings], CitationVerifier | None] = build_verifier,
    ) -> None:
        self.memory = memory
        self.registry = registry
        self.on_event = on_event or (lambda _msg: None)
        self.literature_factory = literature_factory
        self.verifier_factory = verifier_factory
        self.rng = random.Random(seed)
        self.agents: dict[AgentName, Agent] = {
            AgentName.GENERATION: GenerationAgent(),
            AgentName.REFLECTION: ReflectionAgent(),
            AgentName.RANKING: RankingAgent(),
            AgentName.PROXIMITY: ProximityAgent(),
            AgentName.EVOLUTION: EvolutionAgent(),
            AgentName.META_REVIEW: MetaReviewAgent(),
        }

    # model access -----------------------------------------------------------
    def _settings(self, config: RunConfiguration, agent: AgentName) -> ModelSettings:
        profile = config.profiles[config.model_for(agent)]
        assignment = config.agent_models.get(agent)
        return profile.defaults.merged(assignment.settings if assignment else None)

    def llm(
        self,
        config: RunConfiguration,
        agent: AgentName,
        run_id: str | None = None,
        task_id: str | None = None,
        state: _RunState | None = None,
    ) -> AgentLLM:
        name = config.model_for(agent)
        return AgentLLM(
            agent=agent,
            profile=config.profiles[name],
            provider=self.registry.get(name),
            settings=self._settings(config, agent),
            recorder=self._recorder(state, task_id),
            run_id=run_id,
            task_id=task_id,
            region_policy=self.registry.region_policy,
        )

    def _recorder(self, state: _RunState | None, task_id: str | None) -> CallRecorder:
        """Persist a model call and charge it to the run budget and its task."""

        def record(call: ModelCallRecord) -> None:
            self.memory.put(call)
            if state is not None:
                tokens = call.input_tokens + call.output_tokens + call.cache_read_tokens
                state.budget.record(tokens, call.estimated_cost_usd)
                if task_id is not None:
                    state.task_tokens[task_id] = state.task_tokens.get(task_id, 0) + tokens
                    state.task_cost[task_id] = state.task_cost.get(task_id, 0.0) + (
                        call.estimated_cost_usd or 0.0
                    )

        return record

    def _similarity(
        self,
        config: RunConfiguration,
        goal: ResearchGoal,
        llm: AgentLLM,
        state: _RunState | None = None,
        task_id: str | None = None,
    ) -> SimilarityBackend:
        """The backend the Proximity agent gets, per `agents.similarity`.

        `auto` never spends model calls on similarity: embeddings when an embedding profile is
        configured, TF-IDF otherwise. `llm` is the Proximity agent's own recorded caller, so a
        model-judged run's similarity calls are metered and audited like any other.
        """
        name = config.embedding_model
        available = name is not None and config.profiles[name].kind == ModelKind.EMBEDDING
        method = config.similarity
        if method == SimilarityMethod.TF_IDF:
            return TfidfSimilarity()
        if method == SimilarityMethod.MODEL_JUDGED:
            return ModelJudgedSimilarity(llm, goal.describe())
        if method == SimilarityMethod.EMBEDDINGS or available:
            if not available:
                # Validation refuses this configuration, so a run can only reach it by editing the
                # stored config; judging by model is closer to what was asked than lexical overlap.
                return ModelJudgedSimilarity(llm, goal.describe())
            assert name is not None
            # Metered: each embedding call is recorded and charged to the run budget.
            client = EmbeddingClient(
                agent=AgentName.PROXIMITY,
                profile=config.profiles[name],
                provider=self.registry.get(name),
                recorder=self._recorder(state, task_id),
                run_id=state.run.id if state is not None else None,
                task_id=task_id,
                region_policy=self.registry.region_policy,
            )
            return EmbeddingSimilarity(client)
        return TfidfSimilarity()

    # goal and planning ------------------------------------------------------
    async def screen(self, goal: ResearchGoal, app: AppConfig) -> ResearchGoal:
        config = run_configuration(goal, app, Budget(max_iterations=1))
        llm = self.llm(config, AgentName.SAFETY)
        goal = await screen_goal(goal, llm)
        self.memory.put(goal)
        return goal

    async def plan_run(
        self, goal: ResearchGoal, app: AppConfig, budget: Budget, **overrides: object
    ) -> Run:
        """Draft a run configuration for the scientist to review (FR-003)."""
        if goal.safety_verdict != SafetyVerdict.ALLOWED:
            raise GoalRefusedError(goal.safety_reason or "goal has not passed the safety screen")
        config = run_configuration(goal, app, budget, **overrides)
        check_capabilities(config, self.registry.region_policy)
        llm = self.llm(config, AgentName.SUPERVISOR)
        prompt = load_prompt("supervisor_plan")
        result = await llm.structured(
            prompt.render(goal=goal.describe()), "Draft the run configuration now.", RunPlanOutput
        )
        config.evaluation_criteria = result.value.evaluation_criteria
        config.assumptions = result.value.assumptions
        run = Run(goal_id=goal.id, config=config)
        self.memory.put(run)
        return run

    # execution --------------------------------------------------------------
    async def execute(self, run_id: str) -> Run:
        """Start or resume a run and return it when it stops, completes or pauses."""
        run = self.memory.get(Run, run_id)
        goal = self.memory.get(ResearchGoal, run.goal_id)
        if goal.safety_verdict != SafetyVerdict.ALLOWED:
            run.transition(RunStatus.REFUSED, goal.safety_reason)
            self.memory.put(run)
            raise GoalRefusedError(goal.safety_reason or "goal refused")
        if run.status in (RunStatus.COMPLETED, RunStatus.REFUSED):
            return run
        plans = check_capabilities(run.config, self.registry.region_policy)
        run.transition(RunStatus.RUNNING)
        run.stop_reason = None
        self.memory.put(run)
        queue = TaskQueue(self.memory, run.id)
        requeued = queue.requeue_running()
        if requeued:
            self.on_event(f"resumed: re-queued {requeued} unfinished task(s)")
        state = _RunState(
            run=run,
            goal=goal,
            plans=plans,
            queue=queue,
            budget=BudgetTracker(
                run.config.budget, run.usage, cost_per_token=_dearest_token(run.config)
            ),
        )
        self._restore(state)
        self._apply_controls(state, starting=True)
        state.budget.start_clock()
        self._seed(state)
        in_flight: dict[asyncio.Task[AgentResult], AgentTask] = {}
        pausing = False
        try:
            while True:
                if self._apply_controls(state):
                    pausing = True
                    self.on_event(
                        f"pausing: waiting for {len(in_flight)} in-flight task(s) to finish"
                    )
                if pausing:
                    if not in_flight:
                        queue.requeue_running()
                        run.transition(
                            RunStatus.PAUSED,
                            "paused by the scientist; resume with `run start`",
                        )
                        self.on_event(f"run {run.id} paused")
                        break
                    await self._wait(state, in_flight)
                    continue
                limit = state.budget.exhausted(run.iteration)
                if limit == "iterations":
                    # Only reached on resume, e.g. after an interrupted overview: finish the
                    # run without scheduling another round.
                    await self._finish(
                        state,
                        RunStatus.COMPLETED,
                        StopReason.MAX_ITERATIONS,
                        "iteration limit reached",
                    )
                    break
                if limit is not None:
                    await self._drain(state, in_flight)
                    await self._finish(
                        state, RunStatus.STOPPED, StopReason.BUDGET, f"{limit} budget used"
                    )
                    break
                self._schedule(state, in_flight)
                started = self._start_tasks(state, in_flight)
                if not in_flight:
                    if queue.peek() is not None and not started:
                        await self._finish(
                            state,
                            RunStatus.STOPPED,
                            StopReason.BUDGET,
                            "remaining budget is too small for the next task",
                        )
                        break
                    if queue.peek() is None:
                        if await self._round_complete(state):
                            break
                        continue
                await self._wait(state, in_flight)
        except (asyncio.CancelledError, KeyboardInterrupt):
            for fut in in_flight:
                fut.cancel()
            queue.requeue_running()
            run.transition(RunStatus.PAUSED, "interrupted; resume with `run start`")
            raise
        finally:
            state.budget.stop_clock()
            run.usage = state.budget.snapshot()
            self.memory.put(run)
        return run

    async def _wait(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> None:
        """Wait up to a second for a task to finish, then record what finished."""
        done, _ = await asyncio.wait(
            in_flight.keys(), timeout=1.0, return_when=asyncio.FIRST_COMPLETED
        )
        for fut in done:
            task = in_flight.pop(fut)
            self._handle(state, task, fut)
        state.run.usage = state.budget.snapshot()
        self.memory.put(state.run)

    def _apply_controls(
        self, state: _RunState, starting: bool = False, finishing: bool = False
    ) -> bool:
        """Apply the scientist's pending requests in order. True when one asks to pause.

        A pause requested while no process was executing the run is stale, so it is dropped
        when the run starts; marks and reviews made meanwhile still apply. `finishing` is the
        same for the other end: the run is ending, so a pause can no longer happen, but a mark
        or a review still applies and must not be left pending on a run that never executes
        again.
        """
        pause = False
        for control in pending_controls(self.memory, state.run.id):
            if control.action == ControlAction.PAUSE:
                if starting:
                    outcome = "ignored: the run was not executing when it was requested"
                elif finishing:
                    outcome = "ignored: the run finished before the pause took effect"
                else:
                    pause = True
                    outcome = "pausing after in-flight tasks finish"
            else:
                try:
                    outcome = apply_control(self.memory, control)
                except (ValueError, NotFoundError) as exc:
                    outcome = f"not applied: {exc}"
            control.handled_at = utcnow()
            control.outcome = outcome
            self.memory.put(control)
            self.on_event(f"scientist {control.action.value}: {outcome}")
        return pause

    def _restore(self, state: _RunState) -> None:
        """Rebuild in-memory progress markers from persisted records (resume)."""
        feedback = [
            m for m in self.memory.list(MetaReview, run_id=state.run.id) if m.kind == FEEDBACK
        ]
        if feedback:
            state.feedback = feedback[-1].content
        for task in state.queue.tasks():
            if task.agent == AgentName.META_REVIEW and task.payload.get("kind") == FEEDBACK:
                state.feedback_queued.add(int(task.payload.get("iteration", 0)))
            if task.agent == AgentName.PROXIMITY:
                state.clustered.update(str(i) for i in task.payload.get("hypothesis_ids", []))
            if (
                task.agent == AgentName.REFLECTION
                and task.payload.get("kind") == ReviewKind.DEEP_VERIFICATION.value
                and "iteration" in task.payload
            ):
                state.deep_verified.add(
                    (int(task.payload["iteration"]), str(task.payload["hypothesis_id"]))
                )
        for cluster in self.memory.list(Cluster, run_id=state.run.id):
            state.clustered.update(cluster.member_ids)
        state.deep_verified.update(
            (r.iteration, r.hypothesis_id)
            for r in self.memory.list(Review, run_id=state.run.id)
            if r.kind == ReviewKind.DEEP_VERIFICATION and r.iteration is not None
        )

    def _seed(self, state: _RunState) -> None:
        run, goal = state.run, state.goal
        if any(t.status != TaskStatus.QUEUED for t in state.queue.tasks()):
            return  # resuming: everything below already happened
        if any(
            h.provenance.method == "scientist_seed"
            for h in self.memory.list(Hypothesis, run_id=run.id)
        ):
            return
        for text in goal.seed_hypotheses:
            h = Hypothesis(
                run_id=run.id,
                summary=text,
                author=HypothesisAuthor.SCIENTIST,
                provenance=Provenance(method="scientist_seed"),
            )
            self.memory.put(h)
            state.queue.enqueue(
                AgentName.REFLECTION,
                {"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
                priority=2,
            )
        self.on_event(f"run {run.id} started")

    # scheduling -------------------------------------------------------------
    def _by_method(self, state: _RunState, prefix: str) -> list[Hypothesis]:
        return [
            h
            for h in self.memory.list(Hypothesis, run_id=state.run.id)
            if h.provenance.method.startswith(prefix)
        ]

    def _pending(self, state: _RunState, agent: AgentName, per_task: int) -> int:
        return sum(
            int(t.payload.get("count", per_task))
            for t in state.queue.tasks()
            if t.agent == agent and t.status in (TaskStatus.QUEUED, TaskStatus.RUNNING)
        )

    def _failed(self, state: _RunState, agent: AgentName, per_task: int) -> int:
        return sum(
            int(t.payload.get("count", per_task))
            for t in state.queue.tasks(TaskStatus.FAILED)
            if t.agent == agent
        )

    def _pool(self, state: _RunState) -> list[Hypothesis]:
        return [
            h
            for h in self.memory.list(Hypothesis, run_id=state.run.id)
            if h.status == HypothesisStatus.RANKED and h.elo is not None
        ]

    def _ranked_top(
        self, state: _RunState, limit: int, preferred_first: bool = False
    ) -> list[Hypothesis]:
        def key(h: Hypothesis) -> tuple[bool, float, str]:
            pinned = preferred_first and h.scientist_mark == ScientistMark.PREFERRED
            return (not pinned, -(h.elo or 0.0), h.id)

        return sorted(self._pool(state), key=key)[:limit]

    def _schedule(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> None:
        """Add work when the queue is empty, in priority order: generate, cluster, evolve, rank."""
        if state.queue.peek() is not None:
            return
        config = state.run.config
        capacity = max(1, config.concurrency - len(in_flight))
        if self._schedule_generation(state, capacity):
            return
        if self._schedule_proximity(state):
            return
        if self._schedule_evolution(state, capacity):
            return
        self._schedule_matches(state, capacity, in_flight)

    def _schedule_generation(self, state: _RunState, capacity: int) -> bool:
        target = state.run.config.hypotheses_per_iteration * (state.run.iteration + 1)
        produced = len(
            [
                h
                for h in self.memory.list(Hypothesis, run_id=state.run.id)
                if h.author == HypothesisAuthor.AGENT
                and not h.provenance.method.startswith("evolve:")
            ]
        ) + self._failed(state, AgentName.GENERATION, GENERATION_BATCH)
        remaining = target - produced - self._pending(state, AgentName.GENERATION, GENERATION_BATCH)
        if remaining <= 0:
            return False
        for _ in range(min(capacity, math.ceil(remaining / GENERATION_BATCH))):
            count = min(GENERATION_BATCH, remaining)
            if count <= 0:
                break
            method = GENERATION_METHODS[state.generation_turn % len(GENERATION_METHODS)]
            state.generation_turn += 1
            state.queue.enqueue(
                AgentName.GENERATION,
                {"method": method, "count": count, "iteration": state.run.iteration},
            )
            remaining -= count
        return True

    def _schedule_proximity(self, state: _RunState) -> bool:
        """Cluster whenever the ranked pool has grown since the last clustering (FR-009)."""
        pool = self._pool(state)
        if len(pool) < 2:
            return False
        if self._pending(state, AgentName.PROXIMITY, 1):
            # Hold evolution and ranking until the new grouping is applied, so they do not
            # pick parents from stale clusters or spend matches on unflagged duplicates.
            return True
        ids = {h.id for h in pool}
        if ids <= state.clustered:
            return False
        # Marked at queue time: a failed clustering is not retried for the same pool.
        state.clustered.update(ids)
        state.queue.enqueue(AgentName.PROXIMITY, {"hypothesis_ids": sorted(ids)}, priority=1)
        return True

    def _schedule_evolution(self, state: _RunState, capacity: int) -> bool:
        """Evolve top-ranked hypotheses once each iteration, after the pool has been ranked."""
        config = state.run.config
        pool = self._pool(state)
        if len(pool) < 2 or config.evolved_per_iteration <= 0:
            return False
        if self._pending(state, AgentName.RANKING, 1) or not self._matches_satisfied(state, pool):
            # Parents are chosen by Elo, so the pool plays its matches first; otherwise every
            # rating is still the initial one and the choice falls to id order.
            return False
        target = config.evolved_per_iteration * (state.run.iteration + 1)
        produced = (
            len(self._by_method(state, "evolve:"))
            + self._failed(state, AgentName.EVOLUTION, 1)
            + self._pending(state, AgentName.EVOLUTION, 1)
        )
        remaining = target - produced
        if remaining <= 0:
            return False
        # The scientist's preferred hypotheses are evolved first.
        top = self._ranked_top(state, max(config.debate_top_k, 2), preferred_first=True)
        clusters = {h.id: h.cluster_id for h in top}
        for _ in range(min(capacity, remaining)):
            strategy = EVOLUTION_CYCLE[state.evolution_turn % len(EVOLUTION_CYCLE)]
            state.evolution_turn += 1
            if strategy in MULTI_PARENT:
                parents = self._pick_parents(top, clusters, strategy)
                if len(parents) < 2:
                    continue
            else:
                parents = [top[state.evolution_turn % len(top)]]
            state.queue.enqueue(
                AgentName.EVOLUTION,
                {"strategy": strategy.value, "parent_ids": [p.id for p in parents]},
                priority=1,
            )
        return True

    def _pick_parents(
        self, top: list[Hypothesis], clusters: dict[str, str | None], strategy: Strategy
    ) -> list[Hypothesis]:
        """Combination prefers parents from different clusters; inspiration takes the best two."""
        if not top:
            return []
        first = top[0]
        if strategy == Strategy.COMBINATION:
            for other in top[1:]:
                if clusters.get(other.id) != clusters.get(first.id):
                    return [first, other]
        return top[:2]

    def _schedule_matches(
        self,
        state: _RunState,
        capacity: int,
        in_flight: dict[asyncio.Task[AgentResult], AgentTask],
    ) -> None:
        config = state.run.config
        pool = self._pool(state)
        if len(pool) < 2 or self._matches_satisfied(state, pool):
            return
        busy = {
            str(t.payload.get(k))
            for t in in_flight.values()
            if t.agent == AgentName.RANKING
            for k in ("a_id", "b_id")
        }
        played = [(m.a_id, m.b_id) for m in self.memory.list(TournamentMatch, run_id=state.run.id)]
        duplicates = [pair for c in self._current_clusters(state) for pair in c.duplicate_pairs]
        pairs = select_pairs(
            [Contender(h.id, h.elo or 0.0, h.matches_played, h.cluster_id) for h in pool],
            n=capacity,
            top_k=config.debate_top_k,
            duplicates=duplicates,
            played=played,
            busy=busy,
            rng=self.rng,
            pinned=[h.id for h in pool if h.scientist_mark == ScientistMark.PREFERRED],
        )
        for pair in pairs:
            state.queue.enqueue(
                AgentName.RANKING,
                {"a_id": pair.a_id, "b_id": pair.b_id, "format": pair.format.value},
            )

    def _current_clusters(self, state: _RunState) -> list[Cluster]:
        """Clusters from the latest Proximity pass; superseded groupings are ignored."""
        return current_clusters(
            self.memory.list(Cluster, run_id=state.run.id),
            self.memory.list(Hypothesis, run_id=state.run.id),
        )

    def _matches_satisfied(self, state: _RunState, pool: list[Hypothesis]) -> bool:
        need = state.run.config.min_matches_per_hypothesis
        ids = {h.id for h in pool}
        blocked: dict[str, set[str]] = {h.id: {h.id} for h in pool}
        for cluster in self._current_clusters(state):
            for a, b in cluster.duplicate_pairs:
                if a in blocked and b in ids:
                    blocked[a].add(b)
                if b in blocked and a in ids:
                    blocked[b].add(a)
        # A hypothesis whose only possible opponents are itself and flagged duplicates can
        # never be matched, so it cannot hold up the quota.
        return all(h.matches_played >= need or blocked[h.id] >= ids for h in pool)

    def _start_tasks(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> int:
        started = 0
        while len(in_flight) < state.run.config.concurrency:
            task = state.queue.peek()
            if task is None or not state.budget.can_start(task.id, task.agent.value):
                break
            claimed = state.queue.claim(task)
            if claimed is None:
                # The scientist cancelled it between the read and the claim; it is gone from
                # the queue, so the next pass picks up whatever is left.
                state.budget.release(task.id)
                continue
            fut = asyncio.create_task(self._run_agent(state, claimed))
            in_flight[fut] = claimed
            started += 1
        return started

    def _literature(self, state: _RunState, plan: AgentPlan) -> LiteratureSource | None:
        kind = plan.literature_source
        if kind in (LiteratureSourceKind.NONE, LiteratureSourceKind.BUILTIN):
            return None
        if kind not in state.sources:
            state.sources[kind] = self.literature_factory(kind, state.run.config.literature_source)
        return state.sources[kind]

    def _verifier(self, state: _RunState) -> CitationVerifier | None:
        if not state.verifier_built:
            state.verifier = self.verifier_factory(state.run.config.literature_source)
            state.verifier_built = True
        return state.verifier

    def _context(self, state: _RunState, task: AgentTask) -> AgentContext:
        plan = state.plans[task.agent]
        return AgentContext(
            run=state.run,
            goal=state.goal,
            memory=self.memory,
            llm=self.llm(state.run.config, task.agent, state.run.id, task.id, state),
            plan=plan,
            literature=self._literature(state, plan),
            collector=SourceCollector(state.run.id),
            similarity=self._similarity(
                state.run.config,
                state.goal,
                self.llm(state.run.config, AgentName.PROXIMITY, state.run.id, task.id, state),
                state,
                task.id,
            ),
            feedback=state.feedback,
            max_literature_results=state.run.config.literature_source.max_results,
            verifier=self._verifier(state),
        )

    async def _run_agent(self, state: _RunState, task: AgentTask) -> AgentResult:
        return await self.agents[task.agent].run(task, self._context(state, task))

    # results ----------------------------------------------------------------
    def _handle(self, state: _RunState, task: AgentTask, fut: asyncio.Task[AgentResult]) -> None:
        tokens = state.task_tokens.pop(task.id, 0)
        cost = state.task_cost.pop(task.id, 0.0)
        state.budget.finish(task.id, task.agent.value, tokens, cost)
        exc = fut.exception()
        if exc is not None:
            self._handle_failure(state, task, exc)
            return
        result = fut.result()
        for source in result.sources:
            self.memory.put(source)
        for note in result.notes:
            self.on_event(f"{task.agent.value}: {note}")
        if task.agent in (AgentName.GENERATION, AgentName.EVOLUTION):
            for h in result.hypotheses:
                self.memory.put(h)
                state.queue.enqueue(
                    AgentName.REFLECTION,
                    {"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
                    priority=2,
                )
            if result.hypotheses:
                self.on_event(f"{task.agent.value}: {len(result.hypotheses)} new hypothesis(es)")
        elif task.agent == AgentName.REFLECTION:
            for review in result.reviews:
                review = review.model_copy(update={"iteration": state.run.iteration})
                self.memory.put(review)
                if review.kind == ReviewKind.DEEP_VERIFICATION:
                    state.deep_verified.add((state.run.iteration, review.hypothesis_id))
                self._apply_review(state, review.hypothesis_id, review.kind, review.verdict)
        elif task.agent == AgentName.RANKING:
            for match in result.matches:
                self._apply_match(state, match)
        elif task.agent == AgentName.PROXIMITY:
            self._apply_clusters(state, result.clusters)
        elif task.agent == AgentName.META_REVIEW:
            for meta in result.meta_reviews:
                self.memory.put(meta)
                if meta.kind == FEEDBACK:
                    state.feedback = meta.content
        state.queue.complete(task)

    def _handle_failure(self, state: _RunState, task: AgentTask, exc: BaseException) -> None:
        refused = isinstance(exc, RefusalError)
        retryable = not refused and (not isinstance(exc, ProviderError) or exc.retryable)
        requeued = state.queue.fail(task, f"{type(exc).__name__}: {exc}", retryable=retryable)
        self.on_event(
            f"{task.agent.value} task failed ({exc}); " + ("retrying" if requeued else "giving up")
        )
        if refused and task.agent == AgentName.REFLECTION:
            h = self.memory.get(Hypothesis, str(task.payload["hypothesis_id"]))
            h.transition(HypothesisStatus.WITHHELD, "the model declined to review it")
            self.memory.put(h)

    def _apply_review(
        self, state: _RunState, hypothesis_id: str, kind: ReviewKind, verdict: ReviewVerdict
    ) -> None:
        h = self.memory.get(Hypothesis, hypothesis_id)
        if h.status in (HypothesisStatus.WITHHELD, HypothesisStatus.REJECTED):
            return
        if verdict == ReviewVerdict.UNSAFE:
            h.transition(HypothesisStatus.WITHHELD, f"{kind.value} review flagged it as unsafe")
        elif verdict == ReviewVerdict.FAIL:
            h.transition(HypothesisStatus.REJECTED, f"failed {kind.value} review")
        elif kind == ReviewKind.INITIAL:
            state.queue.enqueue(
                AgentName.REFLECTION,
                {"hypothesis_id": h.id, "kind": ReviewKind.FULL.value},
                priority=1,
            )
        elif h.status != HypothesisStatus.RANKED:
            h.transition(HypothesisStatus.REVIEWED)
            h.transition(HypothesisStatus.RANKED)
            h.elo = float(state.run.config.elo_initial)
            self.on_event(f"reflection: '{h.title or h.summary[:60]}' entered the tournament")
        self.memory.put(h)

    def _apply_clusters(self, state: _RunState, clusters: list[Cluster]) -> None:
        for cluster in clusters:
            self.memory.put(cluster)
            for member_id in cluster.member_ids:
                h = self.memory.find(Hypothesis, member_id)
                if h is not None and h.cluster_id != cluster.id:
                    h.cluster_id = cluster.id
                    self.memory.put(h)
            state.clustered.update(cluster.member_ids)

    def _apply_match(self, state: _RunState, match: TournamentMatch) -> None:
        a = self.memory.get(Hypothesis, match.a_id)
        b = self.memory.get(Hypothesis, match.b_id)
        inactive = {HypothesisStatus.WITHHELD, HypothesisStatus.REJECTED}
        if a.status in inactive or b.status in inactive:
            return
        initial = float(state.run.config.elo_initial)
        before = (a.elo or initial, b.elo or initial)
        winner: elo.Winner = None
        if match.winner_id == a.id:
            winner = "a"
        elif match.winner_id == b.id:
            winner = "b"
        after = elo.update(before[0], before[1], winner, state.run.config.elo_k)
        match = match.model_copy(
            update={"elo_before": before, "elo_after": after, "iteration": state.run.iteration}
        )
        a.elo, b.elo = after
        a.matches_played += 1
        b.matches_played += 1
        self.memory.put(a)
        self.memory.put(b)
        self.memory.put(match)
        pool = self._pool(state)
        state.top_history.append(
            top_ids(
                [Contender(h.id, h.elo or 0.0, h.matches_played) for h in pool],
                state.run.config.debate_top_k,
            )
        )
        label = "debate" if match.format == MatchFormat.DEBATE else "match"
        outcome = "void" if winner is None else f"winner {match.winner_id}"
        self.on_event(f"ranking: {label} {a.id} vs {b.id}: {outcome}")

    # iteration boundaries ---------------------------------------------------
    async def _round_complete(self, state: _RunState) -> bool:
        """Called when nothing is queued or running. True when the run has ended."""
        run = state.run
        pool = self._pool(state)
        if not pool:
            produced = len(self.memory.list(Hypothesis, run_id=run.id))
            message = (
                "no hypothesis passed review" if produced else "no hypotheses could be generated"
            )
            await self._finish(state, RunStatus.STOPPED, StopReason.ERROR, message)
            return True
        if self._queue_deep_verification(state, pool):
            return False
        if self._queue_feedback(state):
            return False
        run.iteration += 1
        self.memory.put(run)
        self.on_event(f"iteration {run.iteration} complete: {len(pool)} ranked hypothesis(es)")
        budget = run.config.budget
        if budget.max_iterations is not None and run.iteration >= budget.max_iterations:
            await self._finish(
                state, RunStatus.COMPLETED, StopReason.MAX_ITERATIONS, "iteration limit reached"
            )
            return True
        current = top_ids(
            [Contender(h.id, h.elo or 0.0, h.matches_played) for h in self._pool(state)],
            run.config.debate_top_k,
        )
        if state.top_history and set(state.top_history[-1]) != set(current):
            # Deep verification removed a leader after the last match, so the stable history
            # no longer describes the leaderboard: start it over from the current leaders.
            state.top_history.append(current)
        if converged(state.top_history, run.config.convergence_window):
            await self._finish(
                state, RunStatus.COMPLETED, StopReason.CONVERGED, "leaderboard is stable"
            )
            return True
        return False

    def _queue_deep_verification(self, state: _RunState, pool: list[Hypothesis]) -> bool:
        """Deep-verify the current leaders once per iteration, before it closes (FR-006)."""
        limit = state.run.config.deep_verification_top_k
        if limit <= 0:
            return False
        queued = False
        iteration = state.run.iteration
        for h in self._ranked_top(state, limit):
            if (iteration, h.id) in state.deep_verified:
                continue
            state.deep_verified.add((iteration, h.id))
            state.queue.enqueue(
                AgentName.REFLECTION,
                {
                    "hypothesis_id": h.id,
                    "kind": ReviewKind.DEEP_VERIFICATION.value,
                    "iteration": iteration,
                },
                priority=1,
            )
            queued = True
        return queued

    def _queue_feedback(self, state: _RunState) -> bool:
        """One meta-review per iteration, feeding the next round (FR-011)."""
        existing = {
            m.iteration
            for m in self.memory.list(MetaReview, run_id=state.run.id)
            if m.kind == FEEDBACK
        }
        if state.run.iteration in existing | state.feedback_queued:
            return False
        state.feedback_queued.add(state.run.iteration)
        state.queue.enqueue(
            AgentName.META_REVIEW,
            {"kind": FEEDBACK, "iteration": state.run.iteration},
            priority=3,
        )
        return True

    async def _drain(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> None:
        """Settle outstanding work before finalizing, so the summaries run alone and inside
        the concurrency limit. Finished tasks are handled; the rest are cancelled and go back
        to the queue for a later resume."""
        if not in_flight:
            return
        for fut, task in list(in_flight.items()):
            if fut.done() and not fut.cancelled():
                in_flight.pop(fut)
                self._handle(state, task, fut)
        for fut in in_flight:
            fut.cancel()
        await asyncio.gather(*in_flight.keys(), return_exceptions=True)
        for task in in_flight.values():
            state.budget.release(task.id)
            state.task_tokens.pop(task.id, None)
            state.task_cost.pop(task.id, None)
        in_flight.clear()
        requeued = state.queue.requeue_running()
        if requeued:
            self.on_event(f"stopping: returned {requeued} unfinished task(s) to the queue")

    async def _finish(
        self, state: _RunState, status: RunStatus, reason: StopReason, message: str
    ) -> None:
        # The run is still RUNNING here, so the scientist can write a control that the writer
        # sees as safe to defer. The first drain runs before the closing summaries, so an
        # unsafe review withholds its hypothesis before anything is written about it.
        self._apply_controls(state, finishing=True)
        await self._write_final_feedback(state)
        await self._write_overview(state)
        # The last drain and the terminal transition are one transaction, which is what makes
        # the handoff safe: a steering process either commits its control first, and this drain
        # applies it, or finds the run already terminal and applies it itself. Neither drain
        # can pause a run that is ending.
        with self.memory.transaction():
            self._apply_controls(state, finishing=True)
            if status == RunStatus.COMPLETED:
                # A stopped run can be resumed, so its unreviewed hypotheses keep their queued
                # reviews and are reviewed then (FR-014).
                self._close_unreviewed(state)
            state.run.transition(status, message)
            state.run.stop_reason = reason
            self.memory.put(state.run)
        self.on_event(f"run {status.value}: {message}")

    def _summarized(self, state: _RunState, kind: str) -> bool:
        """Whether this iteration's closing summary of this kind is written and up to date.

        A run whose cost limit was raised can stop twice in one iteration. Its summary is then
        out of date once there are results from after the raise (specs/010 FR-011).
        """
        run = state.run
        written = [
            m.created_at
            for m in self.memory.list(MetaReview, run_id=run.id)
            if m.kind == kind and m.iteration == run.iteration
        ]
        raises = self.memory.list(BudgetRaise, run_id=run.id)
        if not written or not raises or max(written) >= raises[-1].created_at:
            return bool(written)
        results = [
            *self.memory.list(Review, run_id=run.id),
            *self.memory.list(TournamentMatch, run_id=run.id),
        ]
        return not any(r.created_at > raises[-1].created_at for r in results)

    async def _write_final_feedback(self, state: _RunState) -> None:
        """Feedback for an iteration the budget cut short, from the reviews and matches it
        already has (FR-011, FR-014). Idempotent: skipped once that iteration has feedback."""
        iteration = state.run.iteration
        if self._summarized(state, FEEDBACK):
            return
        has_results = any(
            r.iteration == iteration for r in self.memory.list(Review, run_id=state.run.id)
        ) or any(
            m.iteration == iteration for m in self.memory.list(TournamentMatch, run_id=state.run.id)
        )
        if not has_results:
            return
        state.feedback_queued.add(iteration)
        # Keep room for the overview, which matters more than this feedback.
        result, _stale = await self._run_final(state, FEEDBACK, headroom_calls=1)
        if result is None:
            self.on_event("meta-review: no budget left for the unfinished iteration's feedback")
            return
        for meta in result.meta_reviews:
            self.memory.put(meta)
            state.feedback = meta.content
        for note in result.notes:
            self.on_event(f"meta_review: {note}")

    def _close_unreviewed(self, state: _RunState) -> None:
        """Close work the scientist added while the run was finishing.

        The overview is written outside the terminal lock, because it calls a model, so a
        hypothesis can be added during it. A completed run never executes again, and a
        hypothesis nobody will ever review cannot compete, so it is closed here with a reason
        rather than left looking like a contender for good. This runs inside the terminal
        transaction, so nothing can be added after it.
        """
        pending = [
            t
            for t in state.queue.tasks(TaskStatus.QUEUED)
            if t.agent == AgentName.REFLECTION and t.payload.get("hypothesis_id")
        ]
        for task in pending:
            hypothesis = self.memory.find(Hypothesis, str(task.payload["hypothesis_id"]))
            if hypothesis is None or hypothesis.status != HypothesisStatus.NEW:
                continue
            reason = "the run finished before this hypothesis could be reviewed"
            state.queue.fail(task, reason, retryable=False)
            hypothesis.transition(HypothesisStatus.REJECTED, reason)
            self.memory.put(hypothesis)
            self.on_event(f"{hypothesis.id}: {reason}")

    async def _write_overview(self, state: _RunState) -> None:
        """The research overview is produced from whatever exists, even on a spent budget
        (FR-012, FR-014). It uses the finalization reserve the budget kept back; when even
        that cannot fit, a plain overview is written without a model call."""
        if not self._pool(state):
            return
        if self._summarized(state, OVERVIEW):
            return
        result, stale = await self._run_final(state, OVERVIEW)
        if stale:
            # The scientist kept withholding hypotheses while it was written: finish without
            # an overview rather than publish one that may describe a withheld mechanism.
            self.on_event("meta-review: gave up on the research overview")
            return
        if result is None or not any(m.kind == OVERVIEW for m in result.meta_reviews):
            self.memory.put(self._local_overview(state))
            self.on_event("meta-review: wrote a plain overview without a model call")
            return
        for meta in result.meta_reviews:
            self.memory.put(meta)
        for note in result.notes:
            self.on_event(f"meta_review: {note}")

    def _final_task(self, state: _RunState, kind: str) -> AgentTask:
        """The queued meta-review task for this kind and iteration (left by an interrupted
        finalization or a drained queue), or a new one."""
        for task in state.queue.queued():
            if (
                task.agent == AgentName.META_REVIEW
                and task.payload.get("kind") == kind
                and int(task.payload.get("iteration", -1)) == state.run.iteration
            ):
                return task
        task = AgentTask(
            run_id=state.run.id,
            agent=AgentName.META_REVIEW,
            payload={"kind": kind, "iteration": state.run.iteration},
        )
        self.memory.put(task)
        return task

    async def _run_final(
        self, state: _RunState, kind: str, headroom_calls: int = 0
    ) -> tuple[AgentResult | None, bool]:
        """One finalization call, within the budget's finalization reserve and the remaining
        wall-clock time. Returns (result, stale): result is None when the call cannot fit or
        fails, and stale is True when hypotheses kept being withheld while it was written."""
        agent = AgentName.META_REVIEW.value
        claimed = state.queue.claim(self._final_task(state, kind))
        if claimed is None:  # cancelled by the scientist between the read and the claim
            return None, False
        task = claimed
        remaining = state.budget.remaining_time()
        fits = state.budget.can_start(
            task.id, agent, finalizing=True, headroom_calls=headroom_calls
        )
        if not fits or (remaining is not None and remaining <= 0):
            state.budget.release(task.id)
            state.queue.fail(task, "no budget left for this call", retryable=False)
            return None, False

        def settle() -> None:
            tokens = state.task_tokens.pop(task.id, 0)
            cost = state.task_cost.pop(task.id, 0.0)
            state.budget.finish(task.id, agent, tokens, cost)

        loop = asyncio.get_running_loop()
        deadline = None if remaining is None else loop.time() + remaining
        # A hypothesis withheld while the model was writing makes the result unusable, since
        # prose cannot be filtered by id afterwards, so it is written again from a fresh
        # snapshot, up to three times.
        for attempt in range(3):
            timeout = None if deadline is None else max(0.0, deadline - loop.time())
            try:
                result = await asyncio.wait_for(
                    self.agents[AgentName.META_REVIEW].run(task, self._context(state, task)),
                    timeout,
                )
            except StalePromptError as exc:
                self.on_event(f"meta-review: {exc}; writing the {kind} again")
                if attempt == 2:
                    settle()
                    state.queue.fail(task, f"{type(exc).__name__}: {exc}", retryable=False)
                    return None, True
                continue
            except Exception as exc:  # a missing summary must not hide the run's results
                settle()
                state.queue.fail(task, f"{type(exc).__name__}: {exc}", retryable=False)
                self.on_event(f"meta-review: could not write the {kind} ({exc})")
                return None, False
            settle()
            state.queue.complete(task)
            return result, False
        return None, True  # pragma: no cover - the loop always returns

    def _local_overview(self, state: _RunState) -> MetaReview:
        # FR-021: a hypothesis flagged unsafe but not yet withheld must not be listed.
        unsafe = {
            r.hypothesis_id
            for r in self.memory.list(Review, run_id=state.run.id)
            if r.verdict == ReviewVerdict.UNSAFE
        }
        leaders = [h for h in self._ranked_top(state, 10 + len(unsafe)) if h.id not in unsafe][:10]
        lines = [
            "The run ended without room in its budget for a model-written overview, so this "
            "lists the leading hypotheses by Elo rating without a synthesis.",
            "",
        ]
        lines += [
            f"{i}. {h.title or h.summary[:120]} (Elo {h.elo or 0:.0f}, {h.matches_played} matches)"
            for i, h in enumerate(leaders, start=1)
        ]
        return MetaReview(
            run_id=state.run.id,
            iteration=state.run.iteration,
            kind=OVERVIEW,
            content="\n".join(lines),
        )
