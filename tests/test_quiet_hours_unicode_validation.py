"""Malformed clock digits must degrade to safe defaults, not crash settings loading."""
import json
from datetime import datetime

import pytest

from mutaui.adapters import settings
from mutaui.services.quiet_hours import quiet_hours_active


@pytest.mark.parametrize(("key", "invalid"), [
    ("quiet_hours_start", "²²:00"),
    ("quiet_hours_end", "07:⁰⁰"),
    ("quiet_hours_start", "2²:00"),
])
def test_validate_settings_handles_nondecimal_digit_clock(key, invalid):
    result = settings.validate_settings({"schema_version": 1, key: invalid, "language": "cs"})
    assert result.values[key] == settings.DEFAULT_SETTINGS[key]
    assert result.values["language"] == "cs"
    assert any(key in warning for warning in result.warnings)


def test_load_settings_with_bad_clock_preserves_other_valid_settings(tmp_path, monkeypatch):
    raw = json.dumps({"schema_version": 1, "quiet_hours_start": "²²:00",
                      "theme": "dark", "language": "cs"}).encode("utf-8")
    monkeypatch.setattr(settings, "read_private_bytes", lambda *a, **k: raw)
    loaded = settings.load_settings(tmp_path / "synthetic-settings.json")
    assert loaded.values["quiet_hours_start"] == "22:00"
    assert loaded.values["theme"] == "dark" and loaded.values["language"] == "cs"
    assert any("quiet_hours_start" in warning for warning in loaded.warnings)


def test_quiet_hours_reports_normal_validation_error_for_nondecimal_digits():
    with pytest.raises(ValueError, match="Quiet-hours times must use HH:MM"):
        quiet_hours_active(datetime(2026, 12, 25, 23), enabled=True, start="²²:00")


def test_decimal_unicode_and_normal_range_policy_are_unchanged():
    validated = settings.validate_settings({"schema_version": 1, "quiet_hours_start": "٢٢:٠٠"})
    assert validated.values["quiet_hours_start"] == "٢٢:٠٠" and not validated.warnings
    assert quiet_hours_active(datetime(2026, 12, 25, 23), enabled=True, start="٢٢:٠٠")
    assert not quiet_hours_active(datetime(2026, 12, 25, 8), enabled=True, start="22:00")
    out_of_range = settings.validate_settings({"schema_version": 1, "quiet_hours_start": "24:00"})
    assert out_of_range.values["quiet_hours_start"] == "22:00" and out_of_range.warnings
