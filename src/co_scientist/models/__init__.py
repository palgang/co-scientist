"""Persisted records. Field rules follow specs/001-hypothesis-engine/data-model.md."""

from co_scientist.models.base import AgentName, Record, new_id, utcnow
from co_scientist.models.goal import Attachment, ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import (
    Hypothesis,
    HypothesisAuthor,
    HypothesisStatus,
    Provenance,
    ScientistMark,
)
from co_scientist.models.model_config import (
    AgentModelAssignment,
    Capabilities,
    ModelKind,
    ModelProfile,
    ModelSettings,
    Pricing,
    ProviderName,
    StructuredOutputMode,
    ThinkingControl,
)
from co_scientist.models.review import Review, Reviewer, ReviewKind, ReviewVerdict
from co_scientist.models.run import (
    Budget,
    BudgetRaise,
    BudgetUsage,
    LiteratureSettings,
    LiteratureSourceKind,
    Run,
    RunConfiguration,
    RunStatus,
    StopReason,
)
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, SourceRecord, TaskStatus
from co_scientist.models.tournament import Cluster, MatchFormat, MetaReview, TournamentMatch

__all__ = [
    "AgentModelAssignment",
    "AgentName",
    "AgentTask",
    "Attachment",
    "Budget",
    "BudgetRaise",
    "BudgetUsage",
    "Capabilities",
    "Cluster",
    "Hypothesis",
    "HypothesisAuthor",
    "HypothesisStatus",
    "LiteratureSettings",
    "LiteratureSourceKind",
    "MatchFormat",
    "MetaReview",
    "ModelCallRecord",
    "ModelKind",
    "ModelProfile",
    "ModelSettings",
    "Pricing",
    "Provenance",
    "ProviderName",
    "Record",
    "ResearchGoal",
    "Review",
    "ReviewKind",
    "ReviewVerdict",
    "Reviewer",
    "Run",
    "RunConfiguration",
    "RunStatus",
    "SafetyVerdict",
    "ScientistMark",
    "SourceRecord",
    "StopReason",
    "StructuredOutputMode",
    "TaskStatus",
    "ThinkingControl",
    "TournamentMatch",
    "new_id",
    "utcnow",
]
