"""Installer identity requires actual PE metadata, never legacy GUI stdout."""

import io
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.ci import verify_windows_version as verifier


def _metadata(version="9.7.0"):
    parts = [int(part) for part in version.split(".")] + [0]
    result = {field: version for field in verifier.VERSION_FIELDS}
    for kind in ("File", "Product"):
        result.update(
            {kind + suffix: value for suffix, value in zip(verifier.PARTS, parts, strict=True)}
        )
    return result


@pytest.mark.parametrize("version", ["9.6.0", "9.7.0"])
def test_both_resource_versions_must_match_the_selected_release(version):
    verifier.validate_pe_version(_metadata(version), version)


@pytest.mark.parametrize("field", [*verifier.VERSION_FIELDS, *verifier.NUMERIC_FIELDS])
def test_missing_pe_version_field_is_never_accepted(field):
    metadata = _metadata()
    del metadata[field]
    with pytest.raises(ValueError, match="exactly"):
        verifier.validate_pe_version(metadata, "9.7.0")


@pytest.mark.parametrize("field", [*verifier.VERSION_FIELDS, *verifier.NUMERIC_FIELDS])
def test_tampered_resource_string_or_fixed_numeric_part_is_rejected(field):
    metadata = _metadata()
    metadata[field] = "9.6.0" if field in verifier.VERSION_FIELDS else metadata[field] + 1
    with pytest.raises(ValueError, match=field):
        verifier.validate_pe_version(metadata, "9.7.0")


@pytest.mark.parametrize("value", [True, "9", 9.0, None])
def test_numeric_pe_parts_require_actual_integers(value):
    metadata = _metadata()
    metadata["FileMajorPart"] = value
    with pytest.raises(ValueError, match="FileMajorPart"):
        verifier.validate_pe_version(metadata, "9.7.0")


@pytest.mark.parametrize("value", [None, [], {**_metadata(), "unexpected": "9.7.0"}])
def test_unknown_or_nonmapping_pe_metadata_is_rejected(value):
    with pytest.raises(ValueError, match="exactly"):
        verifier.validate_pe_version(value, "9.7.0")


@pytest.mark.parametrize("version", ["v9.7.0", "9.7", "09.7.0", "9.7.0.0", "65536.0.0"])
def test_expected_version_must_fit_the_exact_stable_pe_format(version):
    with pytest.raises(ValueError, match="Expected version"):
        verifier.validate_pe_version(_metadata(), version)


def _outputs(version="9.7.0"):
    return {
        "--version": (0, version.encode() + b"\n", b""),
        "--help": (0, b"usage: mutagen-control --help --version --self-test\n", b""),
        verifier.INVALID_OPTION: (
            2,
            b"",
            b"usage: mutagen-control\nunrecognized arguments: "
            + verifier.INVALID_OPTION.encode()
            + b"\n",
        ),
    }


@pytest.mark.parametrize("terminator", [b"\n", b"\r\n"])
def test_current_candidate_routes_request_captured_handles_and_bounded_processes(
    monkeypatch, terminator
):
    executable = Path("Program Files") / "Mutagen Control" / "MutagenControl.exe"
    calls = []
    outputs = _outputs()
    outputs["--version"] = (0, b"9.7.0" + terminator, b"")

    def run(argv, **kwargs):
        assert argv[0] == str(executable)
        assert kwargs == {
            "stdin": subprocess.DEVNULL,
            "capture_output": True,
            "timeout": verifier.CLI_TIMEOUT_SECONDS,
            "check": False,
        }
        calls.append(argv[1])
        return subprocess.CompletedProcess(argv, *outputs[argv[1]])

    monkeypatch.setattr(verifier.subprocess, "run", run)
    verifier.verify_candidate_cli(executable, "9.7.0")
    assert calls == ["--version", "--help", verifier.INVALID_OPTION]


@pytest.mark.parametrize(
    ("option", "result"),
    [
        ("--version", (3, b"9.7.0\n", b"")),
        ("--version", (0, b"9.6.0\n", b"")),
        ("--version", (0, b"9.7.0\n\n", b"")),
        ("--version", (0, b"9.7.0\r\n\r\n", b"")),
        ("--version", (0, b"9.7.0\n\r\n", b"")),
        ("--version", (0, b"9.7.0\r\n\n", b"")),
        ("--version", (0, b"9.7.0\r", b"")),
        ("--version", (0, b"9.7.0 \n", b"")),
        ("--version", (0, b" 9.7.0\r\n", b"")),
        ("--version", (0, b"9.7.0\n", b"unexpected diagnostic")),
        ("--help", (0, b"", b"")),
        ("--help", (0, b"usage: --help --version\n", b"")),
        ("--help", (0, b"usage: --help --version --self-test", b"")),
        (verifier.INVALID_OPTION, (0, b"", b"usage: accepted invalid argument")),
        (verifier.INVALID_OPTION, (2, b"unexpected stdout", b"usage:")),
        (verifier.INVALID_OPTION, (2, b"", b"not an argument diagnostic")),
    ],
)
def test_candidate_cli_cannot_pass_on_missing_output_or_wrong_exit_status(
    monkeypatch, option, result
):
    outputs = _outputs()
    outputs[option] = result
    monkeypatch.setattr(
        verifier.subprocess,
        "run",
        lambda argv, **kwargs: subprocess.CompletedProcess(argv, *outputs[argv[1]]),
    )
    with pytest.raises(ValueError, match="Candidate"):
        verifier.verify_candidate_cli(Path("MutagenControl.exe"), "9.7.0")


def test_historical_pe_verification_never_launches_the_old_executable(monkeypatch, capsys):
    monkeypatch.setattr(verifier.sys, "stdin", io.StringIO(json.dumps(_metadata("9.6.0"))))
    monkeypatch.setattr(
        verifier.subprocess, "run", lambda *a, **k: pytest.fail("historical binary was launched")
    )
    assert verifier.main(["--expected-version", "9.6.0"]) == 0
    assert "9.6.0" in capsys.readouterr().out


@pytest.mark.parametrize("payload", ["{", "{}", "x" * (verifier.MAX_METADATA_CHARACTERS + 1)])
def test_bad_pe_metadata_fails_before_candidate_execution(monkeypatch, capsys, payload):
    monkeypatch.setattr(verifier.sys, "stdin", io.StringIO(payload))
    monkeypatch.setattr(
        verifier.subprocess, "run", lambda *a, **k: pytest.fail("unverified candidate was launched")
    )
    assert (
        verifier.main(
            ["--expected-version", "9.7.0", "--candidate-executable", "MutagenControl.exe"]
        )
        == 1
    )
    assert "[verify_windows_version]" in capsys.readouterr().err


@pytest.mark.parametrize(
    "failure", [OSError("missing executable"), subprocess.TimeoutExpired("exe", 30)]
)
def test_candidate_launch_or_timeout_failure_cannot_be_reported_as_verified(
    monkeypatch, capsys, failure
):
    monkeypatch.setattr(verifier.sys, "stdin", io.StringIO(json.dumps(_metadata())))

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(verifier.subprocess, "run", fail)
    assert (
        verifier.main(
            ["--expected-version", "9.7.0", "--candidate-executable", "MutagenControl.exe"]
        )
        == 1
    )
    assert "[verify_windows_version]" in capsys.readouterr().err


def test_ci_verifies_installed_pe_identity_and_release_embeds_version_in_both_binaries():
    ci = yaml.safe_load(Path(".github/workflows/ci.yml").read_text())["jobs"]["checks"]["steps"]
    builds = [step for step in ci if "-m PyInstaller" in step.get("run", "")]
    assert len(builds) == 2
    for step in builds:
        assert ("--version-file assets/version_info.txt" in step["run"]) == (
            step["if"] == "runner.os == 'Windows'"
        )
    install = next(
        step["run"] for step in ci if step.get("name", "").startswith("Verify Windows install")
    )
    identity = [line for line in install.splitlines() if "verify-windows-version.ps1" in line]
    assert len(identity) == 3
    assert ["-RequireCli" in line for line in identity] == [False, True, False]
    assert all("BASELINE_RELEASE_TAG" in identity[index] for index in (0, 2))
    assert "MUTAUI_VERSION" in identity[1]
    assert "& $installedExe --version" not in install
    assert install.count("./scripts/run-self-test.ps1") == 3
    assert install.count("Confirm-InstallerProfile") == 5

    release = yaml.safe_load(Path(".github/workflows/release.yml").read_text())["jobs"]["build"][
        "steps"
    ]
    windows = [
        step["run"] for step in release
        if step.get("if") == "runner.os == 'Windows'" and "-m PyInstaller" in step.get("run", "")
    ]
    assert len(windows) == 2
    assert all("--version-file assets/version_info.txt" in run for run in windows)
    assert any("--onefile" in run for run in windows)
    assert any("--onedir" in run for run in windows)
    installer = next(step for step in release if step.get("name") == "Build Windows installer")
    assert '/DMyAppVersion=$version' in installer["run"]
    assert "$env:VERSION.TrimStart('v')" in installer["run"]


def test_powershell_collector_reads_all_fields_from_the_actual_installed_pe():
    script = Path("scripts/ci/verify-windows-version.ps1").read_text()
    assert "Get-Item -LiteralPath $Executable" in script
    assert "[System.Diagnostics.FileVersionInfo]::GetVersionInfo($file.FullName)" in script
    for field in (*verifier.VERSION_FIELDS, *verifier.NUMERIC_FIELDS):
        assert f"{field} = $info.{field}" in script
    assert "$LASTEXITCODE -ne 0" in script
