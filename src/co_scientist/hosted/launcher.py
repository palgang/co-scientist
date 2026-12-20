"""Starting worker executions (specs/003 research R2)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from typing import Protocol

import httpx

RUN_ID_ENV = "CO_SCIENTIST_RUN_ID"


class Launcher(Protocol):
    def launch(self, run_id: str) -> str:
        """Start a worker execution for the run and return its name."""
        ...


class CloudRunJobLauncher:
    """Runs the worker job with the run id as an environment override (Cloud Run Admin API v2)."""

    def __init__(
        self,
        project: str,
        region: str,
        job: str,
        token: Callable[[], str],
        endpoint: str = "https://run.googleapis.com",
    ) -> None:
        self.url = f"{endpoint.rstrip('/')}/v2/projects/{project}/locations/{region}/jobs/{job}:run"
        self._token = token

    def launch(self, run_id: str) -> str:
        body = {
            "overrides": {"containerOverrides": [{"env": [{"name": RUN_ID_ENV, "value": run_id}]}]}
        }
        response = httpx.post(
            self.url, json=body, headers={"authorization": f"Bearer {self._token()}"}, timeout=30
        )
        response.raise_for_status()
        return str(response.json().get("metadata", {}).get("name", "operation"))


class SubprocessLauncher:
    """One machine: each execution is a `co-scientist hosted worker` process."""

    def __init__(self, extra_args: list[str] | None = None) -> None:
        self.extra_args = extra_args or []

    def launch(self, run_id: str) -> str:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, run id validated by the caller
            [sys.executable, "-m", "co_scientist.cli", *self.extra_args, "hosted", "worker", run_id]
        )
        return f"pid-{process.pid}"


class RecordingLauncher:
    """Tests: remembers launches; the test runs the worker itself."""

    def __init__(self) -> None:
        self.launched: list[str] = []

    def launch(self, run_id: str) -> str:
        self.launched.append(run_id)
        return f"exec-{len(self.launched)}"
