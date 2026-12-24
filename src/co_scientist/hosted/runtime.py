"""Wiring of the hosted API and worker from the environment (specs/003 contracts/config).

| Variable | Meaning |
|---|---|
| `CO_SCIENTIST_HOSTED_STORE` | `gs://BUCKET` or `file:///PATH` (required) |
| `CO_SCIENTIST_IAP_AUDIENCE` | IAP's audience for the service; required with a `gs://` store |
| `CO_SCIENTIST_DEV_USER` | a fixed development identity, only with a `file://` store |
| `CO_SCIENTIST_ADMINS` | comma-separated administrators seeded before settings exist |
| `CO_SCIENTIST_WORKER_JOB` | `projects/P/locations/R/jobs/J`: workers run as Cloud Run jobs; |
| | unset: workers run as local processes |
| `CO_SCIENTIST_WORKDIR` | where workers and the API keep local copies of workspaces |
"""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from co_scientist.config import AppConfig, ConfigError, builtin_config, load_config, parse_config
from co_scientist.hosted.access import Identity
from co_scientist.hosted.identity import DevIdentity, IapIdentity
from co_scientist.hosted.launcher import CloudRunJobLauncher, Launcher, SubprocessLauncher
from co_scientist.hosted.store import store_from_url
from co_scientist.hosted.team import CONFIG_KEY, Team

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi import FastAPI

STORE_ENV = "CO_SCIENTIST_HOSTED_STORE"
AUDIENCE_ENV = "CO_SCIENTIST_IAP_AUDIENCE"
DEV_USER_ENV = "CO_SCIENTIST_DEV_USER"
ADMINS_ENV = "CO_SCIENTIST_ADMINS"
JOB_ENV = "CO_SCIENTIST_WORKER_JOB"
WORKDIR_ENV = "CO_SCIENTIST_WORKDIR"
JOB_NAME = re.compile(r"projects/([^/]+)/locations/([^/]+)/jobs/([^/]+)")


def _env(env: Mapping[str, str] | None) -> Mapping[str, str]:
    return os.environ if env is None else env


def team_from_env(env: Mapping[str, str] | None = None) -> Team:
    env = _env(env)
    url = env.get(STORE_ENV, "")
    if not url:
        raise ConfigError(f"{STORE_ENV} is not set (gs://BUCKET or file:///PATH)")
    admins = [a for a in env.get(ADMINS_ENV, "").split(",") if a.strip()]
    return Team(store_from_url(url), seed_admins=admins)


def identity_from_env(
    team: Team, env: Mapping[str, str] | None = None
) -> Callable[[Mapping[str, str]], Identity]:
    env = _env(env)
    dev = env.get(DEV_USER_ENV, "")
    if dev:
        return DevIdentity(dev, store_is_local=team.store.local)
    return IapIdentity(env.get(AUDIENCE_ENV, ""))


def launcher_from_env(
    env: Mapping[str, str] | None = None, extra_args: list[str] | None = None
) -> Launcher:
    env = _env(env)
    job = env.get(JOB_ENV, "")
    if not job:
        return SubprocessLauncher(extra_args or [])
    match = JOB_NAME.fullmatch(job)
    if match is None:
        raise ConfigError(f"{JOB_ENV} must look like projects/P/locations/R/jobs/J, not {job!r}")
    from co_scientist.providers.vertex_auth import GoogleTokenSource

    project, region, name = match.groups()
    return CloudRunJobLauncher(project, region, name, GoogleTokenSource().token_sync)


def workdir_from_env(env: Mapping[str, str] | None = None) -> Path:
    default = Path(tempfile.gettempdir()) / "co-scientist"
    return Path(_env(env).get(WORKDIR_ENV, str(default)))


def deployment_config(team: Team, path: Path | None) -> AppConfig:
    """An explicit file wins; otherwise the team's stored configuration; otherwise built-ins."""
    if path is not None:
        return load_config(path)
    raw = team.deployment_config()
    if raw is None:
        return builtin_config()
    try:
        data = tomllib.loads(raw.decode())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{CONFIG_KEY}: invalid TOML: {exc}") from exc
    return parse_config(data, source=CONFIG_KEY)


def app_from_env(
    env: Mapping[str, str] | None = None,
    extra_args: list[str] | None = None,
    config_path: Path | None = None,
) -> FastAPI:
    from co_scientist.hosted.api import create_app
    from co_scientist.hosted.snapshot import SnapshotCache

    team = team_from_env(env)
    identity = identity_from_env(team, env)
    cache = SnapshotCache(team.store, workdir_from_env(env) / "api")
    # Read on each use, so a configuration deployed later is the one choices are checked against.
    return create_app(
        team,
        launcher_from_env(env, extra_args),
        identity,
        cache,
        lambda: deployment_config(team, config_path),
    )
