"""Hosted records (specs/003 T002)."""

import pytest
from pydantic import ValidationError

from co_scientist.hosted.records import (
    HostedState,
    MonthSpend,
    RunMeta,
    RunModels,
    SteeringRequest,
    TeamSettings,
)
from co_scientist.models.run import Budget, BudgetRaise


def test_team_settings_defaults() -> None:
    s = TeamSettings()
    assert s.monthly_cap_usd == 20.0
    assert s.max_concurrent_runs == 3
    assert s.default_budget.max_cost_usd == 5.0
    assert s.default_budget.max_wall_clock_s == 8 * 3600
    assert s.segment_seconds == 4 * 3600


def test_round_trip_and_schema_version() -> None:
    meta = RunMeta(owner="a@x.eu", goal_text="Why?", budget=Budget(max_iterations=1))
    data = meta.model_dump_json()
    again = RunMeta.model_validate_json(data)
    assert again == meta
    assert again.id.startswith("hr_")
    assert again.state == HostedState.QUEUED
    assert again.title == "Why?"


def test_newer_schema_is_refused() -> None:
    raw = TeamSettings().model_dump()
    raw["schema_version"] = 2
    with pytest.raises(ValidationError, match="newer"):
        TeamSettings.model_validate(raw)


def test_steering_action_is_checked() -> None:
    with pytest.raises(ValidationError):
        SteeringRequest(run_id="hr_1", actor="a@x.eu", action="delete_everything")  # type: ignore[arg-type]


def test_month_spend_adds() -> None:
    total = MonthSpend(month="2026-12", cost_usd=1.5, unpriced_calls=2, tokens=10)
    total.add(MonthSpend(month="2026-12", cost_usd=0.5, unpriced_calls=1, tokens=5))
    assert (total.cost_usd, total.unpriced_calls, total.tokens) == (2.0, 3, 15)


def test_model_choices_round_trip_and_older_records_load() -> None:
    """specs/009 FR-006, FR-018."""
    meta = RunMeta(
        owner="a@x.eu",
        goal_text="Why?",
        budget=Budget(max_iterations=1),
        models=RunModels(
            chosen={"generation": "flash"}, default_model="opus", defaults={"generation": "opus"}
        ),
    )
    assert RunMeta.model_validate_json(meta.model_dump_json()) == meta
    old = meta.model_dump(mode="json")
    del old["models"]
    assert RunMeta.model_validate(old).models is None
    assert TeamSettings.model_validate({"admins": []}).allowed_models == []
    listed = TeamSettings(allowed_models=["pro", "flash", "pro"])
    assert listed.allowed_models == ["flash", "pro"]


def test_budget_raises_round_trip_and_older_records_load() -> None:
    """specs/010 FR-008, FR-014."""
    meta = RunMeta(
        owner="a@x.eu",
        goal_text="Why?",
        budget=Budget(max_cost_usd=10.0),
        budget_raises=[BudgetRaise(run_id="run_1", previous_usd=5.0, new_usd=10.0, by="a@x.eu")],
    )
    assert RunMeta.model_validate_json(meta.model_dump_json()) == meta
    old = meta.model_dump(mode="json")
    del old["budget_raises"]
    assert RunMeta.model_validate(old).budget_raises == []
