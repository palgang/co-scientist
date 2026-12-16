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
from co_scientist.models.tournament import (
    Cluster,
    MetaReview,
    ResearchDirection,
    TournamentMatch,
    current_clusters,
)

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


class StalePromptError(Exception):
    """A hypothesis was withheld while the model was writing about the run.

    The prompt was built from a snapshot, and prose generated from a stale snapshot cannot be
    filtered afterwards by id. The result is thrown away and the task is retried, which is the
    only way to keep FR-021 without holding a lock across the model call.
    """


def _withheld(ctx: AgentContext, hyps: list[Hypothesis] | None = None) -> set[str]:
    """Every hypothesis this agent must not write about (FR-021).

    A hypothesis flagged unsafe is withheld by a control the supervisor applies between loop
    passes, so for a moment its status still says ranked. The unsafe review is the authority
    here, not the status, and this one set is what every path in this module filters by: the
    leaderboard, the clusters, the scientist's section and the reviews.
    """
    hypotheses = ctx.memory.list(Hypothesis, run_id=ctx.run.id) if hyps is None else hyps
    withheld = {h.id for h in hypotheses if h.status == HypothesisStatus.WITHHELD}
    withheld |= {
        r.hypothesis_id
        for r in ctx.memory.list(Review, run_id=ctx.run.id)
        if r.verdict == ReviewVerdict.UNSAFE
    }
    return withheld


def _check_snapshot(ctx: AgentContext, withheld: set[str]) -> None:
    """Fail if anything was withheld while the model was writing."""
    now = _withheld(ctx)
    if now - withheld:
        raise StalePromptError(
            f"{len(now - withheld)} hypothesis(es) were withheld while this was being written"
        )


def _ranked(ctx: AgentContext, withheld: set[str] | None = None) -> list[Hypothesis]:
    """The leaderboard, minus anything withheld."""
    hyps = ctx.memory.list(Hypothesis, run_id=ctx.run.id)
    hidden = _withheld(ctx, hyps) if withheld is None else withheld
    ranked = [h for h in hyps if h.status == HypothesisStatus.RANKED and h.id not in hidden]
    return sorted(ranked, key=lambda h: (-(h.elo or 0.0), h.id))


def _scientist_input(hyps: list[Hypothesis], reviews: list[Review], withheld: set[str]) -> str:
    """The scientist's reviews, marks and own hypotheses (User Story 3).

    `withheld` carries hypotheses flagged unsafe but not yet withheld, so a marked or
    scientist-authored one cannot reach the prompt through this section (FR-021).
    """
    visible = {h.id: h for h in hyps if h.id not in withheld}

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
        withheld = _withheld(ctx, hyps)
        all_reviews = [r for r in stored_reviews if r.hypothesis_id not in withheld]
        # Only this iteration's agent outcomes: earlier rounds were already summarized, and
        # repeating them would re-raise issues that later hypotheses have addressed. Records
        # without an iteration (older runs) are kept.
        in_round = (iteration, None)
        # The scientist's reviews get their own section, so agent reviews never crowd them out.
        reviews = [
            r for r in all_reviews if r.reviewer != Reviewer.SCIENTIST and r.iteration in in_round
        ][-MAX_ITEMS:]
        scientist_text = _scientist_input(hyps, all_reviews, withheld)
        matches = [
            m
            for m in ctx.memory.list(TournamentMatch, run_id=ctx.run.id)
            if m.a_id not in withheld and m.b_id not in withheld and m.iteration in in_round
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
        _check_snapshot(ctx, withheld)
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
        withheld = _withheld(ctx)
        ranked = _ranked(ctx, withheld)
        if not ranked:
            return AgentResult(notes=["meta-review: no ranked hypotheses to summarize"])
        top = ranked[:MAX_ITEMS]
        # FR-021: a cluster label can describe a withheld mechanism, so skip any cluster
        # that still references a withheld member before showing it to the overview model.
        hyps = ctx.memory.list(Hypothesis, run_id=ctx.run.id)
        clusters = [
            c
            for c in current_clusters(ctx.memory.list(Cluster, run_id=ctx.run.id), hyps)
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
        _check_snapshot(ctx, withheld)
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
