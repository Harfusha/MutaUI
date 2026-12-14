# Architecture

Mutagen Control (MutaUI) is a PySide6 desktop application around the locally installed Mutagen CLI. Mutagen owns sessions and transfers. MutaUI owns its interface, local preferences, diagnostics, and the review/execution of requested operations.

See the [command and data flow](docs/architecture.md), [developer guide](docs/developer/index.md), and [capability policy](docs/capability-matrix.md). Historical plans describe decisions at the time they were written; implementation lives in the modules below.

## Source map

| Area | Implementation | Responsibility |
| --- | --- | --- |
| Entry point | `app.py`, `services/command_line.py`, `services/instance_lifecycle.py` | Launch arguments, profile migration, demo/self-test modes, and local single-instance routing |
| Agent interface | `scripts/mcp_server.py`, `mutaui/mcp_server.py`, `adapters/mutagen_client.py` | Optional stdio MCP server; exact-ID session reads and elicitation-approved actions |
| Main window | `ui/main_window.py`, `ui/controllers/`, `ui/page_shell.py` | Window composition, lazy pages, session interactions, and Qt worker coordination |
| Native CLI | `adapters/mutagen_client.py`, `adapters/bounded_process.py`, `adapters/session_validation.py`, `adapters/mutagen_snapshot.py` | Executable discovery, bounded CLI calls, validated session snapshots, and native actions |
| Action lifecycle | `services/action_planner.py`, `services/reconfiguration.py`, `services/replacement.py`, `services/replacement_journal.py`, `projects/project_execution.py` | Shared preflight identity, previews, consent, durable recovery evidence, replacement, and outcome verification |
| Preferences and profiles | `adapters/settings.py`, `adapters/private_files.py`, `services/connection_profiles.py`, `services/ignore_presets.py`, `services/portable_bundle.py`, `services/portable_import.py` | Current-schema stores, cooperating-writer locks, one-time migration, validation, and recoverable staged imports |
| Native YAML | `adapters/yaml_config.py`, `adapters/yaml_config_editor.py`, `projects/` | Round-trip reading, global/project edit previews, backups, and native project actions |
| Conflict workflows | `services/conflict_inspector.py`, `services/remote_inspector.py`, `services/diff_integration.py`, `services/conflict_resolver.py` | Local inspection, explicit SFTP copies, external diff, and reviewed local resolution |
| Monitoring and health | `services/monitoring.py`, `services/async_recorder.py`, `services/session_health_observer.py`, `services/health_tracker.py` | Local process metrics, history, session health, and bounded recovery policy |
| Platform integration | `platform/macos/`, `services/power_events.py`, `services/linux_file_manager_integration.py`, `packaging/` | Power notifications, native packaging, and optional file-manager hooks |

Paths in the table are relative to `src/mutaui` except `app.py` and `packaging/`. Scripts and benchmarks live in `scripts/` and `benchmarks/`. `app.py` imports GUI symbols used by tests, but the main window and controllers are implemented under `src/mutaui/ui`.

## Session and network boundaries

Session inventory calls local `mutagen sync list` and `mutagen forward list` with JSON templates. Host grouping is string-based and makes no DNS or network requests. Read-only CLI calls disable daemon autostart. Existing Mutagen sessions may continue transferring data independently of the GUI.

MutaUI also has explicit network features. SSH Profiles uses local OpenSSH for `ssh -G` and a user-requested connection test. Conflict Inspector uses **Paramiko SFTP**, with a selected key and existing host-key trust, to read one approved remote conflict copy. These paths are separate from Mutagen's own SSH transport. Release checking is an optional GitHub metadata request, disabled by default. See [privacy](docs/privacy.md) and the [remote inspection boundary](docs/security/remote-inspection.md).

Mutagen operations pass argument lists without shell parsing. Native session actions use exact IDs and the applicable action plan. Project hooks and custom commands are a separate execution boundary: the preview shows their content and execution requires consent; Mutagen then runs those project commands.

## Configuration and replacement

Application polling intervals affect GUI refresh and sampling only. Native watch profiles provide creation arguments; selecting a profile does not change an existing session.

Session settings show native values alongside local sync/forward proposals. Applying a proposal goes through the reviewed replacement flow, including installed CLI help checks, source fingerprints, and saved creation provenance where required. `services/session_provenance.py` stores exact-ID creation arguments in `session-provenance.json`; this local store is not included in portable exports. Missing or stale provenance can block a replacement instead of guessing how to recreate the original session.

Global YAML and native project files can be edited explicitly. The reader preserves comments, unknown native fields, original bytes, encoding, and newline metadata. The editor validates a preview, rechecks its source hash, and writes with a backup. The project editor adds project validation and an audit. Saving YAML does not silently reconfigure running sessions. Creation of a new project file still refuses to overwrite an existing file.

Application settings are different from native Mutagen YAML: settings use an allowlist and discard unsupported keys. Startup performs supported profile/settings/history migrations before normal use; old formats are not a parallel runtime configuration. See [settings storage](docs/reference/app-settings-schema.md) and [portable bundles](docs/reference/profile-export-schema.md).

## Qt work and local history

Qt workers run CLI calls, diagnostics, and process sampling outside the main event loop. Snapshot refresh gates prevent overlapping refreshes and reject obsolete results. `AdaptivePolling` changes refresh cadence according to observed activity; it does not change Mutagen's sync cadence.

Persistent metrics use SQLite and a dedicated `AsyncRecorder` writer. Demo mode uses synthetic snapshots and in-memory history. If persistent history cannot be opened, the UI can continue with in-memory history. Logs, metrics, operation audits, and recovery backups are separate stores with different retention behavior; see [local data and retention](docs/privacy.md).

## Build and verification

`pyproject.toml` and `uv.lock` define the Python 3.12 environment. The common static runner is `scripts/ci/run_static_checks.py`; the evidence-producing test runner is `scripts/ci/run_tests.py`. Build scripts and workflows run packaged self-tests in addition to source tests. Release packaging targets Windows x64, Linux x86-64, and macOS ARM64/Intel; a configured target alone is not evidence that a particular release passed. Follow [build and release](docs/developer/build-and-release.md) for the current commands and evidence boundaries.
