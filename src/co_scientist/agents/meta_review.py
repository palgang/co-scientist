"""Meta-review agent: feedback for the other agents, and the final research overview
(FR-011, FR-012)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    ScientistMark,
)
from co_scientist.models.review import Review, Reviewer, ReviewVerdict
from co_scientist.models.telemetry import AgentTask
from co_scientist.models.tournament import Cluster, MetaReview, ResearchDirection, TournamentMatch

FEEDBACK = "feedback"
OVERVIEW = "overview"

MAX_ITEMS = 40


class FeedbackOutput(BaseModel):
    content: str


class DirectionDraft(BaseModel):
    title: str
    summary: str
    hypothesis_ids: list[str] = Field(default_factory=list)
    next_experiments: list[str] = Field(default_factory=list)


class OverviewOutput(BaseModel):
    content: str
    directions: list[DirectionDraft] = Field(default_factory=list)


def _ranked(ctx: AgentContext) -> list[Hypothesis]:
    """Ranked hypotheses, minus any an unsafe review has been written for.

    A hypothesis flagged unsafe is withheld by a control the supervisor applies between loop
    passes, so for a moment it is still ranked. The overview is exported, so it reads the
    reviews rather than trusting the status alone (FR-021).
    """
    unsafe = {
        r.hypothesis_id
        for r in ctx.memory.list(Review, run_id=ctx.run.id)
        if r.verdict == ReviewVerdict.UNSAFE
    }
    ranked = [
        h
        for h in ctx.memory.list(Hypothesis, run_id=ctx.run.id)
        if h.status == HypothesisStatus.RANKED and h.id not in unsafe
    ]
    return sorted(ranked, key=lambda h: (-(h.elo or 0.0), h.id))


def _scientist_input(hyps: list[Hypothesis], reviews: list[Review]) -> str:
    """The scientist's reviews, marks and own hypotheses (User Story 3). Withheld
    hypotheses are already left out by the caller's filters and here (FR-021)."""
    visible = {h.id: h for h in hyps if h.status != HypothesisStatus.WITHHELD}

    def name(h: Hypothesis) -> str:
        return h.title or h.summary[:80]

    lines = [
        f"- Review of [{name(visible[r.hypothesis_id])}] ({r.verdict.value}"
        + (f", scores {r.scores}" if r.scores else "")
        + f"): {r.critique[:800]}"
        for r in reviews
        if r.reviewer == Reviewer.SCIENTIST and r.hypothesis_id in visible
    ]
    lines += [
        f"- Marked {h.scientist_mark.value}: [{name(h)}]"
        for h in visible.values()
        if h.scientist_mark != ScientistMark.NONE
    ]
    lines += [
        f"- Proposed by the scientist: [{name(h)}] ({h.status.value})"
        for h in visible.values()
        if h.author == HypothesisAuthor.SCIENTIST
    ]
    return "\n".join(lines)


class MetaReviewAgent:
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        kind = str(task.payload.get("kind", FEEDBACK))
        iteration = int(task.payload.get("iteration", ctx.run.iteration))
        if kind == FEEDBACK:
            return await self._feedback(task, ctx, iteration)
        if kind == OVERVIEW:
            return await self._overview(task, ctx, iteration)
        raise ValueError(f"unknown meta-review kind {kind!r}")

    async def _feedback(self, task: AgentTask, ctx: AgentContext, iteration: int) -> AgentResult:
        hyps = ctx.memory.list(Hypothesis, run_id=ctx.run.id)
        # FR-021: withheld hypotheses' critiques and debates must not flow into feedback,
        # which is injected into later prompts and exported.
        stored_reviews = ctx.memory.list(Review, run_id=ctx.run.id)
        # A hypothesis an unsafe review has been written for counts as withheld here even before
        # the supervisor applies the withholding: this task may be running in the window between
        # the scientist's write and that control, and an unsafe hypothesis must not slip into
        # feedback through it.
        withheld = {h.id for h in hyps if h.status == HypothesisStatus.WITHHELD}
        withheld |= {r.hypothesis_id for r in stored_reviews if r.verdict == ReviewVerdict.UNSAFE}
        all_reviews = [r for r in stored_reviews if r.hypothesis_id not in withheld]
        # The scientist's reviews get their own section, so agent reviews never crowd them out.
        reviews = [r for r in all_reviews if r.reviewer != Reviewer.SCIENTIST][-MAX_ITEMS:]
        scientist_text = _scientist_input(hyps, all_reviews)
        matches = [
            m
            for m in ctx.memory.list(TournamentMatch, run_id=ctx.run.id)
            if m.a_id not in withheld and m.b_id not in withheld
        ][-MAX_ITEMS:]
        if not reviews and not matches and not scientist_text:
            return AgentResult(notes=["meta-review: nothing to summarize yet"])
        titles = {h.id: (h.title or h.summary[:80]) for h in hyps if h.id not in withheld}
        reviews_text = "\n".join(
            f"- [{titles.get(r.hypothesis_id, r.hypothesis_id)}] {r.kind.value} "
            f"({r.verdict.value}, scores {r.scores}): {r.critique[:500]}"
            for r in reviews
        )
        matches_text = "\n".join(
            f"- {titles.get(m.a_id, m.a_id)} vs {titles.get(m.b_id, m.b_id)} "
            f"({m.format.value}): "
            + ("void" if m.winner_id is None else f"won by {titles.get(m.winner_id, m.winner_id)}")
            + f"\n  {m.transcript[:500]}"
            for m in matches
        )
        prompt = load_prompt("meta_review_feedback")
        result = await ctx.llm.structured(
            prompt.render(
                goal=ctx.goal.describe(),
                criteria=ctx.criteria,
                scientist=scientist_text or "(none)",
                reviews=reviews_text or "(none)",
                matches=matches_text or "(none)",
                feedback=ctx.feedback or "(none)",
            ),
            "Write the feedback now.",
            FeedbackOutput,
        )
        meta = MetaReview(
            run_id=ctx.run.id,
            iteration=iteration,
            kind=FEEDBACK,
            content=result.value.content.strip(),
        )
        return AgentResult(
            meta_reviews=[meta], notes=[f"meta-review: feedback for iteration {iteration}"]
        )

    async def _overview(self, task: AgentTask, ctx: AgentContext, iteration: int) -> AgentResult:
        ranked = _ranked(ctx)
        if not ranked:
            return AgentResult(notes=["meta-review: no ranked hypotheses to summarize"])
        top = ranked[:MAX_ITEMS]
        # FR-021: a cluster label can describe a withheld mechanism, so skip any cluster
        # that still references a withheld member before showing it to the overview model.
        withheld = {
            h.id
            for h in ctx.memory.list(Hypothesis, run_id=ctx.run.id)
            if h.status == HypothesisStatus.WITHHELD
        }
        clusters = [
            c
            for c in ctx.memory.list(Cluster, run_id=ctx.run.id)
            if not any(m in withheld for m in c.member_ids)
        ]
        titles = {h.id: (h.title or h.summary[:80]) for h in ranked}
        clusters_text = (
            "\n".join(
                f"- {c.label or 'unnamed'}: "
                + ", ".join(titles.get(m, m) for m in c.member_ids if m in titles)
                for c in clusters
                if any(m in titles for m in c.member_ids)
            )
            or "(no clusters)"
        )
        hypotheses_text = "\n\n".join(
            f"[{h.id}] elo {h.elo:.0f}, {h.matches_played} matches\n{h.render()}"
            for h in top
            if h.elo is not None
        )
        prompt = load_prompt("meta_review_overview")
        result = await ctx.llm.structured(
            prompt.render(
                goal=ctx.goal.describe(),
                criteria=ctx.criteria,
                clusters=clusters_text,
                hypotheses=hypotheses_text,
                feedback=ctx.feedback or "(none)",
            ),
            "Write the research overview now.",
            OverviewOutput,
        )
        known = {h.id for h in ranked}
        notes: list[str] = []
        directions: list[ResearchDirection] = []
        for draft in result.value.directions:
            kept = [i for i in draft.hypothesis_ids if i in known]
            if len(kept) != len(draft.hypothesis_ids):
                notes.append(f"overview: dropped unknown hypothesis ids from '{draft.title}'")
            directions.append(
                ResearchDirection(
                    title=draft.title,
                    summary=draft.summary,
                    hypothesis_ids=kept,
                    next_experiments=draft.next_experiments,
                )
            )
        meta = MetaReview(
            run_id=ctx.run.id,
            iteration=iteration,
            kind=OVERVIEW,
            content=result.value.content.strip(),
            directions=directions,
        )
        notes.append(f"meta-review: research overview with {len(directions)} direction(s)")
        return AgentResult(meta_reviews=[meta], notes=notes)
