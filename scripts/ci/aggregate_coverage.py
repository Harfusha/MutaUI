"""Union four same-run native arc datasets and enforce canonical 95/95."""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from coverage import CoverageData

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.ci.coverage_policy import TARGETS, Policy, load_raw, report_raw, safe_relative, sha256
from scripts.ci.evidence_manifest import (
    atomic_json,
    validate_evidence_bundle,
    verified_git_sha,
    working_tree_is_dirty,
)


def aggregate(
    artifact_root: Path,
    output: Path,
    *,
    expected_commit: str,
    expected_run_id: str,
    expected_run_attempt: str,
    policy: Policy | None = None,
) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    evidence_path = output / "aggregate-evidence.json"
    evidence_path.unlink(missing_ok=True)
    if verified_git_sha() != expected_commit or working_tree_is_dirty():
        raise ValueError("Aggregate checkout must be clean and match the exact native source SHA")
    policy = policy or Policy.load()
    if not re.fullmatch(r"[1-9][0-9]*", expected_run_attempt):
        raise ValueError("Expected current CI run attempt is invalid")
    bundles = sorted(artifact_root.glob("*/evidence.json"))
    if not bundles or len(list(artifact_root.rglob("evidence.json"))) != len(bundles):
        raise ValueError("Native evidence must be stored as direct artifact children")
    verified: dict[str, tuple[dict[str, Any], dict[str, Path]]] = {}
    seen_attempts: set[tuple[str, str]] = set()
    artifact_name = re.compile(
        r"mutaui-native-evidence-(windows-x64|linux-x64|macos-arm64|macos-x64)-attempt-([1-9][0-9]*)"
    )
    for path in bundles:
        if path.parent.is_symlink():
            raise ValueError("Native artifact directory may not be a symlink")
        match = artifact_name.fullmatch(path.parent.name)
        if match is None:
            raise ValueError("Native evidence artifact name is invalid")
        named_target, attempt = match.groups()
        if int(attempt) > int(expected_run_attempt):
            raise ValueError("Native evidence is from a future CI run attempt")
        manifest, paths = validate_evidence_bundle(
            path.parent,
            expected_commit=expected_commit,
            expected_run_id=expected_run_id,
            expected_run_attempt=attempt,
            policy=policy,
        )
        target = manifest["target"]
        if target != named_target:
            raise ValueError("Native evidence artifact name and target disagree")
        attempt_key = (target, attempt)
        if attempt_key in seen_attempts:
            raise ValueError(
                f"Duplicate native coverage target attempt: {target} attempt {attempt}"
            )
        seen_attempts.add(attempt_key)
        previous = verified.get(target)
        if previous is None or int(attempt) > int(previous[0]["ci_run_attempt"]):
            verified[target] = (manifest, paths)
    if set(verified) != set(TARGETS):
        raise ValueError("Native target set is incomplete")
    raw_path = output / "coverage-data.sqlite"
    data = CoverageData(basename=str(raw_path))
    data.erase()
    inputs = {}
    for target, (manifest, paths) in sorted(verified.items()):
        native_data = load_raw(paths["raw_data"], policy, context=manifest["context"])
        data.update(native_data, map_path=safe_relative)
        inputs[target] = {
            "ci_run_attempt": manifest["ci_run_attempt"],
            "evidence_sha256": sha256(paths["junit"].parent / "evidence.json"),
            "raw_data_sha256": sha256(paths["raw_data"]),
        }
    data.touch_files(list(policy.sources))
    data.write()
    report_path = output / "coverage.xml"
    metrics = report_raw(data, policy, report_path)
    # This is the canonical view: no native-body exclusion is added, even when
    # the report is generated on Linux. Actual line/arc unions decide the gate.
    metrics.require(0.95)
    if verified_git_sha() != expected_commit or working_tree_is_dirty():
        raise ValueError("Aggregate checkout changed during verification")
    atomic_json(
        evidence_path,
        {
            "schema": 2,
            "scope": "four-native-targets-canonical",
            "commit": expected_commit,
            "ci_run_id": expected_run_id,
            "ci_run_attempt": expected_run_attempt,
            "ci_run_attempts": {
                target: manifest["ci_run_attempt"]
                for target, (manifest, _) in sorted(verified.items())
            },
            "created_utc": datetime.datetime.now(datetime.UTC).isoformat(),
            "targets": inputs,
            "policy_inputs": policy.inputs,
            "sources": policy.sources,
            "added_native_exclusions": [],
            "gates": {"combined": 0.95, "branch": 0.95},
            "metrics": asdict(metrics),
            "combined": metrics.combined,
            "branch": metrics.branch,
            "raw_data_sha256": sha256(raw_path),
            "coverage_sha256": sha256(report_path),
        },
    )
    return evidence_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact_root", type=Path)
    parser.add_argument("--output", type=Path, default=Path("test-results/aggregate"))
    parser.add_argument(
        "--commit",
        default=os.environ.get("MUTAUI_EXPECTED_SOURCE_SHA") or os.environ.get("GITHUB_SHA", ""),
    )
    parser.add_argument("--run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--run-attempt", default=os.environ.get("GITHUB_RUN_ATTEMPT", ""))
    args = parser.parse_args(argv)
    try:
        evidence = aggregate(
            args.artifact_root,
            args.output,
            expected_commit=args.commit,
            expected_run_id=args.run_id,
            expected_run_attempt=args.run_attempt,
        )
    except Exception as exc:
        print(f"[aggregate_coverage] Gate failure: {exc}", file=sys.stderr)
        return 1
    print(f"[aggregate_coverage] Canonical four-target 95/95 gate PASSED: {evidence}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
