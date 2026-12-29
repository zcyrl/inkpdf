"""Qt font registration for on-screen handwriting previews."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase, QFontMetricsF

from .font_list import (CURATED_PRINT_FONTS, DEFAULT_HANDWRITING_FONTS,  # noqa: F401
                        discover_handwriting_fonts, is_handwriting_name)

_FAMILIES: dict[str, str] = {}
def register_font(fontfile: str | Path) -> str:
    key = str(fontfile)
    if key in _FAMILIES:
        return _FAMILIES[key]
    font_id = QFontDatabase.addApplicationFont(key)
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    family = families[0] if families else "Sans Serif"
    _FAMILIES[key] = family
    return family


def _match_pdf(font: QFont) -> QFont:
    """Space letters the way the PDF writer does.

    MuPDF places plain glyph advances: no kerning, no ligatures.  With Qt's
    defaults a full line was up to 7 pt narrower on screen than on paper, so
    text jumped sideways the moment an answer was finished.
    """
    font.setKerning(False)
    for tag in ("liga", "clig", "calt"):
        font.setFeature(QFont.Tag(tag.encode()), 0)
    return font


def make_font(family: str, pixel_size: float, bold: bool = False, italic: bool = False) -> QFont:
    font = QFont(family)
    font.setPixelSize(max(1, int(round(pixel_size))))
    if bold:
        font.setBold(True)
    if italic:
        font.setItalic(True)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return _match_pdf(font)


_METRICS: dict[tuple[str, bool, bool], QFontMetricsF] = {}
_FONTS_100: dict[tuple[str, bool, bool], QFont] = {}
_FONTS: dict[tuple[str, int, bool, bool], QFont] = {}
_ADVANCES: dict[tuple[str, str, bool, bool], float] = {}
_WIDTHS: dict[tuple[str, str, float, bool, bool], float] = {}


def scaled_font_100(family: str, bold: bool = False, italic: bool = False) -> QFont:
    """Shared 100px font used with QPainter.scale for sub-pixel exact zoom rendering."""
    key = (family, bool(bold), bool(italic))
    font = _FONTS_100.get(key)
    if font is None:
        font = QFont(family)
        font.setPixelSize(100)
        if bold:
            font.setBold(True)
        if italic:
            font.setItalic(True)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        _FONTS_100[key] = _match_pdf(font)
    return font


def metrics_for(family: str, bold: bool = False, italic: bool = False) -> QFontMetricsF:
    """Shared 100px-based metrics object for a family (never rebuilt per event)."""
    key = (family, bool(bold), bool(italic))
    metrics = _METRICS.get(key)
    if metrics is None:
        metrics = QFontMetricsF(scaled_font_100(family, bold=bold, italic=italic))
        _METRICS[key] = metrics
    return metrics


def text_width(family: str, text: str, size: float, bold: bool = False, italic: bool = False) -> float:
    """Advance width of ``text`` at ``size`` px.

    Uses Qt's C++ ``horizontalAdvance(text)`` on the shared 100px metrics so
    caret placement and highlights match ``QPainter.drawText`` exactly with
    no drift.
    """
    if not text:
        return 0.0
    b = bool(bold)
    it = bool(italic)
    if len(text) == 1:
        key = (family, text, b, it)
        width = _ADVANCES.get(key)
        if width is None:
            width = metrics_for(family, b, it).horizontalAdvance(text)
            if len(_ADVANCES) > 8192:
                _ADVANCES.clear()
            _ADVANCES[key] = width
        return width * float(size) / 100.0
    size_key = round(float(size), 2)
    cache_key = (family, text, size_key, b, it)
    hit = _WIDTHS.get(cache_key)
    if hit is not None:
        return hit
    raw = metrics_for(family, b, it).horizontalAdvance(text)
    result = raw * float(size) / 100.0
    if len(_WIDTHS) > 4096:
        _WIDTHS.clear()
    _WIDTHS[cache_key] = result
    return result


def char_width(family: str, char: str, size: float, bold: bool = False, italic: bool = False) -> float:
    """Width of a single character, using the shared per-char cache."""
    if not char:
        return 0.0
    b = bool(bold)
    it = bool(italic)
    key = (family, char, b, it)
    width = _ADVANCES.get(key)
    if width is None:
        width = metrics_for(family, b, it).horizontalAdvance(char)
        _ADVANCES[key] = width
        if len(_ADVANCES) > 8192:
            _ADVANCES.clear()
            _ADVANCES[key] = width
    return width * float(size) / 100.0


def clear_width_cache() -> None:
    _WIDTHS.clear()


def cached_font(family: str, pixel_size: float, bold: bool = False, italic: bool = False) -> QFont:
    b = bool(bold)
    it = bool(italic)
    key = (family, int(round(pixel_size)), b, it)
    font = _FONTS.get(key)
    if font is None:
        if len(_FONTS) > 256:
            _FONTS.clear()
        font = make_font(family, pixel_size, bold=b, italic=it)
        _FONTS[key] = font
    return font
