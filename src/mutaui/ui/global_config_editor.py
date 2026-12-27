from __future__ import annotations

import difflib
import os
import weakref
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.adapters.yaml_config_editor import (
    ConcurrentConfigChange,
    apply_yaml_edit,
    preview_yaml_text,
)
from mutaui.ui.localization import (
    set_localized_accessible_description,
    set_localized_accessible_name,
    set_localized_text,
    set_localized_title,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, card, dialog_heading, label
from mutaui.ui.worker import submit_background_task


def configure_yaml_view(editor: QPlainTextEdit) -> None:
    editor.setStyleSheet("font-family: Consolas, Menlo, 'DejaVu Sans Mono', monospace;")
    editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    editor.setTabChangesFocus(True)


def show_config_compare_dialog(parent: Any, external_text: str, draft_text: str) -> None:
    language = active_language()
    diff_lines = difflib.unified_diff(
        external_text.splitlines(keepends=True),
        draft_text.splitlines(keepends=True),
        fromfile=translate_text("External file (on disk)", language),
        tofile=translate_text("Your draft (in editor)", language),
    )
    missing_newline = translate_text("No newline at end of file", language)
    diff_text = "".join(
        line if line.endswith("\n") else f"{line}\n\\ {missing_newline}\n" for line in diff_lines
    )
    dialog = QDialog(parent)
    set_localized_title(dialog, "Compare External Config vs Draft")
    layout = QVBoxLayout(dialog)
    summary, summary_layout = card()
    summary_layout.addWidget(dialog_heading("Compare External Config vs Draft"))
    summary_layout.addWidget(
        label(
            "Comparing external file changes on disk against your local editor draft:", muted=True
        )
    )
    layout.addWidget(summary)
    view = QPlainTextEdit(dialog)
    set_localized_accessible_name(view, "YAML differences")
    configure_yaml_view(view)
    view.setPlainText(diff_text or translate_text("No textual differences detected.", language))
    view.setReadOnly(True)
    layout.addWidget(view, 1)
    layout.addWidget(button("Close", dialog.accept), alignment=Qt.AlignmentFlag.AlignRight)
    dialog.resize(720, 520)
    dialog.exec()


def browse_global_config(window: Any) -> None:
    if getattr(window, "demo", False):
        return
    _ensure_yaml_request_tracking(window)
    if window._global_yaml_busy:
        return
    path, _ = QFileDialog.getOpenFileName(
        window,
        translate_text("Select Mutagen global YAML", active_language()),
        str(Path.home()),
        translate_text("YAML files (*.yml *.yaml);;All files (*)", active_language()),
    )
    if path:
        window.global_config_path_input.setText(path)


def _ensure_yaml_request_tracking(window: Any) -> None:
    if getattr(window, "_global_yaml_tracking_ready", False):
        return
    window._global_yaml_tracking_ready = True
    window._global_yaml_request = 0
    window._global_yaml_busy = False
    host_ref = weakref.ref(window)

    def invalidate() -> None:
        host = host_ref()
        if host is not None and not getattr(host, "_global_yaml_programmatic_update", False):
            if getattr(host, "_global_yaml_writing", False):
                return
            host._global_yaml_request += 1
            if host._global_yaml_busy and not getattr(host, "_global_yaml_writing", False):
                host._global_yaml_busy = False
                snapshot = getattr(host, "_global_config_snapshot", None)
                host.global_config_editor.setReadOnly(snapshot is not None and not snapshot.valid)

    def selected_path_changed() -> None:
        invalidate()
        host = host_ref()
        if host is not None:
            _set_yaml_status(host, "Load the selected file to edit it.")

    window.global_config_editor.textChanged.connect(invalidate)
    window.global_config_path_input.textChanged.connect(selected_path_changed)


def _start_yaml_request(window: Any) -> int | None:
    _ensure_yaml_request_tracking(window)
    if window._global_yaml_busy:
        return None
    window._global_yaml_request += 1
    window._global_yaml_busy = True
    window._global_yaml_writing = False
    window.global_config_editor.setReadOnly(True)
    return cast(int, window._global_yaml_request)


def _yaml_request_is_current(
    window: Any, request: int, path: str, draft: str | None = None
) -> bool:
    return (
        request == getattr(window, "_global_yaml_request", -1)
        and path == window.global_config_path_input.text().strip()
        and (draft is None or draft == window.global_config_editor.toPlainText())
    )


def _finish_yaml_request(window: Any, request: int, *, editable: bool = True) -> None:
    if request == getattr(window, "_global_yaml_request", -1):
        window._global_yaml_busy = False
        window._global_yaml_writing = False
        snapshot = getattr(window, "_global_config_snapshot", None)
        window.global_config_editor.setReadOnly(
            not editable or (snapshot is not None and not snapshot.valid)
        )
        window.global_config_path_input.setEnabled(True)


def _set_yaml_text(window: Any, text: str) -> None:
    window._global_yaml_programmatic_update = True
    try:
        window.global_config_editor.setPlainText(text)
    finally:
        window._global_yaml_programmatic_update = False


def _submit_yaml_task(window: Any, request: int, work: Any, on_result: Any, on_error: Any) -> None:
    if getattr(window, "_shutdown_pending", False):
        _finish_yaml_request(window, request)
        return
    try:
        submit_background_task(window, work, on_result, on_error)
    except Exception as exc:
        on_error(str(exc))


def load_global_config(window: Any, *, discard_confirmed: bool = False) -> None:
    if getattr(window, "demo", False):
        return
    _ensure_yaml_request_tracking(window)
    if window._global_yaml_busy:
        return
    path = window.global_config_path_input.text().strip()
    if not path:
        QMessageBox.information(
            window,
            translate_text("Global Mutagen YAML", active_language()),
            translate_text("Choose the config file first.", active_language()),
        )
        return
    snapshot = getattr(window, "_global_config_snapshot", None)
    draft = window.global_config_editor.toPlainText()
    if snapshot is not None and not discard_confirmed:
        baseline = (snapshot.text or "").replace("\r\n", "\n").replace("\r", "\n")
        if draft != baseline:
            generation = window._global_yaml_request
            language = active_language()
            discard = QMessageBox.question(
                window,
                translate_text("Discard unsaved global YAML?", language),
                translate_text(
                    "The editor contains unsaved YAML changes. Discard these edits and load the selected file?",
                    language,
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if (
                discard != QMessageBox.StandardButton.Yes
                or window._global_yaml_busy
                or not _yaml_request_is_current(window, generation, path, draft)
            ):
                return
    request = _start_yaml_request(window)
    assert request is not None
    _set_yaml_status(window, "Loading Mutagen global YAML…")

    def loaded(snapshot: Any) -> None:
        if not _yaml_request_is_current(window, request, path):
            return
        window._global_config_snapshot = snapshot
        if snapshot.text is not None:
            _set_yaml_text(window, snapshot.text)
        window.global_yaml_recovery_button.setEnabled(not snapshot.valid)
        _finish_yaml_request(window, request)
        if not snapshot.valid:
            QMessageBox.warning(
                window,
                translate_text("Invalid Mutagen YAML", active_language()),
                translate_text(
                    "The file stays unchanged. Open read-only recovery to copy its source, repair it outside MutaUI, then load it again."
                    if snapshot.text is not None
                    else "The file stays unchanged. Its text is unavailable; open the original file in an external editor to inspect or repair it.",
                    active_language(),
                ),
            )
        _show_loaded_snapshot(window, path, snapshot)

    def failed(error: str) -> None:
        if not _yaml_request_is_current(window, request, path):
            return
        _finish_yaml_request(window, request)
        _set_yaml_status(window, "Could not load Mutagen config")
        QMessageBox.warning(
            window, translate_text("Could not load Mutagen config", active_language()), error
        )

    _submit_yaml_task(window, request, lambda: load_yaml_file(path), loaded, failed)


def _show_loaded_snapshot(window: Any, path: str, snapshot: Any) -> None:
    if snapshot.valid:
        _set_yaml_status(
            window,
            "YAML loaded. Save writes this file without changing running sessions.",
            translate_text(
                "Loaded {path} · SHA-256 {sha256} · source retained for external-change checks.",
                active_language(),
            ).format(path=path, sha256=snapshot.sha256),
        )
    elif snapshot.text is None:
        _set_yaml_status(
            window,
            "Source text unavailable; preserved editor draft is not loaded source.",
        )
    else:
        _set_yaml_status(
            window,
            translate_text("Invalid source retained unchanged: {error}", active_language()).format(
                error=snapshot.error
            ),
        )


def _set_yaml_status(window: Any, text: str, details: str = "") -> None:
    status = window.global_config_status
    status.setText(translate_text(text, active_language()))
    status.setToolTip(details)
    set_localized_accessible_description(status, details)
    details_button = getattr(window, "global_yaml_details_button", None)
    if details_button is not None:
        details_button.setVisible(bool(details))


def show_global_yaml_file_details(window: Any) -> None:
    details = window.global_config_status.toolTip()
    if not details:
        return
    details_button = window.global_yaml_details_button
    dialog = QMessageBox(window)
    title = translate_text("Global YAML file details", active_language())
    set_localized_title(dialog, "Global YAML file details")
    set_localized_accessible_name(dialog, "Global YAML file details")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(f"{title}\n\n{details}")
    dialog.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    close_button = dialog.addButton(
        translate_text("Close", active_language()), QMessageBox.ButtonRole.AcceptRole
    )
    dialog.setDefaultButton(close_button)
    dialog.exec()
    details_button.setFocus(Qt.FocusReason.OtherFocusReason)


def show_global_yaml_recovery(window: Any) -> None:
    if getattr(window, "demo", False):
        return
    snapshot = getattr(window, "_global_config_snapshot", None)
    if snapshot is None or snapshot.valid:
        return
    dialog = QDialog(window)
    set_localized_title(dialog, "Global YAML recovery")
    layout = QVBoxLayout(dialog)
    summary, summary_layout = card()
    summary_layout.addWidget(dialog_heading("Global YAML recovery"))
    raw_text_available = snapshot.text is not None
    guidance = (
        "This source is read-only. Copy it, repair it in an external editor, then load it again."
        if raw_text_available
        else translate_text(
            "The source text is unavailable here. Open the original file in an external editor to inspect or repair it.",
            active_language(),
        )
    )
    recovery_guidance = label(guidance, muted=True)
    recovery_guidance.setWordWrap(True)
    summary_layout.addWidget(recovery_guidance)
    details = label(
        translate_text("Source path: {path}\\nParse error: {error}", active_language())
        .replace("\\n", "\n")
        .format(
            path=snapshot.source_path or "",
            error=snapshot.error or translate_text("Unknown parse error", active_language()),
        ),
        muted=True,
        size=11,
    )
    details.setTextFormat(Qt.TextFormat.PlainText)
    details.setWordWrap(True)
    details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    summary_layout.addWidget(details)
    layout.addWidget(summary)
    raw_source = QPlainTextEdit(dialog)
    raw_source.setObjectName("globalYamlRecoverySource")
    configure_yaml_view(raw_source)
    raw_source.setPlainText(snapshot.text if raw_text_available else "")
    raw_source.setReadOnly(True)
    set_localized_accessible_name(raw_source, "Raw Mutagen YAML source")
    layout.addWidget(raw_source, 1)
    actions = QHBoxLayout()
    actions.addStretch(1)
    copy_button = button(
        "Copy raw YAML", lambda: QApplication.clipboard().setText(snapshot.text or "")
    )
    copy_button.setObjectName("copyGlobalYamlRecovery")
    set_localized_accessible_name(copy_button, "Copy raw YAML")
    copy_button.setEnabled(raw_text_available)
    actions.addWidget(copy_button)
    close_button = button("Close", dialog.accept)
    actions.addWidget(close_button)
    layout.addLayout(actions)
    close_button.setDefault(True)
    dialog.resize(720, 520)
    dialog.exec()


def preview_global_config(window: Any) -> None:
    if getattr(window, "demo", False):
        return
    _ensure_yaml_request_tracking(window)
    if window._global_yaml_busy:
        return
    snapshot = getattr(window, "_global_config_snapshot", None)
    if snapshot is None:
        QMessageBox.information(
            window,
            translate_text("Global Mutagen YAML", active_language()),
            translate_text("Load a config file first.", active_language()),
        )
        return
    path = window.global_config_path_input.text().strip()
    source_path = getattr(snapshot, "source_path", None) or getattr(snapshot, "path", None)
    if source_path and os.path.normcase(os.path.abspath(path)) != os.path.normcase(
        os.path.abspath(source_path)
    ):
        QMessageBox.information(
            window,
            translate_text("Global Mutagen YAML", active_language()),
            translate_text(
                "The selected path differs from the loaded source. Load it again before editing.",
                active_language(),
            ),
        )
        return
    draft = window.global_config_editor.toPlainText()
    request = _start_yaml_request(window)
    assert request is not None

    def preview_ready(preview: Any) -> None:
        if not _yaml_request_is_current(window, request, path, draft):
            _finish_yaml_request(window, request)
            return
        _finish_yaml_request(window, request)
        review = QMessageBox(window)
        set_localized_title(review, "Review Mutagen YAML changes")
        review.setTextFormat(Qt.TextFormat.PlainText)
        review.setText(path)
        review.setInformativeText(
            "Zkontrolujte rozdíly v podrobnostech. Uložení přepíše soubor bez zálohy."
            if active_language().startswith("cs")
            else "Check the changes in Details. Saving replaces the file without a backup."
        )
        review.setDetailedText(preview.diff)
        save = review.addButton(
            translate_text("Save reviewed changes", active_language()),
            QMessageBox.ButtonRole.AcceptRole,
        )
        cancel = review.addButton(
            translate_text("Cancel", active_language()), QMessageBox.ButtonRole.RejectRole
        )
        review.setDefaultButton(cancel)
        review.setEscapeButton(cancel)
        review.exec()
        if review.clickedButton() is save:
            _save_yaml_preview(window, request, path, draft, preview)

    def preview_failed(error: str) -> None:
        if not _yaml_request_is_current(window, request, path, draft):
            _finish_yaml_request(window, request)
            return
        _finish_yaml_request(window, request)
        QMessageBox.warning(
            window, translate_text("Invalid Mutagen YAML", active_language()), error
        )

    _submit_yaml_task(
        window, request, lambda: preview_yaml_text(snapshot, draft), preview_ready, preview_failed
    )


def _save_yaml_preview(window: Any, request: int, path: str, draft: str, preview: Any) -> None:
    if not _yaml_request_is_current(window, request, path, draft):
        return
    window._global_yaml_busy = True
    window._global_yaml_writing = True
    _set_yaml_status(window, "Saving Mutagen global YAML…")
    window.global_config_editor.setReadOnly(True)
    window.global_config_path_input.setEnabled(False)

    def save_and_reload() -> tuple[Any, Any, Any, str | None]:
        try:
            result = apply_yaml_edit(preview, keep_backup=False)
        except ConcurrentConfigChange as collision:
            return None, None, collision, None
        try:
            reloaded = load_yaml_file(result.path)
        except Exception as exc:
            return result, None, None, str(exc)
        return result, reloaded, None, None

    def saved(payload: tuple[Any, Any, Any, str | None]) -> None:
        if request != getattr(window, "_global_yaml_request", -1):
            return
        result, reloaded, collision, reload_error = payload
        if collision is not None:
            _finish_yaml_request(window, request)
            if _yaml_request_is_current(window, request, path, draft):
                _handle_yaml_conflict(window, collision)
            return
        if reload_error is not None:
            _finish_yaml_request(window, request)
            _set_yaml_status(
                window,
                translate_text(
                    "Saved to {path}, but could not reload the file. The editor still contains your draft, which is not verified as the current source: {error}",
                    active_language(),
                ).format(path=result.path, error=reload_error),
            )
            return
        if not reloaded.valid:
            window._global_config_snapshot = reloaded
            window.global_yaml_recovery_button.setEnabled(True)
            _finish_yaml_request(window, request)
            _set_yaml_status(
                window,
                translate_text(
                    "Saved to {path}, but the reloaded source is invalid: {error}. The editor still contains your draft, not loaded source.",
                    active_language(),
                ).format(path=result.path, error=reloaded.error),
            )
            return
        if reloaded.sha256 != result.new_sha256:
            window._global_config_snapshot = reloaded
            window.global_yaml_recovery_button.setEnabled(False)
            _finish_yaml_request(window, request)
            message = translate_text(
                "The file changed after save and before reload. Your draft was kept; the current file was not overwritten.",
                active_language(),
            )
            _set_yaml_status(window, message)
            QMessageBox.warning(
                window,
                translate_text("Mutagen config changed", active_language()),
                message,
            )
            return
        window._global_config_snapshot = reloaded
        reloaded_text = reloaded.text or ""
        normalized_text = reloaded_text.replace("\r\n", "\n").replace("\r", "\n")
        if window.global_config_editor.toPlainText() != normalized_text:
            _set_yaml_text(window, reloaded_text)
        window.global_yaml_recovery_button.setEnabled(not reloaded.valid)
        _finish_yaml_request(window, request)
        _set_yaml_status(
            window,
            "Saved safely.",
            translate_text(
                "Saved changes to {path}.",
                active_language(),
            ).format(path=result.path),
        )

    def save_failed(error: str) -> None:
        if request != getattr(window, "_global_yaml_request", -1):
            return
        _finish_yaml_request(window, request)
        _set_yaml_status(window, "Could not save Mutagen config")
        QMessageBox.warning(
            window, translate_text("Could not save Mutagen config", active_language()), error
        )

    _submit_yaml_task(window, request, save_and_reload, saved, save_failed)


def _handle_yaml_conflict(window: Any, collision: ConcurrentConfigChange) -> None:
    _ensure_yaml_request_tracking(window)
    generation = window._global_yaml_request
    path = window.global_config_path_input.text().strip()
    draft = window.global_config_editor.toPlainText()

    def current() -> bool:
        return not window._global_yaml_busy and _yaml_request_is_current(
            window, generation, path, draft,
        )

    while current():
        choice = QMessageBox(window)
        set_localized_title(choice, "Mutagen config changed")
        choice.setIcon(QMessageBox.Icon.Warning)
        set_localized_text(choice, "Another tool changed this file. Choose how to continue.")
        choice.setDetailedText(
            collision.latest.error
            or (
                collision.latest.text
                if collision.latest.text is not None
                else "Latest source unavailable."
            )
        )
        compare_button = None
        merge_button = None
        reload_button = choice.addButton(
            translate_text("Reload external changes", active_language()),
            QMessageBox.ButtonRole.AcceptRole,
        )
        if collision.latest.text is not None:
            compare_button = choice.addButton(
                translate_text("Compare with draft", active_language()),
                QMessageBox.ButtonRole.ActionRole,
            )
            if collision.latest.valid:
                merge_button = choice.addButton(
                    translate_text("Keep draft and merge manually", active_language()),
                    QMessageBox.ButtonRole.ActionRole,
                )
        cancel_button = choice.addButton(
            translate_text("Cancel", active_language()), QMessageBox.ButtonRole.RejectRole
        )
        choice.setDefaultButton(cancel_button)
        choice.exec()
        clicked = choice.clickedButton()
        choice.deleteLater()
        if not current():
            return
        if clicked is reload_button:
            load_global_config(window, discard_confirmed=True)
            return
        if compare_button is not None and clicked is compare_button:
            # Comparing is read-only. Keep the loaded baseline and exact draft;
            # only an explicit merge rebinds the draft to the external version.
            show_config_compare_dialog(window, collision.latest.text, draft)
            if not current():
                return
            _set_yaml_status(
                window,
                (
                    "Externí verze porovnána. Koncept i načtený zdroj zůstaly beze změny."
                    if active_language().startswith("cs")
                    else "External version compared. Draft and loaded source are unchanged."
                ),
            )
            continue
        if merge_button is not None and clicked is merge_button:
            window._global_config_snapshot = collision.latest
            _set_yaml_status(
                window,
                "External version loaded as the new baseline. Draft retained; merge manually, review the new diff, then save.",
            )
        else:
            _set_yaml_status(
                window,
                (
                    "Soubor se změnil na disku. Koncept zůstal zachován; před dalším uložením zkontrolujte konflikt."
                    if active_language().startswith("cs")
                    else "The file changed on disk. Your draft was kept; review the conflict before retrying."
                ),
            )
        return
