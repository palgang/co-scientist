"""Persisted task queue with bounded retries (FR-013, FR-015)."""

from __future__ import annotations

from typing import Any

from co_scientist.memory.store import ContextMemory
from co_scientist.models.base import AgentName, utcnow
from co_scientist.models.telemetry import AgentTask, TaskStatus


class TaskQueue:
    """Every state change is written to ContextMemory before returning."""

    def __init__(self, memory: ContextMemory, run_id: str, max_attempts: int = 3) -> None:
        self.memory = memory
        self.run_id = run_id
        self.max_attempts = max_attempts

    def enqueue(
        self, agent: AgentName, payload: dict[str, Any] | None = None, priority: int = 0
    ) -> AgentTask:
        task = AgentTask(
            run_id=self.run_id,
            agent=agent,
            payload=payload or {},
            priority=priority,
            max_attempts=self.max_attempts,
        )
        self.memory.put(task)
        return task

    def tasks(self, status: TaskStatus | None = None) -> list[AgentTask]:
        tasks = self.memory.list(AgentTask, run_id=self.run_id)
        return [t for t in tasks if status is None or t.status == status]

    def queued(self) -> list[AgentTask]:
        return sorted(self.tasks(TaskStatus.QUEUED), key=lambda t: (-t.priority, t.created_at))

    def peek(self) -> AgentTask | None:
        queued = self.queued()
        return queued[0] if queued else None

    def claim(self, task: AgentTask) -> AgentTask | None:
        """Take a queued task, or None if it is no longer queued.

        The scientist can cancel a task from another process between the read that chose it and
        this write. The task is re-read inside the workspace's write lock, so a cancellation
        that committed first is seen here instead of being overwritten with RUNNING, which
        would charge a model call for work that is no longer wanted.
        """
        with self.memory.transaction():
            fresh = self.memory.find(AgentTask, task.id)
            if fresh is None or fresh.status != TaskStatus.QUEUED:
                return None
            fresh.status = TaskStatus.RUNNING
            fresh.attempts += 1
            fresh.started_at = utcnow()
            fresh.error = None
            self.memory.put(fresh)
            return fresh

    def complete(self, task: AgentTask) -> None:
        task.status = TaskStatus.DONE
        task.finished_at = utcnow()
        self.memory.put(task)

    def fail(self, task: AgentTask, error: str, retryable: bool = True) -> bool:
        """Record a failure. Returns True if the task was re-queued for another attempt."""
        task.error = error
        if retryable and task.attempts < task.max_attempts:
            task.status = TaskStatus.QUEUED
        else:
            task.status = TaskStatus.FAILED
            task.finished_at = utcnow()
        self.memory.put(task)
        return task.status == TaskStatus.QUEUED

    def requeue_running(self) -> int:
        """On resume: tasks left running by a crash go back to the queue."""
        count = 0
        for task in self.tasks(TaskStatus.RUNNING):
            task.status = TaskStatus.QUEUED
            task.attempts = max(0, task.attempts - 1)
            self.memory.put(task)
            count += 1
        return count

    def counts(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for task in self.tasks():
            per_agent = out.setdefault(task.agent.value, {})
            per_agent[task.status.value] = per_agent.get(task.status.value, 0) + 1
        return out
