"""Hides project identifiers and URLs in text shown to members (specs/009 FR-017).

A failed run's status message quotes the provider's error, and those can name the deployment's
project or endpoint. The stored message and the worker's log keep the detail for administrators.
"""

from __future__ import annotations

import re
from typing import Any

from co_scientist.export import RunExport
from co_scientist.models.hypothesis import Hypothesis

_URL = re.compile(r"\b(?:https?|gs)://[^\s'\"`<>)\]]+")
_PROJECT_PATH = re.compile(r"\bprojects/[^/\s'\"`,;:)\]]+")
_PROJECT_NUMBER = re.compile(r"\b(project[\w ]{0,12}?[ :=/]+['\"`]?)\d{6,}")


def public_text(text: str) -> str:
    text = _URL.sub("[address hidden]", text)
    text = _PROJECT_PATH.sub("projects/[hidden]", text)
    return _PROJECT_NUMBER.sub(r"\1[hidden]", text)


def public_hypothesis(h: Hypothesis) -> Hypothesis:
    """A tuned model's full ID is a path that names its project."""
    if h.provenance.model:
        h.provenance.model = public_text(h.provenance.model)
    return h


def public_export(data: RunExport) -> RunExport:
    """The export's records, read for this response only, without project identifiers."""
    if data.run.status_message:
        data.run.status_message = public_text(data.run.status_message)
    for profile in data.run.config.profiles.values():
        profile.model = public_text(profile.model)
    for h in data.ranked + data.other:
        public_hypothesis(h)
    data.non_eu = public_routes(data.non_eu)
    return data


def public_routes(routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "model": public_text(r["model"])} for r in routes]
