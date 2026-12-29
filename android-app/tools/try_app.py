"""Try the built app on a phone or emulator: open a PDF, write and draw on it, save.

    python android-app/tools/try_app.py <apk> <output folder>

Presses the buttons by their labels, keeps a screenshot of every step and
finally looks for the words and the stroke in the PDF on the phone. Needs adb and
PyMuPDF. The PDF is the app's own private copy; no other files are touched.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pymupdf

APP = "com.inkpdf.android"
SAMPLE = Path(__file__).resolve().parents[2] / "tests/samples/a_dotted_text.pdf"
WORDS = "Hello phone"

apk, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
shots = 0


def adb(*args: str, data: bytes | None = None, check: bool = True) -> bytes:
    done = subprocess.run(["adb", *args], input=data, capture_output=True, timeout=300)
    if check and done.returncode:
        raise RuntimeError(f"adb {' '.join(args)}: {(done.stdout + done.stderr).decode(errors='replace')}")
    return done.stdout


def shell(command: str) -> str:
    return adb("shell", command).decode(errors="replace")


def shot(name: str) -> None:
    global shots
    shots += 1
    (out / f"{shots:02d}-{name}.png").write_bytes(adb("exec-out", "screencap", "-p"))
    print(f"  screenshot {name}", flush=True)


def screen() -> list[dict[str, str]]:
    adb("shell", "uiautomator dump /sdcard/window.xml", check=False)
    try:
        root = ElementTree.fromstring(adb("exec-out", "cat", "/sdcard/window.xml", check=False))
    except ElementTree.ParseError:
        return []
    return [node.attrib for node in root.iter("node")]


def running() -> bool:
    return bool(adb("shell", f"pidof {APP}", check=False).strip())


def dismiss_complaint(nodes: list[dict[str, str]]) -> None:
    """Android's own apps are slow on the virtual phone; its message covers ours."""
    title = next((node["text"] for node in nodes if node.get("text", "").endswith("isn't responding")), None)
    if title is None:
        return
    if title.startswith("InkPDF"):
        raise RuntimeError(title)
    print(f"dismiss: {title}", flush=True)
    for node in nodes:
        if node.get("text") == "Wait":
            tap(*middle(node))
            time.sleep(2)


def middle(node: dict[str, str]) -> tuple[int, int]:
    left, top, right, bottom = map(int, re.findall(r"\d+", node["bounds"]))
    return (left + right) // 2, (top + bottom) // 2


def wait_for(label: str, seconds: float) -> dict[str, str]:
    """The enabled button or text with this label, once it is on the screen."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        nodes = screen()
        dismiss_complaint(nodes)
        for node in nodes:
            if label in (node.get("content-desc"), node.get("text")) and node.get("enabled") == "true":
                return node
        if not running():
            raise RuntimeError(f"The app stopped while waiting for {label!r}")
        time.sleep(1)
    raise RuntimeError(f"{label!r} did not appear within {seconds:.0f} s")


def tap(x: int, y: int) -> None:
    shell(f"input tap {x} {y}")


def press(label: str, seconds: float = 30) -> None:
    node = wait_for(label, seconds)
    print(f"press {label}", flush=True)
    tap(*middle(node))
    time.sleep(2)


def pick(label: str) -> None:
    """Presses a menu entry, scrolling down to it first if needed."""
    width, height = size()
    for _ in range(6):
        if any(label == node.get("text") for node in screen()):
            break
        shell(f"input swipe {width // 2} {height * 8 // 10} {width // 2} {height * 5 // 10} 800")
        time.sleep(2)
    press(label)


def size() -> tuple[int, int]:
    width, height = map(int, re.findall(r"\d+", shell("wm size"))[-2:])
    return width, height


def back() -> None:
    shell("input keyevent BACK")
    time.sleep(2)


def try_app() -> None:
    print(shell("getprop ro.product.cpu.abilist").strip(), flush=True)
    adb("install", "-r", str(apk))
    inside = f"/data/data/{APP}/files/try"
    shell(f"run-as {APP} mkdir -p {inside}")
    adb("push", str(SAMPLE), "/data/local/tmp/try.pdf")
    shell(f"cat /data/local/tmp/try.pdf | run-as {APP} sh -c 'cat > {inside}/try.pdf'")
    adb("logcat", "-c")

    began = time.monotonic()
    shell(f"am start -W -a android.intent.action.VIEW -t application/pdf "
          f"-d file://{inside}/try.pdf -n {APP}/.MainActivity")
    time.sleep(3)
    shot("starting")
    wait_for("Save", 240)
    print(f"open after {time.monotonic() - began:.0f} s", flush=True)
    time.sleep(10)
    shot("opened")

    press("Write")
    width, height = size()
    tap(width // 2, height // 2)
    time.sleep(4)
    shot("keyboard")
    shell("input text '" + WORDS.replace(" ", "%s") + "'")
    time.sleep(5)
    shot("written")
    press("Save")
    time.sleep(8)
    shot("saved")

    press("Sidebar")
    shot("sidebar")
    back()                                  # closes the panel, not the keyboard
    shot("sidebar-closed")
    press("Menu")
    shot("menu")
    pick("View")
    pick("Theme")
    shot("theme")
    pick("Dark Mocha")
    shot("dark")
    press("Menu")
    pick("Help")
    pick("Settings…")
    shot("settings")
    back()

    press("Draw")
    x, y = width // 3, height // 2
    shell(f"input swipe {x} {y} {x * 2} {y + height // 12} 600")
    time.sleep(4)
    shot("drawn")
    press("Save")
    time.sleep(8)

    saved = out / "saved.pdf"
    saved.write_bytes(adb("exec-out", "run-as", APP, "cat", f"{inside}/try.pdf"))
    with pymupdf.open(saved) as pdf:
        text = " ".join(" ".join(page.get_text().split()) for page in pdf)
        # Saving bakes the pen into the page, as on the desktop; the sample has no lines.
        strokes = sum(len(page.get_drawings()) for page in pdf)
    if WORDS not in text:
        raise RuntimeError(f"{WORDS!r} is not in the saved PDF")
    if not strokes:
        raise RuntimeError("The pen stroke is not in the saved PDF")
    print("The written words and the pen stroke are in the saved PDF.", flush=True)


try:
    try_app()
    failed = None
except Exception as problem:  # noqa: BLE001 - the pictures and the log are wanted either way
    failed = str(problem)
    shot("failed")
log = adb("logcat", "-d", check=False).decode(errors="replace")
(out / "logcat.txt").write_text(log)
trouble = [line for line in log.splitlines()
           if re.search(r"FATAL EXCEPTION| E InkPDF|python\.stderr|E AndroidRuntime|Fatal signal|ANR in " + APP, line)]
print("\n".join(trouble[:80]))
if failed or trouble:
    sys.exit(f"FAILED: {failed or 'see the errors above'}")
