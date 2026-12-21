"""SourceRecord, AgentTask and ModelCallRecord (data-model.md)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import Field

from co_scientist.models.base import AgentName, Record, utcnow


class SourceKind(StrEnum):
    """What kind of work a source is (specs/007 FR-005)."""

    PEER_REVIEWED = "peer_reviewed"
    PREPRINT = "preprint"
    WEB = "web"
    LOCAL = "local"
    UNKNOWN = "unknown"


class DoiCheck(StrEnum):
    """Result of checking a cited source's DOI against Crossref (specs/007 FR-010)."""

    VERIFIED = "verified"
    MISMATCH = "mismatch"
    NOT_FOUND = "not_found"
    NOT_CHECKED = "not_checked"


class SourceRecord(Record):
    KIND: ClassVar[str] = "source"
    ID_PREFIX: ClassVar[str] = "src"

    run_id: str
    url: str
    title: str = ""
    retrieved_at: datetime = Field(default_factory=utcnow)
    excerpt: str = ""
    # specs/007: defaults keep records from earlier versions readable (FR-017).
    kind: SourceKind = SourceKind.UNKNOWN
    retracted: bool = False
    doi: str | None = None
    doi_check: DoiCheck = DoiCheck.NOT_CHECKED
    # The search service that returned it ("Europe PMC", "OpenAlex", "arXiv", ...); empty for
    # provider web search and records from earlier versions.
    retrieved_from: str = ""


class TaskStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class AgentTask(Record):
    KIND: ClassVar[str] = "task"
    ID_PREFIX: ClassVar[str] = "task"

    run_id: str
    agent: AgentName
    payload: dict[str, Any] = Field(default_factory=dict)
    status: TaskStatus = TaskStatus.QUEUED
    attempts: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1)
    error: str | None = None
    priority: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ModelCallRecord(Record):
    KIND: ClassVar[str] = "model_call"
    ID_PREFIX: ClassVar[str] = "call"

    run_id: str | None = None
    task_id: str | None = None
    agent: AgentName
    model_profile: str
    provider: str
    model: str  # as served, when the endpoint reports it
    endpoint_host: str | None = None
    # Gateway route and region (specs/002 FR-A11). Optional, so older records still load.
    publisher: str | None = None
    requested_model: str | None = None
    location: str | None = None
    region_class: str | None = None
    usage_reported: bool = True
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    duration_ms: int = 0
    stop_reason: str = ""
    structured_output_mode: str | None = None
    dropped_settings: list[str] = Field(default_factory=list)
    estimated_cost_usd: float | None = None
    error: str | None = None
