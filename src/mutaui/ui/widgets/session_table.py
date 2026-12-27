"""Optimized model/view adapter for frequently refreshed session tables (CORE-02 / F2-021)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from mutaui.adapters.mutagen_client import classify, conflict_count, endpoint_text, problem_count
from mutaui.services.server_groups import session_servers
from mutaui.ui.preferences import active_language, theme_color, translate_text

TEAL = "#61E0B9"
BLUE = "#ACC4FF"
RED = "#FB8696"
AMBER = "#F2BF70"


class SessionStatusDelegate(QStyledItemDelegate):
    """Draw a readable, textual status on the standard selectable table cell."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        size = super().sizeHint(cell, index)
        # Match the outer and inner horizontal margins used by paint().
        text_width = QFontMetrics(cell.font).horizontalAdvance(cell.text)
        size.setWidth(max(size.width() + 16, text_width + 35))
        return QSize(size)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        text, cell.text = cell.text, ""
        style = cell.widget.style() if cell.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, cell.widget)
        if not text:
            return
        ink = index.data(Qt.ItemDataRole.ForegroundRole)
        if not isinstance(ink, QColor):
            ink = cell.palette.text().color()
        tint = QColor(ink)
        tint.setAlpha(31)
        available = max(0, cell.rect.width() - 15)
        metrics = QFontMetrics(cell.font)
        text_width = metrics.horizontalAdvance(text)
        width = min(available, text_width + 18)
        badge = QRect(cell.rect.x() + 7, cell.rect.center().y() - 11, width, 23)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(badge, 11, 11)
        painter.setPen(ink)
        painter.setFont(cell.font)
        label = (
            text
            if text_width <= width - 18
            else metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, width - 18))
        )
        painter.drawText(badge.adjusted(9, 0, -9, 0), Qt.AlignmentFlag.AlignVCenter, label)
        painter.restore()


@dataclass(slots=True, frozen=True)
class SessionRowPresentation:
    cells: list[str]
    status: str
    identifier: str
    extra: int


def _unique_row_indices(identifiers: Iterable[str]) -> dict[str, int]:
    """Only unambiguous nonempty native identities may be restored or targeted."""
    rows: dict[str, int] = {}
    ambiguous: set[str] = set()
    for row, identifier in enumerate(identifiers):
        if not identifier or identifier in ambiguous:
            continue
        if identifier in rows:
            del rows[identifier]
            ambiguous.add(identifier)
        else:
            rows[identifier] = row
    return rows


class SessionTableModel(QAbstractTableModel):
    """Data adapter for session lists with ID index and presentation caching."""

    def __init__(
        self,
        headers: Sequence[str],
        kind: str,
        *,
        dashboard: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.headers = list(headers)
        self.kind = kind
        self.dashboard = dashboard
        self.sessions: list[dict[str, Any]] = []
        self.favorites: set[str] = set()
        self.sort_column = -1
        self.sort_order = Qt.SortOrder.AscendingOrder
        self.ui_language = active_language()
        self.theme = "dark"
        self._id_to_row: dict[str, int] = {}
        self._presentation_cache: list[SessionRowPresentation] = []
        self._filter_cache: list[tuple[str, str, str, frozenset[str]]] | None = None

    def set_theme(self, theme: str) -> None:
        if theme == self.theme:
            return
        self.theme = theme
        if self.rowCount() and self.columnCount() > 1:
            self.dataChanged.emit(
                self.index(0, 1),
                self.index(self.rowCount() - 1, 1),
                [Qt.ItemDataRole.ForegroundRole],
            )

    def set_ui_language(self, language: str) -> None:
        changed = language != self.ui_language
        self.ui_language = language
        self._filter_cache = None
        self._presentation_cache = [self._build_presentation(session) for session in self.sessions]
        if changed and self.sort_column == 1 and self.rowCount() > 1:
            # The displayed status labels changed, so preserve the active sort
            # and persistent indexes using the same layout path as a header click.
            self.sort(1, self.sort_order)
        if self.rowCount() and self.columnCount():
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [
                    Qt.ItemDataRole.DisplayRole,
                    Qt.ItemDataRole.ToolTipRole,
                    Qt.ItemDataRole.AccessibleTextRole,
                ],
            )
        if self.columnCount():
            self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.columnCount() - 1)

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.sessions)

    def columnCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.headers)

    def _build_presentation(self, session: dict[str, Any]) -> SessionRowPresentation:
        status, description = classify(session, self.kind)
        identifier = str(session.get("identifier") or "")
        name = (
            session.get("name") or identifier[:22] or translate_text("(unnamed)", self.ui_language)
        )
        if identifier in self.favorites:
            name = "★ " + name
        source = endpoint_text(session.get("alpha" if self.kind == "sync" else "source"), self.kind)
        target = endpoint_text(
            session.get("beta" if self.kind == "sync" else "destination"),
            self.kind,
        )
        extra = (
            conflict_count(session) + problem_count(session)
            if self.kind == "sync"
            else int(session.get("openConnections") or 0)
            if str(session.get("openConnections") or "").isdigit()
            else 0
        )
        cells = [name, description, source, target] + (
            []
            if self.dashboard
            else [str(session.get("openConnections", 0)) if self.kind != "sync" else str(extra)]
        )
        return SessionRowPresentation(
            cells=cells,
            status=status,
            identifier=identifier,
            extra=extra,
        )

    def _cells(self, session: dict[str, Any]) -> tuple[list[str], str, str, int]:
        ident = session.get("identifier")
        row = self._id_to_row.get(ident, -1) if ident is not None else -1
        if 0 <= row < len(self._presentation_cache):
            pres = self._presentation_cache[row]
            return pres.cells, pres.status, pres.identifier, pres.extra
        pres = self._build_presentation(session)
        return pres.cells, pres.status, pres.identifier, pres.extra

    def _text_sort_key(self, pres: SessionRowPresentation, column: int) -> str:
        value = pres.cells[column]
        if column == 1:
            value = translate_text(value, self.ui_language)
        return value.casefold()

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self.sessions)):
            return None
        row = index.row()
        pres = (
            self._presentation_cache[row]
            if 0 <= row < len(self._presentation_cache)
            else self._build_presentation(self.sessions[row])
        )

        cells = pres.cells
        value = cells[index.column()]
        if role in (
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.ToolTipRole,
            Qt.ItemDataRole.AccessibleTextRole,
        ):
            if index.column() == 1:
                return translate_text(value, self.ui_language)
            return value
        if role == Qt.ItemDataRole.UserRole and index.column() == 0:
            return pres.identifier
        if role == Qt.ItemDataRole.ForegroundRole and index.column() == 1:
            color = {
                "active": TEAL,
                "busy": BLUE,
                "error": RED,
                "paused": AMBER,
            }.get(pres.status)
            return QColor(theme_color(color, self.theme)) if color else None
        if role == Qt.ItemDataRole.FontRole and index.column() == 0:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.UserRole + 1:
            return (
                pres.extra
                if index.column() == len(cells) - 1 and not self.dashboard
                else self._text_sort_key(pres, index.column())
            )
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            header = self.headers[section] if 0 <= section < len(self.headers) else None
            return translate_text(header, self.ui_language) if header else None
        return None

    def set_sessions(
        self,
        sessions: Sequence[dict[str, Any]],
        favorites: Sequence[str] = (),
    ) -> None:
        """Preserve stable native session identity across polling refreshes.

        Incremental changes preserve persistent indexes for small ordered
        insertions/removals. Reorders, duplicates and large replacements
        conservatively reset the model. No native session state is modified.
        """
        self._filter_cache = None
        incoming = list(sessions)
        previous = self._presentation_cache
        self.favorites = set(favorites)
        presentation = [self._build_presentation(session) for session in incoming]
        if self.sort_column >= 0:
            column = self.sort_column
            last = len(self.headers) - 1

            def sort_key(item: tuple[dict[str, Any], SessionRowPresentation]) -> Any:
                pres = item[1]
                if not self.dashboard and column == last:
                    return pres.extra
                return self._text_sort_key(pres, column)

            pairs = sorted(
                zip(incoming, presentation, strict=True),
                key=sort_key,
                reverse=self.sort_order == Qt.SortOrder.DescendingOrder,
            )
            incoming = [session for session, _presentation in pairs]
            presentation = [pres for _session, pres in pairs]

        old_ids = tuple(item.identifier for item in previous)
        new_ids = tuple(item.identifier for item in presentation)
        stable_rows = (
            old_ids == new_ids
            and len(previous) == len(presentation)
            and all(new_ids)
            and len(set(new_ids)) == len(new_ids)
        )
        if stable_rows:
            self.sessions = incoming
            self._presentation_cache = presentation
            self._id_to_row = _unique_row_indices(new_ids)
            if self.columnCount():
                for index, (before, after) in enumerate(zip(previous, presentation, strict=True)):
                    if before != after:
                        self.dataChanged.emit(
                            self.index(index, 0),
                            self.index(index, self.columnCount() - 1),
                            [],
                        )
            return

        # For small structural deltas where surviving IDs retain their relative
        # order, use Qt insert/remove signals rather than invalidating the whole
        # view (including scroll position and persistent selection indexes).
        old_set = set(old_ids)
        new_set = set(new_ids)
        identity_is_unambiguous = (
            bool(old_ids)
            and bool(new_ids)
            and all(old_ids)
            and all(new_ids)
            and len(old_set) == len(old_ids)
            and len(new_set) == len(new_ids)
        )
        old_survivors = tuple(identifier for identifier in old_ids if identifier in new_set)
        new_survivors = tuple(identifier for identifier in new_ids if identifier in old_set)
        change_count = len(old_set - new_set) + len(new_set - old_set)
        if identity_is_unambiguous and old_survivors == new_survivors and change_count <= 64:
            old_presentation = {item.identifier: item for item in previous}
            for index in range(len(self.sessions) - 1, -1, -1):
                if old_ids[index] not in new_set:
                    self.beginRemoveRows(QModelIndex(), index, index)
                    del self.sessions[index]
                    del self._presentation_cache[index]
                    self.endRemoveRows()

            for index, identifier in enumerate(new_ids):
                if (
                    index < len(self._presentation_cache)
                    and self._presentation_cache[index].identifier == identifier
                ):
                    continue
                self.beginInsertRows(QModelIndex(), index, index)
                self.sessions.insert(index, incoming[index])
                self._presentation_cache.insert(index, presentation[index])
                self.endInsertRows()

            self.sessions = incoming
            self._presentation_cache = presentation
            self._id_to_row = _unique_row_indices(new_ids)
            if self.columnCount():
                for index, item in enumerate(presentation):
                    if (
                        item.identifier in old_presentation
                        and old_presentation[item.identifier] != item
                    ):
                        self.dataChanged.emit(
                            self.index(index, 0),
                            self.index(index, self.columnCount() - 1),
                            [],
                        )
            return

        self.beginResetModel()
        self.sessions = incoming
        self._presentation_cache = presentation
        self._id_to_row = _unique_row_indices(new_ids)
        self.endResetModel()

    def _rebuild_indices_and_cache(self) -> None:
        self._filter_cache = None
        self._id_to_row = _unique_row_indices(
            str(session.get("identifier") or "") for session in self.sessions
        )
        self._presentation_cache = [self._build_presentation(session) for session in self.sessions]

    def row_for_identifier(self, identifier: Any) -> int:
        return self._id_to_row.get(str(identifier or ""), -1)

    def filter_entries(self) -> list[tuple[str, str, str, frozenset[str]]]:
        """Return cached searchable values without per-cell Qt calls per keystroke."""
        if self._filter_cache is None:
            self._filter_cache = [
                (
                    pres.identifier,
                    " ".join(
                        translate_text(cell, self.ui_language) if index == 1 else cell
                        for index, cell in enumerate(pres.cells)
                    ).casefold(),
                    pres.status,
                    frozenset(session_servers(session, self.kind)),
                )
                for session, pres in zip(self.sessions, self._presentation_cache, strict=True)
            ]
        return self._filter_cache

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        if not 0 <= column < len(self.headers):
            return
        self._filter_cache = None
        # Persistent QModelIndex objects exist for *any* column; UserRole
        # exposes the session identifier on column 0 only. Mapping other
        # columns by UserRole would silently invalidate their persistent index.
        persistent = self.persistentIndexList()
        positions = [(index.row(), index.column()) for index in persistent]
        self.layoutAboutToBeChanged.emit()
        self.sort_column = column
        self.sort_order = order
        old_rows = self._sort_rows()
        new_position_by_old = {old: new for new, old in enumerate(old_rows)}
        updated = [
            self.index(new_position_by_old[old], col)
            if old in new_position_by_old
            else QModelIndex()
            for old, col in positions
        ]
        self.changePersistentIndexList(persistent, updated)
        self.layoutChanged.emit()

    def _sort_rows(self) -> list[int]:
        """Sort cached presentations and return the old position of each row.

        The explicit old-row mapping handles repeated/empty native IDs without
        losing persistent selection and avoids recomputing expensive cell data.
        """
        reverse = self.sort_order == Qt.SortOrder.DescendingOrder

        def sort_key(item: tuple[int, dict[str, Any], SessionRowPresentation]) -> Any:
            _old, _session, pres = item
            if not self.dashboard and self.sort_column == len(pres.cells) - 1:
                return pres.extra
            return self._text_sort_key(pres, self.sort_column)

        rows = [
            (
                old,
                session,
                self._presentation_cache[old]
                if old < len(self._presentation_cache)
                else self._build_presentation(session),
            )
            for old, session in enumerate(self.sessions)
        ]
        rows.sort(key=sort_key, reverse=reverse)
        self.sessions = [session for _old, session, _pres in rows]
        self._presentation_cache = [pres for _old, _session, pres in rows]
        self._id_to_row = _unique_row_indices(pres.identifier for pres in self._presentation_cache)
        return [old for old, _session, _pres in rows]
