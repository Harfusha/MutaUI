"""Tests for generate_acceptance_report.py (QA-009 / P1-01)."""

from __future__ import annotations

import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from scripts.ci.generate_acceptance_report import generate_report, parse_coverage, parse_junit
from scripts.ci.validate_junit import platform_skips


def test_parse_junit_sample(tmp_path: Path):
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="10" failures="0" errors="0" skipped="0">
    <testcase classname="test_foo" name="test_one"/>
  </testsuite>
</testsuites>
"""
    junit_file = tmp_path / "junit.xml"
    junit_file.write_text(xml_content, encoding="utf-8")

    stats = parse_junit(junit_file)
    assert stats["tests"] == 10
    assert stats["failures"] == 0
    assert stats["passed"] == 10


def test_parse_coverage_sample(tmp_path: Path):
    cov_content = """<?xml version="1.0" ?>
<coverage branches-covered="95" branches-valid="100" line-rate="0.98"/>
"""
    cov_file = tmp_path / "cov.xml"
    cov_file.write_text(cov_content, encoding="utf-8")

    stats = parse_coverage(cov_file)
    assert stats["branches_covered"] == 95
    assert stats["branches_valid"] == 100
    assert stats["branch_coverage"] == 0.95


def test_generate_report_produces_valid_markdown(tmp_path: Path, monkeypatch):
    """A clean local sample should be reported as locally passing, not release certified."""
    from scripts.ci import generate_acceptance_report as report_module

    monkeypatch.setattr(
        report_module,
        "get_git_info",
        lambda: {"commit": "stable", "short_commit": "stable", "branch": "main", "dirty": "false"},
    )
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    junit_file = tmp_path / "junit.xml"
    junit_file.write_text(
        """<testsuites><testsuite name="pytest" tests="5" failures="0" errors="0" skipped="0"/></testsuites>""",
        encoding="utf-8",
    )
    cov_file = tmp_path / "cov.xml"
    cov_file.write_text(
        """<coverage branches-covered="96" branches-valid="100" line-rate="0.99"/>""",
        encoding="utf-8",
    )
    out_file = tmp_path / "acceptance.md"

    text = generate_report(junit_file, cov_file, out_file)
    assert out_file.is_file()
    assert "Acceptance and Verification Evidence Report" in text
    assert "PASSED" in text


def _ci_report_inputs(tmp_path: Path, monkeypatch, skipped: set[str]):
    from scripts.ci import generate_acceptance_report as report_module

    monkeypatch.setattr(
        report_module,
        "get_git_info",
        lambda: {
            "commit": "candidate",
            "short_commit": "candidate",
            "branch": "master",
            "dirty": "false",
        },
    )
    monkeypatch.setattr(report_module, "verify_evidence_manifest", lambda *_args, **_kwargs: True)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "candidate")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")

    root = ET.Element(
        "testsuite",
        tests=str(len(skipped) + 1),
        failures="0",
        errors="0",
        skipped=str(len(skipped)),
    )
    ET.SubElement(root, "testcase", classname="tests.test_placeholder", name="test_pass")
    for node_id in sorted(skipped):
        module_name, test_name = node_id.split("::", 1)
        classname = module_name.removesuffix(".py").replace("/", ".")
        case = ET.SubElement(root, "testcase", classname=classname, name=test_name)
        ET.SubElement(case, "skipped")
    junit = tmp_path / "pytest.xml"
    ET.ElementTree(root).write(junit, encoding="unicode")
    coverage = tmp_path / "coverage.xml"
    coverage.write_text('<coverage branches-covered="96" branches-valid="100" line-rate="0.98"/>')
    return report_module, junit, coverage


def test_ci_report_accepts_only_exact_platform_skips(tmp_path: Path, monkeypatch):
    expected = platform_skips(sys.platform)
    _, junit, coverage = _ci_report_inputs(tmp_path, monkeypatch, expected)

    report = generate_report(junit, coverage, tmp_path / "report.md")

    assert "CI TESTS PASSED (NOT RELEASE CERTIFIED)" in report
    assert f"exactly {len(expected)} platform-only skips" in report


def test_local_report_accepts_exact_platform_skips(tmp_path: Path, monkeypatch):
    expected = platform_skips(sys.platform)
    _, junit, coverage = _ci_report_inputs(tmp_path, monkeypatch, expected)
    monkeypatch.delenv("GITHUB_ACTIONS")

    report = generate_report(junit, coverage, tmp_path / "report.md")

    assert "LOCAL TESTS PASSED (NOT RELEASE CERTIFIED)" in report


def test_ci_report_rejects_unexpected_platform_skip(tmp_path: Path, monkeypatch):
    unexpected = platform_skips(sys.platform) | {"tests/test_placeholder.py::test_unexpected"}
    _, junit, coverage = _ci_report_inputs(tmp_path, monkeypatch, unexpected)

    report = generate_report(junit, coverage, tmp_path / "report.md")

    assert "FAILED / GATES UNMET" in report


@pytest.mark.parametrize(("platform", "passes"), [("linux", True), ("win32", False)])
def test_ci_report_uses_platform_branch_coverage_threshold(
    tmp_path: Path, monkeypatch, platform: str, passes: bool
):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.delenv("MUTAGEN_BINARY", raising=False)
    monkeypatch.setattr("scripts.ci.generate_acceptance_report.shutil.which", lambda _name: None)
    expected = platform_skips(platform)
    _, junit, coverage = _ci_report_inputs(tmp_path, monkeypatch, expected)
    coverage.write_text('<coverage branches-covered="9487" branches-valid="10000"/>')

    report = generate_report(junit, coverage, tmp_path / "report.md")

    expected_status = (
        "CI TESTS PASSED (NOT RELEASE CERTIFIED)" if passes else "FAILED / GATES UNMET"
    )
    assert expected_status in report
    expected_threshold = "94.80%" if platform != "win32" else "95.00%"
    assert f">= {expected_threshold}" in report


def test_ci_report_accepts_explicit_source_sha_for_manual_tag_checkout(tmp_path, monkeypatch):
    _module, junit, coverage = _ci_report_inputs(
        tmp_path, monkeypatch, platform_skips(sys.platform)
    )
    monkeypatch.setenv("GITHUB_SHA", "workflow-dispatch-ref")
    monkeypatch.setenv("MUTAUI_EXPECTED_SOURCE_SHA", "candidate")

    report = generate_report(junit, coverage, tmp_path / "acceptance.md")

    assert "**Status:** **CI TESTS PASSED (NOT RELEASE CERTIFIED)**" in report


def test_dirty_tree_does_not_claim_release_pass(tmp_path: Path, monkeypatch):
    """Even passing XML cannot certify a dirty checkout."""
    from scripts.ci import generate_acceptance_report as report_module

    monkeypatch.setattr(
        report_module,
        "get_git_info",
        lambda: {
            "commit": "abc",
            "short_commit": "abc",
            "branch": "audit",
            "dirty": "true",
        },
    )
    junit = tmp_path / "pytest.xml"
    junit.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase name="x"/></testsuite>',
        encoding="utf-8",
    )
    coverage = tmp_path / "coverage.xml"
    coverage.write_text('<coverage branches-covered="96" branches-valid="100" line-rate="0.97"/>')
    result = generate_report(junit, coverage, tmp_path / "report.md")
    assert "**Status:** **FAILED / GATES UNMET**" in result
    assert "Runner Host | `redacted`" in result


def test_ci_sha_mismatch_does_not_claim_pass(tmp_path: Path, monkeypatch):
    from scripts.ci import generate_acceptance_report as report_module

    monkeypatch.setattr(
        report_module,
        "get_git_info",
        lambda: {
            "commit": "old",
            "short_commit": "old",
            "branch": "master",
            "dirty": "false",
        },
    )
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "new")
    junit = tmp_path / "pytest.xml"
    junit.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase name="x"/></testsuite>',
        encoding="utf-8",
    )
    coverage = tmp_path / "coverage.xml"
    coverage.write_text('<coverage branches-covered="96" branches-valid="100" line-rate="0.97"/>')
    result = generate_report(junit, coverage, tmp_path / "report.md")
    assert "**Status:** **FAILED / GATES UNMET**" in result


def test_unknown_git_provenance_cannot_pass_qa_gate(tmp_path: Path, monkeypatch):
    from scripts.ci import generate_acceptance_report as report_module

    monkeypatch.setattr(
        report_module,
        "get_git_info",
        lambda: {
            "commit": "unknown",
            "short_commit": "unknown",
            "branch": "unknown",
            "dirty": "true",
        },
    )
    junit = tmp_path / "j.xml"
    junit.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase name="x"/></testsuite>'
    )
    coverage = tmp_path / "c.xml"
    coverage.write_text('<coverage branches-covered="100" branches-valid="100" line-rate="1"/>')
    report = generate_report(junit, coverage, tmp_path / "out.md")
    assert "**Status:** **FAILED / GATES UNMET**" in report


def test_parse_junit_nested_suites_do_not_double_count(tmp_path: Path):
    junit = tmp_path / "nested.xml"
    junit.write_text(
        '<testsuites><testsuite tests="3" failures="0" errors="0" skipped="0">'
        '<testsuite tests="2" failures="0" errors="0" skipped="0">'
        '<testcase name="a"/><testcase name="b"/></testsuite>'
        '<testsuite tests="1" failures="1" errors="0" skipped="0">'
        '<testcase name="c"><failure/></testcase></testsuite></testsuite></testsuites>',
        encoding="utf-8",
    )
    assert parse_junit(junit) == {
        "tests": 3,
        "failures": 1,
        "errors": 0,
        "skipped": 0,
        "passed": 2,
    }


def test_parse_junit_rejects_impossible_totals(tmp_path: Path):
    junit = tmp_path / "bad.xml"
    junit.write_text('<testsuite tests="1" failures="2" errors="0" skipped="0"/>')
    import pytest

    with pytest.raises(ValueError, match="exceed test count"):
        parse_junit(junit)


def test_parse_coverage_rejects_impossible_counters(tmp_path: Path):
    coverage = tmp_path / "bad-coverage.xml"
    coverage.write_text('<coverage branches-covered="101" branches-valid="100" line-rate="0.99"/>')
    import pytest

    with pytest.raises(ValueError, match="invalid counters"):
        parse_coverage(coverage)


def test_parse_junit_counts_direct_parent_cases_with_nested_children(tmp_path: Path) -> None:
    junit = tmp_path / "nested-with-direct.xml"
    junit.write_text(
        '<testsuites><testsuite tests="3" failures="1" errors="0" skipped="0">'
        '<testcase name="parent-direct"/>'
        '<testsuite tests="2" failures="1" errors="0" skipped="0">'
        '<testcase name="child-a"/>'
        '<testcase name="child-b"><failure message="oops"/></testcase>'
        "</testsuite></testsuite></testsuites>",
        encoding="utf-8",
    )
    assert parse_junit(junit) == {
        "tests": 3,
        "failures": 1,
        "errors": 0,
        "skipped": 0,
        "passed": 2,
    }


def test_ci_evidence_rejects_tampered_junit_and_wrong_run(tmp_path: Path, monkeypatch):
    from scripts.ci.evidence_manifest import create_evidence_manifest, verify_evidence_manifest

    junit = tmp_path / "pytest.xml"
    coverage = tmp_path / "coverage.xml"
    junit.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"/>')
    coverage.write_text('<coverage branches-covered="96" branches-valid="100"/>')
    monkeypatch.setattr("scripts.ci.evidence_manifest.verified_git_sha", lambda: "expected-commit")
    monkeypatch.setattr("scripts.ci.evidence_manifest.working_tree_is_dirty", lambda: False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "workflow-dispatch-ref")
    monkeypatch.setenv("MUTAUI_EXPECTED_SOURCE_SHA", "expected-commit")
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")
    create_evidence_manifest(junit, coverage)
    assert verify_evidence_manifest(
        junit, coverage, expected_commit="expected-commit", expected_run_id="12345"
    )
    assert not verify_evidence_manifest(
        junit, coverage, expected_commit="expected-commit", expected_run_id="99999"
    )
    junit.write_text('<testsuite tests="2" failures="0" errors="0" skipped="0"/>')
    assert not verify_evidence_manifest(
        junit, coverage, expected_commit="expected-commit", expected_run_id="12345"
    )


def test_ci_evidence_refuses_wrong_checkout(tmp_path: Path, monkeypatch):
    from scripts.ci.evidence_manifest import create_evidence_manifest

    junit = tmp_path / "pytest.xml"
    coverage = tmp_path / "coverage.xml"
    junit.write_text("<testsuite tests='1'/>")
    coverage.write_text("<coverage branches-covered='96' branches-valid='100'/>")
    monkeypatch.setattr("scripts.ci.evidence_manifest.verified_git_sha", lambda: "actual")
    monkeypatch.setattr("scripts.ci.evidence_manifest.working_tree_is_dirty", lambda: False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "expected")
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")
    import pytest

    with pytest.raises(ValueError, match="does not match"):
        create_evidence_manifest(junit, coverage)
    assert not (tmp_path / "evidence.json").exists()


def test_ci_evidence_refuses_dirty_checkout(tmp_path: Path, monkeypatch):
    from scripts.ci import evidence_manifest

    junit = tmp_path / "pytest.xml"
    coverage = tmp_path / "coverage.xml"
    junit.write_text("<testsuite tests='1'/>")
    coverage.write_text("<coverage branches-covered='96' branches-valid='100'/>")
    monkeypatch.setattr(evidence_manifest, "verified_git_sha", lambda: "expected")
    monkeypatch.setattr(evidence_manifest, "working_tree_is_dirty", lambda: True, raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "expected")
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")

    import pytest

    with pytest.raises(ValueError, match="dirty"):
        evidence_manifest.create_evidence_manifest(junit, coverage)
    assert not (tmp_path / "evidence.json").exists()


def test_local_evidence_records_dirty_checkout(tmp_path: Path, monkeypatch):
    import json

    from scripts.ci import evidence_manifest

    junit = tmp_path / "pytest.xml"
    coverage = tmp_path / "coverage.xml"
    junit.write_text("<testsuite tests='1'/>")
    coverage.write_text("<coverage branches-covered='96' branches-valid='100'/>")
    monkeypatch.setattr(evidence_manifest, "verified_git_sha", lambda: "base-commit")
    monkeypatch.setattr(evidence_manifest, "working_tree_is_dirty", lambda: True, raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    manifest_path = evidence_manifest.create_evidence_manifest(junit, coverage)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema"] == 2
    assert manifest["working_tree_dirty"] is True
    assert not evidence_manifest.verify_evidence_manifest(
        junit, coverage, expected_commit="base-commit", expected_run_id="local"
    )


def test_report_requires_matching_ci_evidence_even_when_xml_passes(tmp_path: Path, monkeypatch):
    from scripts.ci import generate_acceptance_report as module

    monkeypatch.setattr(
        module,
        "get_git_info",
        lambda: {
            "commit": "verified",
            "short_commit": "verified",
            "branch": "PR",
            "dirty": "false",
        },
    )
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", "verified")
    monkeypatch.setenv("GITHUB_RUN_ID", "987")
    junit = tmp_path / "pytest.xml"
    coverage = tmp_path / "coverage.xml"
    junit.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"/>')
    coverage.write_text('<coverage branches-covered="96" branches-valid="100" line-rate="0.98"/>')
    content = generate_report(junit, coverage, tmp_path / "report.md")
    assert "**Status:** **FAILED / GATES UNMET**" in content
    assert "**Test artifact SHA-256 provenance:** not verified" in content
