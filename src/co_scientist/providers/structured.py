"""Structured output: native JSON schema or prompted JSON, with validation and one repair."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from pydantic import BaseModel

_UNSUPPORTED_KEYS = {
    "title",
    "default",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "minLength",
    "maxLength",
    "pattern",
    "format",
    "minItems",
    "maxItems",
    "uniqueItems",
    "examples",
}


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A self-contained JSON schema most providers accept in strict mode.

    Inlines $refs, closes objects (additionalProperties false), marks every property required
    and drops validation keywords the strict modes reject. Pydantic still validates them.
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            out: dict[str, Any] = {}
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    # Property names are data, not schema keywords: a field called
                    # "title" or "format" must survive the keyword filter.
                    out[key] = {name: resolve(sub) for name, sub in value.items()}
                    continue
                if key in _UNSUPPORTED_KEYS:
                    continue
                out[key] = resolve(value)
            if out.get("type") == "object" and "properties" in out:
                out["additionalProperties"] = False
                out["required"] = list(out["properties"].keys())
            return out
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    result = resolve(schema)
    assert isinstance(result, dict)
    return result


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Parse JSON from model text, tolerating code fences and surrounding prose."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for match in _FENCE.finditer(text):
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            continue
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise json.JSONDecodeError("no JSON object found", text, 0)


def prompted_instructions(schema: dict[str, Any]) -> str:
    return (
        "\n\n## Output format\n"
        "Reply with a single JSON object and nothing else (no prose, no code fences). "
        "It must validate against this JSON schema:\n"
        f"{json.dumps(schema, indent=1)}"
    )


def repair_prompt(error: str) -> str:
    return (
        "Your previous reply could not be used: "
        f"{error}\n"
        "Reply again with only the corrected JSON object that matches the schema."
    )
