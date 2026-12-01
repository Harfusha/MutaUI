# Working on MutaUI

MutaUI (application name **Mutagen Control**) is a Python 3.12 / PySide6 desktop application around the native Mutagen CLI. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and [ARCHITECTURE.md](ARCHITECTURE.md) for the module boundaries.

## Use current sources

- Inspect the working tree and branch before editing; preserve unrelated user changes.
- Follow the user's current task. Plans, reports, and old audit prompts describe their recorded scope, not additional work authorized by every new task.
- Resolve behavior from implementation and tests. `pyproject.toml`/`uv.lock` define dependencies; `.github/workflows/` and the scripts they call define CI/build behavior.
- Use [docs/implementation-inventory.md](docs/implementation-inventory.md) as a source map and [docs/acceptance-traceability.md](docs/acceptance-traceability.md) for dated evidence. Neither substitutes for checking the current diff.
- `docs/reports/`, `docs/audits/`, `docs/superpowers/`, and dated `.local-ai-hub/plans/` entries contain historical evidence and proposed work. Do not turn their old test counts, SHAs, signing requirements, or completion labels into current claims. See [docs/history.md](docs/history.md).

## Code ownership

| Location | Responsibility |
| --- | --- |
| `app.py` | Launch arguments, profile migration, single-instance startup, self-test entry |
| `src/mutaui/ui/` | Main window, controllers, dialogs, widgets, localization, settings help |
| `src/mutaui/services/` | Session actions, replacement, conflicts, profiles, monitoring, health, launch services |
| `src/mutaui/adapters/` | CLI execution/snapshots, settings persistence, YAML, logs |
| `src/mutaui/domain/` | Typed models |
| `src/mutaui/projects/` | Native project parsing, editing, action execution |
| `src/mutaui/platform/` | Platform-specific integration |
| `tests/`, `integration/ssh/` | Regression tests and isolated real-service acceptance |
| `scripts/`, `packaging/`, `.github/workflows/` | Checks, captures, packaging, CI/release automation |

## Preserve application contracts

- Mutagen owns synchronization and forwarding state. Use exact IDs and the existing preview/preflight/consent paths for mutations; do not target unrelated sessions or substitute display names for IDs.
- Keep CLI/network work off the Qt event loop. Demo operations must stay isolated from real sessions.
- Keep connection defaults and session proposals separate from applied native state. Use the existing replacement or project flow for changes that require recreation.
- Use current persisted schemas after one-time migration. Do not reintroduce runtime legacy fallbacks or duplicate compatibility implementations. Preserve originals/backups and stale-write checks during migration and edits.
- Respect the implemented platform and capability gates. Manual conflict writes are disabled on all platforms until concurrent replacement is proven safe. Preserve strict SSH host-key verification and explicit remote-inspection consent.
- Update English and Czech UI/help together when changing visible behavior. Generate `docs/settings-reference.md` from `ui/settings_registry.py`, `services/sync_configuration.py`, and `services/forward_configuration.py` under `src/mutaui/`; do not hand-edit generated content.

## Verification

```sh
python -m pip install uv==0.13.8
uv sync --locked --group build --group test --group quality
uv run --locked python scripts/ci/run_static_checks.py
```

For documentation-only edits, Markdown lint, a strict MkDocs build, generated-reference freshness, and `git diff --check` are the relevant local checks. Use the exact commands in [CONTRIBUTING.md](CONTRIBUTING.md). Do not run deployment or release jobs for a documentation change.

For code changes, run focused regression tests and the required CI checks. Qt tests need `QT_QPA_PLATFORM=offscreen` in headless environments. The full `scripts/ci/run_tests.py` gate requires the pinned Mutagen test CLI and exact platform-approved skips; a local run without those prerequisites is not equivalent to CI. Follow [docs/TESTING.md](docs/TESTING.md), using disposable folders, keys, endpoints, and isolated daemons, never the user's normal Mutagen data.

Report the commands actually run, their results, and meaningful limits. Do not copy historical pass counts or call a mocked test a live integration. For UI changes, inspect captures from the actual application; generated screenshots alone do not establish accessibility or native OS acceptance.

## Keep documentation synchronized

Update the relevant guide when changing a command, UI route, setting, data path/schema, migration, platform gate, or release artifact. Keep README as the entry point and link to the canonical guide instead of repeating long implementation details. Add new guide pages to `mkdocs.yml`. Keep release receipts tied to their exact SHA/tag and historical material clearly labeled.
