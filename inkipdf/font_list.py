"""Which fonts the writing tool offers.  Free of Qt, so Android uses it too."""

from __future__ import annotations

from pathlib import Path

_HANDWRITING_TAGS = (
    "caveat", "patrick", "kalam", "homemade", "hand", "script",
    "indie", "architect", "dancing", "permanent", "gochi", "shortstack",
    "comic", "courgette", "marker", "pen", "write", "casual",
)

DEFAULT_HANDWRITING_FONTS = [
    ("Kalam", "assets/fonts/Kalam-Regular.ttf"),
    ("Caveat", "assets/fonts/Caveat-Variable.ttf"),
    ("Patrick Hand", "assets/fonts/PatrickHand-Regular.ttf"),
    ("Indie Flower", "assets/fonts/IndieFlower-Regular.ttf"),
    ("Architects Daughter", "assets/fonts/ArchitectsDaughter-Regular.ttf"),
    ("Handlee", "assets/fonts/Handlee-Regular.ttf"),
    ("Gochi Hand", "assets/fonts/GochiHand-Regular.ttf"),
    ("Short Stack", "assets/fonts/ShortStack-Regular.ttf"),
    ("Comic Neue", "assets/fonts/ComicNeue-Regular.ttf"),
    ("Courgette", "assets/fonts/Courgette-Regular.ttf"),
    ("Dancing Script", "assets/fonts/DancingScript-Regular.ttf"),
    ("Homemade Apple", "assets/fonts/HomemadeApple-Regular.ttf"),
    ("Permanent Marker", "assets/fonts/PermanentMarker-Regular.ttf"),
]

CURATED_PRINT_FONTS = [
    ("Inter", ("Inter-Regular.ttf",)),
    ("Anthropic Sans", ("AnthropicSans-Regular.ttf",)),
    ("Anthropic Serif", ("AnthropicSerif-Regular.ttf",)),
    ("Anthropic Mono", ("AnthropicMono-Regular.ttf",)),
    ("Rubik", ("Rubik-Regular.ttf",)),
    ("Montserrat", ("Montserrat-Regular.ttf",)),
    ("Noto Sans", ("NotoSans-Regular.ttf",)),
    ("Noto Serif", ("NotoSerif-Regular.ttf",)),
    ("DejaVu Sans", ("DejaVuSans.ttf",)),
    ("DejaVu Serif", ("DejaVuSerif.ttf",)),
]


def is_handwriting_name(name: str) -> bool:
    low = name.lower()
    return any(tag in low for tag in _HANDWRITING_TAGS)


_DISCOVERED: list[tuple[str, str]] | None = None


def discover_handwriting_fonts() -> list[tuple[str, str]]:
    """Cached font list; scanning system font directories is slow so do it once."""
    global _DISCOVERED
    if _DISCOVERED is None:
        _DISCOVERED = _scan_fonts()
    return list(_DISCOVERED)


def local_font(path: str) -> str:
    """This device's copy of a bundled font saved under another device's path."""
    if not path or Path(path).exists():
        return path
    bundled = Path(__file__).resolve().parent / "assets" / "fonts" / path.replace("\\", "/").rsplit("/", 1)[-1]
    return str(bundled) if bundled.exists() else path


def _scan_fonts() -> list[tuple[str, str]]:
    """Bundled handwriting fonts first, then user handwriting fonts and curated print fonts."""
    found: list[tuple[str, str]] = []
    seen_paths: set[str] = set()
    root = Path(__file__).resolve().parent
    for family, rel in DEFAULT_HANDWRITING_FONTS:
        path = (root / rel).resolve()
        if path.exists() and str(path) not in seen_paths:
            found.append((family, str(path)))
            seen_paths.add(str(path))
    fonts_dir = root / "assets" / "fonts"
    if fonts_dir.exists():
        for path in sorted(fonts_dir.glob("*.ttf")):
            resolved = str(path.resolve())
            if resolved not in seen_paths:
                label = path.stem.replace("-Regular", "").replace("-Variable", "").replace("-", " ")
                found.append((label, resolved))
                seen_paths.add(resolved)
    user_dir = Path.home() / ".local" / "share" / "fonts"
    sys_dirs = [user_dir, Path("/usr/share/fonts")]
    if user_dir.exists():
        for path in sorted(user_dir.rglob("*.ttf")):
            resolved = str(path.resolve())
            if is_handwriting_name(path.name) and resolved not in seen_paths:
                found.append((path.stem.replace("-", " "), resolved))
                seen_paths.add(resolved)
    # Also discover clean print fonts for users who want crisp typed answers
    file_index: dict[str, str] = {}
    for d in sys_dirs:
        if d.exists():
            try:
                for p in d.rglob("*.ttf"):
                    file_index.setdefault(p.name.lower(), str(p.resolve()))
            except OSError:
                pass
    for label, filenames in CURATED_PRINT_FONTS:
        for fn in filenames:
            match = file_index.get(fn.lower())
            if match and match not in seen_paths:
                found.append((label, match))
                seen_paths.add(match)
                break
    return found
