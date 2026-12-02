"""Cross-platform test runner and gatekeeper for MutaUI CI and release workflows.

Guarantees fail-fast semantics across Windows (cmd/pwsh), macOS, and Linux:
1. Executes pytest subprocess and captures exit code.
2. Validates JUnit XML report (0 failures/errors and exact platform-approved skips).
3. Validates branch coverage (>= 95% on Windows, >= 94.8% on POSIX).
4. Exits with non-zero exit code if any gate fails.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from contextlib import ExitStack
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci.coverage_policy import Metrics, Policy, load_raw, report_raw
from scripts.ci.evidence_manifest import (
    artifact_paths,
    create_evidence_manifest,
    evidence_context,
    run_identity,
)
from scripts.ci.validate_junit import parse_and_validate_junit, platform_skips


def validate_branch_coverage(coverage_xml_path: str | Path, min_rate: float = 0.95) -> float:
    path = Path(coverage_xml_path)
    if not path.is_file():
        raise FileNotFoundError(f"Coverage XML report not found at {path}")

    try:
        root = ET.parse(path).getroot()
        covered = int(root.get("branches-covered", "0"))
        total = int(root.get("branches-valid", "0"))
    except Exception as exc:
        raise ValueError(f"Failed to parse coverage XML at {path}: {exc}") from exc

    if total == 0:
        raise ValueError(f"No branch information found in coverage report at {path}")

    rate = covered / total
    print(f"Branch coverage: {covered}/{total} = {rate:.2%}")
    if rate < min_rate:
        raise ValueError(
            f"Branch coverage {rate:.2%} is below the required threshold of {min_rate:.2%}"
        )
    return rate


def platform_branch_coverage_minimum(platform: str) -> float:
    # Existing platform branch gates remain unchanged; raw union requires 95%.
    return 0.95 if platform == "win32" else 0.948


def run_tests(
    pytest_args: list[str] | None = None,
    junit_xml: Path = Path("test-results/pytest.xml"),
    coverage_xml: Path = Path("test-results/coverage.xml"),
    min_branch_coverage: float | None = None,
    skip_coverage_check: bool = False,
    allow_skipped_tests: bool = False,
) -> int:
    junit_xml.parent.mkdir(parents=True, exist_ok=True)
    # A non-writing pytest process must never reuse a previous run's reports.
    junit_xml.unlink(missing_ok=True)
    (junit_xml.parent / "evidence.json").unlink(missing_ok=True)
    in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if in_ci and (
        pytest_args or skip_coverage_check or allow_skipped_tests or min_branch_coverage is not None
    ):
        print(
            "[run_tests] CI requires the complete suite and unchanged coverage/skip gates",
            file=sys.stderr,
        )
        return 1
    # Environment-injected pytest/coverage options can select a subset, append
    # stale data or replace the authoritative configuration just like CLI args.
    if in_ci and any(
        os.environ.get(key)
        for key in (
            "PYTEST_ADDOPTS",
            "COVERAGE_PROCESS_START",
            "COVERAGE_FILE",
            "COVERAGE_RCFILE",
        )
    ):
        print(
            "[run_tests] CI does not permit environment coverage/pytest overrides", file=sys.stderr
        )
        return 1
    policy = None
    identity = None
    if not skip_coverage_check:
        try:
            paths = artifact_paths(junit_xml, coverage_xml)
            for key, path in paths.items():
                if key != "junit":
                    path.unlink(missing_ok=True)
            policy = Policy.load()
            identity = run_identity()
            preliminary_xml = junit_xml.parent / "coverage.pytest.xml"
            preliminary_xml.unlink(missing_ok=True)
            policy.write_view(
                identity["target"],
                paths["view_config"],
                data_file=paths["raw_data"],
                context=evidence_context(identity),
            )
        except Exception as exc:
            print(f"[run_tests] Coverage setup failure: {exc}", file=sys.stderr)
            return 1

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "--tb=short",
        "-rs",
        f"--junitxml={junit_xml}",
    ]

    has_explicit_path = bool(pytest_args and any(not a.startswith("-") for a in pytest_args))
    if not has_explicit_path:
        cmd.append("tests")

    if not skip_coverage_check:
        cmd.extend(
            [
                "--cov",
                "--cov-branch",
                f"--cov-config={paths['view_config']}",
                "--cov-report=term-missing:skip-covered",
                f"--cov-report=xml:{preliminary_xml}",
            ]
        )

    # Mutagen's Unix-domain daemon socket has a strict path-length limit.
    # macOS CI's default pytest temporary tree exceeds this on long test names.
    # Scope each run to a unique short path; never touch the user's daemon.
    with ExitStack() as cleanup:
        custom_basetemp = any(
            arg == "--basetemp" or arg.startswith("--basetemp=") for arg in (pytest_args or [])
        )
        if sys.platform in {"darwin", "linux"} and not custom_basetemp:
            temp_base = cleanup.enter_context(tempfile.TemporaryDirectory(prefix="mu-", dir="/tmp"))
            cmd.append(f"--basetemp={temp_base}")

        if pytest_args:
            cmd.extend(pytest_args)

        print(f"[run_tests] Executing: {' '.join(cmd)}")
        result = subprocess.run(cmd)

    if policy is not None and identity is not None:
        # Keep an honest canonical diagnostic even when pytest's platform gate
        # failed. A raw report alone is never eligible success evidence.
        try:
            data = load_raw(paths["raw_data"], policy, context=evidence_context(identity))
            report_raw(data, policy, paths["raw_report"])
            # pytest-cov can omit unimported named source modules. The reviewed
            # complete source inventory, including their zero hits, is binding.
            report_raw(data, policy, coverage_xml, target=identity["target"])
        except Exception as exc:
            print(f"[run_tests] Raw coverage diagnostic unavailable: {exc}", file=sys.stderr)

    if result.returncode != 0:
        print(f"[run_tests] Pytest failed with exit code {result.returncode}", file=sys.stderr)
        # Even on failure, inspect junit if generated to print exact counts
        if junit_xml.is_file():
            try:
                parse_and_validate_junit(
                    junit_xml,
                    allow_skipped=allow_skipped_tests,
                    expected_skipped=None if allow_skipped_tests else platform_skips(sys.platform),
                )
            except Exception as parse_err:
                print(f"[run_tests] JUnit verification detail: {parse_err}", file=sys.stderr)
        return result.returncode or 1

    # Pytest reported 0 exit code - now enforce strict gate assertions:
    try:
        parse_and_validate_junit(
            junit_xml,
            allow_skipped=allow_skipped_tests,
            expected_skipped=None if allow_skipped_tests else platform_skips(sys.platform),
        )
    except Exception as exc:
        print(f"[run_tests] Gate failure: {exc}", file=sys.stderr)
        return 1

    if not skip_coverage_check:
        try:
            threshold = (
                min_branch_coverage
                if min_branch_coverage is not None
                else platform_branch_coverage_minimum(sys.platform)
            )
            validate_branch_coverage(coverage_xml, min_rate=threshold)
            Metrics.read(coverage_xml).require(threshold)
            # Diagnostic subsets/skip overrides are useful locally, but cannot
            # create a manifest labelled as a complete native suite.
            if not pytest_args and not allow_skipped_tests and min_branch_coverage is None:
                evidence = create_evidence_manifest(
                    junit_xml,
                    coverage_xml,
                    policy=policy,
                    initial_identity=identity,
                )
                print(f"[run_tests] Verified test evidence: {evidence}")
        except Exception as exc:
            print(f"[run_tests] Coverage/evidence gate failure: {exc}", file=sys.stderr)
            return 1

    if in_ci:
        print(
            "[run_tests] Native platform quality gates PASSED; four-target union is required separately."
        )
    else:
        print("[run_tests] Local checks PASSED (not native CI certification).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MutaUI CI Test Runner and Gatekeeper.")
    parser.add_argument(
        "--junit-xml",
        type=Path,
        default=Path("test-results/pytest.xml"),
        help="Path for JUnit XML output",
    )
    parser.add_argument(
        "--coverage-xml",
        type=Path,
        default=Path("test-results/coverage.xml"),
        help="Path for coverage XML output",
    )
    parser.add_argument(
        "--min-branch-coverage",
        type=float,
        default=None,
        help="Minimum branch coverage (default: platform-specific)",
    )
    parser.add_argument(
        "--skip-coverage",
        action="store_true",
        help="Skip coverage check",
    )
    parser.add_argument(
        "--allow-skipped",
        action="store_true",
        help="Allow skipped tests in JUnit report",
    )
    parser.add_argument(
        "pytest_extra_args",
        nargs="*",
        help="Extra arguments passed directly to pytest",
    )
    args, extra_args = parser.parse_known_args(argv)
    forwarded_args = list(args.pytest_extra_args)
    if extra_args:
        if extra_args[0] == "--":
            extra_args = extra_args[1:]
        forwarded_args.extend(extra_args)

    return run_tests(
        pytest_args=forwarded_args if forwarded_args else None,
        junit_xml=args.junit_xml,
        coverage_xml=args.coverage_xml,
        min_branch_coverage=args.min_branch_coverage,
        skip_coverage_check=args.skip_coverage,
        allow_skipped_tests=args.allow_skipped,
    )


if __name__ == "__main__":
    sys.exit(main())
