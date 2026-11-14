"""Dark UI palette and stylesheet."""

from __future__ import annotations

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

STYLESHEET = """
QMainWindow, QDialog { background: #1c1c21; }
QMenuBar { background: #1c1c21; color: #e7e7ec; border-bottom: 1px solid #2d2d35; }
QMenuBar::item { padding: 5px 10px; background: transparent; }
QMenuBar::item:selected { background: #33333d; border-radius: 4px; }
QMenu { background: #26262d; color: #e7e7ec; border: 1px solid #3a3a44; padding: 4px; }
QMenu::item { padding: 6px 26px 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: #3d6fd8; color: white; }
QMenu::separator { height: 1px; background: #3a3a44; margin: 4px 8px; }
QToolBar { background: #202027; border: none; border-bottom: 1px solid #2d2d35; spacing: 3px; padding: 3px 6px; }
QToolButton { background: transparent; color: #dcdce3; border: 1px solid transparent; border-radius: 5px; padding: 4px 7px; }
QToolButton:hover { background: #33333d; }
QToolButton:checked { background: #3d6fd8; color: white; }
QToolButton:pressed { background: #2f5bb8; }
QPushButton { background: #30303a; color: #e7e7ec; border: 1px solid #43434f; border-radius: 5px; padding: 5px 10px; }
QPushButton:hover { background: #3a3a46; }
QPushButton:pressed { background: #2a2a33; }
QLineEdit { background: #26262d; color: #f0f0f4; border: 1px solid #41414d; border-radius: 5px; padding: 5px 8px; selection-background-color: #3d6fd8; }
QLineEdit:focus { border-color: #5d8bf0; }
QTabWidget::pane { border: none; }
QTabBar::tab { background: #24242b; color: #b9b9c4; padding: 6px 14px; border: 1px solid #2d2d35; border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }
QTabBar::tab:selected { background: #30303a; color: #ffffff; }
QTabBar::tab:hover { background: #2c2c35; }
QStatusBar { background: #202027; color: #b9b9c4; border-top: 1px solid #2d2d35; }
QStatusBar QLabel { color: #b9b9c4; padding: 0 8px; }
QListWidget, QTreeWidget { background: #202027; color: #dcdce3; border: none; outline: none; }
QListWidget::item { padding: 4px; border-radius: 4px; }
QListWidget::item:selected { background: #3d6fd8; color: white; }
QTreeWidget::item { padding: 4px; }
QTreeWidget::item:selected { background: #3d6fd8; color: white; }
QScrollBar:vertical { background: #202027; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #474753; min-height: 30px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: #5b5b6a; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: #202027; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #474753; min-width: 30px; border-radius: 5px; }
QSplitter::handle { background: #2d2d35; width: 2px; }
QToolTip { background: #33333d; color: #f0f0f4; border: 1px solid #4a4a58; padding: 4px; }
QComboBox { background: #26262d; color: #f0f0f4; border: 1px solid #41414d; border-radius: 5px; padding: 3px 8px; }
QComboBox QAbstractItemView { background: #26262d; color: #f0f0f4; selection-background-color: #3d6fd8; }
QCheckBox, QLabel { color: #dcdce3; }
QDialog QLabel { color: #dcdce3; }
QGroupBox { color: #dcdce3; border: 1px solid #3a3a44; border-radius: 6px; margin-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
"""


def apply_dark(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1c1c21"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e7e7ec"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#202027"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#26262d"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#33333d"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f0f0f4"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e7e7ec"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#30303a"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e7e7ec"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ff5555"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#3d6fd8"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8a8a97"))
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)
