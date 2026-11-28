"""Regression tests: writing must start on the rule the user clicked."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from inkipdf.tools.write import Row, WriteTool
from tests.conftest import *  # noqa: F401,F403  (sample_paths fixture)


def _tool_with_block(clicked_rule_y: float) -> WriteTool:
    """A WriteTool whose detected block has four unevenly spaced rules."""
    tool = WriteTool.__new__(WriteTool)  # skip __init__ wiring (view/tab unused here)
    tool.size = 14.0
    tool.pitch = 28.0
    tool.start_x = 100.0
    tool.free_x0 = 24.0
    tool.free_x1 = 500.0
    tool.base_y = 100.0
    lines = [
        {"y": 150.0, "x0": 72.0, "x1": 520.0, "block_id": 1, "pitch": 28.0},
        {"y": 178.0, "x0": 72.0, "x1": 520.0, "block_id": 1, "pitch": 28.0},
        {"y": 210.0, "x0": 72.0, "x1": 520.0, "block_id": 1, "pitch": 32.0},
        {"y": 236.0, "x0": 72.0, "x1": 520.0, "block_id": 1, "pitch": 26.0},
    ]
    tool.answer_lines = list(lines)
    chosen = next(line for line in lines if line["y"] == clicked_rule_y)
    tool.block_lines = list(lines)  # whole area grouped as one block
    tool.base_line_index = lines.index(chosen)
    return tool


@pytest.mark.parametrize("clicked, expected_row0", [
    (150.0, 148.5),
    (178.0, 176.5),
    (210.0, 208.5),
    (236.0, 234.5),
])
def test_first_row_lands_on_the_clicked_rule(clicked: float, expected_row0: float) -> None:
    tool = _tool_with_block(clicked)
    y, _x0, _x1, _idx, _pitch = tool._line_geom(0)
    assert abs(y - expected_row0) < 0.01, (
        f"clicked rule {clicked} must start the block on that rule, got row0 y={y}"
    )


def test_wrapping_continues_to_later_rules_then_extrapolates() -> None:
    tool = _tool_with_block(150.0)
    assert abs(tool._line_geom(1)[0] - 176.5) < 0.01   # rule 178
    assert abs(tool._line_geom(2)[0] - 208.5) < 0.01   # rule 210
    assert abs(tool._line_geom(3)[0] - 234.5) < 0.01   # rule 236
    # beyond the block: extrapolate from the last rule by pitch
    assert abs(tool._line_geom(4)[0] - (236.0 - 1.5 + tool.pitch)) < 0.01


def test_clicking_last_rule_wraps_below_the_block() -> None:
    tool = _tool_with_block(236.0)
    assert abs(tool._line_geom(0)[0] - 234.5) < 0.01
    assert abs(tool._line_geom(1)[0] - (236.0 - 1.5 + tool.pitch)) < 0.01
