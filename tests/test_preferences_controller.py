from types import SimpleNamespace
import unittest

from mutaui.ui import preferences_controller
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import ADVANCED_ROUTE_IDS, active_language, set_active_language
from mutaui.ui.preferences_controller import PreferencesController


class _Visibility:
    def __init__(self) -> None:
        self.visible = True

    def setVisible(self, visible: bool) -> None:
        self.visible = visible


class _Text:
    def __init__(self) -> None:
        self.text = ""
        self.tooltip = ""
        self.accessible_name = ""
        self.properties: dict[str, object] = {}

    def setText(self, text: str) -> None:
        self.text = text

    def setToolTip(self, text: str) -> None:
        self.tooltip = text

    def setAccessibleName(self, name: str) -> None:
        self.accessible_name = name

    def setProperty(self, name: str, value: object) -> None:
        self.properties[name] = value

    def property(self, name: str) -> object | None:
        return self.properties.get(name)


def test_basic_mode_hides_advanced_routes_and_leaves_hidden_page() -> None:
    window = SimpleNamespace(
        ui_mode="advanced",
        nav=[_Visibility() for _ in PAGE_ROUTES],
        nav_section_labels={
            route.route_id: _Visibility() for route in PAGE_ROUTES if route.section
        },
        pages=SimpleNamespace(
            currentIndex=lambda: next(
                index
                for index, route in enumerate(PAGE_ROUTES)
                if route.route_id in ADVANCED_ROUTE_IDS
            )
        ),
        page_changes=[],
    )
    window.set_page = window.page_changes.append

    PreferencesController(window).set_ui_mode("basic")

    assert window.ui_mode == "basic"
    assert [button.visible for button in window.nav] == [
        route.route_id not in ADVANCED_ROUTE_IDS for route in PAGE_ROUTES
    ]
    # Diagnostics must remain visible in basic mode
    diag_index = next(i for i, r in enumerate(PAGE_ROUTES) if r.route_id == "diagnostics")
    assert window.nav[diag_index].visible is True
    assert window.page_changes == [0]


def test_apply_theme_uses_system_scheme_and_main_window_stylesheet(monkeypatch) -> None:
    applied: list[str] = []
    monkeypatch.setattr(
        preferences_controller.QGuiApplication,
        "styleHints",
        lambda: SimpleNamespace(colorScheme=lambda: preferences_controller.Qt.ColorScheme.Light),
    )
    monkeypatch.setattr(
        preferences_controller,
        "resolve_theme",
        lambda theme, *, system_is_light: f"{theme}:{system_is_light}",
    )
    monkeypatch.setattr(
        preferences_controller,
        "theme_stylesheet",
        lambda stylesheet, theme: f"{stylesheet}|{theme}",
    )
    window = SimpleNamespace(setStyleSheet=applied.append)

    PreferencesController(window, stylesheet="base-css").apply_theme("system")

    assert applied == ["base-css|system:True"]


def test_apply_ui_language_updates_main_navigation_and_endpoints(monkeypatch) -> None:
    updates: list[object] = []
    nav = [_Text() for _ in PAGE_ROUTES]
    sections = {route.route_id: _Text() for route in PAGE_ROUTES if route.section is not None}
    window = SimpleNamespace(
        findChildren=lambda _kind: [],
        property=lambda _name: None,
        nav=nav,
        nav_section_labels=sections,
        pages=SimpleNamespace(currentIndex=lambda: 0),
        page_name=_Text(),
        page_caption=_Text(),
        snapshot=object(),
        update_endpoint_sessions=updates.append,
    )
    monkeypatch.setattr(preferences_controller, "set_active_language", lambda language: language)

    PreferencesController(window).apply_ui_language("cs")

    assert window.ui_language == "cs"
    assert nav[0].text and nav[0].tooltip
    assert nav[0].accessible_name == nav[0].text
    assert nav[0].property("mutauiLabel") == nav[0].text
    assert window.page_name.text == nav[0].text
    assert updates == [window.snapshot]


class ApplicationLoadLocalizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(set_active_language, active_language())
        self.updates = []
        self.window = SimpleNamespace(
            findChildren=lambda _kind: [],
            property=lambda _name: None,
            nav=[_Text() for _ in PAGE_ROUTES],
            nav_section_labels={},
            pages=SimpleNamespace(currentIndex=lambda: 0),
            page_name=_Text(),
            page_caption=_Text(),
            update_endpoint_sessions=self.updates.append,
            snapshot=object(),
            gui_usage_label=_Text(),
        )

    def test_application_load_language_repaint_preserves_missing_partial_zero_and_actual_values(self):
        cases = (
            ({}, "—", "—"),
            ({"cpu": None, "memory": None, "processes": None}, "—", "—"),
            ({"gui_cpu": None, "gui_memory": None}, "—", "—"),
            ({"gui_cpu": None, "gui_memory": 500}, "—", "500 B"),
            ({"gui_cpu": 12.5, "gui_memory": None}, "12.5 %", "—"),
            ({"gui_cpu": 0.0, "gui_memory": 0}, "0.0 %", "0 B"),
            ({"gui_cpu": 12.5, "gui_memory": 2048}, "12.5 %", "2.0 KB"),
        )
        controller = PreferencesController(self.window)
        for metrics, cpu, memory in cases:
            self.window.last_metrics = dict(metrics)
            for language in ("cs", "en"):
                with self.subTest(metrics=metrics, language=language):
                    updates_before = len(self.updates)
                    controller.apply_ui_language(language)
                    title = "Vytížení aplikace" if language == "cs" else "Application load"
                    note = ("měřeno pro proces aplikace, nikoli pro Mutagen" if language == "cs"
                            else "measured for the UI process, not Mutagen")
                    self.assertEqual(self.window.gui_usage_label.text,
                        f"{title}: CPU {cpu}  ·  RAM {memory}  ·  {note}")
                    self.assertEqual(self.window.last_metrics, metrics)
                    self.assertEqual(self.updates[updates_before:], [self.window.snapshot])

    def test_application_load_repaint_does_not_require_a_constructed_label(self):
        del self.window.gui_usage_label
        self.window.last_metrics = {"gui_cpu": None, "gui_memory": None}
        PreferencesController(self.window).apply_ui_language("cs")
        self.assertEqual(self.updates, [self.window.snapshot])
