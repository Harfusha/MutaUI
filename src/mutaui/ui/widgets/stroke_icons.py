"""Small stroke icons for the desktop shell in both appearance modes."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QPushButton

# Paths use a shared 24-unit view box and round stroke ends.
_PATHS = {
    "overview": (
        (3, 10, 8, 10, 8, 4, 3, 4, 3, 10),
        (12, 4, 21, 4, 21, 10, 12, 10, 12, 4),
        (3, 14, 8, 14, 8, 20, 3, 20, 3, 14),
        (12, 14, 21, 14, 21, 20, 12, 20, 12, 14),
    ),
    "sync": ((3, 8, 20, 8), (16, 4, 20, 8, 16, 12), (21, 16, 4, 16), (8, 12, 4, 16, 8, 20)),
    "forwarding": ((5, 19, 19, 5), (10, 5, 19, 5, 19, 14)),
    "action-history": (
        (5, 3, 17, 3, 19, 5, 19, 21, 5, 21, 5, 3),
        (8, 8, 15, 8),
        (8, 12, 15, 12),
        (8, 16, 13, 16),
    ),
    "daemon": (
        (7, 3, 17, 3, 17, 8, 21, 8, 21, 16, 17, 16, 17, 21, 7, 21, 7, 16, 3, 16, 3, 8, 7, 8, 7, 3),
        (9, 12, 15, 12),
    ),
    "settings": (
        (4, 6, 20, 6),
        (8, 3, 8, 9),
        (4, 12, 20, 12),
        (16, 9, 16, 15),
        (4, 18, 20, 18),
        (10, 15, 10, 21),
    ),
    "monitoring": ((3, 20, 21, 20), (4, 15, 9, 10, 13, 13, 20, 5)),
    "diagnostics": (
        (12, 3, 20, 6, 20, 13, 18, 17, 12, 21, 6, 17, 4, 13, 4, 6, 12, 3),
        (12, 8, 12, 13),
        (12, 16, 12, 16.3),
    ),
    "alerts": (
        (5, 17, 19, 17, 17, 14, 17, 8, 15, 5, 12, 4, 9, 5, 7, 8, 7, 14, 5, 17),
        (10, 21, 14, 21),
    ),
    "endpoints": (
        (3, 7, 9, 7, 9, 17, 3, 17, 3, 7),
        (15, 7, 21, 7, 21, 17, 15, 17, 15, 7),
        (9, 12, 15, 12),
    ),
    "servers": (
        (3, 4, 21, 4, 21, 10, 3, 10, 3, 4),
        (3, 14, 21, 14, 21, 20, 3, 20, 3, 14),
        (7, 7, 7.3, 7),
        (7, 17, 7.3, 17),
    ),
    "search": (
        (16, 16, 21, 21),
        (17, 10, 15, 5, 10, 3, 5, 5, 3, 10, 5, 15, 10, 17, 15, 15, 17, 10),
    ),
    "refresh": (
        (20, 10, 18, 6, 13, 4, 8, 5, 4, 9),
        (20, 5, 20, 10, 15, 10),
        (4, 14, 6, 18, 11, 20, 16, 19, 20, 15),
        (4, 19, 4, 14, 9, 14),
    ),
    "plus": ((12, 4, 12, 20), (4, 12, 20, 12)),
    "sun": (
        (12, 8, 15, 9, 16, 12, 15, 15, 12, 16, 9, 15, 8, 12, 9, 9, 12, 8),
        (12, 3, 12, 5),
        (12, 19, 12, 21),
        (3, 12, 5, 12),
        (19, 12, 21, 12),
        (5, 5, 7, 7),
        (17, 17, 19, 19),
        (17, 7, 19, 5),
        (5, 19, 7, 17),
    ),
    "moon": (
        (
            20,
            15,
            17,
            16,
            13,
            15,
            10,
            12,
            9,
            8,
            10,
            4,
            7,
            5,
            4,
            9,
            4,
            14,
            7,
            18,
            12,
            20,
            17,
            19,
            20,
            15,
        ),
    ),
}


@lru_cache(maxsize=40)
def stroke_icon(name: str, theme: str, *, primary: bool = False) -> QIcon:
    icon = QIcon()
    if primary:
        color = QColor("#FFFFFF" if theme == "light" else "#101933")
    else:
        color = QColor("#556C8B" if theme == "light" else "#A7B9D2")
    for scale in (1, 2, 3):
        pixmap = QPixmap(18 * scale, 18 * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(0.75 * scale, 0.75 * scale)
            painter.setPen(
                QPen(
                    color,
                    1.65,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            for path in _PATHS[name]:
                painter.drawPolyline(
                    QPolygonF([QPointF(x, y) for x, y in zip(path[::2], path[1::2], strict=True)])
                )
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    return icon


def set_stroke_icon(button: QPushButton, name: str) -> None:
    button.setProperty("mutauiStrokeIcon", name)
    theme = button.window().property("mutauiResolvedTheme") or "dark"
    button.setIcon(stroke_icon(name, theme, primary=button.objectName() == "primary"))
