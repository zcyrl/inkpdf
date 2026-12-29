"""Drives the Android app's logic the way Kotlin does.  Run without PyQt6.

Used by ``test_mobile.py`` in a separate process, because the phone's stand-ins
for PyQt6 must be installed before anything else of InkPDF is imported.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path


class NoRealQt:
    """Fail if anything reaches for the desktop toolkit, which phones lack."""

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "PyQt6":
            raise ImportError(f"{name} is not available on Android")
        return None


sys.meta_path.insert(0, NoRealQt())
from inkipdf.mobile import api  # noqa: E402


class Phone:
    """Records events and answers dialogs, like the Kotlin side."""

    def __init__(self, folder: Path) -> None:
        self.events: list[dict] = []
        self.blobs: list[bytes | None] = []
        self.replies: dict[str, object] = {}
        self.edits = 0
        self.new = threading.Condition()
        api.start(self, str(folder / "files"), str(folder / "cache"))
        self.wait("hello")

    def onEvent(self, text: str, blob: bytes | None) -> None:  # noqa: N802
        event = json.loads(text)
        with self.new:
            self.events.append(event)
            self.blobs.append(blob)
            self.new.notify_all()
        if event["type"] == "ask":
            answer = self.replies.get(event["kind"])
            if callable(answer):
                answer = answer(event)
            self.send("reply", id=event["id"], value=answer)

    def send(self, type: str, **data) -> int:
        """Returns where in ``events`` the reaction will start."""
        mark = len(self.events)
        api.send(json.dumps({"type": type, **data}))
        return mark

    def wait(self, type: str, since: int = 0, timeout: float = 15.0, **match) -> dict:
        end = time.monotonic() + timeout
        with self.new:
            while True:
                for event in self.events[since:]:
                    if event["type"] == type and all(event.get(k) == v for k, v in match.items()):
                        return event
                left = end - time.monotonic()
                if left <= 0:
                    seen = [json.dumps(e)[:160] for e in self.events[since:]][-12:]
                    raise AssertionError(f"no {type} {match}; last events:\n" + "\n".join(seen))
                self.new.wait(left)

    def settle(self, quiet: float = 0.35) -> None:
        """Wait until nothing but the caret blink has happened for a moment."""
        def busy() -> int:
            return sum(1 for e in list(self.events)
                       if not (e["type"] == "page" and set(e) <= {"type", "doc", "page", "caret"}))
        count, since = busy(), time.monotonic()
        end = since + 15.0
        while time.monotonic() - since < quiet:
            assert time.monotonic() < end, f"never settled: {self.events[-3:]}"
            time.sleep(0.03)
            if busy() != count:
                count, since = busy(), time.monotonic()

    def last(self, type: str) -> dict:
        return next(e for e in reversed(self.events) if e["type"] == type)

    # -- gestures --------------------------------------------------------
    def open(self, path: Path) -> str:
        mark = self.send("open", path=str(path))
        doc = self.wait("status", mark, open=True)["doc"]
        self.wait("view", mark, do="pages")
        self.send("moved", doc=doc, page=0, zoom=1.0, fit="width", visible=[0])
        self.settle()
        return doc

    def tap(self, page: int, x: float, y: float) -> None:
        self.send("pointer", phase="down", page=page, x=x, y=y)
        self.send("pointer", phase="up", page=page, x=x, y=y, tap=True)
        self.settle()

    def drag(self, page: int, *points: tuple[float, float]) -> None:
        self.send("pointer", phase="down", page=page, x=points[0][0], y=points[0][1])
        for x, y in points[1:]:
            self.send("pointer", phase="move", page=page, x=x, y=y)
        self.send("pointer", phase="up", page=page, x=points[-1][0], y=points[-1][1])
        self.settle()

    def command(self, name: str, value=None) -> int:
        mark = self.send("command", name=name, value=value)
        self.settle()
        return mark

    def edit(self, start: int, end: int, text: str = "") -> dict:
        """Replace part of the open text; returns the state that includes it."""
        self.edits += 1
        mark = self.send("edit", seq=self.edits, start=start, end=end, text=text)
        return self.wait("typing", mark, seq=self.edits)

    def type(self, text: str) -> None:
        """Letter by letter, as the keyboard does."""
        for char in text:
            at = self.last("typing")["to"]
            self.edit(at, at, char)
        self.settle()

    def save(self) -> None:
        self.wait("saved", self.send("command", name="save"))
        self.settle()

    def ops(self) -> list[dict]:
        return [op.to_dict() for op in api._main.current.undo.ops]

    def answers(self) -> list:
        return [[[ln["text"], round(ln["x"], 1), round(ln["y"], 1)] for ln in op.data["lines"]]
                for op in api._main.current.active_write_ops()]

    def failed(self) -> list[str]:
        return [e["text"] for e in self.events if e["type"] == "flash"
                and ("went wrong" in e["text"] or "failed:" in e["text"])]


# -- scenarios -----------------------------------------------------------
def scenario_same_as_desktop(phone: Phone, pdf: Path) -> object:
    """The same steps as ``desktop_steps`` in test_mobile.py; prints the result."""
    phone.open(pdf)
    phone.command("tool", "write")
    phone.tap(0, 62, 115)
    phone.type("Particles have more energy so they collide more often and a greater share "
               "of collisions reach the activation energy, which raises the rate")
    phone.send("key", key="Escape")
    phone.settle()
    phone.tap(0, 300, 325)
    phone.type("Fuel and\nsolvent")
    phone.send("key", key="Escape")
    phone.settle()
    phone.tap(0, 90, 600)
    phone.type("free text")
    phone.send("key", key="Escape")
    phone.settle()
    first = phone.answers()
    phone.command("tool", "select")
    phone.tap(0, 110, 598)
    phone.command("align", "center")
    phone.command("size", 20)
    phone.command("bold")
    phone.command("case", "upper")
    phone.settle()
    styled = [{k: op["data"].get(k) for k in ("bold", "align", "source_text", "color")}
              for op in phone.ops()[-1:]]
    phone.command("undo")
    phone.command("undo")
    undone = phone.answers()
    phone.command("redo")
    return {"first": first, "styled": styled, "undone": undone, "redone": phone.answers()}


def scenario_marks_and_undo(phone: Phone, pdf: Path) -> object:
    phone.open(pdf)
    phone.command("tool", "highlight")
    phone.drag(0, (62, 67), (120, 67), (200, 67))
    mark = phone.ops()[-1]
    assert mark["data"]["subtype"] == "Highlight" and len(mark["data"]["quads"]) >= 3
    phone.command("tool", "draw")
    phone.drag(0, *[(100 + i * 5, 500 + (i % 3) * 6) for i in range(20)])
    phone.command("tool", "arrow")
    phone.drag(0, (100, 700), (180, 720), (250, 740))
    assert [op["data"]["subtype"] for op in phone.ops()] == ["Highlight", "Ink", "Line"]
    phone.command("tool", "note")
    phone.replies = {"text": "remember units"}
    phone.tap(0, 400, 600)
    assert phone.ops()[-1]["data"]["content"] == "remember units"
    phone.command("tool", "eraser")
    phone.drag(0, (100, 503), (150, 506))
    assert phone.ops()[-1]["kind"] == "delete_annot"
    phone.command("undo")
    phone.command("save")
    import pymupdf
    page = pymupdf.open(pdf)[0]
    # Saving flattens marks into the page, so compare pixels with a blank area.
    def ink(x0, y0, x1, y1):
        pix = page.get_pixmap(clip=(x0, y0, x1, y1))
        return any(b != 255 for b in pix.samples)
    assert ink(100, 495, 200, 515) and ink(100, 695, 255, 745) and not ink(300, 760, 500, 800)
    return "ok"


def scenario_pages(phone: Phone, pdf: Path) -> object:
    phone.open(pdf)
    phone.command("tool", "write")
    phone.tap(0, 62, 115)
    phone.type("stays put")
    phone.send("key", key="Escape")
    phone.settle()
    phone.replies = {
        "text": "Start here", "confirm": True,
        "insert_page": lambda ask: {
            "at": 0, "count": 2, "width": 595.0, "height": 842.0, "defaults": {},
            "grid": {"pattern": "lined", "spacing_mm": 8.0, "margin_mm": 15.0,
                     "color": [150, 170, 200], "line_width": 0.5, "header": False,
                     "title": "", "name_date": False}},
    }
    phone.send("panel", what="bookmark_add")
    phone.settle()
    phone.command("insert_page")
    assert phone.last("status")["pages"] == 4, phone.last("status")
    rows = next(e for e in reversed(phone.events) if e.get("what") == "bookmarks")["rows"]
    assert rows == [{"page": 2, "title": "Start here"}]
    phone.send("panel", what="delete_pages", value=[0, 1])
    phone.settle()
    assert phone.last("status")["pages"] == 2
    phone.command("undo")
    phone.command("undo")
    phone.settle()
    phone.command("save")
    import pymupdf
    saved = pymupdf.open(pdf)
    assert saved.page_count == 2 and "stays put" in saved[0].get_text()
    return "ok"


def scenario_edit_and_reopen(phone: Phone, pdf: Path) -> object:
    phone.open(pdf)
    phone.command("tool", "edit")
    phone.send("pointer", phase="double", page=0, x=100, y=67)
    phone.wait("typing", active=True)
    text = phone.last("typing")["text"]
    assert text == "1 (a) Explain why the rate increases."
    phone.edit(len(text) - 10, len(text) - 1, "falls")
    phone.send("key", key="Return")
    phone.settle()
    phone.command("tool", "write")
    phone.tap(0, 62, 115)
    phone.type("kept answer")
    phone.send("key", key="Escape")
    phone.settle()
    phone.save()
    import pymupdf
    saved = pymupdf.open(pdf)[0].get_text()
    assert "why the rate falls." in saved and "increases" not in saved, saved
    # Close and open again: the answer is still an answer, not baked-in text.
    doc = phone.last("status")["doc"]
    phone.send("tab", id=doc, close=True)
    phone.settle()
    phone.open(pdf)
    phone.command("tool", "write")
    mark = len(phone.events)
    phone.tap(0, 70, 115)
    assert phone.wait("typing", mark, active=True)["text"] == "kept answer"
    # A crash now must not lose the open sentence.
    phone.type(" unsaved")
    phone.send("pause")
    phone.settle()
    recovery = list((pdf.parent / "files").rglob("recovery.json"))
    assert recovery and "unsaved" in recovery[0].read_text()
    return "ok"


def scenario_keyboard(phone: Phone, pdf: Path) -> object:
    """Autocorrect, emoji, undo and refused text keep both sides in step."""
    phone.open(pdf)
    phone.command("tool", "write")
    phone.tap(0, 62, 115)
    phone.type("teh cat")
    now = phone.edit(0, 3, "the")
    assert (now["text"], now["from"], now["to"]) == ("the cat", 3, 3)
    now = phone.edit(7, 7, " \U0001f642")          # one character, two units
    assert (now["text"], now["to"]) == ("the cat \U0001f642", 10)
    now = phone.edit(10, 10, " ok")
    assert (now["text"], now["to"]) == ("the cat \U0001f642 ok", 13)
    for expected in ("the cat \U0001f642 o", "the cat \U0001f642 "):
        now = phone.edit(now["to"] - 1, now["to"])
        assert now["text"] == expected, now
    phone.command("undo")
    assert phone.last("typing")["text"] == "the cat \U0001f642 ok"
    phone.edits += 1
    mark = phone.send("caret", seq=phone.edits, start=4, end=7)
    now = phone.wait("typing", mark, seq=phone.edits)
    assert (now["from"], now["to"]) == (4, 7)
    assert phone.edit(4, 7, "dog")["text"] == "the dog \U0001f642 ok"
    # Text that would run off the page is refused, and the answer says so.
    phone.send("key", key="Escape")
    phone.settle()
    phone.tap(0, 90, 815)
    phone.type("a")
    now = phone.edit(1, 1, "\nb\nc\nd\ne\nf")
    assert now["text"] != "a\nb\nc\nd\ne\nf", now
    return "ok"


def scenario_fingers(phone: Phone, pdf: Path) -> object:
    """What only fingers do: pinch while drawing, hold to move or select."""
    phone.open(pdf)
    for tool in ("draw", "highlight", "rect", "snapshot"):
        phone.command("tool", tool)
        phone.send("pointer", phase="down", page=0, x=100, y=67)
        for x in (110, 130, 150):
            phone.send("pointer", phase="move", page=0, x=x, y=67)
        phone.send("pointer", phase="cancel", page=0, x=150, y=67)
        phone.send("pointer", phase="move", page=0, x=180, y=67)
        phone.settle()
        assert phone.ops() == [] and phone.last("status")["tool"] == tool, tool
        assert not phone.last("status")["selection"], tool
    phone.command("tool", "rect")
    phone.drag(0, (100, 700), (180, 740))
    before = phone.ops()[-1]["data"]["rect"]
    phone.command("tool", "select")
    phone.send("pointer", phase="down", page=0, x=100, y=720, held=True)
    phone.send("pointer", phase="move", page=0, x=150, y=690)
    phone.send("pointer", phase="up", page=0, x=150, y=690)
    phone.settle()
    after = next(iter(api._main.current._active_annotation_map().values()))["data"]["rect"]
    assert abs(after[0] - before[0] - 50) < 1 and abs(after[1] - before[1] + 30) < 1, (before, after)
    # Selected PDF text arrives where the screen looks for it, with a menu.
    mark = len(phone.events)
    phone.send("pointer", phase="down", page=0, x=100, y=67, held=True)
    phone.send("pointer", phase="up", page=0, x=100, y=67)
    phone.settle()
    assert any(e["type"] == "page" and e.get("selected") for e in phone.events[mark:])
    phone.send("pointer", phase="menu", page=0, x=100, y=67)
    menu = phone.wait("ask", mark, kind="menu")
    assert any("opy" in item.get("text", "") for item in menu["items"]), menu
    hints = [e["text"] for e in phone.events if e["type"] == "flash"]
    assert not [h for h in hints if any(w in h for w in ("mouse", "Esc", "lick", "Ctrl"))], hints
    return "ok"


def scenario_not_a_pdf(phone: Phone, pdf: Path) -> object:
    """A picture named .pdf used to end the app at the first edit."""
    import pymupdf
    picture = pymupdf.open(pdf)[0].get_pixmap().tobytes("png")
    for content in (picture, b"nothing of the kind", b""):
        pdf.write_bytes(content)
        mark = phone.send("open", path=str(pdf))
        assert "Not a readable PDF" in phone.wait("notice", mark)["text"]
        phone.settle()
        assert phone.last("tabs")["rows"] == []
    return "ok"


def scenario_redo_typing(phone: Phone, pdf: Path) -> object:
    """Undo inside the open answer can be taken back with the Redo button."""
    phone.open(pdf)
    phone.command("tool", "write")
    phone.tap(0, 75, 160)
    phone.type("hello")
    assert not phone.last("status")["redo"]
    phone.command("undo")
    assert phone.last("status")["redo"]
    phone.command("redo")
    assert phone.last("typing")["text"] == "hello"
    return "ok"


def main() -> None:
    name, pdf = sys.argv[1], Path(sys.argv[2])
    phone = Phone(pdf.parent)
    result = globals()[f"scenario_{name}"](phone, pdf)
    assert not phone.failed(), phone.failed()
    print("RESULT " + json.dumps(result))


if __name__ == "__main__":
    main()
