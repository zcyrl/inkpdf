"""Qt font registration for on-screen handwriting previews."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase

_FAMILIES: dict[str, str] = {}
_HANDWRITING_TAGS = ("caveat", "patrick", "kalam", "homemade", "hand", "script")

DEFAULT_HANDWRITING_FONTS = [
    ("Caveat", "assets/fonts/Caveat-Variable.ttf"),
    ("Patrick Hand", "assets/fonts/PatrickHand-Regular.ttf"),
    ("Kalam", "assets/fonts/Kalam-Regular.ttf"),
    ("Homemade Apple", "assets/fonts/HomemadeApple-Regular.ttf"),
]


def register_font(fontfile: str | Path) -> str:
    key = str(fontfile)
    if key in _FAMILIES:
        return _FAMILIES[key]
    font_id = QFontDatabase.addApplicationFont(key)
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    family = families[0] if families else "Sans Serif"
    _FAMILIES[key] = family
    return family


def make_font(family: str, pixel_size: float) -> QFont:
    font = QFont(family)
    font.setPixelSize(max(1, int(round(pixel_size))))
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def is_handwriting_name(name: str) -> bool:
    low = name.lower()
    return any(tag in low for tag in _HANDWRITING_TAGS)


def discover_handwriting_fonts() -> list[tuple[str, str]]:
    """Bundled fonts first, then ~/.local/share/fonts filtered by tag list."""
    found: list[tuple[str, str]] = []
    root = Path(__file__).resolve().parent
    for family, rel in DEFAULT_HANDWRITING_FONTS:
        path = root / rel
        if path.exists():
            found.append((family, str(path)))
    user_dir = Path.home() / ".local" / "share" / "fonts"
    if user_dir.exists():
        for path in sorted(user_dir.rglob("*.ttf")):
            if is_handwriting_name(path.name) and all(str(path) != item[1] for item in found):
                found.append((path.stem.replace("-", " "), str(path)))
    return found
