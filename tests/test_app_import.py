import runpy
import sys
from pathlib import Path

import app


def test_import_adds_source_package_path_when_missing(monkeypatch):
    app_path = Path(app.__file__).resolve()
    source_path = str(app_path.parent / "src")
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry != source_path])
    assert source_path not in sys.path

    namespace = runpy.run_path(str(app_path), run_name="mutaui_secondary_import")

    assert namespace["_SOURCE_PACKAGE_PATH"] == app_path.parent / "src"
    assert source_path in sys.path


def test_app_exposes_only_its_declared_entry_point_api():
    public_names = {name for name in dir(app) if not name.startswith("_")}
    declared_public_names = {name for name in app.__all__ if not name.startswith("_")}

    assert public_names == declared_public_names
