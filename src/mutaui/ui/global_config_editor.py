from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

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
    InvalidConfigForWrite,
    apply_yaml_edit,
    preview_yaml_text,
)
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_text,
    set_localized_title,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, card, label


def configure_yaml_view(editor: QPlainTextEdit) -> None:
    editor.setStyleSheet("font-family: Consolas, Menlo, 'DejaVu Sans Mono', monospace;")
    editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    editor.setTabChangesFocus(True)


def show_config_compare_dialog(parent: Any, external_text: str, draft_text: str) -> None:
    language = active_language()
    diff_lines = list(
        difflib.unified_diff(
            external_text.splitlines(keepends=True),
            draft_text.splitlines(keepends=True),
            fromfile=translate_text("External file (on disk)", language),
            tofile=translate_text("Your draft (in editor)", language),
        )
    )
    diff_text = "".join(diff_lines) or translate_text("No textual differences detected.", language)
    dialog = QDialog(parent)
    set_localized_title(dialog, "Compare External Config vs Draft")
    layout = QVBoxLayout(dialog)
    summary, summary_layout = card()
    summary_layout.addWidget(label("Compare External Config vs Draft", size=18, bold=True))
    summary_layout.addWidget(
        label(
            "Comparing external file changes on disk against your local editor draft:", muted=True
        )
    )
    layout.addWidget(summary)
    view = QPlainTextEdit(dialog)
    set_localized_accessible_name(view, "YAML differences")
    configure_yaml_view(view)
    view.setPlainText(diff_text)
    view.setReadOnly(True)
    layout.addWidget(view, 1)
    layout.addWidget(button("Close", dialog.accept), alignment=Qt.AlignmentFlag.AlignRight)
    dialog.resize(720, 520)
    dialog.exec()


def browse_global_config(window: Any) -> None:
    path, _ = QFileDialog.getOpenFileName(
        window,
        translate_text("Select Mutagen global YAML", active_language()),
        str(Path.home()),
        translate_text("YAML files (*.yml *.yaml);;All files (*)", active_language()),
    )
    if path:
        window.global_config_path_input.setText(path)


def load_global_config(window: Any) -> None:
    path = window.global_config_path_input.text().strip()
    if not path:
        QMessageBox.information(
            window,
            translate_text("Global Mutagen YAML", active_language()),
            translate_text("Choose the config file first.", active_language()),
        )
        return
    snapshot = load_yaml_file(path)
    window._global_config_snapshot = snapshot
    window.global_config_editor.setPlainText(snapshot.text or "")
    window.global_config_editor.setReadOnly(not snapshot.valid)
    window.global_yaml_recovery_button.setEnabled(not snapshot.valid)
    if snapshot.valid:
        window.global_config_status.setText(
            translate_text(
                "Loaded {path} · SHA-256 {sha256} · source retained for collision checks.",
                active_language(),
            ).format(path=path, sha256=snapshot.sha256)
        )
    else:
        window.global_config_status.setText(
            translate_text("Invalid source retained unchanged: {error}", active_language()).format(
                error=snapshot.error
            )
        )
        QMessageBox.warning(
            window,
            translate_text("Invalid Mutagen YAML", active_language()),
            translate_text(
                "The file stays unchanged. Open read-only recovery to copy its source, repair it outside MutaUI, then load it again.",
                active_language(),
            ),
        )


def show_global_yaml_recovery(window: Any) -> None:
    snapshot = getattr(window, "_global_config_snapshot", None)
    if snapshot is None or snapshot.valid:
        return
    dialog = QDialog(window)
    set_localized_title(dialog, "Global YAML recovery")
    layout = QVBoxLayout(dialog)
    summary, summary_layout = card()
    summary_layout.addWidget(label("Global YAML recovery", size=18, bold=True))
    summary_layout.addWidget(
        label(
            "This source is read-only. Copy it, repair it in an external editor, then load it again.",
            muted=True,
        )
    )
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
    details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    summary_layout.addWidget(details)
    layout.addWidget(summary)
    raw_source = QPlainTextEdit(dialog)
    raw_source.setObjectName("globalYamlRecoverySource")
    configure_yaml_view(raw_source)
    raw_source.setPlainText(snapshot.text or "")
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
    actions.addWidget(copy_button)
    close_button = button("Close", dialog.accept)
    actions.addWidget(close_button)
    layout.addLayout(actions)
    close_button.setDefault(True)
    dialog.resize(720, 520)
    dialog.exec()


def preview_global_config(window: Any) -> None:
    snapshot = getattr(window, "_global_config_snapshot", None)
    if snapshot is None:
        QMessageBox.information(
            window,
            translate_text("Global Mutagen YAML", active_language()),
            translate_text("Load a config file first.", active_language()),
        )
        return
    try:
        preview = preview_yaml_text(snapshot, window.global_config_editor.toPlainText())
    except InvalidConfigForWrite as exc:
        QMessageBox.warning(
            window, translate_text("Invalid Mutagen YAML", active_language()), str(exc)
        )
        return
    confirm = QMessageBox(window)
    set_localized_title(confirm, "Review Mutagen YAML changes")
    confirm.setIcon(QMessageBox.Icon.Question)
    confirm.setTextFormat(Qt.TextFormat.PlainText)
    raw_path = getattr(snapshot, "source_path", None) or getattr(snapshot, "path", None)
    snapshot_path = Path(raw_path) if raw_path is not None else (Path.home() / ".mutagen.yml")
    backup_target = snapshot_path.with_name(f"{snapshot_path.name}.bak")
    confirm_text = translate_text(
        "Target: {target}\n"
        "Backup: {backup}\n\n"
        "Scope: Global configuration defines defaults for newly created sessions and projects. "
        "Currently running sessions will continue using their active configuration and are not changed. "
        "Save creates a backup and atomically replaces the file.",
        active_language(),
    ).format(target=snapshot_path, backup=backup_target)
    confirm.setText(confirm_text)
    confirm.setDetailedText(preview.diff or translate_text("No changes.", active_language()))
    apply_button = confirm.addButton(
        translate_text("Save reviewed changes", active_language()),
        QMessageBox.ButtonRole.AcceptRole,
    )
    cancel_button = confirm.addButton(
        translate_text("Cancel", active_language()), QMessageBox.ButtonRole.RejectRole
    )
    confirm.setDefaultButton(cancel_button)
    confirm.exec()
    if confirm.clickedButton() is not apply_button:
        return
    try:
        result = apply_yaml_edit(preview)
    except ConcurrentConfigChange as collision:
        choice = QMessageBox(window)
        set_localized_title(choice, "Mutagen config changed")
        choice.setIcon(QMessageBox.Icon.Warning)
        set_localized_text(choice, "Another tool changed this file. Choose how to continue.")
        choice.setDetailedText(
            collision.latest.error or collision.latest.text or "Latest source unavailable."
        )
        reload_button = choice.addButton(
            translate_text("Reload external changes", active_language()),
            QMessageBox.ButtonRole.AcceptRole,
        )
        compare_button = choice.addButton(
            translate_text("Compare with draft", active_language()),
            QMessageBox.ButtonRole.ActionRole,
        )
        merge_button = choice.addButton(
            translate_text("Keep draft and merge manually", active_language()),
            QMessageBox.ButtonRole.ActionRole,
        )
        cancel_button = choice.addButton(
            translate_text("Cancel", active_language()), QMessageBox.ButtonRole.RejectRole
        )
        choice.setDefaultButton(cancel_button)
        choice.exec()
        if choice.clickedButton() is reload_button:
            window.load_global_config()
        elif choice.clickedButton() is compare_button:
            show_config_compare_dialog(
                window,
                collision.latest.text or "",
                window.global_config_editor.toPlainText(),
            )
            if collision.latest.valid:
                window._global_config_snapshot = collision.latest
                set_localized_text(
                    window.global_config_status,
                    "External version compared. Draft retained; merge manually, review the new diff, then save.",
                )
        elif choice.clickedButton() is merge_button and collision.latest.valid:
            window._global_config_snapshot = collision.latest
            set_localized_text(
                window.global_config_status,
                "External version loaded as the new baseline. Draft retained; merge manually, review the new diff, then save.",
            )
        return
    except (OSError, InvalidConfigForWrite) as exc:
        QMessageBox.warning(
            window, translate_text("Could not save Mutagen config", active_language()), str(exc)
        )
        return
    window._global_config_snapshot = load_yaml_file(result.path)
    window.global_config_editor.setPlainText(window._global_config_snapshot.text or "")
    window.global_config_status.setText(
        translate_text(
            "Saved safely. Backup: {backup} · new SHA-256 {sha256}", active_language()
        ).format(backup=result.backup_path, sha256=result.new_sha256)
    )
