"""Team records on a BlobStore: settings, audit, run metadata, steering inbox and spend."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime

from co_scientist.hosted.records import (
    AuditEntry,
    HostedState,
    MonthSpend,
    RunMeta,
    SteeringRequest,
    TeamSettings,
    month_of,
)
from co_scientist.hosted.store import BlobStore, PreconditionFailed
from co_scientist.models.base import utcnow

SETTINGS_KEY = "team/settings.json"
CONFIG_KEY = "team/co-scientist.toml"


class RunNotFound(KeyError):
    pass


RUN_ID = re.compile(r"hr_[0-9A-Za-z]{1,64}")


def meta_key(run_id: str) -> str:
    if not RUN_ID.fullmatch(run_id):
        raise RunNotFound(run_id)  # never let a caller's id reach an object key unchecked
    return f"runs/{run_id}/meta.json"


def workspace_key(run_id: str) -> str:
    return f"runs/{run_id}/workspace.db"


def lease_key(run_id: str) -> str:
    return f"runs/{run_id}/lease.json"


def inbox_prefix(run_id: str) -> str:
    return f"runs/{run_id}/inbox/"


def spend_key(run_id: str, month: str) -> str:
    return f"runs/{run_id}/spend/{month}.json"


def _settings_of(data: bytes) -> TeamSettings:
    return TeamSettings.model_validate_json(data)


class Team:
    def __init__(self, store: BlobStore, seed_admins: list[str] | None = None) -> None:
        self.store = store
        self.seed_admins = [a.strip().lower() for a in seed_admins or [] if a.strip()]

    # settings and audit -----------------------------------------------------------
    def settings(self) -> TeamSettings:
        blob = self.store.get(SETTINGS_KEY)
        if blob is None:
            return TeamSettings(admins=self.seed_admins)
        return _settings_of(blob.data)

    def save_settings(self, settings: TeamSettings, actor: str) -> TeamSettings:
        before = self.settings().model_dump(mode="json")
        settings.admins = sorted({a.strip().lower() for a in settings.admins})
        self.store.put(SETTINGS_KEY, settings.model_dump_json(indent=2).encode())
        after = settings.model_dump(mode="json")
        changes = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
        self.audit(actor, "settings.update", SETTINGS_KEY, changes)
        return settings

    def set_allowed_models(self, names: list[str], actor: str) -> TeamSettings:
        """Change only the allow-list, keeping any other setting saved at the same time."""
        for _ in range(20):
            blob = self.store.get(SETTINGS_KEY)
            settings = self.settings() if blob is None else _settings_of(blob.data)
            before = settings.allowed_models
            settings = TeamSettings(**{**settings.model_dump(), "allowed_models": names})
            try:
                self.store.put(
                    SETTINGS_KEY,
                    settings.model_dump_json(indent=2).encode(),
                    blob.generation if blob else 0,
                )
            except PreconditionFailed:
                continue
            if settings.allowed_models != before:
                changes = {"allowed_models": [before, settings.allowed_models]}
                self.audit(actor, "settings.update", SETTINGS_KEY, changes)
            return settings
        raise RuntimeError("team settings kept changing; giving up")

    def audit(self, actor: str, action: str, target: str, changes: dict | None = None) -> None:  # type: ignore[type-arg]
        entry = AuditEntry(actor=actor, action=action, target=target, changes=changes or {})
        self.store.put(f"team/audit/{entry.id}.json", entry.model_dump_json().encode(), 0)

    def deployment_config(self) -> bytes | None:
        blob = self.store.get(CONFIG_KEY)
        return blob.data if blob else None

    # runs -------------------------------------------------------------------------
    def create_run(self, meta: RunMeta) -> RunMeta:
        self.store.put(meta_key(meta.id), meta.model_dump_json(indent=2).encode(), 0)
        return meta

    def get_run(self, run_id: str) -> RunMeta:
        blob = self.store.get(meta_key(run_id))
        if blob is None:
            raise RunNotFound(run_id)
        return RunMeta.model_validate_json(blob.data)

    def update_run(self, run_id: str, change: Callable[[RunMeta], None]) -> RunMeta:
        """Read, change and write back with a generation check, retrying on a race."""
        for _ in range(20):
            blob = self.store.get(meta_key(run_id))
            if blob is None:
                raise RunNotFound(run_id)
            meta = RunMeta.model_validate_json(blob.data)
            change(meta)
            meta.updated_at = utcnow()
            try:
                self.store.put(
                    meta_key(run_id), meta.model_dump_json(indent=2).encode(), blob.generation
                )
                return meta
            except PreconditionFailed:
                continue
        raise RuntimeError(f"run {run_id}: metadata kept changing; giving up")

    def list_runs(self, include_deleted: bool = False) -> list[RunMeta]:
        metas = []
        for key in self.store.list("runs/"):
            if key.endswith("/meta.json") and key.count("/") == 2:
                blob = self.store.get(key)
                if blob is not None:
                    meta = RunMeta.model_validate_json(blob.data)
                    if include_deleted or meta.state != HostedState.DELETED:
                        metas.append(meta)
        return sorted(metas, key=lambda m: m.created_at, reverse=True)

    def delete_run_data(self, run_id: str) -> None:
        """Remove everything of a run but its metadata, which stays as a tombstone."""
        for key in self.store.list(f"runs/{run_id}/"):
            if key != meta_key(run_id):
                self.store.delete(key)

    # steering inbox -----------------------------------------------------------------
    def send(self, request: SteeringRequest) -> SteeringRequest:
        key = f"{inbox_prefix(request.run_id)}{request.id}.json"
        self.store.put(key, request.model_dump_json().encode(), 0)
        return request

    def inbox(self, run_id: str) -> list[tuple[str, SteeringRequest]]:
        items = []
        for key in self.store.list(inbox_prefix(run_id)):
            blob = self.store.get(key)
            if blob is not None:
                items.append((key, SteeringRequest.model_validate_json(blob.data)))
        return sorted(items, key=lambda item: (item[1].at, item[1].id))

    # spend ------------------------------------------------------------------------
    def write_spend(self, run_id: str, spend: MonthSpend) -> None:
        self.store.put(spend_key(run_id, spend.month), spend.model_dump_json().encode())

    def month_spend(self, month: str | None = None, at: datetime | None = None) -> MonthSpend:
        month = month or month_of(at or utcnow())
        total = MonthSpend(month=month)
        suffix = f"/spend/{month}.json"
        for key in self.store.list("runs/"):
            if key.endswith(suffix):
                blob = self.store.get(key)
                if blob is not None:
                    total.add(MonthSpend.model_validate_json(blob.data))
        return total
