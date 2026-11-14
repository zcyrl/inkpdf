"""PDF page analysis utilities: answer lines, text styles, backgrounds, and fonts."""

from __future__ import annotations

from .background import background_color, sample_pixel
from .fonts import (
    ResolvedFont,
    find_system_font,
    font_supports,
    resolve_style_font,
    strip_subset_prefix,
)
from .lines import (
    AnswerBlock,
    AnswerLine,
    adjacent_line,
    detect_answer_blocks,
    detect_answer_lines,
    group_answer_blocks,
    nearest_line,
)
from .text_style import TextLineInfo, TextStyle, extract_text_lines, line_at, style_at

__all__ = [
    "AnswerBlock",
    "AnswerLine",
    "ResolvedFont",
    "TextLineInfo",
    "TextStyle",
    "adjacent_line",
    "background_color",
    "detect_answer_blocks",
    "detect_answer_lines",
    "extract_text_lines",
    "find_system_font",
    "font_supports",
    "group_answer_blocks",
    "line_at",
    "nearest_line",
    "resolve_style_font",
    "sample_pixel",
    "strip_subset_prefix",
    "style_at",
]
