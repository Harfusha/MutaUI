"""UI formatters, helpers, and detail HTML renderers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from html import escape as html_escape
from pathlib import Path
from typing import Any

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QWidget

from mutaui.adapters.mutagen_client import human_bytes
from mutaui.adapters.settings import load_settings, settings_path
from mutaui.adapters.settings import write_settings as save_settings_file
from mutaui.ui.localization import set_localized_text
from mutaui.ui.preferences import active_language, theme_color, translate_text
from mutaui.ui.theme_constants import BLUE, BORDER, MUTED, TEXT


def format_process_cpu(value: float | int | None) -> str:
    return f"{value:.1f} %" if value is not None else "—"


def format_process_memory(value: float | int | None) -> str:
    return human_bytes(value) if value is not None else "—"


def application_load_text(metrics: Mapping[str, Any], language: str) -> str:
    """Render the same observed UI-process load on receipt and language changes."""
    return (
        f"{translate_text('Application load', language)}: CPU "
        f"{format_process_cpu(metrics.get('gui_cpu'))}  ·  "
        f"RAM {format_process_memory(metrics.get('gui_memory'))}  ·  "
        f"{translate_text('measured for the UI process, not Mutagen', language)}"
    )


def get_settings_path() -> Path:
    return settings_path()


def read_settings() -> dict[str, Any]:
    return load_settings(get_settings_path()).values


def get_active_language() -> str:
    return active_language()


def settings_warning_message(warnings: tuple[str, ...]) -> str | None:
    if not warnings:
        return None
    if any("Settings recovery failed" in warning for warning in warnings):
        return translate_text(
            "Settings recovery could not finish. Inspect the current file and retained backups before saving.",
            get_active_language(),
        )
    if any("Settings changed during recovery" in warning for warning in warnings):
        return translate_text(
            "Settings changed during recovery. Safe defaults are active; reload the current settings before saving.",
            get_active_language(),
        )
    if any("restored from the last valid settings backup" in w.casefold() for w in warnings):
        return translate_text(
            "Settings were restored from the last valid backup. Review Settings.",
            get_active_language(),
        )
    return translate_text(
        "Some settings were invalid. Safe defaults are active. Saving replaces the file without a backup.",
        get_active_language(),
    )


def write_settings(data: dict[str, Any]) -> None:
    save_settings_file(get_settings_path(), data)


def localized_action(text: str, parent: QWidget) -> QAction:
    widget = QAction("", parent)
    set_localized_text(widget, text)
    return widget


def _czech_plural(count: int, forms: tuple[str, str, str]) -> str:
    remainder_100 = count % 100
    if remainder_100 in range(12, 15):
        return forms[2]
    remainder_10 = count % 10
    if remainder_10 == 1:
        return forms[0]
    if remainder_10 in {2, 3, 4}:
        return forms[1]
    return forms[2]


def separator() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background:{BORDER}; border:0")
    return f


def field_format(field: str, value: float | None) -> str:
    if value is None:
        return translate_text("Not measured", active_language())
    if field == "cpu":
        return f"{value:.1f} %"
    if field == "memory":
        return str(human_bytes(value))
    return str(human_bytes(value)) + "/s"


def readable_record_lines(value: object, *, indent: int = 0) -> list[str]:
    """Turn nested Mutagen conflict/problem objects into labeled text lines."""
    pad = " " * indent
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            label_text = "".join(
                f" {char.lower()}" if char.isupper() else char for char in str(key)
            )
            label_text = label_text.replace("_", " ").strip().capitalize()
            if isinstance(item, (dict, list, tuple)):
                lines.append(f"{pad}{label_text}:")
                lines.extend(readable_record_lines(item, indent=indent + 2))
            else:
                lines.append(f"{pad}{label_text}: {item}")
        return lines or [f"{pad}Details unavailable"]
    if isinstance(value, (list, tuple)):
        lines = []
        for index, item in enumerate(value, 1):
            if isinstance(item, (dict, list, tuple)):
                lines.append(f"{pad}Item {index}")
                lines.extend(readable_record_lines(item, indent=indent + 2))
            else:
                lines.append(f"{pad}• {item}")
        return lines or [f"{pad}No entries"]
    if value is None:
        return [f"{pad}No value"]
    return [f"{pad}{value}"]


def session_detail_html(lines: Iterable[str], separator_text: str, *, theme: str = "dark") -> str:
    """Render session detail rows with visual hierarchy while escaping values."""
    divider = theme_color(BORDER, theme)
    foreground = theme_color(TEXT, theme)
    muted = theme_color(MUTED, theme)
    heading = theme_color(BLUE, theme)
    language = active_language()
    rendered = []

    def value_html(value: str) -> str:
        # Qt rich text collapses raw newline whitespace; emit explicit breaks
        # only after escaping the original value.
        return html_escape(value).replace("\n", "<br>")

    for line in lines:
        line = line.replace("\r\n", "\n").replace("\r", "\n")
        first_line = line.split("\n", 1)[0]
        if line == separator_text:
            rendered.append(f'<hr style="border:0;border-top:1px solid {divider};margin:9px 0;">')
        elif "\n" in line and ": " not in first_line:
            field, value = line.split("\n", 1)
            rendered.append(
                '<div style="margin:4px 0 10px 0;">'
                f'<div style="color:{muted};font-size:11px;font-weight:600;">{html_escape(translate_text(field, language))}</div>'
                f'<div style="color:{foreground};font-size:13px;white-space:pre-wrap;">{value_html(value)}</div>'
                "</div>"
            )
        elif ": " in first_line:
            # Inline diagnostic/note rows may contain further newlines. Their
            # first line is still the field and value, not a block heading.
            field, value = line.split(": ", 1)
            indent = len(field) - len(field.lstrip())
            rendered.append(
                f'<div style="margin:2px 0 2px {indent * 10}px;">'
                f'<span style="color:{muted};">{html_escape(translate_text(field.strip(), language))}:</span> '
                f'<span style="color:{foreground};white-space:pre-wrap;">{value_html(value)}</span></div>'
            )
        elif line == line.upper() and len(line) <= 42:
            rendered.append(
                f'<div style="color:{heading};font-size:11px;font-weight:700;margin:5px 0;">'
                f"{html_escape(translate_text(line, language))}</div>"
            )
        elif line.rstrip().endswith(":") and ": " not in line:
            field = line.strip()[:-1]
            indent = len(line) - len(line.lstrip())
            rendered.append(
                f'<div style="margin:2px 0 2px {indent * 10}px;">'
                f'<span style="color:{muted};">{html_escape(translate_text(field, language))}:</span>'
                "</div>"
            )
        else:
            indent = len(line) - len(line.lstrip())
            value = line.strip()
            if value in {"Details unavailable", "None", "No entries", "No value", "Not measured"}:
                value = translate_text(value, language)
            elif value.startswith("Item ") and value[5:].isdecimal():
                value = f"{translate_text('Item', language)} {value[5:]}"
            rendered.append(
                f'<div style="margin:2px 0 2px {indent * 10}px;color:{foreground};">'
                f"{html_escape(value)}</div>"
            )
    return '<div style="line-height:1.35;">' + "".join(rendered) + "</div>"
