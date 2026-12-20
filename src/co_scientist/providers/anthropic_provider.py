"""Claude adapter: official `anthropic` SDK, Messages API (research.md R3)."""

from __future__ import annotations

import os
from typing import Any

import anthropic

from co_scientist.models.model_config import ModelProfile, ModelSettings, ThinkingControl
from co_scientist.providers.base import (
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    ProviderError,
    SourceRef,
    StopKind,
    ToolCall,
    ToolSpec,
    Usage,
)
from co_scientist.providers.vertex_auth import vertex_host

DEFAULT_MAX_TOKENS = 32_000
MAX_PAUSE_RESUMES = 5

_BUILTIN_TOOLS = {
    "web_search": {"type": "web_search_20260318", "name": "web_search", "max_uses": 5},
    "web_fetch": {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 5},
}

# Server-side tools Claude on Vertex AI does not offer.
_VERTEX_UNSUPPORTED = {"web_fetch"}

_STOP_MAP = {
    "end_turn": StopKind.END,
    "stop_sequence": StopKind.END,
    "max_tokens": StopKind.MAX_TOKENS,
    "tool_use": StopKind.TOOL_USE,
    "refusal": StopKind.REFUSAL,
}


def _client(profile: ModelProfile) -> Any:
    timeout = float(profile.timeout_s)
    api_key = os.environ.get(profile.api_key_env) if profile.api_key_env else None
    if profile.platform == "bedrock":
        return anthropic.AsyncAnthropicBedrockMantle(
            aws_region=profile.region, timeout=timeout, base_url=profile.base_url
        )
    if profile.platform == "vertex":
        kwargs: dict[str, Any] = {"timeout": timeout}
        if profile.region:
            kwargs["region"] = profile.region
        if profile.project_id:
            kwargs["project_id"] = profile.project_id
        if profile.base_url:
            kwargs["base_url"] = profile.base_url
        return anthropic.AsyncAnthropicVertex(**kwargs)
    if api_key is None and profile.base_url is not None:
        # A self-hosted Anthropic-compatible endpoint may not require a key, but the SDK
        # insists on one. The real credential, when there is one, comes from api_key_env.
        api_key = "not-needed"
    return anthropic.AsyncAnthropic(api_key=api_key, base_url=profile.base_url, timeout=timeout)


def _to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "assistant":
            if m.raw is not None and m.raw_provider == "anthropic":
                out.append({"role": "assistant", "content": m.raw})
                continue
            blocks: list[dict[str, Any]] = []
            if m.text:
                blocks.append({"type": "text", "text": m.text})
            for call in m.tool_calls:
                blocks.append(
                    {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                )
            out.append({"role": "assistant", "content": blocks or m.text})
        else:
            if m.tool_results:
                content: list[dict[str, Any]] = [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in m.tool_results
                ]
                if m.text:
                    content.append({"type": "text", "text": m.text})
                out.append({"role": "user", "content": content})
            else:
                out.append({"role": "user", "content": m.text})
    return out


def _parse_content(content: list[Any]) -> tuple[str, list[ToolCall], list[SourceRef]]:
    texts: list[str] = []
    calls: list[ToolCall] = []
    sources: list[SourceRef] = []
    for block in content:
        btype = getattr(block, "type", None)
        if btype == "text":
            texts.append(block.text)
            for cit in getattr(block, "citations", None) or []:
                url = getattr(cit, "url", None)
                if url:
                    sources.append(
                        SourceRef(
                            url=url,
                            title=getattr(cit, "title", "") or "",
                            excerpt=getattr(cit, "cited_text", "") or "",
                        )
                    )
        elif btype == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input or {})))
        elif btype == "web_search_tool_result":
            results = getattr(block, "content", None)
            if isinstance(results, list):
                for r in results:
                    url = getattr(r, "url", None)
                    if url:
                        sources.append(SourceRef(url=url, title=getattr(r, "title", "") or ""))
        elif btype == "web_fetch_tool_result":
            result = getattr(block, "content", None)
            url = getattr(result, "url", None)
            if url:
                doc = getattr(result, "content", None)
                title = getattr(doc, "title", "") or ""
                sources.append(SourceRef(url=url, title=title))
    return "".join(texts), calls, sources


class AnthropicProvider(ModelProvider):
    def __init__(self, profile: ModelProfile, client: Any | None = None) -> None:
        super().__init__(profile)
        self._client = client or _client(profile)

    @property
    def endpoint_host(self) -> str | None:
        if self.profile.is_gateway and not self.profile.base_url:
            return vertex_host(self.profile.region or "")
        return super().endpoint_host or "api.anthropic.com"

    async def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        settings: ModelSettings,
        output: OutputRequest | None,
    ) -> ModelResponse:
        caps = self.capabilities
        dropped: list[str] = []
        output_config: dict[str, Any] = {}
        if settings.effort:
            if caps.thinking_control == ThinkingControl.EFFORT:
                output_config["effort"] = settings.effort
            else:
                dropped.append("effort")
        if settings.temperature is not None:
            # Current Claude models reject sampling parameters.
            dropped.append("temperature")
        if output is not None and output.mode == "native_json_schema":
            output_config["format"] = {
                "type": "json_schema",
                "schema": anthropic.transform_schema(output.json_schema),
            }
        api_tools: list[dict[str, Any]] = []
        for tool in tools:
            if tool.builtin and tool.builtin in _VERTEX_UNSUPPORTED and self.profile.is_gateway:
                # Claude on Vertex has no server-side web fetch (specs/002 research R6).
                dropped.append(f"builtin_tools:{tool.builtin}")
            elif tool.builtin:
                api_tools.append(dict(_BUILTIN_TOOLS[tool.builtin]))
            else:
                api_tools.append(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "input_schema": tool.parameters,
                    }
                )
        request: dict[str, Any] = {
            "model": self.profile.model,
            "max_tokens": min(settings.max_tokens or DEFAULT_MAX_TOKENS, caps.max_output_tokens),
            "system": system,
            "messages": _to_anthropic_messages(messages),
        }
        if output_config:
            request["output_config"] = output_config
        if api_tools:
            request["tools"] = api_tools

        usage = Usage()
        texts: list[str] = []
        calls: list[ToolCall] = []
        sources: list[SourceRef] = []
        raw_content: list[Any] = []
        stop = StopKind.END
        detail: str | None = None
        model_name = self.profile.model
        for _ in range(MAX_PAUSE_RESUMES + 1):
            try:
                async with self._client.messages.stream(**request) as stream:
                    response = await stream.get_final_message()
            except anthropic.APIStatusError as exc:
                retryable = exc.status_code in (408, 409, 429) or exc.status_code >= 500
                message = f"anthropic HTTP {exc.status_code}: {exc.message}"
                raise ProviderError(message, retryable) from exc
            except anthropic.APIConnectionError as exc:
                raise ProviderError(f"anthropic connection error: {exc}", True) from exc
            u = response.usage
            usage.add(
                Usage(
                    input_tokens=u.input_tokens or 0,
                    output_tokens=u.output_tokens or 0,
                    cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                )
            )
            model_name = response.model or model_name
            text, new_calls, new_sources = _parse_content(response.content)
            texts.append(text)
            calls.extend(new_calls)
            sources.extend(new_sources)
            raw_content.extend(response.content)
            reason = response.stop_reason or "end_turn"
            if reason == "pause_turn":
                request["messages"] = [
                    *request["messages"],
                    {"role": "assistant", "content": response.content},
                ]
                continue
            stop = _STOP_MAP.get(reason, StopKind.END)
            if stop == StopKind.REFUSAL:
                details = getattr(response, "stop_details", None)
                category = getattr(details, "category", None) if details else None
                explanation = getattr(details, "explanation", None) if details else None
                detail = ": ".join(str(x) for x in (category, explanation) if x) or None
            break
        return ModelResponse(
            text="".join(texts),
            tool_calls=calls,
            sources=sources,
            usage=usage,
            stop=stop,
            stop_detail=detail,
            model=model_name,
            dropped_settings=dropped,
            raw=raw_content,
        )

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            await close()
