"""Keyboard-first, no-network palette for navigation and exact session actions."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any, cast
from unicodedata import combining, normalize

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mutaui.ui.localization import (
    set_localized_accessible_name,
    set_localized_placeholder,
    set_localized_title,
)
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import active_language, translate_route, translate_text
from mutaui.ui.widgets.basic import dialog_heading, label
from mutaui.ui.widgets.stroke_icons import stroke_icon


def _search_text(text: str) -> str:
    return "".join(char for char in normalize("NFD", text.casefold()) if not combining(char))


class QuickNavigator(QDialog):
    """Keyboard-first, no-network palette for navigation and exact session actions."""

    PAGES = tuple(route.title for route in PAGE_ROUTES)
    GLYPHS = tuple(route.glyph for route in PAGE_ROUTES)
    CAPTIONS = tuple(route.search_description for route in PAGE_ROUTES)

    def __init__(
        self,
        parent: QWidget | None,
        commands: Iterable[tuple[str, str | None, str | None, str, str]] = (),
    ) -> None:
        super().__init__(parent)
        set_localized_title(self, "Quick Navigation  ·  Ctrl+K")
        self.setMinimumSize(320, 320)
        self.resize(min(520, parent.width()) if parent is not None else 520, 420)
        self.target: int | None = None
        self.command: tuple[Any, ...] | None = None
        self.commands = tuple(commands)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(23, 21, 23, 21)
        layout.setSpacing(13)
        layout.addWidget(dialog_heading("Go to page or run a command"))
        hint = label(
            "Search pages, sessions, and commands · ↑/↓ to navigate · Enter to choose · Escape to close",
            muted=True,
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        set_localized_placeholder(self.search, "Search pages, sessions, and commands")
        set_localized_accessible_name(self.search, "Search pages, sessions, and commands")
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setSpacing(3)
        self.list.setWordWrap(True)
        set_localized_accessible_name(self.list, "Search results")
        layout.addWidget(self.list, 1)
        self.result_hint = label("", muted=True, size=12)
        self.result_hint.setWordWrap(True)
        self.result_hint.hide()
        layout.addWidget(self.result_hint)
        self.list.currentItemChanged.connect(self._show_result_hint)
        self.no_results = label("No matching pages, sessions, or commands.", muted=True)
        self.no_results.setWordWrap(True)
        self.no_results.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.no_results.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.no_results, 1)
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.choose)
        self.list.itemActivated.connect(lambda _: self.choose())
        self.list.itemDoubleClicked.connect(lambda _: self.choose())
        self.filter("")
        self.search.setFocus()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key_event = cast(QKeyEvent, event)
            if key_event.key() == Qt.Key.Key_Down:
                row = self.list.currentRow()
                if row < self.list.count() - 1:
                    self.list.setCurrentRow(row + 1)
                return True
            if key_event.key() == Qt.Key.Key_Up:
                row = self.list.currentRow()
                if row > 0:
                    self.list.setCurrentRow(row - 1)
                return True
        return super().eventFilter(watched, event)

    def _indexed_commands(
        self, language: str,
    ) -> tuple[tuple[str, str | None, str | None, str, str], ...]:
        """Prepare static display/search metadata once for each palette language."""
        cached = getattr(self, "_command_search_cache", None)
        if cached is not None and cached[0] is self.commands and cached[1] == language:
            return cached[2]

        command_titles = [translate_text(title, language) for _, _, _, title, _ in self.commands]
        title_counts = Counter(command_titles)
        indexed = []
        for (action, kind, identifier, title, searchable), title_localized in zip(
            self.commands, command_titles, strict=True
        ):
            czech_title = title_localized if language == "cs" else translate_text(title, "cs")
            searchable_full = _search_text(f"{title} {czech_title} {searchable}")
            display_title = (
                f"{title_localized} · {identifier}"
                if identifier and title_counts[title_localized] > 1
                else title_localized
            )
            indexed.append((action, kind, identifier, display_title, searchable_full))
        prepared = tuple(indexed)
        self._command_search_cache = (self.commands, language, prepared)
        return prepared

    def filter(self, term: str) -> None:
        self.list.clear()
        query = _search_text(term).split()
        exact_query = " ".join(query)
        exact_count = 0
        lang = active_language()
        parent = self.parentWidget()
        theme = parent.window().property("mutauiResolvedTheme") if parent else None
        for index, route in enumerate(PAGE_ROUTES):
            czech_title = translate_route(route.route_id, "title", "cs", route.title)
            czech_description = translate_text(route.search_description, "cs")
            czech_caption = translate_route(route.route_id, "caption", "cs", route.caption)
            searchable = _search_text(
                f"{route.title} {czech_title} {route.search_description} "
                f"{czech_description} {czech_caption} {route.route_id}"
            )
            if all(word in searchable for word in query):
                title = czech_title if lang == "cs" else route.title
                description = czech_caption if lang == "cs" else route.search_description
                item = QListWidgetItem(stroke_icon(route.route_id, theme or "dark"), title)
                item.setData(Qt.ItemDataRole.UserRole, index)
                item.setToolTip(description)
                if exact_query in (_search_text(route.title), _search_text(czech_title)):
                    self.list.insertItem(exact_count, item)
                    exact_count += 1
                else:
                    self.list.addItem(item)
        for action, kind, identifier, display_title, searchable_full in self._indexed_commands(lang):
            if all(word in searchable_full for word in query):
                item = QListWidgetItem(display_title)
                item.setData(Qt.ItemDataRole.UserRole, ("command", action, kind, identifier))
                item.setToolTip(display_title)
                self.list.addItem(item)
        has_results = self.list.count() > 0
        self.list.setVisible(has_results)
        self.no_results.setVisible(not has_results)
        if has_results:
            self.list.setCurrentRow(0)

    def _show_result_hint(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        text = current.toolTip() if current is not None else ""
        if current is not None and text == current.text():
            text = ""
        self.result_hint.setText(text)
        self.result_hint.setVisible(bool(text))

    def choose(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            value = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(value, tuple) and value[0] == "command":
                self.command = value[1:]
            else:
                self.target = int(value)
            self.accept()


__all__ = ["QuickNavigator"]
