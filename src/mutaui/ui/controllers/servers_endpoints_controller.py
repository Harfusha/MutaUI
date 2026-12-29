"""Endpoints and servers management mixin for MainWindow."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
from typing import Any

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mutaui.adapters.mutagen_client import Snapshot, classify, endpoint_text, human_bytes
from mutaui.services.endpoint_inspector import session_counter_text, summary as inspect_session
from mutaui.services.server_groups import group_servers, session_servers
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.services.snapshot_status import session_detail_observation
from mutaui.ui.formatters import _czech_plural, separator
from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_text,
    set_localized_tooltip,
)
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.theme_constants import AMBER, TEAL
from mutaui.ui.widgets.basic import add_localized_item, button, card, label, set_themed_style
from mutaui.ui.widgets.flow_layout import FlowLayout

_ENDPOINT_SEARCH_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_SYNC_ENDPOINT_TITLES = {"left": "Endpoint A (ALPHA)", "right": "Endpoint B (BETA)"}
_FORWARD_ENDPOINT_TITLES = {"left": "Listening address", "right": "Destination address"}


def _endpoint_identity(value: Any) -> tuple[str, str] | None:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    kind, identifier = value
    if kind not in ("sync", "forward") or not isinstance(identifier, str) or not identifier:
        return None
    return kind, identifier


def _unique_endpoint_index(keys: list[Any], value: Any) -> int | None:
    identity = _endpoint_identity(value)
    if identity is None:
        return None
    found = None
    for index, key in enumerate(keys):
        if _endpoint_identity(key) == identity:
            if found is not None:
                return None
            found = index
    return found


def _endpoint_id_suffixes(identifiers: list[str]) -> dict[str, str]:
    """Shortest ID prefixes matching the existing duplicate-name display policy."""
    # A distinct ID can only share its longest prefix with a sorted neighbour.
    # Exact duplicate IDs intentionally have the same suffix, as before.
    ordered = sorted(set(identifiers))
    lengths = dict.fromkeys(ordered, 8)
    for left, right in zip(ordered, ordered[1:]):
        shared = 0
        for left_char, right_char in zip(left, right):
            if left_char != right_char:
                break
            shared += 1
        length = shared + 1
        lengths[left] = max(lengths[left], length)
        lengths[right] = max(lengths[right], length)
    return {
        identifier: f" ({identifier[:length]})"
        for identifier, length in lengths.items()
        if identifier
    }


def _server_kind_source(
    window: Any, kind: str, *, now: datetime | None = None,
) -> str:
    """Distinguish current complete session lists from retained or partial rows."""
    if getattr(window, "demo", False):
        return "demo"
    snapshot = window.snapshot
    binary = getattr(snapshot, "binary", None)
    if not binary or binary != getattr(getattr(window, "client", None), "binary", None):
        return "unknown"
    receipt = session_detail_observation(snapshot, kind, demo=False, now=now)
    if getattr(snapshot, "daemon", False) is True:
        if receipt.current:
            return "fresh"
        if receipt.status == "incomplete":
            return "incomplete" if receipt.recent else "incomplete_stale"
        if receipt.status == "stale":
            return "stale"
    if getattr(snapshot, f"{kind}_status", None) == "stale" and receipt.status == "stale":
        return "stale"
    return "unknown"

def _server_count_pair(kind: str, count: int, source: str) -> tuple[str, str]:
    if kind == "sync":
        label_en, label_cs = "Sync", "Synchronizace"
        noun = "session" if count == 1 else "sessions"
        count_en = f"{count} sync {noun}"
        count_cs = f"{count} {_czech_plural(count, ('relace', 'relace', 'relací'))}"
    else:
        label_en, label_cs = "Forwarding", "Přesměrování"
        noun = "port forward" if count == 1 else "port forwards"
        count_en = f"{count} {noun}"
        count_cs = f"{count} " + _czech_plural(
            count, ("přesměrování", "přesměrování", "přesměrování")
        )
    if source == "fresh":
        return count_en, count_cs
    if source == "demo":
        return f"{count_en} (simulated)", f"{count_cs} (simulované)"
    if source == "stale":
        return f"{count_en} (last known)", f"{count_cs} (poslední známé)"
    if source in ("incomplete", "incomplete_stale"):
        en = f"{label_en}: {count} observed, total unknown"
        cs = f"{label_cs}: {count} zjištěno, celkem neznámo"
        if source == "incomplete_stale":
            return f"{en} (last known)", f"{cs} (poslední známé)"
        return en, cs
    row_en = "row" if count == 1 else "rows"
    row_cs = _czech_plural(count, ("neověřený řádek", "neověřené řádky", "neověřených řádků"))
    return (
        f"{label_en}: count unavailable" + (f" ({count} unverified {row_en})" if count else ""),
        f"{label_cs}: počet nedostupný" + (f" ({count} {row_cs})" if count else ""),
    )


def _server_actions_available(
    window: Any, kind: str, targets: list[dict[str, Any]], *, now: datetime | None = None,
) -> bool:
    return (
        bool(targets)
        and not getattr(window, "pending_action", False)
        and _server_kind_source(window, kind, now=now) == "fresh"
    )


def _server_table_selection(table: Any) -> tuple[str, int] | None:
    """Capture a uniquely selected, visible row by native identity, not its index."""
    current = table.currentIndex()
    if (
        not current.isValid()
        or table.isRowHidden(current.row())
        or not table.selectionModel().isSelected(current)
    ):
        return None
    row = current.row()
    item = table.item(row, 0)
    key = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
    if not isinstance(key, str) or not key:
        return None
    for other_row in range(table.rowCount()):
        if other_row == row:
            continue
        other = table.item(other_row, 0)
        if other is not None and other.data(Qt.ItemDataRole.UserRole) == key:
            return None
    return key, current.column()


def _restore_server_table_selection(
    table: Any, selection: tuple[str, int] | None, row_keys: list[str]
) -> None:
    if selection is not None:
        key, column = selection
        matches = [row for row, row_key in enumerate(row_keys) if row_key == key]
        if len(matches) == 1 and not table.isRowHidden(matches[0]):
            row = matches[0]
            current = table.currentIndex()
            selection_model = table.selectionModel()
            if (
                current.isValid()
                and current.row() == row
                and current.column() == column
                and selection_model.isSelected(current)
            ):
                return
            table.setCurrentCell(
                row,
                column,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            return
    # clearSelection alone leaves a keyboard-activatable current index behind.
    table.selectionModel().clear()


class EndpointCompleter(QCompleter):
    def pathFromIndex(self, index: QModelIndex) -> str:
        return str(index.data(Qt.ItemDataRole.DisplayRole) or "")


class ServersEndpointsMixin:
    def endpoints_page(self: Any) -> QScrollArea:
        """Both endpoints as reported by the local Mutagen daemon."""
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setMaximumWidth(1800)
        body.setObjectName("scrollbody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 3, 3, 15)
        layout.setSpacing(17)
        intro, il = card()
        title = label("Endpoint Comparison", size=18, bold=True)
        title.setWordWrap(True)
        il.addWidget(title)
        chooser = QHBoxLayout()
        session_caption = label("Session:", muted=True, bold=True)
        chooser.addWidget(session_caption)
        self.endpoint_combo = QComboBox()
        self.endpoint_combo.setMinimumContentsLength(12)
        self.endpoint_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.endpoint_combo.setEditable(True)
        self.endpoint_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        editor = self.endpoint_combo.lineEdit()
        session_caption.setBuddy(editor)
        set_localized_accessible_name(editor, "Session")
        set_localized_placeholder(editor, "Search name, status, server, or path…")
        completer = EndpointCompleter(self.endpoint_combo.model(), self.endpoint_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionRole(_ENDPOINT_SEARCH_ROLE)
        self.endpoint_combo.setCompleter(completer)
        completer.activated[QModelIndex].connect(self.pick_endpoint_completion)
        self.endpoint_combo.currentIndexChanged.connect(self.update_endpoint_details)
        set_localized_tooltip(
            self.endpoint_combo,
            "Search by name, status, server, or path. Select a session for ALPHA/BETA details.",
        )
        chooser.addWidget(self.endpoint_combo, 1)
        il.addLayout(chooser)
        self.endpoint_status = label("Waiting for information from the local daemon.", muted=True)
        self.endpoint_status.setWordWrap(True)
        self.endpoint_status.setTextFormat(Qt.TextFormat.PlainText)
        self.endpoint_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        il.addWidget(self.endpoint_status)
        layout.addWidget(intro)
        comparison, comparison_layout = card()
        panes = QGridLayout()
        panes.setHorizontalSpacing(28)
        panes.setVerticalSpacing(10)
        panes.setColumnStretch(0, 1)
        panes.setColumnStretch(1, 1)
        self.endpoint_cards: dict[str, dict[str, Any]] = {}
        for column, (side, name) in enumerate(_SYNC_ENDPOINT_TITLES.items()):
            title = label(name, size=15, bold=True)
            title.setWordWrap(True)
            address = label("—")
            address.setWordWrap(True)
            address.setTextFormat(Qt.TextFormat.PlainText)
            address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            address.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            conn = label("—", size=17, bold=True)
            stats = label("—", muted=True, size=12)
            stats.setWordWrap(True)
            issues = label("—", muted=True, size=12)
            issues.setWordWrap(True)
            progress = QProgressBar()
            progress.setRange(0, 100)
            progress.hide()
            stage = label("—", muted=True, size=11)
            stage.setWordWrap(True)
            stage.setTextFormat(Qt.TextFormat.PlainText)
            stage.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            for row, widget in enumerate(
                (title, conn, address, separator(), stats, issues, progress, stage)
            ):
                panes.addWidget(widget, row, column, Qt.AlignmentFlag.AlignTop)
            self.endpoint_cards[side] = dict(
                title=title,
                address=address,
                conn=conn,
                stats=stats,
                issues=issues,
                progress=progress,
                stage=stage,
            )
        comparison_layout.addLayout(panes)
        layout.addWidget(comparison)
        bottom, bl = card()
        bl.addWidget(label("Session Overview", size=15, bold=True))
        self.endpoint_session_info = label("—", muted=True)
        self.endpoint_session_info.setWordWrap(True)
        self.endpoint_session_info.setTextFormat(Qt.TextFormat.PlainText)
        self.endpoint_session_info.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        bl.addWidget(self.endpoint_session_info)
        layout.addWidget(bottom)
        explanation, el = card()
        data_heading = label("Endpoint Data Source and Limits", size=15, bold=True)
        data_heading.setWordWrap(True)
        el.addWidget(data_heading)
        information = label(
            "ALPHA/BETA data come from the local Mutagen daemon through 'mutagen sync list'. "
            "No additional SSH/HTTP connections are made, nothing is installed on the server, and no service is started. "
            "The remote mutagen-agent communicates only with its existing Mutagen daemon.",
            muted=True,
            size=11,
        )
        el.addWidget(information)
        note = label(
            "This view does not measure the server's overall CPU, RAM, disk, or network use, or detailed "
            "internal logs from the remote agent. This information is not included in the standard "
            "Mutagen output and cannot be reliably obtained without additional remote access. "
            "File counts are from the latest known scans, not guaranteed live counters.",
            muted=True,
            size=11,
        )
        note.setWordWrap(True)
        el.addWidget(note)
        layout.addWidget(explanation)
        layout.addStretch()
        page.setWidget(body)
        return page

    def pick_endpoint_completion(self: Any, completion: QModelIndex) -> None:
        key = completion.data(Qt.ItemDataRole.UserRole)
        combo = self.endpoint_combo
        index = _unique_endpoint_index([combo.itemData(i) for i in range(combo.count())], key)
        if index is not None:
            combo.setCurrentIndex(index)
            return
        # A stale or ambiguous completion must not leave the previous
        # session's endpoints selected under a new search string.
        editor = combo.lineEdit()
        draft = combo.currentText()
        cursor = editor.cursorPosition() if editor is not None else 0
        with QSignalBlocker(combo):
            combo.setCurrentIndex(-1)
            if editor is not None:
                combo.setEditText(draft)
                editor.setCursorPosition(cursor)
        self.update_endpoint_details()

    def update_endpoint_sessions(self: Any, snapshot: Snapshot) -> None:
        if not hasattr(self, "endpoint_combo"):
            return
        options = [("sync", x) for x in snapshot.sync] + [("forward", x) for x in snapshot.forward]
        combo = self.endpoint_combo
        current = combo.currentData()
        entries = []
        language = self.ui_language
        demo = getattr(self, "demo", False)
        now = datetime.now(UTC)
        observations = {
            kind: session_detail_observation(snapshot, kind, demo=demo, now=now)
            for kind in ("sync", "forward")
        }
        names = [
            str(session.get("name") or str(session.get("identifier") or "")[:22])
            for _, session in options
        ]
        identifiers_by_name: dict[str, list[str]] = {}
        for (_, session), name in zip(options, names, strict=True):
            identifiers_by_name.setdefault(name, []).append(str(session.get("identifier") or ""))
        suffixes_by_name = {
            name: _endpoint_id_suffixes(identifiers)
            for name, identifiers in identifiers_by_name.items()
            if len(identifiers) > 1
        }
        for kind, session in options:
            sid = str(session.get("identifier") or "")
            kind_name = translate_text("Sync" if kind == "sync" else "Forwarding", language)
            name = str(session.get("name") or sid[:22])
            _, status = classify(session, kind)
            status = translate_text(status, language)
            source = endpoint_text(session.get("alpha" if kind == "sync" else "source"), kind)
            target = endpoint_text(session.get("beta" if kind == "sync" else "destination"), kind)
            suffixes = suffixes_by_name.get(name)
            name_suffix = suffixes.get(sid, "") if suffixes else ""
            text = f"{kind_name} · {name}{name_suffix}"
            source_label, target_label = (
                ("ALPHA", "BETA")
                if kind == "sync"
                else (translate_text("Source", language), translate_text("Destination", language))
            )
            status_line = translate_text("Status: {status}", language).format(status=status)
            if demo:
                status_line += f" · {translate_text('Simulated data', language)}"
            elif not observations[kind].current:
                status_line += f" · {translate_text('Unverified status', language)}"
                receipt = observations[kind].label
                if observations[kind].status != "unknown":
                    status_line += f" · {receipt.cs if language.startswith('cs') else receipt.en}"
            tooltip = (
                f"{kind_name} · {name}\nID: {sid}\n{status_line}\n"
                f"{source_label}: {source}\n{target_label}: {target}"
            )
            entries.append((kind, sid, text, tooltip))
        keys = [(kind, sid) for kind, sid, _, _ in entries]
        signature = tuple(entries)
        previous_entries = getattr(self, "_endpoint_entries", None)
        had_choices = bool(getattr(self, "_endpoint_ever_had_choices", False) or previous_entries)
        changed = signature != previous_entries
        editor = combo.lineEdit()
        draft = combo.currentText()
        preserve_draft = editor is not None and draft != combo.itemText(combo.currentIndex())
        cursor = editor.cursorPosition() if preserve_draft else 0
        with QSignalBlocker(combo):
            if changed:
                # Populate while detached: changing the searchable role one row
                # at a time makes QCompleter repeatedly scan the entire model.
                model = QStandardItemModel(combo)
                items = []
                for kind, sid, text, tooltip in entries:
                    item = QStandardItem(text)
                    item.setData((kind, sid), Qt.ItemDataRole.UserRole)
                    item.setData(tooltip, Qt.ItemDataRole.ToolTipRole)
                    item.setData(tooltip.replace("\n", " "), _ENDPOINT_SEARCH_ROLE)
                    items.append(item)
                model.invisibleRootItem().appendRows(items)
                combo.setModel(model)
                combo.completer().setModel(model)
                self._endpoint_entries = signature
                self._endpoint_ever_had_choices = had_choices or bool(keys)
                current_index = _unique_endpoint_index(keys, current)
                if current_index is not None:
                    combo.setCurrentIndex(current_index)
                elif had_choices or preserve_draft or not keys or _unique_endpoint_index(keys, keys[0]) != 0:
                    combo.setCurrentIndex(-1)
                else:
                    # Only the first ever unambiguous populated list may
                    # choose its initial session automatically.
                    combo.setCurrentIndex(0)
            if preserve_draft and combo.currentText() != draft:
                combo.setEditText(draft)
                editor.setCursorPosition(cursor)
            elif changed and editor is not None:
                editor.setCursorPosition(0)
        if self.pages.currentIndex() == 9 or changed:
            self.update_endpoint_details()

    def update_endpoint_details(self: Any, *_args: object) -> None:
        if not hasattr(self, "endpoint_combo"):
            return
        key = self.endpoint_combo.currentData()
        snapshot = self.snapshot
        demo = getattr(self, "demo", False)
        now = datetime.now(UTC)
        session = None
        ambiguous = False
        identity = _endpoint_identity(key)
        if identity is not None:
            kind, identifier = identity
            group = snapshot.sync if kind == "sync" else snapshot.forward
            matches = [s for s in group if s.get("identifier") == identifier]
            if len(matches) == 1:
                session = matches[0]
            else:
                ambiguous = len(matches) > 1
        if not session:
            if ambiguous:
                status = "Selected session identity is duplicated. Refresh status or choose another session."
            elif snapshot.sync or snapshot.forward:
                status = "Select a session to compare its endpoints."
            elif demo:
                status = "No demo sessions are available."
            elif not snapshot.daemon:
                status = "The local Mutagen daemon is unavailable."
            elif all(
                session_detail_observation(snapshot, kind, demo=False, now=now).current
                for kind in ("sync", "forward")
            ):
                status = "The Mutagen daemon returned no sessions."
            else:
                status = "The session list could not be verified. Refresh status to check again."
            if ambiguous:
                set_localized_text(self.endpoint_status, status,
                    czech="Vybraná identita relace je duplicitní. Obnovte stav nebo vyberte jinou relaci.")
            else:
                set_localized_text(self.endpoint_status, status)
            set_localized_text(self.endpoint_session_info, "—")
            for side, view in self.endpoint_cards.items():
                set_localized_text(view["title"], _SYNC_ENDPOINT_TITLES[side])
                set_localized_text(view["address"], "—")
                view["address"].setToolTip("")
                set_localized_text(view["conn"], "Unavailable")
                set_themed_style(view["conn"], "font-size:17px;font-weight:700")
                set_localized_text(view["stats"], "—")
                set_localized_text(view["issues"], "—")
                view["progress"].hide()
                view["stage"].hide()
            return
        data = inspect_session(session, kind, demo=demo)
        observation = session_detail_observation(snapshot, kind, demo=demo, now=now)
        show_connection_state = demo or observation.current
        if demo:
            endpoint_source = "Simulated data"
        elif show_connection_state:
            endpoint_source = "status from the local daemon"
        else:
            endpoint_source = "Unverified status"
        endpoint_status = f"{data['name']} · {data['state_text']} · {endpoint_source}"
        endpoint_status_cs = (
            f"{data['name']} · {translate_text(data['state_text'], 'cs')} · "
            f"{translate_text(endpoint_source, 'cs')}"
        )
        if not show_connection_state and observation.status != "unknown":
            endpoint_status += f" · {observation.label.en}"
            endpoint_status_cs += f" · {observation.label.cs}"
        set_localized_text(self.endpoint_status, endpoint_status, czech=endpoint_status_cs)
        titles = _SYNC_ENDPOINT_TITLES if kind == "sync" else _FORWARD_ENDPOINT_TITLES
        for side, endpoint in (("left", data["left"]), ("right", data["right"])):
            widgets = self.endpoint_cards[side]
            set_localized_text(widgets["title"], titles[side])
            set_localized_text(widgets["address"], endpoint.address, czech=endpoint.address)
            widgets["address"].setToolTip(endpoint.address)
            connection_style = "font-size:17px;font-weight:700"
            if show_connection_state and endpoint.connected is not None:
                connection_text = "● Connected" if endpoint.connected else "● Disconnected"
                color = TEAL if endpoint.connected else AMBER
                connection_style = f"color:{color};{connection_style}"
            else:
                connection_text = "Connection unverified"
            set_localized_text(widgets["conn"], connection_text)
            set_themed_style(widgets["conn"], connection_style)
            if kind == "sync":

                def count(number: int | float | None) -> str:
                    return "—" if number is None else f"{number:,}".replace(",", " ")

                scan = (
                    ("Yes" if endpoint.scanned else "No")
                    if endpoint.scanned is not None
                    else "Unknown"
                )
                scan_cs = {"Yes": "Ano", "No": "Ne", "Unknown": "Neznámo"}[scan]
                size = (
                    human_bytes(endpoint.total_file_size)
                    if endpoint.total_file_size is not None
                    else "—"
                )
                set_localized_text(
                    widgets["stats"],
                    f"Scan complete: {scan}\nFiles: {count(endpoint.files)}\n"
                    f"Directories: {count(endpoint.directories)}\n"
                    f"Symlinks: {count(endpoint.symlinks)}\nTotal file size: {size}",
                    czech=f"Dokončená kontrola: {scan_cs}\nSoubory: {count(endpoint.files)}\n"
                    f"Adresáře: {count(endpoint.directories)}\n"
                    f"Symbolické odkazy: {count(endpoint.symlinks)}\nCelková velikost: {size}",
                )
                set_localized_text(
                    widgets["issues"],
                    f"Scan issues: {count(endpoint.scan_problems)}\n"
                    f"Transition issues: {count(endpoint.transition_problems)}",
                    czech=f"Problémy kontroly: {count(endpoint.scan_problems)}\n"
                    f"Problémy při zápisu změn: {count(endpoint.transition_problems)}",
                )
                if show_connection_state and endpoint.staging_percent is not None:
                    widgets["progress"].setValue(round(endpoint.staging_percent))
                    widgets["progress"].show()
                else:
                    widgets["progress"].hide()
                widgets["stage"].show()
                if endpoint.staging_active is True:
                    def stage_size(number: int | None) -> str:
                        return "—" if number is None else human_bytes(number)

                    received = (
                        f"{stage_size(endpoint.staging_bytes)} / "
                        f"{stage_size(endpoint.staging_expected_bytes)}"
                        f" · {count(endpoint.staging_files)}/{count(endpoint.staging_expected_files)}"
                    )
                    heading = "Receiving" if show_connection_state else "Last reported transfer"
                    heading_cs = "Příjem" if show_connection_state else "Poslední hlášený přenos"
                    set_localized_text(
                        widgets["stage"],
                        f"{heading}: {endpoint.staging_path or 'file'}\n{received} files",
                        czech=f"{heading_cs}: {endpoint.staging_path or 'soubor'}\n{received} souborů",
                    )
                elif endpoint.staging_active is False and show_connection_state:
                    set_localized_text(
                        widgets["stage"], "No active file transfer is currently reported."
                    )
                else:
                    set_localized_text(
                        widgets["stage"],
                        "File transfer status unavailable for this endpoint.",
                        czech="Stav přenosu souborů tohoto koncového bodu není dostupný.",
                    )
            else:
                set_localized_text(
                    widgets["stats"],
                    "Port forwarding — Mutagen reports only endpoint connection status.",
                )
                set_localized_text(
                    widgets["issues"], "Traffic details are available for the session as a whole."
                )
                widgets["progress"].hide()
                widgets["stage"].hide()
        if kind == "sync":
            lines = [
                f"Successful cycles: {session_counter_text(data['successful_cycles'])}    •    "
                f"Conflicts: {session_counter_text(data['conflicts'])}"
            ]
            lines_cs = [
                f"Úspěšné cykly: {session_counter_text(data['successful_cycles'])}    •    "
                f"Konflikty: {session_counter_text(data['conflicts'])}"
            ]
        else:
            outbound = session_counter_text(data["total_outbound_data"], byte_count=True)
            inbound = session_counter_text(data["total_inbound_data"], byte_count=True)
            open_connections = session_counter_text(data["open_connections"])
            total_connections = session_counter_text(data["total_connections"])
            lines = [
                f"Open connections: {open_connections}    •    Total connections: {total_connections}",
                f"Data to destination: {outbound}    •    Back: {inbound}",
            ]
            lines_cs = [
                f"Otevřená spojení: {open_connections}    •    Celkem: {total_connections}",
                f"Data k cíli: {outbound}    •    Zpět: {inbound}",
            ]
        if data["last_error"]:
            lines.append("Last error: " + data["last_error"][:1200])
            lines_cs.append("Poslední chyba: " + data["last_error"][:1200])
        set_localized_text(self.endpoint_session_info, "\n".join(lines), czech="\n".join(lines_cs))

    def servers_page(self: Any) -> QScrollArea:
        """Server grouping is based exclusively on endpoint URLs in local Mutagen data."""
        page = QScrollArea()
        self._server_expiry_timer = QTimer(page)
        self._server_expiry_timer.setSingleShot(True)
        self._server_expiry_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._server_expiry_timer.timeout.connect(self.update_server_groups)
        page.setWidgetResizable(True)
        page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        page.setFrameShape(QFrame.Shape.NoFrame)
        root = QWidget()
        root.setMaximumWidth(1800)
        root.setObjectName("scrollbody")
        layout = QVBoxLayout(root)
        layout.setSpacing(15)
        layout.setContentsMargins(0, 3, 0, 0)
        top, tl = card()
        heading = QHBoxLayout()
        heading.addWidget(label("Server Groups", size=18, bold=True), 1)
        heading.addWidget(button("↻ Refresh", lambda: self.refresh(force=True)))
        tl.addLayout(heading)
        desc = label(
            "Hosts are identified from Mutagen ALPHA/BETA and source/destination addresses. "
            "No new SSH connections or server service are used. An alias for the same server may be recognized as a different host.",
            muted=True,
            size=11,
        )
        desc.setWordWrap(True)
        tl.addWidget(desc)
        self.server_overview = self.make_table(
            ["SERVER", "SYNC", "PORTS", "PAUSED", "ISSUES"], 175, stretch_columns=(0,)
        )
        self.server_overview.setMinimumHeight(0)
        self.server_overview.setMaximumHeight(16777215)
        group_header = self.server_overview.horizontalHeader()
        group_header.setMinimumSectionSize(44)
        group_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        group_header.setStretchLastSection(True)
        group_header.setSortIndicatorShown(False)
        self.server_overview.setColumnWidth(0, 168)
        self.server_overview.cellActivated.connect(self.pick_server_row)
        set_localized_accessible_name(self.server_overview, "Server Groups")
        self.server_group_hint = label(
            "Double-click a server or press Enter to set the action scope.", muted=True, size=11
        )
        self.server_group_hint.setWordWrap(True)
        tl.addWidget(self.server_group_hint)
        tl.addWidget(self.server_overview)
        self.server_group_empty = label("No server groups in the current snapshot.", muted=True)
        self.server_group_empty.setWordWrap(True)
        self.server_group_empty.hide()
        tl.addWidget(self.server_group_empty)
        layout.addWidget(top)
        actions, ac = card()
        scope_caption = label("Action Scope:", bold=True)
        ac.addWidget(scope_caption)
        self.server_selector = QComboBox()
        self.server_selector.setMinimumContentsLength(16)
        self.server_selector.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        add_localized_item(self.server_selector, "All Sessions", "__all__")
        scope_caption.setBuddy(self.server_selector)
        set_localized_accessible_name(self.server_selector, "Action Scope:")
        self.server_selector.currentIndexChanged.connect(self.update_server_details)
        ac.addWidget(self.server_selector)
        self.server_scope_label = label("Select a server or all sessions", size=15, bold=True)
        self.server_scope_label.setWordWrap(True)
        self.server_scope_label.setTextFormat(Qt.TextFormat.PlainText)
        self.server_scope_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        ac.addWidget(self.server_scope_label)
        ac.addWidget(separator())
        ac.addWidget(label("Sync Sessions", bold=True))
        first = FlowLayout()
        b_srv_sync = button(
            "↻ Sync now", partial(self.bulk_action, "sync", "flush", "server"), kind="primary"
        )
        set_localized_tooltip(
            b_srv_sync, "Starts an immediate sync cycle for all sessions in the selected group."
        )
        first.addWidget(b_srv_sync)
        self.b_srv_sync = b_srv_sync
        b_srv_pause = button("Pause", partial(self.bulk_action, "sync", "pause", "server"))
        set_localized_accessible_name(b_srv_pause, "⏸ Pause Sync Sessions")
        set_localized_tooltip(b_srv_pause, "Pauses all sync sessions in the selected group.")
        first.addWidget(b_srv_pause)
        self.b_srv_pause = b_srv_pause
        b_srv_resume = button("Resume", partial(self.bulk_action, "sync", "resume", "server"))
        set_localized_accessible_name(b_srv_resume, "▶ Resume Sync Sessions")
        set_localized_tooltip(b_srv_resume, "Resumes paused sync sessions in the selected group.")
        first.addWidget(b_srv_resume)
        self.b_srv_resume = b_srv_resume
        ac.addLayout(first)
        ac.addWidget(label("Port Forwarding", bold=True))
        second = FlowLayout()
        b_fwd_pause = button("Pause", partial(self.bulk_action, "forward", "pause", "server"))
        set_localized_accessible_name(b_fwd_pause, "⏸ Pause Forwards")
        set_localized_tooltip(b_fwd_pause, "Pauses all port forwards in the selected group.")
        second.addWidget(b_fwd_pause)
        self.b_fwd_pause = b_fwd_pause
        b_fwd_resume = button("Resume", partial(self.bulk_action, "forward", "resume", "server"))
        set_localized_accessible_name(b_fwd_resume, "▶ Resume Forwards")
        set_localized_tooltip(b_fwd_resume, "Resumes paused port forwards in the selected group.")
        second.addWidget(b_fwd_resume)
        self.b_fwd_resume = b_fwd_resume
        ac.addLayout(second)
        advanced = button("More Bulk Actions ▾", self.show_server_advanced_actions)
        self.server_advanced_button = advanced
        set_localized_tooltip(
            advanced,
            "Show options to reset sync history or terminate sessions in the selected group.",
        )
        ac.addWidget(advanced, alignment=Qt.AlignmentFlag.AlignLeft)
        self.b_server_advanced = advanced
        warning = label(
            "Server groups use simulated sessions. Actions are disabled in demo mode."
            if getattr(self, "demo", False)
            else "Bulk commands use only the selected IDs. Pausing and resuming take effect immediately "
            "and persist after the daemon restarts.",
            muted=True,
            size=11,
        )
        warning.setWordWrap(True)
        ac.addWidget(warning)
        layout.addWidget(actions)
        sync_listing, ls = card()
        sync_label = label(
            "Sync sessions in the selected group · double-click to view details", bold=True
        )
        sync_label.setWordWrap(True)
        ls.addWidget(sync_label)
        self.server_sync_table = self.make_table(
            ["SESSION", "STATUS", "ALPHA", "BETA"], 155, stretch_columns=(0, 2, 3)
        )
        self.server_sync_table.setMinimumHeight(0)
        self.server_sync_table.setMaximumHeight(16777215)
        set_localized_accessible_name(self.server_sync_table, "Sync sessions table")
        self.server_sync_table.cellActivated.connect(
            lambda row, col: self.open_group_session("sync", row)
        )
        ls.addWidget(self.server_sync_table)
        self.server_sync_empty = label("This server has no sync sessions.", muted=True)
        self.server_sync_empty.setWordWrap(True)
        ls.addWidget(self.server_sync_empty)
        layout.addWidget(sync_listing)
        forward_listing, fl = card()
        forward_label = label("Forwarding sessions in the selected group", bold=True)
        forward_label.setWordWrap(True)
        fl.addWidget(forward_label)
        self.server_forward_table = self.make_table(
            ["SESSION", "STATUS", "SOURCE", "DESTINATION"], 130, stretch_columns=(0, 2, 3)
        )
        self.server_forward_table.setMinimumHeight(0)
        self.server_forward_table.setMaximumHeight(16777215)
        set_localized_accessible_name(self.server_forward_table, "Forwarding sessions table")
        self.server_forward_table.cellActivated.connect(
            lambda row, col: self.open_group_session("forward", row)
        )
        fl.addWidget(self.server_forward_table)
        self.server_forward_empty = label("This server has no port forwards.", muted=True)
        self.server_forward_empty.setWordWrap(True)
        fl.addWidget(self.server_forward_empty)
        layout.addWidget(forward_listing)
        layout.addStretch()
        page.setWidget(root)
        return page

    def pick_server_row(self: Any, row: int, col: int) -> None:
        item = self.server_overview.item(row, 0)
        if item:
            index = self.server_selector.findData(item.data(Qt.ItemDataRole.UserRole))
            if index >= 0:
                self.server_selector.setCurrentIndex(index)

    def update_server_groups(self: Any) -> None:
        if not hasattr(self, "server_selector"):
            return
        now = datetime.now(UTC)
        sources = {
            kind: _server_kind_source(self, kind, now=now)
            for kind in ("sync", "forward")
        }
        # A stalled or paused refresh must not leave the last snapshot actionable.
        timer = getattr(self, "_server_expiry_timer", None)
        if timer is not None:
            timer.stop()
            ages = [
                (now - getattr(self.snapshot, f"{kind}_observed_at")).total_seconds()
                for kind, source in sources.items()
                if source in ("fresh", "incomplete")
            ]
            if ages:
                # The exact freshness boundary is inclusive.
                timer.start(int((FRESHNESS_SECONDS - max(ages)) * 1000) + 1)
        groups = group_servers(self.snapshot.sync, self.snapshot.forward)
        self._server_groups = {g.key: g for g in groups}
        current = self.server_selector.currentData()
        choices = [("All Sessions", "__all__")] + [(g.name, g.key) for g in groups]
        visible_choices = [
            (translate_text(name, self.ui_language) if key == "__all__" else name, key)
            for name, key in choices
        ]
        recovering = current == "__unavailable__"
        selected_key = getattr(self, "_unavailable_server_key", None) if recovering else current
        key_present = any(key == selected_key for _, key in choices)
        # Keep the existing unavailable sentinel (and its bulk-action guards),
        # but remember the exact missing group instead of losing its identity.
        missing = selected_key not in (None, "", "__all__") and not key_present
        if recovering:
            authoritative = getattr(self, "demo", False) or (
                not getattr(self.snapshot, "sessions_stale", True)
                and all(source == "fresh" for source in sources.values())
            )
            # A historical/partial row, or an unknown old sentinel, is not
            # enough to re-enable actions for the former selection.
            missing = (
                not key_present
                or selected_key in (None, "", "__all__", "__unavailable__")
                or not authoritative
            )
        self._unavailable_server_key = selected_key if missing else None
        unavailable_text = translate_text(
            "Previously selected group is no longer available", self.ui_language
        )
        server_choices = (
            [*visible_choices, (unavailable_text, "__unavailable__")]
            if missing else visible_choices
        )
        if server_choices != [
            (self.server_selector.itemText(i), self.server_selector.itemData(i))
            for i in range(self.server_selector.count())
        ]:
            self.server_selector.blockSignals(True)
            self.server_selector.clear()
            for name, key in choices:
                if key == "__all__":
                    add_localized_item(self.server_selector, name, key)
                else:
                    self.server_selector.addItem(name, key)
            if missing:
                self.server_selector.addItem(unavailable_text, "__unavailable__")
                self.server_selector.setCurrentIndex(self.server_selector.count() - 1)
            else:
                self.server_selector.setCurrentIndex(
                    max(0, self.server_selector.findData(selected_key))
                )
            self.server_selector.blockSignals(False)
        filter_widget = self.sync_server_filter
        filter_val = filter_widget.currentData()
        filter_missing = (
            filter_val not in (None, "", "__all__")
            and all(key != filter_val for _, key in choices)
        )
        unavailable_text = translate_text(
            "Previously selected group is no longer available", self.ui_language
        )
        filter_choices = (
            [*visible_choices, (unavailable_text, filter_val)]
            if filter_missing else visible_choices
        )
        if filter_choices != [
            (filter_widget.itemText(i), filter_widget.itemData(i))
            for i in range(filter_widget.count())
        ]:
            filter_widget.blockSignals(True)
            filter_widget.clear()
            for name, key in choices:
                if key == "__all__":
                    add_localized_item(filter_widget, name, key)
                else:
                    filter_widget.addItem(name, key)
            if filter_missing:
                # Keep the exact filter identity instead of broadening the
                # session table to All when a group temporarily disappears.
                filter_widget.addItem(unavailable_text, filter_val)
            found = filter_widget.findData(filter_val)
            filter_widget.setCurrentIndex(max(0, found))
            filter_widget.blockSignals(False)
            self.filter_table("sync")
        view = self.server_overview
        selection = _server_table_selection(view)
        old_scroll = view.verticalScrollBar().value()
        view.setSortingEnabled(False)
        view.setUpdatesEnabled(False)
        try:
            view.setRowCount(len(groups))
            for row, group in enumerate(groups):
                values = [
                    group.name,
                    str(len(group.sync_ids)),
                    str(len(group.forward_ids)),
                    str(group.paused),
                    str(group.errors),
                ]
                for col, value in enumerate(values):
                    item = view.item(row, col)
                    if item is None:
                        item = QTableWidgetItem(value)
                        view.setItem(row, col, item)
                    elif item.text() != value:
                        item.setText(value)
                    if col == 0:
                        item.setData(Qt.ItemDataRole.UserRole, group.key)
                        item.setToolTip(value)
            _restore_server_table_selection(view, selection, [group.key for group in groups])
            view.verticalScrollBar().setValue(old_scroll)
        finally:
            view.setUpdatesEnabled(True)
        self.fit_table_to_rows(view)
        if hasattr(self, "server_group_empty"):
            demo = getattr(self, "demo", False)
            current = all(source == "fresh" for source in sources.values())
            if demo:
                set_localized_text(self.server_group_empty, "No server groups in simulated data.",
                    czech="V simulovaných datech nejsou žádné skupiny serverů.")
                set_localized_text(self.server_group_hint,
                    "Simulated server groups. Double-click a server or press Enter to inspect it.",
                    czech="Simulované skupiny serverů. Dvojklikem nebo Enterem skupinu zobrazíte.")
            elif current:
                set_localized_text(
                    self.server_group_empty, "No server groups in the current snapshot."
                )
                set_localized_text(self.server_group_hint,
                    "Double-click a server or press Enter to set the action scope.")
            else:
                set_localized_text(self.server_group_empty,
                    "Complete server grouping cannot be verified from the session lists.",
                    czech="Úplné skupiny serverů nelze z aktuálních seznamů relací ověřit.")
                set_localized_text(self.server_group_hint,
                    "Server groups may be partial or last known. Double-click or Enter to inspect.",
                    czech="Skupiny serverů mohou být neúplné nebo poslední známé. "
                    "Dvojklikem nebo Enterem je zobrazíte.",
                )
            self.server_group_empty.setVisible(not groups)
            self.server_group_hint.setVisible(bool(groups))
            view.setVisible(bool(groups))
        if self.pages.currentIndex() == 10:
            self.update_server_details(now=now)

    def server_targets(self: Any, kind: str, scope: str) -> list[dict[str, Any]]:
        sessions = self.snapshot.sync if kind == "sync" else self.snapshot.forward
        if scope == "all":
            return list(sessions)
        key = self.server_selector.currentData() if hasattr(self, "server_selector") else "__all__"
        if key == "__unavailable__":
            return []
        if key == "__all__":
            return list(sessions)
        return [session for session in sessions if key in session_servers(session, kind)]

    def update_server_details(self: Any, *_args: object, now: datetime | None = None) -> None:
        if not hasattr(self, "server_selector"):
            return
        now = datetime.now(UTC) if now is None else now
        selection_key = self.server_selector.currentData()
        action_buttons = [
            getattr(self, "b_srv_sync", None),
            getattr(self, "b_srv_pause", None),
            getattr(self, "b_srv_resume", None),
            getattr(self, "b_fwd_pause", None),
            getattr(self, "b_fwd_resume", None),
            getattr(self, "server_advanced_button", None),
        ]
        if selection_key == "__unavailable__":
            for btn in action_buttons:
                if btn is not None:
                    btn.setEnabled(False)
            set_localized_text(
                self.server_scope_label,
                "Previously selected group is no longer available · Choose another group or All Sessions",
                czech="Dříve vybraná skupina není dostupná · Vyberte jinou skupinu nebo Všechny relace",
            )
            for empty in (self.server_sync_empty, self.server_forward_empty):
                set_localized_text(empty, "Choose an available group.",
                    czech="Vyberte dostupnou skupinu.")
                empty.show()
            for table in (self.server_sync_table, self.server_forward_table):
                table.setRowCount(0)
                table.hide()
            return
        selection_name = (
            "All Sessions" if selection_key == "__all__" else self.server_selector.currentText()
        )
        sync = self.server_targets("sync", "server")
        forward = self.server_targets("forward", "server")
        demo = getattr(self, "demo", False)
        sources = {
            kind: _server_kind_source(self, kind, now=now)
            for kind in ("sync", "forward")
        }
        sync_enabled = _server_actions_available(self, "sync", sync, now=now)
        forward_enabled = _server_actions_available(self, "forward", forward, now=now)
        enabled_actions = (
            sync_enabled, sync_enabled, sync_enabled,
            forward_enabled, forward_enabled, sync_enabled or forward_enabled,
        )
        for btn, enabled in zip(action_buttons, enabled_actions, strict=True):
            if btn is not None:
                btn.setEnabled(enabled)
        sync_en, sync_cs = _server_count_pair("sync", len(sync), sources["sync"])
        forward_en, forward_cs = _server_count_pair("forward", len(forward), sources["forward"])
        set_localized_text(
            self.server_scope_label,
            f"{selection_name} · {sync_en} · {forward_en}",
            czech=f"{translate_text(selection_name, 'cs')} · {sync_cs} · {forward_cs}",
        )
        for kind, sessions, empty in (
            ("sync", sync, self.server_sync_empty), ("forward", forward, self.server_forward_empty)
        ):
            noun_en = "sync sessions" if kind == "sync" else "port forwards"
            noun_cs = "synchronizace" if kind == "sync" else "přesměrování"
            if sources[kind] == "fresh":
                set_localized_text(empty, f"This group has no {noun_en}.",
                    czech=f"Tato skupina neobsahuje žádné {noun_cs}.")
            elif demo:
                set_localized_text(empty, f"No simulated {noun_en}.",
                    czech=f"Žádné simulované {noun_cs}.")
            else:
                set_localized_text(empty, f"The current {noun_en} list cannot be verified.",
                    czech=f"Aktuální seznam ({noun_cs}) nelze ověřit.")
            empty.setVisible(not sessions)
        for kind, sessions, table in (
            ("sync", sync, self.server_sync_table),
            ("forward", forward, self.server_forward_table),
        ):
            selection = _server_table_selection(table)
            old_scroll = table.verticalScrollBar().value()
            table.setSortingEnabled(False)
            table.setRowCount(len(sessions))
            table.setVisible(bool(sessions))
            for row, sess in enumerate(sessions):
                state = translate_text(classify(sess, kind)[1], self.ui_language)
                if sources[kind] == "demo":
                    state += f" · {translate_text('Simulated data', self.ui_language)}"
                elif sources[kind] in ("stale", "incomplete_stale", "unknown"):
                    state += f" · {translate_text('Unverified status', self.ui_language)}"
                cols = [
                    sess.get("name") or str(sess.get("identifier"))[:20],
                    state,
                    endpoint_text(sess.get("alpha" if kind == "sync" else "source"), kind),
                    endpoint_text(sess.get("beta" if kind == "sync" else "destination"), kind),
                ]
                for col, value in enumerate(cols):
                    item = table.item(row, col)
                    if item is None:
                        item = QTableWidgetItem()
                        table.setItem(row, col, item)
                    item.setText(str(value))
                    item.setToolTip(str(value))
                    if col == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sess.get("identifier"))
            _restore_server_table_selection(
                table, selection, [sess.get("identifier", "") for sess in sessions]
            )
            table.verticalScrollBar().setValue(old_scroll)
            self.fit_table_to_rows(table)

    def open_group_session(self: Any, kind: str, row: int) -> None:
        listing = self.server_sync_table if kind == "sync" else self.server_forward_table
        item = listing.item(row, 0)
        if not item:
            return
        identifier = item.data(Qt.ItemDataRole.UserRole)
        if not identifier:
            return
        identifier_str = str(identifier)
        found = False
        if hasattr(self, "focus_session_from_navigator"):
            found = bool(self.focus_session_from_navigator(kind, identifier_str))
        if not found:
            self.set_page(1 if kind == "sync" else 2)
            if kind == "sync":
                if hasattr(self, "sync_server_filter"):
                    self.sync_server_filter.setCurrentIndex(0)
                if hasattr(self, "sync_search"):
                    self.sync_search.clear()
                if hasattr(self, "sync_state_filter"):
                    self.sync_state_filter.setCurrentIndex(0)
                if hasattr(self, "sync_favorites_only"):
                    self.sync_favorites_only.setChecked(False)
            else:
                if hasattr(self, "forward_search"):
                    self.forward_search.clear()
                if hasattr(self, "forward_state_filter"):
                    self.forward_state_filter.setCurrentIndex(0)
                if hasattr(self, "forward_favorites_only"):
                    self.forward_favorites_only.setChecked(False)
            table = self.sync_table if kind == "sync" else self.forward_table
            model = getattr(table, "model", lambda: None)()
            if model is not None and hasattr(model, "row_for_identifier"):
                target_row = model.row_for_identifier(identifier_str)
                if target_row >= 0:
                    table.selectRow(target_row)
                    table.scrollTo(model.index(target_row, 0))
                    found = True
            elif hasattr(table, "rowCount") and hasattr(table, "item"):
                for r in range(table.rowCount()):
                    row_item = table.item(r, 0)
                    if row_item is not None and (
                        getattr(row_item, "identifier", None) == identifier_str
                        or row_item.data(Qt.ItemDataRole.UserRole) == identifier_str
                    ):
                        table.selectRow(r)
                        if hasattr(table, "scrollToItem"):
                            table.scrollToItem(row_item)
                        found = True
                        break
        if not found:
            QMessageBox.information(
                self,
                translate_text("Session Unavailable", active_language()),
                translate_text(
                    "The selected session is no longer available in the current snapshot.",
                    active_language(),
                ),
            )

    def show_server_advanced_actions(self: Any) -> None:
        """Keep reset/termination out of the one-click toolbar."""
        menu = QMenu(self)
        now = datetime.now(UTC)
        sync_enabled = _server_actions_available(
            self, "sync", self.server_targets("sync", "server"), now=now,
        )
        forward_enabled = _server_actions_available(
            self, "forward", self.server_targets("forward", "server"), now=now,
        )

        scope_key = self.server_selector.currentData()

        def submit_current(kind: str, action: str) -> None:
            if self.server_selector.currentData() == scope_key and _server_actions_available(
                self, kind, self.server_targets(kind, "server")
            ):
                self.bulk_action(kind, action, "server")
            else:
                self.update_server_details()

        reset = menu.addAction(
            translate_text("Reset Sync History…", active_language()),
            lambda: submit_current("sync", "reset"),
        )
        reset.setEnabled(sync_enabled)
        menu.addSeparator()
        terminate_sync = menu.addAction(
            translate_text("Permanently Terminate Sync Sessions…", active_language()),
            lambda: submit_current("sync", "terminate"),
        )
        terminate_sync.setEnabled(sync_enabled)
        terminate_forward = menu.addAction(
            translate_text("Permanently Terminate Forwards…", active_language()),
            lambda: submit_current("forward", "terminate"),
        )
        terminate_forward.setEnabled(forward_enabled)
        menu.exec(self.cursor().pos())
