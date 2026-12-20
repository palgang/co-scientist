"""Runs the UI's JavaScript tests with Node's built-in runner (specs/004 T002, research R5)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

JS_TESTS = sorted((Path(__file__).parent / "js").glob("*.test.mjs"))


def test_ui_javascript() -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("CI"):
            pytest.fail("Node.js is required in CI to test the web UI")
        pytest.skip("Node.js is not installed")
    assert JS_TESTS, "no UI tests found"
    result = subprocess.run(  # noqa: S603 - fixed argv: node and the repository's test files
        [node, "--test", *map(str, JS_TESTS)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
