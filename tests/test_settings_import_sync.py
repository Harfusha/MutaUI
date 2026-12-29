from types import SimpleNamespace
from unittest.mock import Mock

import mutaui.ui.controllers.pages_controller as pages_controller
import mutaui.ui.controllers.session_actions_controller as session_actions_controller
import mutaui.ui.controllers.settings_bundle_controller as settings_bundle_controller


class _Value:
    def __init__(self, value):
        self._value = value

    def setValue(self, value):
        self._value = value

    def value(self):
        return self._value


class _Check:
    def __init__(self, value=False):
        self.checked = value

    def setChecked(self, value):
        self.checked = value

    def isChecked(self):
        return self.checked


def test_imported_alert_widgets_and_favorites_survive_follow_up_saves(monkeypatch):
    saved = []
    host = SimpleNamespace(
        conf={"favorites": {"sync": [], "forward": []}},
        favorites={"sync": set(), "forward": set()},
        _table_signatures={},
        snapshot=SimpleNamespace(sync=[], forward=[]),
        sync_table=object(),
        forward_table=object(),
        fill_table=Mock(),
        filter_table=Mock(),
        refresh_detail=Mock(),
        selected_session=lambda _kind: {"identifier": "added-after-import"},
        report_error=Mock(),
        add_log=Mock(),
        health_policy_from_settings=lambda: object(),
        health_tracker=SimpleNamespace(update_policy=Mock()),
        cpu_alert_on=_Check(),
        cpu_alert_limit=_Value(90),
        ram_alert_on=_Check(),
        ram_alert_limit=_Value(1024),
        alert_hold=_Value(20),
        quiet_hours_enabled=_Check(),
        quiet_hours_start=SimpleNamespace(
            time=lambda: SimpleNamespace(toString=lambda _fmt: "22:00")
        ),
        quiet_hours_end=SimpleNamespace(
            time=lambda: SimpleNamespace(toString=lambda _fmt: "07:00")
        ),
        health_mode=SimpleNamespace(currentData=lambda: "monitor_only"),
        health_failure_count=_Value(2),
        health_failure_elapsed=_Value(10),
        health_cooldown=_Value(60),
        health_max_attempts=_Value(3),
        health_attempt_window=_Value(600),
        health_environment_grace=_Value(30),
        check_updates_on_startup=_Check(),
    )
    monkeypatch.setattr(pages_controller, "write_settings", lambda value: saved.append(dict(value)))
    host.demo = False
    target = object()
    monkeypatch.setattr(session_actions_controller, "settings_path", lambda: target)

    def review(path, conf, *, demo):
        assert path is target and not demo and conf == saved[-1]
        return dict(conf), "a" * 64

    def save(path, value, *, expected_sha256):
        assert path is target and expected_sha256 == "a" * 64
        saved.append(dict(value))

    monkeypatch.setattr(session_actions_controller, "_load_reviewed_session_settings", review)
    monkeypatch.setattr(session_actions_controller, "write_settings_if_unchanged", save)

    imported = {
        "cpu_alert_on": True,
        "cpu_alert_limit": 35,
        "ram_alert_on": True,
        "ram_alert_limit": 2048,
        "alert_hold": 45,
        "favorites": {"sync": ["sync_imported"], "forward": []},
    }
    host.conf.update(imported)
    settings_bundle_controller.SettingsBundleMixin._sync_imported_preferences(
        host, imported, set(imported)
    )

    assert host.cpu_alert_limit.value() == 35
    pages_controller.PagesMixin.save_alert_rules(host)
    assert saved[-1]["cpu_alert_limit"] == 35
    assert saved[-1]["ram_alert_limit"] == 2048

    session_actions_controller.SessionActionsMixin.toggle_favorite(host, "sync")
    assert saved[-1]["favorites"]["sync"] == ["added-after-import", "sync_imported"]
    assert saved[-1]["cpu_alert_limit"] == 35
    assert saved[-1]["ram_alert_limit"] == 2048


def test_imported_favorites_update_without_optional_tables():
    host = SimpleNamespace(favorites={"sync": set(), "forward": set()})
    settings_bundle_controller.SettingsBundleMixin._sync_imported_preferences(
        host, {"favorites": {"sync": ["saved"], "forward": []}}, {"favorites"}
    )
    assert host.favorites["sync"] == {"saved"}
