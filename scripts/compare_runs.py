"""Compare repeated runs with and without literature search, without a human judge (specs/008).

Two runs with the same settings differ by chance, so each goal needs at least two runs with search
and two planned with `run plan --no-literature`. The question is whether runs with different
settings are less alike than runs with the same setting.

    uv run python scripts/compare_runs.py --workspace ./ws --out ./evaluation/sources-1 \
        --run run_01... --run run_02... --run run_03... --run run_04... --judge opus

Without `--judge` only wording is compared and nothing is spent. A difference shows that sources
change the hypotheses, not that they improve them.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from evaluation_materials import (  # noqa: E402
    pair_problems,
    system_hypotheses,
    without_references,
)

from co_scientist.agents.base import load_prompt  # noqa: E402
from co_scientist.models.base import AgentName  # noqa: E402
from co_scientist.models.goal import ResearchGoal  # noqa: E402
from co_scientist.models.hypothesis import Hypothesis  # noqa: E402
from co_scientist.models.model_config import ModelKind  # noqa: E402
from co_scientist.models.run import LiteratureSourceKind, Run  # noqa: E402
from co_scientist.models.telemetry import ModelCallRecord  # noqa: E402
from co_scientist.providers.base import ProviderError  # noqa: E402
from co_scientist.providers.registry import AgentLLM, ProviderRegistry  # noqa: E402
from co_scientist.similarity import TfidfSimilarity  # noqa: E402
from co_scientist.workspace import Workspace  # noqa: E402

SIGNIFICANCE = 0.05
CONCURRENT_JUDGEMENTS = 4
CAVEAT = (
    "A difference shows that sources change the hypotheses. It does not show that they are better."
)

Pair = tuple[int, int]
# One goal: the similarity of each pair of runs, which runs searched, and the number of runs.
GoalResult = tuple[dict[Pair, float], set[int], int]


class Match(BaseModel):
    hypothesis: int
    closest: int
    overlap: float = Field(ge=0, le=100)


class Matches(BaseModel):
    matches: list[Match]


class JudgementError(Exception):
    """The judging model's answer cannot be used."""


@dataclass
class GoalRuns:
    goal: ResearchGoal
    runs: list[Run]
    hypotheses: list[list[Hypothesis]]  # per run, equally many, references removed

    @property
    def searched(self) -> set[int]:
        return {i for i, run in enumerate(self.runs) if searches(run)}

    @property
    def pairs(self) -> list[Pair]:
        return list(itertools.combinations(range(len(self.runs)), 2))


def searches(run: Run) -> bool:
    return run.config.literature_source.source != LiteratureSourceKind.NONE


# statistics -----------------------------------------------------------------------------------


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def closest_match_mean(matrix: Sequence[Sequence[float]]) -> float:
    """How alike two runs are: each hypothesis's closest match, averaged over both directions."""
    columns = list(zip(*matrix, strict=True))
    return mean([mean([max(row) for row in matrix]), mean([max(column) for column in columns])])


def gap(similarity: dict[Pair, float], group: set[int], runs: int) -> tuple[float, float, float]:
    """Mean similarity within a setting, across settings, and the difference."""
    pairs = list(itertools.combinations(range(runs), 2))
    same = mean([similarity[p] for p in pairs if (p[0] in group) == (p[1] in group)])
    different = mean([similarity[p] for p in pairs if (p[0] in group) != (p[1] in group)])
    return same, different, same - different


def probability(goals: Sequence[GoalResult]) -> float:
    """How often relabelling the runs within each goal gives a total gap at least this large.

    Exact: every relabelling of every goal is counted, combining goals one at a time.
    """
    totals: Counter[float] = Counter({0.0: 1})
    for similarity, group, runs in goals:
        gaps = Counter(
            round(gap(similarity, set(relabelled), runs)[2], 6)
            for relabelled in itertools.combinations(range(runs), len(group))
        )
        combined: Counter[float] = Counter()
        for total, count in totals.items():
            for value, ways in gaps.items():
                combined[round(total + value, 6)] += count * ways
        totals = combined
    observed = sum(round(gap(*goal)[2], 6) for goal in goals)
    extreme = sum(count for total, count in totals.items() if total >= observed - 1e-4)
    return extreme / sum(totals.values())


def reading(size: float, p: float, material: float) -> str:
    if p <= SIGNIFICANCE:
        if size >= material:
            return "Sources materially change the hypotheses."
        return "Sources change the hypotheses slightly."
    if size < material:
        return "No material effect found. This is not proof that there is none."
    return "Inconclusive: runs vary too much by chance, so add goals."


def summarise(groups: list[GoalRuns], per_goal: list[dict[Pair, float]], material: float) -> Any:
    results: list[GoalResult] = [
        (similarity, g.searched, len(g.runs))
        for g, similarity in zip(groups, per_goal, strict=True)
    ]
    gaps = [gap(*result) for result in results]
    same, different, size = (mean(values) for values in zip(*gaps, strict=True))
    p = probability(results)
    return {
        "same_setting": same,
        "different_setting": different,
        "gap": size,
        "probability": p,
        "reading": reading(size, p, material),
        "goals": [
            {
                "goal": g.goal.id,
                "text": g.goal.text,
                "same_setting": s,
                "different_setting": d,
                "gap": difference,
                "pairs": [
                    {"runs": [g.runs[i].id, g.runs[j].id], "similarity": similarity[i, j]}
                    for i, j in g.pairs
                ],
            }
            for g, similarity, (s, d, difference) in zip(groups, per_goal, gaps, strict=True)
        ],
    }


# similarity -----------------------------------------------------------------------------------


async def wording(group: GoalRuns) -> dict[Pair, float]:
    pooled = [h for hypotheses in group.hypotheses for h in hypotheses]
    matrix = await TfidfSimilarity().similarities(pooled)
    n = len(group.hypotheses[0])
    return {
        (i, j): 100
        * closest_match_mean([row[j * n : (j + 1) * n] for row in matrix[i * n : (i + 1) * n]])
        for i, j in group.pairs
    }


def listed(hypotheses: list[Hypothesis]) -> str:
    return "\n\n".join(
        f"[{n}] {h.title}\n{h.summary}\n{h.rationale}\n{h.experiment}".strip()
        for n, h in enumerate(hypotheses, start=1)
    )


async def one_direction(
    llm: AgentLLM, goal: ResearchGoal, first: list[Hypothesis], second: list[Hypothesis]
) -> float:
    # The runs' settings are deliberately not mentioned to the model.
    system = load_prompt("run_overlap").render(
        goal=goal.describe(), first=listed(first), second=listed(second)
    )
    result = await llm.structured(system, "Match every hypothesis in list 1 now.", Matches)
    matches = result.value.matches
    if sorted(m.hypothesis for m in matches) != list(range(1, len(first) + 1)):
        raise JudgementError("the judging model did not match every hypothesis exactly once")
    return mean([m.overlap for m in matches])


async def ideas(llm: AgentLLM, groups: list[GoalRuns]) -> list[dict[Pair, float]]:
    limit = asyncio.Semaphore(CONCURRENT_JUDGEMENTS)

    async def judged(group: GoalRuns, i: int, j: int) -> float:
        async with limit:
            return await one_direction(llm, group.goal, group.hypotheses[i], group.hypotheses[j])

    tasks = {
        (k, i, j): asyncio.create_task(judged(group, i, j))
        for k, group in enumerate(groups)
        for i, j in itertools.permutations(range(len(group.runs)), 2)
    }
    try:
        await asyncio.gather(*tasks.values())
    except BaseException:
        for task in tasks.values():  # spend nothing more once the comparison cannot finish
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        raise
    return [
        {(i, j): mean([tasks[k, i, j].result(), tasks[k, j, i].result()]) for i, j in group.pairs}
        for k, group in enumerate(groups)
    ]


# command --------------------------------------------------------------------------------------


def cleaned(h: Hypothesis) -> Hypothesis:
    fields = ("title", "summary", "rationale", "experiment")
    return h.model_copy(update={f: without_references(getattr(h, f)) for f in fields})


def load_groups(ws: Workspace, run_ids: list[str], top: int) -> tuple[list[GoalRuns], list[str]]:
    """The runs by goal, and every reason they cannot be compared (specs/008 FR-009, FR-010)."""
    problems = [f"{r}: given more than once" for r, n in Counter(run_ids).items() if n > 1]
    by_goal: dict[str, list[Run]] = {}
    for run_id in dict.fromkeys(run_ids):
        run = ws.memory.get(Run, run_id)
        by_goal.setdefault(run.goal_id, []).append(run)
    groups = []
    for goal_id, runs in by_goal.items():
        on = [run for run in runs if searches(run)]
        off = [run for run in runs if not searches(run)]
        if len(on) < 2 or len(off) < 2:
            problems.append(
                f"{goal_id}: needs at least two runs with search and two without, "
                f"got {len(on)} and {len(off)}"
            )
        for a, b in itertools.product(on, off):
            problems += pair_problems(ws, a, b)
        hypotheses = [system_hypotheses(ws, run, top) for run in runs]
        problems += [
            f"{run.id}: no ranked hypotheses written by the system"
            for run, found in zip(runs, hypotheses, strict=True)
            if not found
        ]
        size = min(len(found) for found in hypotheses)
        groups.append(
            GoalRuns(
                goal=ws.memory.get(ResearchGoal, goal_id),
                runs=runs,
                hypotheses=[[cleaned(h) for h in found[:size]] for found in hypotheses],
            )
        )
    return groups, list(dict.fromkeys(problems))


def markdown(result: dict[str, Any]) -> str:
    lines = ["# Runs with and without literature search", "", CAVEAT, ""]
    for name, title in (("ideas", "Ideas"), ("wording", "Wording")):
        part = result[name]
        if part is None:
            lines += [f"## {title}", "", "Not compared: no judging model was named.", ""]
            continue
        lines += [
            f"## {title}",
            "",
            f"{part['reading']} Gap {part['gap']:.1f} points, probability by chance "
            f"{part['probability']:.3f}.",
            "",
            "| Goal | Same setting | Different setting | Gap |",
            "| --- | --- | --- | --- |",
        ]
        rows = [*part["goals"], {"text": "**All goals**", **part}]
        lines += [
            f"| {' '.join(row['text'].split()).replace('|', '/')} | {row['same_setting']:.1f} "
            f"| {row['different_setting']:.1f} | {row['gap']:.1f} |"
            for row in rows
        ]
        lines.append("")
    lines += [
        "## How to read this",
        "",
        "Similarity runs from 0 to 100. The gap is the similarity of runs with the same setting "
        "minus that of runs with different settings. Rules: an effect is beyond chance at a "
        f"probability of {SIGNIFICANCE} or less, and material at {result['material']:g} points "
        "or more.",
    ]
    if judge := result["judge"]:
        cost = "unknown" if judge["cost_usd"] is None else f"${judge['cost_usd']:.2f}"
        lines += ["", f"Judged by {judge['model']} in {judge['calls']} calls; cost {cost}."]
    return "\n".join(lines) + "\n"


async def judge_ideas(
    ws: Workspace, profile_name: str, groups: list[GoalRuns], calls: list[ModelCallRecord]
) -> list[dict[Pair, float]]:
    profile = ws.config.profiles[profile_name]
    registry = ProviderRegistry(ws.config.profiles, region_policy=ws.config.region_policy)
    try:
        llm = AgentLLM(
            agent=AgentName.PROXIMITY,
            profile=profile,
            provider=registry.get(profile_name),
            settings=profile.defaults,
            recorder=calls.append,
            region_policy=ws.config.region_policy,
        )
        return await ideas(llm, groups)
    finally:
        await registry.aclose()


def cost_of(calls: list[ModelCallRecord]) -> float | None:
    costs = [c.estimated_cost_usd for c in calls]
    return None if None in costs else sum(c for c in costs if c is not None)


def refuse(reasons: list[str], say: Callable[[str], None] = print) -> int:
    say("No comparison written:")
    for reason in reasons:
        say(f"- {reason}")
    return 1


async def run_comparison(args: argparse.Namespace) -> int:
    ws = Workspace.open(args.workspace, args.config)
    try:
        groups, problems = load_groups(ws, args.run, args.top)
        if args.judge is not None:
            profile = ws.config.profiles.get(args.judge)
            if profile is None or profile.kind != ModelKind.CHAT:
                problems.append(f"no model profile named {args.judge!r} that can judge")
        if problems:
            return refuse(problems)
        calls: list[ModelCallRecord] = []
        judged = None
        if args.judge is not None:
            try:
                judged = await judge_ideas(ws, args.judge, groups, calls)
            except (JudgementError, ProviderError) as exc:
                cost = cost_of(calls)
                spent = "an unknown amount" if cost is None else f"${cost:.2f}"
                return refuse([f"{exc} ({len(calls)} calls made, costing {spent})"])
        result = {
            "caveat": CAVEAT,
            "material": args.material,
            "hypotheses_per_run": {g.goal.id: len(g.hypotheses[0]) for g in groups},
            "ideas": judged and summarise(groups, judged, args.material),
            "wording": summarise(groups, [await wording(g) for g in groups], args.material),
            "judge": args.judge
            and {
                "profile": args.judge,
                "model": ws.config.profiles[args.judge].model,
                "prompt": load_prompt("run_overlap").version,
                "calls": len(calls),
                "cost_usd": cost_of(calls),
            },
        }
    finally:
        ws.close()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    text = markdown(result)
    (args.out / "comparison.md").write_text(text)
    print(text)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True, help="A completed run id.")
    parser.add_argument("--judge", help="Model profile that compares ideas. Costs model calls.")
    parser.add_argument("--top", type=int, default=10, help="Most hypotheses per run.")
    parser.add_argument("--material", type=float, default=10.0, help="Material gap, in points.")
    return asyncio.run(run_comparison(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
