from PySide6.QtWidgets import QApplication

from mutaui.ui.formatters import (
    _czech_plural,
    field_format,
    readable_record_lines,
    session_detail_html,
)
from mutaui.ui.preferences import active_language, set_active_language
from mutaui.ui.styles import BORDER
from mutaui.ui.widgets.basic import button


def test_nested_record_details_are_labeled_instead_of_raw_repr():
    lines = readable_record_lines(
        {
            "sessionName": "alpha",
            "conflicts": [{"localPath": "src/a.py", "status": "modified"}],
        }
    )

    rendered = "\n".join(lines)
    assert "Session name: alpha" in rendered
    assert "Conflicts:" in rendered
    assert "Local path: src/a.py" in rendered
    assert "Status: modified" in rendered
    assert "{'sessionName'" not in rendered


def test_session_detail_html_escapes_values_and_keeps_group_separators():
    lines = ["SESSION DETAILS", "Name\n<alpha & beta>", "Problem: <needs review>", "---"]

    rendered = session_detail_html(lines, "---")

    assert "&lt;alpha &amp; beta&gt;" in rendered
    assert "&lt;needs review&gt;" in rendered
    assert '<hr style="border:0;border-top:1px solid ' + BORDER in rendered
    assert "<alpha & beta>" not in rendered


def test_empty_records_show_clear_fallbacks():
    assert readable_record_lines({}) == ["Details unavailable"]
    assert readable_record_lines([]) == ["No entries"]
    assert readable_record_lines(None) == ["No value"]


def test_czech_session_details_translate_empty_record_fallbacks_and_missing_metric():
    old_language = active_language()
    set_active_language("cs")
    try:
        rendered = session_detail_html(
            ["Details unavailable", "No value", "No entries", "Item 2", "Not measured"], "---"
        )
        nested = session_detail_html(
            readable_record_lines(
                {
                    "sessionName": "alpha",
                    "conflicts": [{"localPath": "src/a.py", "status": "modified"}],
                    "issues": [{"path": "root"}],
                }
            ),
            "---",
        )

        assert "Podrobnosti nejsou dostupné" in rendered
        assert "Neuvedeno" in rendered
        assert "Žádné položky" in rendered
        assert "Položka 2" in rendered
        assert "Neměřeno" in rendered
        assert field_format("forward_out_rate", None) == "Neměřeno"
        assert "Název relace" in nested
        assert "Konflikty" in nested
        assert "Místní cesta" in nested
        assert "Stav" in nested
        assert "Problémy" in nested
        assert "Cesta" in nested
    finally:
        set_active_language(old_language)


def test_czech_session_connection_details_translate_labels_and_keep_values():
    old_language = active_language()
    set_active_language("cs")
    try:
        rendered = session_detail_html(
            [
                "CONNECTION OVERVIEW",
                "Open connections: 2",
                "Total: 5",
                "Data out: 1.0 KB",
                "Data in: 2.0 KB",
            ],
            "---",
        )

        assert "PŘEHLED SPOJENÍ" in rendered
        assert "Otevřená spojení:" in rendered
        assert "Celkem:" in rendered
        assert "Odesláno:" in rendered
        assert "Přijato:" in rendered
        assert ">2</span>" in rendered
        assert ">5</span>" in rendered
        assert "1.0 KB" in rendered
        assert "2.0 KB" in rendered
    finally:
        set_active_language(old_language)


def test_missing_metric_is_labeled_not_measured():
    assert field_format("forward_out_rate", None) == "Not measured"
    assert field_format("cpu", 1.25) == "1.2 %"
    assert field_format("memory", 1024) == "1.0 KB"
    assert field_format("forward_out_rate", 1024) == "1.0 KB/s"
    assert _czech_plural(1, ("one", "few", "many")) == "one"
    assert _czech_plural(3, ("one", "few", "many")) == "few"
    assert _czech_plural(12, ("one", "few", "many")) == "many"


def test_button_optional_size_and_callback_and_nested_sequence_details():
    app = QApplication.instance() or QApplication([])
    assert app is not None
    clicked = []
    plain = button("Plain")
    connected = button("Run", lambda: clicked.append(True), minwidth=90)
    connected.click()

    assert plain.minimumWidth() == 0
    assert connected.minimumWidth() == 90
    assert clicked == [True]
    rendered = readable_record_lines([{"nested": [1, "two"]}, "scalar"])
    assert any("Item 1" in line for line in rendered)
    assert any("• scalar" in line for line in rendered)
    assert readable_record_lines("plain") == ["plain"]
