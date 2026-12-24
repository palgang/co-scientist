"""scripts/project_status.py: which issues a GitHub event moves, and how the board is updated."""

from __future__ import annotations

import importlib.util
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
REPO = "palgang/co-scientist"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "project_status", ROOT / "scripts/project_status.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ps = _load()


# --- Issue references in a pull request body -------------------------------------------------


def test_closing_keywords_and_mentions_are_told_apart() -> None:
    body = (
        "Closes #44, fixes #45 and Resolved #46.\n"
        "Part of #47. Refs #48. See also palgang/co-scientist#49.\n"
    )
    closing, mentioned = ps.referenced_issues(body, REPO)
    assert closing == {44, 45, 46}
    assert mentioned == {47, 48, 49}


def test_closing_reference_wins_over_a_mention_of_the_same_issue() -> None:
    closing, mentioned = ps.referenced_issues("Part of #7\n\nCloses #7", REPO)
    assert closing == {7}
    assert mentioned == set()


def test_full_issue_urls_and_colon_form_are_recognised() -> None:
    body = (
        "Fixes: https://github.com/palgang/co-scientist/issues/12\nCloses palgang/co-scientist#13"
    )
    closing, _ = ps.referenced_issues(body, REPO)
    assert closing == {12, 13}


def test_other_repositories_and_non_references_are_ignored() -> None:
    body = (
        "Closes other/repo#5. Fixes https://github.com/other/repo/issues/6.\n"
        "Colour #fff, step#3, issue 4, `Closes #9` in prose is still a reference.\n"
        "<!-- Closes #10 -->"
    )
    closing, mentioned = ps.referenced_issues(body, REPO)
    assert closing == {9}
    assert mentioned == set()


def test_empty_body_has_no_references() -> None:
    assert ps.referenced_issues(None, REPO) == (set(), set())


# --- What each event asks for ------------------------------------------------------------------


def _pr(*, draft: bool = False, merged: bool = False, body: str = "Closes #44\nPart of #50") -> Any:
    return {
        "pull_request": {"number": 7, "draft": draft, "merged": merged, "body": body},
        "changes": {"body": {"from": ""}},  # only read for "edited"
    }


def _plan(
    event: str, action: str, payload: dict[str, Any], *, spec: bool = False
) -> dict[int, tuple[str, bool]]:
    asked: list[int] = []

    def spec_only(number: int) -> bool:
        asked.append(number)
        return spec

    payload = {"action": action, **payload}
    moves = ps.plan_moves(event, payload, REPO, spec_only)
    assert set(asked) <= {7}
    return {m.issue: (m.status, m.start_only) for m in moves}


@pytest.mark.parametrize("action", ["opened", "reopened", "converted_to_draft", "edited"])
def test_draft_pull_request_moves_its_issues_to_in_progress(action: str) -> None:
    assert _plan("pull_request_target", action, _pr(draft=True)) == {
        44: (ps.IN_PROGRESS, False),
        50: (ps.IN_PROGRESS, False),
    }


@pytest.mark.parametrize("action", ["opened", "reopened", "ready_for_review", "edited"])
def test_ready_pull_request_moves_its_issues_to_in_review(action: str) -> None:
    assert _plan("pull_request_target", action, _pr()) == {
        44: (ps.IN_REVIEW, False),
        50: (ps.IN_REVIEW, False),
    }


@pytest.mark.parametrize("draft", [True, False])
@pytest.mark.parametrize("action", ["opened", "ready_for_review", "converted_to_draft", "edited"])
def test_spec_pull_request_moves_its_issues_to_specifying(action: str, draft: bool) -> None:
    assert _plan("pull_request_target", action, _pr(draft=draft), spec=True) == {
        44: (ps.SPECIFYING, False),
        50: (ps.SPECIFYING, False),
    }


def test_merged_pull_request_sends_closed_issues_to_verification() -> None:
    assert _plan("pull_request_target", "closed", _pr(merged=True)) == {
        44: (ps.VERIFICATION, False),
        50: (ps.IN_PROGRESS, False),
    }


def test_merged_spec_pull_request_leaves_ready_to_the_person() -> None:
    assert _plan("pull_request_target", "closed", _pr(merged=True), spec=True) == {}


def test_pull_request_closed_without_merge_changes_nothing() -> None:
    assert _plan("pull_request_target", "closed", _pr()) == {}


def test_pull_request_without_linked_issues_is_not_inspected() -> None:
    def spec_only(number: int) -> bool:
        raise AssertionError("no API call is needed")

    payload = {"action": "opened", **_pr(body="Fixes a typo in #general")}
    assert ps.plan_moves("pull_request_target", payload, REPO, spec_only) == []


@pytest.mark.parametrize("action", ["synchronize", "labeled", "assigned"])
def test_other_pull_request_actions_change_nothing(action: str) -> None:
    assert _plan("pull_request_target", action, _pr()) == {}


def test_edit_that_does_not_touch_the_body_changes_nothing() -> None:
    payload = {**_pr(), "changes": {"title": {"from": "old"}}}
    assert _plan("pull_request_target", "edited", payload) == {}


def test_edit_of_a_closed_pull_request_changes_nothing() -> None:
    payload = _pr()
    payload["pull_request"]["state"] = "closed"
    assert _plan("pull_request_target", "edited", payload) == {}


def test_closing_an_issue_changes_nothing() -> None:
    payload = {"issue": {"number": 44, "state": "closed", "state_reason": "completed"}}
    assert _plan("issues", "closed", payload) == {}


def test_assigning_an_issue_starts_it() -> None:
    payload = {"issue": {"number": 44, "state": "open"}}
    assert _plan("issues", "assigned", payload) == {44: (ps.IN_PROGRESS, True)}


def test_assigning_a_closed_issue_changes_nothing() -> None:
    assert _plan("issues", "assigned", {"issue": {"number": 44, "state": "closed"}}) == {}


def test_pull_request_events_on_the_issues_trigger_are_ignored() -> None:
    payload = {"issue": {"number": 44, "state": "open", "pull_request": {}}}
    assert _plan("issues", "assigned", payload) == {}


def test_unknown_event_changes_nothing() -> None:
    assert _plan("push", "", {}) == {}


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["specs/006-x/spec.md", "specs/006-x/plan.md"], True),
        (["specs/006-x/tasks.md", "src/co_scientist/cli.py"], False),
        (["docs/specs/notes.md"], False),
        ([], False),
    ],
)
def test_spec_pull_requests_change_only_specs(paths: list[str], expected: bool) -> None:
    assert ps.is_spec_change(paths) is expected


# --- Whether a move is applied -----------------------------------------------------------------

NAMES = ps.StatusNames()


@pytest.mark.parametrize(
    ("current", "target", "start_only", "expected"),
    [
        (None, ps.IN_PROGRESS, False, True),
        ("Specifying", ps.IN_REVIEW, False, True),
        ("In review", ps.IN_PROGRESS, False, True),  # PR converted back to draft
        ("In progress", ps.SPECIFYING, False, True),  # spec amended mid-implementation
        ("Verification", ps.IN_PROGRESS, False, True),  # follow-up PR on the same issue
        ("In review", ps.IN_REVIEW, False, False),  # already there
        ("Done", ps.IN_PROGRESS, False, False),  # an accepted issue is never moved
        ("Done", ps.VERIFICATION, False, False),
        ("🚧 in Progress", ps.IN_PROGRESS, False, False),  # emoji and case are ignored
        (None, ps.IN_PROGRESS, True, True),
        ("Ready", ps.IN_PROGRESS, True, True),
        ("Backlog", ps.IN_PROGRESS, True, True),  # a column the workflow does not know
        ("Specifying", ps.IN_PROGRESS, True, False),  # assignment while specifying
        ("In review", ps.IN_PROGRESS, True, False),  # assignment never moves work back
        ("Verification", ps.IN_PROGRESS, True, False),
        ("Done", ps.IN_PROGRESS, True, False),
    ],
)
def test_should_move(current: str | None, target: str, start_only: bool, expected: bool) -> None:
    assert ps.should_move(current, target, start_only, NAMES) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("In progress", "in progress"),
        ("🚧 In progress", "in progress"),
        (":construction: In  Progress", "in progress"),
        ("✅ Done", "done"),
    ],
)
def test_normalize(name: str, expected: str) -> None:
    assert ps.normalize(name) == expected


# --- Board updates through the GraphQL API ------------------------------------------------------


class FakeApi:
    """Answers the script's GraphQL queries from an in-memory board and records mutations."""

    def __init__(
        self,
        *,
        items: dict[int, str | None],
        owner_type: str = "user",
        pr_files: tuple[str, ...] = ("src/co_scientist/cli.py",),
    ) -> None:
        self.items = dict(items)  # issue number -> status name, for issues on the board
        self.owner_type = owner_type
        self.pr_files = pr_files
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((query, variables))
        if "projectV2(number:" in query:
            kind = "user" if "user(login:" in query else "organization"
            if kind != self.owner_type:
                return {kind: None}
            return {
                kind: {
                    "projectV2": {
                        "id": "P1",
                        "field": {
                            "id": "F1",
                            "options": [
                                {"id": "o-spec", "name": "Specifying"},
                                {"id": "o-ready", "name": "Ready"},
                                {"id": "o-prog", "name": "🚧 In progress"},
                                {"id": "o-rev", "name": "🔍 In review"},
                                {"id": "o-ver", "name": "🧪 Verification"},
                                {"id": "o-done", "name": "✅ Done"},
                            ],
                        },
                    }
                }
            }
        if "pullRequest(number:" in query:
            nodes = [{"path": p} for p in self.pr_files]
            files = {"pageInfo": {"hasNextPage": False}, "nodes": nodes}
            return {"repository": {"pullRequest": {"files": files}}}
        if "projectItems" in query:
            number = variables["number"]
            nodes = []
            if number in self.items:
                status = self.items[number]
                nodes = [
                    {"id": "I-other", "project": {"id": "P-other"}, "fieldValueByName": None},
                    {
                        "id": f"I{number}",
                        "project": {"id": "P1"},
                        "fieldValueByName": None if status is None else {"name": status},
                    },
                ]
            if number >= 900:  # a pull request, or no such issue
                return {"repository": {"issue": None}}
            issue = {"id": f"N{number}", "projectItems": {"nodes": nodes}}
            return {"repository": {"issue": issue}}
        if "addProjectV2ItemById" in query:
            number = int(variables["contentId"][1:])
            self.items[number] = None
            return {"addProjectV2ItemById": {"item": {"id": f"I{number}"}}}
        if "updateProjectV2ItemFieldValue" in query:
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": variables["item"]}}}
        raise AssertionError(f"unexpected query: {query}")

    def mutations(self) -> list[tuple[str, dict[str, Any]]]:
        return [
            ("add" if "addProjectV2ItemById" in q else "set", v)
            for q, v in self.calls
            if "mutation" in q
        ]


def _config(**overrides: Any) -> Any:
    values = {"owner": "palgang", "number": 3, "field": "Status", "names": NAMES} | overrides
    return ps.Config(**values)


def test_board_moves_an_existing_item() -> None:
    api = FakeApi(items={44: "Ready"})
    log = ps.apply_moves(api, _config(), REPO, [ps.Move(44, ps.IN_REVIEW)])
    assert api.mutations() == [
        ("set", {"project": "P1", "item": "I44", "field": "F1", "option": "o-rev"})
    ]
    assert log == ["#44: Ready -> In review"]


def test_board_adds_a_missing_issue_before_moving_it() -> None:
    api = FakeApi(items={})
    log = ps.apply_moves(api, _config(), REPO, [ps.Move(45, ps.SPECIFYING)])
    assert api.mutations() == [
        ("add", {"project": "P1", "contentId": "N45"}),
        ("set", {"project": "P1", "item": "I45", "field": "F1", "option": "o-spec"}),
    ]
    assert log == ["#45: added to the board", "#45: (no status) -> Specifying"]


def test_board_leaves_an_item_that_should_not_move() -> None:
    api = FakeApi(items={44: "✅ Done"})
    log = ps.apply_moves(api, _config(), REPO, [ps.Move(44, ps.IN_PROGRESS)])
    assert api.mutations() == []
    assert log == ["#44: stays ✅ Done"]


def test_board_skips_a_number_that_is_not_an_issue() -> None:
    api = FakeApi(items={})
    log = ps.apply_moves(api, _config(), REPO, [ps.Move(901, ps.VERIFICATION)])
    assert api.mutations() == []
    assert log == ["#901: not an issue in this repository, skipped"]


def test_board_owned_by_an_organization_is_found() -> None:
    api = FakeApi(items={44: None}, owner_type="organization")
    ps.apply_moves(api, _config(), REPO, [ps.Move(44, ps.VERIFICATION)])
    assert api.mutations()[-1][1]["option"] == "o-ver"


def test_missing_status_option_is_a_configuration_error() -> None:
    api = FakeApi(items={44: None})
    names = ps.StatusNames(in_progress="Doing")
    with pytest.raises(ps.ConfigError, match="'Doing'.*Specifying, Ready, 🚧 In progress"):
        ps.apply_moves(api, _config(names=names), REPO, [ps.Move(44, ps.IN_PROGRESS)])


def test_missing_project_is_a_configuration_error() -> None:
    api = FakeApi(items={}, owner_type="nobody")
    with pytest.raises(ps.ConfigError, match="project 3 of palgang"):
        ps.apply_moves(api, _config(), REPO, [ps.Move(44, ps.IN_REVIEW)])


def test_no_moves_makes_no_calls() -> None:
    api = FakeApi(items={})
    assert ps.apply_moves(api, _config(), REPO, []) == []
    assert api.calls == []


@pytest.mark.parametrize(
    ("files", "more", "expected"),
    [(("specs/006-x/spec.md",), False, True), (("specs/006-x/spec.md",), True, False)],
)
def test_pull_request_is_spec(files: tuple[str, ...], more: bool, expected: bool) -> None:
    def api(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        assert variables == {"owner": "palgang", "name": "co-scientist", "number": 7}
        nodes = [{"path": p} for p in files]
        pr = {"files": {"pageInfo": {"hasNextPage": more}, "nodes": nodes}}
        return {"repository": {"pullRequest": pr}}

    assert ps.pull_request_is_spec(api, REPO, 7) is expected


# --- Configuration and the command line ---------------------------------------------------------


def test_config_defaults_owner_to_the_repository_owner() -> None:
    config = ps.config_from_env({"PROJECT_NUMBER": "3"}, REPO)
    assert config == _config()


def test_config_reads_overrides() -> None:
    env = {
        "PROJECT_OWNER": "someone",
        "PROJECT_NUMBER": " 7 ",
        "PROJECT_STATUS_FIELD": "Stage",
        "PROJECT_STATUS_SPECIFYING": "Spec",
        "PROJECT_STATUS_READY": "Todo",
        "PROJECT_STATUS_IN_PROGRESS": "Doing",
        "PROJECT_STATUS_IN_REVIEW": "Review",
        "PROJECT_STATUS_VERIFICATION": "QA",
        "PROJECT_STATUS_DONE": "Shipped",
    }
    config = ps.config_from_env(env, REPO)
    assert config == ps.Config(
        owner="someone",
        number=7,
        field="Stage",
        names=ps.StatusNames("Spec", "Todo", "Doing", "Review", "QA", "Shipped"),
    )


@pytest.mark.parametrize("value", ["", "abc", "0"])
def test_config_rejects_a_bad_project_number(value: str) -> None:
    with pytest.raises(ps.ConfigError, match="PROJECT_NUMBER"):
        ps.config_from_env({"PROJECT_NUMBER": value}, REPO)


def _env(tmp_path: Path, event: str, payload: dict[str, Any], **extra: str) -> dict[str, str]:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return {
        "GITHUB_EVENT_NAME": event,
        "GITHUB_EVENT_PATH": str(path),
        "GITHUB_REPOSITORY": REPO,
        **extra,
    }


_MERGED = {"action": "closed", **_pr(merged=True, body="Closes #44")}


def test_main_without_a_token_warns_when_the_board_would_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path, "pull_request_target", _MERGED, PROJECT_NUMBER="3")
    assert ps.main(env, api_factory=lambda token: FakeApi(items={})) == 0
    assert "::warning::PROJECT_TOKEN" in capsys.readouterr().out


def test_main_without_a_token_is_quiet_when_nothing_would_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path, "issues", {"action": "closed", "issue": {"number": 44}})
    assert ps.main(env, api_factory=lambda token: FakeApi(items={})) == 0
    assert "::warning::" not in capsys.readouterr().out


def test_main_applies_the_event(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    api = FakeApi(items={44: "🔍 In review"})
    env = _env(tmp_path, "pull_request_target", _MERGED, PROJECT_TOKEN="t", PROJECT_NUMBER="3")
    tokens: list[str] = []

    def factory(token: str) -> FakeApi:
        tokens.append(token)
        return api

    assert ps.main(env, api_factory=factory) == 0
    assert tokens == ["t"]
    assert "#44: 🔍 In review -> Verification" in capsys.readouterr().out


def test_main_with_nothing_to_do_needs_no_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path, "issues", {"action": "closed", "issue": {"number": 44}}, PROJECT_TOKEN="t")
    api = FakeApi(items={})
    assert ps.main(env, api_factory=lambda token: api) == 0
    assert api.calls == []
    assert "Nothing to update" in capsys.readouterr().out


def test_main_reports_a_configuration_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path, "pull_request_target", _MERGED, PROJECT_TOKEN="t")
    assert ps.main(env, api_factory=lambda token: FakeApi(items={})) == 1
    assert "::error::Project board not updated: PROJECT_NUMBER" in capsys.readouterr().out


def test_graphql_errors_are_raised() -> None:
    def transport(request: Any) -> bytes:
        return json.dumps({"errors": [{"message": "Resource not accessible"}]}).encode()

    api = ps.GraphQL("t", transport=transport)
    with pytest.raises(ps.ApiError, match="Resource not accessible"):
        api("query { viewer { login } }", {})


def test_graphql_sends_the_token_and_returns_data() -> None:
    seen: list[Any] = []

    def transport(request: Any) -> bytes:
        seen.append(request)
        return json.dumps({"data": {"viewer": {"login": "x"}}}).encode()

    api = ps.GraphQL("secret-token", transport=transport)
    assert api("query { viewer { login } }", {"a": 1}) == {"viewer": {"login": "x"}}
    request = seen[0]
    assert request.full_url == "https://api.github.com/graphql"
    assert request.get_header("Authorization") == "Bearer secret-token"
    assert json.loads(request.data) == {
        "query": "query { viewer { login } }",
        "variables": {"a": 1},
    }


# --- Review follow-ups: transport failures, partial failures, description edits ---------------


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (
            urllib.error.HTTPError(ps.GRAPHQL_URL, 401, "Unauthorized", Message(), None),
            "HTTP 401",
        ),
        (urllib.error.URLError("timed out"), "timed out"),
        (TimeoutError("read timed out"), "read timed out"),
    ],
)
def test_transport_failures_become_api_errors(error: Exception, message: str) -> None:
    def transport(request: Any) -> bytes:
        raise error

    with pytest.raises(ps.ApiError, match=message):
        ps.GraphQL("t", transport=transport)("query { viewer { login } }", {})


def test_a_reply_that_is_not_json_is_an_api_error() -> None:
    api = ps.GraphQL("t", transport=lambda request: b"<html>bad gateway</html>")
    with pytest.raises(ps.ApiError, match="not JSON"):
        api("query { viewer { login } }", {})


def test_a_failed_move_does_not_stop_the_others_or_lose_their_log() -> None:
    board = FakeApi(items={44: None, 45: None})

    def api(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if "projectItems" in query and variables["number"] == 44:
            raise ps.ApiError("Something went wrong")
        return board(query, variables)

    moves = [ps.Move(44, ps.IN_REVIEW), ps.Move(45, ps.IN_REVIEW)]
    with pytest.raises(ps.MovesFailed) as failure:
        ps.apply_moves(api, _config(), REPO, moves)
    assert failure.value.log == [
        "#44: not updated: Something went wrong",
        "#45: (no status) -> In review",
    ]
    assert failure.value.failed == [44]


def test_main_prints_the_log_of_a_partial_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    board = FakeApi(items={44: None, 50: None})

    def api(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if "projectItems" in query and variables["number"] == 44:
            raise ps.ApiError("Something went wrong")
        return board(query, variables)

    payload = {"action": "closed", **_pr(merged=True)}
    env = _env(tmp_path, "pull_request_target", payload, PROJECT_TOKEN="t", PROJECT_NUMBER="3")
    assert ps.main(env, api_factory=lambda token: api) == 1
    out = capsys.readouterr().out
    assert "#50: (no status) -> In progress" in out
    assert "::error::Project board not updated for #44" in out


def _edit(old_body: str | None, new_body: str, *, draft: bool = False) -> dict[str, Any]:
    payload = _pr(draft=draft, body=new_body)
    payload["changes"] = {"body": {"from": old_body}}
    return payload


def test_edit_moves_only_newly_linked_issues() -> None:
    payload = _edit("Closes #44", "Closes #44\nPart of #50")
    assert _plan("pull_request_target", "edited", payload) == {50: (ps.IN_REVIEW, False)}


def test_edit_that_only_rewords_a_link_moves_nothing() -> None:
    payload = _edit("Closes #44", "Part of #44")
    assert _plan("pull_request_target", "edited", payload) == {}


def test_edit_from_an_empty_description_moves_every_linked_issue() -> None:
    payload = _edit(None, "Closes #44", draft=True)
    assert _plan("pull_request_target", "edited", payload) == {44: (ps.IN_PROGRESS, False)}


def test_a_rejected_token_is_reported_as_such_when_finding_the_board() -> None:
    def api(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        raise ps.TransportError("HTTP 401 Unauthorized from the GraphQL API")

    with pytest.raises(ps.TransportError, match="HTTP 401"):
        ps.apply_moves(api, _config(), REPO, [ps.Move(44, ps.IN_REVIEW)])
