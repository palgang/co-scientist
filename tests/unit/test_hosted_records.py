"""Hosted records (specs/003 T002)."""

import pytest
from pydantic import ValidationError

from co_scientist.hosted.records import (
    HostedState,
    MonthSpend,
    RunMeta,
    SteeringRequest,
    TeamSettings,
)
from co_scientist.models.run import Budget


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
