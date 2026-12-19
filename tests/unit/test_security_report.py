"""scripts/security_report.py: how each security tool's output is classified and reported."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "security_report", ROOT / "scripts/security_report.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sr = _load()


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# --- Ruff -----------------------------------------------------------------------------------


@pytest.fixture
def ruff_tree(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("import random\n\nrng = random.Random(0)\nassert rng\n", "utf-8")
    return tmp_path


def _ruff_finding(root: Path, code: str, row: int) -> dict[str, Any]:
    return {
        "code": code,
        "filename": str(root / "src/pkg/mod.py"),
        "location": {"row": row, "column": 1},
        "message": f"{code} message",
    }


def _baseline(root: Path, *entries: tuple[str, str]) -> Path:
    body = "".join(
        f'[[finding]]\nrule = "{rule}"\npath = "src/pkg/mod.py"\nsource = "{source}"\n'
        'reason = "reviewed"\n\n'
        for rule, source in entries
    )
    path = root / "baseline.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_ruff_baselined_findings_need_review_but_pass(ruff_tree: Path) -> None:
    report = _write_json(ruff_tree / "r.json", [_ruff_finding(ruff_tree, "S311", 3)])
    baseline = _baseline(ruff_tree, ("S311", "rng = random.Random(0)"))
    result = sr.ruff_report(report, 1, baseline, ruff_tree)
    assert result.status == sr.REVIEW
    assert sr.EXIT_CODES[result.status] == 0
    assert "src/pkg/mod.py:3" in result.render()


def test_ruff_new_finding_fails(ruff_tree: Path) -> None:
    report = _write_json(
        ruff_tree / "r.json",
        [_ruff_finding(ruff_tree, "S311", 3), _ruff_finding(ruff_tree, "S101", 4)],
    )
    baseline = _baseline(ruff_tree, ("S311", "rng = random.Random(0)"))
    result = sr.ruff_report(report, 1, baseline, ruff_tree)
    assert result.status == sr.FINDINGS
    assert "New potential findings" in result.render()


def test_ruff_stale_baseline_entry_fails(ruff_tree: Path) -> None:
    report = _write_json(ruff_tree / "r.json", [])
    baseline = _baseline(ruff_tree, ("S311", "rng = random.Random(0)"))
    result = sr.ruff_report(report, 0, baseline, ruff_tree)
    assert result.status == sr.FINDINGS
    assert "no longer match" in result.render()


def test_ruff_identical_lines_need_one_entry_each(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("assert a\nassert a\n", "utf-8")
    report = _write_json(
        tmp_path / "r.json",
        [_ruff_finding(tmp_path, "S101", 1), _ruff_finding(tmp_path, "S101", 2)],
    )
    one = _baseline(tmp_path, ("S101", "assert a"))
    assert sr.ruff_report(report, 1, one, tmp_path).status == sr.FINDINGS
    two = _baseline(tmp_path, ("S101", "assert a"), ("S101", "assert a"))
    assert sr.ruff_report(report, 1, two, tmp_path).status == sr.REVIEW
    three = _baseline(tmp_path, *[("S101", "assert a")] * 3)
    assert sr.ruff_report(report, 1, three, tmp_path).status == sr.FINDINGS


def test_ruff_clean(ruff_tree: Path) -> None:
    report = _write_json(ruff_tree / "r.json", [])
    result = sr.ruff_report(report, 0, _baseline(ruff_tree), ruff_tree)
    assert result.status == sr.CLEAN


@pytest.mark.parametrize(
    ("exit_code", "findings"),
    [(2, []), (1, []), (0, [("S101", 4)])],
    ids=["ruff-error", "exit-1-without-findings", "exit-0-with-findings"],
)
def test_ruff_unexpected_or_inconsistent_exit_is_a_tool_failure(
    ruff_tree: Path, exit_code: int, findings: list[tuple[str, int]]
) -> None:
    report = _write_json(
        ruff_tree / "r.json", [_ruff_finding(ruff_tree, c, r) for c, r in findings]
    )
    result = sr.ruff_report(report, exit_code, _baseline(ruff_tree), ruff_tree)
    assert result.status == sr.TOOL_FAILURE


def test_ruff_missing_report_is_a_tool_failure(ruff_tree: Path) -> None:
    result = sr.ruff_report(ruff_tree / "absent.json", 0, _baseline(ruff_tree), ruff_tree)
    assert result.status == sr.TOOL_FAILURE


def test_ruff_baseline_entry_without_reason_is_rejected(ruff_tree: Path) -> None:
    baseline = ruff_tree / "baseline.toml"
    baseline.write_text('[[finding]]\nrule = "S101"\npath = "a.py"\nsource = "x"\n', "utf-8")
    report = _write_json(ruff_tree / "r.json", [])
    result = sr.ruff_report(report, 0, baseline, ruff_tree)
    assert result.status == sr.TOOL_FAILURE
    assert "reason" in result.render()


def test_repository_baseline_is_valid_and_every_entry_has_a_reason() -> None:
    entries = sr.load_baseline(ROOT / ".github/security/ruff-s-baseline.toml")
    assert entries
    assert all(reason.strip() for reasons in entries.values() for reason in reasons)
    for key in entries:
        lines = (ROOT / key.path).read_text(encoding="utf-8").splitlines()
        assert key.source in (line.strip() for line in lines), key


# --- Gitleaks -------------------------------------------------------------------------------

LEAK = {
    "RuleID": "aws-access-token",
    "File": "cfg.py",
    "StartLine": 1,
    "Commit": "e215aaf4a31ceeb86e1ef62ceef047657a3588b8",
    "Fingerprint": "e215aaf4a31ceeb86e1ef62ceef047657a3588b8:cfg.py:aws-access-token:1",
    "Secret": "REDACTED",
    "Match": "REDACTED",
    "Author": "Someone",
    "Email": "someone@example.com",
}


def _log(tmp_path: Path, text: str = "INF 3 commits scanned.\nINF no leaks found\n") -> Path:
    path = tmp_path / "gitleaks.log"
    path.write_text(text, encoding="utf-8")
    return path


def test_gitleaks_clean(tmp_path: Path) -> None:
    report = _write_json(tmp_path / "g.json", [])
    result = sr.gitleaks_report(report, 0, _log(tmp_path), "the 3 commits", [])
    assert result.status == sr.CLEAN
    assert "Commits scanned: 3." in result.render()


def test_gitleaks_leak_is_reported_without_secret_or_personal_data(tmp_path: Path) -> None:
    report = _write_json(tmp_path / "g.json", [LEAK])
    result = sr.gitleaks_report(report, 2, _log(tmp_path), "scope", [])
    text = result.render()
    assert result.status == sr.FINDINGS
    assert "aws-access-token" in text and "cfg.py:1" in text
    assert "REDACTED" not in text and "someone@example.com" not in text and "Someone" not in text


def test_gitleaks_unredacted_report_is_refused_and_not_shown(tmp_path: Path) -> None:
    # A stand-in value: a real-looking key here would be flagged by the secret scan itself.
    leak = dict(LEAK, Secret="plain-value-0123", Match="key = plain-value-0123")
    report = _write_json(tmp_path / "g.json", [leak])
    result = sr.gitleaks_report(report, 2, _log(tmp_path), "scope", [])
    assert result.status == sr.TOOL_FAILURE
    assert "plain-value-0123" not in result.render()


def test_gitleaks_error_in_log_is_a_tool_failure_even_with_exit_0(tmp_path: Path) -> None:
    # A bad --log-opts range makes Gitleaks log git's error and still exit 0.
    log = _log(tmp_path, "\x1b[31mERR\x1b[0m [git] fatal: ambiguous argument\nINF no leaks found\n")
    report = _write_json(tmp_path / "g.json", [])
    result = sr.gitleaks_report(report, 0, log, "scope", [])
    assert result.status == sr.TOOL_FAILURE


@pytest.mark.parametrize("exit_code", [1, 126])
def test_gitleaks_unexpected_exit_is_a_tool_failure(tmp_path: Path, exit_code: int) -> None:
    report = _write_json(tmp_path / "g.json", [])
    result = sr.gitleaks_report(report, exit_code, _log(tmp_path), "scope", [])
    assert result.status == sr.TOOL_FAILURE


def test_gitleaks_changed_ignore_file_needs_review(tmp_path: Path) -> None:
    report = _write_json(tmp_path / "g.json", [])
    result = sr.gitleaks_report(report, 0, _log(tmp_path), "scope", [".gitleaksignore"])
    assert result.status == sr.REVIEW
    assert sr.EXIT_CODES[result.status] == 0


# --- pip-audit ------------------------------------------------------------------------------

EXPORT = """\
# This file was autogenerated by uv
colorama==0.4.6 ; sys_platform == 'win32' \\
    --hash=sha256:aaaa
    # via pytest
requests==2.19.0 \\
    --hash=sha256:bbbb
pytest==8.3.0 \\
    --hash=sha256:cccc
"""


@pytest.fixture
def exports(tmp_path: Path) -> dict[str, Path]:
    paths = {"all": tmp_path / "all.txt", "runtime": tmp_path / "runtime.txt"}
    paths["all"].write_text(EXPORT, encoding="utf-8")
    paths["runtime"].write_text("requests==2.19.0 \\\n    --hash=sha256:bbbb\n", "utf-8")
    return paths


def _deps(**vulns: list[dict[str, Any]]) -> dict[str, Any]:
    versions = {"colorama": "0.4.6", "requests": "2.19.0", "pytest": "8.3.0"}
    return {
        "dependencies": [
            {"name": n, "version": v, "vulns": vulns.get(n, [])} for n, v in versions.items()
        ],
        "fixes": [],
    }


def test_strip_markers_keeps_pins_and_hashes() -> None:
    out = sr.strip_markers(EXPORT)
    assert "colorama==0.4.6 \\\n    --hash=sha256:aaaa" in out
    assert "sys_platform" not in out
    assert "requests==2.19.0 \\\n    --hash=sha256:bbbb" in out


def test_pip_audit_clean(tmp_path: Path, exports: dict[str, Path]) -> None:
    report = _write_json(tmp_path / "p.json", _deps())
    result = sr.pip_audit_report(report, 0, exports["all"], [("runtime", exports["runtime"])])
    assert result.status == sr.CLEAN
    assert "Audited 3 of 3" in result.render()


def test_pip_audit_vulnerability_is_reported_with_scope(
    tmp_path: Path, exports: dict[str, Path]
) -> None:
    vuln = {"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"], "aliases": ["CVE-2018-18074"]}
    report = _write_json(tmp_path / "p.json", _deps(requests=[vuln]))
    scopes = [("runtime", exports["runtime"]), ("dev", exports["all"])]
    result = sr.pip_audit_report(report, 1, exports["all"], scopes)
    text = result.render()
    assert result.status == sr.FINDINGS
    assert "| `requests` | 2.19.0 | runtime |" in text
    assert "CVE-2018-18074" in text and "2.20.0" in text


def test_pip_audit_unaudited_package_is_a_tool_failure(
    tmp_path: Path, exports: dict[str, Path]
) -> None:
    data = _deps()
    data["dependencies"] = [d for d in data["dependencies"] if d["name"] != "colorama"]
    report = _write_json(tmp_path / "p.json", data)
    result = sr.pip_audit_report(report, 0, exports["all"], [])
    assert result.status == sr.TOOL_FAILURE
    assert "colorama" in result.render()


def test_pip_audit_error_without_report_is_a_tool_failure(
    tmp_path: Path, exports: dict[str, Path]
) -> None:
    result = sr.pip_audit_report(tmp_path / "absent.json", 1, exports["all"], [])
    assert result.status == sr.TOOL_FAILURE


# --- Output ---------------------------------------------------------------------------------


def test_emit_writes_summary_and_status_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    summary, output = tmp_path / "summary.md", tmp_path / "output"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    report = sr.Report("Tool", status=sr.FINDINGS, lines=["details"])
    assert sr.emit(report) == 1
    assert summary.read_text(encoding="utf-8").startswith("## Tool: ❌ Security findings")
    assert output.read_text(encoding="utf-8") == "status=findings\n"


def test_markdown_cells_are_escaped() -> None:
    assert sr.md("a|b`c\nd") == "a\\|b'c d"
