"""Theme registry: office-suite palettes, QPalettes and generated stylesheets.

Every colour in the UI comes from a :class:`Theme` token set so new themes
are data, not code.  ``apply_theme`` fills one stylesheet template with the
theme tokens, sets a matching ``QPalette`` and remembers the active theme
for the few places that paint outside stylesheets (page canvas, thumbnail
placeholders, exam timer).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from string import Template

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

_RGBA_RE = re.compile(
    r"^\s*rgba?\(\s*([0-9]+)\s*,\s*([0-9]+)\s*,\s*([0-9]+)\s*"
    r"(?:,\s*([0-9]*\.?[0-9]+)\s*)?\)\s*$",
    re.IGNORECASE,
)


def parse_color_rgba(value: str) -> QColor:
    """Parse ``#RRGGBB``, ``#AARRGGBB``, named colours or CSS ``rgba(...)`` strings."""
    match = _RGBA_RE.match(value)
    if match:
        r = max(0, min(255, int(match.group(1))))
        g = max(0, min(255, int(match.group(2))))
        b = max(0, min(255, int(match.group(3))))
        alpha_raw = match.group(4)
        if alpha_raw is None:
            a = 255
        elif "." in alpha_raw:
            a = max(0, min(255, round(float(alpha_raw) * 255)))
        else:
            a = max(0, min(255, int(alpha_raw)))
        return QColor(r, g, b, a)
    return QColor(value)


@dataclass(frozen=True)
class Theme:
    """One complete UI palette."""

    id: str
    name: str
    dark: bool
    # -- chrome ----------------------------------------------------------
    window: str          # translucent main window backdrop
    dialog_bg: str       # opaque dialog background
    chrome: str          # header + tools bars, status bar (translucent glass)
    chrome_fade: str     # mid-apron progressive blur tint
    chrome_hover: str    # pill button hover on chrome
    chrome_active: str   # pill button pressed
    panel: str           # sidebar, menus, lists (translucent glass)
    card: str            # raised surfaces: inputs, buttons, tooltips
    border: str          # soft glass hairline separators
    border_strong: str   # input borders, scrollbar handles
    glass_edge: str      # subtle specular rim on glass pills/bars
    text: str
    muted: str
    # -- tabs ------------------------------------------------------------
    tab_idle: str
    tab_hover: str
    tab_active: str
    # -- accent ----------------------------------------------------------
    accent: str
    accent_text: str     # text on accent fills
    accent_soft: str     # selected pill background
    accent_soft_border: str
    # -- viewer ----------------------------------------------------------
    canvas: str          # translucent page surround
    page_placeholder: str  # unrendered page fill (opaque paper)
    thumb: str           # thumbnail placeholder fill
    thumb_text: str
    # -- exam timer ------------------------------------------------------
    timer_bg: str
    timer_border: str
    timer_text: str


LIGHT_MOCHA = Theme(
    id="light-mocha",
    name="Light Mocha",
    dark=False,
    window="rgba(245, 242, 234, 212)",
    dialog_bg="#f5f2ea",
    chrome="rgba(241, 237, 227, 202)",
    chrome_fade="rgba(241, 237, 227, 156)",
    chrome_hover="rgba(154, 107, 47, 26)",
    chrome_active="rgba(154, 107, 47, 46)",
    panel="rgba(245, 242, 234, 218)",
    card="rgba(255, 253, 248, 224)",
    border="rgba(160, 146, 124, 62)",
    border_strong="rgba(140, 126, 104, 110)",
    glass_edge="rgba(255, 255, 255, 175)",
    text="#363026",
    muted="#746a5a",
    tab_idle="rgba(255, 253, 248, 122)",
    tab_hover="rgba(255, 253, 248, 182)",
    tab_active="rgba(255, 253, 248, 242)",
    accent="#9a6b2f",
    accent_text="#fff8ec",
    accent_soft="rgba(154, 107, 47, 38)",
    accent_soft_border="rgba(154, 107, 47, 118)",
    canvas="rgba(232, 226, 211, 186)",
    page_placeholder="#faf8f2",
    thumb="#e3dcca",
    thumb_text="#8b8070",
    timer_bg="rgba(58, 49, 37, 228)",
    timer_border="#5c5140",
    timer_text="#f4ecdc",
)

LIGHT = Theme(
    id="light",
    name="Light",
    dark=False,
    window="rgba(250, 251, 253, 214)",
    dialog_bg="#ffffff",
    chrome="rgba(247, 248, 250, 202)",
    chrome_fade="rgba(247, 248, 250, 154)",
    chrome_hover="rgba(53, 87, 165, 22)",
    chrome_active="rgba(53, 87, 165, 42)",
    panel="rgba(247, 248, 250, 218)",
    card="rgba(255, 255, 255, 228)",
    border="rgba(140, 146, 160, 62)",
    border_strong="rgba(130, 136, 150, 110)",
    glass_edge="rgba(255, 255, 255, 195)",
    text="#2c2c30",
    muted="#72737e",
    tab_idle="rgba(255, 255, 255, 120)",
    tab_hover="rgba(255, 255, 255, 182)",
    tab_active="rgba(255, 255, 255, 242)",
    accent="#3557a5",
    accent_text="#ffffff",
    accent_soft="rgba(53, 87, 165, 34)",
    accent_soft_border="rgba(53, 87, 165, 115)",
    canvas="rgba(230, 231, 234, 184)",
    page_placeholder="#fafafa",
    thumb="#e4e4e6",
    thumb_text="#8a8a92",
    timer_bg="rgba(44, 44, 52, 228)",
    timer_border="#4a4a56",
    timer_text="#f2f2f6",
)

DARK_MOCHA = Theme(
    id="dark-mocha",
    name="Dark Mocha",
    dark=True,
    window="rgba(34, 29, 24, 214)",
    dialog_bg="#26211c",
    chrome="rgba(38, 33, 28, 218)",
    chrome_fade="rgba(38, 33, 28, 182)",
    chrome_hover="rgba(237, 228, 212, 26)",
    chrome_active="rgba(237, 228, 212, 46)",
    panel="rgba(42, 37, 32, 220)",
    card="rgba(58, 51, 43, 222)",
    border="rgba(237, 228, 212, 38)",
    border_strong="rgba(237, 228, 212, 68)",
    glass_edge="rgba(255, 244, 226, 40)",
    text="#ede4d4",
    muted="#b8ab96",
    tab_idle="rgba(28, 24, 20, 148)",
    tab_hover="rgba(56, 49, 41, 188)",
    tab_active="rgba(74, 65, 55, 238)",
    accent="#c89b5e",
    accent_text="#241d14",
    accent_soft="rgba(200, 155, 94, 48)",
    accent_soft_border="rgba(200, 155, 94, 130)",
    canvas="rgba(26, 22, 18, 178)",
    page_placeholder="#f7f4ec",
    thumb="#352f28",
    thumb_text="#a39681",
    timer_bg="rgba(21, 18, 14, 228)",
    timer_border="#4a4132",
    timer_text="#ede4d4",
)

DARK = Theme(
    id="dark",
    name="Dark",
    dark=True,
    window="rgba(24, 25, 31, 212)",
    dialog_bg="#1a1b20",
    chrome="rgba(26, 28, 36, 218)",
    chrome_fade="rgba(26, 28, 36, 182)",
    chrome_hover="rgba(255, 255, 255, 24)",
    chrome_active="rgba(255, 255, 255, 44)",
    panel="rgba(30, 31, 38, 220)",
    card="rgba(44, 46, 56, 222)",
    border="rgba(255, 255, 255, 34)",
    border_strong="rgba(255, 255, 255, 64)",
    glass_edge="rgba(255, 255, 255, 40)",
    text="#e8e8ee",
    muted="#aaaab8",
    tab_idle="rgba(18, 19, 25, 148)",
    tab_hover="rgba(42, 44, 56, 188)",
    tab_active="rgba(58, 62, 76, 238)",
    accent="#5b86ea",
    accent_text="#ffffff",
    accent_soft="rgba(91, 134, 234, 50)",
    accent_soft_border="rgba(91, 134, 234, 136)",
    canvas="rgba(18, 19, 24, 176)",
    page_placeholder="#faf9f6",
    thumb="#2a2b33",
    thumb_text="#9a9aa8",
    timer_bg="rgba(18, 19, 23, 228)",
    timer_border="#3d3f4c",
    timer_text="#e8e8ee",
)

NORD = Theme(
    id="nord",
    name="Nord",
    dark=True,
    window="rgba(44, 50, 62, 214)",
    dialog_bg="#2e3440",
    chrome="rgba(46, 53, 66, 218)",
    chrome_fade="rgba(46, 53, 66, 182)",
    chrome_hover="rgba(236, 239, 244, 26)",
    chrome_active="rgba(236, 239, 244, 44)",
    panel="rgba(47, 54, 67, 220)",
    card="rgba(62, 71, 88, 222)",
    border="rgba(236, 239, 244, 34)",
    border_strong="rgba(236, 239, 244, 62)",
    glass_edge="rgba(236, 239, 244, 40)",
    text="#eceff4",
    muted="#b5bfd0",
    tab_idle="rgba(35, 40, 50, 148)",
    tab_hover="rgba(56, 65, 81, 188)",
    tab_active="rgba(72, 82, 102, 238)",
    accent="#81a1c1",
    accent_text="#2e3440",
    accent_soft="rgba(129, 161, 193, 52)",
    accent_soft_border="rgba(129, 161, 193, 136)",
    canvas="rgba(37, 42, 52, 180)",
    page_placeholder="#fafbfc",
    thumb="#3a4252",
    thumb_text="#a9b4c5",
    timer_bg="rgba(36, 42, 51, 228)",
    timer_border="#4e586a",
    timer_text="#eceff4",
)

SEPIA_PAPER = Theme(
    id="sepia-paper",
    name="Sepia Paper",
    dark=False,
    window="rgba(244, 236, 219, 212)",
    dialog_bg="#f4ecdb",
    chrome="rgba(236, 223, 198, 204)",
    chrome_fade="rgba(236, 223, 198, 156)",
    chrome_hover="rgba(176, 95, 46, 24)",
    chrome_active="rgba(176, 95, 46, 42)",
    panel="rgba(244, 236, 219, 218)",
    card="rgba(252, 247, 236, 224)",
    border="rgba(165, 144, 108, 64)",
    border_strong="rgba(155, 134, 98, 112)",
    glass_edge="rgba(255, 251, 242, 175)",
    text="#453823",
    muted="#7f6f51",
    tab_idle="rgba(252, 247, 236, 120)",
    tab_hover="rgba(252, 247, 236, 180)",
    tab_active="rgba(252, 247, 236, 240)",
    accent="#b05f2e",
    accent_text="#fff6ea",
    accent_soft="rgba(176, 95, 46, 36)",
    accent_soft_border="rgba(176, 95, 46, 118)",
    canvas="rgba(227, 213, 184, 186)",
    page_placeholder="#faf6ea",
    thumb="#e2d3b4",
    thumb_text="#8f7f5f",
    timer_bg="rgba(61, 47, 29, 228)",
    timer_border="#6b5838",
    timer_text="#f7efdd",
)

THEMES: dict[str, Theme] = {
    theme.id: theme
    for theme in (LIGHT_MOCHA, LIGHT, DARK_MOCHA, DARK, NORD, SEPIA_PAPER)
}

_ACTIVE: Theme = LIGHT_MOCHA


def all_theme_ids() -> list[str]:
    return list(THEMES)


def get_theme(theme_id: str) -> Theme:
    return THEMES.get(theme_id, LIGHT_MOCHA)


def active_theme() -> Theme:
    """The theme applied last; for painters outside the stylesheet."""
    return _ACTIVE


def close_icon_path(theme: Theme, variant: str = "idle") -> Path:
    """Crisp vector SVG × icon for document-tab close buttons."""
    from .settings import cache_dir

    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"tab-close-{theme.id}-v3-{variant}.svg"
    if not path.exists() or path.stat().st_size == 0:
        if variant == "hover":
            badge = (
                f'<circle cx="9" cy="9" r="7.5" fill="{theme.text}" '
                f'fill-opacity="0.14"/>'
            )
            stroke_opacity = "0.98"
        elif variant == "pressed":
            badge = (
                f'<circle cx="9" cy="9" r="7.5" fill="{theme.accent}" '
                f'fill-opacity="0.26"/>'
            )
            stroke_opacity = "1.0"
        else:
            badge = ""
            stroke_opacity = "0.68"
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" '
            'viewBox="0 0 18 18">'
            f"{badge}"
            '<path d="M 5.6 5.6 L 12.4 12.4 M 12.4 5.6 L 5.6 12.4" '
            f'fill="none" stroke="{theme.text}" stroke-opacity="{stroke_opacity}" '
            'stroke-width="1.5" stroke-linecap="round"/>'
            "</svg>"
        )
        path.write_text(svg, encoding="utf-8")
    return path


def arrow_icon_path(theme: Theme, direction: str) -> Path:
    """Crisp vector SVG chevron (up/down) for combo and spin controls."""
    from .settings import cache_dir

    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"arrow-{direction}-{theme.id}-v3.svg"
    if not path.exists() or path.stat().st_size == 0:
        d = "M 2.5 5.3 L 6 2.1 L 9.5 5.3" if direction == "up" else "M 2.5 2.4 L 6 5.6 L 9.5 2.4"
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" '
            'viewBox="0 0 12 8">'
            f'<path d="{d}" fill="none" stroke="{theme.muted}" '
            'stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round"/>'
            "</svg>"
        )
        path.write_text(svg, encoding="utf-8")
    return path


STYLESHEET_TEMPLATE = Template("""
QMainWindow#inkMainWindow { background: transparent; }
QMainWindow, QDialog { background: $dialog_bg; }
#topChrome, #bottomChrome { background: transparent; }
#topChrome QToolBar, #topChrome QWidget#toolsBar, #topChrome QTabBar { background: transparent; border: none; }
#bottomChrome QStatusBar { background: transparent; color: $muted; border: none; }
QMenu { background: $panel; color: $text; border: 1px solid $border_strong; border-radius: 12px; padding: 6px; }
QMenu::item { padding: 6px 28px 6px 22px; border-radius: 8px; }
QMenu::item:selected { background: $accent_soft; color: $text; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $border; margin: 5px 10px; }
QToolBar { background: $chrome; border: none; border-bottom: 1px solid $border; spacing: 2px; padding: 3px 8px; }
QToolBar::separator { background: $border; width: 1px; margin: 6px 5px; }
QWidget#toolsBar { background: $chrome; border: none; border-bottom: 1px solid $border; }
QWidget#barSep { background: $border; }
QWidget#sidePanel, QWidget#sideTabs { background: $panel; }
QWidget#sidePanel { border-right: 1px solid $border; }
QWidget#sideTabs { border-bottom: 1px solid $border; }
QToolBar QToolButton, QWidget#toolsBar QToolButton, QWidget#sideTabs QToolButton { background: transparent; color: $text; border: 1px solid transparent; border-radius: 8px; padding: 4px 8px; font-weight: 500; }
#topChrome QWidget#toolsBar QToolButton { padding: 4px 6px; }
QToolBar QToolButton:hover, QWidget#toolsBar QToolButton:hover, QWidget#sideTabs QToolButton:hover { background: $chrome_hover; }
QToolBar QToolButton:pressed, QWidget#toolsBar QToolButton:pressed, QWidget#sideTabs QToolButton:pressed { background: $chrome_active; }
QToolBar QToolButton:checked, QWidget#toolsBar QToolButton:checked, QWidget#sideTabs QToolButton:checked { background: $accent_soft; color: $accent; border: 1px solid $accent_soft_border; font-weight: 600; }
QToolBar QToolButton:disabled, QWidget#toolsBar QToolButton:disabled, QWidget#sideTabs QToolButton:disabled { color: $muted; }
QToolButton#menuButton { font-size: 15px; padding: 4px 11px; font-weight: 600; }
QToolButton::menu-indicator { image: none; }
QPushButton { background: $card; color: $text; border: 1px solid $border_strong; border-radius: 8px; padding: 5px 12px; }
QPushButton:hover { background: $chrome_hover; }
QPushButton:pressed { background: $chrome_active; }
QPushButton:default { background: $accent; color: $accent_text; border: 1px solid $accent; font-weight: 600; }
QPushButton:default:hover { background: $accent; }
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox { background: $card; color: $text; border: 1px solid $border_strong; border-radius: 8px; padding: 4px 8px; selection-background-color: $accent; selection-color: $accent_text; }
QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus { border-color: $accent; }
QComboBox:hover { border-color: $muted; }
QComboBox::drop-down { border: none; width: 20px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 15px; border: none; background: transparent; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 15px; border: none; background: transparent; }
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background: $chrome_hover; }
QComboBox QAbstractItemView { background: $panel; color: $text; border: 1px solid $border_strong; border-radius: 8px; selection-background-color: $accent_soft; selection-color: $text; padding: 4px; }
QTabBar { background: transparent; qproperty-drawBase: 0; }
QTabWidget::pane { border: none; background: transparent; }
QTabBar::tab { background: $tab_idle; color: $muted; min-height: 20px; padding: 5px 12px 5px 16px; border: 1px solid $border; border-radius: 16px; margin: 4px 4px; font-weight: 500; }
QTabBar::tab:selected { background: $tab_active; color: $text; border: 1px solid $accent_soft_border; font-weight: 600; }
QTabBar::tab:hover:!selected { background: $tab_hover; color: $text; border: 1px solid $border_strong; }
QTabBar::close-button { subcontrol-position: right; subcontrol-origin: padding; width: 18px; height: 18px; margin-right: 4px; border-radius: 9px; }
QStatusBar { background: $chrome; color: $muted; border-top: 1px solid $border; }
QStatusBar QLabel { color: $muted; padding: 0 6px; }
QStatusBar QToolButton { background: transparent; color: $text; border: 1px solid transparent; border-radius: 7px; padding: 2px 8px; font-weight: 500; }
QStatusBar QToolButton:hover { background: $chrome_hover; }
QStatusBar QToolButton:pressed { background: $chrome_active; }
QListWidget, QTreeWidget { background: transparent; color: $text; border: none; outline: none; }
QListWidget::item { padding: 5px 6px; border-radius: 7px; }
QListWidget::item:selected { background: $accent_soft; color: $text; }
QListWidget#thumbList::item { border: 1px solid transparent; }
QListWidget#thumbList::item:selected { background: transparent; border: 1px solid $accent; }
QListWidget::item:hover { background: $chrome_hover; }
QTreeWidget::item { padding: 4px; }
QTreeWidget::item:selected { background: $accent_soft; color: $text; }
QTreeWidget::item:hover { background: $chrome_hover; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border_strong; min-height: 30px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border_strong; min-width: 30px; border-radius: 5px; }
QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: $border; width: 1px; }
QToolTip { background: $card; color: $text; border: 1px solid $border_strong; border-radius: 7px; padding: 4px 8px; }
QCheckBox, QLabel { color: $text; }
QGroupBox { color: $text; border: 1px solid $border; border-radius: 10px; margin-top: 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
FindBar#floatingFindBar { background: $panel; border: 1px solid $border_strong; border-radius: 14px; }
FindBar { background: $panel; border: 1px solid $border_strong; border-radius: 10px; }
QLabel#docTitle { font-size: 13px; font-weight: 600; color: $text; padding: 0 8px; }
QLabel#outlineHint { color: $muted; font-size: 11px; padding: 6px 10px 4px 10px; border-bottom: 1px solid $border; }
QLabel#outlineEmpty { color: $muted; padding: 16px 14px; }
QFrame#toolPill { background: $chrome_hover; border: 1px solid $glass_edge; border-radius: 12px; }
QFrame#toolPill QToolButton { padding: 4px 6px; border-radius: 9px; }
""")


def scrollbar_inset_stylesheet(theme: Theme, top: float, bottom: float) -> str:
    """Keep vertical scrollbars clear of floating progressive-blur chrome."""
    top_m = max(2, int(round(top)) + 4) if top > 0 else 2
    bot_m = max(2, int(round(bottom)) + 4) if bottom > 0 else 2
    return (
        "QScrollBar:vertical { background: transparent; width: 10px; "
        f"margin: {top_m}px 2px {bot_m}px 2px; }}"
        f"QScrollBar::handle:vertical {{ background: {theme.border_strong}; "
        "min-height: 30px; border-radius: 5px; }"
        f"QScrollBar::handle:vertical:hover {{ background: {theme.muted}; }}"
        "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
    )


def build_palette(theme: Theme) -> QPalette:
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, parse_color_rgba(theme.dialog_bg))
    palette.setColor(QPalette.ColorRole.WindowText, parse_color_rgba(theme.text))
    palette.setColor(QPalette.ColorRole.Base, parse_color_rgba(theme.card))
    palette.setColor(QPalette.ColorRole.AlternateBase, parse_color_rgba(theme.panel))
    palette.setColor(QPalette.ColorRole.ToolTipBase, parse_color_rgba(theme.card))
    palette.setColor(QPalette.ColorRole.ToolTipText, parse_color_rgba(theme.text))
    palette.setColor(QPalette.ColorRole.Text, parse_color_rgba(theme.text))
    palette.setColor(QPalette.ColorRole.Button, parse_color_rgba(theme.card))
    palette.setColor(QPalette.ColorRole.ButtonText, parse_color_rgba(theme.text))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ff5555"))
    palette.setColor(QPalette.ColorRole.Highlight, parse_color_rgba(theme.accent))
    palette.setColor(QPalette.ColorRole.HighlightedText, parse_color_rgba(theme.accent_text))
    palette.setColor(QPalette.ColorRole.PlaceholderText, parse_color_rgba(theme.muted))
    palette.setColor(QPalette.ColorRole.Link, parse_color_rgba(theme.accent))
    return palette


def apply_theme(app: QApplication, theme: Theme | str) -> None:
    """Apply a theme (object or id) to the whole application."""
    global _ACTIVE
    if isinstance(theme, str):
        theme = get_theme(theme)
    _ACTIVE = theme
    app.setStyle("Fusion")
    app.setPalette(build_palette(theme))
    close_idle = close_icon_path(theme, "idle").as_posix()
    close_hover = close_icon_path(theme, "hover").as_posix()
    close_pressed = close_icon_path(theme, "pressed").as_posix()
    close_rule = (
        f"QTabBar::close-button {{ image: url({close_idle}); subcontrol-position: right; }}"
        f"QTabBar::close-button:hover {{ image: url({close_hover}); }}"
        f"QTabBar::close-button:pressed {{ image: url({close_pressed}); }}"
    )
    down = arrow_icon_path(theme, "down").as_posix()
    up = arrow_icon_path(theme, "up").as_posix()
    arrow_rules = (
        f"QComboBox::down-arrow {{ image: url({down}); width: 11px; height: 7px; }}"
        f"QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({up}); width: 10px; height: 6px; }}"
        f"QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({down}); width: 10px; height: 6px; }}"
    )
    app.setStyleSheet(STYLESHEET_TEMPLATE.substitute(theme.__dict__) + close_rule + arrow_rules)
