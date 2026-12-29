"""``fonts_ui`` for the phone: letter widths straight from the PDF library.

Rows are measured with the numbers MuPDF will print with, so an answer cannot
shift between typing and saving.  Kotlin draws each letter at these positions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

from ..font_list import discover_handwriting_fonts, is_handwriting_name  # noqa: F401
from .loop import LOOP

_FAMILIES: dict[str, str] = {}
_FONTS: dict[str, Any] = {}
_ADVANCES: dict[tuple[str, str], float] = {}


def register_font(fontfile: str | Path) -> str:
    key = str(fontfile)
    family = _FAMILIES.get(key)
    if family is None:
        family = next((name for name, path in discover_handwriting_fonts() if path == key),
                      Path(key).stem)
        if family in _FONTS:
            family = key
        try:
            _FONTS[family] = pymupdf.Font(fontfile=key)
        except Exception:
            return "Sans Serif"
        _FAMILIES[key] = family
        LOOP.send({"type": "font", "family": family, "path": key}, None)
    return family


def char_width(family: str, char: str, size: float, bold: bool = False,
               italic: bool = False) -> float:
    key = (family, char)
    width = _ADVANCES.get(key)
    if width is None:
        font = _FONTS.get(family)
        if font is None:
            font = _FONTS[family] = pymupdf.Font("helv")
        width = _ADVANCES[key] = float(font.text_length(char, fontsize=1000)) / 1000.0
    return width * float(size)


def text_width(family: str, text: str, size: float, bold: bool = False,
               italic: bool = False) -> float:
    return sum(char_width(family, char, size) for char in text)


def edges(family: str, text: str, size: float) -> list[float]:
    """Where each letter starts, and where the last one ends, for drawing."""
    out, x = [], 0.0
    for char in text:
        out.append(round(x, 3))
        x += char_width(family, char, size)
    out.append(round(x, 3))
    return out
