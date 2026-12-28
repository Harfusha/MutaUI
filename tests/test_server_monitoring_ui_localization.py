"""Localization coverage for endpoint and monitoring status messages."""

from __future__ import annotations

import os
import sqlite3
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

import app as app_module
from mutaui.services.alert_engine import AlertEngine
from mutaui.ui import ssh_profile_manager
from mutaui.ui.controllers import monitoring_controller
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, set_active_language


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "Export Monitoring"), ("cs", "Exportovat monitorování")],
)
def test_monitoring_csv_export_title_is_localized(monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    titles = []
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda _parent, title, *_args: (titles.append(title) or "", "CSV"),
    )

    monitoring_controller.MonitoringMixin.export_metrics(SimpleNamespace(demo=False))

    assert titles == [expected]


class _TextRecorder:
    value = ""

    def setText(self, value: str) -> None:
        self.value = value


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "Processes: 4"), ("cs", "Procesy: 4")],
)
def test_monitoring_process_count_label_is_localized(monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    target = SimpleNamespace(
        demo=True,
        alert_runtime_label=_TextRecorder(),
    )

    monitoring_controller.MonitoringMixin.apply_resource_metrics(
        target,
        {
            "cpu": 12.5,
            "memory": 1024,
            "processes": 4,
            "read_rate": 0,
            "write_rate": 0,
            "gui_cpu": 0,
            "gui_memory": 0,
        },
    )

    assert target.alert_runtime_label.value.endswith(expected)


@pytest.mark.parametrize(
    ("language", "expected", "banner_expected", "trigger_prefix"),
    [
        (
            "en",
            "Mutagen CPU: 85.0 % (limit 50.0 %)",
            "At trigger: Mutagen CPU: 85.0 % (limit 50.0 %)",
            "At trigger: ",
        ),
        (
            "cs",
            "Procesor Mutagen: 85.0 % (mezní hodnota 50.0 %)",
            "Při spuštění alarmu: Procesor Mutagen: 85.0 % (mezní hodnota 50.0 %)",
            "Při spuštění alarmu: ",
        ),
    ],
)
def test_resource_alert_banner_and_tray_localize_text_keep_exact_values(
    monkeypatch, language, expected, banner_expected, trigger_prefix
):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    notifications = []
    logs = []
    target = SimpleNamespace(
        demo=False,
        ui_language=language,
        conf={
            "cpu_alert_on": True,
            "cpu_alert_limit": 50,
            "alert_hold": 0,
            "alerts": True,
        },
        alert_engine=AlertEngine(),
        alert_runtime_label=_TextRecorder(),
        tray=SimpleNamespace(
            isVisible=lambda: True,
            showMessage=lambda *args: notifications.append(args),
        ),
        add_log=logs.append,
    )

    def apply(cpu):
        monitoring_controller.MonitoringMixin.apply_resource_metrics(
            target,
            {
                "cpu": cpu,
                "memory": 524_288_000,
                "processes": 5,
                "read_rate": 0,
                "write_rate": 0,
                "gui_cpu": 0,
                "gui_memory": 0,
            },
        )

    apply(85.0)

    assert target.active_resource_alert == "Mutagen CPU: 85.0 % (limit 50.0 %)"
    assert banner_expected in target.alert_runtime_label.value
    assert notifications[0][1] == expected
    assert len(notifications) == len(logs) == 1

    apply(90.0)

    assert target.active_resource_alert == "Mutagen CPU: 85.0 % (limit 50.0 %)"
    assert banner_expected in target.alert_runtime_label.value
    assert len(notifications) == len(logs) == 1

    target.conf["cpu_alert_limit"] = 40
    apply(90.0)

    assert banner_expected in target.alert_runtime_label.value
    assert "CPU: 90.0 %" in target.alert_runtime_label.value
    assert len(notifications) == len(logs) == 1

    apply(30.0)

    assert target.active_resource_alert is None
    assert "⚠️" not in target.alert_runtime_label.value
    assert len(notifications) == len(logs) == 1

    apply(90.0)

    assert target.active_resource_alert == "Mutagen CPU: 90.0 % (limit 40.0 %)"
    assert (
        f"{trigger_prefix}{expected.split('85.0 %', 1)[0]}90.0 %"
        in target.alert_runtime_label.value
    )
    assert len(notifications) == len(logs) == 2


@pytest.fixture
def monitoring_window(tmp_path, monkeypatch, qapp):
    original_language = active_language()
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "config"))
    window = app_module.MainWindow(demo=True)
    monitoring_index = next(
        index for index, route in enumerate(PAGE_ROUTES) if route.route_id == "monitoring"
    )
    window.set_page(monitoring_index)
    yield window
    window.timer.stop()
    window.metric_timer.stop()
    window.tail_timer.stop()
    window._allow_exit = True
    window.close()
    window.history.close()
    set_active_language(original_language)


def test_active_resource_alert_banner_updates_when_language_changes(monitoring_window):
    window = monitoring_window
    window.apply_ui_language("en")
    window.demo = False
    window.conf.update(cpu_alert_on=True, cpu_alert_limit=50, alert_hold=0, alerts=False)
    window.alert_engine = AlertEngine()
    window.apply_resource_metrics(
        {
            "cpu": 85.0,
            "memory": 524_288_000,
            "processes": 5,
            "read_rate": 0,
            "write_rate": 0,
            "gui_cpu": 0,
            "gui_memory": 0,
        }
    )
    assert "(limit 50.0 %)" in window.alert_runtime_label.text()

    window.apply_ui_language("cs")

    assert "(mezní hodnota 50.0 %)" in window.alert_runtime_label.text()
    assert "85.0 %" in window.alert_runtime_label.text()


@pytest.mark.parametrize(
    ("demo", "language", "expected"),
    [
        (True, "en", "Demo values are illustrative placeholders, not measurements"),
        (True, "cs", "Demo hodnoty jsou pouze ilustrativní ukázka"),
        (False, "en", "CPU/RAM values cover all local Mutagen processes."),
        (False, "cs", "Hodnoty CPU/RAM zahrnují všechny místní procesy Mutagenu."),
    ],
)
def test_alert_scope_note_matches_demo_mode_and_language(
    monitoring_window, demo, language, expected
):
    window = monitoring_window
    window.demo = demo
    window.apply_ui_language(language)

    page = window.alerts_page()

    assert expected in window.alert_scope_note.text()
    marker = "illustrative" if language == "en" else "ilustrativní"
    assert (marker in window.alert_scope_note.text().lower()) is demo
    page.deleteLater()


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "Could not save PNG image."), ("cs", "Obrázek PNG se nepodařilo uložit.")],
)
def test_png_export_failure_message_is_localized(qapp, tmp_path, monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    path = tmp_path / "metrics.png"
    path.write_bytes(b"previous complete image")
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: (str(path), "PNG"),
    )
    monkeypatch.setattr(monitoring_controller.QPixmap, "save", lambda *_args: False)
    body = QWidget()
    scroll = SimpleNamespace(widget=lambda: body)
    errors = []
    target = SimpleNamespace(
        history=SimpleNamespace(path=":memory:"),
        pages=SimpleNamespace(widget=lambda _index: scroll),
        report_error=errors.append,
    )

    monitoring_controller.MonitoringMixin.export_monitor_png(target)

    assert errors == [expected]
    assert path.read_bytes() == b"previous complete image"


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "CSV export failed: disk full"),
        ("cs", "Export CSV selhal: disk full"),
    ],
)
def test_csv_export_worker_error_message_is_localized(qapp, monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: ("metrics.csv", "CSV"),
    )
    errors = []
    submitted = []
    target = SimpleNamespace(
        demo=False,
        monitor_range=SimpleNamespace(currentData=lambda: 24),
        history=SimpleNamespace(
            path=":memory:",
            retention_hours=48,
            csv_rows=lambda **_kwargs: (),
        ),
        report_error=errors.append,
        submit=lambda _work, _success, *, on_error: submitted.append(on_error),
    )

    monitoring_controller.MonitoringMixin.export_metrics(target)
    submitted[0]("disk full")

    assert errors == [expected]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "CSV export failed: database locked"),
        ("cs", "Export CSV selhal: database locked"),
    ],
)
def test_csv_export_query_error_message_is_localized(qapp, monkeypatch, language, expected):
    monkeypatch.setattr(monitoring_controller, "active_language", lambda: language)
    monkeypatch.setattr(
        monitoring_controller.QFileDialog,
        "getSaveFileName",
        lambda *_args: ("metrics.csv", "CSV"),
    )
    errors = []
    target = SimpleNamespace(
        demo=False,
        monitor_range=SimpleNamespace(currentData=lambda: 24),
        history=SimpleNamespace(
            path=":memory:",
            retention_hours=48,
            csv_rows=lambda **_kwargs: (_ for _ in ()).throw(
                sqlite3.OperationalError("database locked")
            ),
        ),
        report_error=errors.append,
    )

    monitoring_controller.MonitoringMixin.export_metrics(target)

    assert errors == [expected]


def _ssh_dialog(tmp_path):
    config = tmp_path / "ssh_config"
    config.write_text("Host example\nHostName example.invalid\n", encoding="utf-8")
    return ssh_profile_manager.SSHProfileManagerDialog(config_path=config)


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "Error resolving SSH config: permission denied"),
        ("cs", "Chyba při zjišťování konfigurace SSH: permission denied"),
    ],
)
def test_ssh_resolution_failure_context_is_localized(
    qapp, tmp_path, monkeypatch, language, expected
):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: language)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog = _ssh_dialog(tmp_path)
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda _work, _success, on_error: on_error("permission denied"),
    )

    dialog.resolve_selected()

    assert dialog.details.toPlainText() == expected
    dialog.close()


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "SSH resolution failed"), ("cs", "Rozlišení SSH selhalo")],
)
def test_ssh_resolution_empty_failure_has_localized_fallback(
    qapp, tmp_path, monkeypatch, language, expected
):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: language)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog = _ssh_dialog(tmp_path)
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda _work, on_success, _error: on_success(
            SimpleNamespace(success=False, message="", stderr="")
        ),
    )

    dialog.resolve_selected()

    assert dialog.details.toPlainText() == expected
    dialog.close()


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            "Resolve effective OpenSSH options for example? OpenSSH can run local commands from Match exec directives while resolving configuration. This does not connect to the host. Continue?",
        ),
        (
            "cs",
            "Zjistit efektivní volby OpenSSH pro alias example? OpenSSH může při zjišťování konfigurace spustit místní příkazy z direktiv Match exec. Tento krok se k hostiteli nepřipojuje. Pokračovat?",
        ),
    ],
)
def test_ssh_resolution_decline_does_not_start_operation(
    qapp, tmp_path, monkeypatch, language, expected
):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: language)
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args) or QMessageBox.StandardButton.No,
    )
    dialog = _ssh_dialog(tmp_path)
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda *_args: pytest.fail("Declining must not start OpenSSH"),
    )

    dialog.resolve_selected()

    assert questions[0][2] == expected
    assert questions[0][-1] == QMessageBox.StandardButton.No
    dialog.close()


def test_ssh_resolution_acceptance_explicitly_opts_in_to_match_exec(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: "en")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    dialog = _ssh_dialog(tmp_path)
    calls = []
    monkeypatch.setattr(
        ssh_profile_manager,
        "resolve_ssh_options",
        lambda alias, **kwargs: (
            calls.append((alias, kwargs))
            or SimpleNamespace(success=False, message="denied", stderr="")
        ),
    )
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda work, on_success, _on_error: on_success(work()),
    )

    dialog.resolve_selected()

    assert calls == [("example", {"allow_match_exec": True})]
    dialog.close()


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "en",
            "Connect to example now? The test uses BatchMode and strict target host-key checking. It opens a new target connection, disables automatic key updates and secondary IP-key checks, and clears configured port forwards. Configured helpers such as Match exec, ProxyCommand and ProxyJump can have their own effects.",
        ),
        (
            "cs",
            "Připojit se nyní k example? Test používá BatchMode a přísné ověřování klíče cílového hostitele. Naváže nové spojení s cílem, zakáže automatické aktualizace klíčů i doplňkovou kontrolu klíče podle IP adresy a vynechá nastavená přesměrování portů. Nastavené pomocné příkazy, například Match exec, ProxyCommand a ProxyJump, mohou mít vlastní účinky.",
        ),
    ],
)
def test_ssh_connection_decline_warns_about_match_exec_and_defaults_to_cancel(
    qapp, tmp_path, monkeypatch, language, expected
):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: language)
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args) or QMessageBox.StandardButton.Cancel,
    )
    dialog = _ssh_dialog(tmp_path)
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda *_args: pytest.fail("Cancel must not run OpenSSH"),
    )

    dialog.test_selected()

    assert questions[0][2] == expected
    assert questions[0][-2] == QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel
    assert questions[0][-1] == QMessageBox.StandardButton.Cancel
    dialog.close()


def test_ssh_connection_acceptance_starts_the_selected_alias_test(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: "en")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: None)
    dialog = _ssh_dialog(tmp_path)
    calls = []
    monkeypatch.setattr(
        ssh_profile_manager,
        "test_ssh_connection",
        lambda alias: (
            calls.append(alias) or SimpleNamespace(success=False, message="checked", stderr="")
        ),
    )
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda work, on_success, _on_error: on_success(work()),
    )

    dialog.test_selected()

    assert calls == ["example"]
    dialog.close()


@pytest.mark.parametrize(
    ("language", "expected"),
    [("en", "SSH test failed: timeout"), ("cs", "Test SSH selhal: timeout")],
)
def test_ssh_test_failure_context_is_localized(qapp, tmp_path, monkeypatch, language, expected):
    monkeypatch.setattr(ssh_profile_manager, "active_language", lambda: language)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    dialog = _ssh_dialog(tmp_path)
    monkeypatch.setattr(
        dialog,
        "_start_operation",
        lambda _work, _success, on_error: on_error("timeout"),
    )

    dialog.test_selected()

    assert warnings[-1][2] == expected
    dialog.close()
