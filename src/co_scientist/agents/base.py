"""Agent protocol, context and prompt loading (contracts/agents.md)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from string import Template
from typing import Protocol

from pydantic import BaseModel, Field

from co_scientist.literature import BUILTIN_TOOLS, SourceCollector, client_tools
from co_scientist.memory.store import ContextMemory
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.review import Review
from co_scientist.models.run import Run
from co_scientist.models.telemetry import AgentTask, SourceRecord
from co_scientist.models.tournament import Cluster, MetaReview, TournamentMatch
from co_scientist.providers.base import LiteratureSource, ToolSpec
from co_scientist.providers.registry import AgentLLM, AgentPlan, LiteratureMode
from co_scientist.providers.tool_loop import ToolExecutor
from co_scientist.similarity import SimilarityBackend, TfidfSimilarity

_FRONT_MATTER = re.compile(r"^---\s*\nversion:\s*(?P<version>\S+)\s*\n---\s*\n", re.MULTILINE)


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    template: Template

    def render(self, **values: str) -> str:
        return self.template.safe_substitute(**values).strip()


@lru_cache(maxsize=64)
def load_prompt(name: str) -> Prompt:
    text = resources.files("co_scientist.prompts").joinpath(f"{name}.md").read_text()
    match = _FRONT_MATTER.match(text)
    if not match:
        raise ValueError(f"prompt {name!r} is missing its version header")
    return Prompt(name=name, version=match.group("version"), template=Template(text[match.end() :]))


@dataclass
class AgentContext:
    run: Run
    goal: ResearchGoal
    memory: ContextMemory
    llm: AgentLLM
    plan: AgentPlan
    literature: LiteratureSource | None
    collector: SourceCollector
    similarity: SimilarityBackend = field(default_factory=TfidfSimilarity)
    feedback: str = ""
    max_literature_results: int = 5
    notes: list[str] = field(default_factory=list)

    @property
    def criteria(self) -> str:
        items = self.run.config.evaluation_criteria
        return "\n".join(f"- {c}" for c in items) if items else "- (none specified)"

    @property
    def feedback_block(self) -> str:
        return f"Feedback from earlier review rounds:\n{self.feedback}" if self.feedback else ""

    async def literature_kit(
        self, query: str
    ) -> tuple[list[ToolSpec], dict[str, ToolExecutor], str]:
        """Tools to offer and a sources block for the prompt, per the agent's literature mode."""
        mode = self.plan.literature
        if mode == LiteratureMode.BUILTIN:
            return (
                list(BUILTIN_TOOLS),
                {},
                "Use web search to ground your answer in the literature.",
            )
        if self.literature is None or mode == LiteratureMode.NONE:
            return [], {}, ""
        if mode == LiteratureMode.CLIENT_TOOLS:
            tools, executors = client_tools(
                self.literature, self.collector, self.max_literature_results
            )
            return tools, executors, "Use the literature_search tool to ground your answer."
        try:
            hits = await self.literature.search(query, self.max_literature_results)
        except Exception as exc:  # grounding is best effort (spec edge case)
            self.notes.append(f"literature search failed: {exc}")
            hits = []
        records = [self.collector.add(hit) for hit in hits]
        return [], {}, "Sources retrieved for you (cite by id):\n" + self.collector.render(records)


class AgentResult(BaseModel):
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    reviews: list[Review] = Field(default_factory=list)
    matches: list[TournamentMatch] = Field(default_factory=list)
    clusters: list[Cluster] = Field(default_factory=list)
    meta_reviews: list[MetaReview] = Field(default_factory=list)
    sources: list[SourceRecord] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class Agent(Protocol):
    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult: ...
