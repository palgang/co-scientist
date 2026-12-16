from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.models.base import AgentName
from co_scientist.models.telemetry import AgentTask, TaskStatus
from co_scientist.supervisor.task_queue import TaskQueue


def claimed(queue: TaskQueue, task: AgentTask) -> AgentTask:
    """Claim a task that is expected to still be queued."""
    taken = queue.claim(task)
    assert taken is not None
    return taken


def test_priority_then_fifo(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    low = q.enqueue(AgentName.RANKING)
    high = q.enqueue(AgentName.REFLECTION, priority=2)
    assert q.peek() is not None and q.peek().id == high.id  # type: ignore[union-attr]
    claimed(q, high)
    assert q.peek().id == low.id  # type: ignore[union-attr]


def test_retry_until_max_attempts(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1", max_attempts=2)
    task = claimed(q, q.enqueue(AgentName.GENERATION, {"count": 3}))
    assert q.fail(task, "boom") is True
    assert task.status == TaskStatus.QUEUED
    task = claimed(q, task)
    assert q.fail(task, "boom again") is False
    assert task.status == TaskStatus.FAILED and task.attempts == 2


def test_non_retryable_fails_immediately(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    task = claimed(q, q.enqueue(AgentName.REFLECTION))
    assert q.fail(task, "refused", retryable=False) is False
    assert task.status == TaskStatus.FAILED


def test_requeue_running_on_resume(memory: SQLiteMemory) -> None:
    q = TaskQueue(memory, "run_1")
    task = claimed(q, q.enqueue(AgentName.RANKING))
    done = claimed(q, q.enqueue(AgentName.RANKING))
    q.complete(done)
    fresh = TaskQueue(memory, "run_1")  # as after a crash
    assert fresh.requeue_running() == 1
    reloaded = [t for t in fresh.tasks() if t.id == task.id][0]
    assert reloaded.status == TaskStatus.QUEUED and reloaded.attempts == 0
    assert fresh.counts()["ranking"] == {"queued": 1, "done": 1}


def test_a_cancelled_task_cannot_be_claimed(memory: SQLiteMemory) -> None:
    """The scientist can fail a queued task from another process after it was chosen."""
    q = TaskQueue(memory, "run_1")
    task = q.enqueue(AgentName.REFLECTION)
    cancelled = memory.get(AgentTask, task.id)
    q.fail(cancelled, "rejected by the scientist", retryable=False)

    assert q.claim(task) is None
    assert memory.get(AgentTask, task.id).status == TaskStatus.FAILED
    assert memory.get(AgentTask, task.id).attempts == 0
