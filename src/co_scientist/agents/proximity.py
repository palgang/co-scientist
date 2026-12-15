"""Proximity agent: clusters similar hypotheses and flags near-duplicates (FR-009)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from co_scientist.agents.base import AgentContext, AgentResult, load_prompt
from co_scientist.models.hypothesis import Hypothesis
from co_scientist.models.telemetry import AgentTask
from co_scientist.models.tournament import Cluster
from co_scientist.providers.base import ProviderError, RefusalError
from co_scientist.providers.registry import InvalidOutputError
from co_scientist.similarity import cluster_from_similarities

MAX_LABELLED_GROUPS = 25


class ClusterLabel(BaseModel):
    group: int
    label: str


class ProximityOutput(BaseModel):
    labels: list[ClusterLabel] = Field(default_factory=list)


class ProximityAgent:
    """Grouping is computed by a similarity backend; the model only names the groups."""

    async def run(self, task: AgentTask, ctx: AgentContext) -> AgentResult:
        ids = [str(i) for i in task.payload.get("hypothesis_ids", [])]
        hypotheses = [h for h in (ctx.memory.find(Hypothesis, i) for i in ids) if h is not None]
        if len(hypotheses) < 2:
            return AgentResult(notes=["proximity: fewer than two hypotheses, nothing to cluster"])
        backend = ctx.similarity
        matrix = await backend.similarities(hypotheses)
        groups, duplicate_indexes = cluster_from_similarities(hypotheses, matrix)
        notes = [
            f"proximity: {len(groups)} cluster(s) from {len(hypotheses)} hypotheses "
            f"via {backend.name}"
        ]

        labels: dict[int, str] = {}
        if len(groups) <= MAX_LABELLED_GROUPS:
            prompt = load_prompt("proximity_label")
            rendered = "\n\n".join(
                f"Group {index}:\n"
                + "\n".join(
                    f"- {hypotheses[m].title or hypotheses[m].summary[:120]}" for m in group
                )
                for index, group in enumerate(groups)
            )
            try:
                result = await ctx.llm.structured(
                    prompt.render(goal=ctx.goal.describe(), groups=rendered),
                    "Label the groups now.",
                    ProximityOutput,
                )
            except RefusalError:
                raise
            except (InvalidOutputError, ProviderError) as exc:
                # Labels are cosmetic; the grouping itself does not depend on the model.
                notes.append(f"proximity: clusters left unlabelled ({exc})")
            else:
                labels = {entry.group: entry.label for entry in result.value.labels}

        duplicates_by_group: dict[int, list[tuple[str, str]]] = {}
        index_to_group = {m: g for g, group in enumerate(groups) for m in group}
        for i, j in duplicate_indexes:
            group = index_to_group[i]
            duplicates_by_group.setdefault(group, []).append((hypotheses[i].id, hypotheses[j].id))
        if duplicate_indexes:
            notes.append(f"proximity: {len(duplicate_indexes)} near-duplicate pair(s) flagged")

        clusters = [
            Cluster(
                run_id=ctx.run.id,
                member_ids=[hypotheses[m].id for m in group],
                label=labels.get(index, ""),
                duplicate_pairs=duplicates_by_group.get(index, []),
            )
            for index, group in enumerate(groups)
        ]
        return AgentResult(clusters=clusters, notes=notes)
