"""The typing engine on its own: text, undo, wrapping and caret positions."""

from __future__ import annotations

import random

import pytest

from inkipdf.tools.typing_engine import (Frame, TextBuffer, caret_row, clean_text,
                                         hit, layout, printed_rows)

FREE = Frame.free(100.0, 100.0, 400.0)       # wraps at x = 376


def _rows(text: str, frame: Frame = FREE, **kw):
    return layout(text, frame, 14.0, lambda c: 0.0 if c == "\u0301" else 7.0, **kw)


def test_undo_goes_word_by_word_and_redo_restores() -> None:
    buffer = TextBuffer()
    for char in "one two three":
        buffer.type(char)
    assert buffer.undo() and buffer.text == "one two "
    assert buffer.undo() and buffer.text == "one "
    assert buffer.redo() and buffer.redo() and buffer.text == "one two three"
    assert not buffer.redo()


def test_every_kind_of_edit_can_be_undone() -> None:
    edits = [
        lambda b: b.set_list("bullet"), lambda b: b.change_case("upper"),
        lambda b: b.newline(), lambda b: b.delete(), lambda b: b.delete(word=True),
        lambda b: b.insert("x\ny"),
    ]
    for edit in edits:
        buffer = TextBuffer("some text here")
        edit(buffer)
        assert buffer.text != "some text here"
        assert buffer.undo() and buffer.text == "some text here"
    leaving = TextBuffer("• a\n• ")
    leaving.newline()
    assert leaving.text == "• a\n"
    assert leaving.undo() and leaving.text == "• a\n• "


def test_accents_and_emoji_are_single_characters_to_the_user() -> None:
    buffer = TextBuffer()
    buffer.type("e")
    buffer.type("\u0301")
    assert buffer.text == "é"
    family = "\U0001f468\u200d\U0001f469"
    buffer.type(family)
    buffer.delete()
    assert buffer.text == "é"


def test_pasted_text_is_made_safe() -> None:
    assert clean_text("a\tb\u00a0c\x00d\u200b\r\ne\u2028f") == "a    b cd\ne\nf"
    assert clean_text("a\nb", multiline=False) == "a b"


def test_list_continues_and_counts() -> None:
    buffer = TextBuffer("9. nine")
    buffer.newline()
    assert buffer.text == "9. nine\n10. "


def test_leading_spaces_indent_the_text() -> None:
    row = _rows("   x")[0]
    assert printed_rows([row]) == [{"text": "x", "x": 121.0, "y": 100.0, "size": 14.0}]


def test_free_text_keeps_its_left_edge() -> None:
    assert {row.x for row in _rows("a\nb\n" + "word " * 30)} == {100.0}


def test_wrapped_list_items_hang_under_their_text() -> None:
    rows = _rows("• " + "word " * 20)
    assert len(rows) > 1 and rows[1].x == 114.0


def test_end_of_a_wrapped_row_stays_on_that_row() -> None:
    rows = _rows("word " * 20)
    end = rows[0].last_position()
    assert caret_row(rows, end) == 0
    assert hit(rows, 9999.0, rows[0].y) == (end, False)
    # A long word broken in the middle: same position, two possible rows.
    rows = _rows("w" * 60)
    position, upstream = hit(rows, 9999.0, rows[0].y)
    assert upstream and caret_row(rows, position, True) == 0 and caret_row(rows, position) == 1


def test_frame_survives_saving() -> None:
    line = {"y": 50.0, "x0": 60.0, "x1": 300.0, "block_id": 0, "pitch": 24.0}
    for frame in (FREE, Frame.on_rules([line], line, 200.0)):
        assert Frame.of({"frame": frame.to_dict()}) == frame


def test_answers_saved_by_older_versions_keep_their_rows() -> None:
    data = {
        "source_text": "\nfirst\n\nthird", "box_x0": 60.0, "box_x1": 500.0,
        "lines": [{"text": "first", "x": 60.0, "y": 124.0, "size": 14.0},
                  {"text": "third", "x": 60.0, "y": 172.0, "size": 14.0}],
    }
    # Two rows apart, so the pitch is ambiguous; positions must still match.
    data["lines"].insert(1, {"text": "x", "x": 60.0, "y": 148.0, "size": 14.0})
    data["source_text"] = "\nfirst\nx\nthird"
    rows = _rows(data["source_text"], Frame.of(data))
    assert [(r["x"], r["y"]) for r in printed_rows(rows)] == [
        (60.0, 124.0), (60.0, 148.0), (60.0, 172.0)]


@pytest.mark.parametrize("align", ["left", "center", "right"])
def test_random_editing_never_loses_text_or_the_caret(align: str) -> None:
    rng = random.Random(7)
    line = [{"y": 50.0 + 24 * i, "x0": 60.0, "x1": 260.0, "block_id": 0, "pitch": 24.0}
            for i in range(4)]
    for frame in (FREE, Frame.on_rules(line, line[0], 150.0)):
        buffer, model = TextBuffer(), ""
        for _ in range(3000):
            action = rng.random()
            lo, hi = buffer.selection()
            if action < 0.55:
                piece = rng.choice(["a", "wide", " ", "  ", "\n", "é", "- ", "1. "])
                model = model[:lo] + piece + model[hi:]
                (buffer.type if rng.random() < 0.7 else buffer.insert)(piece)
            elif action < 0.75:
                buffer.move_to(rng.randint(0, len(model)), rng.random() < 0.4)
            elif action < 0.9:
                if lo == hi and lo:
                    lo -= 1
                model = model[:lo] + model[hi:]
                buffer.delete()
            elif len(model) > 150:
                buffer.select(0, len(model))
                buffer.delete()
                model = ""
            else:
                before = buffer.text
                if buffer.undo():
                    assert buffer.redo() and buffer.text == before
            assert buffer.text == model and 0 <= buffer.caret <= len(model)
            rows = _rows(model, frame, align=align)
            # Rows cover the text exactly, in order, missing only newlines.
            position = 0
            for index, row in enumerate(rows):
                assert row.start == position and model[row.start:row.end] == row.text
                position = row.end + (0 if row.wrapped else 1)
                assert index == 0 or row.y > rows[index - 1].y
                body = row.text.rstrip(" ")
                assert row.x + row.edges[len(body)] <= row.limit + 14.0
            assert position == len(model) + 1
            row = rows[caret_row(rows, buffer.caret, buffer.upstream)]
            assert row.start <= buffer.caret <= row.end
