"""Read-only views of a run shared by the CLI's JSON output and the hosted API.

Both surfaces return the same shapes (specs/001 contracts/cli.md, specs/003 contracts/api.md).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from co_scientist import export
from co_scientist.memory.store import ContextMemory
from co_scientist.models.base import AgentName
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.review import Review
from co_scientist.models.run import BudgetRaise, Run
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, SourceRecord, TaskStatus
from co_scientist.models.tournament import TournamentMatch

# The longest failure reason shown, in characters.
MAX_REASON = 300


def budget_view(run: Run) -> list[dict[str, str]]:
    """Each configured limit with what is used and what is left."""
    usage, budget = run.usage, run.config.budget
    rows: list[dict[str, str]] = []

    def add(name: str, used: float, limit: float | None, fmt: str) -> None:
        if limit is None:
            return
        left = max(0.0, limit - used)
        rows.append(
            {
                "limit": name,
                "used": fmt.format(used),
                "left": fmt.format(left),
                "total": fmt.format(limit),
                "fraction_used": f"{min(1.0, used / limit):.2f}" if limit else "1.00",
            }
        )

    add("tokens", usage.tokens, budget.max_tokens, "{:.0f}")
    add("cost (USD)", usage.cost_usd, budget.max_cost_usd, "{:.2f}")
    add("wall clock (s)", usage.elapsed_s, budget.max_wall_clock_s, "{:.0f}")
    add("iterations", run.iteration, budget.max_iterations, "{:.0f}")
    return rows


def ranked(memory: ContextMemory, run_id: str, include_all: bool) -> list[Hypothesis]:
    hyps = memory.list(Hypothesis, run_id=run_id)
    result = sorted(
        (h for h in hyps if h.status == HypothesisStatus.RANKED),
        key=lambda h: (-(h.elo or 0.0), h.id),
    )
    if include_all:
        result += [h for h in hyps if h.status != HypothesisStatus.RANKED]
    return result


def hypothesis_rows(hyps: list[Hypothesis]) -> list[dict[str, Any]]:
    return [
        {
            "rank": i + 1 if h.status == HypothesisStatus.RANKED else None,
            "id": h.id,
            "elo": round(h.elo, 1) if h.elo is not None else None,
            "matches": h.matches_played,
            "status": h.status.value,
            "author": h.author.value,
            "title": h.title,
            "summary": h.summary,
            "status_reason": h.status_reason,
        }
        for i, h in enumerate(hyps)
    ]


@dataclass
class HypothesisDetail:
    hypothesis: Hypothesis
    reviews: list[Review]
    matches: list[TournamentMatch]
    sources: list[SourceRecord]
    elo_history: list[float]

    def payload(self) -> dict[str, Any]:
        return {
            "hypothesis": self.hypothesis.model_dump(mode="json"),
            "reviews": [r.model_dump(mode="json") for r in self.reviews],
            "matches": [m.model_dump(mode="json") for m in self.matches],
            "elo_history": self.elo_history,
            "sources": [s.model_dump(mode="json") for s in self.sources],
        }


def hypothesis_detail(memory: ContextMemory, h: Hypothesis) -> HypothesisDetail:
    reviews = [r for r in memory.list(Review, run_id=h.run_id) if r.hypothesis_id == h.id]
    matches = [m for m in memory.list(TournamentMatch, run_id=h.run_id) if h.id in (m.a_id, m.b_id)]
    sources = [s for s in (memory.find(SourceRecord, sid) for sid in h.citations) if s]
    elo_history = [m.elo_after[0] if m.a_id == h.id else m.elo_after[1] for m in matches]
    return HypothesisDetail(h, reviews, matches, sources, elo_history)


def _failure_reason(error: str | None) -> str:
    """A task's recorded error as one short line that quotes no model output.

    A validation error quotes the output from its second line on, and a refusal can describe what
    was refused. Either could reveal a withheld hypothesis (specs/001 FR-021, FR-027).
    """
    if not error or not error.strip():
        return "no reason recorded"
    if error.startswith("RefusalError:"):
        return "RefusalError: the model declined"
    line = error.strip().splitlines()[0].rstrip(": ")
    return line if len(line) <= MAX_REASON else line[: MAX_REASON - 1] + "…"


def task_failures(tasks: list[AgentTask]) -> list[dict[str, Any]]:
    """Why tasks failed, with how many failed for each agent, kind of work and reason."""
    counts = Counter(
        (t.agent.value, t.payload.get("kind"), _failure_reason(t.error))
        for t in tasks
        if t.status == TaskStatus.FAILED
    )
    return [
        {"agent": agent, "kind": kind, "reason": reason, "count": count}
        for (agent, kind, reason), count in counts.items()
    ]


def status_payload(memory: ContextMemory, run: Run, top: int = 10) -> dict[str, Any]:
    """`co-scientist status --json` for a run."""
    hyps = memory.list(Hypothesis, run_id=run.id)
    leaders = sorted(
        (h for h in hyps if h.status == HypothesisStatus.RANKED),
        key=lambda h: (-(h.elo or 0.0), h.id),
    )[: max(0, top)]
    per_agent: dict[str, dict[str, int]] = {}
    tasks = memory.list(AgentTask, run_id=run.id)
    for task in tasks:
        row = per_agent.setdefault(task.agent.value, {s.value: 0 for s in TaskStatus})
        row[task.status.value] += 1
    calls = memory.list(ModelCallRecord, run_id=run.id)
    return {
        "run": {
            "id": run.id,
            "status": run.status.value,
            "iteration": run.iteration,
            "stop_reason": run.stop_reason.value if run.stop_reason else None,
            "status_message": run.status_message,
        },
        "budget": budget_view(run),
        "budget_raises": [
            {
                "at": r.created_at.isoformat(),
                "previous_usd": r.previous_usd,
                "new_usd": r.new_usd,
                "by": r.by,
            }
            for r in memory.list(BudgetRaise, run_id=run.id)
        ],
        "leaderboard": [
            {
                "rank": i + 1,
                "id": h.id,
                "elo": round(h.elo, 1) if h.elo is not None else None,
                "matches": h.matches_played,
                "author": h.author.value,
                "scientist_mark": h.scientist_mark.value,
                "title": h.title or h.summary[:80],
            }
            for i, h in enumerate(leaders)
        ],
        "hypotheses": {s.value: sum(1 for h in hyps if h.status == s) for s in HypothesisStatus},
        "tasks": per_agent,
        "task_failures": task_failures(tasks),
        "model_calls": {
            "total": len(calls),
            "failed": sum(1 for c in calls if c.error),
            "unknown_cost": run.usage.cost_unknown_calls,
            # Per agent, so that where the calls went is visible: an agent configured to
            # judge similarity with its model, for one, costs more calls than it looks.
            "by_agent": {
                agent.value: n
                for agent in AgentName
                if (n := sum(1 for c in calls if c.agent == agent))
            },
        },
        "non_eu_processing": export.non_eu_processing(calls),
    }
