"""Application entry point."""

from __future__ import annotations

import argparse
import sys

from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import QApplication

from .main_window import MainWindow
from .pdf_thread import PdfWorker
from .settings import Settings
from .ui_theme import apply_dark


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="inkpdf", description="InkPDF PDF reader and editor")
    parser.add_argument("files", nargs="*", help="PDF files to open")
    parser.add_argument("--page", type=int, default=None, help="page to show (1-based)")
    parser.add_argument("--password", default="", help="password for an encrypted PDF")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, qt_args = parser.parse_known_args(argv)
    if args.version:
        from . import __version__

        print(f"InkPDF {__version__}")
        return 0
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("InkPDF")
    app.setApplicationDisplayName("InkPDF")
    app.setOrganizationName("InkPDF")
    app.setDesktopFileName("inkpdf")
    icon_path = Path(__file__).resolve().parent / "assets" / "icons" / "inkpdf.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    settings = Settings.load()
    apply_dark(app)

    worker = PdfWorker()
    worker.start()
    window = MainWindow(settings, worker)
    window.show()
    for path in args.files:
        window.open_path(path, password=args.password, page=args.page)
    if not args.files:
        window.flash("Open a PDF with Ctrl+O, or drop one on the window.")
    return app.exec()
