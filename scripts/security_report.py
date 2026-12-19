"""Classify the output of the security tools and write a GitHub Actions job summary.

The security workflow (.github/workflows/security.yml) runs each tool, keeps its exit code, and
passes both to this script. The script decides which of four results the run had, writes a
Markdown summary, and exits with a matching code:

    clean         no findings                                         exit 0
    review        potential findings that are already reviewed and    exit 0
                  recorded (Ruff baseline), or changes that a person
                  should look at (Gitleaks ignore/config files)
    findings      confirmed findings, or new potential findings       exit 1
    tool-failure  the tool did not run to completion, or its output   exit 2
                  cannot be trusted (missing, unparsable, unredacted,
                  incomplete or inconsistent with its exit code)

The summary goes to $GITHUB_STEP_SUMMARY when it is set and to stdout otherwise, and the result
is written as `status=<result>` to $GITHUB_OUTPUT when that is set. Run it locally the same way
the workflow does; see docs/development.md, "Security checks".

Secret values are never printed. Gitleaks must be run with --redact; the script refuses a report
whose Secret or Match fields are not redacted, and it never reads the Secret, Match, Line, Author
or Email fields into the summary in any case.

Standard library only, so it also runs on the runner's own Python.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CLEAN, REVIEW, FINDINGS, TOOL_FAILURE = "clean", "review", "findings", "tool-failure"
EXIT_CODES = {CLEAN: 0, REVIEW: 0, FINDINGS: 1, TOOL_FAILURE: 2}
HEADLINES = {
    CLEAN: "✅ Clean",
    REVIEW: "⚠️ Potential findings requiring review",
    FINDINGS: "❌ Security findings",
    TOOL_FAILURE: "💥 Tool execution failure",
}

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_REQ = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;\\]+)")


@dataclass
class Report:
    tool: str
    status: str = CLEAN
    lines: list[str] = field(default_factory=list)

    def escalate(self, status: str) -> None:
        order = [CLEAN, REVIEW, FINDINGS, TOOL_FAILURE]
        if order.index(status) > order.index(self.status):
            self.status = status

    def fail(self, reason: str) -> Report:
        self.escalate(TOOL_FAILURE)
        self.lines += ["", f"**Tool execution failure:** {reason}"]
        return self

    def render(self) -> str:
        return "\n".join([f"## {self.tool}: {HEADLINES[self.status]}", "", *self.lines, ""])


def md(text: object) -> str:
    """Make untrusted text safe for a Markdown table cell or inline code span."""
    return str(text).replace("\r", " ").replace("\n", " ").replace("|", "\\|").replace("`", "'")


def norm_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _load_json(path: Path, report: Report) -> Any:
    if not path.is_file():
        report.fail(f"the report file `{md(path.name)}` was not written.")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report.fail(
            f"the report file `{md(path.name)}` could not be read ({md(type(exc).__name__)})."
        )
        return None


# --- Ruff S ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class RuffKey:
    rule: str
    path: str
    source: str


def load_baseline(path: Path) -> dict[RuffKey, list[str]]:
    """Read the reviewed findings: one [[finding]] table per finding, each with a reason.

    Identical lines in one file give findings with the same key; each needs its own entry, so a
    key maps to one reason per entry.
    """
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    entries: dict[RuffKey, list[str]] = {}
    for i, item in enumerate(data.get("finding", []), start=1):
        missing = [k for k in ("rule", "path", "source", "reason") if not str(item.get(k, ""))]
        if missing:
            raise ValueError(f"baseline entry {i} is missing {', '.join(missing)}")
        key = RuffKey(item["rule"], item["path"], item["source"].strip())
        entries.setdefault(key, []).append(item["reason"])
    return entries


def ruff_report(report_path: Path, exit_code: int, baseline_path: Path, root: Path) -> Report:
    report = Report("Ruff security rules (S)")
    if exit_code not in (0, 1):
        return report.fail(f"`ruff check` exited with code {exit_code} (0 or 1 expected).")
    try:
        baseline = load_baseline(baseline_path)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        return report.fail(f"the baseline `{md(baseline_path)}` is invalid: {md(exc)}")
    data = _load_json(report_path, report)
    if data is None:
        return report
    if not isinstance(data, list):
        return report.fail("the Ruff report is not a JSON list.")
    if (exit_code == 1) != bool(data):
        return report.fail(
            f"`ruff check` exited with code {exit_code} but reported {len(data)} findings."
        )

    found: list[tuple[RuffKey, int, str]] = []
    for item in data:
        path = Path(item["filename"])
        try:
            rel = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            rel = path.as_posix()
        row = int(item["location"]["row"])
        try:
            source = path.read_text(encoding="utf-8").splitlines()[row - 1].strip()
        except (OSError, IndexError):
            return report.fail(f"could not read line {row} of `{md(rel)}`.")
        found.append((RuffKey(item["code"], rel, source), row, item["message"]))

    remaining = {key: list(reasons) for key, reasons in baseline.items()}
    new: list[tuple[RuffKey, int, str]] = []
    known: list[tuple[RuffKey, int, str]] = []
    for key, row, message in sorted(found, key=lambda f: (f[0].path, f[1])):
        if remaining.get(key):
            known.append((key, row, remaining[key].pop(0)))
        else:
            new.append((key, row, message))
    stale = [key for key, reasons in remaining.items() for _ in reasons]

    report.lines.append(
        f"Scanned with `ruff check --select S`. {len(found)} findings: "
        f"{len(new)} new, {len(known)} already reviewed in `{md(baseline_path)}`."
    )
    if new:
        report.escalate(FINDINGS)
        report.lines += [
            "",
            "### New potential findings (fail the job)",
            "",
            "Ruff's S rules are heuristics: each needs a person to decide whether it is a real",
            "problem. Fix it, or, if it is a false positive, add it to the baseline with a reason.",
            "",
            "| Rule | Location | Message |",
            "| --- | --- | --- |",
        ]
        report.lines += [
            f"| `{k.rule}` | `{md(k.path)}:{row}` | {md(msg)} |" for k, row, msg in new
        ]
    if stale:
        report.escalate(FINDINGS)
        report.lines += [
            "",
            "### Baseline entries that no longer match (fail the job)",
            "",
            "The code changed or was fixed. Remove these entries from the baseline, or update",
            "their `source` if the same finding moved.",
            "",
            "| Rule | Path | Source |",
            "| --- | --- | --- |",
        ]
        report.lines += [f"| `{k.rule}` | `{md(k.path)}` | `{md(k.source)}` |" for k in stale]
    if known:
        report.escalate(REVIEW)
        report.lines += [
            "",
            "### Reviewed potential findings (baseline, do not fail the job)",
            "",
            "| Rule | Location | Recorded reason |",
            "| --- | --- | --- |",
        ]
        report.lines += [
            f"| `{k.rule}` | `{md(k.path)}:{row}` | {md(reason)} |" for k, row, reason in known
        ]
    return report


# --- Gitleaks -------------------------------------------------------------------------------

# Fields of a Gitleaks finding that may appear in the summary. Secret, Match and Line hold the
# secret itself (redacted or not); Author and Email are personal data. None of them is read.
_GITLEAKS_SAFE = ("RuleID", "File", "StartLine", "Commit", "Fingerprint")


def gitleaks_report(
    report_path: Path,
    exit_code: int,
    log_path: Path,
    scope: str,
    changed_config: Sequence[str],
    leak_exit_code: int = 2,
) -> Report:
    report = Report("Gitleaks secret scan")
    report.lines.append(f"Scope: {md(scope)}.")
    log = ""
    if log_path.is_file():
        log = _ANSI.sub("", log_path.read_text(encoding="utf-8", errors="replace"))
    scanned = re.search(r"(\d+) commits scanned", log)
    if scanned:
        report.lines.append(f"Commits scanned: {scanned.group(1)}.")
    if exit_code not in (0, leak_exit_code):
        return report.fail(
            f"`gitleaks` exited with code {exit_code} (0, or {leak_exit_code} for leaks, expected)."
        )
    # Gitleaks logs a failed `git log` (for example an unknown commit range) as ERR and still
    # exits 0 with "no leaks found", so its log is checked too.
    errors = [ln for ln in log.splitlines() if re.search(r"\b(ERR|FTL|PNC)\b", ln)]
    if errors:
        return report.fail(f"`gitleaks` logged {len(errors)} error lines; see the job log.")
    data = _load_json(report_path, report)
    if data is None:
        return report
    if not isinstance(data, list):
        return report.fail("the Gitleaks report is not a JSON list.")
    for item in data:
        if item.get("Secret") != "REDACTED" or item.get("Match") != "REDACTED":
            return report.fail(
                "the Gitleaks report is not fully redacted, so no finding is shown. "
                "Check that `--redact` is passed."
            )
    if (exit_code == leak_exit_code) != bool(data):
        return report.fail(
            f"`gitleaks` exited with code {exit_code} but reported {len(data)} leaks."
        )

    if data:
        report.escalate(FINDINGS)
        report.lines += [
            "",
            f"### {len(data)} possible secrets found (fail the job)",
            "",
            "Treat each as a real credential until shown otherwise: revoke and rotate it first,",
            "then remove it. Values are redacted; open the commit to see the line.",
            "",
            "| Rule | Location | Commit | Fingerprint |",
            "| --- | --- | --- | --- |",
        ]
        for item in data:
            rule, path, line, commit, fp = (item.get(k, "") for k in _GITLEAKS_SAFE)
            report.lines.append(
                f"| `{md(rule)}` | `{md(path)}:{md(line)}` | `{md(str(commit)[:12])}` "
                f"| `{md(fp)}` |"
            )
    if changed_config:
        report.escalate(REVIEW)
        report.lines += [
            "",
            "### Scanner configuration changed in this pull request",
            "",
            "These files can hide findings, and this scan already used the changed versions.",
            "Check that every new ignore entry is a reviewed false positive.",
            "",
            *[f"- `{md(p)}`" for p in changed_config],
        ]
    return report


# --- pip-audit ------------------------------------------------------------------------------


def parse_requirements(path: Path) -> dict[str, str]:
    """Map package name to version for each `name==version` line of a uv export."""
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _REQ.match(line)
        if m:
            pins[norm_name(m["name"])] = m["version"]
    return pins


def strip_markers(text: str) -> str:
    """Drop environment markers, so pip-audit checks every locked package on any platform.

    `colorama ; sys_platform == 'win32'` would otherwise be skipped on a Linux runner. The pins
    and hashes stay exactly as exported.
    """
    out = []
    for line in text.splitlines():
        m = _REQ.match(line)
        if m:
            line = f"{m['name']}=={m['version']}" + (" \\" if line.rstrip().endswith("\\") else "")
        out.append(line)
    return "\n".join(out) + "\n"


def _scope_of(name: str, scopes: Sequence[tuple[str, set[str]]]) -> str:
    for label, names in scopes:
        if name in names:
            return label
    return "unknown"


def pip_audit_report(
    report_path: Path,
    exit_code: int,
    requirements: Path,
    scopes: Sequence[tuple[str, Path]],
) -> Report:
    report = Report("pip-audit dependency audit")
    if exit_code not in (0, 1):
        return report.fail(f"`pip-audit` exited with code {exit_code} (0 or 1 expected).")
    data = _load_json(report_path, report)
    if data is None:
        if exit_code == 1:
            report.lines.append("`pip-audit` exits 1 on errors as well; see the job log.")
        return report
    expected = parse_requirements(requirements)
    scope_sets = [(label, set(parse_requirements(p))) for label, p in scopes]
    deps = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(deps, list):
        return report.fail("the pip-audit report has no `dependencies` list.")

    audited = {norm_name(d["name"]) for d in deps if "skip_reason" not in d}
    skipped = [d for d in deps if "skip_reason" in d]
    missing = sorted(set(expected) - audited - {norm_name(d["name"]) for d in skipped})
    vulns = [(d, v) for d in deps for v in d.get("vulns", [])]

    report.lines.append(
        f"Audited {len(audited)} of {len(expected)} packages pinned in `uv.lock` "
        "(runtime, optional extras and dev group, on every platform)."
    )
    if skipped or missing:
        report.fail("some locked packages were not audited, so the result is incomplete.")
        report.lines += [f"- `{md(d['name'])}`: {md(d['skip_reason'])}" for d in skipped]
        report.lines += [f"- `{md(n)}`: not in the pip-audit report" for n in missing]
    if bool(vulns) != (exit_code == 1):
        return report.fail(
            f"`pip-audit` exited with code {exit_code} but reported {len(vulns)} vulnerabilities."
        )
    if vulns:
        report.escalate(FINDINGS)
        report.lines += [
            "",
            f"### {len(vulns)} known vulnerabilities (fail the job)",
            "",
            "| Package | Version | Scope | Advisory | Aliases | Fixed in |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for dep, v in sorted(vulns, key=lambda dv: (dv[0]["name"], dv[1]["id"])):
            name = norm_name(dep["name"])
            advisory = f"[{md(v['id'])}](https://osv.dev/vulnerability/{md(v['id'])})"
            report.lines.append(
                f"| `{md(dep['name'])}` | {md(dep['version'])} | {_scope_of(name, scope_sets)} "
                f"| {advisory} | {md(', '.join(v.get('aliases', [])))} "
                f"| {md(', '.join(v.get('fix_versions', [])) or 'no fix yet')} |"
            )
    return report


# --- Entry point ----------------------------------------------------------------------------


def emit(report: Report) -> int:
    text = report.render()
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        sys.stdout.write(text + "\n")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write(f"status={report.status}\n")
    return EXIT_CODES[report.status]


def _scope_arg(value: str) -> tuple[str, Path]:
    label, sep, path = value.partition("=")
    if not sep or not label or not path:
        raise argparse.ArgumentTypeError("expected LABEL=PATH")
    return label, Path(path)


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "ruff", help="classify a `ruff check --select S --output-format json` report"
    )
    p.add_argument("report", type=Path)
    p.add_argument("--exit-code", type=int, required=True)
    p.add_argument("--baseline", type=Path, required=True)

    p = sub.add_parser("gitleaks", help="classify a redacted Gitleaks JSON report")
    p.add_argument("report", type=Path)
    p.add_argument("--exit-code", type=int, required=True)
    p.add_argument("--log", type=Path, required=True, help="Gitleaks stderr, to detect errors")
    p.add_argument("--scope", required=True, help="what was scanned, for the summary")
    p.add_argument("--changed-config", nargs="*", default=[])

    p = sub.add_parser("pip-audit", help="classify a pip-audit JSON report")
    p.add_argument("report", type=Path)
    p.add_argument("--exit-code", type=int, required=True)
    p.add_argument("--requirements", type=Path, required=True, help="the audited export")
    p.add_argument(
        "--scope",
        type=_scope_arg,
        action="append",
        default=[],
        help="LABEL=EXPORT, most specific first; labels each vulnerable package",
    )

    p = sub.add_parser("strip-markers", help="drop environment markers from a uv export")
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "strip-markers":
        args.dest.write_text(strip_markers(args.source.read_text(encoding="utf-8")), "utf-8")
        return 0
    if args.command == "ruff":
        return emit(ruff_report(args.report, args.exit_code, args.baseline, Path.cwd()))
    if args.command == "gitleaks":
        return emit(
            gitleaks_report(args.report, args.exit_code, args.log, args.scope, args.changed_config)
        )
    return emit(pip_audit_report(args.report, args.exit_code, args.requirements, args.scope))


if __name__ == "__main__":
    sys.exit(main())
