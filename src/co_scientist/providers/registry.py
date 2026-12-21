"""Build providers from profiles, check capabilities per agent, and give agents an `AgentLLM`
that handles structured output, tool loops, telemetry and budget (FR-023 to FR-026)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from co_scientist.models.base import AgentName
from co_scientist.models.model_config import (
    ModelKind,
    ModelProfile,
    ModelSettings,
    ProviderName,
    RegionPolicy,
    SimilarityMethod,
    StructuredOutputMode,
)
from co_scientist.models.run import LiteratureSourceKind, RunConfiguration
from co_scientist.models.telemetry import ModelCallRecord
from co_scientist.providers.base import (
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    ProviderError,
    RefusalError,
    SourceRef,
    StopKind,
    ToolSpec,
)
from co_scientist.providers.region_policy import (
    CallRoute,
    RegionPolicyError,
    call_route,
    classify,
    policy_problems,
    refusal,
)
from co_scientist.providers.structured import (
    extract_json,
    prompted_instructions,
    repair_prompt,
    strict_schema,
)
from co_scientist.providers.tool_loop import ToolExecutor, run_tool_loop

T = TypeVar("T", bound=BaseModel)

MIN_CONTEXT_WINDOW = 8_192
DEBATE_MIN_CONTEXT = 32_000

# Evolution's grounding strategy searches the literature too (FR-010).
LITERATURE_AGENTS = {AgentName.GENERATION, AgentName.REFLECTION, AgentName.EVOLUTION}


class LiteratureMode(StrEnum):
    BUILTIN = "builtin"
    CLIENT_TOOLS = "client_tools"
    RETRIEVE_THEN_GENERATE = "retrieve_then_generate"
    NONE = "none"


class StructuredMode(StrEnum):
    NATIVE = "native"
    JSON_MODE = "json_mode"
    PROMPTED = "prompted"


@dataclass
class AgentPlan:
    agent: AgentName
    profile: str
    provider: str
    model: str
    structured: StructuredMode
    literature: LiteratureMode
    literature_source: LiteratureSourceKind
    debate: bool
    similarity: SimilarityMethod | None = None
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Built-in web search may be added at run time when scholarly search finds nothing.
    web_fallback: bool = False


class CapabilityError(Exception):
    """An agent's model lacks a capability and no fallback exists (CLI exit code 5)."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def resolve_similarity(method: SimilarityMethod, embeddings_available: bool) -> SimilarityMethod:
    """Which backend the Proximity agent will actually use.

    `auto` resolves to embeddings when a usable embedding profile is configured and TF-IDF
    otherwise, so similarity never costs model calls unless a run asks for it by name.
    """
    if method != SimilarityMethod.AUTO:
        return method
    return SimilarityMethod.EMBEDDINGS if embeddings_available else SimilarityMethod.TF_IDF


def structured_mode(profile: ModelProfile) -> StructuredMode:
    mode = profile.capabilities.structured_output
    if mode == StructuredOutputMode.NATIVE_JSON_SCHEMA:
        return StructuredMode.NATIVE
    if mode == StructuredOutputMode.JSON_MODE:
        return StructuredMode.JSON_MODE
    return StructuredMode.PROMPTED


def plan_agents(config: RunConfiguration) -> dict[AgentName, AgentPlan]:
    """Resolve each agent's model and the fallbacks it will use (contracts/agents.md)."""
    plans: dict[AgentName, AgentPlan] = {}
    lit = config.literature_source
    for agent in AgentName:
        name = config.model_for(agent)
        profile = config.profiles.get(name)
        if profile is None:
            plans[agent] = AgentPlan(
                agent,
                name,
                "?",
                "?",
                StructuredMode.PROMPTED,
                LiteratureMode.NONE,
                LiteratureSourceKind.NONE,
                False,
                problems=[f"{agent.value}: unknown model profile {name!r}"],
            )
            continue
        caps = profile.capabilities
        plan = AgentPlan(
            agent=agent,
            profile=name,
            provider=profile.provider.value,
            model=profile.model,
            structured=structured_mode(profile),
            literature=LiteratureMode.NONE,
            literature_source=LiteratureSourceKind.NONE,
            debate=caps.context_window >= DEBATE_MIN_CONTEXT,
        )
        if profile.kind != ModelKind.CHAT:
            plan.problems.append(f"{agent.value}: model {name!r} is an embedding model")
        if caps.context_window < MIN_CONTEXT_WINDOW:
            plan.problems.append(
                f"{agent.value}: model {name!r} context window {caps.context_window} is below "
                f"the minimum {MIN_CONTEXT_WINDOW}"
            )
        if plan.structured != StructuredMode.NATIVE:
            plan.notes.append(f"structured output: {plan.structured.value} + validation")
        if agent == AgentName.RANKING and not plan.debate:
            plan.notes.append("debates fall back to single-turn comparisons (context < 32k)")
        if agent in LITERATURE_AGENTS and lit.source != LiteratureSourceKind.NONE:
            source: LiteratureSourceKind = lit.source
            if source == LiteratureSourceKind.BUILTIN and not caps.builtin_web_search:
                source = lit.effective_fallback
                if source == LiteratureSourceKind.NONE:
                    plan.problems.append(
                        f"{agent.value}: model {name!r} has no built-in web search and "
                        "literature.fallback is 'none'"
                    )
                else:
                    plan.notes.append(f"no built-in search: using {source.value}")
            plan.literature_source = source
            if (
                source in (LiteratureSourceKind.SCHOLARLY_API, LiteratureSourceKind.LOCAL_CORPUS)
                and lit.effective_fallback == LiteratureSourceKind.BUILTIN
            ):
                # Run-time fallback (specs/007 FR-002, FR-003): never a reason to refuse.
                plan.web_fallback = caps.builtin_web_search
                plan.notes.append(
                    "web search fallback when scholarly search finds nothing"
                    if caps.builtin_web_search
                    else "web search fallback unavailable: model has no built-in web search"
                )
            if source == LiteratureSourceKind.BUILTIN:
                plan.literature = LiteratureMode.BUILTIN
            elif source == LiteratureSourceKind.NONE:
                plan.literature = LiteratureMode.NONE
            elif caps.tool_calling:
                plan.literature = LiteratureMode.CLIENT_TOOLS
            else:
                plan.literature = LiteratureMode.RETRIEVE_THEN_GENERATE
                plan.notes.append("no tool calling: retrieve-then-generate")
        plans[agent] = plan
    proximity = plans[AgentName.PROXIMITY]
    embeddings_ok = False
    if config.embedding_model is not None:
        emb = config.profiles.get(config.embedding_model)
        if emb is None or emb.kind != ModelKind.EMBEDDING:
            proximity.problems.append(
                f"proximity: embedding model {config.embedding_model!r} is missing or not an "
                "embedding profile"
            )
        else:
            embeddings_ok = True
    proximity.similarity = resolve_similarity(config.similarity, embeddings_ok)
    if config.similarity == SimilarityMethod.EMBEDDINGS and not embeddings_ok:
        proximity.problems.append(
            'proximity: similarity = "embeddings" needs an embedding profile in agents.embedding'
        )
    if proximity.similarity == SimilarityMethod.MODEL_JUDGED:
        proximity.notes.append(
            f"similarity judged by {proximity.profile!r}: one extra model call per clustering"
        )
    elif proximity.similarity == SimilarityMethod.EMBEDDINGS:
        proximity.notes.append(f"similarity: embeddings from {config.embedding_model!r}")
    elif config.similarity == SimilarityMethod.AUTO:
        proximity.notes.append("similarity: TF-IDF (no embedding profile configured)")
    else:
        proximity.notes.append("similarity: TF-IDF")
    return plans


def check_capabilities(
    config: RunConfiguration, region_policy: RegionPolicy | None = None
) -> dict[AgentName, AgentPlan]:
    """Refuse a run whose models lack a capability with no fallback, or whose routes the
    deployment's region policy refuses (specs/002 FR-A06)."""
    plans = plan_agents(config)
    problems = [p for plan in plans.values() for p in plan.problems]
    problems += policy_problems(config.profiles, region_policy)
    if problems:
        raise CapabilityError(problems)
    return plans


def build_provider(profile: ModelProfile) -> ModelProvider:
    if profile.provider == ProviderName.ANTHROPIC:
        from co_scientist.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(profile)
    if profile.provider == ProviderName.OPENAI_COMPATIBLE:
        from co_scientist.providers.openai_compatible import OpenAICompatibleProvider

        return OpenAICompatibleProvider(profile)
    from co_scientist.providers.gemini_provider import GeminiProvider

    return GeminiProvider(profile)


ProviderFactory = Callable[[ModelProfile], ModelProvider]


class ProviderRegistry:
    """One provider instance per profile, created on first use.

    With a region policy, a refused profile never gets a provider, whichever path asks for it
    (an override, a resumed run, a connectivity check).
    """

    def __init__(
        self,
        profiles: dict[str, ModelProfile],
        factory: ProviderFactory | None = None,
        region_policy: RegionPolicy | None = None,
    ) -> None:
        self.profiles = profiles
        self.region_policy = region_policy
        self._factory = factory
        self._providers: dict[str, ModelProvider] = {}

    def get(self, profile_name: str) -> ModelProvider:
        if profile_name not in self._providers:
            profile = self.profiles[profile_name]
            route = classify(profile, self.region_policy)
            if not route.allowed:
                raise RegionPolicyError([refusal(route)])
            factory = self._factory or build_provider
            self._providers[profile_name] = factory(profile)
        return self._providers[profile_name]

    async def aclose(self) -> None:
        for provider in self._providers.values():
            await provider.aclose()
        self._providers.clear()


CallRecorder = Callable[[ModelCallRecord], None]


def _route_fields(route: CallRoute, profile: ModelProfile) -> dict[str, str | None]:
    return {
        "publisher": route.publisher,
        "requested_model": profile.model,
        "location": route.location,
        "region_class": route.region_class.value if route.region_class else None,
    }


@dataclass
class StructuredResult[T: BaseModel]:
    value: T
    sources: list[SourceRef]
    responses: list[ModelResponse]
    model: str


class InvalidOutputError(ProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=True)


class AgentLLM:
    """The model access one agent task gets: its provider, settings and telemetry."""

    def __init__(
        self,
        agent: AgentName,
        profile: ModelProfile,
        provider: ModelProvider,
        settings: ModelSettings,
        recorder: CallRecorder,
        run_id: str | None = None,
        task_id: str | None = None,
        region_policy: RegionPolicy | None = None,
    ) -> None:
        self.agent = agent
        self.profile = profile
        self.provider = provider
        self.settings = settings
        self.recorder = recorder
        self.run_id = run_id
        self.task_id = task_id
        self.mode = structured_mode(profile)
        self.route = call_route(profile, region_policy)
        # Characters of the prompt being sent, for estimating calls whose usage is not reported.
        self._sent_chars = 0

    def _record_error(self, exc: Exception, duration_ms: int) -> None:
        """A failed call is audited too, so cost and debugging see every attempt (FR-022).

        A failed call records no tokens, so its cost is zero when the profile has pricing. It
        stays None only when pricing is unknown, as on the success path, so a failure is not
        reported as a call of unknown price.
        """
        self.recorder(
            ModelCallRecord(
                run_id=self.run_id,
                task_id=self.task_id,
                agent=self.agent,
                model_profile=self.profile.name,
                provider=self.profile.provider.value,
                model=self.profile.model,
                endpoint_host=self.provider.endpoint_host,
                **_route_fields(self.route, self.profile),
                duration_ms=duration_ms,
                stop_reason="error",
                structured_output_mode=self.mode.value,
                estimated_cost_usd=0.0 if self.profile.pricing else None,
                error=f"{type(exc).__name__}: {exc}"[:2000],
            )
        )

    def _record(self, response: ModelResponse, duration_ms: int) -> None:
        usage = response.usage
        if not response.usage_reported:
            # An endpoint that omits usage must not escape the run budget (Principle VI): charge
            # at least a token per three characters sent and the most the call could produce.
            ceiling = self.settings.max_tokens or self.profile.capabilities.max_output_tokens
            usage = usage.model_copy(
                update={
                    "input_tokens": max(usage.input_tokens, math.ceil(self._sent_chars / 3)),
                    "output_tokens": max(usage.output_tokens, ceiling),
                }
            )
        pricing = self.profile.pricing
        cost = (
            pricing.cost(usage.input_tokens, usage.output_tokens, usage.cache_read_tokens)
            if pricing
            else None
        )
        self.recorder(
            ModelCallRecord(
                run_id=self.run_id,
                task_id=self.task_id,
                agent=self.agent,
                model_profile=self.profile.name,
                provider=self.profile.provider.value,
                model=response.model or self.profile.model,
                endpoint_host=self.provider.endpoint_host,
                **_route_fields(self.route, self.profile),
                usage_reported=response.usage_reported,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                duration_ms=duration_ms,
                stop_reason=response.stop.value,
                structured_output_mode=self.mode.value,
                dropped_settings=response.dropped_settings,
                estimated_cost_usd=cost,
            )
        )

    async def structured(
        self,
        system: str,
        user: str,
        schema: type[T],
        tools: Sequence[ToolSpec] = (),
        executors: dict[str, ToolExecutor] | None = None,
    ) -> StructuredResult[T]:
        json_schema = strict_schema(schema)
        output: OutputRequest | None = None
        full_system = system
        if self.mode == StructuredMode.NATIVE:
            output = OutputRequest(
                name=schema.__name__, json_schema=json_schema, mode="native_json_schema"
            )
        else:
            full_system = system + prompted_instructions(json_schema)
            if self.mode == StructuredMode.JSON_MODE:
                output = OutputRequest(
                    name=schema.__name__, json_schema=json_schema, mode="json_mode"
                )
        responses: list[ModelResponse] = []
        self._sent_chars = len(full_system) + len(user)

        def hook(response: ModelResponse, duration_ms: int) -> None:
            responses.append(response)
            self._record(response, duration_ms)

        def on_error(exc: Exception, duration_ms: int) -> None:
            # The loop times each call itself, so a failure is charged only for its own attempt
            # and not for the tool execution of the turns before it.
            self._record_error(exc, duration_ms)

        messages = [Message(role="user", text=user)]
        final, history = await run_tool_loop(
            self.provider,
            full_system,
            messages,
            # A list is passed as is: a tool executor may add tools for later rounds.
            tools if isinstance(tools, list) else list(tools),
            executors or {},
            self.settings,
            output,
            hook,
            on_error=on_error,
        )
        self._raise_on_refusal(final)
        sources = [s for r in responses for s in r.sources]
        try:
            value = schema.model_validate(extract_json(final.text))
        except (ValueError, ValidationError) as exc:
            history = [*history, final.as_message(self.provider.name)]
            history.append(Message(role="user", text=repair_prompt(str(exc)[:2000])))
            started = time.monotonic()
            try:
                repaired = await self.provider.complete(
                    full_system, history, [], self.settings, output
                )
            except ProviderError as repair_exc:
                self._record_error(repair_exc, int((time.monotonic() - started) * 1000))
                raise
            hook(repaired, int((time.monotonic() - started) * 1000))
            self._raise_on_refusal(repaired)
            try:
                value = schema.model_validate(extract_json(repaired.text))
            except (ValueError, ValidationError) as exc2:
                raise InvalidOutputError(
                    f"{self.agent.value}: model output did not match {schema.__name__}: {exc2}"
                ) from exc2
            final = repaired
        return StructuredResult(
            value=value, sources=sources, responses=responses, model=final.model
        )

    def _raise_on_refusal(self, response: ModelResponse) -> None:
        if response.stop == StopKind.REFUSAL:
            raise RefusalError(
                f"{self.agent.value}: model declined"
                + (f" ({response.stop_detail})" if response.stop_detail else "")
            )


class EmbeddingClient:
    """Metered embedding access: every call is recorded and counted against the run budget."""

    def __init__(
        self,
        agent: AgentName,
        profile: ModelProfile,
        provider: ModelProvider,
        recorder: CallRecorder,
        run_id: str | None = None,
        task_id: str | None = None,
        region_policy: RegionPolicy | None = None,
    ) -> None:
        self.agent = agent
        self.profile = profile
        self.provider = provider
        self.recorder = recorder
        self.run_id = run_id
        self.task_id = task_id
        self.route = call_route(profile, region_policy)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        started = time.monotonic()
        response = await self.provider.embed(texts)
        duration_ms = int((time.monotonic() - started) * 1000)
        tokens = response.usage.input_tokens
        pricing = self.profile.pricing
        self.recorder(
            ModelCallRecord(
                run_id=self.run_id,
                task_id=self.task_id,
                agent=self.agent,
                model_profile=self.profile.name,
                provider=self.profile.provider.value,
                model=response.model or self.profile.model,
                endpoint_host=self.provider.endpoint_host,
                **_route_fields(self.route, self.profile),
                input_tokens=tokens,
                duration_ms=duration_ms,
                stop_reason="embedding",
                estimated_cost_usd=pricing.cost(tokens, 0) if pricing else None,
            )
        )
        return response.vectors
