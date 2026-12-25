"""The team's HTTP API (specs/003 contracts/api.md).

The API reads runs from their latest workspace snapshot and writes only hosted records: run
metadata, steering requests in a run's inbox, and team settings. It never calls a model: every
model call happens in a worker, behind the safety screen (FR-B05).
"""

import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from co_scientist import budget_raise, export, model_choice, views
from co_scientist.config import AppConfig, ConfigError, builtin_config
from co_scientist.hosted.access import Action, Identity, allowed, role_of
from co_scientist.hosted.identity import Unauthenticated
from co_scientist.hosted.launcher import Launcher
from co_scientist.hosted.records import (
    ACTIVE,
    FINAL,
    HostedState,
    RunMeta,
    RunModels,
    SteeringRequest,
    TeamSettings,
)
from co_scientist.hosted.redact import public_export, public_hypothesis, public_routes, public_text
from co_scientist.hosted.snapshot import SnapshotCache
from co_scientist.hosted.team import RunNotFound, Team
from co_scientist.memory.sqlite_store import SQLiteMemory
from co_scientist.memory.store import NotFoundError
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus
from co_scientist.models.run import Budget, BudgetRaise, Run
from co_scientist.models.telemetry import SourceRecord
from co_scientist.models.tournament import Cluster, TournamentMatch, current_clusters

log = logging.getLogger("co_scientist.hosted.api")

IdentityResolver = Callable[[Mapping[str, str]], Identity]


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


class NewRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    preferences: list[str] = Field(default_factory=list)
    seed_hypotheses: list[str] = Field(default_factory=list)
    budget: Budget | None = None
    models: dict[str, str] | None = None  # agent -> profile, for this run only (specs/009)


class Resume(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cost_usd: float | None = None  # the run's new total cost limit (specs/010)


class AllowedModels(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: list[str]


class Steer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["add_hypothesis", "add_review", "mark"]
    payload: dict[str, Any] = Field(default_factory=dict)


# As in the CLI: completed, refused, failed and deleted runs take no more steering.
NOT_STEERABLE = FINAL

# The web UI (specs/004): static files served behind the same identity check as the API.
UI_DIR = Path(__file__).parent / "ui"
UI_FILES = {
    "app.js": "text/javascript",
    "api.js": "text/javascript",
    "render.js": "text/javascript",
    "styles.css": "text/css",
}
# The served paths are fixed here, so a request's name only selects one of them.
UI_PATHS = {name: (UI_DIR / name, media_type) for name, media_type in UI_FILES.items()}
UI_HEADERS = {
    "cache-control": "no-cache",
    "content-security-policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
}


def create_app(
    team: Team,
    launcher: Launcher,
    identity: IdentityResolver,
    cache: SnapshotCache,
    deployment: Callable[[], AppConfig] = builtin_config,
) -> FastAPI:
    app = FastAPI(title="Co-Scientist team API", version="1")

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            {"error": exc.code, "message": exc.message, **exc.extra}, status_code=exc.status
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_body(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        message = f"{where}: {first.get('msg', 'invalid request')}" if where else "invalid request"
        return JSONResponse({"error": "invalid_body", "message": message}, status_code=422)

    def caller(request: Request) -> Identity:
        try:
            return identity(request.headers)
        except Unauthenticated as exc:
            raise ApiError(401, "unauthenticated", str(exc)) from exc

    Caller = Annotated[Identity, Depends(caller)]

    # helpers ----------------------------------------------------------------------
    def find_run(run_id: str) -> RunMeta:
        try:
            meta = team.get_run(run_id)
        except (RunNotFound, ValueError) as exc:
            raise ApiError(404, "not_found", f"no run {run_id}") from exc
        if meta.state == HostedState.DELETED:
            raise ApiError(404, "not_found", f"run {run_id} was deleted")
        return meta

    def may_change(who: Identity, meta: RunMeta) -> None:
        if not allowed(who, Action.CHANGE, team.settings(), meta):
            raise ApiError(403, "forbidden", "only the run's owner or an administrator may do this")

    def workspace(meta: RunMeta) -> tuple[SQLiteMemory, Run] | None:
        if meta.run_id is None:
            return None
        memory = cache.memory(meta.id)
        if memory is None:
            return None
        try:
            return memory, memory.get(Run, meta.run_id)
        except NotFoundError:
            return None

    def cost_raise(who: Identity, meta: RunMeta, new_limit: float | None) -> BudgetRaise | None:
        """The raise a resume asks for, checked by the rule the CLI uses (specs/010)."""
        own = meta.budget.max_cost_usd
        ws = workspace(meta) if meta.state == HostedState.STOPPED else None
        if ws is None:
            if new_limit is not None:
                raise ApiError(
                    409,
                    "cost_limit_not_raisable",
                    "the run did not stop on its own cost limit; a new cost limit cannot be given",
                )
            return None
        try:
            budget_raise.check(ws[1], own, new_limit)
        except budget_raise.CostLimitError as exc:
            status = 409 if exc.code == "cost_limit_not_raisable" else 422
            raise ApiError(status, exc.code, str(exc)) from exc
        if own is None or new_limit is None:
            return None
        return BudgetRaise(run_id=ws[1].id, previous_usd=own, new_usd=new_limit, by=who.email)

    def room_for_a_run(settings: TeamSettings) -> None:
        spend = team.month_spend()
        if spend.cost_usd >= settings.monthly_cap_usd:
            raise ApiError(
                409,
                "team_cap_reached",
                f"the team's monthly cap of {settings.monthly_cap_usd:.2f} USD is reached "
                f"({spend.cost_usd:.2f} USD spent in {spend.month})",
                cap_usd=settings.monthly_cap_usd,
                month_spend_usd=round(spend.cost_usd, 4),
                unpriced_calls=spend.unpriced_calls,
            )
        active = [m for m in team.list_runs() if m.state in ACTIVE]
        if len(active) >= settings.max_concurrent_runs:
            raise ApiError(
                409,
                "too_many_runs",
                f"{len(active)} runs are active; the team allows {settings.max_concurrent_runs}",
            )

    def models_config() -> AppConfig:
        try:
            return deployment()
        except ConfigError as exc:
            log.error("the deployment's model configuration is invalid: %s", exc)
            raise ApiError(
                503,
                "config_error",
                "the deployment's model configuration cannot be read; ask an administrator",
            ) from exc

    def chosen_models(settings: TeamSettings, models: dict[str, str]) -> RunModels:
        config = models_config()
        problems = model_choice.check(config, models, settings.allowed_models)
        if problems:
            raise ApiError(
                422,
                "invalid_models",
                "; ".join(str(p) for p in problems),
                problems=[{"agent": p.agent, "message": p.message} for p in problems],
            )
        return RunModels(
            chosen=models,
            default_model=config.default_model,
            defaults=model_choice.defaults(config),
        )

    def refuse_ineligible(names: list[str]) -> None:
        unknown = sorted(set(names) - set(model_choice.eligible(models_config())))
        if unknown:
            listed = ", ".join(repr(n) for n in unknown)
            raise ApiError(
                422, "invalid_models", f"not a Gemini model of this deployment: {listed}"
            )

    def admin_only(who: Identity, settings: TeamSettings, message: str) -> None:
        if not allowed(who, Action.SETTINGS, settings):
            raise ApiError(403, "forbidden", message)

    def meta_json(meta: RunMeta) -> dict[str, Any]:
        data = meta.model_dump(mode="json")
        data["status_message"] = public_text(meta.status_message)
        return data

    def visible(hyps: list[Hypothesis]) -> list[Hypothesis]:
        return [h for h in hyps if h.status != HypothesisStatus.WITHHELD]

    # web UI -------------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def ui_shell(who: Caller) -> FileResponse:
        return FileResponse(UI_DIR / "index.html", media_type="text/html", headers=UI_HEADERS)

    @app.get("/ui/{name}", include_in_schema=False)
    def ui_file(who: Caller, name: str) -> FileResponse:
        served = UI_PATHS.get(name)
        if served is None:
            raise ApiError(404, "not_found", f"no UI file {name}")
        path, media_type = served
        return FileResponse(path, media_type=media_type, headers=UI_HEADERS)

    # routes -------------------------------------------------------------------------
    @app.get("/api/me")
    def me(who: Caller) -> dict[str, str]:
        return {"email": who.email, "role": role_of(who, team.settings()).value}

    @app.get("/api/settings")
    def get_settings(who: Caller) -> dict[str, Any]:
        spend = team.month_spend()
        settings = team.settings()
        # Members see the allowed models through /api/models only (specs/009 FR-009).
        hidden = set() if allowed(who, Action.SETTINGS, settings) else {"allowed_models"}
        return {
            **settings.model_dump(mode="json", exclude=hidden),
            "month_spend": {
                "month": spend.month,
                "cost_usd": round(spend.cost_usd, 4),
                "unpriced_calls": spend.unpriced_calls,
                "tokens": spend.tokens,
            },
        }

    @app.put("/api/settings")
    def put_settings(who: Caller, body: TeamSettings) -> dict[str, Any]:
        current = team.settings()
        admin_only(who, current, "only administrators may change team settings")
        if not body.admins:
            raise ApiError(422, "invalid_body", "admins: at least one administrator is required")
        body.admins = sorted({a.strip().lower() for a in body.admins if a.strip()})
        if "allowed_models" not in body.model_fields_set:
            body.allowed_models = current.allowed_models  # a client that does not know the key
        added = [n for n in body.allowed_models if n not in current.allowed_models]
        if added:
            refuse_ineligible(added)
        return team.save_settings(body, who.email).model_dump(mode="json")

    @app.get("/api/models")
    def list_models(who: Caller) -> dict[str, Any]:
        """The agents a member may choose a model for, and the models to choose from."""
        config = models_config()
        offered = model_choice.selectable(config, team.settings().allowed_models)
        return {
            "agents": [
                {
                    "agent": agent,
                    "default": name,
                    "default_label": model_choice.label(config.profiles[name]),
                }
                for agent, name in model_choice.defaults(config).items()
            ],
            "models": [model_choice.describe(p, config.region_policy) for p in offered.values()],
        }

    def admin_models(settings: TeamSettings) -> dict[str, Any]:
        config = models_config()
        profiles = model_choice.eligible(config)
        return {
            "models": [
                {
                    **model_choice.describe(p, config.region_policy),
                    "allowed": name in settings.allowed_models,
                }
                for name, p in profiles.items()
            ],
            "stale": [n for n in settings.allowed_models if n not in profiles],
            "outside_policy": model_choice.outside_policy(config),
        }

    @app.get("/api/admin/models")
    def get_allowed_models(who: Caller) -> dict[str, Any]:
        settings = team.settings()
        admin_only(who, settings, "only administrators may see the list of allowed models")
        return admin_models(settings)

    @app.put("/api/admin/models")
    def put_allowed_models(who: Caller, body: AllowedModels) -> dict[str, Any]:
        admin_only(who, team.settings(), "only administrators may change the allowed models")
        refuse_ineligible(body.allowed)
        return admin_models(team.set_allowed_models(body.allowed, who.email))

    @app.get("/api/runs")
    def list_runs(who: Caller) -> list[dict[str, Any]]:
        return [meta_json(m) for m in team.list_runs()]

    @app.post("/api/runs", status_code=201)
    def create_run(who: Caller, body: NewRun) -> dict[str, Any]:
        settings = team.settings()
        models = chosen_models(settings, body.models or {})
        room_for_a_run(settings)
        meta = team.create_run(
            RunMeta(
                owner=who.email,
                goal_text=body.goal,
                constraints=body.constraints,
                preferences=body.preferences,
                seed_hypotheses=body.seed_hypotheses,
                budget=body.budget or settings.default_budget,
                budget_source="member" if body.budget else "default",
                models=models,
            )
        )
        team.audit(who.email, "run.create", meta.id)
        launcher.launch(meta.id)
        return meta_json(meta)

    @app.get("/api/runs/{run_id}")
    def get_run(who: Caller, run_id: str) -> dict[str, Any]:
        meta = find_run(run_id)
        ws = workspace(meta)
        status = views.status_payload(ws[0], ws[1]) if ws else None
        if status:
            if status["run"]["status_message"]:
                status["run"]["status_message"] = public_text(status["run"]["status_message"])
            for failure in status["task_failures"]:
                failure["reason"] = public_text(failure["reason"])
            status["non_eu_processing"] = public_routes(status["non_eu_processing"])
        raisable = budget_raise.offer(ws[1], meta.budget.max_cost_usd) if ws else None
        return {
            "meta": meta_json(meta),
            "status": status,
            # A run resumed or paused since its worker stopped is no longer stopped on its limit.
            "cost_raise": asdict(raisable)
            if raisable and meta.state == HostedState.STOPPED
            else None,
        }

    @app.get("/api/runs/{run_id}/hypotheses")
    def list_hypotheses(
        who: Caller, run_id: str, include_all: Annotated[bool, Query(alias="all")] = False
    ) -> list[dict[str, Any]]:
        meta = find_run(run_id)
        ws = workspace(meta)
        if ws is None:
            return []
        return views.hypothesis_rows(visible(views.ranked(ws[0], ws[1].id, include_all)))

    @app.get("/api/runs/{run_id}/hypotheses/{hypothesis_id}")
    def show_hypothesis(who: Caller, run_id: str, hypothesis_id: str) -> dict[str, Any]:
        meta = find_run(run_id)
        ws = workspace(meta)
        h = ws[0].find(Hypothesis, hypothesis_id) if ws else None
        if ws is None or h is None or h.run_id != ws[1].id or h.status == HypothesisStatus.WITHHELD:
            raise ApiError(404, "not_found", f"no hypothesis {hypothesis_id} in run {run_id}")
        return views.hypothesis_detail(ws[0], public_hypothesis(h)).payload()

    @app.get("/api/runs/{run_id}/tournament")
    def tournament(who: Caller, run_id: str) -> dict[str, Any]:
        meta = find_run(run_id)
        ws = workspace(meta)
        if ws is None:
            return {"matches": [], "elo_history": {}, "clusters": []}
        memory, run = ws
        hyps = memory.list(Hypothesis, run_id=run.id)
        shown = {h.id for h in visible(hyps)}
        matches = sorted(
            (
                m
                for m in memory.list(TournamentMatch, run_id=run.id)
                if m.a_id in shown and m.b_id in shown
            ),
            key=lambda m: (m.created_at, m.id),
        )
        history: dict[str, list[list[Any]]] = {}
        for m in matches:
            at = m.created_at.isoformat()
            history.setdefault(m.a_id, []).append([at, round(m.elo_after[0], 1)])
            history.setdefault(m.b_id, []).append([at, round(m.elo_after[1], 1)])
        clusters = []
        for c in current_clusters(memory.list(Cluster, run_id=run.id), hyps):
            members = [i for i in c.member_ids if i in shown]
            if members:
                clusters.append({"id": c.id, "label": c.label, "member_ids": members})
        return {
            "matches": [m.model_dump(mode="json") for m in matches],
            "elo_history": history,
            "clusters": clusters,
        }

    @app.get("/api/runs/{run_id}/sources")
    def sources(who: Caller, run_id: str) -> list[dict[str, str]]:
        """Every source retrieved during the run, to show ids in text as titles (specs/005)."""
        meta = find_run(run_id)
        ws = workspace(meta)
        if ws is None:
            return []
        return [
            {"id": s.id, "title": s.title, "url": s.url}
            for s in ws[0].list(SourceRecord, run_id=ws[1].id)
        ]

    @app.get("/api/runs/{run_id}/overview")
    def overview(who: Caller, run_id: str) -> dict[str, Any]:
        """The latest research overview and feedback, as the export would show them (specs/006)."""
        meta = find_run(run_id)
        ws = workspace(meta)
        if ws is None:
            return {"overview": None, "feedback": None}
        metas = export.visible_meta_reviews(ws[0], ws[1].id)
        overviews = [m for m in metas if m.kind == export.OVERVIEW]
        feedback = [m for m in metas if m.kind != export.OVERVIEW]
        latest = max(feedback, key=lambda m: (m.iteration, m.created_at), default=None)
        return {
            "overview": overviews[-1].model_dump(mode="json") if overviews else None,
            "feedback": latest.model_dump(mode="json") if latest else None,
        }

    @app.get("/api/runs/{run_id}/export")
    def export_run(who: Caller, run_id: str, format: Literal["md", "json"] = "md") -> Response:
        meta = find_run(run_id)
        ws = workspace(meta)
        if ws is None:
            raise ApiError(409, "not_planned", "the run has no results yet")
        data = public_export(export.collect(ws[0], ws[1].id))
        if format == "json":
            text, media = export.to_json(data, hide_connections=True), "application/json"
        else:
            text, media = export.to_markdown(data), "text/markdown; charset=utf-8"
        name = f"{meta.id}.{format}"
        return Response(
            text,
            media_type=media,
            headers={"content-disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/api/runs/{run_id}/steer", status_code=202)
    def steer(who: Caller, run_id: str, body: Steer) -> dict[str, Any]:
        meta = find_run(run_id)
        may_change(who, meta)
        if meta.state in NOT_STEERABLE:
            raise ApiError(409, "not_steerable", f"the run is {meta.state.value}")
        request = team.send(
            SteeringRequest(
                run_id=meta.id, actor=who.email, action=body.action, payload=body.payload
            )
        )
        if meta.state not in ACTIVE:
            launcher.launch(meta.id)  # a short worker applies it to the stopped run's workspace
        return request.model_dump(mode="json")

    @app.post("/api/runs/{run_id}/pause", status_code=202)
    def pause(who: Caller, run_id: str) -> dict[str, Any]:
        meta = find_run(run_id)
        may_change(who, meta)
        if meta.state not in ACTIVE:
            raise ApiError(409, "not_running", f"the run is {meta.state.value}")

        def hold(m: RunMeta) -> None:
            if m.state in (HostedState.QUEUED, HostedState.BETWEEN_SEGMENTS):
                m.state, m.status_message = HostedState.PAUSED, "paused by its owner"

        meta = team.update_run(meta.id, hold)
        if meta.state == HostedState.RUNNING:
            team.send(SteeringRequest(run_id=meta.id, actor=who.email, action="pause"))
        team.audit(who.email, "run.pause", meta.id)
        return meta_json(meta)

    @app.post("/api/runs/{run_id}/resume", status_code=202)
    def resume(who: Caller, run_id: str, body: Resume | None = None) -> dict[str, Any]:
        meta = find_run(run_id)
        may_change(who, meta)
        if meta.state not in (HostedState.PAUSED, HostedState.STOPPED):
            raise ApiError(409, "not_resumable", f"the run is {meta.state.value}")
        raised = cost_raise(who, meta, body.max_cost_usd if body else None)
        room_for_a_run(team.settings())
        was = meta

        def requeue(m: RunMeta) -> None:
            if raised and (m.state != was.state or m.budget != was.budget):
                raise ApiError(409, "not_resumable", "the run was resumed or changed meanwhile")
            if m.state in (HostedState.PAUSED, HostedState.STOPPED):
                m.state, m.status_message = HostedState.QUEUED, "queued to resume"
                m.consecutive_failures = 0
                if raised:
                    m.budget = m.budget.model_copy(update={"max_cost_usd": raised.new_usd})
                    m.budget_raises.append(raised)

        meta = team.update_run(meta.id, requeue)
        if meta.state != HostedState.QUEUED:
            raise ApiError(409, "not_resumable", f"the run is {meta.state.value}")
        changes = {"max_cost_usd": [raised.previous_usd, raised.new_usd]} if raised else None
        team.audit(who.email, "run.resume", meta.id, changes)
        launcher.launch(meta.id)
        return meta_json(meta)

    @app.delete("/api/runs/{run_id}", status_code=204)
    def delete(who: Caller, run_id: str) -> Response:
        meta = find_run(run_id)
        may_change(who, meta)
        was = meta.state

        def tombstone(m: RunMeta) -> None:
            m.state, m.status_message = HostedState.DELETED, f"deleted by {who.email}"

        team.update_run(meta.id, tombstone)
        team.audit(who.email, "run.delete", meta.id)
        if was != HostedState.RUNNING:
            team.delete_run_data(meta.id)  # a running worker removes it at its next check
        return Response(status_code=204)

    return app
