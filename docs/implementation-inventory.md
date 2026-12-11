# Implementation map

This is a map of current source ownership and regression coverage, not a report that every feature passed on every platform. Paths below are relative to the repository root. Use [acceptance traceability](acceptance-traceability.md) for version-specific execution evidence and the [capability matrix](capability-matrix.md) for runtime limits.

`app.py` is the startup/migration/launch entry point. The main window and dialogs live under `src/mutaui/ui/`; older references to `app.py::SessionDialog`, `app.py::OnboardingWizard`, or `app.py::SupportBundleDialog` no longer describe their location.

| Area | Main implementation | Representative regression coverage | Guide |
| --- | --- | --- | --- |
| Startup and onboarding | `app.py`, `ui/onboarding.py`, `ui/controllers/onboarding_controller.py` | `tests/test_onboarding.py`, `tests/test_app_import.py` | [Installation](installation.md) |
| Navigation, theme, language | `ui/main_window.py`, `ui/page_shell.py`, `ui/preferences_controller.py`, `ui/localization.py` | `tests/test_page_shell.py`, `tests/test_preferences_controller.py`, `tests/test_ui_preferences.py` | [Basic/Advanced](getting-started/basic-vs-advanced.md) |
| Native snapshots and CLI | `adapters/mutagen_client.py`, `adapters/mutagen_snapshot.py`, `adapters/cli_executor.py`, `domain/models.py` | `tests/test_client.py`, `tests/test_snapshot_truthfulness.py`, `tests/test_domain_models.py` | [Architecture](architecture.md) |
| Global YAML | `adapters/yaml_config.py`, `adapters/yaml_config_editor.py`, `ui/global_config_editor.py` | `tests/test_yaml_config.py`, `tests/test_yaml_config_editor.py` | [Global configuration](advanced/mutagen-global-config.md) |
| Sync and forward creation | `ui/session_dialog.py`, `services/sync_configuration.py`, `services/forward_configuration.py` | `tests/test_mainwindow_flows.py`, `tests/test_effective_configuration.py`, `tests/test_forward_configuration.py` | [Sync](user/sync-wizard.md), [forwarding](user/forwarding.md) |
| Existing session proposals | `services/session_configuration.py`, `ui/session_configuration_table.py` | `tests/test_session_configuration_controller.py`, `tests/test_sync_configuration.py` | [Reconfiguration](advanced/session-reconfiguration.md) |
| Action planning and exact-ID batches | `services/action_planner.py`, `ui/controllers/session_actions_controller.py` | `tests/test_action_planner.py`, `tests/test_bulk_cli.py`, `tests/test_session_actions_truthfulness.py` | [Action planner](action-planner.md) |
| Action History and event log | `ui/controllers/pages_controller.py::logs_page`, `ui/controllers/logging_controller.py::LoggingMixin`, `services/monitoring.py::HistoryStore` | `tests/test_logging_controller.py`, `tests/test_monitoring.py` | [Diagnostics](troubleshooting/debugging.md), [Privacy](privacy.md) |
| Sync and forward replacement | `services/reconfiguration.py`, `services/replacement.py`, `services/replacement_command.py`, `services/session_provenance.py` | `tests/test_replacement.py`, `tests/test_replacement_command.py`, `tests/test_forward_configuration_replacement.py` | [Controlled replacement](controlled-replacement.md) |
| Connection profiles and portable data | `services/connection_profiles.py`, `services/portable_bundle.py`, `ui/portable_import_preview.py` | `tests/test_connection_profiles.py`, `tests/test_portable_bundle.py`, `tests/test_settings_import_sync.py` | [Connections](user/connections.md), [export schema](reference/profile-export-schema.md) |
| Settings and migration | `adapters/settings.py`, `services/monitoring.py` | `tests/test_settings.py`, `tests/test_v5_migration.py`, `tests/test_monitoring.py` | [Settings schema](reference/app-settings-schema.md), [recovery](troubleshooting/backup-and-recovery.md) |
| SSH aliases and connection test | `services/ssh_profiles.py`, `ui/ssh_profile_manager.py` | `tests/test_ssh_profiles.py`, `integration/ssh/test_host_key_acceptance.py` | [SSH profiles](ssh-profiles.md) |
| Native project inspection/edit/actions | `projects/native_project.py`, `projects/project_editor.py`, `projects/project_actions.py`, `ui/project_viewer.py` | `tests/test_native_project.py`, `tests/test_project_editor.py`, `tests/test_project_actions.py` | [Projects](project-yaml-editing.md) |
| Ignore rules | `services/ignore_presets.py`, `ui/ignore_rules.py` | `tests/test_ignore_presets.py`, `tests/test_ignore_rules_dialog.py` | [Ignore patterns](advanced/ignore-patterns.md) |
| Doctor and time-based health | `services/session_doctor.py`, `services/session_health_observer.py`, `services/health_tracker.py` | `tests/test_session_doctor.py`, `tests/test_session_health_observer.py`, `tests/test_health_tracker.py` | [Doctor](session-doctor.md), [health](session-health.md) |
| Conflict inspection and comparison | `services/conflict_inspector.py`, `services/remote_inspector.py`, `services/diff_integration.py`, `ui/conflict_inspector_dialog.py` | `tests/test_conflict_inspector.py`, `tests/test_remote_inspector.py`, `tests/test_diff_integration.py` | [Inspection](conflict-inspector.md), [comparison](conflict-diff.md) |
| Manual resolution prototype and advice | `services/conflict_resolver.py`, `services/conflict_recommendations.py` | `tests/test_conflict_resolver.py`, `tests/test_manual_conflict_resolution_ui.py`, `tests/test_conflict_recommendations.py` | [Resolver safety gate](manual-conflict-resolution.md), [recommendations](conflict-recommendations.md) |
| Monitoring and support export | `services/monitoring.py`, `services/async_recorder.py`, `services/insights.py`, `ui/support_bundle_dialog.py` | `tests/test_monitoring.py`, `tests/test_async_recorder.py`, `tests/test_insights.py` | [Diagnostics](troubleshooting/debugging.md), [privacy](privacy.md) |
| Notifications, tray, power events | `services/quiet_hours.py`, `services/session_notification_gate.py`, `services/power_events.py`, `ui/tray_status.py` | `tests/test_quiet_hours.py`, `tests/test_session_notification_gate.py`, `tests/test_power_events.py` | [Health](session-health.md) |
| Instance, path, and OS launch routes | `services/command_line.py`, `services/instance_lifecycle.py`, `services/path_lookup.py`, `services/linux_file_manager_integration.py` | `tests/test_command_line.py`, `tests/test_instance_lifecycle.py`, `tests/test_linux_file_manager_integration.py` | [Launch routes](single-instance-cli.md) |
| Performance and tuning | `services/performance.py`, `services/performance_advisor.py`, `ui/widgets/session_table.py`, `benchmarks/` | `tests/test_performance.py`, `tests/test_performance_advisor.py`, `tests/test_session_table_model.py` | [Performance](developer/performance.md) |
| Release checks and packages | `services/update_checker.py`, `packaging/`, `.github/workflows/`, `scripts/ci/` | `tests/test_update_checker.py`, `tests/test_packaging_and_distribution_truthfulness.py`, `tests/test_ci_release_separation.py` | [Build/release](developer/build-and-release.md) |
| Settings help and documentation | `ui/settings_registry.py`, `scripts/generate_settings_reference.py`, `mkdocs.yml` | `tests/test_settings_registry.py`, generated-reference check, strict MkDocs | [Settings](settings-reference.md) |

Implementation paths beginning with `ui/`, `services/`, `adapters/`, `domain/`, or `projects/` are under `src/mutaui/`. Test paths and tooling paths are repository-relative.

## Limits that affect implementation work

- The presence of a test file is not proof it ran. Use the evidence associated with the candidate commit.
- Manual conflict writes are disabled on all platforms. Remote inspection and conflict recommendations are read-only.
- Standalone replacement needs reproducible creation provenance and supported configuration. Unknown or project-owned state can make replacement ineligible.
- Auto-safe health behavior is limited to read-only checks; it does not silently reset or recreate sessions.
- Packaged self-tests exercise demo UI and hook-consent behavior with a non-executing test executor. Real CLI/SSH acceptance is separate.
- Current workflow and platform details belong in [build/release](developer/build-and-release.md) and [compatibility](reference/compatibility-matrix.md), not repeated hard-coded test totals here.

The earlier E/PR/AC delivery matrices are preserved in [Git history](https://github.com/Harfusha/MutaUI/blob/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8/docs/implementation-inventory.md). Their verification labels describe historical claims and are superseded by the current source map and dated receipts.
