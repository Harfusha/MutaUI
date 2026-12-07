"""Tests and negative probes for CI test runner and JUnit validator (QA-001 / P0-01 / F2-001 / F2-003)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ci.install_actionlint import (
    ACTIONLINT_SHA256,
    ACTIONLINT_VERSION,
    extract_verified_actionlint,
    verify_sha256,
)
from scripts.ci.run_tests import (
    platform_branch_coverage_minimum,
    run_tests,
    validate_branch_coverage,
)
from scripts.ci.validate_junit import (
    WINDOWS_CAPABILITY_SKIPS,
    parse_and_validate_junit,
    platform_skips,
)


@pytest.fixture(autouse=True)
def local_runner_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nested runner probes exercise their target failures, not host CI identity."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def test_validate_junit_success(tmp_path: Path) -> None:
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="2" failures="0" errors="0" skipped="0">
    <testcase classname="test_foo" name="test_one" time="0.01"/>
    <testcase classname="test_foo" name="test_two" time="0.02"/>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    summary = parse_and_validate_junit(xml_file)
    assert summary["tests"] == 2
    assert summary["failures"] == 0
    assert summary["errors"] == 0
    assert summary["skipped"] == 0


def test_validate_junit_fails_on_inconsistent_summary(tmp_path: Path) -> None:
    # Suite claims 10 tests, but only contains 1 testcase
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="10" failures="0" errors="0" skipped="0">
    <testcase classname="test_foo" name="test_one" time="0.01"/>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "inconsistent.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="inconsistent summary"):
        parse_and_validate_junit(xml_file)


def test_validate_junit_fails_on_inconsistent_failures_count(tmp_path: Path) -> None:
    # Suite claims 0 failures, but contains a failed testcase
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="0">
    <testcase classname="test_foo" name="test_one"><failure message="boom">err</failure></testcase>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "inconsistent_fail.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="inconsistent summary"):
        parse_and_validate_junit(xml_file)


def test_validate_junit_fails_on_malformed_xml(tmp_path: Path) -> None:
    malformed_file = tmp_path / "malformed.xml"
    malformed_file.write_text("<testsuites><unclosed>", encoding="utf-8")

    with pytest.raises(ValueError, match="Failed to parse JUnit XML report"):
        parse_and_validate_junit(malformed_file)


def test_validate_junit_fails_on_failure(tmp_path: Path) -> None:
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="1" errors="0" skipped="0">
    <testcase classname="test_foo" name="test_one"><failure message="failed">assert False</failure></testcase>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="1 test failure"):
        parse_and_validate_junit(xml_file)


def test_validate_junit_fails_on_error(tmp_path: Path) -> None:
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="1" skipped="0">
    <testcase classname="test_foo" name="test_err"><error message="collection error"/></testcase>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="1 test error"):
        parse_and_validate_junit(xml_file)


def test_validate_junit_fails_on_skipped_by_default(tmp_path: Path) -> None:
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="1" failures="0" errors="0" skipped="1">
    <testcase classname="test_foo" name="test_skip"><skipped/></testcase>
  </testsuite>
</testsuites>
"""
    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="1 skipped test"):
        parse_and_validate_junit(xml_file)

    # When explicitly allowed:
    summary = parse_and_validate_junit(xml_file, allow_skipped=True)
    assert summary["skipped"] == 1


def test_validate_junit_accepts_only_exact_platform_skip_set(tmp_path: Path) -> None:
    allowed = next(iter(platform_skips("linux")))
    module, test_name = allowed.split("::")
    classname = module.removesuffix(".py").replace("/", ".")
    xml_file = tmp_path / "platform-skips.xml"
    xml_file.write_text(
        f'<testsuite tests="1" failures="0" errors="0" skipped="1">'
        f'<testcase classname="{classname}" name="{test_name}"><skipped/></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )
    assert parse_and_validate_junit(xml_file, expected_skipped={allowed})["skipped"] == 1
    with pytest.raises(ValueError, match="platform skips differ"):
        parse_and_validate_junit(xml_file, expected_skipped=platform_skips("windows"))


@pytest.mark.parametrize(
    "skipped_capability_cases",
    [set(), *({case} for case in WINDOWS_CAPABILITY_SKIPS), WINDOWS_CAPABILITY_SKIPS],
)
def test_windows_symlink_skip_policy_accepts_available_capability(
    tmp_path: Path, skipped_capability_cases: set[str]
) -> None:
    expected = platform_skips("windows")
    observed_skips = expected - (WINDOWS_CAPABILITY_SKIPS - skipped_capability_cases)
    testcases = []
    for test in sorted(expected):
        module, test_name = test.split("::")
        classname = module.removesuffix(".py").replace("/", ".")
        skipped = (
            '<skipped message="Windows symlink privilege is unavailable"/>'
            if test in observed_skips and test in WINDOWS_CAPABILITY_SKIPS
            else "<skipped/>"
            if test in observed_skips
            else ""
        )
        testcases.append(
            f'<testcase classname="{classname}" name="{test_name}">{skipped}</testcase>'
        )
    xml_file = tmp_path / "windows-capability-skips.xml"
    xml_file.write_text(
        f'<testsuite tests="{len(testcases)}" failures="0" errors="0" skipped="{len(observed_skips)}">'
        + "".join(testcases)
        + "</testsuite>",
        encoding="utf-8",
    )
    assert parse_and_validate_junit(xml_file, expected_skipped=expected)["skipped"] == len(
        observed_skips
    )


def test_windows_platform_skip_set_respects_manual_write_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test = (
        "tests/test_mutagen_integration.py::"
        "test_real_native_conflict_resolution_flushes_and_verifies_exact_session"
    )
    monkeypatch.delenv("MUTAGEN_BINARY", raising=False)
    assert test in platform_skips("windows")

    monkeypatch.setenv("MUTAGEN_BINARY", "mutagen.exe")
    assert test in platform_skips("windows")


def test_validate_junit_fails_on_zero_tests(tmp_path: Path) -> None:
    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="0" failures="0" errors="0" skipped="0"/>
</testsuites>
"""
    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(xml_content, encoding="utf-8")

    with pytest.raises(ValueError, match="0 executed tests"):
        parse_and_validate_junit(xml_file)


def test_validate_branch_coverage_threshold(tmp_path: Path) -> None:
    # 96% branch coverage: covered=96, valid=100
    xml_passing = """<?xml version="1.0" ?>
<coverage branches-covered="96" branches-valid="100" line-rate="0.99" branch-rate="0.96"/>
"""
    pass_file = tmp_path / "cov_pass.xml"
    pass_file.write_text(xml_passing, encoding="utf-8")

    rate = validate_branch_coverage(pass_file, min_rate=0.95)
    assert rate == 0.96

    # 90% branch coverage: covered=90, valid=100
    xml_fail = """<?xml version="1.0" ?>
<coverage branches-covered="90" branches-valid="100" line-rate="0.95" branch-rate="0.90"/>
"""
    fail_file = tmp_path / "cov_fail.xml"
    fail_file.write_text(xml_fail, encoding="utf-8")

    with pytest.raises(ValueError, match="below the required threshold"):
        validate_branch_coverage(fail_file, min_rate=0.95)


def test_platform_branch_coverage_accounts_for_windows_only_race_tests() -> None:
    assert platform_branch_coverage_minimum("win32") == 0.95
    assert platform_branch_coverage_minimum("linux") == 0.948
    assert platform_branch_coverage_minimum("darwin") == 0.948


def test_actionlint_checksum_verification_success_and_tampered_fail(tmp_path: Path) -> None:
    # 1. Verification of real pinned constants
    assert ACTIONLINT_VERSION == "1.7.12"
    assert ACTIONLINT_SHA256 == "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8"

    # 2. Positive probe with matching file and hash
    probe_file = tmp_path / "sample.tar.gz"
    probe_file.write_bytes(b"trusted actionlint archive content")
    import hashlib

    real_hash = hashlib.sha256(b"trusted actionlint archive content").hexdigest()
    assert verify_sha256(probe_file, real_hash) is True

    # 3. Negative probe with tampered file
    tampered_file = tmp_path / "tampered.tar.gz"
    tampered_file.write_bytes(b"tampered content")
    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        verify_sha256(tampered_file, real_hash)


def test_run_tests_negative_probe_fails_on_pytest_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """AC-N01: when pytest returns 1, run_tests MUST exit with non-zero exit code."""
    junit_file = tmp_path / "junit.xml"
    cov_file = tmp_path / "cov.xml"

    class FakeCompletedProcess:
        returncode = 1

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: FakeCompletedProcess())

    exit_code = run_tests(
        junit_xml=junit_file,
        coverage_xml=cov_file,
        skip_coverage_check=True,
    )
    assert exit_code != 0, "run_tests must return non-zero when pytest exits non-zero"


def test_run_tests_negative_probe_fails_when_pytest_zero_but_junit_has_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """AC-N02: when pytest returns 0 but JUnit reports failures, run_tests MUST fail."""
    junit_file = tmp_path / "junit.xml"
    junit_file.write_text(
        """<testsuites><testsuite name="p" tests="1" failures="1" errors="0" skipped="0">
  <testcase classname="test_p" name="test_one"><failure message="fail">err</failure></testcase>
</testsuite></testsuites>""",
        encoding="utf-8",
    )
    cov_file = tmp_path / "cov.xml"

    class FakeCompletedProcess:
        returncode = 0

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: FakeCompletedProcess())

    exit_code = run_tests(
        junit_xml=junit_file,
        coverage_xml=cov_file,
        skip_coverage_check=True,
    )
    assert exit_code != 0, "run_tests must fail if JUnit reports failures despite pytest exitcode 0"


def test_run_tests_e2e_failing_test_fails_runner(tmp_path: Path) -> None:
    """AC-N03: real pytest execution on an injected failing test must fail run_tests."""
    failing_test = tmp_path / "test_injected_fail.py"
    failing_test.write_text("def test_injected(): assert False\n", encoding="utf-8")

    junit_file = tmp_path / "junit_fail.xml"
    cov_file = tmp_path / "cov_fail.xml"

    exit_code = run_tests(
        pytest_args=[str(failing_test)],
        junit_xml=junit_file,
        coverage_xml=cov_file,
        skip_coverage_check=True,
    )
    assert exit_code != 0, "run_tests must return non-zero when a test actually fails in pytest"


def test_run_tests_cli_invocation_negative_probe(tmp_path: Path) -> None:
    """Invoking run_tests.py as subprocess with an invalid test filter exits non-zero."""
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "ci" / "run_tests.py"
    res = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "--skip-coverage",
            "tests/test_app_import.py",
            "-k",
            "non_existent_test_filter_xyz_123456",
        ],
        capture_output=True,
        text=True,
    )
    # Pytest returns exit code 5 when no tests match the filter, which runner must preserve as non-zero failure
    assert res.returncode != 0


def test_actionlint_tar_rejects_symlink_member(tmp_path: Path) -> None:
    import tarfile

    archive = tmp_path / "unsafe.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo("actionlint")
        member.type = tarfile.SYMTYPE
        member.linkname = "../../outside"
        tar.addfile(member)

    with pytest.raises(ValueError, match="regular binary"):
        extract_verified_actionlint(archive, tmp_path / "extract")
    assert not (tmp_path / "outside").exists()


def test_actionlint_tar_extracts_only_pinned_regular_member(tmp_path: Path) -> None:
    import io
    import tarfile

    archive = tmp_path / "safe.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        member = tarfile.TarInfo("actionlint")
        payload = b"synthetic test ELF content"
        member.size = len(payload)
        tar.addfile(member, io.BytesIO(payload))

        irrelevant = tarfile.TarInfo("../unrelated")
        irrelevant.size = 6
        tar.addfile(irrelevant, io.BytesIO(b"ignore"))

    destination = extract_verified_actionlint(archive, tmp_path / "extract")
    assert destination.read_bytes() == b"synthetic test ELF content"
    assert not (tmp_path / "unrelated").exists()


def test_actionlint_download_rejects_oversize_without_replacing_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from scripts.ci import install_actionlint as installer

    archive = tmp_path / "actionlint.tar.gz"
    archive.write_bytes(b"already-verified-payload")
    monkeypatch.setattr(installer, "MAX_ACTIONLINT_ARCHIVE_BYTES", 8)
    monkeypatch.setattr(
        installer.urllib.request,
        "urlopen",
        lambda _url, timeout: io.BytesIO(b"too many bytes for this archive"),
    )

    with pytest.raises(ValueError, match="exceeds size limit"):
        installer.download_actionlint_archive(archive)

    assert archive.read_bytes() == b"already-verified-payload"
    assert not list(tmp_path.glob(".actionlint-download-*"))


def test_actionlint_download_stages_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from scripts.ci import install_actionlint as installer

    archive = tmp_path / "actionlint.tar.gz"
    monkeypatch.setattr(
        installer.urllib.request,
        "urlopen",
        lambda _url, timeout: io.BytesIO(b"test-archive"),
    )
    installer.download_actionlint_archive(archive)
    assert archive.read_bytes() == b"test-archive"
    assert not list(tmp_path.glob(".actionlint-download-*"))


def test_validate_junit_nested_suites_include_direct_parent_testcases(tmp_path: Path) -> None:
    """Nested summaries include child suites; direct parent cases count once."""
    report = tmp_path / "nested.xml"
    report.write_text(
        '<testsuites tests="3" failures="0" errors="0" skipped="0">'
        '<testsuite tests="3" failures="0" errors="0" skipped="0">'
        '<testcase name="top"/>'
        '<testsuite tests="2" failures="0" errors="0" skipped="0">'
        '<testcase name="a"/><testcase name="b"/>'
        "</testsuite></testsuite></testsuites>",
        encoding="utf-8",
    )
    result = parse_and_validate_junit(report)
    assert result["tests"] == 3
    assert result["failures"] == 0


def test_validate_junit_rejects_forged_summary_without_cases(tmp_path: Path) -> None:
    """A metadata-only success report must never certify executed tests."""
    report = tmp_path / "fabricated.xml"
    report.write_text('<testsuite tests="800" failures="0" errors="0" skipped="0"/>')
    with pytest.raises(ValueError, match="inconsistent summary"):
        parse_and_validate_junit(report)


def test_validate_junit_rejects_nested_parent_counter_mismatch(tmp_path: Path) -> None:
    report = tmp_path / "malformed-nested.xml"
    report.write_text(
        '<testsuites><testsuite tests="4" failures="0" errors="0" skipped="0">'
        '<testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase name="a"/></testsuite></testsuite></testsuites>'
    )
    with pytest.raises(ValueError, match="inconsistent summary"):
        parse_and_validate_junit(report)


def test_run_tests_uses_short_isolated_posix_temp_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Prevent platform-specific pytest temp paths from breaking Mutagen IPC."""
    import scripts.ci.run_tests as runner

    commands: list[list[str]] = []

    class FailedPytest:
        returncode = 1

    def capture_command(cmd: list[str]) -> FailedPytest:
        commands.append(cmd)
        return FailedPytest()

    original_temporary_directory = runner.tempfile.TemporaryDirectory

    def isolate_temp_dir(*, prefix: str, dir: str):
        assert dir == "/tmp"
        return original_temporary_directory(prefix=prefix, dir=tmp_path)

    monkeypatch.setattr(runner.sys, "platform", "darwin")
    monkeypatch.setattr(runner.tempfile, "TemporaryDirectory", isolate_temp_dir)
    monkeypatch.setattr(runner.subprocess, "run", capture_command)
    assert (
        runner.run_tests(
            junit_xml=tmp_path / "missing-junit.xml",
            coverage_xml=tmp_path / "missing-coverage.xml",
            skip_coverage_check=True,
        )
        == 1
    )
    assert len(commands) == 1
    basetemp = next(arg.split("=", 1)[1] for arg in commands[0] if arg.startswith("--basetemp="))
    assert Path(basetemp).parent == tmp_path
    assert Path(basetemp).name.startswith("mu-")
    assert not Path(basetemp).exists(), "Runner must clean the temporary tree after pytest"


def test_run_tests_respects_custom_pytest_basetemp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An explicitly chosen pytest basetemp must not be replaced."""
    import scripts.ci.run_tests as runner

    commands: list[list[str]] = []

    class FailedPytest:
        returncode = 1

    monkeypatch.setattr(runner.sys, "platform", "linux")
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda cmd: commands.append(cmd) or FailedPytest(),
    )
    selected = tmp_path / "my-temp"
    assert (
        runner.run_tests(
            pytest_args=[f"--basetemp={selected}"],
            junit_xml=tmp_path / "missing-junit.xml",
            coverage_xml=tmp_path / "missing-coverage.xml",
            skip_coverage_check=True,
        )
        == 1
    )
    assert [arg for arg in commands[0] if arg.startswith("--basetemp=")] == [
        f"--basetemp={selected}"
    ]


def test_windows_quarantine_race_cases_are_skipped_only_on_posix() -> None:
    cases = {
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_resume_after_quarantine]",
        "tests/test_mutagen_integration.py::test_real_paused_session_survives_windows_journaled_install[external_observer_after_quarantine]",
    }

    assert cases <= platform_skips("linux")
    assert cases <= platform_skips("darwin")
    assert cases.isdisjoint(platform_skips("windows"))


def test_windows_watcher_stdio_cases_are_skipped_only_on_posix() -> None:
    cases = {
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[True]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_duplicates_full_width_handle_without_closing_original[False]",
        "tests/test_project_watch_child.py::test_pythonw_stdio_rejects_pointer_width_invalid_handle",
    }

    assert cases <= platform_skips("linux")
    assert cases <= platform_skips("darwin")
    assert cases.isdisjoint(platform_skips("windows"))


@pytest.mark.parametrize(
    "options",
    [
        {"pytest_args": ["tests/test_app_import.py"]},
        {"skip_coverage_check": True},
        {"allow_skipped_tests": True},
        {"min_branch_coverage": 0.90},
    ],
)
def test_native_ci_refuses_incomplete_or_overridden_run_before_pytest(
    tmp_path, monkeypatch, options
):
    import scripts.ci.run_tests as runner

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(
        runner.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("must refuse before pytest")
    )
    evidence = tmp_path / "evidence.json"
    evidence.write_text('{"old": true}')
    assert (
        runner.run_tests(
            junit_xml=tmp_path / "pytest.xml", coverage_xml=tmp_path / "coverage.xml", **options
        )
        == 1
    )
    assert not evidence.exists()


@pytest.mark.parametrize(
    "variable", ["PYTEST_ADDOPTS", "COVERAGE_FILE", "COVERAGE_RCFILE", "COVERAGE_PROCESS_START"]
)
def test_native_ci_refuses_environment_options(tmp_path, monkeypatch, variable):
    import scripts.ci.run_tests as runner

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv(variable, "override")
    monkeypatch.setattr(
        runner.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("must refuse before pytest")
    )
    assert (
        runner.run_tests(junit_xml=tmp_path / "pytest.xml", coverage_xml=tmp_path / "coverage.xml")
        == 1
    )


def test_windows_platform_skip_set_includes_posix_yaml_cases() -> None:
    assert {
        "tests/test_yaml_config.py::test_yaml_fifo_load_returns_without_waiting_for_writer",
        "tests/test_yaml_config.py::test_yaml_file_loader_preserves_regular_file_symlink_support",
        "tests/test_yaml_config_editor.py::test_apply_rejects_source_mode_change_since_preview",
        "tests/test_yaml_config_editor.py::test_apply_rechecks_source_mode_at_replace_boundary",
    } <= platform_skips("windows")


def test_posix_platform_skip_sets_include_windows_only_cases() -> None:
    expected = {
        "tests/test_conflict_recovery_windows.py::test_windows_recovery_rejects_missing_authority_before_native_calls",
        "tests/test_conflict_resolver.py::test_windows_atomic_replace_requires_directory_identity_chain",
        "tests/test_conflict_resolver.py::test_windows_directory_chain_rejects_relative_path",
    }
    assert expected <= platform_skips("linux")
    assert expected <= platform_skips("darwin")
