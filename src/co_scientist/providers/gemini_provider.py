"""Optional Gemini adapter (`gemini` extra). Text and JSON output; no tool calling, so agents
use retrieve-then-generate for literature (research.md R3)."""

from __future__ import annotations

import os
from typing import Any

from co_scientist.models.model_config import ModelProfile, ModelSettings
from co_scientist.providers.base import (
    Message,
    ModelProvider,
    ModelResponse,
    OutputRequest,
    ProviderError,
    StopKind,
    ToolSpec,
    Usage,
)


class GeminiProvider(ModelProvider):
    def __init__(self, profile: ModelProfile, client: Any | None = None) -> None:
        super().__init__(profile)
        if client is None:
            try:
                from google import genai
            except ImportError as exc:  # pragma: no cover - depends on extra
                raise ProviderError(
                    "provider 'gemini' needs the optional extra: "
                    "pip install 'co-scientist[gemini]'",
                    retryable=False,
                ) from exc
            api_key = os.environ.get(profile.api_key_env) if profile.api_key_env else None
            client = genai.Client(api_key=api_key)
        self._client = client

    @property
    def endpoint_host(self) -> str | None:
        return super().endpoint_host or "generativelanguage.googleapis.com"

    async def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        settings: ModelSettings,
        output: OutputRequest | None,
    ) -> ModelResponse:
        from google.genai import types

        dropped = ["tools"] if tools else []
        if settings.effort:
            dropped.append("effort")
        contents = [
            types.Content(
                role="model" if m.role == "assistant" else "user",
                parts=[types.Part(text=m.text or "\n".join(r.content for r in m.tool_results))],
            )
            for m in messages
        ]
        config_kwargs: dict[str, Any] = {"system_instruction": system}
        if settings.max_tokens:
            config_kwargs["max_output_tokens"] = settings.max_tokens
        if settings.temperature is not None:
            config_kwargs["temperature"] = settings.temperature
        if output is not None:
            config_kwargs["response_mime_type"] = "application/json"
            if output.mode == "native_json_schema":
                config_kwargs["response_json_schema"] = output.json_schema
        try:
            response = await self._client.aio.models.generate_content(
                model=self.profile.model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
            )
        except Exception as exc:  # the SDK's error types vary by transport
            raise ProviderError(f"gemini error: {exc}", True) from exc
        meta = getattr(response, "usage_metadata", None)
        usage = Usage(
            input_tokens=getattr(meta, "prompt_token_count", 0) or 0,
            output_tokens=getattr(meta, "candidates_token_count", 0) or 0,
        )
        text = getattr(response, "text", None) or ""
        stop = StopKind.END
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            reason = str(getattr(candidates[0], "finish_reason", "") or "")
            if "MAX_TOKENS" in reason:
                stop = StopKind.MAX_TOKENS
            elif "SAFETY" in reason or "PROHIBITED" in reason:
                stop = StopKind.REFUSAL
        return ModelResponse(
            text=text, usage=usage, stop=stop, model=self.profile.model, dropped_settings=dropped
        )
