"""The Android app's logic: runs without PyQt6 and agrees with the desktop."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_typing_app import App, app, qapp  # noqa: F401 (fixtures)

ROOT = Path(__file__).resolve().parent.parent


def phone(scenario: str, pdf: Path) -> object:
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, str(ROOT / "tests" / "mobile_driver.py"),
                           scenario, str(pdf)], capture_output=True, text=True,
                          timeout=60, env=env)
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, done.stdout[-1500:] + done.stderr[-3000:]
    return json.loads(lines[-1][7:])


def desktop_steps(app: App) -> dict:  # noqa: F811
    def rounded() -> list:
        return [[[text, round(x, 1), round(y, 1)] for text, x, y in answer]
                for answer in app.answers()]

    def settle() -> None:
        app.wait(lambda: app.worker._queue.empty())

    app.click(62, 115)
    app.type("Particles have more energy so they collide more often and a greater share "
             "of collisions reach the activation energy, which raises the rate")
    app.finish()
    app.click(300, 325)
    app.type("Fuel and\nsolvent")
    app.finish()
    app.click(90, 600)
    app.type("free text")
    app.finish()
    first = rounded()
    win, tab = app.win, app.tab
    win.set_tool("select")
    target = tab.find_write_target(0, 110, 598)
    tab.select_write_op(target["id"])
    win._set_write_align("center")
    win._ink_size(20)
    win._toggle_write_format("bold", True)
    win._apply_case("upper")
    settle()
    styled = [{k: op.data.get(k) for k in ("bold", "align", "source_text", "color")}
              for op in tab.undo.ops[-1:]]
    tab.undo_action()
    tab.undo_action()
    undone = rounded()
    tab.redo_action()
    return {"first": first, "styled": styled, "undone": undone, "redone": rounded()}


def test_same_steps_give_the_same_answers_as_the_desktop(app, tmp_path) -> None:  # noqa: F811
    pdf = tmp_path / "phone" / "exam.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes((tmp_path / "exam.pdf").read_bytes())
    on_phone, on_desktop = phone("same_as_desktop", pdf), desktop_steps(app)
    for part in ("first", "styled", "undone", "redone"):
        flat = [part, on_phone[part]], [part, on_desktop[part]]
        if part == "styled":
            assert flat[0] == flat[1]
            continue
        rows = [[row for answer in side[1] for row in answer] for side in flat]
        assert [r[0] for r in rows[0]] == [r[0] for r in rows[1]], part   # same words per row
        for a, b in zip(*rows):
            assert a[1] == pytest.approx(b[1], abs=0.35), (part, a, b)    # centred text: widths
            # Ruled rows are exact; a free click lands on a whole pixel on the desktop.
            assert a[2] == (pytest.approx(b[2], abs=0.35) if b[2] > 500 else b[2]), (part, a, b)


@pytest.mark.parametrize("scenario", ["marks_and_undo", "pages", "edit_and_reopen", "keyboard", "fingers",
                                      "not_a_pdf", "redo_typing"])
def test_phone(scenario, app, tmp_path) -> None:  # noqa: F811
    pdf = tmp_path / "phone" / "exam.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes((tmp_path / "exam.pdf").read_bytes())
    assert phone(scenario, pdf) == "ok"
