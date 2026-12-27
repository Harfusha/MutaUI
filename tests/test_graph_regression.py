"""Tests and regression matrix for Graph widget painting and hover (CORE-01 / F2-013 / F2-AC-021)."""

from __future__ import annotations

import os
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import PySide6  # noqa: F401
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mutaui.ui.widgets.graph import Graph as _app_Graph
from mutaui.ui.widgets.health_ring import HealthRing


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_graph_hover_when_primary_point_is_none_does_not_crash(qapp):
    """CORE-01: hovering on an index where primary sample is None must not raise AttributeError."""
    graph = _app_Graph("#ffffff", unit="number", secondary="#00ff00")
    graph.resize(400, 200)
    # index 1 has None as primary, but valid secondary
    graph.set_data(
        [
            (1000, 10, 20),
            (1010, None, 25),
            (1020, 15, 30),
        ]
    )
    graph.hover_index = 1
    graph.show()
    qapp.processEvents()
    graph.repaint()
    qapp.processEvents()
    graph.close()


def test_graph_hover_all_none_samples(qapp):
    """Matrix: all None samples must paint cleanly without exceptions."""
    graph = _app_Graph("#ffffff", unit="number")
    graph.resize(400, 200)
    graph.set_data([(1000, None, None), (1010, None, None), (1020, None, None)])
    for i in range(3):
        graph.hover_index = i
        graph.repaint()
        qapp.processEvents()
    graph.close()


def test_graph_hover_first_and_middle_and_last_none(qapp):
    """Matrix: first sample None, middle sample None, last sample None."""
    graph = _app_Graph("#ffffff", unit="number", secondary="#ff00ff")
    graph.resize(400, 200)
    graph.set_data(
        [
            (1000, None, None),
            (1010, 50, 60),
            (1020, None, None),
            (1030, 70, 80),
            (1040, None, None),
        ]
    )
    for idx in (0, 2, 4):
        graph.hover_index = idx
        graph.repaint()
        qapp.processEvents()
    graph.close()


def test_graph_hover_repeatedly_and_resize(qapp):
    """Matrix: rapid hover transitions and widget resizing."""
    graph = _app_Graph("#3b82f6", unit="kbps", secondary="#10b981")
    graph.resize(300, 150)
    graph.set_data([(1000 + i * 10, i if i % 2 == 0 else None, i * 2) for i in range(20)])
    graph.show()
    qapp.processEvents()

    for idx in range(-1, 22):
        graph.hover_index = idx
        graph.repaint()
        qapp.processEvents()

    for size in ((200, 100), (500, 300), (100, 50), (600, 400)):
        graph.resize(*size)
        graph.repaint()
        qapp.processEvents()

    graph.close()


def test_graph_leave_event_and_units_formatting(qapp):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    graph = _app_Graph("#3b82f6", unit="bytes_s", secondary="#10b981")
    graph.resize(300, 150)
    graph.set_data([(1000 + i * 10, i * 100, i * 50) for i in range(10)])
    graph.show()
    qapp.processEvents()

    assert graph.amount(None) == "—"
    assert "/s" in graph.amount(1024)
    graph.unit = "memory"
    assert graph.amount(1024 * 1024)
    graph.unit = "percent"
    assert "%" in graph.amount(45.5)
    graph.unit = "number"
    assert graph.amount(5.5) == "5.5"
    assert graph.amount(50.0) == "50"

    move_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(100, 50),
        QPointF(100, 50),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    graph.mouseMoveEvent(move_event)
    qapp.processEvents()
    assert ":" in graph.accessibleDescription()

    outside_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    graph.mouseMoveEvent(outside_event)
    assert ":" not in graph.accessibleDescription()

    graph.hover_index = 2
    graph.leaveEvent(QEvent(QEvent.Type.Leave))
    assert graph.hover_index == -1
    graph.close()

    from PySide6.QtGui import QPixmap

    ring = HealthRing()
    for total, prob in ((0, 0), (10, 0), (10, 2), (10, 6)):
        ring.set_health(total, prob)
        pix = QPixmap(122, 122)
        ring.render(pix)
    ring.set_ui_language("cs")
    pix = QPixmap(122, 122)
    ring.render(pix)
    ring.close()


def test_graph_keyboard_navigation_exposes_selected_sample(qapp):
    graph = _app_Graph("#3b82f6", unit="percent", secondary="#10b981")
    graph.set_accessible_name("Forwarded Data")
    graph.set_data([(1_700_000_000, 10.5, 20.25), (1_700_000_060, 30.5, None)])
    graph.show()
    qapp.processEvents()
    graph.setFocus()
    qapp.processEvents()

    assert graph.hasFocus()
    assert graph.property("mutauiSourceAccessibleName") == "Forwarded Data"
    assert graph.property("mutauiCzechAccessibleName") == "Přenesená data"
    assert "Right" in graph.accessibleDescription()
    QTest.keyClick(graph, Qt.Key.Key_End)
    assert "30.5 %" in graph.accessibleDescription()
    assert "20.25 %" not in graph.accessibleDescription()
    assert datetime.fromtimestamp(1_700_000_060).strftime("%Y-%m-%d %H:%M:%S") in (
        graph.accessibleDescription()
    )

    QTest.keyClick(graph, Qt.Key.Key_Left)
    assert "10.5 %" in graph.accessibleDescription()
    assert "20.2 %" in graph.accessibleDescription()

    QTest.keyClick(graph, Qt.Key.Key_Home)
    assert "10.5 %" in graph.accessibleDescription()
    QTest.keyClick(graph, Qt.Key.Key_Right)
    assert "30.5 %" in graph.accessibleDescription()
    graph.close()


def test_graph_refresh_preserves_selected_sample_until_it_expires(qapp):
    graph = _app_Graph("#3b82f6", unit="percent")
    graph.set_data([(1000, 10, None), (1010, 20, None)])
    QTest.keyClick(graph, Qt.Key.Key_End)
    assert "20.0 %" in graph.accessibleDescription()

    graph.set_data([(1010, 20, None), (1020, 30, None)])
    assert graph.hover_index == 0
    assert "20.0 %" in graph.accessibleDescription()
    QTest.keyClick(graph, Qt.Key.Key_Right)
    assert "30.0 %" in graph.accessibleDescription()

    graph.set_data([(1030, 40, None)])
    assert graph.hover_index == -1
    assert "30.0 %" not in graph.accessibleDescription()
    graph.close()


def test_graph_append_preserves_selected_sample_until_it_expires(qapp):
    graph = _app_Graph("#3b82f6", unit="percent")
    for index in range(720):
        graph.add(float(index), ts=1000 + index)
    QTest.keyClick(graph, Qt.Key.Key_Home)
    QTest.keyClick(graph, Qt.Key.Key_Right)
    assert graph.hover_index == 1
    assert "1.0 %" in graph.accessibleDescription()

    graph.add(720.0, ts=1720)
    assert graph.hover_index == 0
    assert graph.points[graph.hover_index][0] == 1001
    assert "1.0 %" in graph.accessibleDescription()

    graph.add(721.0, ts=1721)
    assert graph.hover_index == -1
    assert "1.0 %" not in graph.accessibleDescription()
    graph.close()



def test_graph_downsample_hover_retains_measured_peak_and_breaks_missing_intervals(qapp):
    graph = _app_Graph("#3b82f6", unit="percent", secondary="#10b981")
    rows = [(1000.0 + i, 1.0, 2.0) for i in range(601)]
    rows[1] = (1001.0, None, 2.0)
    rows[2] = (1002.0, 99.0, 2.0)
    graph.set_data(rows)
    assert (1002.0, 99.0, 2.0) in graph.points
    graph._select_sample(graph.timestamps.index(1002.0), announce=True)
    assert "99.0 %" in graph.accessibleDescription()
    graph.resize(400, 200)
    graph.show()
    qapp.processEvents()
    graph.repaint()
    qapp.processEvents()
    assert len(graph._geometry_cache[2]) >= 2  # actual missing CPU sample splits the path
    assert len(graph._geometry_cache[3]) == 1  # independent secondary remains continuous
    graph.close()


def test_graph_omitted_gap_metadata_stays_aligned_after_append(qapp):
    graph = _app_Graph("#3b82f6", unit="percent", secondary="#10b981")
    rows = [
        (1000.0 + i, None if i % 5 == 1 else 1.0, 2.0)
        for i in range(1200)
    ]
    graph.set_data(rows)
    breaks = list(graph._break_before)
    assert any(first for first, _ in breaks)
    assert all(not second for _, second in breaks)
    graph.add(3.0, 4.0, ts=2200.0)
    assert list(graph._break_before)[:-1] == breaks
    assert graph._break_before[-1] == (False, False)
    assert len(graph._break_before) == len(graph.points)
    graph.close()
