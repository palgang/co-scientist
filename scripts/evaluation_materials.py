"""Build the blinded comparison packets for the SC-004 expert evaluation (docs/evaluation.md).

For each completed run it writes one packet per comparison: the run's top hypothesis against a
single-shot answer to the same goal from the same model profile, with provenance stripped, the
two sides labelled A and B in a randomised order, and a separate key file that is not given to
the reviewers.

    uv run python scripts/evaluation_materials.py --workspace ./ws --out ./evaluation/round-1 \
        --run run_01... --run run_02... --top 3

The key file holds the assignment of A and B. Keep it out of the reviewers' folder.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from co_scientist.models.base import AgentName  # noqa: E402
from co_scientist.models.goal import ResearchGoal  # noqa: E402
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus  # noqa: E402
from co_scientist.models.run import Run  # noqa: E402
from co_scientist.providers.base import Message  # noqa: E402
from co_scientist.providers.registry import ProviderRegistry, plan_agents  # noqa: E402
from co_scientist.workspace import Workspace  # noqa: E402

# The baseline is what a scientist would get by asking the same model the same question once.
# It must not mention the tournament, reviews or any other part of the system.
BASELINE_SYSTEM = (
    "You are an expert research scientist. Given a research goal, propose your single best "
    "hypothesis. State the hypothesis, the reasoning behind it, and an experiment that would "
    "test it. Be concrete and specific. Answer in plain prose with no headings."
)


def baseline_prompt(goal: ResearchGoal) -> str:
    lines = [f"Research goal: {goal.text}"]
    if goal.constraints:
        lines += ["", "Constraints:", *[f"- {c}" for c in goal.constraints]]
    if goal.preferences:
        lines += ["", "Preferences:", *[f"- {p}" for p in goal.preferences]]
    return "\n".join(lines)


def as_prose(h: Hypothesis) -> str:
    """The hypothesis with every trace of its origin removed.

    Reviews, ratings, lineage, citations and the system's own wording are all signals of which
    side produced it, so none of them reach the reviewer.
    """
    parts = [h.summary.strip()]
    if h.rationale.strip():
        parts.append(h.rationale.strip())
    if h.experiment.strip():
        parts.append(h.experiment.strip())
    return "\n\n".join(parts)


async def single_shot(ws: Workspace, run: Run, goal: ResearchGoal) -> str:
    """One call to the Generation agent's own model, with no tournament around it."""
    plan = plan_agents(run.config)[AgentName.GENERATION]
    config = run.config
    assignment = config.agent_models.get(AgentName.GENERATION)
    settings = config.profiles[plan.profile].defaults.merged(
        assignment.settings if assignment else None
    )
    registry = ProviderRegistry(config.profiles)
    try:
        provider = registry.get(plan.profile)
        response = await provider.complete(
            BASELINE_SYSTEM,
            [Message(role="user", text=baseline_prompt(goal))],
            [],
            settings,
            None,
        )
        return response.text.strip()
    finally:
        await registry.aclose()


def top_hypotheses(ws: Workspace, run: Run, count: int) -> list[Hypothesis]:
    ranked = [
        h
        for h in ws.memory.list(Hypothesis, run_id=run.id)
        if h.status == HypothesisStatus.RANKED and h.elo is not None
    ]
    ranked.sort(key=lambda h: (-(h.elo or 0.0), h.id))
    return ranked[:count]


async def build(args: argparse.Namespace) -> int:
    ws = Workspace.open(args.workspace, args.config)
    rng = random.Random(args.seed)
    out: Path = args.out
    (out / "packets").mkdir(parents=True, exist_ok=True)
    key: list[dict[str, str]] = []
    written = 0
    try:
        for run_id in args.run:
            run = ws.memory.get(Run, run_id)
            goal = ws.memory.get(ResearchGoal, run.config.goal_id)
            leaders = top_hypotheses(ws, run, args.top)
            if not leaders:
                print(f"{run_id}: no ranked hypotheses, skipped")
                continue
            for index, h in enumerate(leaders, start=1):
                baseline = await single_shot(ws, run, goal)
                sides = [("system", as_prose(h)), ("baseline", baseline)]
                rng.shuffle(sides)
                packet_id = f"{run.id[-6:]}-{index:02d}"
                (out / "packets" / f"{packet_id}.md").write_text(
                    "\n".join(
                        [
                            f"# Comparison {packet_id}",
                            "",
                            "## Research goal",
                            "",
                            goal.text,
                            *(
                                ["", "Constraints:", *[f"- {c}" for c in goal.constraints]]
                                if goal.constraints
                                else []
                            ),
                            "",
                            "Both hypotheses below are unverified and have not been tested"
                            " experimentally.",
                            "",
                            "## Hypothesis A",
                            "",
                            sides[0][1],
                            "",
                            "## Hypothesis B",
                            "",
                            sides[1][1],
                            "",
                        ]
                    )
                )
                key.append(
                    {
                        "packet": packet_id,
                        "run": run.id,
                        "goal": goal.id,
                        "A": sides[0][0],
                        "B": sides[1][0],
                        "hypothesis_id": h.id,
                    }
                )
                written += 1
    finally:
        ws.close()
    (out / "key.json").write_text(json.dumps(key, indent=2) + "\n")
    print(f"{written} packet(s) in {out / 'packets'}; key in {out / 'key.json'} (reviewers must")
    print("not see the key)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True, help="A completed run id.")
    parser.add_argument("--top", type=int, default=3, help="Leaders per run to compare.")
    parser.add_argument("--seed", type=int, default=1, help="Seed for the A/B order.")
    return asyncio.run(build(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
