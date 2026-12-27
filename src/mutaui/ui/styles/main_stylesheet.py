"""Main application stylesheet and theme palette constants."""

from __future__ import annotations

from mutaui.ui.styles.control_icons import register_control_icons
from mutaui.ui.theme_constants import AMBER, BG, BLUE, BORDER, CARD, CARD2, MUTED, RED, TEAL, TEXT

__all__ = ["AMBER", "BG", "BLUE", "BORDER", "CARD", "CARD2", "CSS", "MUTED", "RED", "TEAL", "TEXT"]

register_control_icons()

CSS = f"""
QWidget {{ color: {TEXT}; font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 14px; }}
QMainWindow, QWidget#main, QScrollArea, QWidget#scrollbody {{ background: {BG}; }}
QFrame#sidebar {{ background: #141D2B; border-right: 1px solid {BORDER}; }}
QScrollArea#navscroll, QWidget#navcontent {{ background: #141D2B; border: 0; }}
QListWidget {{ background:#111D2B; border:1px solid {BORDER}; border-radius:9px; padding:5px; }}
QListWidget::item {{ padding:12px; margin:2px; border-radius:7px; }}
QListWidget::item:selected {{ background:#1D4B47; color:{TEXT}; }}
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 15px; }}
QFrame#inner {{ background: #233346; border-radius: 12px; }}
QFrame#overviewLead {{
    background: qlineargradient(x1:0, y1:1, x2:1, y2:0, stop:0 #243755, stop:1 #262D4F);
    border: 1px solid #3F5279; border-radius: 18px;
}}
QFrame#metricDivider {{ background: {BORDER}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#sessionDetails {{ color: {MUTED}; border: 2px solid transparent; border-radius: 6px; padding: 4px 6px; }}
QLabel#sessionDetails:focus {{ border-color: {BLUE}; }}
QLabel#eyebrow {{ color: {MUTED}; font-size: 12px; font-weight: 700; }}
QLabel#hero {{ font-size: 27px; font-weight: 750; }}
QLabel#logo {{ font-size: 22px; font-weight: 800; letter-spacing: .2px; }}
QLabel#metric {{ font-size: 28px; font-weight: 750; }}
QLabel#section {{ font-size: 16px; font-weight: 700; }}
QLabel#smallnum {{ font-size: 19px; font-weight: 700; }}
QPushButton {{ background: {CARD2}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 9px;
              padding: 6px 13px 6px 13px; min-height: 22px; font-weight: 600; }}
QPushButton:hover {{ background: #303F56; border-color: #526984; }}
QPushButton:pressed {{ background: #3B5071; }}
QPushButton#quiet {{ background: transparent; border-color: transparent; color: {TEXT}; }}
QPushButton#quiet:hover {{ background: #303F56; border-color: {BORDER}; }}
QPushButton#quiet:focus {{ border-color: {BLUE}; }}
QPushButton#quiet:disabled {{ color: #9BAAC0; background: transparent; border-color: transparent; }}
QPushButton:disabled {{ color: #9BAAC0; background: #171E2D; border-color: #33435B; }}
QPushButton:focus {{ border-color: {BLUE}; }}
QPushButton#primary:focus, QPushButton[mutauiPrimaryAction="true"]:focus {{ border-color: #B6FFE9; }}
QPushButton#danger:focus {{ border-color: {RED}; }}
QPushButton#primary, QPushButton[mutauiPrimaryAction="true"] {{
    background: #91B2FF; color: #101933; border-color: #91B2FF; font-weight: 700; min-height: 22px;
}}
QPushButton#primary:hover, QPushButton[mutauiPrimaryAction="true"]:hover {{ background: #ACC4FF; }}
QPushButton#primary:pressed, QPushButton[mutauiPrimaryAction="true"]:pressed {{ background: #7299FB; }}
QPushButton#primary:disabled, QPushButton[mutauiPrimaryAction="true"]:disabled, QPushButton#danger:disabled {{
    color: #9BAAC0; background: #171E2D; border-color: #33435B;
}}
QPushButton#danger {{ background: #3B2537; border-color: #734050; color: #FFACB8; }}
QPushButton#danger:hover {{ background: #513044; }}
QPushButton#nav {{ border-left-width: 3px; border-style: solid; border-color: transparent; text-align: left; background: transparent;
                  color: {MUTED}; border-radius: 8px; padding: 6px; font-size: 14px; }}
QPushButton#nav:hover {{ background: #303F56; color: {TEXT}; }}
QPushButton#nav:checked {{ background: #2B3F63; border-left-color: {TEAL}; color: {TEXT}; font-weight: 700; }}
QPushButton#nav:focus {{ border-color: {BLUE}; }}
QPushButton#themeToggle {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 2px; }}
QPushButton#themeToggle:hover, QPushButton#themeToggle:focus {{ background: #303F56; border-color: {BLUE}; }}
QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser {{ background: #151F2E; color: {TEXT};
                           border: 1px solid {BORDER}; border-radius: 8px; padding: 5px 10px;
                           min-height: 22px; selection-background-color: #385F6A; }}
QComboBox {{ padding-right: 25px; }}
QComboBox::drop-down {{ subcontrol-origin: border; subcontrol-position: top right;
                        width: 25px; border: 0; background: transparent; }}
QComboBox::down-arrow {{ image: url(:/mutaui/control/chevron.png); width: 15px; height: 15px; }}
QAbstractSpinBox {{ padding-right: 25px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border; width: 23px; border: 0; background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; }}
QAbstractSpinBox::up-arrow {{ image: url(:/mutaui/control/chevron-up.png); width: 13px; height: 13px; }}
QAbstractSpinBox::down-arrow {{ image: url(:/mutaui/control/chevron.png); width: 13px; height: 13px; }}
QTabWidget::pane {{ border: 0; top: -1px; }}
QTabBar::tab {{ border-top-left-radius: 7px; border-top-right-radius: 7px; background: transparent; color: {MUTED}; padding: 9px 15px;
                border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ background: #2B3F63; border-color: #91B2FF; color: {TEXT}; }}
QTabBar::tab:hover, QTabBar::tab:focus {{ background: #303F56; }}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover {{ border-color: #526984; }}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {TEAL}; }}
QListWidget:focus, QTableWidget:focus, QTableView:focus {{ border: 2px solid {BLUE}; }}
QComboBox QAbstractItemView {{ background: #17243A; border: 1px solid {BORDER}; selection-background-color: #2D4955; }}
QFileDialog QTreeView, QFileDialog QListView {{ background-color: {CARD}; alternate-background-color: {CARD2};
                                               selection-background-color: #233D4F; selection-color: {TEXT}; }}
QFileDialog QHeaderView {{ background-color: {CARD}; }}
QTableWidget, QTableView {{ background: {CARD}; color: {TEXT}; alternate-background-color: #1E2A3A; border: 0; border-radius: 10px;
                gridline-color: transparent; selection-background-color: #233D4F; }}
QTableWidget::item, QTableView::item {{ padding: 8px 8px; border-bottom: 1px solid #283649; }}
QTableWidget::item:hover:!selected, QTableView::item:hover:!selected {{ background: #303F56; }}
QTableWidget::item:selected, QTableView::item:selected {{ background: #233D4F; color: white; }}
QTableView#sessionTable::item:focus {{ border: 0; }}
QTableView#sessionTable:focus {{ border: 2px solid {BLUE}; }}
QHeaderView::section {{ background: #233346; color: {MUTED}; border: 0;
                        border-bottom: 1px solid {BORDER}; padding: 8px 8px; font-size: 12px; font-weight: 700; }}
QScrollBar:vertical {{ background: transparent; width: 11px; }}
QScrollBar::handle:vertical {{ background: #526984; border-radius: 4px; min-height: 28px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; }}
QScrollBar::handle:horizontal {{ background: #526984; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar::handle:hover {{ background: {BLUE}; }}
QScrollBar::handle:pressed {{ background: {TEAL}; }}
QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{ width: 17px; height: 17px; border: 1px solid {BORDER}; border-radius: 4px;
                        background: #151F2E; }}
QCheckBox::indicator:checked {{ background: {TEAL}; border-color: {TEAL};
                                image: url(:/mutaui/control/check.png); }}
QCheckBox::indicator:hover {{ border-color: {TEAL}; }}
QCheckBox:focus::indicator {{ border-color: {BLUE}; }}
QDialog {{ background: {BG}; }}
QLabel#dialogHeading {{ font-size: 21px; font-weight: 700; padding-bottom: 4px; }}
QDialog QLineEdit, QDialog QComboBox, QDialog QAbstractSpinBox {{ min-height: 24px; }}
QDialog QPlainTextEdit:read-only, QDialog QTextBrowser {{ background: {CARD}; }}
QDialog QPlainTextEdit:read-only:focus, QDialog QTextBrowser:focus {{ border-color: {BLUE}; }}
QDialog QListWidget::item:hover:!selected {{ background: #303F56; }}
QDialog QListWidget::item:selected {{ background: #2B3F63; color: {TEXT}; }}
QDialog QCheckBox:disabled, QDialog QRadioButton:disabled {{ color: #9BAAC0; }}
QDialog QRadioButton {{ spacing: 8px; }}
QDialog QRadioButton:focus {{ color: {BLUE}; }}
QWizard, QWizardPage {{ background: {BG}; color: {TEXT}; }}
QDialogButtonBox QPushButton {{ min-width: 90px; }}
QMenu {{ background: #17243A; border: 1px solid {BORDER}; border-radius: 9px; padding: 6px; }}
QMenu::item {{ padding: 9px 20px; border-radius: 6px; }}
QMenu::item:selected {{ background: #233D4F; color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 10px; }}
QProgressBar {{ background:#101829; border:1px solid #33425D; border-radius:6px; min-height:16px; text-align:center; font-size: 11px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3BC8A6, stop:1 #55E6C1); border-radius:5px; }}
QToolTip {{ background: #1E2B43; border: 1px solid #41536E; color: white; padding: 7px 10px; border-radius: 6px; }}
"""
