"""Supervisor: plans a run and drives agents through the task queue (FR-003, FR-013-FR-015)."""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from co_scientist.agents.base import Agent, AgentContext, AgentResult, load_prompt
from co_scientist.agents.generation import GenerationAgent
from co_scientist.agents.ranking import RankingAgent
from co_scientist.agents.reflection import ReflectionAgent
from co_scientist.config import AppConfig
from co_scientist.literature import SourceCollector, build_source
from co_scientist.memory.store import ContextMemory
from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
)
from co_scientist.models.model_config import ModelSettings
from co_scientist.models.review import ReviewKind, ReviewVerdict
from co_scientist.models.run import (
    Budget,
    LiteratureSourceKind,
    Run,
    RunConfiguration,
    RunStatus,
    StopReason,
)
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, TaskStatus
from co_scientist.models.tournament import MatchFormat, TournamentMatch
from co_scientist.providers.base import LiteratureSource, ProviderError, RefusalError
from co_scientist.providers.registry import (
    AgentLLM,
    AgentPlan,
    ProviderRegistry,
    check_capabilities,
)
from co_scientist.ranking import elo
from co_scientist.ranking.pairing import Contender, converged, select_pairs, top_ids
from co_scientist.supervisor.budget import BudgetTracker
from co_scientist.supervisor.safety import screen_goal
from co_scientist.supervisor.task_queue import TaskQueue

GENERATION_BATCH = 3
GENERATION_METHODS = ("literature_exploration", "debate")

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
    generation_turn: int = 0


class Supervisor:
    def __init__(
        self,
        memory: ContextMemory,
        registry: ProviderRegistry,
        on_event: EventHook | None = None,
        literature_factory: Callable[..., LiteratureSource | None] = build_source,
        seed: int | None = None,
    ) -> None:
        self.memory = memory
        self.registry = registry
        self.on_event = on_event or (lambda _msg: None)
        self.literature_factory = literature_factory
        self.rng = random.Random(seed)
        self.agents: dict[AgentName, Agent] = {
            AgentName.GENERATION: GenerationAgent(),
            AgentName.REFLECTION: ReflectionAgent(),
            AgentName.RANKING: RankingAgent(),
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
        profile = config.profiles[name]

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

        return AgentLLM(
            agent=agent,
            profile=profile,
            provider=self.registry.get(name),
            settings=self._settings(config, agent),
            recorder=record,
            run_id=run_id,
            task_id=task_id,
        )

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
        check_capabilities(config)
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
        plans = check_capabilities(run.config)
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
            budget=BudgetTracker(run.config.budget, run.usage),
        )
        state.budget.start_clock()
        self._seed(state)
        in_flight: dict[asyncio.Task[AgentResult], AgentTask] = {}
        try:
            while True:
                limit = state.budget.exhausted(run.iteration)
                if limit is not None and limit != "iterations":
                    self._finish(
                        state, RunStatus.STOPPED, StopReason.BUDGET, f"{limit} budget used"
                    )
                    break
                self._schedule(state, in_flight)
                started = self._start_tasks(state, in_flight)
                if not in_flight:
                    if queue.peek() is not None and not started:
                        self._finish(
                            state,
                            RunStatus.STOPPED,
                            StopReason.BUDGET,
                            "remaining budget is too small for the next task",
                        )
                        break
                    if queue.peek() is None:
                        outcome = self._round_complete(state)
                        if outcome is not None:
                            break
                        continue
                done, _ = await asyncio.wait(
                    in_flight.keys(), timeout=1.0, return_when=asyncio.FIRST_COMPLETED
                )
                for fut in done:
                    task = in_flight.pop(fut)
                    self._handle(state, task, fut)
                run.usage = state.budget.snapshot()
                self.memory.put(run)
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

    def _seed(self, state: _RunState) -> None:
        run, goal = state.run, state.goal
        if self.memory.list(Hypothesis, run_id=run.id) or state.queue.tasks():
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
    def _agent_hypotheses(self, state: _RunState) -> list[Hypothesis]:
        return [
            h
            for h in self.memory.list(Hypothesis, run_id=state.run.id)
            if h.author == HypothesisAuthor.AGENT
        ]

    def _generation_target(self, state: _RunState) -> int:
        return state.run.config.hypotheses_per_iteration * (state.run.iteration + 1)

    def _generation_pending(self, state: _RunState) -> int:
        """Hypotheses still expected from generation tasks that are queued or running."""
        return sum(
            int(t.payload.get("count", GENERATION_BATCH))
            for t in state.queue.tasks()
            if t.agent == AgentName.GENERATION
            and t.status in (TaskStatus.QUEUED, TaskStatus.RUNNING)
        )

    def _generation_failed(self, state: _RunState) -> int:
        return sum(
            int(t.payload.get("count", GENERATION_BATCH))
            for t in state.queue.tasks(TaskStatus.FAILED)
            if t.agent == AgentName.GENERATION
        )

    def _pool(self, state: _RunState) -> list[Hypothesis]:
        return [
            h
            for h in self.memory.list(Hypothesis, run_id=state.run.id)
            if h.status == HypothesisStatus.RANKED and h.elo is not None
        ]

    def _schedule(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> None:
        """Add work when the queue is empty: generation first, then tournament matches."""
        if state.queue.peek() is not None:
            return
        config = state.run.config
        capacity = max(1, config.concurrency - len(in_flight))
        produced = len(self._agent_hypotheses(state)) + self._generation_failed(state)
        remaining = self._generation_target(state) - produced - self._generation_pending(state)
        if remaining > 0:
            batches = min(capacity, math.ceil(remaining / GENERATION_BATCH))
            for _ in range(batches):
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
            return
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
        pairs = select_pairs(
            [Contender(h.id, h.elo or 0.0, h.matches_played, h.cluster_id) for h in pool],
            n=capacity,
            top_k=config.debate_top_k,
            played=played,
            busy=busy,
            rng=self.rng,
        )
        for pair in pairs:
            state.queue.enqueue(
                AgentName.RANKING,
                {"a_id": pair.a_id, "b_id": pair.b_id, "format": pair.format.value},
            )

    def _matches_satisfied(self, state: _RunState, pool: list[Hypothesis]) -> bool:
        need = state.run.config.min_matches_per_hypothesis
        return all(h.matches_played >= need for h in pool)

    def _start_tasks(
        self, state: _RunState, in_flight: dict[asyncio.Task[AgentResult], AgentTask]
    ) -> int:
        started = 0
        while len(in_flight) < state.run.config.concurrency:
            task = state.queue.peek()
            if task is None or not state.budget.can_start(task.id, task.agent.value):
                break
            state.queue.claim(task)
            fut = asyncio.create_task(self._run_agent(state, task))
            in_flight[fut] = task
            started += 1
        return started

    def _literature(self, state: _RunState, plan: AgentPlan) -> LiteratureSource | None:
        kind = plan.literature_source
        if kind in (LiteratureSourceKind.NONE, LiteratureSourceKind.BUILTIN):
            return None
        if kind not in state.sources:
            state.sources[kind] = self.literature_factory(kind, state.run.config.literature_source)
        return state.sources[kind]

    async def _run_agent(self, state: _RunState, task: AgentTask) -> AgentResult:
        agent = self.agents[task.agent]
        plan = state.plans[task.agent]
        ctx = AgentContext(
            run=state.run,
            goal=state.goal,
            memory=self.memory,
            llm=self.llm(state.run.config, task.agent, state.run.id, task.id, state),
            plan=plan,
            literature=self._literature(state, plan),
            collector=SourceCollector(state.run.id),
            max_literature_results=state.run.config.literature_source.max_results,
        )
        return await agent.run(task, ctx)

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
        if task.agent == AgentName.GENERATION:
            for h in result.hypotheses:
                self.memory.put(h)
                state.queue.enqueue(
                    AgentName.REFLECTION,
                    {"hypothesis_id": h.id, "kind": ReviewKind.INITIAL.value},
                    priority=2,
                )
            self.on_event(f"generation: {len(result.hypotheses)} new hypothesis(es)")
        elif task.agent == AgentName.REFLECTION:
            for review in result.reviews:
                self.memory.put(review)
                self._apply_review(state, review.hypothesis_id, review.kind, review.verdict)
        elif task.agent == AgentName.RANKING:
            for match in result.matches:
                self._apply_match(state, match)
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
        else:
            h.transition(HypothesisStatus.REVIEWED)
            h.transition(HypothesisStatus.RANKED)
            h.elo = float(state.run.config.elo_initial)
            self.on_event(f"reflection: '{h.title or h.summary[:60]}' entered the tournament")
        self.memory.put(h)

    def _apply_match(self, state: _RunState, match: TournamentMatch) -> None:
        a = self.memory.get(Hypothesis, match.a_id)
        b = self.memory.get(Hypothesis, match.b_id)
        if HypothesisStatus.WITHHELD in (a.status, b.status):
            return
        initial = float(state.run.config.elo_initial)
        before = (a.elo or initial, b.elo or initial)
        winner: elo.Winner = None
        if match.winner_id == a.id:
            winner = "a"
        elif match.winner_id == b.id:
            winner = "b"
        after = elo.update(before[0], before[1], winner, state.run.config.elo_k)
        match = match.model_copy(update={"elo_before": before, "elo_after": after})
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

    def _round_complete(self, state: _RunState) -> RunStatus | None:
        """Called when nothing is queued or running. Ends the iteration or the run."""
        run = state.run
        pool = self._pool(state)
        if not pool:
            produced = len(self.memory.list(Hypothesis, run_id=run.id))
            message = (
                "no hypothesis passed review" if produced else "no hypotheses could be generated"
            )
            return self._finish(state, RunStatus.STOPPED, StopReason.ERROR, message)
        run.iteration += 1
        self.memory.put(run)
        self.on_event(f"iteration {run.iteration} complete: {len(pool)} ranked hypothesis(es)")
        budget = run.config.budget
        if budget.max_iterations is not None and run.iteration >= budget.max_iterations:
            return self._finish(
                state, RunStatus.COMPLETED, StopReason.MAX_ITERATIONS, "iteration limit reached"
            )
        if converged(state.top_history, run.config.convergence_window):
            return self._finish(
                state, RunStatus.COMPLETED, StopReason.CONVERGED, "leaderboard is stable"
            )
        return None

    def _finish(
        self, state: _RunState, status: RunStatus, reason: StopReason, message: str
    ) -> RunStatus:
        state.run.transition(status, message)
        state.run.stop_reason = reason
        self.memory.put(state.run)
        self.on_event(f"run {status.value}: {message}")
        return status
