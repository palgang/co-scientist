"""Run export as Markdown or JSON (FR-014, FR-015).

Every hypothesis in an export is labelled as unverified, and every citation is either a retrieved
source with its URL or is marked as unverified (Constitution II).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from co_scientist.literature.credibility import source_facts
from co_scientist.memory.store import ContextMemory
from co_scientist.models.goal import ResearchGoal
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.review import Review, ReviewVerdict
from co_scientist.models.run import Run
from co_scientist.models.telemetry import ModelCallRecord, SourceRecord
from co_scientist.models.tournament import Cluster, MetaReview, TournamentMatch, current_clusters
from co_scientist.references import (
    hypothesis_names,
    link_references,
    markdown_url,
    truncate,
)

UNVERIFIED_NOTE = (
    "All hypotheses below are machine-generated and unverified. They have not been validated "
    "experimentally and must be checked by a qualified scientist before use."
)

OVERVIEW = "overview"


@dataclass
class RunExport:
    run: Run
    goal: ResearchGoal
    ranked: list[Hypothesis]
    other: list[Hypothesis]
    reviews: dict[str, list[Review]]
    matches: list[TournamentMatch]
    sources: dict[str, SourceRecord]
    clusters: list[Cluster]
    overview: MetaReview | None
    feedback: list[MetaReview]
    non_eu: list[dict[str, Any]]
    names: dict[str, str]  # what text calls each visible hypothesis (specs/005 FR-R07)


def non_eu_processing(calls: list[ModelCallRecord]) -> list[dict[str, Any]]:
    """Each non-EU route a run used, with its call count (specs/002 FR-A09)."""
    counts: dict[tuple[str, str], int] = {}
    for call in calls:
        if call.region_class == "non_eu":
            key = (call.requested_model or call.model, call.location or "unknown")
            counts[key] = counts.get(key, 0) + 1
    return [
        {"model": model, "location": location, "calls": n}
        for (model, location), n in sorted(counts.items())
    ]


def collect(memory: ContextMemory, run_id: str) -> RunExport:
    run = memory.get(Run, run_id)
    goal = memory.get(ResearchGoal, run.goal_id)
    hyps = memory.list(Hypothesis, run_id=run_id)
    withheld, _ = _withholding(memory, run_id, hyps)
    visible = [h for h in hyps if h.id not in withheld]
    ranked = sorted(
        (h for h in visible if h.status == HypothesisStatus.RANKED),
        key=lambda h: (-(h.elo or 0.0), h.id),
    )
    other = [h for h in visible if h.status != HypothesisStatus.RANKED]
    reviews: dict[str, list[Review]] = {}
    for review in memory.list(Review, run_id=run_id):
        if review.hypothesis_id in withheld:
            continue
        reviews.setdefault(review.hypothesis_id, []).append(review)
    sources = {s.id: s for s in memory.list(SourceRecord, run_id=run_id)}
    metas = visible_meta_reviews(memory, run_id, hyps)
    overviews = [m for m in metas if m.kind == OVERVIEW]
    return RunExport(
        run=run,
        goal=goal,
        ranked=ranked,
        other=other,
        reviews=reviews,
        matches=[
            m
            for m in memory.list(TournamentMatch, run_id=run_id)
            if m.a_id not in withheld and m.b_id not in withheld
        ],
        sources=sources,
        clusters=[
            c
            for c in current_clusters(memory.list(Cluster, run_id=run_id), hyps)
            if not any(m in withheld for m in c.member_ids)
        ],
        overview=overviews[-1] if overviews else None,
        feedback=[m for m in metas if m.kind != OVERVIEW],
        non_eu=non_eu_processing(memory.list(ModelCallRecord, run_id=run_id)),
        names=hypothesis_names(visible, sources),
    )


def _withholding(
    memory: ContextMemory, run_id: str, hyps: list[Hypothesis]
) -> tuple[set[str], datetime | None]:
    """The run's withheld hypothesis ids, and when the latest withholding happened."""
    # FR-021: withheld hypotheses are kept out of exports entirely, and so is any
    # review or match transcript that refers to one.
    withheld = {h.id for h in hyps if h.status == HypothesisStatus.WITHHELD}
    # A hypothesis flagged unsafe is withheld by a control the supervisor applies between loop
    # passes, so for a moment the status alone still says ranked. The export reads the reviews
    # too, so a run exported inside that window cannot leak it.
    unsafe_reviews = [
        r for r in memory.list(Review, run_id=run_id) if r.verdict == ReviewVerdict.UNSAFE
    ]
    withheld |= {r.hypothesis_id for r in unsafe_reviews}
    # When the withholding control has not been applied yet the hypothesis has not been
    # touched, so its own timestamp is older than the review that condemns it. The review's
    # time counts too, or an overview written inside that window would survive with the
    # flagged mechanism still in its prose.
    withheld_at = [h.updated_at for h in hyps if h.id in withheld]
    withheld_at += [r.created_at for r in unsafe_reviews]
    return withheld, max(withheld_at) if withheld_at else None


def visible_meta_reviews(
    memory: ContextMemory, run_id: str, hyps: list[Hypothesis] | None = None
) -> list[MetaReview]:
    """The run's meta-reviews as an export may show them (FR-021), in stored order.

    A hypothesis can be withheld after a meta-review wrote about it, and prose cannot be
    filtered by id. Any meta-review older than the withholding is dropped whole, and withheld
    ids are removed from the directions of the rest. The hosted run page reads them through
    this function too (specs/006 FR-005).
    """
    if hyps is None:
        hyps = memory.list(Hypothesis, run_id=run_id)
    withheld, last_withholding = _withholding(memory, run_id, hyps)
    metas = [
        m
        for m in memory.list(MetaReview, run_id=run_id)
        if last_withholding is None or m.created_at >= last_withholding
    ]
    for meta in metas:
        meta.directions = [
            d.model_copy(
                update={"hypothesis_ids": [h for h in d.hypothesis_ids if h not in withheld]}
            )
            for d in meta.directions
        ]
    return metas


# How a profile reaches its model: never sent to a browser (specs/009 FR-017).
CONNECTION_KEYS = {"project_id", "base_url", "api_key_env"}


def to_json(data: RunExport, hide_connections: bool = False) -> str:
    """The export as JSON. The team API hides each profile's connection details."""

    def dump(records: list[Any]) -> list[Any]:
        return [r.model_dump(mode="json") for r in records]

    run = data.run.model_dump(mode="json")
    if hide_connections:
        for profile in run["config"]["profiles"].values():
            for key in CONNECTION_KEYS:
                profile.pop(key, None)
    payload = {
        "notice": UNVERIFIED_NOTE,
        "run": run,
        # seed_hypotheses can hold a scientist's raw seed text, including one later
        # withheld; visible hypotheses are exported separately, so drop it (FR-021).
        "goal": {
            k: v for k, v in data.goal.model_dump(mode="json").items() if k != "seed_hypotheses"
        },
        "overview": data.overview.model_dump(mode="json") if data.overview else None,
        "hypotheses": [
            {
                "rank": index + 1,
                "verified": False,
                **h.model_dump(mode="json"),
                "reviews": dump(data.reviews.get(h.id, [])),
            }
            for index, h in enumerate(data.ranked)
        ],
        "not_ranked": [{"verified": False, **h.model_dump(mode="json")} for h in data.other],
        "clusters": dump(data.clusters),
        "matches": dump(data.matches),
        "sources": dump(list(data.sources.values())),
        "feedback": dump(data.feedback),
        "non_eu_processing": data.non_eu,
    }
    return json.dumps(payload, indent=2, default=str) + "\n"


def _citation(data: RunExport, ref: str) -> str:
    source = data.sources.get(ref)
    if source is None:
        return f"{_readable(data, ref)} (unverified: not retrieved during the run)"
    title = source.title or source.url or source.id
    shown = f"[{title}]({markdown_url(source.url)})" if source.url else title
    return f"{shown} ({source_facts(source)})"


def _readable(data: RunExport, text: str) -> str:
    """Model-written text with source and hypothesis ids shown by name (specs/005)."""
    return link_references(text, data.sources, data.names, "markdown")


def to_markdown(data: RunExport) -> str:
    run, goal = data.run, data.goal
    titles = {
        h.id: _readable(data, h.title or truncate(h.summary, 80)) for h in data.ranked + data.other
    }
    lines = [
        f"# Co-Scientist results: {goal.text.splitlines()[0][:120]}",
        "",
        f"> **Unverified hypotheses.** {UNVERIFIED_NOTE}",
        "",
        f"- Run: `{run.id}` ({run.status.value}"
        + (f", {run.stop_reason.value}" if run.stop_reason else "")
        + ")",
        f"- Iterations completed: {run.iteration}",
        f"- Ranked hypotheses: {len(data.ranked)}; tournament matches: {len(data.matches)}",
        f"- Tokens: {run.usage.tokens}; estimated cost: ${run.usage.cost_usd:.2f}"
        + (
            f" ({run.usage.cost_unknown_calls} call(s) without pricing)"
            if run.usage.cost_unknown_calls
            else ""
        ),
        "",
    ]
    if data.non_eu:
        lines += [
            "**Non-EU processing.** Some model calls of this run were processed outside "
            "the EU, on routes an administrator allow-listed:",
            "",
        ]
        lines += [f"- {r['model']} at {r['location']} ({r['calls']} call(s))" for r in data.non_eu]
        lines.append("")
    lines += [
        "## Research goal",
        "",
        goal.text,
        "",
    ]
    if data.overview is not None:
        lines += ["## Research overview", "", _readable(data, data.overview.content), ""]
        for direction in data.overview.directions:
            lines += [
                f"### {_readable(data, direction.title)}",
                "",
                _readable(data, direction.summary),
                "",
            ]
            for hid in direction.hypothesis_ids:
                lines.append(f"- {titles.get(hid, hid)} (`{hid}`)")
            if direction.next_experiments:
                lines += ["", "Suggested next experiments:", ""]
                lines += [f"- {_readable(data, e)}" for e in direction.next_experiments]
            lines.append("")
    lines += ["## Ranked hypotheses", ""]
    for index, h in enumerate(data.ranked, start=1):
        elo = f"{h.elo:.0f}" if h.elo is not None else "-"
        lines += [
            f"### {index}. {titles[h.id]}",
            "",
            f"`{h.id}` · Elo {elo} · {h.matches_played} match(es) · "
            f"{h.provenance.method} · unverified",
            "",
            _readable(data, h.summary),
            "",
        ]
        if h.rationale:
            lines += ["**Rationale.** " + _readable(data, h.rationale), ""]
        if h.experiment:
            lines += ["**Proposed experiment.** " + _readable(data, h.experiment), ""]
        if h.provenance.parent_ids:
            parents = ", ".join(f"`{p}`" for p in h.provenance.parent_ids)
            lines += [f"Evolved from {parents}.", ""]
        if h.citations:
            lines += ["Sources:", ""]
            lines += [f"- {_citation(data, ref)}" for ref in h.citations]
            lines.append("")
        reviews = data.reviews.get(h.id, [])
        if reviews:
            lines += ["Reviews:", ""]
            lines += [
                f"- {r.kind.value} ({r.verdict.value}"
                + (f", evidence: {r.evidence_strength.value}" if r.evidence_strength else "")
                + "): "
                + _readable(data, truncate(r.critique.strip(), 400))
                for r in reviews
            ]
            lines.append("")
        lines.append(
            f"_Model: {h.provenance.model_profile} ({h.provenance.provider}: "
            f"{h.provenance.model}); prompt {h.provenance.prompt_version}._"
        )
        lines.append("")
    if data.other:
        lines += ["## Not ranked", ""]
        for h in data.other:
            reason = f": {h.status_reason}" if h.status_reason else ""
            lines.append(f"- `{h.id}` {titles[h.id]} ({h.status.value}{reason})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
