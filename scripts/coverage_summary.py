"""Turn a coverage.py XML report into a Markdown summary for the GitHub Actions job page.

CI appends the output to $GITHUB_STEP_SUMMARY; locally it prints to stdout:

    uv run --locked pytest --cov --cov-report=xml
    uv run --locked python scripts/coverage_summary.py coverage-reports/coverage.xml

It reports line and branch coverage separately (the terminal report's "Cover" column combines
them), first in total, then for each package of src/co_scientist, then for each file. It only
reads the report: it sets no threshold and never fails because coverage is low.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

_CONDITION = re.compile(r"\((\d+)/(\d+)\)")


@dataclass
class Counts:
    lines: int = 0
    lines_hit: int = 0
    branches: int = 0
    branches_hit: int = 0

    def add(self, other: Counts) -> None:
        self.lines += other.lines
        self.lines_hit += other.lines_hit
        self.branches += other.branches
        self.branches_hit += other.branches_hit


def _pct(hit: int, total: int) -> str:
    return f"{100 * hit / total:.1f}%" if total else "n/a"


def _row(name: str, c: Counts) -> str:
    return (
        f"| {name} | {_pct(c.lines_hit, c.lines)} | {c.lines_hit}/{c.lines} "
        f"| {_pct(c.branches_hit, c.branches)} | {c.branches_hit}/{c.branches} |"
    )


def _file_counts(cls: ET.Element) -> Counts:
    c = Counts()
    for line in cls.iter("line"):
        c.lines += 1
        if int(line.get("hits", "0")) > 0:
            c.lines_hit += 1
        if line.get("branch") == "true":
            m = _CONDITION.search(line.get("condition-coverage", ""))
            if m:
                c.branches_hit += int(m.group(1))
                c.branches += int(m.group(2))
    return c


def summarize(xml_path: Path) -> str:
    root = ET.parse(xml_path).getroot()
    source = root.findtext("sources/source", default="").rstrip("/")
    files: dict[str, Counts] = {}
    packages: dict[str, Counts] = {}
    total = Counts()
    for cls in root.iter("class"):
        filename = cls.get("filename", "")
        c = _file_counts(cls)
        files[f"{source}/{filename}" if source else filename] = c
        package = filename.split("/", 1)[0] if "/" in filename else "(top-level modules)"
        packages.setdefault(package, Counts()).add(c)
        total.add(c)

    header = "| | Line coverage | Lines | Branch coverage | Branches |\n|---|--:|--:|--:|--:|"
    out = [
        "## Test coverage",
        "",
        f"**Lines: {_pct(total.lines_hit, total.lines)}** ({total.lines_hit}/{total.lines}) · "
        f"**Branches: {_pct(total.branches_hit, total.branches)}** "
        f"({total.branches_hit}/{total.branches}) · measured over `{source or '.'}`, "
        "no minimum threshold.",
        "",
        "### By package",
        "",
        header,
        *(_row(f"`{name}`", packages[name]) for name in sorted(packages)),
        _row("**Total**", total),
        "",
        "<details><summary>By file</summary>",
        "",
        header,
        *(_row(f"`{name}`", files[name]) for name in sorted(files)),
        "",
        "</details>",
        "",
        "Missing lines are listed in the Pytest step's log; the HTML and XML reports are in the "
        "`coverage-reports` artifact of this run.",
        "",
    ]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("xml", type=Path, help="coverage XML report (coverage xml / --cov-report)")
    args = parser.parse_args()
    sys.stdout.write(summarize(args.xml))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
