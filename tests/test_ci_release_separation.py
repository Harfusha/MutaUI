"""PR CI must not contain code-signing credentials or unreachable release steps."""

from pathlib import Path


def test_pull_request_workflow_does_not_request_release_secrets() -> None:
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "contents: read" in workflow
    assert "cancel-in-progress: true" in workflow
    assert "github.event.pull_request.number || github.ref" in workflow
    assert "id-token: write" not in workflow
    assert "attestations: write" not in workflow
    assert "APPLE_CERTIFICATE_BASE64" not in workflow
    assert "APPLE_NOTARY_KEY_BASE64" not in workflow
    assert "WINDOWS_SIGNING_CERT" not in workflow
    assert "notarytool" not in workflow
    assert "refs/tags/" not in workflow


def test_pull_request_ci_exercises_windows_installer_rollback() -> None:
    import yaml

    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "Build Windows installer acceptance candidate" in workflow
    assert "Select genuine previous Windows installer" in workflow
    assert "Verify Windows install, upgrade, rollback and uninstall" in workflow
    assert "Rollback installer run failed" in workflow
    assert "Get-FileHash -Algorithm SHA256" in workflow
    steps = yaml.safe_load(workflow)["jobs"]["checks"]["steps"]
    installer = next(
        step
        for step in steps
        if step.get("name") == "Verify Windows install, upgrade, rollback and uninstall"
    )
    assert installer["if"] == "runner.os == 'Windows'"
    commands = installer["run"]
    verifier = "./scripts/ci/verify-windows-version.ps1 -Executable $installedExe -ExpectedVersion "
    candidate = verifier + "$env:MUTAUI_VERSION -RequireCli"
    baseline = verifier + "($env:BASELINE_RELEASE_TAG.TrimStart('v'))"
    assert commands.count(baseline) == 2
    uninstall = commands.index("$uninstaller =")
    assert commands.index(candidate) < commands.index("-Label 'Installed-Candidate'") < uninstall
    rollback = commands.rindex(baseline)
    assert uninstall < rollback < commands.index("-Label 'Rolled-Back-Baseline'")
    for section in (commands[commands.index(candidate) : uninstall], commands[rollback:]):
        assert "./scripts/run-self-test.ps1" in section
        assert "Confirm-InstallerProfile" in section
    assert "Rollback removed user data." in commands[uninstall:rollback]


def test_master_push_uploads_verified_windows_acceptance_installer_and_checksum() -> None:
    import yaml

    workflow = yaml.safe_load(Path(".github/workflows/ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["checks"]["steps"]
    checksum_name = "Checksum Windows installer acceptance candidate"
    upload_name = "Upload Windows installer acceptance candidate"
    checksum_index = next(i for i, step in enumerate(steps) if step.get("name") == checksum_name)
    upload_index = next(i for i, step in enumerate(steps) if step.get("name") == upload_name)
    verify_index = next(
        i
        for i, step in enumerate(steps)
        if step.get("name") == "Verify Windows install, upgrade, rollback and uninstall"
    )
    sbom_index = next(
        i for i, step in enumerate(steps) if step.get("name") == "Upload Windows SBOM"
    )
    checksum, upload = steps[checksum_index], steps[upload_index]
    master_push = (
        "runner.os == 'Windows' && github.event_name == 'push' && github.ref == 'refs/heads/master'"
    )
    assert checksum["if"] == master_push
    assert upload["if"] == master_push
    assert verify_index < checksum_index < upload_index < sbom_index
    assert upload_index == checksum_index + 1

    checksum_command = checksum["run"]
    assert "Get-FileHash -Algorithm SHA256" in checksum_command
    assert "dist/MutagenControl-$env:MUTAUI_VERSION-windows-x64-setup.exe" in checksum_command
    assert "dist/SHA256SUMS.txt" in checksum_command

    assert upload["uses"] == "actions/upload-artifact@v7"
    settings = upload["with"]
    assert settings["name"] == "mutaui-windows-installer-${{ github.run_attempt }}"
    assert settings["path"].splitlines() == [
        "dist/MutagenControl-${{ env.MUTAUI_VERSION }}-windows-x64-setup.exe",
        "dist/SHA256SUMS.txt",
    ]
    assert settings["if-no-files-found"] == "error"
    assert settings["compression-level"] == 0
    assert settings["retention-days"] == 7


def test_pull_requests_and_releases_validate_every_supported_platform() -> None:
    ci = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    release = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    matrix = "os: [windows-latest, ubuntu-24.04, macos-15, macos-15-intel]"
    assert matrix in ci
    assert matrix in release


def test_release_workflow_publishes_without_signing_or_provenance() -> None:
    release = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "APPLE_CERTIFICATE_BASE64" not in release
    assert "APPLE_NOTARY_KEY_BASE64" not in release
    assert "WINDOWS_SIGNING_CERT_BASE64" not in release
    assert "notarytool" not in release
    assert "codesign" not in release
    assert "signtool" not in release
    assert "Get-AuthenticodeSignature" not in release
    assert "id-token: write" not in release
    assert "attestations: write" not in release
    assert "attestations: read" not in release
    assert "actions/attest" not in release
    assert "gh attestation verify" not in release
    assert "Upload release package" in release


def test_release_build_and_publish_are_bound_to_the_same_tag_commit() -> None:
    import yaml

    jobs = yaml.safe_load(Path(".github/workflows/release.yml").read_text())["jobs"]
    assert jobs["resolve"]["outputs"]["sha"] == "${{ steps.release_source.outputs.sha }}"
    assert jobs["build"]["needs"] == "resolve"
    assert set(jobs["publish"]["needs"]) == {"resolve", "build"}
    for name in ("build", "publish"):
        checkout = next(
            s for s in jobs[name]["steps"] if s.get("uses", "").startswith("actions/checkout@")
        )
        assert checkout["with"]["ref"] == "${{ needs.resolve.outputs.sha }}"
    steps = jobs["publish"]["steps"]
    verify = next(
        s for s in steps if s.get("name") == "Verify release tag still targets the packaged commit"
    )
    assert verify["env"]["SOURCE_SHA"] == "${{ needs.resolve.outputs.sha }}"
    assert '^{commit}")" = "$SOURCE_SHA"' in verify["run"]
    publish = next(s for s in steps if "gh release create" in s.get("run", ""))
    assert steps.index(verify) < steps.index(publish)
    assert "--verify-tag" in publish["run"]


def test_each_powershell_crash_recovery_process_stops_on_failure() -> None:
    guard = "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"
    for path in (".github/workflows/release.yml", ".github/workflows/windows-build.yml"):
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "python scripts/run_crash_recovery_self_test.py --executable" in line:
                assert lines[index + 1].strip() == guard


def test_ci_uploads_raw_arcs_and_binds_aggregation_to_run_and_target() -> None:
    import yaml

    document = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())
    jobs = document["jobs"]
    native = jobs["checks"]
    assert {row["coverage-target"] for row in native["strategy"]["matrix"]["include"]} == {
        "windows-x64",
        "linux-x64",
        "macos-arm64",
        "macos-x64",
    }
    assert native["env"]["MUTAUI_COVERAGE_TARGET"] == "${{ matrix.coverage-target }}"
    uploads = [
        step
        for step in native["steps"]
        if "evidence.json" in str(step.get("with", {}).get("path", ""))
    ]
    assert len(uploads) == 1
    uploaded = uploads[0]["with"]
    assert "test-results/coverage-data.sqlite" in uploaded["path"]
    assert "test-results/coverage.raw.xml" in uploaded["path"]
    assert "test-results/coverage.platform.toml" in uploaded["path"]
    assert "${{ github.run_attempt }}" in uploaded["name"]
    assert "${{ matrix.coverage-target }}" in uploaded["name"]
    aggregate = jobs["coverage-union"]
    download = next(
        step
        for step in aggregate["steps"]
        if step.get("uses", "").startswith("actions/download-artifact@")
    )
    assert download["with"]["path"] == "test-results/native-inputs"
    assert download["with"]["merge-multiple"] is False
    assert download["with"]["pattern"] == "mutaui-native-evidence-*-attempt-*"
    assert any("aggregate_coverage.py" in step.get("run", "") for step in aggregate["steps"])
    assert aggregate["needs"] == "checks"
