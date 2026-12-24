"""Keep the Status of this repository's issues on a GitHub Project (Projects v2) board current.

The project-status workflow (.github/workflows/project-status.yml) runs this script on issue and
pull request events. It reads the event payload, decides which issues move and to which status,
and updates the board through the GraphQL API. The board's columns are Specifying, Ready,
In progress, In review, Verification and Done; the script sets four of them:

    spec pull request opened, reopened, edited,      linked issues -> Specifying
      marked ready or converted to a draft
    other pull request opened, reopened or           linked issues -> In progress
      converted to a draft, as a draft
    other pull request opened, reopened or marked    linked issues -> In review
      ready for review
    other pull request merged                        issues it closes -> Verification;
                                                     issues it is only part of -> In progress
    issue assigned                                   that issue -> In progress, only from
                                                     no status or Ready

Ready (the spec is accepted and implementation can start) and Done (the issue is accepted) stay
manual. An issue that is Done is never moved, and a pull request closed without merging, a
merged spec pull request and a closed issue change nothing.

A spec pull request changes only files under specs/. A pull request links an issue in its
description, with a closing keyword ("Closes #44", "Fixes #44", "Resolves #44", ...) or a
reference keyword ("Part of #44", "Refs #44", "Related to #44", "See also #44"). A bare "#44"
does not link. An edit to an open pull request's description moves only the issues it newly
links. An issue that is not on the board is added first. Status names are matched ignoring
case and any emoji in front of them.

Configuration comes from the environment; see docs/development.md, "Project board status":

    PROJECT_TOKEN                 token with access to the project (required; the run is
                                  skipped with a warning when it is empty)
    PROJECT_NUMBER                the project's number, from its URL (required)
    PROJECT_OWNER                 user or organization that owns the project
                                  (default: the repository owner)
    PROJECT_STATUS_FIELD          single-select field name (default "Status")
    PROJECT_STATUS_SPECIFYING     option names, defaulting to "Specifying", "Ready",
    PROJECT_STATUS_READY          "In progress", "In review", "Verification" and "Done"
    PROJECT_STATUS_IN_PROGRESS
    PROJECT_STATUS_IN_REVIEW
    PROJECT_STATUS_VERIFICATION
    PROJECT_STATUS_DONE

Standard library only, so it runs on the runner's own Python.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

SPECIFYING, READY, IN_PROGRESS = "specifying", "ready", "in_progress"
IN_REVIEW, VERIFICATION, DONE = "in_review", "verification", "done"
STATUSES = (SPECIFYING, READY, IN_PROGRESS, IN_REVIEW, VERIFICATION, DONE)
SET_BY_WORKFLOW = (SPECIFYING, IN_PROGRESS, IN_REVIEW, VERIFICATION)

GRAPHQL_URL = "https://api.github.com/graphql"
SPEC_DIR = "specs/"

_CLOSING = r"close[sd]?|fix(?:e[sd])?|resolve[sd]?"
_MENTION = r"part\s+of|refs?|references|relate[sd]\s+to|see\s+also"
_REFERENCE = re.compile(
    rf"\b(?:(?P<closing>{_CLOSING})|(?P<mention>{_MENTION}))(?::\s*|\s+)"
    r"(?:(?P<repo>[\w.-]+/[\w.-]+)#|https://github\.com/(?P<url_repo>[\w.-]+/[\w.-]+)/issues/"
    r"|(?<![\w/])#)(?P<number>\d+)\b",
    re.IGNORECASE,
)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_LEADING_DECORATION = re.compile(r"^(?::[\w+-]+:|[^\w])+")


class ConfigError(Exception):
    """The workflow's configuration does not match the project."""


class ApiError(Exception):
    """The GitHub API returned an error, or could not be reached."""


class TransportError(ApiError):
    """The GraphQL API could not be reached, refused the request, or sent no JSON."""


class MovesFailed(ApiError):
    """Some moves failed; the others were applied. `log` covers all of them."""

    def __init__(self, log: list[str], failed: list[int]) -> None:
        super().__init__(f"{len(failed)} of the issues were not updated")
        self.log = log
        self.failed = failed


def normalize(name: str) -> str:
    """A status name without leading emoji or :shortcodes:, case and spacing folded."""
    return " ".join(_LEADING_DECORATION.sub("", name).split()).casefold()


@dataclass(frozen=True)
class StatusNames:
    specifying: str = "Specifying"
    ready: str = "Ready"
    in_progress: str = "In progress"
    in_review: str = "In review"
    verification: str = "Verification"
    done: str = "Done"

    def name(self, status: str) -> str:
        value: str = getattr(self, status)
        return value

    def status_of(self, name: str | None) -> str | None:
        if name is None:
            return None
        for status in STATUSES:
            if normalize(name) == normalize(self.name(status)):
                return status
        return None


@dataclass(frozen=True)
class Config:
    owner: str
    number: int
    field: str
    names: StatusNames


@dataclass(frozen=True)
class Move:
    issue: int
    status: str
    start_only: bool = False  # move only from no status, an unknown status, or Ready


class Api(Protocol):
    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]: ...


# --- Deciding what moves ------------------------------------------------------------------------


def referenced_issues(body: str | None, repo: str) -> tuple[set[int], set[int]]:
    """Issues of `repo` that a pull request description closes, and those it only references."""
    closing: set[int] = set()
    mentioned: set[int] = set()
    for match in _REFERENCE.finditer(_HTML_COMMENT.sub("", body or "")):
        target = match["repo"] or match["url_repo"]
        if target is not None and target.lower() != repo.lower():
            continue
        (closing if match["closing"] else mentioned).add(int(match["number"]))
    return closing, mentioned - closing


def is_spec_change(paths: Iterable[str]) -> bool:
    """Whether a pull request that changes `paths` is a spec pull request."""
    paths = list(paths)
    return bool(paths) and all(path.startswith(SPEC_DIR) for path in paths)


_PR_ACTIONS = ("opened", "reopened", "ready_for_review", "converted_to_draft", "edited")


def plan_moves(
    event: str, payload: Mapping[str, Any], repo: str, spec_only: Callable[[int], bool]
) -> list[Move]:
    """The moves that one workflow event asks for.

    `spec_only(number)` says whether pull request `number` is a spec pull request; it is called
    only for a pull request that links at least one issue.
    """
    action = payload.get("action")
    if event in ("pull_request", "pull_request_target"):
        pr = payload.get("pull_request") or {}
        closing, mentioned = referenced_issues(pr.get("body"), repo)
        linked = sorted(closing | mentioned)
        if not linked:
            return []
        if action == "closed":
            if not pr.get("merged") or spec_only(pr["number"]):
                return []
            return [Move(n, VERIFICATION) for n in sorted(closing)] + [
                Move(n, IN_PROGRESS) for n in sorted(mentioned)
            ]
        if action not in _PR_ACTIONS:
            return []
        if action == "edited":
            # Only issues the edit newly links move, so rewording the description, or changing
            # "Closes" to "Part of", does not undo a manual move or a status set since.
            changes = payload.get("changes") or {}
            if "body" not in changes or pr.get("state") == "closed":
                return []
            before = referenced_issues(changes["body"].get("from"), repo)
            linked = [n for n in linked if n not in before[0] | before[1]]
            if not linked:
                return []
        if spec_only(pr["number"]):
            status = SPECIFYING
        else:
            status = IN_PROGRESS if pr.get("draft") else IN_REVIEW
        return [Move(n, status) for n in linked]
    if event == "issues":
        issue = payload.get("issue") or {}
        if "pull_request" in issue or "number" not in issue:
            return []
        if action == "assigned" and issue.get("state") == "open":
            return [Move(issue["number"], IN_PROGRESS, start_only=True)]
    return []


def should_move(current: str | None, target: str, start_only: bool, names: StatusNames) -> bool:
    """Whether an item whose status is named `current` moves to `target`."""
    status = names.status_of(current)
    if status in (target, DONE):
        return False
    if start_only:
        return status in (None, READY)
    return True


# --- Updating the board -------------------------------------------------------------------------

_PROJECT_QUERY = """
query($owner: String!, $number: Int!, $field: String!) {
  %s(login: $owner) {
    projectV2(number: $number) {
      id
      field(name: $field) {
        ... on ProjectV2SingleSelectField { id options { id name } }
      }
    }
  }
}
"""

_ISSUE_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $field: String!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      id
      projectItems(first: 100, includeArchived: true) {
        nodes {
          id
          project { id }
          fieldValueByName(name: $field) {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
        }
      }
    }
  }
}
"""

_ADD_ITEM = """
mutation($project: ID!, $contentId: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $contentId}) { item { id } }
}
"""

_SET_STATUS = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}
"""


@dataclass(frozen=True)
class _Board:
    project: str
    field: str
    options: dict[str, str]  # status -> option id, for the statuses the workflow sets


def _find_board(api: Api, config: Config) -> _Board:
    variables = {"owner": config.owner, "number": config.number, "field": config.field}
    project = None
    for kind in ("user", "organization"):
        try:
            owner = api(_PROJECT_QUERY % kind, variables).get(kind)
        except TransportError:
            raise
        except ApiError:  # the login is the other kind of account
            continue
        if owner and owner.get("projectV2"):
            project = owner["projectV2"]
            break
    if project is None:
        raise ConfigError(
            f"project {config.number} of {config.owner} not found, or the token cannot read it"
        )
    field = project.get("field") or {}
    if "options" not in field:
        raise ConfigError(f"the project has no single-select field named {config.field!r}")
    names = [o["name"] for o in field["options"]]
    options: dict[str, str] = {}
    for status in SET_BY_WORKFLOW:
        wanted = config.names.name(status)
        option = next(
            (o for o in field["options"] if normalize(o["name"]) == normalize(wanted)), None
        )
        if option is None:
            raise ConfigError(
                f"the {config.field} field has no option {wanted!r}; "
                f"its options are {', '.join(names)}"
            )
        options[status] = option["id"]
    return _Board(project["id"], field["id"], options)


def apply_moves(api: Api, config: Config, repo: str, moves: Iterable[Move]) -> list[str]:
    """Apply `moves` to the board, returning one log line per change or decision."""
    moves = list(moves)
    if not moves:
        return []
    board = _find_board(api, config)
    owner, name = repo.split("/", 1)
    log: list[str] = []
    failed: list[int] = []
    for move in moves:
        try:
            log.extend(_apply_move(api, config, board, owner, name, move))
        except ApiError as error:
            log.append(f"#{move.issue}: not updated: {error}")
            failed.append(move.issue)
    if failed:
        raise MovesFailed(log, failed)
    return log


def _apply_move(
    api: Api, config: Config, board: _Board, owner: str, name: str, move: Move
) -> list[str]:
    log: list[str] = []
    variables = {"owner": owner, "name": name, "number": move.issue, "field": config.field}
    issue = api(_ISSUE_QUERY, variables)["repository"]["issue"]
    if issue is None:
        log.append(f"#{move.issue}: not an issue in this repository, skipped")
        return log
    item = next(
        (n for n in issue["projectItems"]["nodes"] if n["project"]["id"] == board.project),
        None,
    )
    if item is None:
        added = api(_ADD_ITEM, {"project": board.project, "contentId": issue["id"]})
        item = {"id": added["addProjectV2ItemById"]["item"]["id"], "fieldValueByName": None}
        log.append(f"#{move.issue}: added to the board")
    current = (item.get("fieldValueByName") or {}).get("name")
    target = config.names.name(move.status)
    if not should_move(current, move.status, move.start_only, config.names):
        log.append(f"#{move.issue}: stays {current or '(no status)'}")
        return log
    api(
        _SET_STATUS,
        {
            "project": board.project,
            "item": item["id"],
            "field": board.field,
            "option": board.options[move.status],
        },
    )
    log.append(f"#{move.issue}: {current or '(no status)'} -> {target}")
    return log


_PR_FILES_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      files(first: 100) { pageInfo { hasNextPage } nodes { path } }
    }
  }
}
"""


def pull_request_is_spec(api: Api, repo: str, number: int) -> bool:
    """Whether pull request `number` changes only files under specs/."""
    owner, name = repo.split("/", 1)
    data = api(_PR_FILES_QUERY, {"owner": owner, "name": name, "number": number})
    files = data["repository"]["pullRequest"]["files"]
    if files["pageInfo"]["hasNextPage"]:
        return False  # over 100 files: not a spec-only change
    return is_spec_change(node["path"] for node in files["nodes"])


class GraphQL:
    """A minimal GitHub GraphQL client."""

    def __init__(
        self, token: str, transport: Callable[[urllib.request.Request], bytes] | None = None
    ) -> None:
        self._token = token
        self._transport = transport or _send

    def __call__(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            GRAPHQL_URL,
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
                "User-Agent": "co-scientist-project-status",
            },
            method="POST",
        )
        try:
            raw = self._transport(request)
        except urllib.error.HTTPError as error:  # before URLError, its base class
            raise TransportError(
                f"HTTP {error.code} {error.reason} from the GraphQL API"
            ) from error
        except (urllib.error.URLError, OSError) as error:
            raise TransportError(f"GraphQL API not reachable: {error}") from error
        try:
            reply = json.loads(raw)
        except ValueError as error:
            raise TransportError("the GraphQL API's reply is not JSON") from error
        if reply.get("errors"):
            raise ApiError("; ".join(e.get("message", str(e)) for e in reply["errors"]))
        data: dict[str, Any] = reply.get("data") or {}
        return data


def _send(request: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(request, timeout=30) as response:  # fixed https URL
        body: bytes = response.read()
        return body


# --- Command line -------------------------------------------------------------------------------


def config_from_env(env: Mapping[str, str], repo: str) -> Config:
    raw = env.get("PROJECT_NUMBER", "").strip()
    if not raw.isdigit() or int(raw) < 1:
        raise ConfigError(
            f"PROJECT_NUMBER must be the project's number (the N in .../projects/N); got {raw!r}"
        )

    def value(key: str, default: str) -> str:
        return env.get(key, "").strip() or default

    return Config(
        owner=value("PROJECT_OWNER", repo.split("/", 1)[0]),
        number=int(raw),
        field=value("PROJECT_STATUS_FIELD", "Status"),
        names=StatusNames(
            **{
                status: value(f"PROJECT_STATUS_{status.upper()}", StatusNames().name(status))
                for status in STATUSES
            }
        ),
    )


def main(env: Mapping[str, str] | None = None, api_factory: Callable[[str], Api] = GraphQL) -> int:
    env = os.environ if env is None else env
    repo = env["GITHUB_REPOSITORY"]
    payload = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    event = env["GITHUB_EVENT_NAME"]
    token = env.get("PROJECT_TOKEN", "")
    if not token:
        if plan_moves(event, payload, repo, spec_only=lambda number: False):
            print(
                "::warning::PROJECT_TOKEN is not set, so the project board was not updated. "
                "See docs/development.md, 'Project board status'."
            )
        else:
            print("Nothing to update for this event.")
        return 0
    api = api_factory(token)
    try:
        moves = plan_moves(
            event, payload, repo, spec_only=lambda number: pull_request_is_spec(api, repo, number)
        )
        if not moves:
            print("Nothing to update for this event.")
            return 0
        config = config_from_env(env, repo)
        log = apply_moves(api, config, repo, moves)
    except MovesFailed as failure:
        print("\n".join(failure.log))
        for line in failure.log:
            issue, marker, reason = line.partition(": not updated: ")
            if marker:
                print(f"::error::Project board not updated for {issue}: {reason}")
        return 1
    except (ConfigError, ApiError) as error:
        print(f"::error::Project board not updated: {error}")
        return 1
    print("\n".join(log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
