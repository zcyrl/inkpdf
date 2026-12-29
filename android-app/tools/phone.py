"""Presses the app's buttons on a phone or emulator through adb.

Buttons are found by their labels, places on a PDF page by its own points, so
the checks in try_app.py do not depend on the size of the screen.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import traceback
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from typing import Callable

import pymupdf

APP = "com.inkpdf.android"
INSIDE = f"/data/data/{APP}/files/try"
TROUBLE = re.compile(r"FATAL EXCEPTION| E InkPDF|python\.stderr|E AndroidRuntime|Fatal signal|ANR in " + APP)
Node = dict[str, str]
# Bars that scroll sideways when the screen is too narrow for them.
ROWS = (
    ("Menu", "Sidebar", "Undo", "Redo", "Open", "Save", "Find", "Exam timer", "Open the mark scheme side by side",
     "Show or hide my written answers", "Command palette", "Colour theme", "Fullscreen", "Settings"),
    ("Scroll", "Select", "Highlight", "Draw", "Note", "Write", "Edit", "Eyedropper", "Eraser", "Shapes", "Stamp"),
    ("Smaller writing", "Writing size", "Larger writing", "Bold", "Italic", "Underline", "Strikeout", "Blue ink",
     "Black ink", "Red ink", "Text background", "Handwriting style", "Alignment", "Line spacing", "Bulleted list",
     "Numbered list", "Change case", "Clear formatting", "Insert symbol or date"),
)


def adb(*args: str, data: bytes | None = None, check: bool = True, timeout: float = 300) -> bytes:
    done = subprocess.run(["adb", *args], input=data, capture_output=True, timeout=timeout)
    if check and done.returncode:
        raise RuntimeError(f"adb {' '.join(args)}: {(done.stdout + done.stderr).decode(errors='replace')}")
    return done.stdout


def shell(command: str, check: bool = True) -> str:
    return adb("shell", command, check=check).decode(errors="replace")


class Phone:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.shots = 0
        self.failures: list[str] = []
        self.recover: Callable[[], None] = lambda: None    # what the next check expects
        out.mkdir(parents=True, exist_ok=True)

    # -- what is on the screen -------------------------------------------
    def shot(self, name: str) -> None:
        self.shots += 1
        try:
            picture = pymupdf.Pixmap(adb("exec-out", "screencap", "-p", check=False))
        except Exception:  # noqa: BLE001 - the screen may be off
            return
        width = 540                 # small files, still readable
        small = pymupdf.Pixmap(picture, width, round(picture.height * width / picture.width))
        small = pymupdf.Pixmap(small, 0) if small.alpha else small
        small.save(self.out / f"{self.shots:03d}-{name}.jpg", jpg_quality=70)

    def size(self) -> tuple[int, int]:
        width, height = map(int, re.findall(r"\d+", shell("wm size"))[-2:])
        if re.search(r"rotation=(1|3)|ROTATION_(90|270)", shell("dumpsys window displays | grep -i mCurrentRotation", check=False)):
            return height, width
        return width, height

    def density(self) -> float:
        return int(re.findall(r"\d+", shell("wm density"))[-1]) / 160

    def nodes(self) -> list[Node]:
        said = ""
        for _ in range(4):
            # Without rm a dump that failed would leave the previous screen.
            said = shell("rm -f /sdcard/window.xml; uiautomator dump /sdcard/window.xml 2>&1", check=False)
            try:
                root = ElementTree.fromstring(adb("exec-out", "cat", "/sdcard/window.xml", check=False))
            except ElementTree.ParseError:
                time.sleep(1)
                continue
            found = [dict(node.attrib) for node in root.iter("node")]
            if not self._dismiss_complaint(found):
                return found
        print(f"    could not read the screen: {said.strip()[:120]}", flush=True)
        return []

    def _dismiss_complaint(self, nodes: list[Node]) -> bool:
        """Android's own apps are slow on a virtual phone; its message covers ours."""
        title = next((n["text"] for n in nodes if n.get("text", "").endswith("isn't responding")), None)
        if title is None:
            return False
        if title.startswith("InkPDF"):
            raise RuntimeError(title)
        print(f"    dismiss: {title}", flush=True)
        for node in nodes:
            if node.get("text") == "Wait":
                self.tap(*middle(node))
                time.sleep(2)
        return True

    def texts(self) -> list[str]:
        return [t for n in self.nodes() for t in (n.get("text"), n.get("content-desc")) if t]

    def find(self, label: str | re.Pattern[str], nodes: list[Node] | None = None) -> Node | None:
        """The last enabled thing with this label: what opened last lies on top."""
        nodes = self.nodes() if nodes is None else nodes
        width = max((bounds(n)[2] for n in nodes), default=0)
        height = max((bounds(n)[3] for n in nodes), default=0)
        for node in reversed(nodes):
            for text in (node.get("content-desc"), node.get("text")):
                if not text or not (label == text if isinstance(label, str) else label.search(text)):
                    continue
                left, top, right, bottom = bounds(node)
                if node.get("enabled") == "true" and right - left > 8 and bottom - top > 8 \
                        and 0 <= (left + right) // 2 < width and 0 <= (top + bottom) // 2 < height:
                    return node
        return None

    def running(self) -> bool:
        return bool(adb("shell", f"pidof {APP}", check=False).strip())

    def in_front(self) -> str:
        return shell("dumpsys activity activities | grep -E 'ResumedActivity' | head -3", check=False)

    # -- waiting and pressing --------------------------------------------
    def wait(self, label: str | re.Pattern[str], seconds: float = 25, ours: bool = True) -> Node:
        end = time.monotonic() + seconds
        while True:
            node = self.find(label)
            if node is not None:
                return node
            if ours and not self.running():
                raise RuntimeError(f"The app stopped while waiting for {label!r}")
            if time.monotonic() > end:
                raise RuntimeError(f"{label!r} did not appear within {seconds:.0f} s")
            time.sleep(0.5)

    def gone(self, label: str | re.Pattern[str], seconds: float = 10) -> None:
        end = time.monotonic() + seconds
        while self.find(label) is not None:
            if time.monotonic() > end:
                raise RuntimeError(f"{label!r} is still there")
            time.sleep(0.5)

    def tap(self, x: float, y: float) -> None:
        shell(f"input tap {int(x)} {int(y)}")

    def press(self, label: str | re.Pattern[str], seconds: float = 25, pause: float = 1.2,
              ours: bool = True) -> None:
        if isinstance(label, str) and ours:
            self.reveal(label)
        self.tap(*middle(self.wait(label, seconds, ours)))
        time.sleep(pause)

    def hold(self, label: str) -> None:
        x, y = middle(self.wait(label))
        shell(f"input swipe {x} {y} {x} {y} 900")
        time.sleep(1.2)

    def swipe(self, x0: float, y0: float, x1: float, y1: float, ms: int = 500) -> None:
        shell(f"input swipe {int(x0)} {int(y0)} {int(x1)} {int(y1)} {ms}")

    def reveal(self, label: str) -> None:
        """Scrolls a bar sideways until this button of it can be pressed."""
        nodes = self.nodes()
        row = next((row for row in ROWS if label in row), None)
        if row is None or self.find(label, nodes) is not None:
            return
        beside = next((n for n in nodes if n.get("content-desc") in row), None)
        if beside is None:
            return
        width, _ = self.size()
        _, y = middle(beside)
        for a, b in ((0.85, 0.25),) * 4 + ((0.25, 0.85),) * 4:
            self.swipe(width * a, y, width * b, y, 500)
            time.sleep(0.8)
            if self.find(label) is not None:
                return

    def tool(self, label: str) -> None:
        """A button of the bars; the same word may stand on something lower down."""
        self.reveal(label)
        self.wait(label)
        found = [n for n in self.nodes() if n.get("content-desc") == label]
        self.tap(*middle(min(found, key=lambda n: bounds(n)[1])))
        time.sleep(1.2)

    def pick(self, *labels: str) -> None:
        """Presses entries of a menu, scrolling down to each if needed."""
        width, height = self.size()
        for label in labels:
            for _ in range(6):
                if self.find(label) is not None:
                    break
                self.swipe(width / 2, height * .8, width / 2, height * .5, 600)
                time.sleep(1)
            self.press(label)

    def command(self, title: str) -> None:
        """Runs a menu entry through the command palette."""
        self.press("Command palette")
        self.wait("Type a command, a page number, or a file name…")
        self.type(title)
        time.sleep(0.5)
        self.key("ENTER")
        time.sleep(1.5)

    def type(self, text: str) -> None:
        # Word by word: all at once comes faster than anybody types.
        for part in re.findall(r"\S+| +", text):
            if part.isspace():
                shell("; ".join(["input keyevent SPACE"] * len(part)))
            else:
                shell("input text " + re.sub(r"([\\\"'`$&|;<>()*?~#!\[\]{}])", r"\\\1", part))

    def tap_keys(self, text: str) -> None:
        """Types with a finger on Google's keyboard (upright, letters and spaces only)."""
        width, height = self.size()
        rows = (("qwertyuiop", 0.05, 0.727), ("asdfghjkl", 0.10, 0.787), ("zxcvbnm", 0.20, 0.846))
        taps = []
        for letter in text.lower():
            x, y = next(((left + 0.1 * row.index(letter), at) for row, left, at in rows if letter in row), (0.53, 0.907))
            taps.append(f"input tap {int(x * width)} {int(y * height)}")
        shell("; ".join(taps))

    def key(self, name: str) -> None:
        shell(f"input keyevent {name}")

    def back(self) -> None:
        self.key("BACK")
        time.sleep(1.2)

    def pinch(self, x: float, y: float, start: float, end: float, wait: float = 0.0) -> None:
        """Two real fingers, moving apart or together around a point."""
        adb("root")
        adb("wait-for-device")
        time.sleep(2)
        device, right, bottom = self._touchscreen()
        width, height = self.size()

        def finger(slot: int, at_x: float) -> list[tuple[int, int, int]]:
            return [(3, 47, slot), (3, 53, int(at_x / width * right)), (3, 54, int(y / height * bottom))]

        events = [*finger(0, x - start), (3, 57, 101), (1, 330, 1), (0, 0, 0)]
        steps = 14
        second = [*finger(1, x + start), (3, 57, 102), (0, 0, 0)]
        moves = []
        for i in range(1, steps + 1):
            spread = start + (end - start) * i / steps
            moves += [*finger(0, x - spread), *finger(1, x + spread), (0, 0, 0)]
        up = [(3, 47, 1), (3, 57, -1), (3, 47, 0), (3, 57, -1), (1, 330, 0), (0, 0, 0)]
        # The first finger may already draw a little before the second one lands.
        early = [*finger(0, x - start + 25), (0, 0, 0), *finger(0, x - start + 45), (0, 0, 0)] if wait else []

        def script(items: list[tuple[int, int, int]]) -> str:
            return "\n".join(f"sendevent {device} {t} {c} {v}" for t, c, v in items)

        adb("shell", script(events + early + second + moves + up))
        time.sleep(2)

    def _touchscreen(self) -> tuple[str, int, int]:
        """The device to write to and its largest x and y. Virtual phones have
        many; the one ending in 1 belongs to the main screen."""
        found = []
        for block in shell("getevent -pl").split("add device ")[1:]:
            limits = [re.search(rf"ABS_MT_POSITION_{axis}.*max (\d+)", block) for axis in "XY"]
            if limits[0] and limits[1]:
                name = re.search(r'name: +"([^"]*)"', block)
                found.append((not (name and re.search(r"(?<!\d)1$", name[1])), block.split(": ")[1].split()[0],
                              int(limits[0][1]), int(limits[1][1])))
        if not found:
            raise RuntimeError("no touch screen found")
        return min(found)[1:]

    # -- the page --------------------------------------------------------
    def page_box(self) -> tuple[float, float, float]:
        """Left and top of the page in pixels, and pixels per point (page width 595)."""
        picture = pymupdf.Pixmap(adb("exec-out", "screencap", "-p"))
        left = 8 * self.density()
        x = int(left + 6)
        white = 0
        for y in range(picture.height):
            white = white + 1 if picture.pixel(x, y)[:3] == (255, 255, 255) else 0
            if white == 90:
                return left, y - 89, (picture.width - 2 * left) / 595
        raise RuntimeError("no white page on the screen")

    def spot(self, x: float, y: float) -> tuple[float, float]:
        left, top, scale = self.page_box()
        return left + x * scale, top + y * scale

    def tap_page(self, x: float, y: float, twice: bool = False) -> None:
        at_x, at_y = map(int, self.spot(x, y))
        # In one command, or the second tap comes too late.
        shell(f"input tap {at_x} {at_y}" + (f" & sleep 0.12; input tap {at_x} {at_y}; wait" if twice else ""))
        time.sleep(1.5)

    def drag_page(self, x0: float, y0: float, x1: float, y1: float, ms: int = 700) -> None:
        a, b = self.spot(x0, y0), self.spot(x1, y1)
        self.swipe(*a, *b, ms)
        time.sleep(1.5)

    def hold_page(self, x: float, y: float) -> None:
        at = self.spot(x, y)
        self.swipe(*at, *at, 900)
        time.sleep(1.5)

    # -- documents -------------------------------------------------------
    def put(self, pdf: Path, name: str | None = None) -> str:
        """Copies a PDF into the app's private folder and returns its path there."""
        name = name or pdf.name
        adb("push", str(pdf), "/data/local/tmp/try.pdf")
        shell(f"run-as {APP} mkdir -p {INSIDE}")
        shell(f"cat /data/local/tmp/try.pdf | run-as {APP} sh -c 'cat > {INSIDE}/{name}'")
        return f"{INSIDE}/{name}"

    def view(self, path: str) -> None:
        shell(f"am start -W -a android.intent.action.VIEW -t application/pdf "
              f"-d file://{path} -n {APP}/.MainActivity")

    def open(self, pdf: Path, name: str | None = None, ready: bool = True) -> str:
        """Opens a PDF and returns its path on the phone."""
        path = self.put(pdf, name)
        began = time.monotonic()
        self.view(path)
        if ready:
            self.opened(recover=False)
            print(f"    open after {time.monotonic() - began:.0f} s", flush=True)
        return path

    def opened(self, seconds: float = 120, recover: bool = True) -> None:
        """Waits for a document; answers the question about unsaved work."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            nodes = self.nodes()
            if self.find("Recover edits", nodes) is not None:
                self.tap(*middle(self.wait("Yes" if recover else "No")))
            elif self.find(re.compile("^(Save|Find)$"), nodes) is not None:
                time.sleep(3)
                return
            time.sleep(1)
        raise RuntimeError(f"no document was open after {seconds:.0f} s")

    def launch(self) -> None:
        shell(f"am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER "
              f"-n {APP}/.MainActivity")

    def fresh(self) -> None:
        """Ends the app, so the next check starts without this one's documents."""
        shell(f"am force-stop {APP}")
        time.sleep(1)

    def inside(self, path: str) -> bytes:
        return adb("exec-out", "run-as", APP, "cat", path)

    def saved(self, path: str, seconds: float = 60) -> pymupdf.Document:
        """Saves and returns the document as it is on the phone."""
        def stamp() -> str:
            return shell(f"run-as {APP} stat -c %i:%Y {path}", check=False)

        before = stamp()
        self.press("Save")
        began = time.monotonic()
        while stamp() == before:
            if time.monotonic() - began > seconds:
                raise RuntimeError(f"nothing was saved within {seconds:.0f} s")
            time.sleep(0.5)
        if time.monotonic() - began > 5:
            print(f"    saving took {time.monotonic() - began:.0f} s", flush=True)
        time.sleep(1)
        return pymupdf.open(stream=self.inside(path), filetype="pdf")

    # -- running checks --------------------------------------------------
    def check(self, name: str, action: Callable[[], None]) -> bool:
        print(f"-- {name}", flush=True)
        began = time.monotonic()
        try:
            action()
            words = [t for t in self.texts() if re.search(r"went wrong|failed:", t)]
            if words:
                raise RuntimeError(words[0])
            if not self.running():
                raise RuntimeError("The app is not running any more")
        except Exception as problem:  # noqa: BLE001 - go on with the other checks
            line = traceback.extract_tb(problem.__traceback__)
            here = next((f.lineno for f in reversed(line) if f.filename.endswith("try_app.py")), 0)
            self.failures.append(f"{name}: {problem} (line {here})")
            print(f"   FAILED: {problem} (line {here})", flush=True)
            self.shot(f"FAILED-{name.replace(' ', '-')}")
            try:
                self.recover()
            except Exception as again:  # noqa: BLE001
                print(f"   and did not recover: {again}", flush=True)
            return False
        print(f"   ok, {time.monotonic() - began:.0f} s", flush=True)
        self.shot(name.replace(" ", "-"))
        return True

    def finish(self) -> None:
        log = adb("logcat", "-d", check=False).decode(errors="replace")
        lines = log.splitlines()
        trouble = [line for line in lines if TROUBLE.search(line)]
        ours = [line for line in lines if re.search(r"inkpdf|python|DEBUG|AndroidRuntime|lowmemory|Killing", line)]
        (self.out / "logcat.txt").write_text("\n".join([*ours[-4000:], "", *lines[-400:]]))
        print("\n".join(trouble[:80]))
        for failure in self.failures:
            print(f"FAILED {failure}")
        if self.failures or trouble:
            sys.exit(f"FAILED: {len(self.failures)} checks, {len(trouble)} lines of trouble in the log")
        print("All checks passed.")


def bounds(node: Node) -> tuple[int, int, int, int]:
    left, top, right, bottom = map(int, re.findall(r"-?\d+", node["bounds"]))
    return left, top, right, bottom


def middle(node: Node) -> tuple[int, int]:
    left, top, right, bottom = bounds(node)
    return (left + right) // 2, (top + bottom) // 2


def expect(true: object, message: str) -> None:
    if not true:
        raise RuntimeError(message)
