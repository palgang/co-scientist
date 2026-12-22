"""Agent protocol, context and prompt loading (contracts/agents.md)."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from string import Template
from typing import Any, Protocol

from pydantic import BaseModel, Field

from co_scientist.literature import BUILTIN_TOOLS, SourceCollector, client_tools
from co_scientist.memory.store import ContextMemory
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.review import Review
from co_scientist.models.run import Run
from co_scientist.models.telemetry import AgentTask, DoiCheck, SourceKind, SourceRecord
from co_scientist.models.tournament import Cluster, MetaReview, TournamentMatch
from co_scientist.providers.base import CitationVerifier, LiteratureSource, ToolSpec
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
    verifier: CitationVerifier | None = None

    @property
    def criteria(self) -> str:
        items = self.run.config.evaluation_criteria
        return "\n".join(f"- {c}" for c in items) if items else "- (none specified)"

    @property
    def feedback_block(self) -> str:
        return f"Feedback from earlier review rounds:\n{self.feedback}" if self.feedback else ""

    @property
    def searches(self) -> bool:
        """Whether this agent can search; without it, `_off` prompts apply (specs/008 FR-003)."""
        return self.plan.literature != LiteratureMode.NONE

    async def literature_kit(
        self, query: str
    ) -> tuple[list[ToolSpec], dict[str, ToolExecutor], str]:
        """Tools to offer and a sources block for the prompt, per the agent's literature mode.

        With `plan.web_fallback`, the first scholarly search of the step that fails or finds
        nothing adds the built-in web search tools to the returned list, which the tool loop
        reads on every round (specs/007 FR-002).
        """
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
            if self.plan.web_fallback:
                executors["literature_search"] = self._with_web_fallback(
                    executors["literature_search"], tools
                )
            return tools, executors, "Use the literature_search tool to ground your answer."
        try:
            hits = await self.literature.search(query, self.max_literature_results)
        except Exception as exc:  # grounding is best effort (spec edge case)
            self.notes.append(f"literature search failed: {exc}")
            hits = []
        records = [self.collector.add(hit) for hit in hits]
        if not records and self.plan.web_fallback:
            self._note_fallback(query)
            return (
                list(BUILTIN_TOOLS),
                {},
                "No scholarly sources were found. Use web search to ground your answer, "
                "preferring peer-reviewed sources.",
            )
        return [], {}, "Sources retrieved for you (cite by id):\n" + self.collector.render(records)

    async def verify_citations(self, source_ids: list[str]) -> None:
        """Check the DOIs of cited sources once and record the result (specs/007 FR-010).

        A failed check leaves the source "not checked" and adds a note; it never fails the task.
        """
        if self.verifier is None:
            return
        records = [
            self.collector.records[sid]
            for sid in dict.fromkeys(source_ids)
            if sid in self.collector.records
        ]
        pending = [r for r in records if r.doi_check == DoiCheck.NOT_CHECKED]
        verifier = self.verifier

        async def check(record: SourceRecord, doi: str) -> None:
            try:
                result = await verifier.check(doi, record.title)
            except Exception as exc:
                self.notes.append(f"DOI check failed for {doi}: {exc}")
                return
            if result.error:
                self.notes.append(f"DOI check failed for {doi}: {result.error}")
            record.doi_check = result.check
            # A registry type only replaces a guess from the address (FR-011).
            if result.kind is not None and record.kind in (SourceKind.WEB, SourceKind.UNKNOWN):
                record.kind = result.kind

        await asyncio.gather(*(check(r, r.doi) for r in pending if r.doi))

    def _note_fallback(self, query: str) -> None:
        self.notes.append(
            f"scholarly search found nothing for {query[:80]!r}: web search fallback enabled"
        )

    def _with_web_fallback(self, search: ToolExecutor, tools: list[ToolSpec]) -> ToolExecutor:
        async def search_or_fall_back(args: dict[str, Any]) -> str:
            try:
                result = await search(args)
                found = bool(json.loads(result))
            except Exception as exc:
                result, found = json.dumps({"error": str(exc)}), False
            if found or any(t.builtin for t in tools):
                return result
            tools.extend(BUILTIN_TOOLS)
            self._note_fallback(str(args.get("query", "")))
            return json.dumps(
                {
                    "hits": [],
                    "note": "No scholarly results. The web_search tool is now available; "
                    "prefer peer-reviewed sources.",
                }
            )

        return search_or_fall_back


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
