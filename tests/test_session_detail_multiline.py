"""Detail rendering keeps diagnostic values readable and HTML-safe."""

import os
from unittest.mock import patch

import pytest


def exercise_render(formatters, case):
    sep = "─" * 44
    with patch.object(formatters, "active_language", lambda: "en"), \
         patch.object(formatters, "translate_text", lambda text, language: text):
        if case == "inline_error":
            html = formatters.session_detail_html(
                ["⚠ LAST ERROR: first <failure>\n  second & line\r\nthird"], sep
            )
            assert ">⚠ LAST ERROR:</span>" in html
            assert "first &lt;failure&gt;<br>  second &amp; line<br>third" in html
            assert "<failure>" not in html
            assert html.count("<br>") == 2
        elif case == "block_endpoint":
            html = formatters.session_detail_html(
                ["Endpoint A (ALPHA)\nfixture-host:/path <x>\nnext: line"], sep
            )
            assert ">Endpoint A (ALPHA)</div>" in html
            assert "fixture-host:/path &lt;x&gt;<br>next: line" in html
            assert html.count("<br>") == 1
        elif case == "uppercase_inline":
            html = formatters.session_detail_html(["STATUS: ACTIVE"], sep)
            assert ">STATUS:</span>" in html
            assert ">ACTIVE</span>" in html
        elif case == "heading_and_divider":
            html = formatters.session_detail_html(["RECENT CONFLICTS", sep, "Files: 7"], sep)
            assert ">RECENT CONFLICTS</div>" in html
            assert "<hr " in html
            assert ">Files:</span>" in html and ">7</span>" in html
        elif case == "nested_problem":
            lines = formatters.readable_record_lines(
                {"message": "first <x>\r\nsecond & details", "path": "/synthetic/a"}, indent=2
            )
            html = formatters.session_detail_html(lines, sep)
            assert ">Message:</span>" in html
            assert "first &lt;x&gt;<br>second &amp; details" in html
            assert "margin:2px 0 2px 20px" in html
            assert ">Path:</span>" in html
        elif case == "note":
            html = formatters.session_detail_html(["📝 NOTE: one\ntwo\nthree"], sep)
            assert ">📝 NOTE:</span>" in html and "one<br>two<br>three" in html
        elif case == "inline_colon_inside_value":
            html = formatters.session_detail_html(["Endpoint\nfirst: value\nsecond: value"], sep)
            assert ">Endpoint</div>" in html
            assert "first: value<br>second: value" in html
        elif case == "plain_text":
            html = formatters.session_detail_html(["https://fixture.invalid/a:<x>", "No value"], sep)
            assert "https://fixture.invalid/a:&lt;x&gt;" in html
            assert "<span " not in html
            assert ">No value</div>" in html
        else:
            raise AssertionError(case)


@pytest.mark.parametrize("case", [
    "inline_error", "block_endpoint", "uppercase_inline", "heading_and_divider",
    "nested_problem", "note", "inline_colon_inside_value", "plain_text",
])
def test_session_detail_rich_text_preserves_multiline_values(case):
    pytest.importorskip("PySide6")
    from mutaui.ui import formatters
    exercise_render(formatters, case)


def test_native_qtextdocument_keeps_diagnostic_lines():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QTextDocument
    from PySide6.QtWidgets import QApplication
    from mutaui.ui import formatters

    app = QApplication.instance() or QApplication([])
    with patch.object(formatters, "active_language", lambda: "en"), \
         patch.object(formatters, "translate_text", lambda text, language: text):
        rendered = formatters.session_detail_html(
            ["Last error: first <failure>\nsecond & details\nthird"], "─" * 44
        )
    document = QTextDocument()
    document.setHtml(rendered)
    text = document.toPlainText().replace("\u2028", "\n")
    assert "Last error:" in text
    assert "first <failure>\nsecond & details\nthird" in text
    app.processEvents()
