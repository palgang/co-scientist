"""Run status says why tasks failed (specs/001 FR-027)."""

from __future__ import annotations

from typing import Any

import pytest

from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.run import Budget, Run, RunConfiguration
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.views import status_payload, task_failures


def task(
    agent: AgentName,
    error: str | None,
    status: TaskStatus = TaskStatus.FAILED,
    **payload: Any,
) -> AgentTask:
    return AgentTask(run_id="run_1", agent=agent, status=status, error=error, payload=payload)


def test_failures_are_grouped_by_agent_kind_and_reason() -> None:
    no_budget = "no budget left for this call"
    tasks = [
        task(AgentName.META_REVIEW, no_budget, kind="feedback"),
        task(AgentName.META_REVIEW, no_budget, kind="overview"),
        task(AgentName.META_REVIEW, no_budget, kind="feedback"),
        task(AgentName.RANKING, None),
        # A task waiting for its next attempt has an error too, but it has not failed.
        task(AgentName.RANKING, "ProviderError: busy", TaskStatus.QUEUED),
        task(AgentName.RANKING, None, TaskStatus.DONE),
    ]
    assert task_failures(tasks) == [
        {"agent": "meta_review", "kind": "feedback", "reason": no_budget, "count": 2},
        {"agent": "meta_review", "kind": "overview", "reason": no_budget, "count": 1},
        {"agent": "ranking", "kind": None, "reason": "no reason recorded", "count": 1},
    ]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            "InvalidOutputError: reflection: model output did not match ReviewOutput: "
            "1 validation error for ReviewOutput\nscores\n  Field required "
            "[type=missing, input_value={'critique': 'secret mechanism'}, input_type=dict]",
            "InvalidOutputError: reflection: model output did not match ReviewOutput: "
            "1 validation error for ReviewOutput",
        ),
        (
            "RefusalError: reflection: model declined (it describes a secret mechanism)",
            "RefusalError: the model declined",
        ),
        ("TimeoutError: ", "TimeoutError"),
        ("ProviderError: " + "x" * 1000, "ProviderError: " + "x" * 284 + "…"),
    ],
)
def test_a_reason_is_short_and_never_quotes_model_output(error: str, reason: str) -> None:
    [failure] = task_failures([task(AgentName.REFLECTION, error)])
    assert failure["reason"] == reason


def test_the_status_payload_lists_failures(memory: SQLiteMemory) -> None:
    run = Run(
        goal_id="g",
        config=RunConfiguration(goal_id="g", budget=Budget(max_iterations=1), default_model="m"),
    )
    memory.put(run)
    assert status_payload(memory, run)["task_failures"] == []
    memory.put(task(AgentName.EVOLUTION, "ValueError: x").model_copy(update={"run_id": run.id}))
    assert [f["agent"] for f in status_payload(memory, run)["task_failures"]] == ["evolution"]
