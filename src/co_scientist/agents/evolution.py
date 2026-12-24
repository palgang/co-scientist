"""Evolution agent: refines and combines top-ranked hypotheses (FR-010)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.base import AgentName
from co_scientist.models.hypothesis import Hypothesis, Provenance
from co_scientist.models.review import Review
from co_scientist.models.telemetry import AgentTask, SourceRecord


class Strategy(StrEnum):
    GROUNDING = "grounding"
    COHERENCE = "coherence"
    SIMPLIFICATION = "simplification"
    OUT_OF_BOX = "out_of_box"
    COMBINATION = "combination"
    INSPIRATION = "inspiration"


SINGLE_PARENT = {
    Strategy.GROUNDING: (
        "Strengthen the evidence. Find literature that supports or undermines each step of the "
        "mechanism, fix what the evidence contradicts, and make every claim one a reviewer can "
        "check."
    ),
    Strategy.COHERENCE: (
        "Improve coherence and feasibility. Remove internal contradictions and vague steps, and "
        "make the proposed experiment something a lab could actually run with the stated "
        "constraints."
    ),
    Strategy.SIMPLIFICATION: (
        "Simplify. Find the smallest version of this idea that still explains the phenomenon and "
        "is easier to test, dropping assumptions that carry no weight."
    ),
    Strategy.OUT_OF_BOX: (
        "Think outside the box. Keep the phenomenon but challenge an assumption the parent takes "
        "for granted, and propose a divergent mechanism that current work overlooks. Being "
        "unconventional is the point, but it must stay testable."
    ),
}

MULTI_PARENT = {
    Strategy.COMBINATION: (
        "Combine the parents. Identify the mechanism or framing that unites their strongest parts "
        "into a single hypothesis that explains more than either alone."
    ),
    Strategy.INSPIRATION: (
        "Use the parents as inspiration. Extract the principle that makes them work and apply it "
        "to produce a new hypothesis that is not a merge of their content."
    ),
}

STRATEGIES = {**SINGLE_PARENT, **MULTI_PARENT}

LITERATURE_STRATEGIES = {Strategy.GROUNDING}

# Replaces the grounding instruction when the run does not search (specs/008 FR-003).
GROUNDING_SEARCH_OFF = (
    "Strengthen the evidence. Check each step of the mechanism against what you know supports or "
    "undermines it, fix what that knowledge contradicts, and make every claim one a reviewer can "
    "check."
)


class EvolvedDraft(BaseModel):
    title: str
    summary: str
    rationale: str
    experiment: str
    citations: list[str] = Field(default_factory=list)
    change_note: str = ""


class EvolutionOutput(BaseModel):
    hypothesis: EvolvedDraft


class EvolutionAgent:
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        strategy = Strategy(task.payload.get("strategy", Strategy.GROUNDING.value))
        parent_ids = [str(i) for i in task.payload.get("parent_ids", [])]
        parents = [h for h in (ctx.memory.find(Hypothesis, i) for i in parent_ids) if h is not None]
        if not parents:
            raise ValueError("evolution needs at least one existing parent hypothesis")
        if strategy in MULTI_PARENT and len(parents) < 2:
            raise ValueError(f"strategy {strategy.value!r} needs at least two parents")
        search_off = strategy in LITERATURE_STRATEGIES and not ctx.searches
        name = "evolution_combine" if strategy in MULTI_PARENT else "evolution_improve"
        prompt = load_prompt(f"{name}_off" if search_off else name)
        reviews = [
            r for r in ctx.memory.list(Review, run_id=ctx.run.id) if r.hypothesis_id in parent_ids
        ]
        reviews_text = (
            "\n".join(
                f"- [{r.hypothesis_id}] {r.kind.value} ({r.verdict.value}, "
                f"scores {r.scores}): {r.critique[:600]}"
                for r in reviews
            )
            or "(no reviews)"
        )
        # The parents' retrieved sources stay citable under their ids, so an evolved
        # hypothesis can keep the evidence it inherits (FR-020).
        inherited = [
            ctx.collector.adopt(record)
            for record in (
                ctx.memory.find(SourceRecord, sid)
                for sid in dict.fromkeys(c for p in parents for c in p.citations)
            )
            if record is not None
        ]
        blocks: list[str] = []
        if inherited:
            blocks.append(
                "Sources the parents cite (cite by id):\n" + ctx.collector.render(inherited)
            )
        tools: list = []  # type: ignore[type-arg]
        executors: dict = {}  # type: ignore[type-arg]
        if strategy in LITERATURE_STRATEGIES:
            tools, executors, retrieved = await ctx.literature_kit(
                parents[0].title or parents[0].summary[:300]
            )
            if retrieved:
                blocks.append(retrieved)
        sources_block = "\n\n".join(blocks)
        system = prompt.render(
            goal=ctx.goal.describe(),
            criteria=ctx.criteria,
            feedback=ctx.feedback_block,
            strategy=strategy.value,
            strategy_instruction=GROUNDING_SEARCH_OFF if search_off else STRATEGIES[strategy],
            parents="\n\n".join(f"[{p.id}]\n{p.render()}" for p in parents),
            reviews=reviews_text,
            sources=sources_block,
        )
        result = await ctx.llm.structured(
            system, "Write the evolved hypothesis now.", EvolutionOutput, tools, executors
        )
        ctx.collector.add_all(result.sources)
        draft = result.value.hypothesis
        resolved, dropped = ctx.collector.resolve(draft.citations)
        await ctx.verify_citations(resolved)
        notes = list(ctx.notes)
        if dropped:
            notes.append(f"dropped {len(dropped)} unretrieved citation(s) from '{draft.title}'")
        if draft.change_note:
            notes.append(f"{strategy.value}: {draft.change_note}")
        hypothesis = Hypothesis(
            run_id=ctx.run.id,
            title=draft.title,
            summary=draft.summary,
            rationale=draft.rationale,
            experiment=draft.experiment,
            citations=resolved,
            provenance=Provenance(
                agent=AgentName.EVOLUTION,
                method=f"evolve:{strategy.value}",
                parent_ids=[p.id for p in parents],
                source_ids=resolved,
                model_profile=ctx.llm.profile.name,
                provider=ctx.llm.profile.provider.value,
                model=result.model,
                prompt_version=prompt.version,
                task_id=task.id,
                location=ctx.llm.route.location,
                region_class=ctx.llm.route.region_class,
            ),
        )
        return AgentResult(
            hypotheses=[hypothesis], sources=list(ctx.collector.records.values()), notes=notes
        )
