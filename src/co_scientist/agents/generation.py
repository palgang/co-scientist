"""Generation agent (FR-005)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.base import AgentName
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, Provenance
from co_scientist.models.telemetry import AgentTask

METHODS = {"literature_exploration": "generation_literature", "debate": "generation_debate"}
# Debate does not ask for a search, so it has no search-off version (specs/008).
SEARCH_OFF_PROMPTS = {"generation_literature": "generation_literature_off"}


class HypothesisDraft(BaseModel):
    title: str
    summary: str
    rationale: str
    experiment: str
    citations: list[str] = Field(default_factory=list)


class GenerationOutput(BaseModel):
    hypotheses: list[HypothesisDraft]


class GenerationAgent:
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        method = str(task.payload.get("method", "literature_exploration"))
        if method not in METHODS:
            raise ValueError(f"unknown generation method {method!r}")
        count = int(task.payload.get("count", 3))
        name = METHODS[method]
        if not ctx.searches:
            name = SEARCH_OFF_PROMPTS.get(name, name)
        prompt = load_prompt(name)
        existing = [
            h
            for h in ctx.memory.list(Hypothesis, run_id=ctx.run.id)
            if h.status not in (HypothesisStatus.WITHHELD,)
        ]
        existing_text = (
            "\n".join(f"- {h.title or h.summary[:120]}" for h in existing[-40:]) or "(none yet)"
        )
        tools, executors, sources_block = await ctx.literature_kit(ctx.goal.text)
        system = prompt.render(
            goal=ctx.goal.describe(),
            criteria=ctx.criteria,
            feedback=ctx.feedback_block,
            existing=existing_text,
            sources=sources_block,
            count=str(count),
        )
        result = await ctx.llm.structured(
            system, "Propose the hypotheses now.", GenerationOutput, tools, executors
        )
        ctx.collector.add_all(result.sources)
        drafts = [
            (draft, *ctx.collector.resolve(draft.citations))
            for draft in result.value.hypotheses[: max(count, 1) * 2]
        ]
        await ctx.verify_citations([sid for _, resolved, _ in drafts for sid in resolved])
        notes = list(ctx.notes)
        hypotheses: list[Hypothesis] = []
        for draft, resolved, dropped in drafts:
            if dropped:
                notes.append(f"dropped {len(dropped)} unretrieved citation(s) from '{draft.title}'")
            hypotheses.append(
                Hypothesis(
                    run_id=ctx.run.id,
                    title=draft.title,
                    summary=draft.summary,
                    rationale=draft.rationale,
                    experiment=draft.experiment,
                    citations=resolved,
                    provenance=Provenance(
                        agent=AgentName.GENERATION,
                        method=method,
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
            )
        return AgentResult(
            hypotheses=hypotheses, sources=list(ctx.collector.records.values()), notes=notes
        )
