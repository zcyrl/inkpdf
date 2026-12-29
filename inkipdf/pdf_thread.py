"""The desktop's PDF thread: ``PdfJobs`` on a QThread, producing QImages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from .pdf_jobs import DocState, PageGeom, PdfJobs, _normalized_rect

__all__ = ["DocState", "PageGeom", "PdfWorker", "_normalized_rect"]


def _qimage(pix: pymupdf.Pixmap, color_mode: str) -> QImage:
    """Convert a pixmap straight into the raster engine's native RGB32.

    RGB888 images are converted again on *every* paint, which made scrolling
    and caret blinking expensive at high zoom.  Converting once here, on the
    worker thread, keeps the GUI thread's repaints cheap.
    """
    width, height, stride = pix.width, pix.height, pix.stride
    if color_mode == "sepia" and stride >= width * 3:
        raw = np.frombuffer(pix.samples_mv, dtype=np.uint8)
        rgb = raw.reshape(height, stride)[:, : width * 3].reshape(height, width, 3)
        sepia = np.array(
            [[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]],
            dtype=np.float32,
        )
        out = np.ascontiguousarray(np.clip(rgb.astype(np.float32) @ sepia.T, 0, 255).astype(np.uint8))
        image = QImage(out.data, width, height, width * 3, QImage.Format.Format_RGB888)
        return image.convertToFormat(QImage.Format.Format_RGB32)
    image = QImage(pix.samples_mv, width, height, stride, QImage.Format.Format_RGB888)
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    if color_mode == "invert":
        image.invertPixels()
    return image


class PdfWorker(QThread, PdfJobs):
    result = pyqtSignal(str, object)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)  # PyQt passes the call on to PdfJobs

    def run(self) -> None:
        PdfJobs.run(self)

    def emit(self, kind: str, payload: dict[str, Any]) -> None:
        self.result.emit(kind, payload)

    def make_image(self, pix: pymupdf.Pixmap, color_mode: str) -> QImage:
        return _qimage(pix, color_mode)

    def save_png(self, image: QImage, path: Path) -> None:
        image.save(str(path), "PNG")
