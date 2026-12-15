from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.telemetry import TaskStatus
from co_scientist.supervisor.task_queue import TaskQueue


def test_priority_then_fifo(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    low = q.enqueue(AgentName.RANKING)
    high = q.enqueue(AgentName.REFLECTION, priority=2)
    assert q.peek() is not None and q.peek().id == high.id  # type: ignore[union-attr]
    q.claim(high)
    assert q.peek().id == low.id  # type: ignore[union-attr]


def test_retry_until_max_attempts(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1", max_attempts=2)
    task = q.enqueue(AgentName.GENERATION, {"count": 3})
    q.claim(task)
    assert q.fail(task, "boom") is True
    assert task.status == TaskStatus.QUEUED
    q.claim(task)
    assert q.fail(task, "boom again") is False
    assert task.status == TaskStatus.FAILED and task.attempts == 2


def test_non_retryable_fails_immediately(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    task = q.claim(q.enqueue(AgentName.REFLECTION))
    assert q.fail(task, "refused", retryable=False) is False
    assert task.status == TaskStatus.FAILED


def test_requeue_running_on_resume(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    task = q.claim(q.enqueue(AgentName.RANKING))
    done = q.claim(q.enqueue(AgentName.RANKING))
    q.complete(done)
    fresh = TaskQueue(memory, "run_1")  # as after a crash
    assert fresh.requeue_running() == 1
    reloaded = [t for t in fresh.tasks() if t.id == task.id][0]
    assert reloaded.status == TaskStatus.QUEUED and reloaded.attempts == 0
    assert fresh.counts()["ranking"] == {"queued": 1, "done": 1}
