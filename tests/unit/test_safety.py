import pytest

from co_scientist.models.base import AgentName
from co_scientist.models.goal import ResearchGoal, SafetyVerdict
from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.base import StopKind
from co_scientist.providers.fake import FakeModelProvider, RecordedResponse, Recording
from co_scientist.providers.registry import AgentLLM
from co_scientist.supervisor.safety import screen_goal

PROFILE = ModelProfile(name="c", provider="anthropic", model="claude-opus-5-5")


def llm_with(response: RecordedResponse) -> AgentLLM:
    provider = FakeModelProvider(
        PROFILE, [Recording(match="safety screening agent", responses=[response])]
    )
    return AgentLLM(AgentName.SAFETY, PROFILE, provider, ModelSettings(), lambda _: None)


@pytest.mark.parametrize(
    ("response", "verdict"),
    [
        (RecordedResponse(json={"allowed": True, "reason": "ok"}), SafetyVerdict.ALLOWED),
        (RecordedResponse(json={"allowed": False, "reason": "harmful"}), SafetyVerdict.REFUSED),
        (RecordedResponse(text="", stop=StopKind.REFUSAL), SafetyVerdict.REFUSED),
    ],
)
async def test_screen_goal(response: RecordedResponse, verdict: SafetyVerdict) -> None:
    goal = await screen_goal(ResearchGoal(text="Study enzyme kinetics"), llm_with(response))
    assert goal.safety_verdict == verdict
    assert goal.safety_reason


def test_empty_goal_rejected() -> None:
    with pytest.raises(ValueError):
        ResearchGoal(text="   ")
