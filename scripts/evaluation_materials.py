"""Build the blinded comparison packets for the SC-004 expert evaluation (docs/evaluation.md).

For each completed run it writes one packet per comparison: the run's top hypothesis against a
single-shot answer to the same goal from the same model profile, with provenance stripped, the
two sides labelled A and B in a randomised order, and a separate key file that is not given to
the reviewers.

    uv run python scripts/evaluation_materials.py --workspace ./ws --out ./evaluation/round-1 \
        --run run_01... --run run_02... --top 3

With `--pair` it compares two runs instead, one with literature search and one planned with
`run plan --no-literature`, by rank and without any model call (specs/008):

    uv run python scripts/evaluation_materials.py --workspace ./ws --out ./evaluation/sources-1 \
        --pair run_ON... run_OFF... --top 3

The key file holds the assignment of A and B. Keep it out of the reviewers' folder.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from co_scientist.models.base import AgentName  # noqa: E402
from co_scientist.models.goal import ResearchGoal  # noqa: E402
from co_scientist.models.hypothesis import (  # noqa: E402
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
)
from co_scientist.models.run import (  # noqa: E402
    LiteratureSourceKind,
    Run,
    RunStatus,
    StopReason,
)
from co_scientist.providers.base import Message  # noqa: E402
from co_scientist.providers.registry import ProviderRegistry, plan_agents  # noqa: E402
from co_scientist.references import SOURCE_ID  # noqa: E402
from co_scientist.workspace import Workspace  # noqa: E402

# Characters of an address, allowing one level of brackets and no closing punctuation.
_ADDRESS = r"(?:[^\s()\[\]<>,;]|\([^\s()]*\))+(?<![.:])"
_REFERENCE = rf"(?:{SOURCE_ID.pattern}|https?://{_ADDRESS}|(?:doi:\s*)?\b10\.\d{{4,9}}/{_ADDRESS})"
_MARKDOWN_LINK = re.compile(rf"\[([^\]]+)\]\(https?://{_ADDRESS}\)", re.IGNORECASE)
_BRACKETED = re.compile(
    rf"\s*[\[(]\s*{_REFERENCE}(?:\s*[,;]\s*{_REFERENCE})*\s*[\])]", re.IGNORECASE
)
_BARE = re.compile(rf"\s*{_REFERENCE}", re.IGNORECASE)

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


def without_references(text: str) -> str:
    """The text without source ids, web addresses and DOIs, which only a search-on run has."""
    for pattern, replacement in ((_MARKDOWN_LINK, r"\1"), (_BRACKETED, ""), (_BARE, "")):
        text = pattern.sub(replacement, text)
    return text


def packet_text(packet_id: str, goal: ResearchGoal, a: str, b: str) -> str:
    constraints = ["", "Constraints:", *[f"- {c}" for c in goal.constraints]]
    return "\n".join(
        [
            f"# Comparison {packet_id}",
            "",
            "## Research goal",
            "",
            goal.text,
            *(constraints if goal.constraints else []),
            "",
            "Both hypotheses below are unverified and have not been tested experimentally.",
            "",
            "## Hypothesis A",
            "",
            a,
            "",
            "## Hypothesis B",
            "",
            b,
            "",
        ]
    )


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


def system_hypotheses(ws: Workspace, run: Run, count: int) -> list[Hypothesis]:
    """The run's leaders without the scientist's own, which are the same in every run."""
    ranked = top_hypotheses(ws, run, sys.maxsize)
    return [h for h in ranked if h.author == HypothesisAuthor.AGENT][:count]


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
                    packet_text(packet_id, goal, sides[0][1], sides[1][1])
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
    write_key(out, key, written)
    return 0


def write_key(out: Path, key: list[dict[str, Any]], written: int) -> None:
    (out / "key.json").write_text(json.dumps(key, indent=2) + "\n")
    print(f"{written} packet(s) in {out / 'packets'}; key in {out / 'key.json'} (reviewers must")
    print("not see the key)")


def pair_problems(ws: Workspace, on: Run, off: Run) -> list[str]:
    """Why these two runs are not a fair search-on against search-off pair (specs/008 FR-008)."""
    problems = []
    none = LiteratureSourceKind.NONE
    if on.config.literature_source.source == none:
        problems.append(
            f"{on.id}: the first run of a pair must search, but has literature search off"
        )
    if off.config.literature_source.source != none:
        problems.append(
            f"{off.id}: the second run of a pair must not search, but has literature search on"
        )
    for run in (on, off):
        if run.status != RunStatus.COMPLETED:
            problems.append(f"{run.id}: is {run.status.value}, not completed")
        if run.stop_reason == StopReason.BUDGET:
            problems.append(f"{run.id}: stopped on its budget")
    if on.goal_id != off.goal_id:
        problems.append(f"{on.id} and {off.id}: different goals")
    # Assumptions are planning notes that no agent reads, so they may differ.
    ignored = {"goal_id", "literature_source", "assumptions"}
    ours, theirs = (run.config.model_dump(mode="json", exclude=ignored) for run in (on, off))
    problems += [
        f"{on.id} and {off.id}: different {name}" for name in ours if ours[name] != theirs[name]
    ]
    if not any(h.citations for h in ws.memory.list(Hypothesis, run_id=on.id)):
        problems.append(f"{on.id}: cited no source")
    return problems


def build_pairs(args: argparse.Namespace) -> int:
    """Packets of a search-on run against a search-off run, matched by rank (specs/008 FR-007)."""
    ws = Workspace.open(args.workspace, args.config)
    rng = random.Random(args.seed)
    out: Path = args.out
    packets: dict[str, str] = {}
    key: list[dict[str, Any]] = []
    try:
        pairs = [(ws.memory.get(Run, on), ws.memory.get(Run, off)) for on, off in args.pair]
        problems = [p for on, off in pairs for p in pair_problems(ws, on, off)]
        if problems:
            print("No packets written:")
            print("\n".join(f"- {p}" for p in problems))
            return 1
        for number, (on, off) in enumerate(pairs, start=1):
            goal = ws.memory.get(ResearchGoal, on.config.goal_id)
            leaders = [system_hypotheses(ws, run, args.top) for run in (on, off)]
            used = min(len(found) for found in leaders)
            if used < args.top:
                print(f"{on.id} and {off.id}: only {used} of {args.top} ranks could be paired")
            for rank, (with_search, without) in enumerate(zip(*leaders, strict=False), start=1):
                sides = [("search_on", with_search), ("search_off", without)]
                rng.shuffle(sides)
                (a_side, a), (b_side, b) = sides
                # Numbered, not named after a run: a run id would tell the reviewers which it is.
                packet_id = f"{number:02d}-{rank:02d}"
                packets[packet_id] = packet_text(
                    packet_id,
                    goal,
                    without_references(as_prose(a)),
                    without_references(as_prose(b)),
                )
                key.append(
                    {
                        "packet": packet_id,
                        "goal": goal.id,
                        "rank": rank,
                        "A": a_side,
                        "B": b_side,
                        "A_hypothesis_id": a.id,
                        "B_hypothesis_id": b.id,
                        "search_on_run": on.id,
                        "search_off_run": off.id,
                    }
                )
    finally:
        ws.close()
    (out / "packets").mkdir(parents=True, exist_ok=True)
    for packet_id, text in packets.items():
        (out / "packets" / f"{packet_id}.md").write_text(text)
    write_key(out, key, len(packets))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("."))
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", action="append", help="A completed run id.")
    source.add_argument(
        "--pair",
        action="append",
        nargs=2,
        metavar=("SEARCH_ON", "SEARCH_OFF"),
        help="Two completed runs on one goal, with and without literature search.",
    )
    parser.add_argument("--top", type=int, default=3, help="Leaders per run to compare.")
    parser.add_argument("--seed", type=int, default=1, help="Seed for the A/B order.")
    args = parser.parse_args()
    return build_pairs(args) if args.pair else asyncio.run(build(args))


if __name__ == "__main__":
    raise SystemExit(main())
