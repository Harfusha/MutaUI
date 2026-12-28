import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from mutaui.adapters.bounded_process import CommandOutputLimitError
from mutaui.services.ssh_profiles import (
    parse_ssh_config,
    parse_ssh_options,
    resolve_ssh_options,
    test_ssh_connection,
)


def test_read_only_config_reader_handles_aliases_includes_and_wildcards(tmp_path):
    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    included = ssh_dir / "work.conf"
    included.write_text("Host build staging\n  User deploy\n", encoding="utf-8")
    config = ssh_dir / "config"
    original = "Include work.conf\nHost *.example.com\n  User wildcard\nHost devbox\n  HostName dev.example.net\n"
    config.write_text(original, encoding="utf-8")

    result = parse_ssh_config(config)

    assert result.valid
    assert [profile.alias for profile in result.profiles] == ["build", "staging", "devbox"]
    assert result.profiles[0].directives["user"] == ("deploy",)
    assert any("wildcard" in warning.lower() for warning in result.warnings)
    assert config.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("separator", [" ", "=", " = ", "= ", " ="])
def test_config_reader_accepts_openssh_keyword_value_separator(tmp_path, separator):
    included = tmp_path / "work.conf"
    included.write_text(
        f"Host{separator}build\nHostName{separator}build.example\n", encoding="utf-8"
    )
    config = tmp_path / "config"
    original = (
        f"Include{separator}work.conf\n"
        f"Host{separator}local\n"
        f"  HostName{separator}local.example\n"
        f"  User{separator}deploy\n"
        f'  IdentityFile{separator}"./fixture key=a"\n'
        f"  ProxyCommand{separator}ssh -o ProxyJump=fixture %h # comment\n"
        f"Match{separator}host other\n"
        "  User ignored\n"
        f"Host{separator}third\n"
        "  HostName third.example\n"
    )
    config.write_text(original, encoding="utf-8")
    result = parse_ssh_config(config)
    assert result.valid
    assert [profile.alias for profile in result.profiles] == ["build", "local", "third"]
    aliases = {profile.alias: profile for profile in result.profiles}
    assert aliases["build"].directives["hostname"] == ("build.example",)
    assert aliases["local"].directives["hostname"] == ("local.example",)
    assert aliases["local"].directives["user"] == ("deploy",)
    assert aliases["local"].directives["identityfile"] == ("./fixture key=a",)
    assert aliases["local"].directives["proxycommand"] == ("ssh -o ProxyJump=fixture %h",)
    assert aliases["third"].directives["hostname"] == ("third.example",)
    assert any("Match blocks are not expanded" in warning for warning in result.warnings)
    assert not any("no value" in warning for warning in result.warnings)
    assert config.read_text(encoding="utf-8") == original


def test_repeated_equals_does_not_invent_host_or_extend_previous_scope(tmp_path):
    config = tmp_path / "config"
    original = (
        "Host first\nHostName first.example\n"
        "Host == shadow\nHostName ignored.example\n"
        "Host second\nHostName second.example\n"
    )
    config.write_text(original, encoding="utf-8")
    result = parse_ssh_config(config)
    assert [profile.alias for profile in result.profiles] == ["first", "second"]
    assert result.profiles[0].directives["hostname"] == ("first.example",)
    assert result.profiles[1].directives["hostname"] == ("second.example",)
    assert any("repeated '=' separator" in warning for warning in result.warnings)
    assert config.read_text(encoding="utf-8") == original


def test_config_reader_preserves_ipv6_and_unicode_host_names(tmp_path):
    config = tmp_path / "config"
    config.write_text(
        "Host ipv6-target\n  HostName 2001:db8::5\n"
        "Host unicode-target\n  HostName münchen.example\n",
        encoding="utf-8",
    )

    result = parse_ssh_config(config)
    profiles = {profile.alias: profile for profile in result.profiles}

    assert result.valid
    assert profiles["ipv6-target"].directives["hostname"] == ("2001:db8::5",)
    assert profiles["unicode-target"].directives["hostname"] == ("münchen.example",)


def test_config_reader_rejects_invalid_utf8_and_never_rewrites_it(tmp_path):
    config = tmp_path / "config"
    config.write_bytes(b"Host devbox\nUser \xff")

    result = parse_ssh_config(config)

    assert not result.valid
    assert config.read_bytes() == b"Host devbox\nUser \xff"


def test_config_reader_bounds_memory_before_rejecting_a_large_file(tmp_path):
    import tracemalloc

    config = tmp_path / "large-config"
    with config.open("wb") as stream:
        stream.truncate(8 * 1024 * 1024)
    tracemalloc.start()
    try:
        result = parse_ssh_config(config, max_bytes=1024)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert not result.valid
    assert any("exceeds" in warning for warning in result.warnings)
    assert peak < 1024 * 1024
    assert config.stat().st_size == 8 * 1024 * 1024


def test_config_reader_rejects_non_regular_config(tmp_path):
    result = parse_ssh_config(tmp_path)
    assert not result.valid
    assert not result.profiles


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_config_reader_rejects_invalid_limits_before_opening_files(tmp_path, limit):
    with pytest.raises(ValueError, match="positive integer"):
        parse_ssh_config(tmp_path / "missing", max_bytes=limit)
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(os.name == "nt", reason="POSIX FIFO and nonblocking open")
def test_config_reader_rejects_fifo_without_waiting_for_a_writer(tmp_path, monkeypatch):
    config = tmp_path / "config"
    os.mkfifo(config)
    real_open = os.open

    def guarded_open(path, flags, *args, **kwargs):
        if path == config:
            assert flags & os.O_NONBLOCK, "SSH config must never wait for a FIFO writer"
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", guarded_open)
    parsed = parse_ssh_config(config)
    assert not parsed.valid
    assert not parsed.profiles
    assert parsed.sha256 is None
    assert any("regular file" in warning for warning in parsed.warnings)


def test_config_reader_refuses_a_concurrent_edit_instead_of_trusting_partial_options(
    tmp_path, monkeypatch
):
    from contextlib import contextmanager

    config = tmp_path / "config"
    config.write_bytes(b"Host original\nUser old\n")
    real_fdopen = os.fdopen

    @contextmanager
    def edit_while_open(fd, *args, **kwargs):
        with real_fdopen(fd, *args, **kwargs) as stream:

            class ConcurrentRead:
                def fileno(self):
                    return stream.fileno()

                def read(self, limit):
                    value = stream.read(limit)
                    with config.open("ab") as writer:
                        writer.write(b"Host changed\nUser other\n")
                    return value

            yield ConcurrentRead()

    monkeypatch.setattr(os, "fdopen", edit_while_open)
    parsed = parse_ssh_config(config)
    assert not parsed.valid
    assert not parsed.profiles
    assert parsed.sha256 is None
    assert any("changed during reading" in warning for warning in parsed.warnings)
    assert config.read_bytes().endswith(b"Host changed\nUser other\n")


def test_config_reader_preserves_explicit_absolute_include_order(tmp_path):
    included, config = tmp_path / "absolute include", tmp_path / "config"
    included.write_text("Host included\nUser deploy\n", encoding="utf-8")
    config.write_text(f'Include "{included.as_posix()}"\nHost local\n', encoding="utf-8")
    parsed = parse_ssh_config(config)
    assert parsed.valid
    assert [profile.alias for profile in parsed.profiles] == ["included", "local"]
    assert parsed.profiles[0].directives["user"] == ("deploy",)


def test_config_reader_bounds_include_enumeration(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.write_text("Include many/*\n", encoding="utf-8")
    yielded = []

    def huge_glob(_pattern):
        for index in range(100000):
            yielded.append(index)
            yield str(tmp_path / "many" / f"{index}.conf")

    monkeypatch.setattr("mutaui.services.ssh_profiles.glob.iglob", huge_glob)
    result = parse_ssh_config(config)
    assert len(yielded) <= 64
    assert result.warnings


def test_config_reader_stops_processing_includes_at_file_limit(tmp_path, monkeypatch):
    includes = tmp_path / "includes"
    includes.mkdir()
    for index in range(70):
        (includes / f"{index:02}.conf").write_text(
            f"Host alias-{index}\n  User deploy\n", encoding="utf-8"
        )
    config = tmp_path / "config"
    config.write_text("Include includes/*.conf includes/*.conf\n", encoding="utf-8")

    resolve_calls = []
    original_resolve = Path.resolve

    def counted_resolve(path, *args, **kwargs):
        resolve_calls.append(path)
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", counted_resolve)

    result = parse_ssh_config(config)

    assert len(resolve_calls) <= 64
    assert sum("include file limit reached" in warning for warning in result.warnings) == 1


def test_config_reader_reports_malformed_directives_unresolved_includes_and_size_limit(tmp_path):
    config = tmp_path / "config"
    config.write_text(
        "# leading comment\n\nInclude\nInclude absent.conf\n"
        "Host good bad/alias *.example\n"
        "  User deploy\n"
        "  UnknownOption value\n"
        '  User "unterminated\n'
        "Host\n"
        "Match exec true\n",
        encoding="utf-8",
    )

    result = parse_ssh_config(config)

    assert result.valid
    assert [profile.alias for profile in result.profiles] == ["good"]
    assert result.profiles[0].directives["user"] == ("deploy",)
    assert result.profiles[0].unsupported == ("unknownoption",)
    assert result.sha256
    assert any("unresolved" in warning.lower() for warning in result.warnings)
    assert any("malformed" in warning.lower() for warning in result.warnings)
    assert any("no value" in warning.lower() for warning in result.warnings)
    assert any("match blocks" in warning.lower() for warning in result.warnings)

    oversized = parse_ssh_config(config, max_bytes=1)
    assert not oversized.valid and any("exceeds" in warning for warning in oversized.warnings)


def test_config_reader_missing_and_recursive_include_are_safe(tmp_path):
    missing = parse_ssh_config(tmp_path / "missing")
    assert missing.valid and missing.sha256 is None and missing.warnings

    config = tmp_path / "config"
    config.write_text("Include config\nHost safe\n", encoding="utf-8")
    recursive = parse_ssh_config(config)
    assert recursive.valid and any(
        "repeated or recursive" in warning.lower() for warning in recursive.warnings
    )


def test_config_reader_stops_at_include_depth_limit(tmp_path):
    for index in range(10):
        (tmp_path / f"config-{index}").write_text(
            f"Include config-{index + 1}\n" if index < 9 else "Host deepest\n",
            encoding="utf-8",
        )

    result = parse_ssh_config(tmp_path / "config-0")

    assert result.valid
    assert any("depth limit" in warning.lower() for warning in result.warnings)


def test_ssh_option_resolution_rejects_invalid_alias_and_missing_binary(monkeypatch):
    assert not resolve_ssh_options("-oProxyCommand=bad").success
    monkeypatch.setattr("mutaui.services.ssh_profiles._find_ssh", lambda _executable=None: None)
    assert "not found" in resolve_ssh_options("safe", allow_match_exec=True).message
    assert "not found" in test_ssh_connection("safe").message


def test_ssh_option_resolution_requires_explicit_match_exec_opt_in(monkeypatch):
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles._run_ssh",
        lambda *_args, **_kwargs: pytest.fail("Resolution must be denied without opt-in"),
    )

    result = resolve_ssh_options("safe", executable="ssh")

    assert not result.success
    assert "explicit approval" in result.message.lower()


def test_connection_test_rejects_option_injection_before_binary_lookup(monkeypatch):
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles._find_ssh",
        lambda *_args: pytest.fail("Invalid alias must never start OpenSSH resolution"),
    )
    result = test_ssh_connection("-oProxyCommand=untrusted")
    assert not result.success
    assert result.message == "Invalid SSH alias."


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (subprocess.TimeoutExpired("ssh", 1), "timed out"),
        (OSError("denied"), "Could not run"),
        (CommandOutputLimitError("too large"), "output exceeded"),
    ],
)
def test_ssh_option_resolution_reports_execution_failures(monkeypatch, failure, expected):
    def fail(_argv, *, timeout):
        raise failure

    monkeypatch.setattr("mutaui.services.ssh_profiles._run_ssh", fail)
    result = resolve_ssh_options("safe", allow_match_exec=True, executable="ssh")
    assert not result.success and expected in result.message


def test_ssh_option_resolution_reports_return_code_and_success(monkeypatch):
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles._run_ssh",
        lambda _argv, *, timeout: subprocess.CompletedProcess(
            ["ssh"], 1, "hostname ignored", "bad alias"
        ),
    )
    failed = resolve_ssh_options("safe", allow_match_exec=True, executable="ssh")
    assert not failed.success and failed.stderr == "bad alias"

    monkeypatch.setattr(
        "mutaui.services.ssh_profiles._run_ssh",
        lambda _argv, *, timeout: subprocess.CompletedProcess(
            ["ssh"], 0, "hostname example.test\nidentityfile key", ""
        ),
    )
    succeeded = resolve_ssh_options("safe", allow_match_exec=True, executable="ssh")
    assert succeeded.success and succeeded.options["hostname"] == ("example.test",)


@pytest.mark.parametrize(
    ("result", "success", "host_key_error"),
    [
        (subprocess.CompletedProcess(["ssh"], 0, "connected", ""), True, False),
        (
            subprocess.CompletedProcess(["ssh"], 255, "", "Host key verification failed"),
            False,
            True,
        ),
        (subprocess.CompletedProcess(["ssh"], 255, "", "network unreachable"), False, False),
    ],
)
def test_ssh_connection_reports_success_and_host_key_failures(
    monkeypatch, result, success, host_key_error
):
    monkeypatch.setattr("mutaui.services.ssh_profiles._find_ssh", lambda _executable=None: "ssh")
    monkeypatch.setattr("mutaui.services.ssh_profiles._run_ssh", lambda _argv, *, timeout: result)

    checked = test_ssh_connection("safe")

    assert checked.success is success
    assert checked.host_key_error is host_key_error


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (subprocess.TimeoutExpired("ssh", 1), "timed out"),
        (OSError("denied"), "Could not run"),
        (CommandOutputLimitError("too large"), "output exceeded"),
    ],
)
def test_ssh_connection_reports_execution_failures(monkeypatch, failure, expected):
    monkeypatch.setattr("mutaui.services.ssh_profiles._find_ssh", lambda _executable=None: "ssh")

    def fail(_argv, *, timeout):
        raise failure

    monkeypatch.setattr("mutaui.services.ssh_profiles._run_ssh", fail)
    result = test_ssh_connection("safe")
    assert not result.success and expected in result.message
    if isinstance(failure, subprocess.TimeoutExpired):
        assert result.message == "SSH connection test timed out."


def test_ssh_g_output_preserves_effective_values_and_multiple_identity_files():
    result = parse_ssh_options(
        "hostname server.example\nuser deploy\nport 2222\n"
        "identityfile ~/.ssh/id_ed25519\nidentityfile ~/.ssh/work_key\n"
        "stricthostkeychecking yes\nuserknownhostsfile ~/.ssh/known_hosts\n"
    )

    assert result["hostname"] == "server.example"
    assert result["identityfile"] == ("~/.ssh/id_ed25519", "~/.ssh/work_key")
    assert result["stricthostkeychecking"] == ("yes",)


def test_ssh_g_uses_shell_false_and_rejects_option_injection(monkeypatch):
    calls = []

    class Completed:
        returncode = 0
        stdout = "hostname host.example\nuser adam\n"
        stderr = ""

    monkeypatch.setattr(
        "mutaui.services.ssh_profiles.shutil.which", lambda _name: "C:/OpenSSH/ssh.exe"
    )
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles.run_bounded_command",
        lambda argv, **kwargs: calls.append((argv, kwargs)) or Completed(),
    )

    result = resolve_ssh_options("devbox", allow_match_exec=True)

    assert result.success
    assert result.options["hostname"] == ("host.example",)
    assert calls[0][0] == ["C:/OpenSSH/ssh.exe", "-G", "devbox"]
    assert calls[0][1]["stdin"] == subprocess.DEVNULL
    assert calls[0][1]["max_output_bytes"] == 1024 * 1024
    assert calls[0][1]["shell"] is False
    assert calls[0][1]["timeout"] <= 10
    assert not resolve_ssh_options("--config=evil").success


def test_connection_test_keeps_strict_host_key_and_batch_mode(monkeypatch):
    calls = []

    class Completed:
        returncode = 255
        stdout = ""
        stderr = "Host key verification failed."

    monkeypatch.setattr("mutaui.services.ssh_profiles.shutil.which", lambda _name: "ssh")
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles.run_bounded_command",
        lambda argv, **kwargs: calls.append((argv, kwargs)) or Completed(),
    )

    result = test_ssh_connection("devbox")

    assert not result.success
    assert result.host_key_error
    assert len(calls) == 1
    assert calls[0][0] == [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "UpdateHostKeys=no",
        "-o", "CheckHostIP=no",
        "-o", "ControlPath=none",
        "-o", "ClearAllForwardings=yes",
        "-o", "ConnectTimeout=5",
        "-T", "devbox", "exit 0",
    ]
    assert calls[0][1]["timeout"] == 12
    assert calls[0][1]["stdin"] == subprocess.DEVNULL
    assert calls[0][1]["max_output_bytes"] == 1024 * 1024
    assert calls[0][1]["shell"] is False


@pytest.mark.parametrize(
    "stderr",
    [
        "No ED25519 host key is known for devbox and you have requested strict checking.",
        "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!\nOffending ED25519 key in known_hosts:7",
    ],
)
def test_connection_test_identifies_unknown_and_changed_host_keys(monkeypatch, stderr):
    class Completed:
        returncode = 255
        stdout = ""

    Completed.stderr = stderr
    monkeypatch.setattr("mutaui.services.ssh_profiles.shutil.which", lambda _name: "ssh")
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles.run_bounded_command", lambda *_args, **_kwargs: Completed()
    )

    result = test_ssh_connection("devbox")

    assert not result.success
    assert result.host_key_error


def test_connection_test_accepts_only_successful_strict_host_key_check(monkeypatch):
    calls = []

    class Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr("mutaui.services.ssh_profiles.shutil.which", lambda _name: "ssh")
    monkeypatch.setattr(
        "mutaui.services.ssh_profiles.run_bounded_command",
        lambda argv, **kwargs: calls.append((argv, kwargs)) or Completed(),
    )

    result = test_ssh_connection("devbox")

    assert result.success
    assert result.message == "SSH connection test succeeded with strict target host-key checking."
    assert len(calls) == 1
    assert "StrictHostKeyChecking=yes" in calls[0][0]
    assert "UpdateHostKeys=no" in calls[0][0]
    assert "CheckHostIP=no" in calls[0][0]
    assert "ControlPath=none" in calls[0][0]
    assert "ClearAllForwardings=yes" in calls[0][0]
    assert not any("StrictHostKeyChecking=no" in arg for arg in calls[0][0])


@pytest.mark.parametrize(
    ("language", "target", "ip", "helper"),
    [
        ("en", "new target connection", "secondary IP-key checks", "own effects"),
        ("cs", "nové spojení s cílem", "kontrolu klíče podle IP adresy", "vlastní účinky"),
    ],
)
def test_ssh_manager_confirmation_describes_target_only_policy(
    tmp_path, monkeypatch, language, target, ip, helper,
):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("app")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from mutaui.ui import ssh_profile_manager as manager

    config = tmp_path / "synthetic-config"
    config.write_text("Host fixture-host\n", encoding="utf-8")
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(manager, "active_language", lambda: language)
    prompts = []

    def cancel(*args):
        prompts.append(args)
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(manager.QMessageBox, "question", cancel)
    monkeypatch.setattr(
        manager, "test_ssh_connection",
        lambda *_args, **_kwargs: pytest.fail("Declined SSH test must not dispatch"),
    )
    dialog = manager.SSHProfileManagerDialog(config_path=config)
    try:
        dialog.test_selected()
        assert len(prompts) == 1
        prompt = prompts[0][2]
        assert "fixture-host" in prompt
        assert target in prompt and ip in prompt and helper in prompt
        assert "ProxyJump" in prompt and "BatchMode" in prompt
        assert prompts[0][-1] == QMessageBox.StandardButton.Cancel
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_ssh_manager_lists_aliases_without_running_ssh(tmp_path, monkeypatch):
    import os

    import pytest

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    pytest.importorskip("app")
    from PySide6.QtCore import QCoreApplication, QEvent

    ssh_dialog_module = pytest.importorskip("mutaui.ui.ssh_profile_manager")
    from PySide6.QtWidgets import QApplication

    ssh_config = tmp_path / "config"
    ssh_config.write_text("Host devbox\n  User deploy\n", encoding="utf-8")
    _qapp = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        ssh_dialog_module,
        "resolve_ssh_options",
        lambda _alias: pytest.fail("opening the manager must not run ssh -G"),
    )
    monkeypatch.setattr(
        ssh_dialog_module,
        "test_ssh_connection",
        lambda _alias: pytest.fail("opening the manager must not connect"),
    )

    dialog = ssh_dialog_module.SSHProfileManagerDialog(config_path=ssh_config)

    assert dialog.alias_input.count() == 1
    assert dialog.alias_input.currentText() == "devbox"
    assert "Read-only" in dialog.config_status.text()
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)



def test_config_digest_keeps_exact_depth_first_framing_and_excludes_invalid_reads(tmp_path):
    root, first, second, bad = (
        tmp_path / name for name in ("config", "first.conf", "second.conf", "bad.conf")
    )
    root_bytes = b"Include first.conf missing.conf bad.conf\nHost root\n User owner\n"
    first_bytes = b"Host nested\r\n User fixture\r\nInclude second.conf\r\n"
    second_bytes = b"Host leaf\n HostName example.invalid\n"
    root.write_bytes(root_bytes)
    first.write_bytes(first_bytes)
    second.write_bytes(second_bytes)
    bad.write_bytes(b"\xff\xfe")
    expected = hashlib.sha256(b"\n\0".join(
        str(path.resolve()).encode("utf-8", errors="replace") + b"\0" + raw
        for path, raw in ((root, root_bytes), (first, first_bytes), (second, second_bytes))
    )).hexdigest()

    result = parse_ssh_config(root)

    assert not result.valid
    assert result.sha256 == expected
    assert [profile.alias for profile in result.profiles] == ["nested", "leaf", "root"]
    assert any("Unresolved SSH Include" in warning for warning in result.warnings)
    assert any("Cannot safely read SSH config" in warning for warning in result.warnings)


def test_config_digest_distinguishes_empty_accepted_read_from_no_accepted_read(tmp_path):
    config = tmp_path / "config"
    assert parse_ssh_config(config).sha256 is None
    config.write_bytes(b"")
    expected = hashlib.sha256(str(config.resolve()).encode("utf-8", errors="replace") + b"\0").hexdigest()
    result = parse_ssh_config(config)
    assert result.valid and result.sha256 == expected
    config.write_bytes(b"\xff")
    result = parse_ssh_config(config)
    assert not result.valid and result.sha256 is None



def test_config_digest_never_feeds_an_aggregate_include_buffer(tmp_path, monkeypatch):
    from mutaui.services import ssh_profiles

    config = tmp_path / "config"
    names = [f"include-{index}.conf" for index in range(5)]
    config.write_text("Include " + " ".join(names) + "\n", encoding="utf-8")
    for name in names:
        (tmp_path / name).write_bytes(b"#" + b"x" * 2047)

    real_sha256 = hashlib.sha256
    chunks = []

    class RecordingDigest:
        def __init__(self, initial=b""):
            chunks.append(len(initial))
            self.digest = real_sha256(initial)

        def update(self, data):
            chunks.append(len(data))
            self.digest.update(data)

        def hexdigest(self):
            return self.digest.hexdigest()

    monkeypatch.setattr(ssh_profiles.hashlib, "sha256", RecordingDigest)
    result = parse_ssh_config(config, max_bytes=2048)

    assert result.valid and result.sha256
    assert sum(chunks) > 5 * 2048
    assert max(chunks) <= 2048, "Digest input must remain bounded to one accepted file."
