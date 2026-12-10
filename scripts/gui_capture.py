"""Render visible offline demo pages into PNG for visual QA.

No Mutagen CLI commands are executed: the window uses demo=True.
Use --mode advanced for all pages and --scale for explicit DPI scaling.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import argparse
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from app import MainWindow
from mutaui.ui.quick_navigator import QuickNavigator
from mutaui.ui.session_dialog import SessionDialog
from mutaui.ui.support_bundle_dialog import SupportBundleDialog
from mutaui.ui.troubleshooter_dialog import TroubleshooterDialog


def capture_application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    if os.name == "nt" and not QFontDatabase.families():
        font_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for font_name in ("segoeui.ttf", "seguisym.ttf", "seguiemj.ttf", "consola.ttf"):
            font_file = font_dir / font_name
            if font_file.is_file():
                QFontDatabase.addApplicationFont(str(font_file))
        if not QFontDatabase.families():
            raise RuntimeError("Qt found no usable fonts for Windows screenshots")
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture offline demo pages for visual QA.")
    parser.add_argument(
        "output", nargs="?", default="ui-preview", help="Screenshot output directory"
    )
    parser.add_argument("--theme", choices=("system", "light", "dark"), default="dark")
    parser.add_argument("--language", choices=("en", "cs"), default="en")
    parser.add_argument("--mode", choices=("basic", "advanced"), default="basic")
    parser.add_argument("--scale", choices=("1", "1.25", "1.5", "2", "3.2"), default="1")
    parser.add_argument("--window-width", type=int, default=1380)
    parser.add_argument("--window-height", type=int, default=900)
    parser.add_argument(
        "--dialogs",
        action="store_true",
        help="Also capture creation, navigation and support dialogs",
    )
    parser.add_argument(
        "--session-states",
        action="store_true",
        help="Also capture the Forwarding tab and selected sessions",
    )
    args = parser.parse_args(sys.argv[1:])
    if args.window_width < 1 or args.window_height < 1:
        parser.error("Window dimensions must be positive.")
    os.environ["QT_SCALE_FACTOR"] = args.scale
    root = Path(args.output)
    root.mkdir(parents=True, exist_ok=True)
    app = capture_application()
    previous_profile = os.environ.get("MUTAGEN_CONTROL_CONFIG_DIR")
    with TemporaryDirectory(prefix="mutaui-capture-") as profile:
        os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = profile
        try:
            capture_pages(app, args, root)
        finally:
            if previous_profile is None:
                os.environ.pop("MUTAGEN_CONTROL_CONFIG_DIR", None)
            else:
                os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] = previous_profile


def capture_pages(app: QApplication, args: argparse.Namespace, root: Path) -> None:
    window = MainWindow(demo=True)
    try:
        window.set_ui_mode(args.mode)
        window.apply_theme(args.theme)
        window.apply_ui_language(args.language)
        window.resize(args.window_width, args.window_height)
        window.show()
        app.processEvents()
        window.apply_snapshot(window.snapshot)
        for i in range(window.pages.count()):
            if not window.nav[i].isVisible():
                continue
            window.set_page(i)
            app.processEvents()
            path = root / f"page-{i:02d}.png"
            if not window.grab().save(str(path)):
                raise RuntimeError(f"Unable to capture screenshot {path}")
            print(path)
        if args.session_states:
            window.set_page(0)
            window.overview_session_tabs.setCurrentIndex(1)
            app.processEvents()
            window.pages.widget(0).ensureWidgetVisible(window.overview_session_tabs)
            path = root / "overview-forwarding.png"
            if not window.grab().save(str(path)):
                raise RuntimeError(f"Unable to capture screenshot {path}")
            print(path)
            for page, table in ((1, window.sync_table), (2, window.forward_table)):
                window.set_page(page)
                table.selectRow(0)
                # Selection changes the detail card's height and queues another layout pass.
                QTest.qWait(30)
                path = root / f"page-{page:02d}-selected.png"
                if not window.grab().save(str(path)):
                    raise RuntimeError(f"Unable to capture screenshot {path}")
                print(path)
        if args.dialogs:
            dialogs: dict[str, Callable[[], QDialog]] = {
                "sync": lambda: SessionDialog("sync", window, ui_mode=args.mode),
                "forward": lambda: SessionDialog("forward", window, ui_mode=args.mode),
                "navigator": lambda: QuickNavigator(window),
                "troubleshooter": lambda: TroubleshooterDialog([], parent=window),
                "support": lambda: SupportBundleDialog(
                    snapshot_preview="Demo session inventory",
                    event_count=4,
                    monitored_line_count=0,
                    parent=window,
                ),
            }
            for name, make_dialog in dialogs.items():
                dialog = make_dialog()
                try:
                    dialog.show()
                    app.processEvents()
                    path = root / f"dialog-{name}.png"
                    if not dialog.grab().save(str(path)):
                        raise RuntimeError(f"Unable to capture screenshot {path}")
                    print(path)
                finally:
                    dialog.close()
    finally:
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()
        window._allow_exit = True
        window.close()
        window.history.close()


if __name__ == "__main__":
    main()
