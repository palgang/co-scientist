"""OpenAI-compatible adapter: OpenAI and on-prem servers (vLLM, SGLang, Ollama, LM Studio,
llama.cpp, TGI, LocalAI) through the official `openai` SDK with `base_url` (research.md R3)."""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urlparse

import openai

from co_scientist.models.model_config import (
    ModelProfile,
    ModelSettings,
    ProviderName,
    ThinkingControl,
)
from co_scientist.providers.base import (
    EmbeddingResponse,
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    ProviderError,
    StopKind,
    ToolCall,
    ToolSpec,
    Usage,
)
from co_scientist.providers.vertex_auth import GoogleTokenSource, TokenSource, openai_base_url

DEFAULT_MAX_TOKENS = 8_192

_STOP_MAP = {
    "stop": StopKind.END,
    "length": StopKind.MAX_TOKENS,
    "tool_calls": StopKind.TOOL_USE,
    "function_call": StopKind.TOOL_USE,
    "content_filter": StopKind.REFUSAL,
}


PROVIDER_NAME = ProviderName.OPENAI_COMPATIBLE.value
_REPLAYED = ("role", "content", "tool_calls", "extra_content")


def _to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": m.text or None}
            if m.raw_provider == PROVIDER_NAME and isinstance(m.raw, dict):
                # Our own earlier reply, replayed as returned: Gemini 3 rejects a tool-call turn
                # whose `extra_content` (its thought signature) was dropped.
                out.append({k: v for k, v in m.raw.items() if k in _REPLAYED})
                continue
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                    }
                    for c in m.tool_calls
                ]
            out.append(entry)
        else:
            for r in m.tool_results:
                content = f"ERROR: {r.content}" if r.is_error else r.content
                out.append({"role": "tool", "tool_call_id": r.call_id, "content": content})
            if m.text or not m.tool_results:
                out.append({"role": "user", "content": m.text})
    return out


class OpenAICompatibleProvider(ModelProvider):
    def __init__(
        self,
        profile: ModelProfile,
        client: Any | None = None,
        token_source: TokenSource | None = None,
    ) -> None:
        super().__init__(profile)
        # Vertex AI gateway (specs/002): a short-lived Google access token is the bearer
        # credential, fetched for every request; no key is configured.
        self._tokens: TokenSource | None = None
        self._base_url = profile.base_url
        if profile.is_gateway:
            self._tokens = token_source or GoogleTokenSource()
            self._base_url = openai_base_url(profile)
        if client is None:
            api_key = os.environ.get(profile.api_key_env) if profile.api_key_env else None
            if api_key is None and profile.base_url is None and not profile.is_gateway:
                api_key = os.environ.get("OPENAI_API_KEY")
            client = openai.AsyncOpenAI(
                api_key=api_key or "not-needed",
                base_url=self._base_url,
                timeout=float(profile.timeout_s),
            )
        self._client = client

    @property
    def endpoint_host(self) -> str | None:
        if self._base_url:
            return urlparse(self._base_url).hostname
        return "api.openai.com"

    async def _client_for_call(self) -> Any:
        if self._tokens is None:
            return self._client
        return self._client.with_options(api_key=await self._tokens.token())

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
        request: dict[str, Any] = {
            "model": self.profile.model,
            "messages": _to_openai_messages(system, messages),
            "max_tokens": min(settings.max_tokens or DEFAULT_MAX_TOKENS, caps.max_output_tokens),
        }
        if settings.temperature is not None:
            request["temperature"] = settings.temperature
        if settings.effort:
            if caps.thinking_control == ThinkingControl.REASONING_EFFORT:
                effort = settings.effort if settings.effort in ("low", "medium", "high") else "high"
                request["reasoning_effort"] = effort
            else:
                dropped.append("effort")
        if output is not None:
            if output.mode == "native_json_schema":
                request["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": output.name,
                        "schema": output.json_schema,
                        "strict": True,
                    },
                }
            else:
                request["response_format"] = {"type": "json_object"}
        client_tools = [t for t in tools if not t.builtin]
        if len(client_tools) != len(tools):
            dropped.append("builtin_tools")
        if client_tools:
            request["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in client_tools
            ]
        try:
            client = await self._client_for_call()
            response = await client.chat.completions.create(**request)
        except openai.APIStatusError as exc:
            retryable = exc.status_code in (408, 409, 429) or exc.status_code >= 500
            message = f"openai-compatible HTTP {exc.status_code}: {exc.message}"
            raise ProviderError(message, retryable) from exc
        except openai.APIConnectionError as exc:
            raise ProviderError(f"openai-compatible connection error: {exc}", True) from exc
        if not response.choices:
            raise ProviderError("openai-compatible response had no choices", True)
        choice = response.choices[0]
        message = choice.message
        calls: list[ToolCall] = []
        for tc in message.tool_calls or []:
            fn = getattr(tc, "function", None)
            if fn is None:
                continue
            try:
                args = json.loads(fn.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_invalid_json": fn.arguments}
            calls.append(
                ToolCall(id=tc.id, name=fn.name, arguments=args if isinstance(args, dict) else {})
            )
        stop = _STOP_MAP.get(choice.finish_reason or "stop", StopKind.END)
        if calls and stop == StopKind.END:
            stop = StopKind.TOOL_USE
        refusal = getattr(message, "refusal", None)
        if refusal:
            stop = StopKind.REFUSAL
        u = response.usage
        prompt = getattr(u, "prompt_tokens", 0) or 0
        completion = getattr(u, "completion_tokens", 0) or 0
        # Reasoning tokens are billed as output; some endpoints (Gemini on Vertex) count them
        # only in total_tokens.
        total = getattr(u, "total_tokens", 0) or 0
        usage = Usage(input_tokens=prompt, output_tokens=max(completion, total - prompt))
        return ModelResponse(
            text=message.content or "",
            tool_calls=calls,
            usage=usage,
            stop=stop,
            stop_detail=refusal or None,
            model=response.model or self.profile.model,
            dropped_settings=dropped,
            usage_reported=u is not None,
            raw=message.model_dump(exclude_none=True),
        )

    async def embed(self, texts: list[str]) -> EmbeddingResponse:
        try:
            client = await self._client_for_call()
            response = await client.embeddings.create(model=self.profile.model, input=texts)
        except openai.APIStatusError as exc:
            retryable = exc.status_code in (408, 409, 429) or exc.status_code >= 500
            message = f"embeddings HTTP {exc.status_code}: {exc.message}"
            raise ProviderError(message, retryable) from exc
        except openai.APIConnectionError as exc:
            raise ProviderError(f"embeddings connection error: {exc}", True) from exc
        usage = getattr(response, "usage", None)
        return EmbeddingResponse(
            vectors=[list(d.embedding) for d in sorted(response.data, key=lambda d: d.index)],
            usage=Usage(input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0)),
            model=getattr(response, "model", "") or "",
        )

    async def aclose(self) -> None:
        await self._client.close()
