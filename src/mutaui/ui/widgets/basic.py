from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mutaui.ui.localization import _LOCALIZED_ITEM_ROLE, set_localized_text
from mutaui.ui.preferences import active_language, theme_stylesheet, translate_text


class SaveActionBox(QDialogButtonBox):
    """Keep the dialog's specific action caption when Qt retranslates Save."""

    def __init__(self) -> None:
        super().__init__(self.StandardButton.Save | self.StandardButton.Cancel)

    def event(self, event: QEvent) -> bool:
        if event.type() != QEvent.Type.LanguageChange:
            return super().event(event)
        save = self.button(self.StandardButton.Save)
        caption = save.text()
        handled = super().event(event)
        save.setText(caption)
        return handled


def card(*, layout: QLayout | None = None) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    box = QVBoxLayout(frame)
    box.setContentsMargins(21, 19, 21, 19)
    box.setSpacing(13)
    return frame, box


def scroll_page(body: QWidget) -> QScrollArea:
    page = QScrollArea()
    page.setWidgetResizable(True)
    page.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
    page.setFrameShape(QFrame.Shape.NoFrame)
    body.setMaximumWidth(1800)
    page.setWidget(body)
    return page


def label(text: str, *, muted: bool = False, size: int | None = None, bold: bool = False) -> QLabel:
    result = QLabel()
    set_localized_text(result, text)
    if len(text) >= 72 or "\n" in text:
        result.setWordWrap(True)
    if muted:
        result.setObjectName("muted")
    if size or bold:
        style = []
        if size:
            style.append(f"font-size: {size}px")
        if bold:
            style.append("font-weight: 700")
        result.setStyleSheet(";".join(style))
    return result


def set_themed_style(widget: QWidget, stylesheet: str) -> None:
    widget.setProperty("mutauiBaseStyleSheet", stylesheet)
    theme = widget.window().property("mutauiResolvedTheme") or "dark"
    widget.setStyleSheet(theme_stylesheet(stylesheet, theme))


def button(
    text: str,
    fn: Callable[..., Any] | None = None,
    *,
    kind: str = "",
    minwidth: int = 0,
) -> QPushButton:
    result = QPushButton()
    set_localized_text(result, text)
    if kind:
        result.setObjectName(kind)
    if kind == "primary":
        result.setProperty("mutauiPrimaryAction", True)
    if minwidth:
        result.setMinimumWidth(minwidth)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if fn:
        result.clicked.connect(fn)
    return result


def localized_label(text: str) -> QLabel:
    result = QLabel()
    set_localized_text(result, text)
    return result


def dialog_heading(text: str) -> QLabel:
    heading = localized_label(text)
    heading.setObjectName("dialogHeading")
    heading.setWordWrap(True)
    return heading


def titled_dialog_layout(dialog: QWidget, title: str) -> QVBoxLayout:
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 18, 24, 18)
    layout.setSpacing(12)
    layout.addWidget(dialog_heading(title))
    return layout


def append_plain_text_preserving_view(
    editor: QPlainTextEdit, text: str, *, follow_end: bool = False
) -> None:
    """Append live text without moving a reader's selection or scroll position."""
    scrollbar = editor.verticalScrollBar()
    old_position = scrollbar.value()
    was_at_end = old_position >= scrollbar.maximum()
    cursor = editor.textCursor()
    has_selection = cursor.hasSelection()
    editor.appendPlainText(text)
    if has_selection:
        editor.setTextCursor(cursor)
    if follow_end and was_at_end and not has_selection:
        scrollbar.setValue(scrollbar.maximum())
    else:
        scrollbar.setValue(min(old_position, scrollbar.maximum()))


def add_localized_row(form: QFormLayout, text: str, field: QWidget | QLayout) -> None:
    caption = localized_label(text)
    if isinstance(field, QWidget):
        caption.setBuddy(field)
    form.addRow(caption, field)


def add_localized_item(combo: QComboBox, text: str, *user_data: Any) -> None:
    combo.addItem(text, *user_data)
    index = combo.count() - 1
    combo.setItemData(index, text, _LOCALIZED_ITEM_ROLE)
    combo.setItemText(index, translate_text(text, active_language()))


def add_localized_items(combo: QComboBox, texts: list[str]) -> None:
    for text in texts:
        add_localized_item(combo, text)


def localized_button(text: str) -> QPushButton:
    result = QPushButton()
    set_localized_text(result, text)
    return result


def add_localized_tab(tabs: QTabWidget, page: QWidget, title: str) -> int:
    index = tabs.addTab(page, translate_text(title, active_language()))
    tabs.tabBar().setTabData(index, title)
    return index


def localized_checkbox(text: str) -> QCheckBox:
    result = QCheckBox()
    set_localized_text(result, text)
    return result
