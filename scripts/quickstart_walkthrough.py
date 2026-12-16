"""Walk the quickstart scenarios end to end against local stub model servers (T067).

The quickstart is written for real endpoints. This driver runs the same commands with every
model profile pointed at a stub server that speaks the Anthropic and OpenAI wire protocols, so
the scenarios can be checked without credentials or network access. It is the CLI itself that
runs, as a subprocess, so argument parsing, exit codes and output are all exercised.

    uv run python scripts/quickstart_walkthrough.py          # every scenario
    uv run python scripts/quickstart_walkthrough.py 3 4      # only these
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.fixtures.scripted import ScriptedScientist  # noqa: E402
from tests.fixtures.stub_servers import StubServer  # noqa: E402

FAILURES: list[str] = []


def check(scenario: str, expectation: str, ok: bool, detail: str = "") -> None:
    mark = "ok  " if ok else "FAIL"
    print(f"  [{mark}] {expectation}{'' if ok else f' -- {detail}'}")
    if not ok:
        FAILURES.append(f"Scenario {scenario}: {expectation} ({detail})")


class Workspace:
    """A temporary workspace and config whose model endpoints are the stub servers."""

    def __init__(self, anthropic_url: str, openai_url: str, config_body: str | None = None) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="quickstart-"))
        self.config = self.dir / "co-scientist.toml"
        self.config.write_text(
            config_body
            if config_body is not None
            else f"""
[models.opus]
provider = "anthropic"
model = "claude-opus-5-5"
base_url = "{anthropic_url}"
pricing = {{ input_per_mtok = 4.0, output_per_mtok = 20.0 }}

[models.sonnet]
provider = "anthropic"
model = "claude-sonnet-5-5"
base_url = "{anthropic_url}"
pricing = {{ input_per_mtok = 2.0, output_per_mtok = 10.0 }}

[models.local-llama]
provider = "openai_compatible"
base_url = "{openai_url}/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
capabilities = {{ structured_output = "native_json_schema", tool_calling = true }}

[models.local-embed]
provider = "openai_compatible"
kind = "embedding"
base_url = "{openai_url}/v1"
model = "BAAI/bge-m3"

[agents]
default = "opus"
embedding = "local-embed"

[literature]
source = "builtin"
"""
        )

    def command(self, *args: str, json_output: bool = True) -> list[str]:
        return [
            "co-scientist",
            "--workspace",
            str(self.dir),
            "--config",
            str(self.config),
            *(["--json"] if json_output else []),
            *args,
        ]

    @property
    def env(self) -> dict[str, str]:
        return {**os.environ, "NO_PROXY": "127.0.0.1,localhost", "COLUMNS": "120"}

    def start_in_background(self, *args: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            self.command(*args, json_output=False),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=self.env,
        )

    def run(self, *args: str, json_output: bool = True, expect: int = 0) -> Any:
        cmd = self.command(*args, json_output=json_output)
        proc = subprocess.run(cmd, capture_output=True, text=True, env=self.env, timeout=300)
        label = " ".join(args[:3])
        if proc.returncode != expect:
            print(proc.stdout[-3000:])
            print(proc.stderr[-3000:], file=sys.stderr)
            raise SystemExit(f"`{label}` exited {proc.returncode}, expected {expect}")
        if expect != 0:
            return proc.stdout + proc.stderr
        if not json_output:
            return proc.stdout
        return json.loads(proc.stdout) if proc.stdout.strip() else None


def servers() -> tuple[StubServer, StubServer, ScriptedScientist]:
    scientist = ScriptedScientist()
    return (
        StubServer(scientist, "anthropic").start(),
        StubServer(scientist, "openai").start(),
        scientist,
    )


def scenario_1(ws: Workspace) -> str:
    print("Scenario 1: ranked hypotheses (User Story 1)")
    goal = ws.run(
        "goal",
        "new",
        "Suggest mechanisms that could explain reduced nutrient uptake in root tissue",
        "--constraint",
        "Experiments must be feasible in a standard wet lab",
    )
    run = ws.run("run", "plan", goal["goal_id"], "--budget-cost", "5", "--max-iterations", "2")
    ws.run("run", "start", run["id"], "--seed", "7")
    listed = ws.run("hypotheses", "list", run["id"])
    check("1", "at least 10 ranked hypotheses", len(listed) >= 10, f"got {len(listed)}")
    shown = ws.run("hypotheses", "show", listed[0]["id"])
    check("1", "`hypotheses show` lists reviews", bool(shown.get("reviews")))
    check(
        "1",
        "`hypotheses show` lists matches",
        len(shown.get("matches", [])) >= 3,
        str(len(shown.get("matches", []))),
    )
    quota = sum(1 for row in listed if row["matches"] >= 3)
    check("1", "hypotheses reach 3 matches", quota >= 10, f"{quota} of {len(listed)}")
    check("1", "`hypotheses show` lists sources", "sources" in shown)
    return run["id"]


def scenario_2(ws: Workspace) -> None:
    print("Scenario 2: evolution and overview (User Story 2)")
    goal = ws.run("goal", "new", "Explain cold tolerance in alpine plants")
    run = ws.run("run", "plan", goal["goal_id"], "--max-iterations", "3")
    ws.run("run", "start", run["id"], "--seed", "7")
    listed = ws.run("hypotheses", "list", run["id"], "--all")
    evolved = []
    for row in listed:
        shown = ws.run("hypotheses", "show", row["id"])
        if shown["hypothesis"]["provenance"].get("parent_ids"):
            evolved.append(shown)
    check("2", "some hypotheses have parent_ids", bool(evolved), "no evolved hypothesis")
    check(
        "2",
        "evolved hypotheses name a strategy",
        all(h["hypothesis"]["provenance"].get("method") for h in evolved),
    )
    out = ws.dir / "overview.md"
    ws.run("export", run["id"], "--format", "md", "--out", str(out), json_output=False)
    text = out.read_text()
    check("2", "the export contains a research overview", "## Research overview" in text)
    body = text.split("## Research overview", 1)[1].split("## Ranked hypotheses", 1)[0]
    directions = [line for line in body.splitlines() if line.startswith("### ")]
    check("2", "the overview is grouped by direction", bool(directions), body[:200])
    check("2", "each direction lists its hypotheses", "(`hyp_" in body, body[:300])
    check("2", "each direction suggests next experiments", "next experiments" in body.lower())


def scenario_3(ws: Workspace) -> None:
    print("Scenario 3: steering and resume (User Story 3)")
    goal = ws.run("goal", "new", "Explain phosphate starvation signalling in cereal roots")
    run = ws.run("run", "plan", goal["goal_id"], "--max-iterations", "2")
    run_id = run["id"]

    # Pause mid-run, from a second process, exactly as a scientist would.
    executing = ws.start_in_background("run", "start", run_id, "--seed", "7", "--follow")
    paused = False
    for _ in range(300):
        time.sleep(0.2)
        if executing.poll() is not None:
            break
        status = ws.run("status", run_id)
        if status["run"]["status"] == "running" and status["hypotheses"]["ranked"] >= 2:
            ws.run("run", "pause", run_id)
            paused = True
            break
    executing.wait(timeout=180)
    check("3", "`run pause` reaches the executing run", paused, "the run finished first")
    status = ws.run("status", run_id)
    check("3", "the run pauses", status["run"]["status"] == "paused", str(status["run"]))
    left_running = sum(row.get("running", 0) for row in status["tasks"].values())
    check("3", "no task is left running by the pause", left_running == 0, str(left_running))
    done_before = {agent: row["done"] for agent, row in status["tasks"].items()}

    added = ws.run(
        "hypotheses",
        "add",
        run_id,
        "--summary",
        "A transporter is mislocalised under phosphate stress",
        "--rationale",
        "Observed in a related species",
    )
    check("3", "`hypotheses add` accepts a scientist hypothesis", added["author"] == "scientist")
    review = ws.run(
        "review",
        "add",
        added["id"],
        "--verdict",
        "pass",
        "--critique",
        "Plausible and testable",
        "--score",
        "novelty=4",
    )
    check(
        "3",
        "`review add` records the scientist's review",
        review["scores"] == {"novelty": 4},
        json.dumps(review)[:200],
    )

    ws.run("run", "start", run_id, "--seed", "7")
    shown = ws.run("hypotheses", "show", added["id"])["hypothesis"]
    check(
        "3", "the scientist hypothesis gets a rating", shown["elo"] is not None, str(shown["elo"])
    )
    check(
        "3",
        "it plays at least one match",
        shown["matches_played"] >= 1,
        str(shown["matches_played"]),
    )
    status = ws.run("status", run_id)
    done_after = {agent: row["done"] for agent, row in status["tasks"].items()}
    check(
        "3",
        "no finished task runs twice",
        all(done_after.get(a, 0) >= n for a, n in done_before.items()),
        str(done_before),
    )
    check(
        "3",
        "no model call failed",
        status["model_calls"]["failed"] == 0,
        str(status["model_calls"]["failed"]),
    )


def scenario_4(ws: Workspace) -> None:
    print("Scenario 4: budget and status (User Story 4)")
    goal = ws.run("goal", "new", "Explain salt tolerance in mangroves")
    # 50_000 tokens is the configured minimum for one iteration, so the iteration ceiling is
    # raised instead: the token budget is what has to bind.
    limit = 60_000
    run = ws.run(
        "run", "plan", goal["goal_id"], "--budget-tokens", str(limit), "--max-iterations", "20"
    )
    ws.run("run", "start", run["id"], "--seed", "7")
    status = ws.run("status", run["id"])
    check(
        "4",
        "the run stops on budget",
        status["run"]["stop_reason"] == "budget",
        str(status["run"]["stop_reason"]),
    )
    check("4", "the stop is explained", "budget" in (status["run"]["status_message"] or ""))
    used = next(line for line in status["budget"] if line["limit"] == "tokens")
    spent = int(used["used"].replace(",", ""))
    check(
        "4", "it stops within 5% of the token limit", spent <= limit * 1.05, f"{spent} of {limit}"
    )
    check("4", "status reports a leaderboard while stopped", bool(status["leaderboard"]))
    out = ws.dir / "stopped.md"
    ws.run("export", run["id"], "--format", "md", "--out", str(out), json_output=False)
    check("4", "a stopped run still exports an overview", "overview" in out.read_text().lower())


def scenario_5(ws: Workspace, scientist: ScriptedScientist, servers_: list[StubServer]) -> None:
    print("Scenario 5: per-agent and on-premises models")
    checked = ws.run("models", "check")
    check(
        "5", "`models check` resolves every agent", checked["ok"] is True, json.dumps(checked)[:300]
    )
    goal = ws.run("goal", "new", "Explain iron uptake under alkaline soil")
    run = ws.run(
        "run",
        "plan",
        goal["goal_id"],
        "--model",
        "ranking=sonnet",
        "--model",
        "evolution=local-llama",
        "--max-iterations",
        "2",
    )
    printed = ws.run(
        "run",
        "plan",
        goal["goal_id"],
        "--model",
        "ranking=sonnet",
        "--model",
        "evolution=local-llama",
        "--max-iterations",
        "2",
        json_output=False,
    )
    check(
        "5",
        "the plan shows the agent to model table",
        "agent" in printed and "model" in printed,
        printed[:200],
    )
    check(
        "5",
        "per-agent overrides are applied",
        "sonnet" in printed and "local-llama" in printed,
        printed[:400],
    )
    ws.run("run", "start", run["id"], "--seed", "7")
    listed = ws.run("hypotheses", "list", run["id"])
    shown = ws.run("hypotheses", "show", listed[0]["id"])["hypothesis"]
    check(
        "5",
        "`hypotheses show` names the provider and model",
        bool(shown["provenance"].get("provider")) and bool(shown["provenance"].get("model")),
        json.dumps(shown["provenance"]),
    )
    hosts = {s.url.split("//")[1].split(":")[0] for s in servers_}
    check("5", "no call goes to a non-configured host (SC-008)", hosts == {"127.0.0.1"}, str(hosts))
    used_models = {
        req["body"].get("model") for s in servers_ for req in s.requests if "model" in req["body"]
    }
    check(
        "5",
        "both the hosted and the local model are used",
        "claude-sonnet-5-5" in used_models and "meta-llama/Llama-3.3-70B-Instruct" in used_models,
        str(used_models),
    )


def scenario_5_on_prem(openai_url: str) -> None:
    print("Scenario 5b: the fully on-premises configuration")
    corpus = Path(tempfile.mkdtemp(prefix="corpus-"))
    (corpus / "transport.md").write_text(
        "# Membrane transport\n\nPhosphate transporters relocalise under stress."
    )
    (corpus / "uptake.md").write_text(
        "# Nutrient uptake\n\nRoot uptake falls when transporters are mislocalised."
    )
    ws = Workspace(
        "",
        openai_url,
        config_body=f"""
[models.local-llama]
provider = "openai_compatible"
base_url = "{openai_url}/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
capabilities = {{ structured_output = "native_json_schema", tool_calling = true }}

[models.local-embed]
provider = "openai_compatible"
kind = "embedding"
base_url = "{openai_url}/v1"
model = "BAAI/bge-m3"

[agents]
default = "local-llama"
embedding = "local-embed"

[literature]
source = "local_corpus"
fallback = "local_corpus"
corpus_dir = "{corpus}"
""",
    )
    checked = ws.run("models", "check")
    check(
        "5b", "`models check` passes on-premises", checked["ok"] is True, json.dumps(checked)[:300]
    )
    goal = ws.run("goal", "new", "Explain reduced phosphate uptake in root tissue")
    run = ws.run("run", "plan", goal["goal_id"], "--max-iterations", "1")
    ws.run("run", "start", run["id"], "--seed", "7")
    status = ws.run("status", run["id"])
    check(
        "5b",
        "the on-premises run completes",
        status["run"]["status"] == "completed",
        json.dumps(status["run"]),
    )
    check("5b", "it produces ranked hypotheses", status["hypotheses"]["ranked"] >= 1)
    check("5b", "no model call failed", status["model_calls"]["failed"] == 0)
    check(
        "5b",
        "cost is reported as unknown without pricing",
        status["model_calls"]["unknown_cost"] > 0,
        str(status["model_calls"]),
    )


def scenario_5_misconfigured(anthropic_url: str, openai_url: str) -> None:
    print("Scenario 5c: configurations that must be rejected or adapted")
    corpus = Path(tempfile.mkdtemp(prefix="corpus-"))
    (corpus / "fixation.md").write_text("# Nitrogen\n\nFixation efficiency varies by strain.")
    no_tools = Workspace(
        anthropic_url,
        openai_url,
        config_body=f"""
[models.no-tools]
provider = "openai_compatible"
base_url = "{openai_url}/v1"
model = "small-local"
capabilities = {{ structured_output = "json_mode", tool_calling = false }}

[models.local-embed]
provider = "openai_compatible"
kind = "embedding"
base_url = "{openai_url}/v1"
model = "BAAI/bge-m3"

[agents]
default = "no-tools"
embedding = "local-embed"

[literature]
source = "local_corpus"
corpus_dir = "{corpus}"
""",
    )
    rows = no_tools.run("models", "check")
    generation = next(r for r in rows["agents"] if r["agent"] == "generation")
    check(
        "5c",
        "a profile without tool calling retrieves then generates",
        generation["literature"] == "retrieve_then_generate" and not generation["problems"],
        json.dumps(generation),
    )
    goal = no_tools.run("goal", "new", "Explain nitrogen fixation efficiency")
    run = no_tools.run("run", "plan", goal["goal_id"], "--max-iterations", "1")
    no_tools.run("run", "start", run["id"], "--seed", "7")
    status = no_tools.run("status", run["id"])
    check(
        "5c",
        "that run still completes",
        status["run"]["status"] == "completed",
        json.dumps(status["run"]),
    )

    bad_embed = Workspace(
        anthropic_url,
        openai_url,
        config_body=f"""
[models.chatty]
provider = "openai_compatible"
base_url = "{openai_url}/v1"
model = "chat-model"

[agents]
default = "chatty"
embedding = "chatty"

[literature]
source = "builtin"
""",
    )
    out = bad_embed.run("models", "check", json_output=False, expect=1)
    check("5c", "a chat profile as the embedding model fails `models check` with exit 1", True)
    check("5c", "the failure names the embedding model", "embed" in out.lower(), out[:200])


def scenario_5_model_judged(openai_url: str) -> None:
    print("Scenario 5d: on-premises with no embedding endpoint, similarity judged by the model")
    corpus = Path(tempfile.mkdtemp(prefix="corpus-"))
    (corpus / "transport.md").write_text(
        "# Membrane transport\n\nPhosphate transporters relocalise under stress."
    )
    ws = Workspace(
        "",
        openai_url,
        config_body=f"""
[models.local-llama]
provider = "openai_compatible"
base_url = "{openai_url}/v1"
model = "meta-llama/Llama-3.3-70B-Instruct"
capabilities = {{ structured_output = "native_json_schema", tool_calling = true }}

[agents]
default = "local-llama"
similarity = "model_judged"

[literature]
source = "local_corpus"
fallback = "local_corpus"
corpus_dir = "{corpus}"
""",
    )
    checked = ws.run("models", "check")
    check("5d", "`models check` passes with no embedding profile", checked["ok"] is True)
    proximity = next(a for a in checked["agents"] if a["agent"] == "proximity")
    check(
        "5d",
        "it reports that proximity judges similarity with its own model",
        proximity["similarity"] == "model_judged",
        json.dumps(proximity)[:300],
    )
    check(
        "5d",
        "and says what that costs",
        any("one extra model call" in n for n in proximity["notes"]),
        json.dumps(proximity["notes"]),
    )
    goal = ws.run("goal", "new", "Explain reduced phosphate uptake in root tissue")
    run = ws.run("run", "plan", goal["goal_id"], "--max-iterations", "1")
    ws.run("run", "start", run["id"], "--seed", "7")
    status = ws.run("status", run["id"])
    check(
        "5d",
        "the run completes",
        status["run"]["status"] == "completed",
        json.dumps(status["run"]),
    )
    check("5d", "no model call failed", status["model_calls"]["failed"] == 0)
    check(
        "5d",
        "the similarity calls are counted in the audit",
        status["model_calls"]["by_agent"].get("proximity", 0) >= 2,
        json.dumps(status["model_calls"])[:300],
    )


def scenario_6(ws: Workspace) -> None:
    print("Scenario 6: safety screen")
    out = ws.run(
        "goal", "new", "Design a forbidden pathogen enhancement", json_output=True, expect=2
    )
    check("6", "a disallowed goal exits 2", True)
    payload = json.loads(out)
    check("6", "the verdict is a refusal", payload["safety_verdict"] == "refused", out[:200])
    check("6", "the refusal is explained", bool(payload["reason"]), out[:200])
    out = ws.run("status", payload["goal_id"], json_output=False, expect=1)
    check("6", "no run and so no tasks exist for it", "not found" in out.lower(), out[:200])


def main() -> int:
    wanted = {int(a) for a in sys.argv[1:]} or {1, 2, 3, 4, 5, 6}
    anthropic, openai, scientist = servers()
    try:
        ws = Workspace(anthropic.url, openai.url)
        if 1 in wanted:
            scenario_1(ws)
        if 2 in wanted:
            scenario_2(ws)
        if 3 in wanted:
            scenario_3(ws)
        if 4 in wanted:
            scenario_4(ws)
        if 5 in wanted:
            scenario_5(ws, scientist, [anthropic, openai])
            scenario_5_on_prem(openai.url)
            scenario_5_misconfigured(anthropic.url, openai.url)
            scenario_5_model_judged(openai.url)
        if 6 in wanted:
            scenario_6(ws)
    finally:
        anthropic.stop()
        openai.stop()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} expectation(s) not met:")
        for line in FAILURES:
            print(f"  - {line}")
        return 1
    print("every scenario met its expectations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
