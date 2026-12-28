"""Own live mode, theme, and language changes for the main window."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QComboBox, QPushButton, QTableView, QTableWidget, QTabWidget, QWidget

from mutaui.adapters.mutagen_client import human_bytes
from mutaui.ui.localization import _LOCALIZED_ITEM_ROLE
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import (
    ADVANCED_ROUTE_IDS,
    resolve_theme,
    set_active_language,
    theme_stylesheet,
    translate,
    translate_route,
    translate_text,
)
from mutaui.ui.settings_registry import setting_tooltip
from mutaui.ui.widgets.health_ring import HealthRing
from mutaui.ui.widgets.session_table import SessionTableModel
from mutaui.ui.widgets.stroke_icons import stroke_icon


def _current_tray_states(
    snapshot: Any, history: dict[tuple[str, str], str]
) -> dict[tuple[str, str], str]:
    """Project retained incident history onto rows admitted by this observation."""
    if not getattr(snapshot, "daemon", False):
        return {}
    current = {}
    for kind in ("sync", "forward"):
        if getattr(snapshot, f"{kind}_status", "unknown") not in ("fresh", "incomplete"):
            continue
        for row in getattr(snapshot, kind, ()):
            identifier = row.get("identifier")
            key = (kind, str(identifier))
            if identifier is not None and key in history:
                current[key] = history[key]
    return current


class PreferencesController:
    def __init__(self, window: Any, *, stylesheet: str = "") -> None:
        self.window = window
        self.stylesheet = stylesheet

    def set_ui_mode(self, mode: str) -> None:
        window = self.window
        window.ui_mode = mode if mode in {"basic", "advanced"} else "basic"
        if hasattr(window, "mode_selector"):
            with QSignalBlocker(window.mode_selector):
                window.mode_selector.setCurrentIndex(window.mode_selector.findData(window.ui_mode))
        advanced = window.ui_mode == "advanced"
        self.update_navigation()
        if (
            not advanced
            and hasattr(window, "pages")
            and hasattr(window, "set_page")
            and PAGE_ROUTES[window.pages.currentIndex()].route_id in ADVANCED_ROUTE_IDS
        ):
            window.set_page(0)

    def update_navigation(self, current_route: str | None = None) -> None:
        window = self.window
        advanced = window.ui_mode == "advanced"
        visible_sections: set[str] = set()
        section_route: str | None = None
        for route, nav_button in zip(PAGE_ROUTES, window.nav, strict=True):
            if route.section:
                section_route = route.route_id
            route_visible = (
                advanced
                or route.route_id == current_route
                or route.route_id not in ADVANCED_ROUTE_IDS
            )
            nav_button.setVisible(route_visible)
            if section_route is not None and route_visible:
                visible_sections.add(section_route)
        for route_id, section_label in window.nav_section_labels.items():
            section_label.setVisible(
                route_id in visible_sections and not getattr(window, "nav_compact", False)
            )

    def apply_theme(self, theme: str) -> None:
        try:
            system_is_light = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light
        except (AttributeError, RuntimeError):
            system_is_light = False
        resolved = resolve_theme(theme, system_is_light=system_is_light)
        if hasattr(self.window, "setProperty"):
            self.window.setProperty("mutauiResolvedTheme", resolved)
        self.window.setStyleSheet(theme_stylesheet(self.stylesheet, resolved))
        if hasattr(self.window, "findChildren"):
            for table in self.window.findChildren(QTableView):
                model = table.model()
                if isinstance(model, SessionTableModel):
                    model.set_theme(resolved)
            for widget in self.window.findChildren(QWidget):
                icon_name = widget.property("mutauiStrokeIcon")
                if isinstance(widget, QPushButton) and isinstance(icon_name, str):
                    widget.setIcon(
                        stroke_icon(icon_name, resolved, primary=widget.objectName() == "primary")
                    )
                base_stylesheet = widget.property("mutauiBaseStyleSheet")
                if isinstance(base_stylesheet, str):
                    widget.setStyleSheet(theme_stylesheet(base_stylesheet, resolved))

    def apply_ui_language(self, language: str) -> None:
        window = self.window
        window.ui_language = set_active_language(language)
        if hasattr(window, "theme_input"):
            for key, name in (
                ("theme", "theme_input"),
                ("language", "language_input"),
                ("binary", "binary_edit"),
                ("interval", "interval_input"),
                ("metric_interval", "metric_interval_input"),
                ("adaptive_poll", "adaptive_input"),
                ("adaptive_fast", "fast_interval_input"),
                ("adaptive_idle", "idle_interval_input"),
                ("adaptive_quiet", "quiet_after_input"),
                ("new_sync_profile", "new_sync_profile_input"),
                ("eco_tray", "eco_tray_input"),
                ("tray", "tray_input"),
                ("alerts", "alert_input"),
            ):
                setting_widget = getattr(window, name, None)
                if setting_widget is not None:
                    setting_widget.setToolTip(setting_tooltip(key, window.ui_language))
        for health_ring in window.findChildren(HealthRing):
            health_ring.set_ui_language(window.ui_language)
        for widget in (window, *window.findChildren(QWidget)):
            source_tooltip = widget.property("mutauiSourceTooltip")
            if isinstance(source_tooltip, str):
                czech_tooltip = widget.property("mutauiCzechTooltip")
                widget.setToolTip(czech_tooltip if window.ui_language == "cs" else source_tooltip)
            source_placeholder = widget.property("mutauiSourcePlaceholder")
            if isinstance(source_placeholder, str):
                czech_placeholder = widget.property("mutauiCzechPlaceholder")
                widget.setPlaceholderText(
                    czech_placeholder if window.ui_language == "cs" else source_placeholder
                )
            source_title = widget.property("mutauiSourceTitle")
            if isinstance(source_title, str):
                czech_title = widget.property("mutauiCzechTitle")
                localized_title = czech_title if window.ui_language == "cs" else source_title
                if widget.property("mutauiTitleKind") == "page":
                    widget.setTitle(localized_title)
                else:
                    widget.setWindowTitle(localized_title)
            source_accessible_name = widget.property("mutauiSourceAccessibleName")
            if isinstance(source_accessible_name, str):
                czech_accessible_name = widget.property("mutauiCzechAccessibleName")
                widget.setAccessibleName(
                    czech_accessible_name if window.ui_language == "cs" else source_accessible_name
                )
            source_accessible_description = widget.property("mutauiSourceAccessibleDescription")
            if isinstance(source_accessible_description, str):
                czech_accessible_description = widget.property("mutauiCzechAccessibleDescription")
                widget.setAccessibleDescription(
                    czech_accessible_description
                    if window.ui_language == "cs"
                    else source_accessible_description
                )
        for widget in (
            *window.findChildren(QWidget),
            *window.findChildren(QAction),
        ):
            source_text = widget.property("mutauiSourceText")
            if isinstance(source_text, str):
                czech_text = widget.property("mutauiCzechText")
                localized = czech_text if window.ui_language == "cs" else source_text
                widget.setText(
                    localized
                    if isinstance(localized, str)
                    else translate_text(source_text, window.ui_language)
                )
        for tabs in window.findChildren(QTabWidget):
            for index in range(tabs.count()):
                title = tabs.tabBar().tabData(index)
                if isinstance(title, str):
                    tabs.setTabText(index, translate_text(title, window.ui_language))
        for combo in window.findChildren(QComboBox):
            for index in range(combo.count()):
                source_item = combo.itemData(index, _LOCALIZED_ITEM_ROLE)
                if isinstance(source_item, str):
                    combo.setItemText(index, translate_text(source_item, window.ui_language))
        for table in window.findChildren(QTableWidget):
            for column in range(table.columnCount()):
                header_item = table.horizontalHeaderItem(column)
                if header_item is None:
                    continue
                source_header = header_item.data(_LOCALIZED_ITEM_ROLE)
                if isinstance(source_header, str):
                    header_item.setText(translate_text(source_header, window.ui_language))
        for table in window.findChildren(QTableView):
            model = table.model()
            if isinstance(model, SessionTableModel):
                model.set_ui_language(window.ui_language)
        for index, route in enumerate(PAGE_ROUTES):
            title = translate_route(route.route_id, "title", window.ui_language, route.title)
            tooltip = translate_route(route.route_id, "tooltip", window.ui_language, route.tooltip)
            window.nav[index].setProperty("mutauiLabel", title)
            window.nav[index].setText("" if getattr(window, "nav_compact", False) else title)
            window.nav[index].setAccessibleName(title)
            window.nav[index].setToolTip(tooltip)
            section_label = window.nav_section_labels.get(route.route_id)
            if section_label is not None and route.section:
                section_label.setText(translate_text(route.section, window.ui_language))
        current_route = PAGE_ROUTES[window.pages.currentIndex()]
        if hasattr(window, "dashboard_sync_all_button"):
            window._update_compact_action_labels()
        window.page_name.setText(
            translate_route(
                current_route.route_id, "title", window.ui_language, current_route.title
            )
        )
        window.page_caption.setText(
            translate_route(
                current_route.route_id,
                "caption",
                window.ui_language,
                current_route.caption,
            )
        )
        if hasattr(window, "last_metrics"):
            metrics = window.last_metrics
            window.gui_usage_label.setText(
                f"{translate_text('Application load', window.ui_language)}: CPU "
                f"{metrics.get('gui_cpu', 0):.1f} %  ·  "
                f"RAM {human_bytes(metrics.get('gui_memory', 0))}  ·  "
                f"{translate_text('measured for the UI process, not Mutagen', window.ui_language)}"
            )
        if hasattr(window, "_last_monitor_stats") and window._stats_cache_range is not None:
            window.apply_statistics(
                window._last_monitor_stats, window._stats_cache_range, observed=False
            )
        if hasattr(window, "monitor_labels") and hasattr(window, "last_metrics"):
            outbound_rate, inbound_rate = window.traffic_rates
            window.monitor_labels["traffic"].setText(
                f"{translate_text('outbound', window.ui_language)} "
                f"{human_bytes(outbound_rate) if outbound_rate is not None else '—'}/s · "
                f"{translate_text('inbound', window.ui_language)} "
                f"{human_bytes(inbound_rate) if inbound_rate is not None else '—'}/s"
            )
            active, problems = window.session_counts
            window.monitor_labels["sessions"].setText(
                f"{active if active is not None else '—'} {translate_text('active', window.ui_language)} · "
                f"{problems if problems is not None else '—'} {translate_text('issues', window.ui_language)}"
            )
        if hasattr(window, "mode_selector"):
            for index, mode in enumerate(("basic", "advanced")):
                window.mode_selector.setItemText(
                    index, translate(f"mode.{mode}", window.ui_language)
                )
        if hasattr(window, "theme_input"):
            for index, theme in enumerate(("system", "light", "dark")):
                window.theme_input.setItemText(
                    index, translate(f"appearance.{theme}", window.ui_language)
                )
            window.language_input.setItemText(
                0, translate("appearance.english", window.ui_language)
            )
            window.language_input.setItemText(1, translate("appearance.czech", window.ui_language))
        window.update_endpoint_sessions(window.snapshot)
        refresh_resource_alert_label = getattr(window, "refresh_resource_alert_label", None)
        if callable(refresh_resource_alert_label):
            refresh_resource_alert_label()
        if getattr(window, "tray", None) is not None:
            window.update_tray_status(
                window.snapshot, _current_tray_states(window.snapshot, window.previous_states or {})
            )
