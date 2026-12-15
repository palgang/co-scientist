import pytest

from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.base import Message, StopKind
from co_scientist.providers.fake import (
    FakeModelProvider,
    MissingRecordingError,
    RecordedResponse,
    Recording,
)

PROFILE = ModelProfile(name="f", provider="anthropic", model="claude-opus-5-5")


async def test_missing_recording_fails_loudly() -> None:
    provider = FakeModelProvider(
        PROFILE, [Recording(match="generation agent", responses=[RecordedResponse(text="x")])]
    )
    with pytest.raises(MissingRecordingError) as info:
        await provider.complete("You are the ranking agent", [], [], ModelSettings(), None)
    assert not info.value.retryable


async def test_recordings_cycle_and_refusal_surfaced() -> None:
    provider = FakeModelProvider(
        PROFILE,
        [
            Recording(
                match="agent",
                responses=[
                    RecordedResponse(text="a"),
                    RecordedResponse(text="", stop=StopKind.REFUSAL),
                ],
            )
        ],
    )
    msgs = [Message(role="user", text="hi")]
    first = await provider.complete("agent", msgs, [], ModelSettings(), None)
    second = await provider.complete("agent", msgs, [], ModelSettings(), None)
    third = await provider.complete("agent", msgs, [], ModelSettings(), None)
    assert (first.text, second.stop, third.text) == ("a", StopKind.REFUSAL, "a")
    assert first.usage.total > 0
