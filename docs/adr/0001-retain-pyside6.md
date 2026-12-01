# ADR-0001: Retain PySide6

Status: accepted.

Keep PySide6 Essentials as the desktop framework. Application implementation is organized under `src/mutaui`; `app.py` handles launch, migration, and self-test startup. Native packaging covers Windows, Linux, and macOS as described in the [release guide](../developer/build-and-release.md). Reconsider the framework only with measured runtime, maintenance, and accessibility evidence.
