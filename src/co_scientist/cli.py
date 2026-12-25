"""`co-scientist` command line (contracts/cli.md)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable, Coroutine
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, NoReturn, TypeVar

import typer
from pydantic import BaseModel, ValidationError
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from co_scientist import budget_raise, export, model_choice, steering, views
from co_scientist.config import AppConfig, ConfigError, apply_overrides
from co_scientist.literature.credibility import source_facts
from co_scientist.memory.store import NotFoundError
from co_scientist.models.base import AgentName
from co_scientist.models.control import RunControl
from co_scientist.models.goal import Attachment, ResearchGoal, SafetyVerdict
from co_scientist.models.hypothesis import Hypothesis, HypothesisStatus, ScientistMark
from co_scientist.models.model_config import ModelKind, ModelSettings
from co_scientist.models.review import ReviewVerdict
from co_scientist.models.run import Budget, BudgetRaise, LiteratureSourceKind, Run, RunStatus
from co_scientist.models.telemetry import AgentTask, ModelCallRecord, SourceRecord, TaskStatus
from co_scientist.providers.base import Message, ProviderError
from co_scientist.providers.region_policy import RegionPolicyError, classify, policy_problems
from co_scientist.providers.registry import (
    AgentPlan,
    CapabilityError,
    ProviderRegistry,
    plan_agents,
)
from co_scientist.references import hypothesis_names, link_references, truncate
from co_scientist.supervisor.supervisor import GoalRefusedError, Supervisor, run_configuration
from co_scientist.workspace import Workspace

EXIT_USER = 1
EXIT_REFUSED = 2
EXIT_BUDGET = 3
EXIT_INTERNAL = 4
EXIT_CAPABILITY = 5

MIN_TOKEN_BUDGET = 50_000

app = typer.Typer(help="Co-Scientist: generate, review and rank research hypotheses.")
models_app = typer.Typer(help="Model profiles and per-agent assignment.")
goal_app = typer.Typer(help="Research goals.")
run_app = typer.Typer(help="Plan, start and inspect runs.")
hyp_app = typer.Typer(help="Hypotheses in a run.")
review_app = typer.Typer(help="Scientist reviews.")
app.add_typer(models_app, name="models")
app.add_typer(goal_app, name="goal")
app.add_typer(run_app, name="run")
app.add_typer(hyp_app, name="hypotheses")
app.add_typer(review_app, name="review")
hosted_app = typer.Typer(help="Team deployment: the API service and run workers (specs/003).")
app.add_typer(hosted_app, name="hosted")

console = Console()
err_console = Console(stderr=True)
T = TypeVar("T")


class State:
    workspace_path: Path = Path(".co-scientist")
    config_path: Path | None = None
    json_output: bool = False


state = State()


@app.callback()
def main(
    workspace: Annotated[
        Path, typer.Option(help="Workspace directory holding the database.")
    ] = Path(".co-scientist"),
    config: Annotated[
        Path | None, typer.Option(help="Model configuration file (co-scientist.toml).")
    ] = None,
    json_output: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    state.workspace_path = workspace
    state.config_path = config
    state.json_output = json_output


def fail(message: str, code: int = EXIT_USER) -> NoReturn:
    if state.json_output:
        print(json.dumps({"error": message, "exit_code": code}))
    else:
        err_console.print(f"[red]error:[/red] {message}")
    raise typer.Exit(code)


def emit(data: Any) -> None:
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="json")
    print(json.dumps(data, indent=2, default=str))


def open_workspace() -> Workspace:
    try:
        return Workspace.open(state.workspace_path, state.config_path)
    except ConfigError as exc:
        fail(str(exc))


def run_async[T](factory: Callable[[], Coroutine[Any, Any, T]]) -> T:
    try:
        return asyncio.run(factory())
    except GoalRefusedError as exc:
        fail(f"refused by the safety screen: {exc}", EXIT_REFUSED)
    except CapabilityError as exc:
        fail("model capabilities: " + "; ".join(exc.problems), EXIT_CAPABILITY)
    except RegionPolicyError as exc:
        fail("; ".join(exc.problems), EXIT_CAPABILITY)
    except (ConfigError, NotFoundError, ValidationError, ValueError) as exc:
        fail(str(exc))
    except ProviderError as exc:
        fail(f"model provider error: {exc}", EXIT_INTERNAL)


# models ----------------------------------------------------------------------
def _agent_table(config: AppConfig) -> list[dict[str, Any]]:
    run_cfg = run_configuration(
        ResearchGoal(text="(configuration check)"), config, Budget(max_iterations=1)
    )
    plans = plan_agents(run_cfg)
    rows = []
    for agent in AgentName:
        plan = plans[agent]
        settings = config.settings_for(agent)
        profile = config.profiles.get(plan.profile)
        route = classify(profile, config.region_policy) if profile else None
        rows.append(
            {
                "agent": agent.value,
                "profile": plan.profile,
                "provider": plan.provider,
                "model": plan.model,
                "location": route.location if route else None,
                "region": route.label if route else None,
                "settings": settings.model_dump(exclude_none=True),
                "structured_output": plan.structured.value,
                "literature": plan.literature.value,
                "literature_source": plan.literature_source.value,
                "web_fallback": _web_fallback(config, plan),
                "similarity": plan.similarity.value if plan.similarity else None,
                "notes": plan.notes,
                "problems": plan.problems,
            }
        )
    return rows


@models_app.command("list")
def models_list() -> None:
    """Show model profiles and the resolved agent → model table."""
    ws = open_workspace()
    rows = _agent_table(ws.config)
    if state.json_output:
        emit(
            {
                "source": ws.config.source,
                "profiles": {
                    n: p.model_dump(mode="json", exclude={"name"})
                    for n, p in ws.config.profiles.items()
                },
                "agents": rows,
                "embedding_model": ws.config.embedding_model,
                "similarity": ws.config.similarity.value,
                "literature": ws.config.literature.model_dump(mode="json"),
            }
        )
        return
    console.print(f"Configuration: {ws.config.source}")
    profiles = Table("profile", "provider", "model", "kind", "endpoint", "capabilities", "pricing")
    for name, p in ws.config.profiles.items():
        caps = p.capabilities
        cap_text = (
            f"json={caps.structured_output.value} tools={caps.tool_calling} "
            f"search={caps.builtin_web_search} ctx={caps.context_window}"
        )
        price = f"${p.pricing.input_per_mtok}/${p.pricing.output_per_mtok}" if p.pricing else "?"
        profiles.add_row(
            name, p.provider.value, p.model, p.kind.value, p.base_url or "default", cap_text, price
        )
    console.print(profiles)
    _print_agent_rows(rows)


def _web_fallback(config: AppConfig, plan: AgentPlan) -> str | None:
    """Whether this agent may add built-in web search at run time (specs/007 FR-018)."""
    lit = config.literature
    uses_fallback = (
        plan.literature_source
        in (LiteratureSourceKind.SCHOLARLY_API, LiteratureSourceKind.LOCAL_CORPUS)
        and lit.effective_fallback == LiteratureSourceKind.BUILTIN
    )
    if not uses_fallback:
        return None
    return "available" if plan.web_fallback else "unavailable"


def _literature_text(row: dict[str, Any]) -> str:
    if row["literature"] == "none":
        return "none"
    text = f"{row['literature']}: {row['literature_source']}"
    if row["web_fallback"] == "available":
        text += " + web fallback"
    return text


def _print_agent_rows(rows: list[dict[str, Any]]) -> None:
    table = Table(
        "agent", "profile", "model", "location", "settings", "json", "literature", "notes"
    )
    for r in rows:
        notes = "; ".join(r["notes"] + [f"[red]{p}[/red]" for p in r["problems"]])
        location = f"{r['location']} ({r['region']})" if r["location"] else ""
        table.add_row(
            r["agent"],
            r["profile"],
            r["model"],
            location,
            json.dumps(r["settings"]) if r["settings"] else "",
            r["structured_output"],
            _literature_text(r),
            notes,
        )
    console.print(table)


@models_app.command("check")
def models_check(
    agent: Annotated[str | None, typer.Option(help="Check only this agent's model.")] = None,
    ping: Annotated[bool, typer.Option(help="Send a minimal request to each endpoint.")] = True,
) -> None:
    """Validate the configuration and reach each endpoint."""
    ws = open_workspace()
    rows = _agent_table(ws.config)
    if agent is not None:
        rows = [r for r in rows if r["agent"] == agent]
        if not rows:
            fail(f"unknown agent {agent!r}")
    names = {r["profile"] for r in rows}
    if agent is None and ws.config.embedding_model:
        names.add(ws.config.embedding_model)
    reach: dict[str, str] = {}
    if ping:

        async def ping_all() -> None:
            registry = ProviderRegistry(ws.config.profiles, region_policy=ws.config.region_policy)
            try:
                for name in sorted(names):
                    profile = ws.config.profiles[name]
                    provider = registry.get(name)
                    try:
                        if profile.kind == ModelKind.EMBEDDING:
                            await provider.embed(["ping"])
                        else:
                            await provider.complete(
                                "Reply with the single word OK.",
                                [Message(role="user", text="ping")],
                                [],
                                ModelSettings(max_tokens=256),
                                None,
                            )
                        reach[name] = "ok"
                    except RegionPolicyError:
                        reach[name] = "not contacted: refused by the region policy"
                    except Exception as exc:
                        reach[name] = f"unreachable: {exc}"
            finally:
                await registry.aclose()

        asyncio.run(ping_all())
    problems = [p for r in rows for p in r["problems"]]
    region_problems = policy_problems(ws.config.profiles, ws.config.region_policy)
    unreachable = {n: v for n, v in reach.items() if v != "ok"}
    ok = not problems and not region_problems and not unreachable
    if state.json_output:
        emit(
            {
                "agents": rows,
                "endpoints": reach,
                "region_problems": region_problems,
                "ok": ok,
            }
        )
    else:
        _print_agent_rows(rows)
        for name, status in sorted(reach.items()):
            colour = "green" if status == "ok" else "red"
            console.print(f"[{colour}]{name}: {status}[/{colour}]")
        for problem in region_problems:
            console.print(f"[red]{problem}[/red]")
    if region_problems:
        raise typer.Exit(EXIT_CAPABILITY)
    if not ok:
        raise typer.Exit(EXIT_USER)


# goals -----------------------------------------------------------------------
@goal_app.command("new")
def goal_new(
    text: Annotated[str, typer.Argument(help="The research goal in plain language.")],
    constraint: Annotated[list[str] | None, typer.Option(help="Constraint (repeatable).")] = None,
    preference: Annotated[list[str] | None, typer.Option(help="Preference (repeatable).")] = None,
    seed: Annotated[
        list[str] | None, typer.Option(help="Your own starting hypothesis (repeatable).")
    ] = None,
    attach: Annotated[
        list[Path] | None, typer.Option(help="Reference document to include (repeatable).")
    ] = None,
) -> None:
    """Create a research goal and run the safety screen."""
    ws = open_workspace()
    attachments = [Attachment(name=p.name, content=p.read_text()) for p in attach or []]
    goal = ResearchGoal(
        text=text,
        constraints=constraint or [],
        preferences=preference or [],
        seed_hypotheses=seed or [],
        attachments=attachments,
    )

    async def screen() -> ResearchGoal:
        registry = ProviderRegistry(ws.config.profiles, region_policy=ws.config.region_policy)
        try:
            return await Supervisor(ws.memory, registry).screen(goal, ws.config)
        finally:
            await registry.aclose()

    goal = run_async(screen)
    if state.json_output:
        emit(
            {
                "goal_id": goal.id,
                "safety_verdict": goal.safety_verdict,
                "reason": goal.safety_reason,
            }
        )
    else:
        console.print(f"Goal {goal.id}: {goal.safety_verdict.value} ({goal.safety_reason})")
    if goal.safety_verdict == SafetyVerdict.REFUSED:
        raise typer.Exit(EXIT_REFUSED)


# runs ------------------------------------------------------------------------
def _budget(
    time_s: float | None, tokens: int | None, cost: float | None, iterations: int | None
) -> Budget:
    if all(v is None for v in (time_s, tokens, cost, iterations)):
        iterations = 1
    if tokens is not None and tokens < MIN_TOKEN_BUDGET:
        fail(
            f"a token budget of {tokens} is too small for one iteration; "
            f"the minimum is {MIN_TOKEN_BUDGET}",
            EXIT_BUDGET,
        )
    return Budget(
        max_wall_clock_s=time_s, max_tokens=tokens, max_cost_usd=cost, max_iterations=iterations
    )


def _print_run(run: Run) -> None:
    if state.json_output:
        emit(run)
        return
    cfg = run.config
    console.print(f"Run {run.id} [{run.status.value}]")
    if run.status_message:
        console.print(f"  {run.status_message}")
    console.print(f"  budget: {cfg.budget.model_dump(exclude_none=True)}")
    console.print(
        f"  concurrency: {cfg.concurrency}, hypotheses/iteration: {cfg.hypotheses_per_iteration}"
    )
    console.print("  evaluation criteria:")
    for c in cfg.evaluation_criteria:
        console.print(f"    - {c}")
    for a in cfg.assumptions:
        console.print(f"  assumption: {a}")
    plans = plan_agents(cfg)
    table = Table("agent", "model", "json", "literature")
    for agent, plan in plans.items():
        table.add_row(
            agent.value,
            f"{plan.profile} ({plan.model})",
            plan.structured.value,
            plan.literature.value,
        )
    console.print(table)
    usage = run.usage
    cost = f"${usage.cost_usd:.2f}" + (
        f" (+{usage.cost_unknown_calls} calls with unknown price)"
        if usage.cost_unknown_calls
        else ""
    )
    console.print(f"  usage: {usage.tokens} tokens, {cost}, {usage.elapsed_s:.0f}s")


def _deployment_allow_list() -> list[str] | None:
    """The connected deployment's allowed models, or None for a standalone CLI (specs/009)."""
    if not os.environ.get("CO_SCIENTIST_HOSTED_STORE"):
        return None
    try:
        from co_scientist.hosted.runtime import team_from_env

        return team_from_env().settings().allowed_models
    except Exception as exc:  # any failure refuses the choice rather than skipping the list
        fail(f"cannot read the deployment's allowed models: {type(exc).__name__}: {exc}")


def _with_chosen_models(
    config: AppConfig, overrides: list[str], default_model: str | None
) -> AppConfig:
    """`--model` and `--default-model`, under the same rules as the web API (specs/009 FR-005)."""
    chosen: dict[str, str] = {}
    for item in overrides:
        agent, sep, profile = item.partition("=")
        if not sep:
            fail(f"--model expects AGENT=PROFILE, got {item!r}")
        chosen[agent.strip()] = profile.strip()
    if default_model is not None:
        # A choice for every agent it changes: those with no model of their own.
        for name in model_choice.ASSIGNABLE:
            if name not in config.agent_models:
                chosen.setdefault(name.value, default_model)
    if chosen:
        problems = model_choice.check(config, chosen, _deployment_allow_list())
        if problems:
            capability = all(p.capability for p in problems)
            fail("; ".join(map(str, problems)), EXIT_CAPABILITY if capability else EXIT_USER)
    try:
        known = model_choice.with_catalogue(config, chosen.values())
        return apply_overrides(known, overrides, default_model)
    except ConfigError as exc:
        fail(str(exc))


@run_app.command("plan")
def run_plan(
    goal_id: str,
    budget_time: Annotated[float | None, typer.Option(help="Max wall-clock seconds.")] = None,
    budget_tokens: Annotated[int | None, typer.Option(help="Max model tokens.")] = None,
    budget_cost: Annotated[float | None, typer.Option(help="Max estimated cost in USD.")] = None,
    max_iterations: Annotated[int | None, typer.Option(help="Max iterations.")] = None,
    concurrency: Annotated[int, typer.Option(help="Agent tasks run in parallel.")] = 8,
    hypotheses: Annotated[int, typer.Option(help="New hypotheses per iteration.")] = 10,
    model: Annotated[
        list[str] | None, typer.Option(help="AGENT=PROFILE override (repeatable).")
    ] = None,
    default_model: Annotated[str | None, typer.Option(help="Default model profile.")] = None,
) -> None:
    """Draft a run configuration for review."""
    ws = open_workspace()
    budget = _budget(budget_time, budget_tokens, budget_cost, max_iterations)
    config = _with_chosen_models(ws.config, model or [], default_model)

    async def plan() -> Run:
        goal = ws.memory.get(ResearchGoal, goal_id)
        registry = ProviderRegistry(config.profiles, region_policy=config.region_policy)
        try:
            return await Supervisor(ws.memory, registry).plan_run(
                goal, config, budget, concurrency=concurrency, hypotheses_per_iteration=hypotheses
            )
        finally:
            await registry.aclose()

    _print_run(run_async(plan))


@run_app.command("edit")
def run_edit(
    run_id: str,
    criterion: Annotated[
        list[str] | None, typer.Option(help="Replace the evaluation criteria (repeatable).")
    ] = None,
    budget_time: Annotated[float | None, typer.Option()] = None,
    budget_tokens: Annotated[int | None, typer.Option()] = None,
    budget_cost: Annotated[float | None, typer.Option()] = None,
    max_iterations: Annotated[int | None, typer.Option()] = None,
    concurrency: Annotated[int | None, typer.Option()] = None,
) -> None:
    """Edit a draft run configuration."""
    ws = open_workspace()
    try:
        run = ws.memory.get(Run, run_id)
    except NotFoundError as exc:
        fail(str(exc))
    if run.status != RunStatus.DRAFT:
        fail(f"run {run_id} is {run.status.value}; only draft runs can be edited")
    if criterion:
        run.config.evaluation_criteria = criterion
    if any(v is not None for v in (budget_time, budget_tokens, budget_cost, max_iterations)):
        run.config.budget = _budget(budget_time, budget_tokens, budget_cost, max_iterations)
    if concurrency is not None:
        run.config.concurrency = concurrency
    run.config = run.config.model_validate(run.config.model_dump())
    ws.memory.put(run)
    _print_run(run)


def _apply_cost_limit(ws: Workspace, run_id: str, new_limit: float | None) -> None:
    """Check and record the cost limit a run is resumed with, by the team API's rule (specs/010)."""
    with ws.memory.transaction():
        try:
            run = ws.memory.get(Run, run_id)
        except NotFoundError as exc:
            fail(str(exc))
        current = run.config.budget.max_cost_usd
        try:
            budget_raise.check(run, current, new_limit)
        except budget_raise.CostLimitError as exc:
            hint = ""
            if exc.code == "cost_limit_required":
                hint = " (--budget-cost USD, the new total)"
            elif run.status == RunStatus.DRAFT:
                hint = "; change a draft with `co-scientist run edit --budget-cost`"
            fail(f"{exc}{hint}", EXIT_BUDGET)
        if current is None or new_limit is None:
            return
        raised = BudgetRaise(run_id=run.id, previous_usd=current, new_usd=new_limit, by="scientist")
        run.config.budget = run.config.budget.model_copy(update={"max_cost_usd": new_limit})
        # No longer stopped on its limit: if this process ends first, a plain start continues it.
        run.stop_reason = None
        ws.memory.put(raised)
        ws.memory.put(run)


@run_app.command("start")
def run_start(
    run_id: str,
    follow: Annotated[bool, typer.Option(help="Print progress as the run executes.")] = False,
    seed: Annotated[int | None, typer.Option(help="Random seed for match pairing.")] = None,
    budget_cost: Annotated[
        float | None,
        typer.Option(help="New total cost limit in USD, for a run that stopped on its limit."),
    ] = None,
) -> None:
    """Start or resume a run."""
    ws = open_workspace()
    _apply_cost_limit(ws, run_id, budget_cost)

    def on_event(message: str) -> None:
        if follow and not state.json_output:
            err_console.print(f"[dim]{message}[/dim]")

    async def start() -> Run:
        run = ws.memory.get(Run, run_id)
        # The policy is the deployment's current one, not the run's snapshot, so a route
        # refused since the run was planned is refused on resume too (specs/002 FR-A08).
        registry = ProviderRegistry(run.config.profiles, region_policy=ws.config.region_policy)
        try:
            supervisor = Supervisor(ws.memory, registry, on_event=on_event, seed=seed)
            return await supervisor.execute(run_id)
        finally:
            await registry.aclose()

    try:
        run = run_async(start)
    except KeyboardInterrupt:
        err_console.print("paused; resume with `co-scientist run start`")
        raise typer.Exit(EXIT_USER) from None
    _print_run(run)


@run_app.command("pause")
def run_pause(run_id: str) -> None:
    """Pause a running run once its in-flight tasks finish."""
    ws = open_workspace()
    try:
        control = steering.request_pause(ws.memory, run_id)
    except (steering.SteeringError, NotFoundError) as exc:
        fail(str(exc))
    # The run can finish while the request is being written, in which case the control comes
    # back already closed; reporting "pause requested" then would be a false result.
    _report_control(
        control,
        f"pause requested: run {run_id} pauses once its in-flight tasks finish. "
        "Resume with `co-scientist run start`.",
    )


@app.command("status")
def status_cmd(
    run_id: str,
    top: Annotated[int, typer.Option("--top", help="How many leaders to show.")] = 10,
) -> None:
    """Live status: leaderboard, budget used and left, and tasks per agent."""
    ws = open_workspace()
    try:
        run = ws.memory.get(Run, run_id)
    except NotFoundError as exc:
        fail(str(exc))
    hyps = ws.memory.list(Hypothesis, run_id=run.id)
    leaders = sorted(
        (h for h in hyps if h.status == HypothesisStatus.RANKED),
        key=lambda h: (-(h.elo or 0.0), h.id),
    )[: max(0, top)]
    tasks = ws.memory.list(AgentTask, run_id=run.id)
    per_agent: dict[str, dict[str, int]] = {}
    for task in tasks:
        row = per_agent.setdefault(task.agent.value, {s.value: 0 for s in TaskStatus})
        row[task.status.value] += 1
    calls = ws.memory.list(ModelCallRecord, run_id=run.id)
    non_eu = export.non_eu_processing(calls)
    budget = views.budget_view(run)

    if state.json_output:
        emit(views.status_payload(ws.memory, run, top))
        return

    console.rule(f"Run {run.id} [{run.status.value}]")
    if run.status_message:
        console.print(f"  {run.status_message}")
    console.print(f"  iteration {run.iteration}" + (f", {len(hyps)} hypotheses" if hyps else ""))

    budget_table = Table("limit", "used", "left")
    for line in budget:
        budget_table.add_row(line["limit"], line["used"], line["left"])
    console.print(budget_table)
    for r in ws.memory.list(BudgetRaise, run_id=run.id):
        console.print(
            f"  cost limit raised from {r.previous_usd:.2f} to {r.new_usd:.2f} USD by {r.by}, "
            f"{r.created_at:%Y-%m-%d %H:%M} UTC"
        )

    if leaders:
        board = Table("rank", "elo", "matches", "title")
        for i, h in enumerate(leaders, start=1):
            mark = {"preferred": " [*]", "rejected": " [x]"}.get(h.scientist_mark.value, "")
            board.add_row(
                str(i),
                f"{h.elo:.0f}" if h.elo is not None else "-",
                str(h.matches_played),
                (h.title or h.summary[:70]) + mark,
            )
        console.print(board)
    else:
        console.print("  no ranked hypotheses yet")

    if per_agent:
        task_table = Table("agent", *[s.value for s in TaskStatus])
        for agent in sorted(per_agent):
            row = per_agent[agent]
            task_table.add_row(agent, *[str(row[s.value]) for s in TaskStatus])
        console.print(task_table)
    for failure in views.task_failures(tasks):
        work = failure["agent"] + (f" ({failure['kind']})" if failure["kind"] else "")
        # Recorded text can contain brackets, which are not markup here.
        console.print(f"  {failure['count']} {work} failed: {failure['reason']}", markup=False)
    failed_calls = sum(1 for c in calls if c.error)
    console.print(
        f"  model calls: {len(calls)}"
        + (f", {failed_calls} failed" if failed_calls else "")
        + (
            f", {run.usage.cost_unknown_calls} with unknown price"
            if run.usage.cost_unknown_calls
            else ""
        )
    )
    for route in non_eu:
        console.print(
            f"  [yellow]non-EU processing: {route['model']} at {route['location']} "
            f"({route['calls']} calls)[/yellow]"
        )


# steering ---------------------------------------------------------------------
def _report_control(control: RunControl, done: str) -> None:
    pending = control.handled_at is None
    message = (
        "queued: the running supervisor applies it within a second"
        if pending
        else (control.outcome or done)
    )
    if state.json_output:
        emit({"control_id": control.id, "pending": pending, "outcome": message})
    else:
        console.print(message)


def _read_hypothesis_file(path: Path) -> tuple[str, str]:
    """A Markdown or text file: an optional `# Title` line, then the hypothesis text."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        fail(f"cannot read {path}: {exc}")
    title = ""
    first, _, rest = text.partition("\n")
    if first.startswith("# "):
        title, text = first[2:].strip(), rest.strip()
    return title, text


@hyp_app.command("add")
def hypotheses_add(
    run_id: str,
    summary: Annotated[str | None, typer.Option(help="The hypothesis.")] = None,
    rationale: Annotated[str, typer.Option(help="Why it might be true.")] = "",
    experiment: Annotated[str, typer.Option(help="How to test it.")] = "",
    title: Annotated[str, typer.Option(help="A short title.")] = "",
    file: Annotated[
        Path | None, typer.Option("--file", help="Read the hypothesis from a text file.")
    ] = None,
) -> None:
    """Add your own hypothesis. It is reviewed, then competes in the tournament."""
    if (summary is None) == (file is None):
        fail("give exactly one of --summary or --file")
    if file is not None:
        file_title, summary = _read_hypothesis_file(file)
        title = title or file_title
    ws = open_workspace()
    try:
        h = steering.add_hypothesis(ws.memory, run_id, summary or "", rationale, experiment, title)
    except (steering.SteeringError, NotFoundError) as exc:
        fail(str(exc))
    if state.json_output:
        emit(h)
    else:
        console.print(f"{h.id}: added; it will be reviewed, then enter the tournament")


@hyp_app.command("mark")
def hypotheses_mark(
    hypothesis_id: str,
    preferred: Annotated[
        bool,
        typer.Option("--preferred", help="Give it a match slot first, and evolve it first."),
    ] = False,
    rejected: Annotated[
        bool, typer.Option("--rejected", help="Remove it from the tournament.")
    ] = False,
) -> None:
    """Mark a hypothesis preferred or rejected."""
    if preferred == rejected:
        fail("give exactly one of --preferred or --rejected")
    value = ScientistMark.PREFERRED if preferred else ScientistMark.REJECTED
    ws = open_workspace()
    try:
        control = steering.mark(ws.memory, hypothesis_id, value)
    except (steering.SteeringError, NotFoundError) as exc:
        fail(str(exc))
    _report_control(control, f"marked {value.value}")


def _scores(items: list[str]) -> dict[str, int]:
    scores: dict[str, int] = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not value.strip().isdigit():
            fail(f"--score takes criterion=N, got {item!r}")
        scores[name.strip()] = int(value)
    return scores


@review_app.command("add")
def review_add(
    hypothesis_id: str,
    verdict: Annotated[ReviewVerdict, typer.Option(help="pass, fail or unsafe.")],
    critique: Annotated[str, typer.Option(help="Your review.")] = "",
    score: Annotated[
        list[str] | None, typer.Option("--score", help="criterion=N (1-5), repeatable.")
    ] = None,
) -> None:
    """Review a hypothesis. Your review feeds the next meta-review; `unsafe` withholds it."""
    scores = _scores(score or [])
    ws = open_workspace()
    try:
        review, control = steering.add_review(ws.memory, hypothesis_id, verdict, critique, scores)
    except (steering.SteeringError, NotFoundError, ValidationError) as exc:
        fail(str(exc))
    if control is None:
        if state.json_output:
            emit(
                {
                    **review.model_dump(mode="json"),
                    "informs_a_later_meta_review": steering.informs_a_later_meta_review(
                        ws.memory, review.run_id
                    ),
                }
            )
        else:
            if steering.informs_a_later_meta_review(ws.memory, review.run_id):
                console.print(f"{review.id}: recorded; it informs the next meta-review")
            else:
                console.print(
                    f"{review.id}: recorded on the hypothesis. This run has finished, so no "
                    "further meta-review will read it."
                )
        return
    if not state.json_output:
        console.print(f"{review.id}: recorded")
    _report_control(control, "withheld")


# hypotheses -------------------------------------------------------------------


@hyp_app.command("list")
def hypotheses_list(
    run_id: str,
    include_all: Annotated[
        bool, typer.Option("--all", help="Include unranked, rejected and withheld.")
    ] = False,
) -> None:
    """Ranked hypotheses for a run."""
    ws = open_workspace()
    rows = views.hypothesis_rows(views.ranked(ws.memory, run_id, include_all))
    if state.json_output:
        emit(rows)
        return
    table = Table("rank", "id", "elo", "matches", "status", "title / summary")
    for r in rows:
        table.add_row(
            str(r["rank"] or "-"),
            r["id"],
            str(r["elo"] or "-"),
            str(r["matches"]),
            r["status"],
            r["title"] or r["summary"][:100],
        )
    console.print(table)


@hyp_app.command("show")
def hypotheses_show(hypothesis_id: str) -> None:
    """A hypothesis with its reviews, matches, sources and lineage."""
    ws = open_workspace()
    try:
        h = ws.memory.get(Hypothesis, hypothesis_id)
    except NotFoundError as exc:
        fail(str(exc))
    detail = views.hypothesis_detail(ws.memory, h)
    reviews, matches, sources = detail.reviews, detail.matches, detail.sources
    elo_history = detail.elo_history
    if state.json_output:
        emit(detail.payload())
        return
    run_sources = {s.id: s for s in ws.memory.list(SourceRecord, run_id=h.run_id)}
    shown = [
        x
        for x in ws.memory.list(Hypothesis, run_id=h.run_id)
        if x.status != HypothesisStatus.WITHHELD
    ]
    names = hypothesis_names(shown, run_sources)

    def readable(text: str) -> str:
        # Source ids become "title (url)" and hypothesis ids the hypothesis's name (specs/005);
        # record text is never read as markup.
        return escape(link_references(text, run_sources, names, "plain"))

    console.rule(readable(h.title) if h.title else h.id)
    console.print(
        f"id: {h.id}   status: {h.status.value}   elo: {h.elo}   author: {h.author.value}"
        + (f"   mark: {h.scientist_mark.value}" if h.scientist_mark != ScientistMark.NONE else "")
    )
    console.print("[bold]Unverified hypothesis[/bold]: not experimentally validated.")
    console.print(f"\n[bold]Summary[/bold]\n{readable(h.summary)}")
    if h.rationale:
        console.print(f"\n[bold]Rationale[/bold]\n{readable(h.rationale)}")
    if h.experiment:
        console.print(f"\n[bold]Proposed experiment[/bold]\n{readable(h.experiment)}")
    p = h.provenance
    console.print(
        f"\n[bold]Provenance[/bold]: {p.agent.value if p.agent else 'scientist'} / {p.method}; "
        f"model {p.model_profile} ({p.provider}: {p.model}); prompt {p.prompt_version}; "
        f"parents {p.parent_ids or '-'}"
    )
    if sources:
        console.print("\n[bold]Sources[/bold]")
        for s in sources:
            console.print(escape(f"  [{s.id}] {s.title} {s.url} ({source_facts(s)})"))
    console.print(f"\n[bold]Reviews ({len(reviews)})[/bold]")
    for r in reviews:
        critique = readable(truncate(r.critique, 600))
        evidence = f" evidence: {r.evidence_strength.value}" if r.evidence_strength else ""
        console.print(f"  {r.kind.value} / {r.verdict.value} {r.scores}{evidence}\n    {critique}")
    console.print(f"\n[bold]Matches ({len(matches)})[/bold]")
    for m in matches:
        other = m.b_id if m.a_id == h.id else m.a_id
        result = "void" if m.winner_id is None else ("won" if m.winner_id == h.id else "lost")
        console.print(f"  {m.format.value} vs {other}: {result}")
    if elo_history:
        console.print(f"\nElo history: {[round(e, 1) for e in elo_history]}")


# export -----------------------------------------------------------------------
class ExportFormat(StrEnum):
    MD = "md"
    JSON = "json"


@app.command("export")
def export_run(
    run_id: str,
    fmt: Annotated[ExportFormat, typer.Option("--format", help="md or json.")] = ExportFormat.MD,
    out: Annotated[Path | None, typer.Option("--out", help="Output file path.")] = None,
) -> None:
    """Export a run's research overview and ranked hypotheses."""
    ws = open_workspace()
    try:
        data = export.collect(ws.memory, run_id)
    except NotFoundError as exc:
        fail(str(exc))
    text = export.to_json(data) if fmt == ExportFormat.JSON else export.to_markdown(data)
    path = out or Path(f"{run_id}.{fmt.value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if state.json_output:
        emit({"path": str(path), "format": fmt.value, "hypotheses": len(data.ranked)})
    else:
        console.print(str(path))


# hosted -----------------------------------------------------------------------
def _hosted_config_args() -> list[str]:
    return ["--config", str(state.config_path)] if state.config_path else []


@hosted_app.command("serve")
def hosted_serve(
    host: Annotated[str, typer.Option(help="Interface to listen on.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(envvar="PORT", help="Port to listen on.")] = 8080,
) -> None:
    """Serve the team API (configured by CO_SCIENTIST_* environment variables)."""
    try:
        import uvicorn

        from co_scientist.hosted.runtime import app_from_env
    except ImportError:
        fail("the team API needs the `hosted` extra: uv sync --extra hosted")
    try:
        api = app_from_env(extra_args=_hosted_config_args(), config_path=state.config_path)
    except (ConfigError, ValueError) as exc:
        fail(str(exc))
    uvicorn.run(api, host=host, port=port, log_level="info", proxy_headers=True)  # pragma: no cover


@hosted_app.command("worker")
def hosted_worker(
    run_id: Annotated[
        str | None, typer.Argument(help="The hosted run (default: CO_SCIENTIST_RUN_ID).")
    ] = None,
) -> None:
    """Work on one hosted run for one segment, then exit (a Cloud Run job execution)."""
    import logging

    from co_scientist.hosted import runtime
    from co_scientist.hosted.launcher import RUN_ID_ENV
    from co_scientist.hosted.team import RunNotFound
    from co_scientist.hosted.worker import Worker, WorkerOptions

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    run_id = run_id or os.environ.get(RUN_ID_ENV, "")
    if not run_id:
        fail(f"no run given (argument or {RUN_ID_ENV})")
    try:
        team = runtime.team_from_env()
        config = runtime.deployment_config(team, state.config_path)
        launcher = runtime.launcher_from_env(extra_args=_hosted_config_args())
    except (ConfigError, ValueError) as exc:
        fail(str(exc))
    execution = os.environ.get("CLOUD_RUN_EXECUTION") or f"local-{os.getpid()}"
    worker = Worker(
        team,
        config,
        launcher,
        runtime.workdir_from_env() / "worker",
        options=WorkerOptions(execution=execution),
    )
    try:
        meta = asyncio.run(worker.run_segment(run_id))
    except RunNotFound:
        fail(f"no hosted run {run_id}")
    except Exception as exc:  # recorded on the run by the worker; the job reports the failure
        fail(f"segment failed: {type(exc).__name__}: {exc}", EXIT_INTERNAL)
    if state.json_output:
        emit(meta)
    else:
        console.print(f"{meta.id}: {meta.state.value} ({meta.status_message})")


def entrypoint() -> None:  # pragma: no cover
    sys.exit(app())


if __name__ == "__main__":  # pragma: no cover
    entrypoint()
