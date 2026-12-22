"""Rows must land on the printed rules, starting with the one clicked."""

from __future__ import annotations

import pytest

from inkipdf.tools.typing_engine import RULE_GAP, Frame, layout

RULES = [150.0, 178.0, 210.0, 236.0]
LINES = [{"y": y, "x0": 72.0, "x1": 520.0, "block_id": 1, "pitch": 28.0} for y in RULES]


def _baselines(clicked: float, rows: int, spacing: float = 1.0, size: float = 14.0) -> list[float]:
    chosen = next(line for line in LINES if line["y"] == clicked)
    frame = Frame.on_rules(LINES, chosen, 100.0)
    return [row.y + RULE_GAP for row in
            layout("\n".join("x" * rows), frame, size, lambda c: 6.0, spacing=spacing)]


@pytest.mark.parametrize("clicked", RULES)
def test_first_row_lands_on_the_clicked_rule(clicked: float) -> None:
    assert _baselines(clicked, 1) == [clicked]


def test_wrapping_follows_uneven_rules_then_extrapolates() -> None:
    assert _baselines(150.0, 5) == RULES + [236.0 + 28.0]
    assert _baselines(236.0, 2) == [236.0, 264.0]


def test_double_spacing_and_tall_letters_use_every_second_rule() -> None:
    assert _baselines(150.0, 2, spacing=2.0) == [150.0, 210.0]
    assert _baselines(150.0, 2, size=40.0) == [150.0, 210.0]


def test_second_blank_on_the_same_line_is_not_the_next_row() -> None:
    lines = [
        {"y": 100.0, "x0": 60.0, "x1": 200.0, "block_id": 1, "pitch": 24.0},
        {"y": 100.4, "x0": 260.0, "x1": 400.0, "block_id": 1, "pitch": 24.0},
        {"y": 124.0, "x0": 60.0, "x1": 200.0, "block_id": 1, "pitch": 24.0},
    ]
    frame = Frame.on_rules(lines, lines[0], 61.0)
    assert [slot.y for slot in frame.slots] == [98.5, 122.5]
