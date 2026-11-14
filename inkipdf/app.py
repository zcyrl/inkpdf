"""Application entry point."""

from __future__ import annotations

import argparse
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QGuiApplication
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
        QGuiApplication.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("InkPDF")
    app.setApplicationDisplayName("InkPDF")
    app.setOrganizationName("InkPDF")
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
