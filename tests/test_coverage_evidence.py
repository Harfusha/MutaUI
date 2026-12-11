"""Real CoverageData regressions for report-only native views and raw union gates.

The tiny functions are protocol fixtures, not simulated native OS acceptance.
"""

from __future__ import annotations

import ast
import importlib.util
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest
from coverage import Coverage, CoverageData

from scripts.ci import aggregate_coverage as aggregator
from scripts.ci import evidence_manifest as evidence
from scripts.ci.coverage_policy import (
    MANIFEST,
    TARGETS,
    Metrics,
    Policy,
    function_digest,
    load_raw,
    report_raw,
    sha256,
)
from scripts.ci.validate_junit import platform_skips

COMMIT = "b" * 40
RUN_ID = "123456"
ATTEMPT = "2"


def artifact_dir(root: Path, target: str, attempt: str = ATTEMPT) -> Path:
    return root / f"mutaui-native-evidence-{target}-attempt-{attempt}"


@pytest.fixture
def coverage_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Policy:
    root = tmp_path / "checkout"
    root.mkdir()
    for key in ("COVERAGE_FILE", "COVERAGE_RCFILE", "MUTAUI_EXPECTED_SOURCE_SHA"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.setenv("GITHUB_RUN_ID", RUN_ID)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", ATTEMPT)
    monkeypatch.setattr(evidence, "verified_git_sha", lambda: COMMIT)
    monkeypatch.setattr(evidence, "working_tree_is_dirty", lambda: False)
    monkeypatch.setattr(aggregator, "verified_git_sha", lambda: COMMIT)
    monkeypatch.setattr(aggregator, "working_tree_is_dirty", lambda: False)
    (root / "pyproject.toml").write_text(
        '[tool.coverage.run]\nbranch = true\nsource = ["sample"]\n'
        "[tool.coverage.report]\nfail_under = 95\nexclude_lines = []\n",
        encoding="utf-8",
    )
    (root / "uv.lock").write_text("fixture lock\n", encoding="utf-8")
    source = (
        "def common(flag):\n    if flag:\n        return 1\n    return 2\n\n"
        "def windows(flag):  # mutaui-native-body: test.windows\n"
        "    if flag:\n        return 3\n    return 4\n\n"
        "def linux(flag):  # mutaui-native-body: test.linux\n"
        "    if flag:\n        return 5\n    return 6\n\n"
        "def macos(flag):  # mutaui-native-body: test.macos\n"
        "    if flag:\n        return 7\n    return 8\n"
    )
    (root / "sample.py").write_text(source, encoding="utf-8")
    bodies = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name != "common":
            bodies.append(
                {
                    "id": f"test.{node.name}",
                    "path": "sample.py",
                    "qualname": node.name,
                    "platforms": [
                        {"windows": "win32", "linux": "linux", "macos": "darwin"}[node.name]
                    ],
                    "ast_sha256": function_digest(node),
                    "reason": "Isolated report-policy fixture.",
                }
            )
    (root / MANIFEST).parent.mkdir(parents=True)
    (root / MANIFEST).write_text(json.dumps({"schema": 1, "bodies": bodies}), encoding="utf-8")
    return Policy.load(root)


def _junit(path: Path, native_platform: str) -> None:
    skipped = platform_skips(native_platform)
    root = ET.Element(
        "testsuite",
        tests=str(len(skipped) + 1),
        failures="0",
        errors="0",
        skipped=str(len(skipped)),
    )
    ET.SubElement(root, "testcase", classname="tests.test_sample", name="test_complete")
    for node_id in sorted(skipped):
        module, name = node_id.split("::", 1)
        case = ET.SubElement(
            root, "testcase", classname=module.removesuffix(".py").replace("/", "."), name=name
        )
        ET.SubElement(case, "skipped")
    ET.ElementTree(root).write(path, encoding="utf-8")


def make_bundle(
    policy: Policy,
    directory: Path,
    target: str,
    monkeypatch: pytest.MonkeyPatch,
    exercise: Callable[[dict[str, Any], str], None] | None = None,
) -> dict[str, Any]:
    directory.mkdir(parents=True)
    monkeypatch.setenv("MUTAUI_COVERAGE_TARGET", target)
    monkeypatch.setattr(evidence, "runtime_target", lambda: target)
    identity = evidence.run_identity()
    raw_path = directory / "coverage-data.sqlite"
    config = directory / "coverage.platform.toml"
    policy.write_view(
        target, config, data_file=raw_path, context=evidence.evidence_context(identity)
    )
    # Keep the hosting suite's cwd/coverage relative-path base unchanged. These
    # fixture modules live outside the real checkout; remap their actual arcs
    # into their own one-file source inventory after collection.
    collector = Coverage(config_file=str(config), source=[str(policy.root)])
    collector.start()
    try:
        fixture_path = policy.root / "sample.py"
        spec = importlib.util.spec_from_file_location("sample", fixture_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load coverage fixture: {fixture_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        namespace = module.__dict__
        native = {"win32": "windows", "linux": "linux", "darwin": "macos"}[TARGETS[target][0]]
        if exercise is not None:
            exercise(namespace, native)
        else:
            for flag in (False, True):
                namespace["common"](flag)
                namespace[native](flag)
    finally:
        collector.stop()
    collector.save()
    normalized = CoverageData(no_disk=True)
    normalized.update(
        collector.get_data(),
        map_path=lambda name: Path(name).resolve().relative_to(policy.root).as_posix(),
    )
    stored = CoverageData(basename=str(raw_path))
    stored.erase()
    stored.update(normalized)
    stored.write()
    _junit(directory / "pytest.xml", TARGETS[target][0])
    data = load_raw(raw_path, policy, context=evidence.evidence_context(identity))
    report_raw(data, policy, directory / "coverage.xml", target=target)
    evidence.create_evidence_manifest(
        directory / "pytest.xml", directory / "coverage.xml", policy=policy
    )
    return json.loads((directory / "evidence.json").read_text())


@pytest.fixture
def native_bundles(
    coverage_project: Policy, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Policy, Path]:
    root = tmp_path / "artifacts"
    for target in TARGETS:
        make_bundle(coverage_project, artifact_dir(root, target), target, monkeypatch)
    return coverage_project, root


def verify(policy: Policy, directory: Path) -> tuple[dict[str, Any], dict[str, Path]]:
    return evidence.validate_evidence_bundle(
        directory,
        expected_commit=COMMIT,
        expected_run_id=RUN_ID,
        expected_run_attempt=ATTEMPT,
        policy=policy,
    )


def mutate_manifest(directory: Path, change: Any) -> None:
    path = directory / "evidence.json"
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_foreign_view_never_removes_raw_native_arcs(coverage_project, tmp_path, monkeypatch):
    fixture_namespace: dict[str, Any] = {}

    def exercise(namespace: dict[str, Any], native: str) -> None:
        fixture_namespace.update(namespace)
        for flag in (False, True):
            namespace["common"](flag)
            namespace[native](flag)

    manifest = make_bundle(
        coverage_project,
        tmp_path / "linux",
        "linux-x64",
        monkeypatch,
        exercise=exercise,
    )
    assert (
        Path(fixture_namespace["__file__"]).resolve()
        == (coverage_project.root / "sample.py").resolve()
    )
    platform_metrics = manifest["platform_metrics"]
    raw_metrics = manifest["raw_metrics"]
    assert platform_metrics["branches_covered"] == platform_metrics["branches_valid"] == 4
    assert raw_metrics["branches_covered"] == 4
    assert raw_metrics["branches_valid"] == 8
    assert manifest["excluded_native_ids"] == ["test.macos", "test.windows"]
    verify(coverage_project, tmp_path / "linux")


def test_native_target_keeps_its_own_body_measured(coverage_project, tmp_path, monkeypatch):
    windows = make_bundle(coverage_project, tmp_path / "windows", "windows-x64", monkeypatch)
    assert "test.windows" not in windows["excluded_native_ids"]
    assert windows["platform_metrics"]["branches_valid"] == 4
    assert "pragma: no cover" not in (coverage_project.root / "sample.py").read_text()


def test_four_target_gate_unions_actual_arcs_and_keeps_every_native_body(native_bundles, tmp_path):
    policy, root = native_bundles
    result = aggregator.aggregate(
        root,
        tmp_path / "aggregate",
        expected_commit=COMMIT,
        expected_run_id=RUN_ID,
        expected_run_attempt=ATTEMPT,
        policy=policy,
    )
    manifest = json.loads(result.read_text())
    assert manifest["branch"] == manifest["combined"] == 1.0
    assert manifest["metrics"]["branches_valid"] == 8
    assert manifest["added_native_exclusions"] == []
    assert set(manifest["targets"]) == set(TARGETS)
    data = CoverageData(basename=str(result.parent / "coverage-data.sqlite"))
    data.read()
    assert len(data.measured_contexts()) == 4


def test_four_target_gate_uses_latest_complete_bundle_per_target_across_attempts(
    native_bundles, tmp_path, monkeypatch
):
    policy, root = native_bundles
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")
    make_bundle(policy, artifact_dir(root, "windows-x64", "3"), "windows-x64", monkeypatch)

    result = aggregator.aggregate(
        root,
        tmp_path / "aggregate",
        expected_commit=COMMIT,
        expected_run_id=RUN_ID,
        expected_run_attempt="3",
        policy=policy,
    )

    manifest = json.loads(result.read_text())
    assert manifest["ci_run_attempts"] == {
        "linux-x64": "2",
        "macos-arm64": "2",
        "macos-x64": "2",
        "windows-x64": "3",
    }
    assert manifest["targets"]["windows-x64"]["ci_run_attempt"] == "3"


def test_four_target_gate_rejects_artifact_from_future_attempt(
    native_bundles, tmp_path, monkeypatch
):
    policy, root = native_bundles
    make_bundle(policy, artifact_dir(root, "windows-x64", "3"), "windows-x64", monkeypatch)
    with pytest.raises(ValueError, match="future CI run attempt"):
        aggregator.aggregate(
            root,
            tmp_path / "aggregate",
            expected_commit=COMMIT,
            expected_run_id=RUN_ID,
            expected_run_attempt=ATTEMPT,
            policy=policy,
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema", 2),
        ("schema", True),
        ("commit", "a" * 40),
        ("ci_run_id", "999"),
        ("ci_run_attempt", "1"),
        ("scope", "local-observation"),
        ("working_tree_dirty", True),
        ("machine", "arm64"),
        ("branch", False),
        ("relative_files", False),
        ("suite", "pytest:subset"),
        ("coverage_version", "0.0.0"),
        ("python_implementation", "OtherPython"),
        ("python_version", "3.13.0"),
        ("excluded_native_ids", []),
        ("sources", {}),
        ("inputs", {}),
        ("gates", {"combined": 0.94, "branch": 0.94}),
        ("context", "foreign-run"),
    ],
)
def test_evidence_rejects_identity_or_policy_substitution(
    coverage_project, tmp_path, monkeypatch, key, value
):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    mutate_manifest(directory, lambda data: data.__setitem__(key, value))
    with pytest.raises(ValueError):
        verify(coverage_project, directory)


@pytest.mark.parametrize(
    "artifact",
    [
        "pytest.xml",
        "coverage.xml",
        "coverage.raw.xml",
        "coverage-data.sqlite",
        "coverage.platform.toml",
    ],
)
def test_any_artifact_corruption_fails_closed(coverage_project, tmp_path, monkeypatch, artifact):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    with (directory / artifact).open("ab") as stream:
        stream.write(b"corrupt")
    with pytest.raises(ValueError, match="digest mismatch"):
        verify(coverage_project, directory)


def test_rehashed_fabricated_report_is_recomputed_from_arcs(
    coverage_project, tmp_path, monkeypatch
):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    path = directory / "coverage.raw.xml"
    tree = ET.parse(path)
    tree.getroot().set("branches-covered", "8")
    tree.write(path)

    def tamper(data):
        data["artifacts"]["raw_report"]["sha256"] = sha256(path)
        data["raw_metrics"]["branches_covered"] = 8

    mutate_manifest(directory, tamper)
    with pytest.raises(ValueError, match="measured raw arcs"):
        verify(coverage_project, directory)


def test_rehashed_line_only_database_cannot_supply_native_evidence(
    coverage_project, tmp_path, monkeypatch
):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    path = directory / "coverage-data.sqlite"
    data = CoverageData(basename=str(path))
    data.erase()
    data.add_lines({"sample.py": [1, 2]})
    data.write()
    mutate_manifest(
        directory,
        lambda manifest: manifest["artifacts"]["raw_data"].__setitem__("sha256", sha256(path)),
    )
    with pytest.raises(ValueError, match="branch arcs"):
        verify(coverage_project, directory)


def test_missing_target_deletes_stale_aggregate_success(native_bundles, tmp_path):
    policy, root = native_bundles
    artifact_dir(root, "macos-arm64").joinpath("evidence.json").unlink()
    output = tmp_path / "aggregate"
    output.mkdir()
    success = output / "aggregate-evidence.json"
    success.write_text('{"passed": true}')
    with pytest.raises(ValueError, match="target set is incomplete"):
        aggregator.aggregate(
            root,
            output,
            expected_commit=COMMIT,
            expected_run_id=RUN_ID,
            expected_run_attempt=ATTEMPT,
            policy=policy,
        )
    assert not success.exists()


def test_native_artifact_name_cannot_replace_missing_architecture(native_bundles, tmp_path):
    import shutil

    policy, root = native_bundles
    shutil.rmtree(artifact_dir(root, "macos-arm64"))
    shutil.copytree(artifact_dir(root, "macos-x64"), artifact_dir(root, "macos-arm64"))
    with pytest.raises(ValueError, match="artifact name and target disagree"):
        aggregator.aggregate(
            root,
            tmp_path / "out",
            expected_commit=COMMIT,
            expected_run_id=RUN_ID,
            expected_run_attempt=ATTEMPT,
            policy=policy,
        )


def test_missing_attempt_never_verifies(coverage_project, tmp_path, monkeypatch):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    with pytest.raises(ValueError, match="exact complete native"):
        evidence.validate_evidence_bundle(
            directory,
            expected_commit=COMMIT,
            expected_run_id=RUN_ID,
            expected_run_attempt="",
            policy=coverage_project,
        )


def test_native_identity_rejects_target_architecture_lie(monkeypatch):
    monkeypatch.setattr(evidence, "verified_git_sha", lambda: COMMIT)
    monkeypatch.setattr(evidence, "working_tree_is_dirty", lambda: False)
    monkeypatch.setattr(evidence, "runtime_target", lambda: "linux-x64")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_SHA", COMMIT)
    monkeypatch.delenv("MUTAUI_EXPECTED_SOURCE_SHA", raising=False)
    monkeypatch.setenv("GITHUB_RUN_ID", RUN_ID)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", ATTEMPT)
    monkeypatch.setenv("MUTAUI_COVERAGE_TARGET", "windows-x64")
    with pytest.raises(ValueError, match="native runtime"):
        evidence.run_identity()


def test_ci_evidence_rejects_tampered_junit_and_wrong_run(coverage_project, tmp_path, monkeypatch):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    verify(coverage_project, directory)
    with pytest.raises(ValueError, match="exact complete native"):
        evidence.validate_evidence_bundle(
            directory,
            expected_commit=COMMIT,
            expected_run_id="99999",
            expected_run_attempt=ATTEMPT,
            policy=coverage_project,
        )
    (directory / "pytest.xml").write_text('<testsuite tests="999"/>')
    with pytest.raises(ValueError, match="digest mismatch"):
        verify(coverage_project, directory)


def test_local_evidence_records_dirty_checkout(coverage_project, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setattr(evidence, "working_tree_is_dirty", lambda: True)
    manifest = make_bundle(coverage_project, tmp_path / "local", "linux-x64", monkeypatch)
    assert manifest["schema"] == 3
    assert manifest["working_tree_dirty"] is True
    assert manifest["scope"] == "local-observation"
    with pytest.raises(ValueError, match="exact complete native"):
        verify(coverage_project, tmp_path / "local")


@pytest.mark.parametrize(
    "alteration",
    [
        "body",
        "missing-marker",
        "string-marker",
        "duplicate-marker",
        "class-marker",
        "unknown-marker",
    ],
)
def test_marker_validation_refuses_unreviewed_or_non_function_exclusions(
    coverage_project, alteration
):
    path = coverage_project.root / "sample.py"
    source = path.read_text()
    if alteration == "body":
        source = source.replace("return 3", "return 300")
    elif alteration == "missing-marker":
        source = source.replace("  # mutaui-native-body: test.windows", "")
    elif alteration == "string-marker":
        source += '\nmessage = "# mutaui-native-body: test.windows"\n'
    elif alteration == "duplicate-marker":
        source += "\ndef second():  # mutaui-native-body: test.windows\n    return 7\n"
    elif alteration == "class-marker":
        source = source.replace("def windows(flag):", "class Windows:")
    else:
        source = source.replace("test.windows", "test.unreviewed")
    path.write_text(source)
    with pytest.raises(ValueError, match="Native|native"):
        Policy.load(coverage_project.root)


@pytest.mark.parametrize(
    "field,value",
    [
        ("path", "../outside.py"),
        ("path", "unmeasured.py"),
        ("qualname", "common"),
        ("platforms", []),
        ("platforms", ["win32", "win32"]),
    ],
)
def test_manifest_cannot_expand_the_reviewed_body(coverage_project, field, value):
    path = coverage_project.root / MANIFEST
    data = json.loads(path.read_text())
    data["bodies"][0][field] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        Policy.load(coverage_project.root)


@pytest.mark.parametrize(
    "override",
    [
        'omit = ["sample.py"]',
        'include = ["nothing.py"]',
        'contexts = ["different-context"]',
        'exclude_also = ["mutaui-native-body:"]',
    ],
)
def test_canonical_configuration_cannot_hide_code(coverage_project, override):
    path = coverage_project.root / "pyproject.toml"
    path.write_text(path.read_text() + override + "\n")
    with pytest.raises(ValueError):
        Policy.load(coverage_project.root)


def test_rehashed_derived_config_cannot_weaken_thresholds(coverage_project, tmp_path, monkeypatch):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    path = directory / "coverage.platform.toml"
    path.write_text(path.read_text().replace("fail_under = 95", "fail_under = 1"))
    mutate_manifest(
        directory, lambda data: data["artifacts"]["view_config"].__setitem__("sha256", sha256(path))
    )
    with pytest.raises(ValueError, match="reviewed policy"):
        verify(coverage_project, directory)


def test_real_manifest_is_explicit_and_canonical_configuration_has_no_native_exclusions():
    policy = Policy.load(Path(__file__).resolve().parents[1])
    assert len(policy.bodies) == 26
    windows = {body["id"] for body in policy.bodies if body["platforms"] == ["win32"]}
    linux = {
        "linux.conflict_recovery_journal.journal_directory",
        "linux.conflict_resolver.linux_link_open_file",
        "linux.conflict_resolver.linux_restore_quarantined",
    }
    posix = {
        "posix.conflict_resolver.open_posix_directory_chain",
        "posix.conflict_resolver.posix_rename_no_replace",
    }
    assert len(windows) == 21
    assert "win32.conflict_resolver.windows_set_security_descriptor" in windows
    assert "win32.win32_stdio.write_standard_handle" in windows
    assert set(policy.excluded_ids("windows-x64")) == linux | posix
    assert windows.isdisjoint(policy.excluded_ids("windows-x64"))
    assert set(policy.excluded_ids("linux-x64")) == windows
    assert (linux | posix).isdisjoint(policy.excluded_ids("linux-x64"))
    for target in ("macos-arm64", "macos-x64"):
        assert set(policy.excluded_ids(target)) == windows | linux
        assert posix.isdisjoint(policy.excluded_ids(target))
    measured_common = {
        "write_launch_output",
        "_LaunchArgumentParser.print_help",
        "_LaunchArgumentParser.error",
        "_read_windows_record_content",
        "_inspect_windows_records",
        "install_paused_windows_plan",
        "_preserve_proposal_security",
        "journaled_windows_quarantine_install",
        "restore_windows_journaled_original",
        "_valid_record",
        "_read_posix_entry",
        "_inspect_posix_records",
        "journaled_posix_quarantine_install",
        "restore_journaled_original",
        "_file_evidence_posix",
        "_posix_extended_attributes",
        "_posix_quarantine_install",
        "_posix_file_digest",
        "_file_evidence",
        "_atomic_replace",
    }
    assert measured_common.isdisjoint(body["qualname"] for body in policy.bodies)
    assert policy.config["report"]["fail_under"] == 95


def test_unimported_named_source_still_counts_in_both_authoritative_reports(
    coverage_project, tmp_path, monkeypatch
):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    config = coverage_project.root / "pyproject.toml"
    config.write_text(
        config.read_text().replace('source = ["sample"]', 'source = ["sample", "unimported_entry"]')
    )
    omitted = coverage_project.root / "unimported_entry.py"
    omitted.write_text("def entry(flag):\n    if flag:\n        return 1\n    return 0\n")
    policy = Policy.load(coverage_project.root)
    data = load_raw(directory / "coverage-data.sqlite", policy)
    assert "unimported_entry.py" not in data.measured_files()
    original_bytes = (directory / "coverage-data.sqlite").read_bytes()
    for target, expected_branches in (("linux-x64", 6), (None, 10)):
        output = tmp_path / f"complete-{target}.xml"
        metrics = report_raw(data, policy, output, target=target)
        assert metrics.branches_valid == expected_branches
        assert metrics.branches_covered == 4
        unimported_class = next(
            item
            for item in ET.parse(output).iter("class")
            if (item.get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1]
            == "unimported_entry.py"
        )
        assert all(line.get("hits") == "0" for line in unimported_class.iter("line"))
    assert (directory / "coverage-data.sqlite").read_bytes() == original_bytes


@pytest.mark.parametrize(
    "filename", ["../outside.py", "/tmp/outside.py", "C:/outside.py", "unknown.py"]
)
def test_raw_dataset_cannot_name_unmeasured_or_outside_sources(
    coverage_project, tmp_path, filename
):
    path = tmp_path / "bad.sqlite"
    data = CoverageData(basename=str(path))
    data.add_arcs({filename: [(-1, 1), (1, -1)]})
    data.write()
    with pytest.raises(ValueError):
        load_raw(path, coverage_project)


def test_rehashed_foreign_raw_context_is_rejected(coverage_project, tmp_path, monkeypatch):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    path = directory / "coverage-data.sqlite"
    data = CoverageData(basename=str(path))
    data.read()
    data.set_context("foreign/previous-run")
    data.add_arcs({"sample.py": [(-1, 1), (1, -1)]})
    data.write()
    mutate_manifest(
        directory,
        lambda manifest: manifest["artifacts"]["raw_data"].__setitem__("sha256", sha256(path)),
    )
    with pytest.raises(ValueError, match="context"):
        verify(coverage_project, directory)


def test_rehashed_junit_with_failure_cannot_certify_native_success(
    coverage_project, tmp_path, monkeypatch
):
    directory = tmp_path / "bundle"
    make_bundle(coverage_project, directory, "linux-x64", monkeypatch)
    path = directory / "pytest.xml"
    tree = ET.parse(path)
    tree.getroot().set("failures", "1")
    ET.SubElement(tree.getroot().find("testcase"), "failure", message="failed")
    tree.write(path)
    mutate_manifest(
        directory,
        lambda manifest: manifest["artifacts"]["junit"].__setitem__("sha256", sha256(path)),
    )
    with pytest.raises(ValueError, match="failure"):
        verify(coverage_project, directory)


def test_raw_union_enforces_95_branch_even_when_all_platform_gates_pass(
    coverage_project, tmp_path, monkeypatch
):
    source_path = coverage_project.root / "sample.py"
    source = source_path.read_text()
    original = next(
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "linux"
    )
    lines = source.splitlines(keepends=True)
    replacement = ["def linux(flags):  # mutaui-native-body: test.linux\n", "    total = 0\n"]
    for number in range(500):
        replacement.extend([f"    if {number} in flags:\n", "        total += 1\n"])
    replacement.append("    return total\n")
    lines[original.lineno - 1 : original.end_lineno] = replacement
    source_path.write_text("".join(lines))
    native = next(
        node
        for node in ast.parse(source_path.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "linux"
    )
    manifest_path = coverage_project.root / MANIFEST
    manifest = json.loads(manifest_path.read_text())
    next(body for body in manifest["bodies"] if body["qualname"] == "linux")["ast_sha256"] = (
        function_digest(native)
    )
    manifest_path.write_text(json.dumps(manifest))
    policy = Policy.load(coverage_project.root)

    def exercise(namespace, name):
        namespace["common"](False)
        namespace["common"](True)
        if name == "linux":
            namespace[name](set(range(500)))
            namespace[name](set(range(52)))
        else:
            namespace[name](False)
            namespace[name](True)

    bundles = tmp_path / "native"
    for target in TARGETS:
        make_bundle(policy, artifact_dir(bundles, target), target, monkeypatch, exercise)
    output = tmp_path / "aggregate"
    with pytest.raises(ValueError, match="Coverage gates unmet.*branches"):
        aggregator.aggregate(
            bundles,
            output,
            expected_commit=COMMIT,
            expected_run_id=RUN_ID,
            expected_run_attempt=ATTEMPT,
            policy=policy,
        )
    assert not (output / "aggregate-evidence.json").exists()
    metrics = Metrics.read(output / "coverage.xml")
    assert metrics.combined >= 0.95
    assert 0.948 <= metrics.branch < 0.95


def test_combined_gate_and_fractional_boundaries_are_not_rounded_away():
    Metrics(950, 1000, 950, 1000).require(0.95)
    Metrics(1000, 1000, 948, 1000).require(0.948)
    with pytest.raises(ValueError, match="combined"):
        Metrics(949, 1000, 950, 1000).require(0.95)
    with pytest.raises(ValueError, match="branches"):
        Metrics(1000, 1000, 949, 1000).require(0.95)
