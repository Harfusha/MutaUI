"""Session table filtering, selection, and launch request routing mixin."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import (
    QMessageBox,
    QTableView,
    QTableWidget,
)

from mutaui.adapters.cli_executor import MutagenCliExecutor
from mutaui.adapters.mutagen_snapshot import from_session_dict
from mutaui.adapters.settings import settings_path
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.ui.localization import announce_accessible_message, set_localized_text
from mutaui.ui.preferences import active_language, translate_text


def _recent_launch_observation(value: object, now: datetime) -> bool:
    """A retained fresh flag is not an authoritative current observation forever."""
    if not isinstance(value, datetime) or value.tzinfo is None:
        return False
    try:
        if value.utcoffset() is None:
            return False
        age = (now - value).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return False
    return 0 <= age <= FRESHNESS_SECONDS


def _notification_scope_is_current(window: Any, scope: object) -> bool:
    """A private tray route belongs to the exact client that emitted it."""
    client = getattr(window, "client", None)
    return bool(
        isinstance(scope, tuple) and len(scope) == 2
        and client is not None and scope[0] is client
        and isinstance(scope[1], str) and scope[1]
        and scope[1] == getattr(client, "binary", None)
    )


def _selected_row_identifier(table: QTableView) -> str | None:
    """A current index without selected, visible, unique identity owns no action."""
    current = table.currentIndex()
    if not current.isValid() or current.model() is not table.model():
        return None
    if table.isRowHidden(current.row()) or not table.selectionModel().isSelected(current):
        return None
    identifier = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
    if not isinstance(identifier, str) or not identifier:
        return None
    return identifier if table.model().row_for_identifier(identifier) == current.row() else None


class SessionTableMixin:
    """Mixin providing session table population, filtering, selection, and launch routing."""

    def fill_table(
        self: Any,
        table: QTableView,
        sessions: list[dict[str, Any]],
        kind: str,
        dashboard: bool = False,
    ) -> None:
        """Update one compact model while retaining the selected session and scroll."""
        model = table.model()
        if not dashboard and not table.property("_session_filter_sort_connected"):
            table.horizontalHeader().sortIndicatorChanged.connect(
                lambda *_args, table_kind=kind: self.filter_table(table_kind)
            )
            table.setProperty("_session_filter_sort_connected", True)
        selection = _selected_row_identifier(table)
        old_scroll = table.verticalScrollBar().value()
        table.blockSignals(True)
        selection_model = table.selectionModel()
        selection_model.blockSignals(True)
        table.setUpdatesEnabled(False)
        try:
            model.set_sessions(sessions, self.favorites[kind])
            row = model.row_for_identifier(selection) if selection else -1
            if row >= 0:
                table.selectRow(row)
            else:
                # Qt clearSelection() leaves currentIndex intact. A removed row
                # may have moved current to a neighbor; clear both authorities.
                selection_model.clear()
            table.verticalScrollBar().setValue(old_scroll)
        finally:
            table.setUpdatesEnabled(True)
            selection_model.blockSignals(False)
            table.blockSignals(False)
        if not dashboard and kind == "sync" and hasattr(self, "sync_empty_state"):
            self.sync_empty_state.setVisible(len(sessions) == 0)
            table.setVisible(len(sessions) > 0)
        elif not dashboard and kind == "forward" and hasattr(self, "forward_empty_state"):
            self.forward_empty_state.setVisible(len(sessions) == 0)
            table.setVisible(len(sessions) > 0)
        if not dashboard:
            self.on_select(kind)
        self.fit_table_to_rows(table)

    def refresh_session_empty_state(self: Any, kind: str) -> None:
        """Only call an empty list empty when the latest native observation is authoritative."""
        heading = getattr(self, f"{kind}_empty_heading")
        description = getattr(self, f"{kind}_empty_description")
        create_button = getattr(self, f"{kind}_empty_create_button")
        sessions = getattr(self.snapshot, kind)
        empty = not sessions
        empty_state = getattr(self, f"{kind}_empty_state")
        empty_state.setVisible(empty)
        status = getattr(self.snapshot, f"{kind}_status")
        previous_heading = heading.text()
        authoritative = self.snapshot.daemon and status == "fresh"
        summary = getattr(self, f"{kind}_session_summary")
        if sessions:
            if authoritative:
                summary_en = f"Loaded sessions: {len(sessions)}"
                summary_cs = f"Načtené relace: {len(sessions)}"
            elif self.snapshot.daemon_state == "checking":
                summary_en = "Checking Mutagen; showing the last available session list."
                summary_cs = "Kontroluji Mutagen; zobrazuji poslední dostupný seznam relací."
            else:
                summary_en = "Showing the last available session list."
                summary_cs = "Zobrazuji poslední dostupný seznam relací."
            if getattr(self, "demo", False):
                summary_en += " · Simulated data"
                summary_cs += " · Simulovaná data"
            set_localized_text(summary, summary_en, czech=summary_cs)
        summary.setVisible(bool(sessions))
        if authoritative:
            heading_en, heading_cs, desc_en, desc_cs = getattr(self, f"{kind}_empty_default_text")
        elif status == "unknown" or self.snapshot.daemon_state == "checking":
            heading_en, heading_cs = "Checking for sessions…", "Načítání relací…"
            desc_en = "Wait for the Mutagen status check to finish."
            desc_cs = "Počkejte na dokončení kontroly stavu Mutagenu."
        else:
            heading_en, heading_cs = "Session list unavailable", "Seznam relací není dostupný"
            desc_en = (
                "The current sessions could not be verified. Refresh status or use Troubleshoot."
            )
            desc_cs = "Aktuální relace nelze ověřit. Obnovte stav nebo použijte Řešení potíží."
        set_localized_text(heading, heading_en, czech=heading_cs)
        set_localized_text(description, desc_en, czech=desc_cs)
        if heading.text() != previous_heading and empty_state.isVisible():
            announce_accessible_message(heading, heading.text())
        create_button.setVisible(authoritative)

    @staticmethod
    def fit_table_to_rows(
        table: QTableView | QTableWidget, *, visible_row_indices: list[int] | None = None
    ) -> None:
        rows: Iterable[int]
        if visible_row_indices is None:
            row_count = table.model().rowCount() if isinstance(table, QTableView) else table.rowCount()
            rows = (row for row in range(row_count) if not table.isRowHidden(row))
        else:
            rows = visible_row_indices
        rows_height = 0
        for row in rows:
            rows_height += table.rowHeight(row)
            if rows_height >= 520:
                break
        header_height = max(
            table.horizontalHeader().height(), table.horizontalHeader().sizeHint().height()
        )
        # A horizontal scrollbar takes viewport height after a window resize.
        # Leave room so a short table never gains an inner vertical scrollbar.
        horizontal_bar = (
            table.horizontalScrollBar().sizeHint().height()
            if table.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            else 0
        )
        height = min(
            520, max(112, header_height + rows_height + 2 * table.frameWidth() + horizontal_bar + 4)
        )
        table.setFixedHeight(height)

    def filter_table(self: Any, kind: str, value: str | None = None) -> None:
        table = self.sync_table if kind == "sync" else self.forward_table
        search = self.sync_search if kind == "sync" else self.forward_search
        filters = self.sync_state_filter if kind == "sync" else self.forward_state_filter
        needle = (value if isinstance(value, str) else search.text()).casefold().strip()
        code = {
            1: "active",
            2: "busy",
            3: {"active", "busy"},
            4: "paused",
            5: "error",
            6: "idle",
        }.get(filters.currentIndex())
        only_favorites = (
            self.sync_favorites_only if kind == "sync" else self.forward_favorites_only
        ).isChecked()
        server_key = self.sync_server_filter.currentData() if kind == "sync" else "__all__"
        model = table.model()
        total_rows = model.rowCount()
        visible_row_indices: list[int] = []
        table.setUpdatesEnabled(False)
        try:
            for row, (identifier, haystack, current_state, servers) in enumerate(
                model.filter_entries()
            ):
                if isinstance(code, set):
                    meets_state = current_state in code
                else:
                    meets_state = code is None or current_state == code
                meets_server = server_key == "__all__" or server_key in servers
                hidden = (
                    needle not in haystack
                    or not meets_state
                    or not meets_server
                    or (only_favorites and identifier not in self.favorites[kind])
                )
                if table.isRowHidden(row) != hidden:
                    table.setRowHidden(row, hidden)
                if not hidden:
                    visible_row_indices.append(row)
        finally:
            table.setUpdatesEnabled(True)
        visible_rows = len(visible_row_indices)
        current = table.currentIndex()
        if current.isValid() and table.isRowHidden(current.row()):
            table.selectionModel().clear()
        feedback = self.sync_filter_feedback if kind == "sync" else self.forward_filter_feedback
        clear = self.sync_clear_filters if kind == "sync" else self.forward_clear_filters
        filtered = bool(needle or code is not None or server_key != "__all__" or only_favorites)
        if filtered and visible_rows:
            set_localized_text(
                feedback,
                f"Showing {visible_rows} of {total_rows} sessions",
                czech=f"Zobrazeno {visible_rows} z {total_rows} relací",
            )
        elif filtered:
            set_localized_text(
                feedback,
                "No matching sessions. Change your search or clear the filters.",
                czech="Žádné relace neodpovídají. Upravte hledání nebo zrušte filtry.",
            )
        feedback.setVisible(filtered and total_rows > 0)
        no_matches = filtered and total_rows > 0 and visible_rows == 0
        if no_matches and feedback.property("noMatches") is not True and feedback.isVisible():
            announce_accessible_message(feedback, feedback.text())
        feedback.setProperty("noMatches", no_matches)
        clear.setVisible(filtered)
        table.setVisible(visible_rows > 0)
        selection_hint = getattr(self, f"{kind}_selection_hint", None)
        if selection_hint is not None:
            selection_hint.setVisible(visible_rows > 0 and _selected_row_identifier(table) is None)
        # These indices describe this exact filter pass. Measure the same
        # visible rows now without asking Qt for their hidden state again.
        self.fit_table_to_rows(table, visible_row_indices=visible_row_indices)

    def session_double_click(self: Any, kind: str, index: QModelIndex) -> None:
        if kind not in ("sync", "forward") or not index.isValid():
            return
        table = self.sync_table if kind == "sync" else self.forward_table
        identifier = (
            index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
            if index.model() is table.model() and not table.isRowHidden(index.row())
            else None
        )
        matching = (
            [session for session in getattr(self.snapshot, kind)
             if session.get("identifier") == identifier]
            if isinstance(identifier, str) and identifier else []
        )
        if len(matching) != 1:
            QMessageBox.information(
                self,
                translate_text("Session Unavailable", active_language()),
                translate_text(
                    "The selected session is no longer available in the current snapshot.",
                    active_language(),
                ),
            )
            return
        if hasattr(self, "open_session_preferences"):
            # The clicked row, not whichever row happens to have current focus,
            # owns this local settings review. Resolve only the current snapshot.
            self.open_session_preferences(kind, session=matching[0])

    def dashboard_select(self: Any, index: QModelIndex, kind: str = "sync") -> None:
        if index.isValid():
            identifier = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
            self.focus_session_from_navigator(kind, identifier or "")

    def on_select(self: Any, kind: str) -> None:
        table = self.sync_table if kind == "sync" else self.forward_table
        session = self.selected_session(kind)
        details_button = getattr(self, f"{kind}_details_button", None)
        if details_button is not None:
            details_button.setEnabled(session is not None)
            details_button.setVisible(session is not None)
        if session is None:
            if self.current_kind == kind:
                self.current_id = ""
        else:
            self.current_kind = kind
            self.current_id = session["identifier"]
        self.refresh_detail(kind)

    def selected_session(self: Any, kind: str) -> dict[str, Any] | None:
        table = self.sync_table if kind == "sync" else self.forward_table
        identifier = _selected_row_identifier(table)
        if identifier is None:
            return None
        sessions = self.snapshot.sync if kind == "sync" else self.snapshot.forward
        match = None
        for session in sessions:
            if session.get("identifier") == identifier:
                if match is not None:
                    return None
                match = session
        return match

    def _start_initial_refresh(self: Any) -> None:
        self._initial_refresh_pending = False
        if not self.pending_poll:
            self.refresh(force=True)

    def _has_authoritative_session_lists(
        self: Any, command: object = None, *, now: datetime | None = None,
        kind: object = None,
    ) -> bool:
        if self.demo:
            return True
        snapshot = self.snapshot
        now = datetime.now(UTC) if now is None else now
        if not (
            snapshot.daemon and self.client.binary and snapshot.binary == self.client.binary
        ):
            return False

        def fresh(session_kind: str) -> bool:
            return (
                getattr(snapshot, f"{session_kind}_status") == "fresh"
                and _recent_launch_observation(getattr(snapshot, f"{session_kind}_observed_at"), now)
            )

        # A private tray notification already owns a typed session identity.
        # External untyped exact IDs still need both lists to exclude ambiguity.
        if command == "open_notification_session":
            return isinstance(kind, str) and kind in ("sync", "forward") and fresh(kind)
        if not fresh("sync"):
            return False
        if command == "open_folder":
            return True
        return bool(not snapshot.sessions_stale and fresh("forward"))

    def _launch_request_authoritative(self: Any, request: Mapping[str, object]) -> bool:
        command = request.get("command")
        if command == "open_notification_session":
            return (
                _notification_scope_is_current(self, request.get("notification_scope"))
                and self._has_authoritative_session_lists(command, kind=request.get("session_kind"))
            )
        return self._has_authoritative_session_lists(command)

    def _complete_pending_launch_requests(self: Any) -> None:
        if not self._pending_launch_requests:
            return
        pending = self._pending_launch_requests
        self._pending_launch_requests: list[dict[str, Any]] = []
        unavailable: list[dict[str, Any]] = []
        for request in pending:
            if self._launch_request_authoritative(request):
                self.handle_launch_request(request)
            else:
                unavailable.append(request)
        if unavailable:
            message = translate_text(
                "A current session list is unavailable. Refresh status and retry.",
                active_language(),
            )
            # Retain queued route order for the available scopes and coalesce
            # failures from the same observation into one notice.
            title = (
                "Open folder"
                if all(request.get("command") == "open_folder" for request in unavailable)
                else "Open session"
            )
            QMessageBox.information(self, translate_text(title, active_language()), message)

    def handle_launch_request(self: Any, message: Mapping[str, object]) -> None:
        """Route a validated local CLI or single-instance request in the UI thread."""
        command = message.get("command")
        self.showNormal()
        self.raise_()
        self.activateWindow()
        typed = command == "open_notification_session"
        notification_kind = message.get("session_kind") if typed else None
        if typed and (
            notification_kind not in ("sync", "forward")
            or not isinstance(message.get("session_id"), str)
            or not message.get("session_id")
            or not _notification_scope_is_current(self, message.get("notification_scope"))
        ):
            QMessageBox.information(
                self,
                translate_text("Open session", active_language()),
                translate_text(
                    "Exact session ID is unavailable or ambiguous in the latest snapshot.",
                    active_language(),
                ),
            )
            return
        if (
            (command in {"open_folder", "open_session"} or typed)
            and not self._launch_request_authoritative(message)
        ):
            request = dict(message)
            # Repeated adjacent clicks while waiting for the same observation
            # need only one route. Keep A → B → A in order: the last A may be
            # an intentional return to the first selection.
            if (
                not self._pending_launch_requests
                or self._pending_launch_requests[-1] != request
            ):
                self._pending_launch_requests.append(request)
            if not self.pending_poll and not self._initial_refresh_pending:
                self.refresh(force=True)
            return
        if command == "focus":
            return
        if command == "doctor":
            self.set_page(7)
            return
        if command == "open_project":
            from mutaui.ui.project_viewer import NativeProjectViewerDialog

            path = Path(str(message.get("path", ""))).expanduser().absolute()
            if path.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
                QMessageBox.warning(
                    self,
                    translate_text("Open project", active_language()),
                    translate_text("Choose a mutagen.yml or mutagen.yaml file.", active_language()),
                )
                return
            dialog = NativeProjectViewerDialog(
                path,
                parent=self,
                executor=MutagenCliExecutor(self.client) if self.client.binary else None,
                audit_path=settings_path().with_name("mutagen-project-actions.jsonl"),
                action_planner=getattr(self, "action_planner", None),
            )
            dialog.exec()
            return
        if command == "open_folder":
            from mutaui.services.path_lookup import find_local_sessions_for_path

            snapshots = []
            observed_at = self.snapshot.sync_observed_at
            for raw in self.snapshot.sync:
                if isinstance(raw, dict) and isinstance(raw.get("identifier"), str):
                    snapshots.append(
                        from_session_dict(
                            "sync",
                            raw,
                            measured_at=observed_at or datetime(2000, 1, 1, tzinfo=UTC),
                            stale_reason=(
                                "stale"
                                if self.snapshot.sync_status != "fresh" or observed_at is None
                                else None
                            ),
                        )
                    )
            identifiers = find_local_sessions_for_path(snapshots, str(message.get("path", "")))
            if len(identifiers) != 1:
                detail = (
                    "No current local sync root contains this path."
                    if not identifiers
                    else "Path belongs to multiple sync sessions; choose an exact session ID:\n"
                    + "\n".join(identifiers)
                )
                QMessageBox.information(
                    self, translate_text("Open folder", active_language()), detail
                )
                return
            identifier = identifiers[0]
        elif command == "open_session" or typed:
            identifier = message.get("session_id")
        else:
            return
        if command in {"open_folder", "open_session"} or typed:
            kinds = (notification_kind,) if typed else (
                ("sync", "forward") if command == "open_session" else ("sync",)
            )
            found = [
                (kind, row)
                for kind in kinds
                for row in getattr(self.snapshot, kind)
                if isinstance(row, dict) and row.get("identifier") == identifier
            ]
            if len(found) == 1:
                kind, _row = found[0]
                if self.focus_session_from_navigator(kind, str(identifier)):
                    self.current_kind = kind
                    self.current_id = str(identifier)
                    self.refresh_detail(kind)
                    return
            QMessageBox.information(
                self,
                translate_text("Open session", active_language()),
                translate_text(
                    "Exact session ID is unavailable or ambiguous in the latest snapshot.",
                    active_language(),
                ),
            )
