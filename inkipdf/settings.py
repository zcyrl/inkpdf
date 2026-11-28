"""Persistent user settings stored in ~/.config/inkpdf/settings.toml."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

APP_NAME = "inkpdf"


def config_dir() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(root) / APP_NAME


def cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(root) / APP_NAME


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\b", "\\b")
            .replace("\t", "\\t")
            .replace("\n", "\\n")
            .replace("\f", "\\f")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        inner = ", ".join(f'{_toml_value(str(key))} = {_toml_value(val)}' for key, val in value.items())
        return "{ " + inner + " }"
    return _toml_value(str(value))


@dataclass
class Settings:
    theme: str = "light-mocha"
    invert_colors: bool = False
    sepia: bool = False
    vim_keys: bool = False
    page_mode: str = "continuous"
    zoom: float = 1.0
    sidebar_visible: bool = True
    last_files: list[str] = field(default_factory=list)
    positions: dict[str, dict[str, Any]] = field(default_factory=dict)
    handwriting_font: str = ""
    handwriting_color: str = "#1a3fb5"
    handwriting_size: float = 14.0
    handwriting_realism: bool = False
    handwriting_persist_size: bool = True
    handwriting_bold: bool = False
    handwriting_italic: bool = False
    handwriting_underline: bool = False
    handwriting_strikeout: bool = False
    handwriting_highlight: str = ""
    handwriting_align: str = "left"
    handwriting_line_spacing: float = 1.0
    pen_color: str = "#141418"
    pen_width: float = 2.0
    highlight_color: str = "#ffe028"
    stamp_kind: int = 0
    default_zoom: str = "fit-width"
    cache_mb: int = 512
    timer_minutes: int = 105
    synced_scroll: bool = True
    show_answers: bool = True
    reading_ruler: bool = False
    dehyphenate_copy: bool = False
    recent_limit: int = 15
    insert_page_defaults: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def path(cls) -> Path:
        return config_dir() / "settings.toml"

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        target = path or cls.path()
        data: dict[str, Any] = {}
        try:
            if target.exists():
                with target.open("rb") as handle:
                    data = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError):
            data = {}
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        try:
            inst = cls(**filtered)
        except TypeError:
            inst = cls()
        if inst.handwriting_size <= 0:
            inst.handwriting_size = 14.0
            inst.handwriting_persist_size = True
        return inst

    def save(self, path: Path | None = None) -> None:
        target = path or self.path()
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# InkPDF settings"]
        for item in fields(self):
            value = getattr(self, item.name)
            if item.name == "positions":
                continue
            lines.append(f"{item.name} = {_toml_value(value)}")
        lines.append("")
        if self.positions:
            lines.append("[positions]")
            for key, value in self.positions.items():
                safe_key = key.replace("\\", "\\\\").replace('"', '\\"')
                lines.append(f'"{safe_key}" = {_toml_value(value)}')
        tmp = target.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.replace(target)

    def remember_position(self, key: str, page: int, zoom: float, mode: str) -> None:
        self.positions[key] = {"page": page, "zoom": round(zoom, 4), "mode": mode}
        # Keep the position map bounded.
        if len(self.positions) > 200:
            for stale in list(self.positions)[:-200]:
                self.positions.pop(stale, None)

    def remember_file(self, path: str) -> None:
        normalized = str(Path(path).expanduser().resolve())
        self.last_files = [p for p in self.last_files if p != normalized]
        self.last_files.insert(0, normalized)
        del self.last_files[self.recent_limit :]
