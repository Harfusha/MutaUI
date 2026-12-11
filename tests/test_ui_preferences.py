import ast
import re
from collections import Counter
from pathlib import Path

from PySide6.QtGui import QKeySequence

from mutaui.adapters.settings import DEFAULT_SETTINGS, validate_settings
from mutaui.services.conflict_resolver import MANUAL_RESOLUTION_DISABLED_REASON
from mutaui.ui.page_shell import PAGE_ROUTES
from mutaui.ui.preferences import (
    _DIALOG_CATALOG,
    _PLACEHOLDER_CATALOG,
    _ROUTE_CATALOG,
    _TEXT_CATALOG,
    _TITLE_CATALOG,
    _TOOLTIP_CATALOG,
    ADVANCED_ROUTE_IDS,
    native_shortcut_text,
    resolve_theme,
    theme_stylesheet,
    translate,
    translate_route,
    translate_text,
)


def test_shortcut_labels_use_qt_native_key_sequence_text():
    native = QKeySequence("Ctrl+K").toString(QKeySequence.SequenceFormat.NativeText)
    assert native_shortcut_text("Open palette · Ctrl+K") == f"Open palette · {native}"
    shifted = QKeySequence("Ctrl+Shift+1").toString(QKeySequence.SequenceFormat.NativeText)
    assert native_shortcut_text("Ctrl+Shift+1") == shifted


def test_ui_preferences_default_to_system_theme_and_english():
    assert DEFAULT_SETTINGS["theme"] == "system"
    assert DEFAULT_SETTINGS["language"] == "en"


def test_interpolated_status_and_confirmation_messages_have_czech_templates():
    cases = {
        "Loaded {path} · SHA-256 {sha256} · source retained for collision checks.": (
            "Načteno /tmp/mutagen.yml · SHA-256 abc123 · zdroj je zachován pro kontrolu kolizí."
        ),
        "Invalid source retained unchanged: {error}": "Neplatný zdroj zůstává beze změny: parse error",
        "Saved safely. Backup: {backup} · new SHA-256 {sha256}": (
            "Bezpečně uloženo. Záloha: /tmp/settings.bak · nový SHA-256 abc123"
        ),
        "Legacy settings migrated; exact source backup created.": (
            "Starší nastavení byla migrována; byla vytvořena přesná záloha zdroje."
        ),
        "Exact backup: {path}": "Přesná záloha: /tmp/mutagen.yml",
        "Restore the exact settings bytes from this backup? A backup of current settings will also be kept.\n\n{backup}": (
            "Obnovit z této zálohy přesné bajty nastavení? Zároveň se uchová záloha současného nastavení.\n\n/tmp/settings.bak"
        ),
        "Exact migration backup restored: {path}": "Přesná záloha migrace obnovena: /tmp/mutagen.yml",
        "Connect to {alias} now? OpenSSH may run local commands configured for this alias, such as Match exec or ProxyCommand. The test uses BatchMode and StrictHostKeyChecking=yes. It will not add or replace host keys.": (
            "Připojit se nyní k devbox? OpenSSH může spustit místní příkazy nastavené pro tento alias, například Match exec nebo ProxyCommand. Test používá BatchMode a StrictHostKeyChecking=yes. Nepřidá ani nenahradí hostitelské klíče."
        ),
    }
    values = {
        "path": "/tmp/mutagen.yml",
        "sha256": "abc123",
        "error": "parse error",
        "backup": "/tmp/settings.bak",
        "alias": "devbox",
    }

    for template, expected in cases.items():
        assert translate_text(template, "en").format(**values) == template.format(**values)
        assert translate_text(template, "cs").format(**values) == expected


def test_manual_resolution_disabled_reason_explains_czech_safety_blocker():
    translated = translate_text(MANUAL_RESOLUTION_DISABLED_REASON, "cs").casefold()

    assert "nedokáže uzamknout všechny klienty mutagenu" in translated
    assert "kontrolovaný soubor" in translated
    assert "obnovit pozastavenou relaci" in translated
    assert "výhradní zámek" in translated
    assert "bezpečnou obnovu" in translated
    assert "mimo mutaui" in translated


def test_ui_preferences_validate_supported_theme_and_language():
    result = validate_settings({"theme": "light", "language": "cs"})

    assert result.values["theme"] == "light"
    assert result.values["language"] == "cs"
    assert not result.warnings


def test_invalid_ui_preferences_fall_back_without_rejecting_other_settings():
    result = validate_settings({"theme": "neon", "language": "fr", "interval": 8})

    assert result.values["theme"] == "system"
    assert result.values["language"] == "en"
    assert result.values["interval"] == 8
    assert len(result.warnings) == 2


def test_theme_resolution_and_initial_translation_catalog():
    assert resolve_theme("system", system_is_light=True) == "light"
    assert resolve_theme("system", system_is_light=False) == "dark"
    assert resolve_theme("dark", system_is_light=True) == "dark"
    assert translate("mode.basic", "cs") == "Základní"
    assert translate("mode.advanced", "en") == "Advanced"
    assert translate("mode.basic", "fr") == "Basic"


def test_settings_recovery_notice_has_czech_translation():
    assert (
        translate_text("Settings were restored from the last valid backup. Review Settings.", "cs")
        == "Nastavení byla obnovena z poslední platné zálohy. Zkontrolujte Nastavení."
    )
    assert translate("unregistered.translation.key", "cs") == "unregistered.translation.key"


def test_theme_stylesheet_only_replaces_dark_colors_in_light_mode():
    stylesheet = "QWidget { color: #101824; background: #111D2B; }"

    assert theme_stylesheet(stylesheet, "dark") == stylesheet
    light = theme_stylesheet(stylesheet, "light")
    assert light != stylesheet
    assert "#EDF1F5" in light
    assert "#FFFFFF" in light


def test_wizard_pages_follow_the_active_theme_colors():
    from mutaui.ui.preferences import theme_color
    from mutaui.ui.styles.main_stylesheet import BG, CSS, TEXT

    assert f"QWizard, QWizardPage {{ background: {BG}; color: {TEXT}; }}" in CSS
    light = theme_stylesheet(CSS, "light")
    assert (
        f"QWizard, QWizardPage {{ background: {theme_color(BG, 'light')}; "
        f"color: {theme_color(TEXT, 'light')}; }}" in light
    )


def test_only_secondary_pages_are_hidden_in_basic_mode():
    route_ids = {route.route_id for route in PAGE_ROUTES}
    assert route_ids >= ADVANCED_ROUTE_IDS
    assert {
        "action-history",
        "daemon",
        "monitoring",
        "alerts",
        "endpoints",
        "servers",
    } == ADVANCED_ROUTE_IDS


def test_route_and_shared_widget_texts_have_czech_catalog_entries():
    assert translate_route("overview", "title", "cs", "Overview") == "Přehled"
    assert translate_route("settings", "title", "cs", "Settings") == "Nastavení"
    assert translate_route("settings", "title", "en", "Settings") == "Settings"
    assert translate_text("WORKSPACE", "cs") == "PRACOVNÍ PROSTOR"


def test_dynamic_mutagen_status_and_endpoint_messages_are_localized():
    statuses = {
        "Disconnected": "Odpojeno",
        "Halted: empty root": "Pozastaveno: kořen je prázdný",
        "Halted: deleted root": "Pozastaveno: kořen byl odstraněn",
        "Halted: root type change": "Pozastaveno: změnil se typ kořene",
        "Connecting ALPHA": "Připojování k ALPHA",
        "Connecting BETA": "Připojování k BETA",
        "Watching": "Sledování změn",
        "Scanning": "Prohledávání",
        "Waiting to retry": "Čekání na opakování",
        "Reconciling": "Vyhodnocování změn",
        "Staging to ALPHA": "Příprava pro ALPHA",
        "Staging to BETA": "Příprava pro BETA",
        "Saving": "Ukládání",
        "Connecting source": "Připojování ke zdroji",
        "Connecting destination": "Připojování k cíli",
        "Forwarding active": "Přesměrování aktivní",
        "Needs attention": "Vyžaduje pozornost",
    }
    assert {text: translate_text(text, "cs") for text in statuses} == statuses
    assert translate_text("The local Mutagen daemon is unavailable.", "cs") == (
        "Místní služba Mutagen není dostupná."
    )
    assert translate_text("Unknown native status 99", "cs") == "Unknown native status 99"
    assert translate_text("Connecting ALPHA", "en") == "Connecting ALPHA"


def test_action_history_export_privacy_tooltip_is_localized():
    source = (
        "Exports the original event text. It may include paths or error details; "
        "review before sharing."
    )

    assert translate_text(source, "en") == source
    assert translate_text(source, "cs") == (
        "Exportuje původní text událostí. Může obsahovat cesty nebo podrobnosti "
        "chyb; před sdílením jej zkontrolujte."
    )


def test_czech_text_catalog_preserves_named_format_fields():
    field_pattern = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")

    for source, translated in _TEXT_CATALOG.items():
        assert Counter(field_pattern.findall(translated)) == Counter(
            field_pattern.findall(source)
        ), source


def test_global_yaml_post_save_change_warning_is_localized():
    english = (
        "The file changed after save and before reload. Your draft was kept; "
        "the current file was not overwritten."
    )
    assert translate_text(english, "en") == english
    assert translate_text(english, "cs") == (
        "Soubor se po uložení a před opětovným načtením změnil. "
        "Koncept zůstal zachován; aktuální soubor nebyl přepsán."
    )


def test_session_export_menu_label_translates_from_english_source():
    assert translate_text("Export JSON", "en") == "Export JSON"
    assert translate_text("Export JSON", "cs") == "Exportovat JSON"


def test_demo_mutagen_version_translates_without_changing_version_or_demo_marker():
    source = "Mutagen version 0.18.1 (demo data)"
    assert translate_text(source, "en") == source
    assert translate_text(source, "cs") == "Verze Mutagenu 0.18.1 (ukázková data)"


def test_safe_diagnostics_and_daemon_start_titles_are_localized():
    cases = (
        ("Export Safe Diagnostics", "Export bezpečné diagnostiky"),
        ("Register Mutagen Daemon Start?", "Zaregistrovat spouštění služby Mutagen?"),
    )
    for english, czech in cases:
        assert translate_text(english, "en") == english
        assert translate_text(english, "cs") == czech


def test_conflict_recovery_instructions_are_localized():
    instructions = (
        "Automatic recovery is not available in the app. Do not move, delete, or overwrite "
        "any of these files or recovery records; keep affected sessions paused while reviewing "
        "them. Ask a qualified administrator for help before making changes.",
        "Automatická obnova není v aplikaci dostupná. Žádné z uvedených souborů ani záznamů "
        "obnovy nepřesouvejte, nemažte ani nepřepisujte; dotčené relace ponechte během kontroly "
        "pozastavené. Než provedete jakékoli změny, požádejte o pomoc kvalifikovaného správce.",
    )
    assert translate_text(instructions[0], "en") == instructions[0]
    assert translate_text(instructions[0], "cs") == instructions[1]


def test_interpolated_error_and_monitoring_messages_translate():
    assert translate_text("Test failed: {message}", "cs").format(message="denied") == (
        "Test selhal: denied"
    )
    assert (
        translate_text("Could not save onboarding status: {error}", "cs").format(error="read-only")
        == "Nepodařilo se uložit stav průvodce: read-only"
    )
    assert (
        translate_text("Process monitoring: {message}", "cs").format(message="unavailable")
        == "Sledování procesů: unavailable"
    )
    assert (
        translate_text("History: {count} records reported dropped or failed", "cs").format(count=3)
        == "Počet evidovaných vynechaných nebo chybně zapsaných záznamů historie: 3"
    )
    assert translate_text("History: last record not accepted", "cs") == (
        "Poslední záznam historie nebyl přijat"
    )
    assert translate_text(
        "History: last record not accepted; {count} reported drops or failures", "cs"
    ).format(count=5) == (
        "Poslední záznam historie nebyl přijat; evidované vynechané nebo chybně zapsané záznamy: 5"
    )
    assert (
        translate_text("Session needs attention: {title}", "cs").format(title="Exact session")
        == "Relace vyžaduje pozornost: Exact session"
    )
    assert (
        translate_text("Number of sessions needing attention: {count}", "cs").format(count=2)
        == "Počet relací vyžadujících pozornost: 2"
    )
    assert (
        translate_text("Session recovered: {title}", "cs").format(title="Exact session")
        == "Relace obnovena: Exact session"
    )
    assert (
        translate_text("Number of recovered sessions: {count}", "cs").format(count=2)
        == "Počet obnovených relací: 2"
    )


def test_literal_ui_text_calls_have_czech_catalog_entries():
    root = Path(__file__).parents[1]
    sources = [root / "app.py", *sorted((root / "src/mutaui/ui").rglob("*.py"))]
    source_texts = set()
    translated_texts = set()
    tooltip_texts = set()
    placeholder_texts = set()

    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else ""
            )
            arg_index = 1 if name == "set_localized_text" else 0
            if (
                name == "translate_text"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                translated_texts.add(node.args[0].value)
            if (
                name
                in {
                    "label",
                    "button",
                    "set_localized_text",
                    "localized_label",
                    "localized_button",
                    "localized_checkbox",
                    "localized_action",
                }
                and len(node.args) > arg_index
                and isinstance(node.args[arg_index], ast.Constant)
                and isinstance(node.args[arg_index].value, str)
            ):
                source_texts.add(node.args[arg_index].value)
            if (
                name == "set_localized_tooltip"
                and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                tooltip_texts.add(node.args[1].value)
            if (
                name == "set_localized_placeholder"
                and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
            ):
                placeholder_texts.add(node.args[1].value)

    assert source_texts <= _TEXT_CATALOG.keys()
    assert translated_texts <= set().union(
        _DIALOG_CATALOG,
        _PLACEHOLDER_CATALOG,
        _TEXT_CATALOG,
        _TITLE_CATALOG,
        _TOOLTIP_CATALOG,
    )
    assert tooltip_texts <= _TOOLTIP_CATALOG.keys()
    assert placeholder_texts <= _PLACEHOLDER_CATALOG.keys()
    for route in PAGE_ROUTES:
        assert {"title", "caption", "tooltip"} <= _ROUTE_CATALOG[route.route_id].keys()


def test_literal_tooltips_have_czech_catalog_entries():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    tooltip_texts = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "set_localized_tooltip"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    }

    assert tooltip_texts <= _TOOLTIP_CATALOG.keys()


def test_literal_placeholders_have_czech_catalog_entries():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    placeholders = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "set_localized_placeholder"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    }

    assert placeholders <= _PLACEHOLDER_CATALOG.keys()


def test_literal_titles_have_czech_catalog_entries():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    titles = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "set_localized_title"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    }

    assert titles <= _TITLE_CATALOG.keys()


def test_static_message_dialog_copy_uses_czech_catalog():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"warning", "information", "question", "critical"}
        ):
            continue
        for index in (1, 2):
            if index >= len(node.args):
                continue
            translated = node.args[index]
            if isinstance(translated, ast.Constant) and isinstance(translated.value, str):
                assert not translated.value
                continue
            if not isinstance(translated, ast.Call):
                continue
            if not (
                isinstance(translated.func, ast.Name)
                and translated.func.id == "translate_text"
                and translated.args
                and isinstance(translated.args[0], ast.Constant)
                and isinstance(translated.args[0].value, str)
            ):
                continue
            assert (
                translated.args[0].value in _DIALOG_CATALOG
                or translate_text(translated.args[0].value, "cs") != translated.args[0].value
            )


def test_file_dialog_titles_and_filters_use_czech_catalog():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"getOpenFileName", "getSaveFileName", "getExistingDirectory"}
        ):
            continue
        indexes = (1,) if node.func.attr == "getExistingDirectory" else (1, 3)
        for index in indexes:
            if index >= len(node.args):
                continue
            value = node.args[index]
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                assert not value.value
                continue
            assert isinstance(value, ast.Call)
            assert isinstance(value.func, ast.Name) and value.func.id == "translate_text"
            assert value.args and isinstance(value.args[0], ast.Constant)
            assert (
                value.args[0].value in _DIALOG_CATALOG
                or translate_text(value.args[0].value, "cs") != value.args[0].value
            )


def test_form_rows_and_combo_items_have_czech_catalog_entries():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    row_texts = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "add_localized_row"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    }
    item_texts = {
        node.args[1].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "add_localized_item"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    }
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "add_localized_items"
            and len(node.args) > 1
            and isinstance(node.args[1], (ast.List, ast.Tuple))
        ):
            item_texts.update(
                value.value
                for value in node.args[1].elts
                if isinstance(value, ast.Constant) and isinstance(value.value, str)
            )

    assert row_texts <= _TEXT_CATALOG.keys()
    assert item_texts <= _TEXT_CATALOG.keys()


def test_input_dialog_titles_and_prompts_use_czech_catalog():
    application = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(application.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "getText"
        ):
            continue
        for value in node.args[1:3]:
            if (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Attribute)
                and value.func.attr == "format"
                and isinstance(value.func.value, ast.Call)
                and isinstance(value.func.value.func, ast.Name)
                and value.func.value.func.id == "translate_text"
            ):
                continue
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                assert not value.value
                continue
            assert isinstance(value, ast.Call)
            assert isinstance(value.func, ast.Name) and value.func.id == "translate_text"
            assert value.args and isinstance(value.args[0], ast.Constant)
            assert value.args[0].value in _DIALOG_CATALOG
