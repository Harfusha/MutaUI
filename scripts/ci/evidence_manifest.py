"""Fail-closed provenance for one complete native CI coverage bundle (schema 3)."""

from __future__ import annotations

import datetime
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import coverage

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci.coverage_policy import (
    ROOT,
    TARGETS,
    Metrics,
    Policy,
    branch_minimum,
    load_raw,
    read_regular,
    report_raw,
    runtime_target,
    sha256,
)
from scripts.ci.validate_junit import parse_and_validate_junit, platform_skips

SCHEMA_VERSION = 3
ARTIFACT_NAMES = {
    "raw_data": "coverage-data.sqlite",
    "raw_report": "coverage.raw.xml",
    "view_config": "coverage.platform.toml",
}


def file_sha256(path: Path) -> str:
    return sha256(path)


def verified_git_sha() -> str:
    git_binary = shutil.which("git")
    if not git_binary:
        raise FileNotFoundError("Git executable required for verified provenance")
    return subprocess.check_output(
        [git_binary, "rev-parse", "HEAD"],
        text=True,
        stderr=subprocess.DEVNULL,
        timeout=10,
    ).strip()


def working_tree_is_dirty() -> bool:
    git_binary = shutil.which("git")
    if not git_binary:
        raise FileNotFoundError("Git executable required for verified provenance")
    return bool(
        subprocess.check_output(
            [git_binary, "status", "--porcelain", "--untracked-files=all"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).strip()
    )


def run_identity() -> dict[str, Any]:
    commit, dirty = verified_git_sha(), working_tree_is_dirty()
    in_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "0")
    target = runtime_target()
    if in_ci:
        expected = os.environ.get("MUTAUI_EXPECTED_SOURCE_SHA") or os.environ.get("GITHUB_SHA")
        if not expected or commit != expected:
            raise ValueError("CI checkout does not match the expected source SHA")
        if dirty:
            raise ValueError("CI checkout is dirty")
        if not re.fullmatch(r"[1-9][0-9]*", run_id) or not re.fullmatch(r"[1-9][0-9]*", attempt):
            raise ValueError("CI run ID and run attempt are required for evidence provenance")
        if os.environ.get("MUTAUI_COVERAGE_TARGET") != target:
            raise ValueError("CI coverage target does not match the native runtime/architecture")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Evidence requires an exact Git commit SHA")
    return {
        "commit": commit,
        "working_tree_dirty": dirty,
        "ci_run_id": run_id,
        "ci_run_attempt": attempt,
        "target": target,
        "platform": TARGETS[target][0],
        "machine": TARGETS[target][1],
        "scope": "ci-native-complete" if in_ci else "local-observation",
        "python_implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "coverage_version": coverage.__version__,
    }


def evidence_context(identity: dict[str, Any]) -> str:
    return "mutaui/" + "/".join(
        identity[key]
        for key in (
            "target",
            "commit",
            "ci_run_id",
            "ci_run_attempt",
        )
    )


def artifact_paths(junit_path: Path, coverage_path: Path) -> dict[str, Path]:
    if junit_path.parent.resolve() != coverage_path.parent.resolve():
        raise ValueError("JUnit and coverage artifacts must share one evidence directory")
    paths = {"junit": junit_path, "platform_report": coverage_path}
    paths.update({key: junit_path.parent / name for key, name in ARTIFACT_NAMES.items()})
    if len({p.name for p in paths.values()}) != len(paths):
        raise ValueError("Evidence artifact names must be distinct")
    return paths


def atomic_json(path: Path, value: dict[str, Any]) -> None:
    staging = path.with_suffix(".json.tmp")
    try:
        staging.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def create_evidence_manifest(
    junit_path: Path,
    coverage_path: Path,
    *,
    policy: Policy | None = None,
    initial_identity: dict[str, Any] | None = None,
) -> Path:
    """Write evidence only after native identity, fresh raw arcs and gates agree."""
    identity = run_identity()
    if initial_identity is not None and identity != initial_identity:
        raise ValueError("Checkout or runtime identity changed during the test run")
    current_policy = Policy.load(policy.root if policy else ROOT)
    if policy and (
        policy.inputs != current_policy.inputs or policy.sources != current_policy.sources
    ):
        raise ValueError("Measured source or coverage policy changed during the test run")
    policy = current_policy
    paths = artifact_paths(junit_path, coverage_path)
    context = evidence_context(identity)
    policy.verify_view(identity["target"], paths["view_config"], context=context)
    data = load_raw(paths["raw_data"], policy, context=context)
    junit = parse_and_validate_junit(
        junit_path, expected_skipped=platform_skips(identity["platform"])
    )
    metrics = Metrics.read(coverage_path)
    metrics.require(branch_minimum(identity["target"]))
    raw_metrics = report_raw(data, policy, paths["raw_report"])
    # A stale or fabricated XML must not certify different raw coverage.
    with tempfile.TemporaryDirectory(prefix="mu-evidence-") as temporary:
        observed = report_raw(
            data, policy, Path(temporary) / "platform.xml", target=identity["target"]
        )
    if observed != metrics:
        raise ValueError("Platform coverage XML does not match raw arc data")
    manifest = {
        "schema": SCHEMA_VERSION,
        **identity,
        "created_utc": datetime.datetime.now(datetime.UTC).isoformat(),
        "context": context,
        "branch": True,
        "relative_files": True,
        "suite": "pytest:tests:full",
        "inputs": policy.inputs,
        "sources": policy.sources,
        "excluded_native_ids": policy.excluded_ids(identity["target"]),
        "gates": {"combined": 0.95, "branch": branch_minimum(identity["target"])},
        "junit": junit,
        "platform_metrics": asdict(metrics),
        "raw_metrics": asdict(raw_metrics),
        "artifacts": {
            key: {"name": path.name, "sha256": sha256(path)} for key, path in paths.items()
        },
    }
    path = junit_path.parent / "evidence.json"
    atomic_json(path, manifest)
    return path


def validate_evidence_bundle(
    directory: Path,
    *,
    expected_commit: str,
    expected_run_id: str,
    expected_run_attempt: str,
    policy: Policy,
    recompute: bool = True,
) -> tuple[dict[str, Any], dict[str, Path]]:
    """Validate current-schema native evidence; no legacy or local success path."""
    manifest = json.loads(read_regular(directory / "evidence.json", limit=2 * 1024 * 1024))
    fields = {
        "schema",
        "commit",
        "working_tree_dirty",
        "ci_run_id",
        "ci_run_attempt",
        "target",
        "platform",
        "machine",
        "scope",
        "python_implementation",
        "python_version",
        "coverage_version",
        "created_utc",
        "context",
        "branch",
        "relative_files",
        "suite",
        "inputs",
        "sources",
        "excluded_native_ids",
        "gates",
        "junit",
        "platform_metrics",
        "raw_metrics",
        "artifacts",
    }
    if (
        not isinstance(manifest, dict)
        or set(manifest) != fields
        or type(manifest["schema"]) is not int
        or manifest["schema"] != SCHEMA_VERSION
    ):
        raise ValueError("Unsupported or incomplete native evidence schema")
    if (
        not re.fullmatch(r"[0-9a-f]{40}", expected_commit)
        or not re.fullmatch(r"[1-9][0-9]*", expected_run_id)
        or not re.fullmatch(r"[1-9][0-9]*", expected_run_attempt)
        or manifest["commit"] != expected_commit
        or manifest["ci_run_id"] != expected_run_id
        or manifest["ci_run_attempt"] != expected_run_attempt
        or manifest["working_tree_dirty"] is not False
        or manifest["scope"] != "ci-native-complete"
        or manifest["suite"] != "pytest:tests:full"
    ):
        raise ValueError("Evidence is not from this exact complete native CI attempt")
    target = manifest["target"]
    if target not in TARGETS or (manifest["platform"], manifest["machine"]) != TARGETS[target]:
        raise ValueError("Evidence native target and platform/architecture disagree")
    if (
        manifest["coverage_version"] != coverage.__version__
        or manifest["python_implementation"] != platform.python_implementation()
        or not re.fullmatch(r"3\.12\.[0-9]+", manifest["python_version"])
        or manifest["branch"] is not True
        or manifest["relative_files"] is not True
        or manifest["inputs"] != policy.inputs
        or manifest["sources"] != policy.sources
        or manifest["excluded_native_ids"] != policy.excluded_ids(target)
        or manifest["gates"] != {"combined": 0.95, "branch": branch_minimum(target)}
        or manifest["context"] != evidence_context(manifest)
    ):
        raise ValueError("Evidence source, runtime or coverage policy differs from this checkout")
    artifacts = manifest["artifacts"]
    if not isinstance(artifacts, dict) or set(artifacts) != {
        "junit",
        "platform_report",
        *ARTIFACT_NAMES,
    }:
        raise ValueError("Evidence artifact set is incomplete")
    paths: dict[str, Path] = {}
    for key, entry in artifacts.items():
        if (
            not isinstance(entry, dict)
            or set(entry) != {"name", "sha256"}
            or not isinstance(entry["name"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", entry["name"])
            or (key in ARTIFACT_NAMES and entry["name"] != ARTIFACT_NAMES[key])
        ):
            raise ValueError("Invalid evidence artifact name or fields")
        path = directory / entry["name"]
        if entry["sha256"] != sha256(path):
            raise ValueError(f"Evidence artifact digest mismatch: {key}")
        paths[key] = path
    if len(set(paths.values())) != len(paths):
        raise ValueError("Evidence artifacts alias one another")
    policy.verify_view(target, paths["view_config"], context=manifest["context"])
    data = load_raw(paths["raw_data"], policy, context=manifest["context"])
    junit = parse_and_validate_junit(
        paths["junit"], expected_skipped=platform_skips(manifest["platform"])
    )
    metrics, raw_metrics = Metrics.read(paths["platform_report"]), Metrics.read(paths["raw_report"])
    metrics.require(branch_minimum(target))
    if (
        manifest["junit"] != junit
        or manifest["platform_metrics"] != asdict(metrics)
        or manifest["raw_metrics"] != asdict(raw_metrics)
    ):
        raise ValueError("Evidence counters do not match their artifacts")
    if recompute:
        with tempfile.TemporaryDirectory(prefix="mu-verify-") as temporary:
            observed = report_raw(data, policy, Path(temporary) / "platform.xml", target=target)
            raw_observed = report_raw(data, policy, Path(temporary) / "raw.xml")
        if observed != metrics or raw_observed != raw_metrics:
            raise ValueError("Coverage report counters do not match measured raw arcs")
    return manifest, paths


def verify_evidence_manifest(
    junit_path: Path,
    coverage_path: Path,
    *,
    expected_commit: str,
    expected_run_id: str,
    expected_run_attempt: str = "",
) -> bool:
    """Boolean report boundary; absent identity/artifacts always fail verification."""
    try:
        _, paths = validate_evidence_bundle(
            junit_path.parent,
            expected_commit=expected_commit,
            expected_run_id=expected_run_id,
            expected_run_attempt=expected_run_attempt,
            policy=Policy.load(),
        )
        return paths["junit"] == junit_path and paths["platform_report"] == coverage_path
    except (ValueError, OSError, TypeError, KeyError, coverage.CoverageException):
        return False
