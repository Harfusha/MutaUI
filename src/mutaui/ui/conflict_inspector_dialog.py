"""Read-only Qt view for conflicts present in the latest native snapshots."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import mkdtemp
from threading import Event

from PySide6.QtCore import (
    QEvent,
    QMetaObject,
    QObject,
    QProcess,
    QRunnable,
    QSignalBlocker,
    Qt,
    QThreadPool,
    QUrl,
    Signal,
)
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mutaui.domain.models import Endpoint, SessionSnapshot
from mutaui.services.conflict_inspector import (
    ConflictChange,
    ConflictRecord,
    conflicts_for_snapshot,
    filter_conflicts,
    safe_local_conflict_path,
)
from mutaui.services.conflict_recommendations import (
    RECOMMENDATIONS_ENABLED,
    ConflictRecommendationPolicy,
    RecommendationPolicyError,
    load_recommendation_policy,
    load_recommendation_policy_snapshot,
    recommend_conflict_choice,
    save_recommendation_policy,
)
from mutaui.services.conflict_recovery_journal import (
    RecoveryJournalInspection,
    inspect_recovery_journal,
)
from mutaui.services.conflict_resolver import (
    MANUAL_RESOLUTION_DISABLED_REASON,
    MANUAL_RESOLUTION_ENABLED,
    MANUAL_RESOLUTION_NOTICE,
    PendingManualRecovery,
    PendingManualRecoveryScan,
    manual_resolution_winners,
    scan_pending_manual_recovery,
)
from mutaui.services.diff_integration import (
    DiffIntegrationError,
    copy_local_conflict_for_diff,
    external_diff_arguments,
)
from mutaui.services.remote_inspector import (
    ParamikoRemoteInspector,
    RemoteInspectionArtifact,
    RemoteInspectionRequest,
)
from mutaui.ui.conflict_recommendations_dialog import ConflictRecommendationsDialog
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.widgets.basic import button, label, scroll_page, titled_dialog_layout
from mutaui.ui.widgets.flow_layout import FlowLayout


def _text(value: str) -> str:
    return translate_text(value, active_language())


class _InspectionSignals(QObject):
    completed = Signal(object, object)


class _InspectionTask(QRunnable):
    def __init__(self, request: RemoteInspectionRequest) -> None:
        super().__init__()
        self.request: RemoteInspectionRequest | None = request
        self.cancel_event = Event()
        self.signals: _InspectionSignals | None = _InspectionSignals()

    def run(self) -> None:
        request = self.request
        signals = self.signals
        if request is None or signals is None:
            return
        try:
            result = ParamikoRemoteInspector().inspect(
                request,
                consent=True,
                cancel_event=self.cancel_event,
            )
        except Exception as exc:
            signals.completed.emit(None, exc)
        else:
            signals.completed.emit(result, None)


@dataclass(frozen=True, slots=True)
class _RecoveryScanResult:
    journal: RecoveryJournalInspection | None
    manual: PendingManualRecoveryScan | None


class _RecoveryTask(QRunnable):
    def __init__(self, path: Path, *, scan_manual: bool) -> None:
        super().__init__()
        self.path = path
        self.scan_manual = scan_manual
        self.signals = _InspectionSignals()

    def run(self) -> None:
        journal: RecoveryJournalInspection | None
        try:
            try:
                self.path.lstat()
            except FileNotFoundError:
                journal = RecoveryJournalInspection({}, (), ())
            else:
                journal = inspect_recovery_journal(self.path)
        except Exception:
            journal = None
        manual: PendingManualRecoveryScan | None = PendingManualRecoveryScan(())
        if self.scan_manual:
            try:
                manual = scan_pending_manual_recovery()
            except Exception:
                manual = None
        self.signals.completed.emit(_RecoveryScanResult(journal, manual), None)


def _changes_text(changes: tuple[ConflictChange, ...]) -> str:
    if not changes:
        return _text("No change details reported")
    return "\n".join(f"{change.kind}: {change.path}" for change in changes)


class ConflictInspectorDialog(QDialog):
    """Displays native conflict metadata and opens only contained local paths."""

    def __init__(
        self,
        snapshots: Sequence[SessionSnapshot],
        parent: QWidget | None = None,
        *,
        audit_path: str | Path | None = None,
        recommendation_path: str | Path | None = None,
        recommendation_policy: ConflictRecommendationPolicy | None = None,
        on_manual_resolution: Callable[[ConflictRecord], bool] | None = None,
        recovery_path: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(_text("Conflict Inspector"))
        available = self.screen().availableGeometry()
        width = max(320, min(1500, int(available.width() * 0.88), available.width() - 32))
        height = max(320, min(900, int(available.height() * 0.88), available.height() - 48))
        self.resize(width, height)
        self._snapshots = {item.identity.identifier: item for item in snapshots}
        self._records = tuple(
            record for snapshot in snapshots for record in conflicts_for_snapshot(snapshot)
        )
        self._visible_records: tuple[ConflictRecord, ...] = ()
        self._audit_path = Path(audit_path) if audit_path is not None else None
        self._on_manual_resolution = on_manual_resolution
        self._recommendation_path = (
            Path(recommendation_path) if recommendation_path is not None else None
        )
        self._recommendation_load_error: str | None = None
        if recommendation_policy is not None:
            self._recommendation_policy = recommendation_policy
        elif self._recommendation_path is not None:
            try:
                self._recommendation_policy = load_recommendation_policy(self._recommendation_path)
            except RecommendationPolicyError as exc:
                self._recommendation_policy = ConflictRecommendationPolicy(())
                self._recommendation_load_error = str(exc)
        else:
            self._recommendation_policy = ConflictRecommendationPolicy(())
        self._remote_artifact: RemoteInspectionArtifact | None = None
        self._remote_artifact_side: str | None = None
        self._remote_artifact_target: tuple[str, str] | None = None
        self._inspection_task: _InspectionTask | None = None
        self._inspection_connection: QMetaObject.Connection | None = None
        self._inspection_target: tuple[str, str] | None = None
        self._inspection_side: str | None = None
        self._close_pending = False
        self._diff_process: QProcess | None = None
        self._inspection_pool = QThreadPool(self)
        self._inspection_pool.setMaxThreadCount(2)
        self._recovery_task: _RecoveryTask | None = None
        self._recovery_inspection = RecoveryJournalInspection({}, (), ())
        self._recovery_path = Path(recovery_path) if recovery_path is not None else None
        self._manual_recovery_directories: tuple[PendingManualRecovery, ...] = ()
        self._recovery_pending = self._recovery_path is not None
        self._recovery_connection: QMetaObject.Connection | None = None
        self._recovery_records: dict[str, dict[str, str]] = {}

        root_layout = titled_dialog_layout(self, "Conflict Inspector")
        root_layout.setSpacing(8)
        content = QWidget()
        content.setObjectName("scrollbody")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.manual_write_notice = label(
            _text(
                MANUAL_RESOLUTION_NOTICE
                if MANUAL_RESOLUTION_ENABLED
                else MANUAL_RESOLUTION_DISABLED_REASON
            ),
            muted=True,
        )
        self.manual_write_notice.setWordWrap(True)
        layout.addWidget(self.manual_write_notice)
        self.recovery_status = QLabel()
        self.recovery_status.setTextFormat(Qt.TextFormat.PlainText)
        self.recovery_status.setWordWrap(True)
        self.recovery_status.hide()
        self.recovery_button = QPushButton(_text("Review interrupted operations…"))
        self.recovery_button.hide()
        self.recovery_button.clicked.connect(self._show_recovery_records)
        layout.addWidget(self.recovery_status)
        layout.addWidget(self.recovery_button)
        sync_snapshots = [snapshot for snapshot in snapshots if snapshot.identity.kind == "sync"]
        current_snapshots = [snapshot for snapshot in sync_snapshots if not snapshot.stale_reason]
        excluded = sum(
            value
            for snapshot in current_snapshots
            if isinstance((value := snapshot.native_config.get("excludedConflicts")), int)
            and not isinstance(value, bool)
            and value > 0
        )
        if not current_snapshots:
            empty_status = "Current sync status is unavailable. Refresh sessions and try again."
        elif excluded or any(snapshot.conflicts for snapshot in current_snapshots):
            empty_status = "No reported conflict entries are available to inspect."
        else:
            empty_status = "No active file conflicts were reported in the available snapshots."
        self._empty_status = _text(empty_status)
        notes = []
        if current_snapshots and len(current_snapshots) < len(sync_snapshots):
            notes.append(_text("Some sync sessions have stale status. Refresh to check them."))
        if excluded:
            notes.append(
                _text("The native list omitted {count} additional conflict(s).").format(
                    count=excluded
                )
            )
        if notes:
            source_note = label("", muted=True)
            source_note.setText(" ".join(notes))
            source_note.setWordWrap(True)
            layout.addWidget(source_note)

        self.results_status = label("", bold=True)
        self.results_status.setWordWrap(True)
        if not self._records:
            layout.addWidget(self.results_status)

        self.recommendation_status = QLabel()
        self.recommendation_status.setObjectName("muted")
        self.recommendation_status.setWordWrap(True)
        self.manage_recommendations = QPushButton(_text("Advice rules…"))
        self.manage_recommendations.setAccessibleName(_text("Manage advice rules"))
        self.manage_recommendations.setEnabled(self._recommendation_path is not None)
        if self._recommendation_path is None:
            self.manage_recommendations.setToolTip(
                _text("An app settings location is required to save advice rules.")
            )
        self.manage_recommendations.clicked.connect(self._manage_recommendations)
        advice_row = FlowLayout()
        advice_row.addWidget(self.recommendation_status)
        advice_row.addWidget(self.manage_recommendations)
        layout.addLayout(advice_row)

        filters = FlowLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(_text("Filter by session or relative path"))
        self.search.setAccessibleName(self.search.placeholderText())
        self.session_filter = QComboBox()
        self.session_filter.addItem(_text("All Sessions"), "")
        self.session_filter.setAccessibleName(_text("Filter conflicts by session"))
        self.session_filter.setMinimumContentsLength(12)
        self.session_filter.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        sessions = {(record.session_name, record.session_identifier) for record in self._records}
        name_counts = Counter(name.casefold() for name, _ in sessions)
        self._session_labels = {
            identifier: f"{name} ({identifier})" if name_counts[name.casefold()] > 1 else name
            for name, identifier in sessions
        }
        for name, identifier in sorted(sessions, key=lambda item: (item[0].casefold(), item[1])):
            self.session_filter.addItem(self._session_labels[identifier], identifier)
            self.session_filter.setItemData(
                self.session_filter.count() - 1, identifier, Qt.ItemDataRole.ToolTipRole
            )
        filters.addWidget(self.search)
        filters.addWidget(self.session_filter)
        self.clear_filters = button("Clear filters", self._clear_filters, kind="quiet")
        filters.addWidget(self.clear_filters)
        layout.addLayout(filters)

        if self._records:
            layout.addWidget(self.results_status)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            (_text("Conflict path"), _text("Session"), "ALPHA", "BETA")
        )
        self.table.setAccessibleName(_text("Conflict list"))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(1, 150)
        self.table.setMinimumHeight(92)
        layout.addWidget(self.table, 2)

        details_row = FlowLayout()
        details_heading = label("Conflict details", bold=True)
        details_heading.setWordWrap(True)
        details_row.addWidget(details_heading)
        self.copy_details_button = button("Copy details", self._copy_details)
        self.copy_details_button.setEnabled(False)
        self.copy_details_button.setToolTip(
            _text("Copies conflict paths and session details; review before sharing.")
        )
        details_row.addWidget(self.copy_details_button)
        layout.addLayout(details_row)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName(_text("Conflict details"))
        self.details.setMinimumHeight(200)
        layout.addWidget(self.details, 1)

        self.open_alpha = button("Open ALPHA")
        self.open_beta = button("Open BETA")
        self.inspect_alpha = button("Fetch ALPHA…")
        self.inspect_beta = button("Fetch BETA…")
        inspect_tip = _text(
            "Read one remote file over SFTP with a chosen private key and trusted host key. "
            "No remote writes; 2 MiB limit; temporary copy is deleted when this window closes."
        )
        self.inspect_alpha.setToolTip(inspect_tip)
        self.inspect_beta.setToolTip(inspect_tip)
        self.open_remote_copy = button("Open copy")
        self.compare_remote_local = button("Compare…")
        self.compare_remote_local.setAccessibleName(_text("Compare with local copy…"))
        self.resolve_selected = button("Review manual resolution…", kind="danger")
        self.resolve_selected.setAccessibleName(_text("Resolve selected conflict"))
        self.resolve_selected.setVisible(
            MANUAL_RESOLUTION_ENABLED and self._on_manual_resolution is not None
        )
        self.resolve_selected.setToolTip(
            _text("Choose the winner; MutaUI replaces only the other local copy.")
            if MANUAL_RESOLUTION_ENABLED
            else _text(MANUAL_RESOLUTION_DISABLED_REASON)
        )
        self.open_remote_copy.setToolTip(_text("Open the temporary read-only SSH preview."))
        close = button("Close")
        self.open_alpha.clicked.connect(lambda: self._open_selected("alpha"))
        self.open_beta.clicked.connect(lambda: self._open_selected("beta"))
        self.inspect_alpha.clicked.connect(lambda: self._inspect_selected_remote("alpha"))
        self.inspect_beta.clicked.connect(lambda: self._inspect_selected_remote("beta"))
        self.open_remote_copy.clicked.connect(self._open_remote_copy)
        self.compare_remote_local.clicked.connect(self._compare_remote_with_local)
        self.resolve_selected.clicked.connect(self._resolve_selected)
        close.clicked.connect(self.close)
        empty_controls: list[QWidget] = [
            self.search,
            self.session_filter,
            self.clear_filters,
            self.table,
            details_heading,
            self.details,
        ]
        for heading, buttons in (
            ("Local files", (self.open_alpha, self.open_beta)),
            (
                "Remote preview",
                (
                    self.inspect_alpha,
                    self.inspect_beta,
                    self.open_remote_copy,
                    self.compare_remote_local,
                ),
            ),
        ):
            actions = FlowLayout()
            action_heading = label(heading, bold=True)
            actions.addWidget(action_heading)
            empty_controls.append(action_heading)
            for action in buttons:
                actions.addWidget(action)
                empty_controls.append(action)
            layout.addLayout(actions)
        self.preview_status = label("", muted=True)
        self.preview_status.setWordWrap(True)
        layout.addWidget(self.preview_status)
        root_layout.addWidget(scroll_page(content), 1)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(self.resolve_selected)
        footer.addWidget(close)
        root_layout.addLayout(footer)
        for action in self.findChildren(QPushButton):
            action.setAutoDefault(False)
        self._update_recommendation_status()

        self.search.textChanged.connect(self._refresh)
        self.session_filter.currentIndexChanged.connect(self._refresh)
        self.table.itemSelectionChanged.connect(self._show_details)
        self._refresh()
        if self._records:
            self.search.setFocus()
        else:
            for control in empty_controls:
                control.hide()
            layout.addStretch(1)
            close.setFocus()
        if self._recovery_path is not None:
            self.recovery_status.setText(_text("Checking interrupted conflict operations…"))
            self.recovery_status.show()
            task = _RecoveryTask(self._recovery_path, scan_manual=MANUAL_RESOLUTION_ENABLED)
            self._recovery_task = task
            self._recovery_connection = task.signals.completed.connect(self._recovery_completed)
            self._inspection_pool.start(task)

    def _recovery_completed(self, records: object, error: object) -> None:
        task = self._recovery_task
        if task is None:
            return
        self._recovery_task = None
        self._recovery_pending = False
        if self._recovery_connection is not None:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(self._recovery_connection)
            self._recovery_connection = None
        task.signals.deleteLater()
        if self._close_pending:
            self.close()
            return
        result = records if error is None and isinstance(records, _RecoveryScanResult) else None
        journal = result.journal if result is not None else None
        manual = result.manual if result is not None else None
        messages: list[str] = []
        if isinstance(journal, RecoveryJournalInspection):
            self._recovery_inspection = journal
            self._recovery_records = journal.records
        else:
            messages.append(
                _text("Recovery records could not be read; inspect them before resuming sync.")
                + "\n"
                + str(self._recovery_path)
            )
        if isinstance(manual, PendingManualRecoveryScan):
            self._manual_recovery_directories = manual.directories
        if task.scan_manual and (
            not isinstance(manual, PendingManualRecoveryScan) or manual.incomplete
        ):
            messages.append(
                _text("Temporary recovery folders could not all be checked; inspect them before resuming sync.")
            )
        review_available = bool(
            self._recovery_inspection.records
            or self._recovery_inspection.issues
            or self._recovery_inspection.pending
            or self._manual_recovery_directories
        )
        if review_available:
            messages.append(
                _text("Interrupted conflict operations need review. Keep affected sync sessions paused.")
            )
        self.recovery_status.setText("\n".join(messages))
        self.recovery_status.setVisible(bool(messages))
        self.recovery_button.setVisible(review_available)
        self._update_manual_resolution_action(self._selected())

    def _show_recovery_records(self) -> None:
        lines = [
            _text(
                "Automatic recovery is not available here. Keep affected sessions paused while you "
                "review these paths and files."
            )
        ]
        for issue in self._recovery_inspection.issues:
            lines.append(f"{_text('Unreadable recovery entry')}: {issue.name}: {issue.message}")
        for name in self._recovery_inspection.pending:
            lines.append(f"{_text('Unfinished recovery record')}: {name}")
        for name, record in self._recovery_records.items():
            if record.get("proposal_device") == "0" or record.get("proposal_inode") == "0":
                lines.append(
                    _text("Preparation interrupted before the proposed file was identified.")
                )
            lines.append(
                "\n"
                + "\n".join(
                    (
                        f"{_text('Record')}: {name}",
                        f"{_text('Session')}: {record['session']}",
                        f"{_text('Target')}: {record['target']}",
                        f"{_text('Quarantine')}: {record['quarantine']}",
                        f"{_text('Proposed file')}: {record['proposal']}",
                        f"{_text('Backup folder')}: {record['backup']}",
                    )
                )
            )
        for item in self._manual_recovery_directories:
            lines.append("\n" + _text("Interrupted manual conflict resolution"))
            lines.append(f"{_text('Temporary recovery folder')}: {item.directory}")
            if item.session_identifier:
                lines.append(f"{_text('Session')}: {item.session_identifier}")
            if item.relative_path:
                lines.append(f"{_text('Conflict path')}: {item.relative_path}")
            if item.winner:
                lines.append(f"{_text('Winning copy')}: {item.winner.upper()}")
            if not (item.session_identifier and item.relative_path and item.winner):
                lines.append(
                    _text("Details are incomplete; compare the current files before restoring.")
                )
            else:
                lines.append(
                    _text(
                        "Keep the session paused. Compare current endpoint files with alpha.backup "
                        "and beta.backup before restoring."
                    )
                )
        dialog = QDialog(self)
        dialog.setWindowTitle(_text("Interrupted operations"))
        dialog.resize(700, 450)
        layout = titled_dialog_layout(dialog, "Interrupted operations")
        details = QPlainTextEdit(dialog)
        details.setReadOnly(True)
        details.setAccessibleName(_text("Interrupted operations"))
        details.setPlainText("\n".join(lines))
        layout.addWidget(details)
        close = QPushButton(_text("Close"), dialog)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def event(self, event: QEvent) -> bool:
        handled = bool(super().event(event))
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            layout = self.layout()
            if layout is not None:
                # The box layout's ordinary minimum omits rows added by action wrapping.
                minimum = max(0, layout.minimumHeightForWidth(self.width()))
                if self.minimumHeight() != minimum:
                    self.setMinimumHeight(minimum)
        return handled

    def _update_recommendation_status(self) -> None:
        if self._recommendation_load_error:
            message = _text("Advice rules could not be loaded; no rules are active.")
        elif self._recommendation_policy.enabled:
            message = _text("Exact-path advice is enabled. All suggestions require manual review.")
        else:
            message = _text("Exact-path advice is disabled.")
        self.recommendation_status.setText(message)

    def _manage_recommendations(self) -> None:
        path = self._recommendation_path
        if path is None:
            return
        try:
            policy, expected_source = load_recommendation_policy_snapshot(path)
        except RecommendationPolicyError as exc:
            self._recommendation_policy = ConflictRecommendationPolicy(())
            self._recommendation_load_error = str(exc)
            self._update_recommendation_status()
            self._show_details()
            QMessageBox.warning(self, _text("Advice rules…"), str(exc))
            return
        if policy != self._recommendation_policy or self._recommendation_load_error is not None:
            self._recommendation_policy = policy
            self._recommendation_load_error = None
            self._update_recommendation_status()
            self._show_details()
        dialog = ConflictRecommendationsDialog(
            policy,
            self,
            save_policy=lambda candidate: save_recommendation_policy(
                path, candidate, expected_source
            ),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._recommendation_policy = dialog.policy
        self._recommendation_load_error = None
        self._update_recommendation_status()
        self._show_details()

    def _refresh(self, *_args: object) -> None:
        selected = self._selected()
        query = self.search.text()
        session_identifier = str(self.session_filter.currentData() or "")
        self._visible_records = filter_conflicts(
            self._records,
            query=query,
            session_identifier=session_identifier,
        )
        initial_population = not getattr(self, "_conflict_selection_initialized", False)
        selected_row: int | None = None
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self._visible_records))
            for row, record in enumerate(self._visible_records):
                if record is selected:
                    selected_row = row
                alpha = ", ".join(dict.fromkeys(item.kind for item in record.alpha_changes))
                beta = ", ".join(dict.fromkeys(item.kind for item in record.beta_changes))
                values = (
                    record.relative_path,
                    self._session_labels[record.session_identifier],
                    alpha or _text("Unknown"),
                    beta or _text("Unknown"),
                )
                for column, value in enumerate(values):
                    cell = QTableWidgetItem(value)
                    tip = record.session_identifier if column == 1 else value
                    cell.setToolTip(f"<qt>{escape(tip)}</qt>")
                    self.table.setItem(row, column, cell)
            if selected_row is not None:
                self.table.selectRow(selected_row)
            elif initial_population and self._visible_records:
                self.table.selectRow(0)
            else:
                # A changed filter must not silently authorize actions for a
                # different conflict when the selected record is now hidden.
                self.table.selectionModel().clear()
        self._conflict_selection_initialized = True
        self.clear_filters.setEnabled(bool(query or session_identifier))
        if self._visible_records:
            status = _text("Showing {visible} of {total} conflicts").format(
                visible=len(self._visible_records), total=len(self._records)
            )
        elif self._records:
            status = _text("No conflicts match these filters.")
        else:
            status = self._empty_status
        self.results_status.setText(status)
        self._show_details()

    def _clear_filters(self) -> None:
        with QSignalBlocker(self.search), QSignalBlocker(self.session_filter):
            self.search.clear()
            self.session_filter.setCurrentIndex(0)
        self._refresh()
        self.search.setFocus()

    def _selected(self) -> ConflictRecord | None:
        row = self.table.currentRow()
        if self.table.selectionModel().hasSelection() and 0 <= row < len(self._visible_records):
            return self._visible_records[row]
        return None

    def _supports_manual_resolution(self, record: ConflictRecord | None) -> bool:
        if (
            not MANUAL_RESOLUTION_ENABLED
            or self._recovery_pending
            or record is None
            or record.relative_path == "(path unavailable)"
            or self._on_manual_resolution is None
        ):
            return False
        snapshot = self._snapshots.get(record.session_identifier)
        if snapshot is None or snapshot.identity.kind != "sync" or snapshot.stale_reason:
            return False
        alpha, beta = snapshot.alpha_or_source, snapshot.beta_or_destination
        return bool(
            alpha
            and beta
            and alpha.kind == "local"
            and beta.kind == "local"
            and alpha.path
            and beta.path
            and manual_resolution_winners(snapshot.native_config)
        )

    def _resolve_selected(self) -> None:
        record = self._selected()
        callback = self._on_manual_resolution
        if (
            self._supports_manual_resolution(record)
            and callback is not None
            and record is not None
            and callback(record)
        ):
            self.accept()

    def _show_details(self) -> None:
        record = self._selected()
        self._update_detail_actions(record)
        self.copy_details_button.setEnabled(record is not None)
        if record is None:
            self.details.clear()
            self.details.setPlaceholderText(
                _text("Select a conflict to inspect its native details.")
                if self._visible_records
                else ""
            )
            return
        session = self._snapshots[record.session_identifier]
        details: tuple[str, ...] = (
            _text("Relative conflict root: {path}").format(path=record.relative_path),
            _text("Session: {name}").format(name=record.session_name),
            _text("Exact session identifier: {identifier}").format(
                identifier=record.session_identifier
            ),
            "",
            _text("ALPHA changes"),
            _changes_text(record.alpha_changes),
            "",
            _text("BETA changes"),
            _changes_text(record.beta_changes),
            "",
            _text("Native digest: {digest}").format(
                digest=record.native_digest or _text("Not reported")
            ),
            _text("Staging metadata: {metadata}").format(
                metadata=record.staging_metadata or _text("Not reported")
            ),
            _text("Snapshot: {timestamp}").format(timestamp=session.measured_at.isoformat()),
        )
        if not MANUAL_RESOLUTION_ENABLED:
            details = (_text(MANUAL_RESOLUTION_DISABLED_REASON), "", *details)
        recommendation = recommend_conflict_choice(
            record, self._recommendation_policy, enabled=RECOMMENDATIONS_ENABLED
        )
        if recommendation is not None:
            details += (
                "",
                _text("ADVISORY ONLY — manual review required"),
                _text("Rule: {id}").format(id=recommendation.rule_id),
                _text("Exact session identifier: {identifier}").format(
                    identifier=recommendation.session_identifier
                ),
                _text("Exact conflict path: {path}").format(path=recommendation.relative_path),
                _text("Preferred side: {side}").format(side=recommendation.preferred_side.upper()),
                _text("Reason: {reason}").format(reason=recommendation.explanation),
            )
        artifact = self._selected_artifact(record)
        if artifact is not None:
            details += (
                "",
                _text("Remote preview"),
                _text("Remote copy: {kind} · {size} bytes").format(
                    kind=_text("text") if artifact.is_text else _text("binary"),
                    size=artifact.size_bytes,
                ),
                f"SHA-256: {artifact.sha256}",
                _text("Host key SHA-256: {digest}").format(digest=artifact.host_key_sha256),
                _text("Temporary path: {path}").format(path=artifact.local_path),
            )
        self.details.setPlainText("\n".join(details))

    def _copy_details(self) -> None:
        text = self.details.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)

    def _update_detail_actions(self, record: ConflictRecord | None) -> None:
        for side, local, preview in (
            ("alpha", self.open_alpha, self.inspect_alpha),
            ("beta", self.open_beta, self.inspect_beta),
        ):
            has_local = record is not None and self._local_path(record, side) is not None
            local.setEnabled(has_local)
            local.setToolTip(
                _text("Open the original file on this computer.")
                if has_local
                else _text("No accessible local file on this side.")
            )
            has_remote = record is not None and self._remote_endpoint(record, side) is not None
            preview.setEnabled(
                has_remote and self._inspection_task is None and self._diff_process is None
            )
            preview.setToolTip(
                _text("A local audit path is required before remote inspection.")
                if self._audit_path is None
                else _text("Read one SSH file into a temporary local copy, up to 2 MiB.")
            )
        self.open_remote_copy.setEnabled(self._selected_artifact(record) is not None)
        self._update_compare_enabled(record)
        self.preview_status.setText(
            _text("Close the external diff tool before fetching or comparing another copy.")
            if self._diff_process is not None
            else _text("Fetching SSH preview…")
        )
        self.preview_status.setVisible(
            self._inspection_task is not None or self._diff_process is not None
        )
        self._update_manual_resolution_action(record)

    def _update_manual_resolution_action(self, record: ConflictRecord | None) -> None:
        manual_resolution_supported = self._supports_manual_resolution(record)
        self.resolve_selected.setEnabled(manual_resolution_supported)
        if manual_resolution_supported and record is not None:
            snapshot = self._snapshots[record.session_identifier]
            winners = manual_resolution_winners(snapshot.native_config)
            tooltip = (
                _text("This session uses one-way-safe mode; ALPHA is the only supported winner.")
                if winners == ("alpha",)
                else _text("Choose the winner; MutaUI replaces only the other local copy.")
            )
        elif MANUAL_RESOLUTION_ENABLED and self._recovery_pending:
            tooltip = _text("Checking interrupted conflict operations…")
        else:
            tooltip = _text(
                MANUAL_RESOLUTION_DISABLED_REASON
                if not MANUAL_RESOLUTION_ENABLED
                else "Manual resolution needs a current local/local conflict and a supported Mutagen sync mode."
            )
        self.resolve_selected.setToolTip(tooltip)

    def _selected_artifact(self, record: ConflictRecord | None) -> RemoteInspectionArtifact | None:
        if record is None or self._remote_artifact_target != (
            record.session_identifier,
            record.relative_path,
        ):
            return None
        return self._remote_artifact

    def _update_compare_enabled(self, record: ConflictRecord | None) -> None:
        if (
            record is None
            or self._diff_process is not None
            or self._inspection_task is not None
            or self._selected_artifact(record) is None
            or self._remote_artifact_side is None
        ):
            self.compare_remote_local.setEnabled(False)
            return
        local_side = "beta" if self._remote_artifact_side == "alpha" else "alpha"
        self.compare_remote_local.setEnabled(self._local_path(record, local_side) is not None)

    def _remote_endpoint(self, record: ConflictRecord, side: str) -> Endpoint | None:
        snapshot = self._snapshots[record.session_identifier]
        endpoint = snapshot.alpha_or_source if side == "alpha" else snapshot.beta_or_destination
        if (
            snapshot.stale_reason
            or record.relative_path == "(path unavailable)"
            or endpoint is None
            or endpoint.kind != "ssh"
            or not endpoint.host
            or not endpoint.user
            or not endpoint.path
            or self._audit_path is None
        ):
            return None
        return endpoint

    def _inspect_selected_remote(self, side: str) -> None:
        if (
            self._inspection_task is not None
            or self._diff_process is not None
            or self._close_pending
        ):
            return
        record = self._selected()
        endpoint = self._remote_endpoint(record, side) if record is not None else None
        if record is None or endpoint is None or self._audit_path is None:
            return
        hostname = endpoint.host
        username = endpoint.user
        endpoint_root = endpoint.path
        if not hostname or not username or not endpoint_root:
            return
        key_path, _ = QFileDialog.getOpenFileName(
            self,
            _text("Choose an SSH private key"),
            str(Path.home() / ".ssh"),
            "Private keys (*);;All files (*)",
        )
        if not key_path:
            return
        target = f"{username}@{hostname}:{endpoint.port or 22}{endpoint_root.rstrip('/')}/{record.relative_path}"
        answer = QMessageBox.question(
            self,
            _text("Inspect remote conflict copy"),
            _text(
                "Read this single conflict file over SSH/SFTP?\n\n{target}\n\n"
                "The host key must already be trusted in ~/.ssh/known_hosts. "
                "The copy is limited to 2 MiB and kept in a temporary folder until this window closes. "
                "No remote file is changed."
            ).format(target=target),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if (
            answer != QMessageBox.StandardButton.Yes
            or self._close_pending
            or self._inspection_task is not None
            or self._diff_process is not None
            or self._selected() != record
        ):
            return
        request = RemoteInspectionRequest(
            hostname=hostname,
            username=username,
            endpoint_root=endpoint_root,
            relative_path=record.relative_path,
            known_hosts_path=Path.home() / ".ssh" / "known_hosts",
            private_key_path=Path(key_path),
            port=endpoint.port or 22,
            audit_path=self._audit_path,
        )
        task = _InspectionTask(request)
        if task.signals is None:
            return
        self._inspection_connection = task.signals.completed.connect(self._inspection_completed)
        self._inspection_task = task
        self._inspection_target = (record.session_identifier, record.relative_path)
        self._inspection_side = side
        self._show_details()
        self._inspection_pool.start(task)

    def _inspection_completed(self, artifact: object, error: object) -> None:
        task = self._inspection_task
        self._inspection_task = None
        connection = self._inspection_connection
        self._inspection_connection = None
        if connection is not None:
            with suppress(RuntimeError, TypeError):
                QObject.disconnect(connection)
        if task is not None:
            task.request = None
            signals = task.signals
            task.signals = None
            if signals is not None:
                with suppress(RuntimeError):
                    signals.deleteLater()
        if self._close_pending:
            if isinstance(artifact, RemoteInspectionArtifact):
                artifact.close()
            self.close()
            return
        record = self._selected()
        current_target = (
            (record.session_identifier, record.relative_path) if record is not None else None
        )
        if current_target != self._inspection_target:
            # A late error belongs to the previously inspected conflict, just like its copy.
            if isinstance(artifact, RemoteInspectionArtifact):
                artifact.close()
            self._show_details()
            return
        if isinstance(error, Exception):
            self._show_details()
            QMessageBox.warning(self, _text("Remote inspection"), str(error))
            return
        if not isinstance(artifact, RemoteInspectionArtifact):
            self._show_details()
            return
        if self._remote_artifact is not None:
            self._remote_artifact.close()
        self._remote_artifact = artifact
        self._remote_artifact_side = self._inspection_side
        self._remote_artifact_target = self._inspection_target
        self._show_details()

    def _open_remote_copy(self) -> None:
        artifact = self._selected_artifact(self._selected())
        if artifact is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(artifact.local_path)))

    def _compare_remote_with_local(self) -> None:
        if self._diff_process is not None or self._inspection_task is not None or self._close_pending:
            return
        record = self._selected()
        artifact = self._selected_artifact(record)
        remote_side = self._remote_artifact_side
        if record is None or artifact is None or remote_side is None:
            return
        local_side = "beta" if remote_side == "alpha" else "alpha"
        local_endpoint = self._local_endpoint(record, local_side)
        local_path = self._local_path(record, local_side)
        if local_endpoint is None or local_endpoint.path is None or local_path is None:
            QMessageBox.information(
                self,
                _text("External diff unavailable"),
                _text(
                    "Comparison currently requires one remote SSH endpoint and one local endpoint."
                ),
            )
            return
        endpoint_root = local_endpoint.path
        relative_path = record.relative_path
        executable, _ = QFileDialog.getOpenFileName(
            self,
            _text("Choose an external diff tool"),
            str(Path.home()),
            "Applications (*);;All files (*)",
        )
        if (
            not executable
            or self._close_pending
            or self._diff_process is not None
            or self._inspection_task is not None
            or self._selected() is not record
            or self._selected_artifact(record) is not artifact
        ):
            return
        if (
            self._remote_artifact_side != remote_side
            or self._local_endpoint(record, local_side) is not local_endpoint
            or record.relative_path != relative_path
            or safe_local_conflict_path(endpoint_root, relative_path) != local_path
        ):
            QMessageBox.information(
                self,
                _text("External diff unavailable"),
                _text("The exact native conflict changed; refresh first."),
            )
            return
        try:
            local_copy = copy_local_conflict_for_diff(
                endpoint_root,
                relative_path,
                destination_directory=mkdtemp(prefix="diff-", dir=artifact.temporary_root),
                max_bytes=2 * 1024 * 1024,
                expected_source=local_path,
            )
            left, right = (
                (artifact.local_path, local_copy.path)
                if remote_side == "alpha"
                else (local_copy.path, artifact.local_path)
            )
            arguments = external_diff_arguments(executable, left, right)
        except (DiffIntegrationError, OSError) as exc:
            QMessageBox.warning(self, _text("External diff"), str(exc))
            return
        process = QProcess(self)
        process.setProgram(arguments[0])
        process.setArguments(list(arguments[1:]))
        process.finished.connect(lambda *args: self._diff_finished(*args, owner=process))
        process.errorOccurred.connect(lambda error: self._diff_error(error, owner=process))
        self._diff_process = process
        self._show_details()
        process.start()

    def _diff_finished(self, *_args: object, owner: QProcess | None = None) -> None:
        if owner is not None and owner is not self._diff_process:
            return
        self._diff_process = None
        if self._close_pending:
            self.close()
        else:
            self._show_details()

    def _diff_error(self, _error: QProcess.ProcessError, *, owner: QProcess | None = None) -> None:
        if owner is not None and owner is not self._diff_process:
            return
        if (
            self._diff_process is not None
            and self._diff_process.state() == QProcess.ProcessState.NotRunning
        ):
            self._diff_process = None
            self._show_details()
            QMessageBox.warning(
                self,
                _text("External diff"),
                _text("The selected diff tool failed to start."),
            )
            if self._close_pending:
                self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._inspection_task is not None:
            self._inspection_task.cancel_event.set()
            self.preview_status.setText(_text("Cancelling remote inspection…"))
            self.preview_status.show()
        if (
            self._diff_process is not None
            and self._diff_process.state() != QProcess.ProcessState.NotRunning
        ):
            self.preview_status.setText(
                _text(
                    "Close the external diff tool to release its temporary copies and finish closing."
                )
            )
            self.preview_status.show()
        if (
            self._recovery_task is not None
            or self._inspection_task is not None
            or (
                self._diff_process is not None
                and self._diff_process.state() != QProcess.ProcessState.NotRunning
            )
        ):
            self._close_pending = True
            event.ignore()
            return
        if self._remote_artifact is not None:
            self._remote_artifact.close()
            self._remote_artifact = None
        super().closeEvent(event)

    def _local_endpoint(self, record: ConflictRecord, side: str) -> Endpoint | None:
        snapshot = self._snapshots.get(record.session_identifier)
        if snapshot is None:
            return None
        endpoint = snapshot.alpha_or_source if side == "alpha" else snapshot.beta_or_destination
        if endpoint is None or endpoint.kind != "local" or endpoint.path is None:
            return None
        return endpoint

    def _local_path(self, record: ConflictRecord, side: str) -> Path | None:
        endpoint = self._local_endpoint(record, side)
        if endpoint is None or endpoint.path is None:
            return None
        return safe_local_conflict_path(endpoint.path, record.relative_path)

    def _open_selected(self, side: str) -> None:
        record = self._selected()
        path = self._local_path(record, side) if record is not None else None
        if path is None:
            QMessageBox.information(
                self,
                _text("Unavailable"),
                _text("This local conflict path is unavailable."),
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
