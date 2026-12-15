"""Ranking agent: one tournament match (FR-007, FR-008). Elo updates are applied by the
Supervisor with the pure functions in co_scientist.ranking.elo."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.review import Review
from co_scientist.models.telemetry import AgentTask
from co_scientist.models.tournament import MatchFormat, TournamentMatch


class MatchOutput(BaseModel):
    transcript: str
    winner: Literal["A", "B", "none"]
    rationale: str


def _reviews(ctx: AgentContext, hypothesis_id: str) -> str:
    reviews = [
        r for r in ctx.memory.list(Review, run_id=ctx.run.id) if r.hypothesis_id == hypothesis_id
    ]
    if not reviews:
        return "(no reviews)"
    return "\n".join(
        f"- {r.kind.value} review ({r.verdict.value}; scores {r.scores}): {r.critique[:800]}"
        for r in reviews
    )


class RankingAgent:
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        a = ctx.memory.get(Hypothesis, str(task.payload["a_id"]))
        b = ctx.memory.get(Hypothesis, str(task.payload["b_id"]))
        fmt = MatchFormat(task.payload.get("format", MatchFormat.SINGLE_TURN.value))
        notes: list[str] = []
        if fmt == MatchFormat.DEBATE and not ctx.plan.debate:
            fmt = MatchFormat.SINGLE_TURN
            notes.append("debate downgraded to single-turn: model context too small")
        prompt = load_prompt("ranking_debate" if fmt == MatchFormat.DEBATE else "ranking_single")
        system = prompt.render(
            goal=ctx.goal.describe(),
            criteria=ctx.criteria,
            a=a.render(),
            b=b.render(),
            a_reviews=_reviews(ctx, a.id),
            b_reviews=_reviews(ctx, b.id),
        )
        result = await ctx.llm.structured(system, "Judge the match now.", MatchOutput)
        out = result.value
        winner_id = {"A": a.id, "B": b.id}.get(out.winner)
        ratings = (
            a.elo or float(ctx.run.config.elo_initial),
            b.elo or float(ctx.run.config.elo_initial),
        )
        match = TournamentMatch(
            run_id=ctx.run.id,
            a_id=a.id,
            b_id=b.id,
            format=fmt,
            transcript=f"{out.transcript}\n\nVerdict: {out.rationale}",
            winner_id=winner_id,
            elo_before=ratings,
            elo_after=ratings,  # the Supervisor applies the Elo update
            model=result.model,
        )
        return AgentResult(matches=[match], notes=notes)
