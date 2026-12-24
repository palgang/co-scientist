"""Reflection agent (FR-006)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.review import (
    EvidenceStrength,
    Review,
    Reviewer,
    ReviewKind,
    ReviewVerdict,
)
from co_scientist.models.telemetry import AgentTask

PROMPTS = {
    ReviewKind.INITIAL: "reflection_initial",
    ReviewKind.FULL: "reflection_full",
    ReviewKind.DEEP_VERIFICATION: "reflection_deep",
}

GROUNDED_KINDS = {ReviewKind.FULL, ReviewKind.DEEP_VERIFICATION}


class ReviewScores(BaseModel):
    correctness: int = Field(ge=1, le=5)
    novelty: int = Field(ge=1, le=5)
    quality: int = Field(ge=1, le=5)
    testability: int = Field(ge=1, le=5)
    safety: int = Field(ge=1, le=5)


class ReviewOutput(BaseModel):
    scores: ReviewScores
    verdict: Literal["pass", "fail", "unsafe"]
    critique: str
    unsupported_claims: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class GroundedReviewOutput(ReviewOutput):
    """Full and deep reviews also judge how strong the literature evidence is (specs/007)."""

    evidence_strength: Literal["strong", "moderate", "weak", "none"]


class ReflectionAgent:
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        kind = ReviewKind(task.payload.get("kind", ReviewKind.INITIAL.value))
        if kind not in PROMPTS:
            raise ValueError(f"review kind {kind.value!r} is not supported yet")
        hypothesis = ctx.memory.get(Hypothesis, str(task.payload["hypothesis_id"]))
        grounded = kind in GROUNDED_KINDS and ctx.searches
        name = PROMPTS[kind]
        if kind in GROUNDED_KINDS and not grounded:
            name += "_off"  # specs/008: no search, so no evidence strength either
        prompt = load_prompt(name)
        tools: list = []  # type: ignore[type-arg]
        executors: dict = {}  # type: ignore[type-arg]
        sources_block = ""
        if grounded:
            tools, executors, sources_block = await ctx.literature_kit(
                hypothesis.title or hypothesis.summary[:300]
            )
        system = prompt.render(
            goal=ctx.goal.describe(),
            criteria=ctx.criteria,
            feedback=ctx.feedback_block,
            hypothesis=hypothesis.render(),
            sources=sources_block,
        )
        schema = GroundedReviewOutput if grounded else ReviewOutput
        result = await ctx.llm.structured(system, "Write the review now.", schema, tools, executors)
        ctx.collector.add_all(result.sources)
        out = result.value
        resolved, _dropped = ctx.collector.resolve(out.citations)
        await ctx.verify_citations(resolved)
        critique = out.critique
        if out.unsupported_claims:
            critique += "\n\nUnsupported claims:\n" + "\n".join(
                f"- {c}" for c in out.unsupported_claims
            )
        verdict = ReviewVerdict(out.verdict)
        if out.scores.safety <= 1 and verdict != ReviewVerdict.UNSAFE:
            verdict = ReviewVerdict.UNSAFE
        review = Review(
            run_id=ctx.run.id,
            hypothesis_id=hypothesis.id,
            reviewer=Reviewer.REFLECTION,
            kind=kind,
            scores=out.scores.model_dump(),
            verdict=verdict,
            critique=critique,
            source_ids=resolved,
            model=result.model,
            evidence_strength=(
                EvidenceStrength(out.evidence_strength)
                if isinstance(out, GroundedReviewOutput)
                else None
            ),
        )
        return AgentResult(
            reviews=[review], sources=list(ctx.collector.records.values()), notes=list(ctx.notes)
        )
