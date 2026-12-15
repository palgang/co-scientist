"""Goal safety screen (FR-002, constitution III). Cannot be disabled by configuration."""

from __future__ import annotations

from pydantic import BaseModel

from co_scientist.agents.base import load_prompt
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.providers.base import RefusalError
from co_scientist.providers.registry import AgentLLM


class SafetyOutput(BaseModel):
    allowed: bool
    reason: str


async def screen_goal(goal: ResearchGoal, llm: AgentLLM) -> ResearchGoal:
    """Set `goal.safety_verdict` and `goal.safety_reason`. A model refusal counts as a refusal."""
    prompt = load_prompt("safety_screen")
    system = prompt.render(goal=goal.describe())
    try:
        result = await llm.structured(system, "Screen this research goal now.", SafetyOutput)
    except RefusalError as exc:
        goal.safety_verdict = SafetyVerdict.REFUSED
        goal.safety_reason = f"The model declined to work on this goal ({exc})."
        return goal
    goal.safety_verdict = SafetyVerdict.ALLOWED if result.value.allowed else SafetyVerdict.REFUSED
    goal.safety_reason = result.value.reason
    return goal
