"""Hides project identifiers and URLs in text shown to members (specs/009 FR-017).

A failed run's status message quotes the provider's error, and those can name the deployment's
project or endpoint. The stored message and the worker's log keep the detail for administrators.
"""

from __future__ import annotations

import re

_URL = re.compile(r"\b(?:https?|gs)://[^\s'\"`<>)\]]+")
_PROJECT_PATH = re.compile(r"\bprojects/[^/\s'\"`,;:)\]]+")
_PROJECT_NUMBER = re.compile(r"\b(project[\w ]{0,12}?[ :=/]+['\"`]?)\d{6,}")


def public_text(text: str) -> str:
    text = _URL.sub("[address hidden]", text)
    text = _PROJECT_PATH.sub("projects/[hidden]", text)
    return _PROJECT_NUMBER.sub(r"\1[hidden]", text)
