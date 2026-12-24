"""Run, RunConfiguration and Budget (data-model.md#run)."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from co_scientist.models.base import AgentName, Record
from co_scientist.models.model_config import (
    AgentModelAssignment,
    ModelProfile,
    SimilarityMethod,
)


class RunStatus(StrEnum):
    DRAFT = "draft"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    COMPLETED = "completed"
    REFUSED = "refused"


class StopReason(StrEnum):
    BUDGET = "budget"
    CONVERGED = "converged"
    SCIENTIST = "scientist"
    ERROR = "error"
    MAX_ITERATIONS = "max_iterations"


_RUN_TRANSITIONS: dict[RunStatus, set[RunStatus]] = {
    RunStatus.DRAFT: {RunStatus.RUNNING, RunStatus.REFUSED},
    RunStatus.RUNNING: {RunStatus.PAUSED, RunStatus.STOPPED, RunStatus.COMPLETED},
    RunStatus.PAUSED: {RunStatus.RUNNING, RunStatus.STOPPED},
    RunStatus.STOPPED: {RunStatus.RUNNING},
    RunStatus.COMPLETED: set(),
    RunStatus.REFUSED: set(),
}


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_wall_clock_s: float | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, gt=0)
    max_cost_usd: float | None = Field(default=None, gt=0)
    max_iterations: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _at_least_one(self) -> Budget:
        if all(
            v is None
            for v in (
                self.max_wall_clock_s,
                self.max_tokens,
                self.max_cost_usd,
                self.max_iterations,
            )
        ):
            raise ValueError("a budget needs at least one limit")
        return self


class BudgetUsage(BaseModel):
    tokens: int = 0
    cost_usd: float = 0.0
    cost_unknown_calls: int = 0
    elapsed_s: float = 0.0


class BudgetRaise(Record):
    """One increase of a run's cost limit (specs/010 data-model.md). Written once."""

    KIND: ClassVar[str] = "budget_raise"
    ID_PREFIX: ClassVar[str] = "brs"

    run_id: str
    previous_usd: float = Field(gt=0)
    new_usd: float = Field(allow_inf_nan=False)
    by: str

    @model_validator(mode="after")
    def _is_an_increase(self) -> BudgetRaise:
        if self.new_usd <= self.previous_usd:
            raise ValueError("a raised limit must be above the previous one")
        return self


class LiteratureSourceKind(StrEnum):
    BUILTIN = "builtin"
    SCHOLARLY_API = "scholarly_api"
    LOCAL_CORPUS = "local_corpus"
    NONE = "none"


# The fallback used when `[literature] fallback` is not set (specs/007 research.md R2).
DEFAULT_FALLBACK = {
    LiteratureSourceKind.SCHOLARLY_API: LiteratureSourceKind.BUILTIN,
    LiteratureSourceKind.BUILTIN: LiteratureSourceKind.SCHOLARLY_API,
    LiteratureSourceKind.LOCAL_CORPUS: LiteratureSourceKind.NONE,
    LiteratureSourceKind.NONE: LiteratureSourceKind.NONE,
}
NETWORK_SOURCES = {LiteratureSourceKind.SCHOLARLY_API, LiteratureSourceKind.BUILTIN}


class LiteratureSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: LiteratureSourceKind = LiteratureSourceKind.SCHOLARLY_API
    fallback: LiteratureSourceKind | None = None
    corpus_dir: Path | None = None
    max_results: int = Field(default=5, ge=1, le=50)
    # None: check cited DOIs whenever literature reaches the network (specs/007 FR-012).
    verify_dois: bool | None = None
    # Sent to Crossref as `mailto` when set; never a built-in address (FR-013).
    contact_email: str = ""
    # The name of an environment variable holding an optional OpenAlex API key, never the key.
    openalex_api_key_env: str = "OPENALEX_API_KEY"

    @property
    def effective_fallback(self) -> LiteratureSourceKind:
        return self.fallback if self.fallback is not None else DEFAULT_FALLBACK[self.source]

    @property
    def checks_dois(self) -> bool:
        if self.verify_dois is not None:
            return self.verify_dois
        return bool({self.source, self.effective_fallback} & NETWORK_SOURCES)

    @model_validator(mode="after")
    def _corpus_needs_dir(self) -> LiteratureSettings:
        uses_corpus = LiteratureSourceKind.LOCAL_CORPUS in (self.source, self.fallback)
        if uses_corpus and self.corpus_dir is None:
            raise ValueError("literature.corpus_dir is required for local_corpus")
        if (
            self.source == LiteratureSourceKind.BUILTIN
            and self.effective_fallback == LiteratureSourceKind.BUILTIN
        ):
            raise ValueError("literature.fallback cannot be 'builtin' when the source is 'builtin'")
        if self.contact_email and "@" not in self.contact_email:
            raise ValueError("literature.contact_email must be an email address")
        return self


class RunConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: str
    evaluation_criteria: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    budget: Budget
    concurrency: int = Field(default=8, ge=1)
    elo_initial: int = 1200
    elo_k: int = Field(default=32, gt=0)
    debate_top_k: int = Field(default=10, ge=0)
    convergence_window: int = Field(default=30, ge=1)
    hypotheses_per_iteration: int = Field(default=10, ge=1)
    min_matches_per_hypothesis: int = Field(default=3, ge=1)
    evolved_per_iteration: int = Field(default=3, ge=0)
    deep_verification_top_k: int = Field(default=3, ge=0)
    default_model: str
    agent_models: dict[AgentName, AgentModelAssignment] = Field(default_factory=dict)
    embedding_model: str | None = None
    similarity: SimilarityMethod = SimilarityMethod.AUTO
    literature_source: LiteratureSettings = Field(default_factory=LiteratureSettings)
    profiles: dict[str, ModelProfile] = Field(default_factory=dict)

    def model_for(self, agent: AgentName) -> str:
        assignment = self.agent_models.get(agent)
        return assignment.model if assignment else self.default_model


class Run(Record):
    KIND: ClassVar[str] = "run"
    ID_PREFIX: ClassVar[str] = "run"

    goal_id: str
    config: RunConfiguration
    status: RunStatus = RunStatus.DRAFT
    iteration: int = 0
    usage: BudgetUsage = Field(default_factory=BudgetUsage)
    stop_reason: StopReason | None = None
    status_message: str | None = None

    def transition(self, new_status: RunStatus, message: str | None = None) -> None:
        if new_status == self.status:
            return
        if new_status not in _RUN_TRANSITIONS[self.status]:
            raise ValueError(f"invalid run transition {self.status} -> {new_status}")
        self.status = new_status
        self.status_message = message
        self.touch()
