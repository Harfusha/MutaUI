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
    workflow = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "Build Windows installer acceptance candidate" in workflow
    assert "Select genuine previous Windows installer" in workflow
    assert "Verify Windows install, upgrade, rollback and uninstall" in workflow
    assert "Rollback installer run failed" in workflow
    assert "Get-FileHash -Algorithm SHA256" in workflow
    assert "Installed candidate version mismatch" in workflow
    assert "Rollback version mismatch" in workflow


def test_only_release_schedules_the_macos_runners() -> None:
    ci = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    release = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "os: [windows-latest, ubuntu-24.04]" in ci
    assert "macos-15" not in ci
    assert "macos-15-intel" not in ci
    assert "macos-15" in release
    assert "macos-15-intel" in release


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


def test_release_workflow_uploads_sha_bound_test_evidence() -> None:
    release = Path(".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "Run isolated test suite" in release
    assert "Generate exact-commit release test evidence" in release
    assert "mutaui-release-test-evidence-${{ matrix.os }}" in release
    assert "test-results/evidence.json" in release
    assert "test-results/acceptance.md" in release


def test_each_powershell_crash_recovery_process_stops_on_failure() -> None:
    guard = "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"
    for path in (".github/workflows/release.yml", ".github/workflows/windows-build.yml"):
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "python scripts/run_crash_recovery_self_test.py --executable" in line:
                assert lines[index + 1].strip() == guard
