"""Settings import/export and preset management mixin for MainWindow."""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QMessageBox,
)

from mutaui import __version__
from mutaui.adapters.cli_executor import MutagenCliExecutor
from mutaui.adapters.mutagen_client import MutagenClient
from mutaui.adapters.private_files import FileSizeLimitError, publish_private_file, read_private_bytes
from mutaui.adapters.settings import load_settings
from mutaui.adapters.settings import write_settings as save_settings_file
from mutaui.projects.native_project import ProjectReferenceStore, load_project_references
from mutaui.services.connection_profiles import (
    ConnectionProfileStore,
    ProfileStoreError,
    load_profile_store,
)
from mutaui.services.ignore_presets import (
    IgnorePresetError,
    IgnorePresetStore,
    apply_preset_import,
    load_ignore_presets,
    preset_to_record,
)
from mutaui.services.monitoring import check_history_export_destination
from mutaui.services.portable_bundle import (
    PortableBundleError,
    apply_profile_import,
    build_bundle,
    load_bundle,
    selected_preferences,
)
from mutaui.services.portable_import import PortableImportError, staged_portable_import
from mutaui.services.portable_projects import apply_project_import, project_reference_record
from mutaui.ui.connection_profiles_dialog import ConnectionProfilesDialog
from mutaui.ui.formatters import get_settings_path as settings_path
from mutaui.ui.formatters import write_settings
from mutaui.ui.ignore_rules import IgnorePresetManagerDialog
from mutaui.ui.portable_import_preview import PortableImportPreviewDialog
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.project_viewer import NativeProjectManagerDialog
from mutaui.ui.ssh_profile_manager import SSHProfileManagerDialog

_PORTABLE_SETTINGS_INCOMPLETE = "Local settings are incomplete or unavailable; portable operation stopped before exporting or applying settings."


def _load_portable_settings(path: Path) -> Any:
    loaded = load_settings(path)
    if loaded.warnings:
        raise PortableBundleError(
            translate_text(_PORTABLE_SETTINGS_INCOMPLETE, active_language())
            + "\n\n"
            + "\n".join(translate_text(warning, active_language()) for warning in loaded.warnings)
        )
    return loaded


class PortableExportTargetChanged(OSError):
    """The selected destination no longer matches the export review."""


class PortableExportDestinationInvalid(OSError):
    """The selected path is not a regular file."""


class PortableExportProtectedDestination(ValueError):
    """The destination would overwrite application-managed state."""


def _portable_export_target_identity(path: Path) -> tuple[int, ...] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or (
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise PortableExportDestinationInvalid()
    return (
        info.st_dev, info.st_ino, info.st_mode, info.st_size,
        info.st_mtime_ns, info.st_ctime_ns,
    )


def _portable_export_review(
    target: Path, settings_file: Path, history_path: Path | str | None,
) -> tuple[Path, tuple[int, ...] | None]:
    identity = _portable_export_target_identity(target)
    try:
        resolved = target.resolve()
        protected = (
            settings_file,
            *(settings_file.with_name(name) for name in (
                "connection-profiles.json", "ignore-presets.json", "mutagen-projects.json",
                "session-provenance.json", "mutagen-project-actions.jsonl",
                "session-replacement-audit.jsonl",
            )),
        )
        for path in protected:
            if resolved == path.resolve():
                raise PortableExportProtectedDestination()
            if identity is not None:
                try:
                    info = path.stat()
                except FileNotFoundError:
                    continue
                if (info.st_dev, info.st_ino) == identity[:2]:
                    raise PortableExportProtectedDestination()
        # A custom active database may live outside the normal settings directory.
        history_paths: list[Path | str] = [settings_file.with_name("metrics.sqlite3")]
        if history_path is not None and str(history_path) not in (":memory:", str(history_paths[0])):
            history_paths.append(history_path)
        for path in history_paths:
            try:
                check_history_export_destination(path, resolved)
            except ValueError as exc:
                raise PortableExportProtectedDestination() from exc
    except RuntimeError as exc:
        raise PortableExportDestinationInvalid() from exc
    return resolved, identity


def _publish_reviewed_portable_bundle(
    target: Path, text: str, expected: tuple[int, ...] | None,
    *, recheck: Callable[[], None],
) -> None:
    recheck()
    if expected is None and os.name != "nt":
        # Atomic publication cannot replace a file that appeared after selection.
        try:
            publish_private_file(target, text.encode("utf-8"))
        except FileExistsError as exc:
            raise PortableExportTargetChanged() from exc
        return

    temporary: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent,
            prefix=f".{target.name}-", suffix=".tmp", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        recheck()
        if expected is None:
            # Windows rename is no-replace, unlike POSIX rename, and supports
            # removable filesystems which do not support hard links.
            try:
                os.rename(temporary, target)
            except FileExistsError as exc:
                raise PortableExportTargetChanged() from exc
        else:
            # The review is a stale-path/identity check, not an operating-system CAS.
            os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class SettingsBundleMixin:
    def export_portable_bundle(self: Any) -> None:
        settings_file = settings_path()
        profile_path = settings_file.with_name("connection-profiles.json")
        loaded = load_profile_store(profile_path)
        if not loaded.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Export Unavailable", active_language()),
                "The local profile file is invalid and was left unchanged.\n\n"
                + "\n".join(loaded.warnings),
            )
            return
        destination, _ = QFileDialog.getSaveFileName(
            self,
            translate_text("Export Portable Bundle", active_language()),
            str(Path.home() / "mutaui-portable.json"),
            translate_text("JSON (*.json)", active_language()),
            "",
            QFileDialog.Option.DontConfirmOverwrite,
        )
        if not destination:
            return
        answer = QMessageBox.question(
            self,
            translate_text("Include machine-specific paths?", active_language()),
            translate_text(
                "Include absolute local endpoint and project paths? They may identify this computer or user. Choose No for the redacted portable export.",
                active_language(),
            ),
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return
        ignore_store = load_ignore_presets(settings_file.with_name("ignore-presets.json"))
        if not ignore_store.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Export Unavailable", active_language()),
                "The local ignore preset file is invalid and was left unchanged.\n\n"
                + "\n".join(ignore_store.warnings),
            )
            return
        project_refs = load_project_references(settings_file.with_name("mutagen-projects.json"))
        if not project_refs.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Export Unavailable", active_language()),
                translate_text(
                    "Local project references are invalid; no data was exported.", active_language()
                )
                + "\n\n"
                + "\n".join(project_refs.warnings),
            )
            return
        try:
            settings_load = _load_portable_settings(settings_file)
        except PortableBundleError as exc:
            QMessageBox.warning(
                self,
                translate_text("Portable Export Unavailable", active_language()),
                str(exc),
            )
            return
        result = build_bundle(
            list(loaded.profiles),
            settings_load.values,
            app_version=__version__,
            include_local_paths=answer == QMessageBox.StandardButton.Yes,
            ignore_presets=[preset_to_record(preset) for preset in ignore_store.presets],
            project_references=[project_reference_record(item) for item in project_refs.references],
        )
        if not result.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Export", active_language()),
                "\n".join(result.warnings),
            )
            return
        target = Path(destination)
        history_path = getattr(getattr(self, "history", None), "path", None)
        try:
            resolved, reviewed_target = _portable_export_review(target, settings_file, history_path)

            def recheck() -> None:
                current = _portable_export_review(target, settings_file, history_path)
                if current != (resolved, reviewed_target):
                    raise PortableExportTargetChanged()
            if reviewed_target is not None:
                czech = active_language().startswith("cs")
                answer = QMessageBox.question(
                    self,
                    "Nahradit soubor?" if czech else "Replace file?",
                    (
                        "Export přepíše existující soubor bez zálohy. Pokračovat?"
                        if czech else "Export will replace the existing file without a backup. Continue?"
                    )
                    + "\n\n"
                    + str(target),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            _publish_reviewed_portable_bundle(resolved, result.text, reviewed_target, recheck=recheck)
            QMessageBox.information(
                self,
                translate_text("Portable Export", active_language()),
                f"Bundle saved: {target}\n\n"
                + (
                    "\n".join(result.warnings)
                    or "Absolute local paths were redacted; secrets were excluded."
                )
            )
        except PortableExportProtectedDestination:
            QMessageBox.warning(
                self,
                translate_text("Portable Export", active_language()),
                (
                    "Export nesmí přepsat nastavení, uložené profily, jiná interní data ani databázi historie aplikace. Vyberte jiný soubor."
                    if active_language().startswith("cs")
                    else "Export cannot overwrite settings, saved profiles, other managed data or the app's history database. Choose a different file."
                ),
            )
        except PortableExportTargetChanged:
            QMessageBox.warning(
                self,
                translate_text("Portable Export", active_language()),
                (
                    "Cílový soubor se od výběru nebo potvrzení změnil. Znovu vyberte a potvrďte cíl."
                    if active_language().startswith("cs")
                    else "The destination changed after selection or confirmation. Select and confirm it again."
                ),
            )
        except PortableExportDestinationInvalid:
            QMessageBox.warning(
                self,
                translate_text("Portable Export", active_language()),
                (
                    "Cíl exportu musí být běžný soubor, ne odkaz nebo speciální soubor."
                    if active_language().startswith("cs")
                    else "Choose a regular file, not a link or special file, as the export destination."
                ),
            )
        except OSError as exc:
            czech = active_language().startswith("cs")
            QMessageBox.warning(
                self,
                translate_text("Portable Export", active_language()),
                f"{'Balíček se nepodařilo uložit' if czech else 'Could not save bundle'}: {exc}",
            )

    def import_portable_bundle(self: Any) -> None:
        source, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Import Portable Bundle", active_language()),
            str(Path.home()),
            translate_text("JSON (*.json);;All files (*)", active_language()),
        )
        if not source:
            return
        source_path = Path(source)
        try:
            try:
                raw = read_private_bytes(source_path, limit=5 * 1024 * 1024)
            except FileSizeLimitError as exc:
                raise PortableBundleError(
                    translate_text(
                        "Portable bundle exceeds the 5 MiB size limit.", active_language()
                    )
                ) from exc
            if raw is None:
                raise PortableBundleError(
                    translate_text("Portable bundle does not exist.", active_language())
                )
            bundle = load_bundle(raw)
        except (OSError, PortableBundleError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Portable Import", active_language()),
                translate_text("Could not read bundle: {error}", active_language()).format(
                    error=exc
                ),
            )
            return
        if not bundle.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Import", active_language()),
                "Bundle was not changed or imported:\n\n" + "\n".join(bundle.warnings),
            )
            return
        profile_path = settings_path().with_name("connection-profiles.json")
        current_profiles = load_profile_store(profile_path)
        if not current_profiles.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Import Unavailable", active_language()),
                "The local profile file is invalid and was left unchanged.\n\n"
                + "\n".join(current_profiles.warnings),
            )
            return
        store = ConnectionProfileStore(profile_path)
        ignore_path = settings_path().with_name("ignore-presets.json")
        ignore_state = load_ignore_presets(ignore_path)
        if not ignore_state.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Import Unavailable", active_language()),
                "The local ignore preset file is invalid and was left unchanged.\n\n"
                + "\n".join(ignore_state.warnings),
            )
            return
        ignore_store = IgnorePresetStore(ignore_path)
        project_path = settings_path().with_name("mutagen-projects.json")
        current_projects = load_project_references(project_path)
        if not current_projects.valid:
            QMessageBox.warning(
                self,
                translate_text("Portable Import Unavailable", active_language()),
                translate_text(
                    "Local project references are invalid; no data was imported.", active_language()
                )
                + "\n\n"
                + "\n".join(current_projects.warnings),
            )
            return
        preview = PortableImportPreviewDialog(
            self, bundle, store.profiles, ignore_store.presets, current_projects.references
        )
        if preview.exec() != QDialog.DialogCode.Accepted:
            return
        prefs = bundle.data["items"]["preferences"]
        selected = preview.selected_preferences()
        ignore_choices = preview.ignore_choices()
        project_choices = preview.project_choices()
        project_paths = preview.project_paths()
        try:
            if selected:
                settings_load = _load_portable_settings(settings_path())
                merged_settings = selected_preferences(settings_load.values, prefs, selected)
            else:
                merged_settings = {}
        except PortableBundleError as exc:
            QMessageBox.warning(
                self, translate_text("Portable Import", active_language()), str(exc)
            )
            return
        choices = preview.profile_choices()
        if (
            not selected
            and all(value == "skip" for value in choices.values())
            and all(value == "skip" for value in ignore_choices.values())
            and all(value == "skip" for value in project_choices.values())
        ):
            QMessageBox.information(
                self,
                translate_text("Portable Import", active_language()),
                translate_text("Nothing selected; no files changed.", active_language()),
            )
            return
        profile_path = store.path
        ignore_path = ignore_store.path
        settings_file_path = settings_path()

        try:
            with staged_portable_import(settings_file_path) as stage:
                fresh_profiles = load_profile_store(stage / profile_path.name)
                fresh_ignores = load_ignore_presets(stage / ignore_path.name)
                if not fresh_profiles.valid or list(fresh_profiles.profiles) != store.profiles:
                    raise PortableBundleError(
                        "Local connection profiles changed after preview; reload and review again."
                    )
                if not fresh_ignores.valid or list(fresh_ignores.presets) != ignore_store.presets:
                    raise PortableBundleError(
                        "Local ignore presets changed after preview; reload and review again."
                    )
                fresh_projects = load_project_references(stage / project_path.name)
                if (
                    not fresh_projects.valid
                    or fresh_projects.references != current_projects.references
                ):
                    raise PortableBundleError(
                        "Project references changed after preview; reload and review again."
                    )
                staged_profiles = ConnectionProfileStore(stage / profile_path.name)
                staged_ignores = IgnorePresetStore(stage / ignore_path.name)
                if selected:
                    merged_settings = selected_preferences(
                        _load_portable_settings(stage / settings_file_path.name).values,
                        prefs,
                        selected,
                    )
                if any(value != "skip" for value in ignore_choices.values()):
                    apply_preset_import(
                        staged_ignores, bundle.data["items"]["ignore_presets"], ignore_choices
                    )
                outcomes = apply_profile_import(staged_profiles, bundle, choices)
                project_outcomes = apply_project_import(
                    ProjectReferenceStore(stage / project_path.name),
                    bundle.data["items"]["project_references"],
                    project_choices,
                    project_paths,
                )
                if selected:
                    staged_settings = stage / settings_file_path.name
                    save_settings_file(staged_settings, merged_settings)
        except (OSError, ValueError) as exc:
            message = translate_text(
                "Portable import stopped; review the error before retrying.", active_language()
            )
            if isinstance(exc, PortableImportError) and exc.partially_applied:
                message += "\n\n" + translate_text(
                    "Some selected local files may already have been updated.",
                    active_language(),
                )
            QMessageBox.warning(
                self,
                translate_text("Portable Import", active_language()),
                message + "\n\n" + str(exc),
            )
            return

        # Publish in-memory state after selected files are written.
        if selected:
            self.conf.update(merged_settings)
            self._sync_imported_preferences(merged_settings, selected)
        QMessageBox.information(
            self,
            translate_text("Portable Import", active_language()),
            translate_text(
                "Profiles: {created} created, {merged} merged, {skipped} skipped.",
                active_language(),
            ).format(
                created=outcomes.count("create"),
                merged=outcomes.count("merge"),
                skipped=outcomes.count("skip"),
            )
            + "\n"
            + translate_text(
                "Ignore presets: {count} selected for create/replace.", active_language()
            ).format(count=sum(value in {"create", "merge"} for value in ignore_choices.values()))
            + "\n"
            + translate_text(
                "Project references: {created} created, {merged} replaced, {skipped} skipped.",
                active_language(),
            ).format(
                created=project_outcomes.count("create"),
                merged=project_outcomes.count("merge"),
                skipped=project_outcomes.count("skip"),
            )
            + "\n"
            + (
                translate_text(
                    "Imported preferences: {preferences}. Restart the app to apply theme/language changes.",
                    active_language(),
                ).format(preferences=", ".join(sorted(selected)))
                if selected
                else translate_text("No application preferences changed.", active_language())
            ),
        )

    def _sync_imported_preferences(self: Any, values: dict[str, Any], selected: set[str]) -> None:
        controls = {
            "theme": "theme_input",
            "language": "language_input",
            "new_sync_profile": "new_sync_profile_input",
        }
        for key, name in controls.items():
            widget = getattr(self, name, None)
            if key in selected and widget is not None:
                index = widget.findData(values[key])
                if index >= 0:
                    widget.setCurrentIndex(index)
        for key, name in {
            "eco_tray": "eco_tray_input",
            "tray": "tray_input",
            "alerts": "alert_input",
        }.items():
            widget = getattr(self, name, None)
            if key in selected and widget is not None:
                widget.setChecked(bool(values[key]))
        for key, name in {
            "cpu_alert_on": "cpu_alert_on",
            "cpu_alert_limit": "cpu_alert_limit",
            "ram_alert_on": "ram_alert_on",
            "ram_alert_limit": "ram_alert_limit",
            "alert_hold": "alert_hold",
        }.items():
            widget = getattr(self, name, None)
            if key in selected and widget is not None:
                setter = widget.setChecked if key.endswith("_on") else widget.setValue
                setter(values[key] if key.endswith("_on") else int(values[key]))
        if "favorites" in selected:
            imported = values["favorites"]
            for kind in ("sync", "forward"):
                favorite_ids = set(imported.get(kind, ()))
                self.favorites[kind].clear()
                self.favorites[kind].update(favorite_ids)
                if hasattr(self, "_table_signatures"):
                    self._table_signatures.pop(kind, None)
                    self._table_signatures.pop("dashboard", None)
                if hasattr(self, "snapshot"):
                    table = self.sync_table if kind == "sync" else self.forward_table
                    rows = self.snapshot.sync if kind == "sync" else self.snapshot.forward
                    self.fill_table(table, rows, kind)
                    self.filter_table(kind)
                    self.refresh_detail(kind)

    def save_settings(self: Any) -> None:
        binary = self.binary_edit.text().strip()
        client = MutagenClient(binary, action_planner=self.action_planner)
        if binary and not client.binary:
            QMessageBox.warning(
                self,
                translate_text("Invalid File", active_language()),
                translate_text(
                    "The selected Mutagen CLI file does not exist or is unavailable.",
                    active_language(),
                ),
            )
            return
        binary_changed = client.binary != self.client.binary
        if binary_changed and (
            self.pending_action or self.action_planner.has_active_mutations()
        ):
            language = active_language()
            message = (
                "Před změnou spustitelného souboru Mutagenu dokončete probíhající akci. "
                "Rozpracovaná nastavení nebyla uložena."
                if language.startswith("cs")
                else "Finish the active Mutagen action before changing the executable. "
                "Your draft settings have not been saved."
            )
            QMessageBox.warning(self, translate_text("Save Failed", language), message)
            return
        # Prepare candidate dictionary without mutating active in-memory configuration (M30)
        candidate_conf = dict(self.conf)
        candidate_conf.update(
            binary=binary,
            interval=self.interval_input.value(),
            metric_interval=self.metric_interval_input.currentData(),
            eco_tray=self.eco_tray_input.isChecked(),
            tray=self.tray_input.isChecked(),
            alerts=self.alert_input.isChecked(),
            adaptive_poll=self.adaptive_input.isChecked(),
            adaptive_fast=self.fast_interval_input.value(),
            adaptive_idle=self.idle_interval_input.value(),
            adaptive_quiet=self.quiet_after_input.value(),
            new_sync_profile=self.new_sync_profile_input.currentData(),
            theme=self.theme_input.currentData(),
            language=self.language_input.currentData(),
        )
        try:
            write_settings(candidate_conf)
        except OSError as exc:
            QMessageBox.critical(self, translate_text("Save Failed", active_language()), str(exc))
            return
        # Only after confirmed disk write, commit changes to in-memory configuration
        self.conf.clear()
        self.conf.update(candidate_conf)
        self.adaptive_policy.fast = self.fast_interval_input.value()
        self.adaptive_policy.idle = self.idle_interval_input.value()
        self.adaptive_policy.quiet_after = self.quiet_after_input.value()
        if binary_changed:
            self.client = client
        if not self.demo and binary_changed:
            # Even A → B → A must await a new authoritative observation.
            self.snapshot.sessions_stale = True
        self.apply_theme(self.conf["theme"])
        self.apply_ui_language(self.conf["language"])
        self.poll_backoff.base = max(2, self.interval_input.value())
        self.poll_backoff.observe(True)
        self.update_polling_mode()
        self._version_cache = ("", 0.0, "")
        self._table_signatures.clear()
        self.add_log("Settings saved")
        self.refresh(force=True)

    def browse_binary(self: Any) -> None:
        import sys

        filter_str = (
            translate_text("Executable (*.exe);;All files (*)", active_language())
            if sys.platform == "win32"
            else translate_text("All files (*)", active_language())
        )
        path, _ = QFileDialog.getOpenFileName(
            self,
            translate_text("Select Mutagen CLI", active_language()),
            str(Path.home()),
            filter_str,
        )
        if path:
            self.binary_edit.setText(path)

    def manage_ignore_presets(self: Any) -> None:
        try:
            dialog = IgnorePresetManagerDialog(
                settings_path().with_name("ignore-presets.json"), self
            )
            dialog.exec()
        except (IgnorePresetError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Ignore Presets", active_language()),
                f"Could not open preset manager: {exc}",
            )

    def manage_native_projects(self: Any) -> None:
        if getattr(self, "demo", False):
            return
        from mutaui.projects.native_project import ProjectStoreError

        try:
            dialog = NativeProjectManagerDialog(
                settings_path().with_name("mutagen-projects.json"),
                self,
                executor=MutagenCliExecutor(self.client) if self.client.binary else None,
                audit_path=settings_path().with_name("mutagen-project-actions.jsonl"),
                action_planner=self.action_planner,
            )
            dialog.exec()
        except (ProjectStoreError, OSError) as exc:
            QMessageBox.warning(
                self, translate_text("Native Mutagen Projects", active_language()), str(exc)
            )

    def manage_connection_profiles(self: Any) -> None:
        profile_path = settings_path().with_name("connection-profiles.json")
        try:
            store = ConnectionProfileStore(profile_path)
        except (ProfileStoreError, OSError) as exc:
            QMessageBox.warning(
                self,
                translate_text("Connection Profiles Unavailable", active_language()),
                translate_text(
                    "The local profile file could not be opened and was left unchanged.",
                    active_language(),
                )
                + "\n\n"
                + str(exc),
            )
            return
        dialog = ConnectionProfilesDialog(self, store)
        dialog.exec()

    def manage_ssh_profiles(self: Any) -> None:
        if getattr(self, "demo", False):
            return
        SSHProfileManagerDialog(self).exec()
