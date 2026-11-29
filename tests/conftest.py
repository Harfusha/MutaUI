from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolate_gui_profile(tmp_path, request, monkeypatch):
    if {"qapp", "window"}.intersection(request.fixturenames) or request.path.name in {
        "test_gui_smoke.py",
        "test_mutagen_integration.py",
    }:
        monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "config"))
