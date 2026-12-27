"""Stable page metadata and on-demand stacked-page construction."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

from PySide6.QtWidgets import QStackedWidget, QWidget


@dataclass(frozen=True, slots=True)
class PageRoute:
    route_id: str
    title: str
    caption: str
    search_description: str
    glyph: str
    tooltip: str
    section: str | None = None


PAGE_ROUTES = (
    PageRoute(
        "overview",
        "Overview",
        "Current sync status and system resource usage",
        "Session overview and system resource usage",
        "◈",
        "Ctrl+1 · Status overview and graphs",
        "Workspace",
    ),
    PageRoute(
        "sync",
        "Sync",
        "Create sync sessions and track file changes",
        "Manage sync sessions",
        "⇄",
        "Ctrl+2 · Manage sync sessions",
    ),
    PageRoute(
        "forwarding",
        "Forwarding",
        "Forward ports and track data transfers",
        "Manage port-forwarding sessions",
        "↗",
        "Ctrl+3 · Manage port-forwarding sessions",
    ),
    PageRoute(
        "action-history",
        "Action History",
        "Review app events and search logs",
        "Records of commands run through the application",
        "≡",
        "Ctrl+4 · Action records",
        "Tools",
    ),
    PageRoute(
        "daemon",
        "Daemon",
        "Start or stop the Mutagen daemon",
        "Mutagen daemon control and registration",
        "◉",
        "Ctrl+5 · Daemon — start / stop / register",
    ),
    PageRoute(
        "settings",
        "Settings",
        "Configure appearance, refresh intervals and the CLI",
        "CLI path, intervals and application behaviour",
        "⚙",
        "Ctrl+6 · Application settings",
    ),
    PageRoute(
        "monitoring",
        "Monitoring",
        "Explore CPU, memory, disk and network activity",
        "Historical CPU, RAM and traffic graphs",
        "▥",
        "Ctrl+7 · Monitoring – historical graphs",
    ),
    PageRoute(
        "diagnostics",
        "Diagnostics",
        "Investigate session issues and export diagnostics",
        "Session issues and diagnostics export",
        "⚕",
        "Ctrl+8 · Diagnostics and export",
    ),
    PageRoute(
        "alerts",
        "Alerts",
        "Set resource limits and session alerts",
        "Resource limits and alert rules",
        "♢",
        "Ctrl+9 · Resource alerts",
    ),
    PageRoute(
        "endpoints",
        "Endpoints",
        "Compare endpoints for the selected session",
        "ALPHA/BETA endpoint status from the daemon",
        "◎",
        "Ctrl+0 · ALPHA / BETA endpoint status",
        "Connections",
    ),
    PageRoute(
        "servers",
        "Servers",
        "Manage sessions by remote host",
        "Server groups and bulk actions",
        "▣",
        "Ctrl+Shift+1 · Server groups and bulk actions",
    ),
)


class LazyStackedWidget(QStackedWidget):
    """Stack pages by stable index and construct registered pages on first use."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._page_factories: dict[int, Callable[[], QWidget]] = {}

    def add_lazy_page(self, factory: Callable[[], QWidget]) -> int:
        index = self.addWidget(QWidget())
        self._page_factories[index] = factory
        return index

    def is_page_built(self, index: int) -> bool:
        return index not in self._page_factories

    def ensure_page(self, index: int) -> QWidget:
        factory = self._page_factories.pop(index, None)
        if factory is None:
            page = cast(QWidget | None, self.widget(index))
            if page is None:
                raise IndexError(f"No page registered at index {index}")
            return page

        try:
            page = factory()
        except Exception:
            self._page_factories[index] = factory
            raise
        placeholder = self.widget(index)
        if placeholder is None:
            self._page_factories[index] = factory
            raise IndexError(f"No placeholder registered at index {index}")
        self.removeWidget(placeholder)
        self.insertWidget(index, page)
        placeholder.deleteLater()
        return page

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= index < self.count():
            self.ensure_page(index)
        super().setCurrentIndex(index)
