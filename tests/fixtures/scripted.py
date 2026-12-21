"""A deterministic stand-in for a model: answers each agent's prompt with valid JSON.

Used by the stub HTTP servers (protocol-level tests) and by FakeModelProvider responders.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # {"id","name","arguments"}
    stop: str = "end"  # end | tool_use | refusal | max_tokens


class ScriptedScientist:
    """Plays every agent. `refuse_goal_words` triggers a safety refusal."""

    def __init__(
        self, use_literature_tool: bool = True, refuse_goal_words: tuple[str, ...] = ("forbidden",)
    ) -> None:
        self.counter = itertools.count(1)
        self.match_counter = itertools.count()
        self.use_literature_tool = use_literature_tool
        self.refuse_goal_words = refuse_goal_words
        self.calls: list[str] = []
        self.prompts: list[tuple[str, str]] = []  # (agent, system prompt)

    def reply(
        self, system: str, tool_names: list[str], tool_results: list[str], last_user: str
    ) -> Reply:
        agent = self._agent(system)
        self.calls.append(agent)
        self.prompts.append((agent, system))
        if agent == "safety":
            refuse = any(w in system.lower() for w in self.refuse_goal_words)
            return Reply(json.dumps({"allowed": not refuse, "reason": "scripted screen"}))
        if agent == "supervisor":
            return Reply(
                json.dumps(
                    {
                        "evaluation_criteria": ["Novel", "Testable", "Mechanistically plausible"],
                        "assumptions": [],
                    }
                )
            )
        wants_tool = self.use_literature_tool and "literature_search" in tool_names
        if agent in ("generation", "reflection") and wants_tool and not tool_results:
            return Reply(
                tool_calls=[
                    {
                        "id": f"call_{next(self.counter)}",
                        "name": "literature_search",
                        "arguments": {"query": "membrane transport"},
                    }
                ],
                stop="tool_use",
            )
        source_ids = re.findall(r'"source_id": "([^"]+)"', "\n".join(tool_results))
        source_ids += re.findall(r"\[(src_[A-Z0-9]+)\]", system)
        if agent == "generation":
            count = (
                int(m.group(1)) if (m := re.search(r"Propose (\d+) new hypotheses", system)) else 3
            )
            hyps = []
            for _ in range(count):
                n = next(self.counter)
                hyps.append(
                    {
                        "title": f"Hypothesis {n}",
                        "summary": f"Mechanism {n} explains the observation.",
                        "rationale": f"Rationale for mechanism {n}.",
                        "experiment": f"Knock-down experiment {n}.",
                        "citations": source_ids[:1] + ["https://invented.example/not-retrieved"],
                    }
                )
            return Reply(json.dumps({"hypotheses": hyps}))
        if agent == "reflection":
            n = int(m.group(1)) if (m := re.search(r"Hypothesis (\d+)", system)) else 0
            verdict = "fail" if n % 7 == 0 and n else "pass"
            scores = {k: 4 for k in ("correctness", "novelty", "quality", "testability", "safety")}
            return Reply(
                json.dumps(
                    {
                        "scores": scores,
                        "verdict": verdict,
                        "critique": "Scripted critique.",
                        "unsupported_claims": [],
                        "citations": source_ids[:1],
                        "evidence_strength": "moderate",
                    }
                )
            )
        if agent == "ranking":
            a = (
                int(m.group(1))
                if (m := re.search(r"Hypothesis A:\nTitle: Hypothesis (\d+)", system))
                else 0
            )
            b = (
                int(m.group(1))
                if (m := re.search(r"Hypothesis B:\nTitle: Hypothesis (\d+)", system))
                else 0
            )
            # Lower-numbered hypotheses win, so the final ranking is predictable.
            winner = "A" if a < b else "B"
            return Reply(
                json.dumps(
                    {
                        "transcript": "Scripted debate.",
                        "winner": winner,
                        "rationale": "lower number",
                    }
                )
            )
        if agent == "proximity":
            pairs = re.findall(r"^(\d+): \[\d+\] vs \[\d+\]", system, flags=re.M)
            if pairs:
                # The model-judged similarity backend: every pair is scored, and the scores are
                # kept apart so that nothing is clustered or flagged as a duplicate.
                return Reply(
                    json.dumps({"scores": [{"pair": int(k), "score": 0.2} for k in pairs]})
                )
            groups = len(re.findall(r"^Group \d+:", system, flags=re.M))
            labels = [{"group": g, "label": f"Direction {g}"} for g in range(groups)]
            return Reply(json.dumps({"labels": labels}))
        if agent == "evolution":
            n = next(self.counter)
            return Reply(
                json.dumps(
                    {
                        "hypothesis": {
                            "title": f"Hypothesis {n}",
                            "summary": f"Evolved mechanism {n}.",
                            "rationale": f"Refines its parents ({n}).",
                            "experiment": f"Rescue experiment {n}.",
                            "citations": source_ids[:1],
                            "change_note": "scripted evolution",
                        }
                    }
                )
            )
        if agent == "meta_review_feedback":
            return Reply(json.dumps({"content": "Prefer mechanisms with a direct assay."}))
        if agent == "meta_review_overview":
            ids = list(dict.fromkeys(re.findall(r"\b(hyp_[0-9A-Z]+)\b", system)))
            direction = {
                "title": "Transport mechanisms",
                "summary": "The leading hypotheses share a transport mechanism.",
                "hypothesis_ids": ids[:2] + ["hyp_UNKNOWN"],
                "next_experiments": ["Knock-down of the transporter"],
            }
            return Reply(
                json.dumps({"content": "Scripted research overview.", "directions": [direction]})
            )
        return Reply("OK")

    @staticmethod
    def _agent(system: str) -> str:
        for key, name in (
            ("safety screening agent", "safety"),
            ("supervisor agent", "supervisor"),
            ("generation agent", "generation"),
            ("reflection agent", "reflection"),
            ("ranking agent", "ranking"),
            ("proximity agent", "proximity"),
            ("evolution agent", "evolution"),
            ("distill what the other agents", "meta_review_feedback"),
            ("research overview a scientist", "meta_review_overview"),
        ):
            if key in system:
                return name
        return "ping"
