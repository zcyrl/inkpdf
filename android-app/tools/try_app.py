"""Tries the built app on a phone or emulator, the way a person would.

    python android-app/tools/try_app.py <apk> <output folder> [part ...]

Parts: basics, tools, writing, menus-1, menus-2, files, big, life. Without any,
only the basics run. Every check leaves a screenshot, and most of them look into
the saved PDF as well. Needs adb and PyMuPDF.

On a real phone only the parts basics, tools and writing are a good idea: the
others put files into Downloads and change the phone's settings for a while.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import pymupdf
from phone import APP, Phone, adb, bounds, expect, middle, shell

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tests/samples"
DOTTED = SAMPLES / "a_dotted_text.pdf"
MENUS = ROOT / "android-app/app/src/main/java/com/inkpdf/android/Menus.kt"

apk, out = Path(sys.argv[1]), Path(sys.argv[2])
parts = sys.argv[3:] or ["basics"]
phone = Phone(out)
made = out / "made"
made.mkdir(exist_ok=True)


def words(pdf: pymupdf.Document) -> str:
    return " ".join(" ".join(page.get_text().split()) for page in pdf).lower()


def ready(pdf: Path = DOTTED, name: str = "try.pdf") -> str:
    """A new document in an app that was just started."""
    phone.fresh()
    shell(f"run-as {APP} sh -c 'rm -rf {'/data/data/' + APP}/files/try'")
    return phone.open(pdf, name)


def undone(times: int) -> None:
    for _ in range(times):
        phone.press("Undo", pause=0.8)


# -- basics: open, write, look around, draw, save --------------------------
def basics() -> None:
    path = ready()

    def write() -> None:
        phone.tool("Write")
        phone.tap_page(250, 310)
        time.sleep(3)
        phone.type("Hello phone")
        time.sleep(3)
        expect("hello phone" in words(phone.saved(path)), "the words are not in the saved PDF")

    def panel() -> None:
        phone.press("Sidebar")
        phone.wait("Page 1")
        phone.back()
        phone.gone("Page 1")

    def theme() -> None:
        phone.press("Menu")
        phone.pick("View", "Theme", "Dark Mocha")

    def settings() -> None:
        phone.press("Menu")
        phone.pick("Help", "Settings…")
        phone.wait("InkPDF settings")
        phone.press("Done")

    def draw() -> None:
        phone.tool("Draw")
        phone.drag_page(200, 330, 400, 440)
        # Saving bakes the pen into the page, as on the desktop; the sample has no lines.
        expect(phone.saved(path)[0].get_drawings(), "the stroke is not in the saved PDF")

    phone.check("write", write)
    phone.check("panel", panel)
    phone.check("theme", theme)
    phone.check("settings", settings)
    phone.check("draw", draw)


# -- tools: every tool on the page -----------------------------------------
def notes() -> list[str]:
    """The kinds of marks in the side panel's list."""
    phone.press("Sidebar")
    phone.press("Notes")
    found = [t for t in phone.texts() if t.startswith("p. ")]
    phone.back()
    return found


def tools() -> None:
    path = ready()
    phone.recover = lambda: ready() and None

    def text_marks() -> None:
        phone.tool("Highlight")
        phone.drag_page(80, 60, 330, 60)
        for name in ("Underline tool", "Strikeout tool", "Squiggly tool"):
            phone.hold("Highlight")
            phone.press(name)
            phone.drag_page(80, 105, 380, 105)
        found = " ".join(notes())
        for kind in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
            expect(kind in found, f"no {kind} in {found!r}")

    def marker_color() -> None:
        phone.tool("Highlight")             # still marking: colours at once
        if phone.find("Pink highlight") is None:
            phone.tool("Highlight")
        phone.press("Pink highlight")

    def shapes() -> None:
        for number, name in enumerate(("Line", "Arrow", "Rectangle", "Ellipse")):
            phone.press("Shapes")
            phone.press(name)
            phone.drag_page(80 + 110 * number, 520, 160 + 110 * number, 580)
        found = notes()
        expect(sum("Line" in f for f in found) == 2, f"lines: {found}")
        expect(any("Rect" in f or "Square" in f for f in found), f"rectangle: {found}")
        expect(any("Ellipse" in f or "Circle" in f for f in found), f"ellipse: {found}")

    def move_shape() -> None:
        phone.tool("Select")
        x0, y0 = map(int, phone.spot(300, 550))
        x1, y1 = map(int, phone.spot(300, 650))
        if int(shell("getprop ro.build.version.sdk")) >= 30:
            shell(f"input motionevent DOWN {x0} {y0}; sleep 1; input motionevent MOVE {x0} {y0 + 60}; "
                  f"input motionevent MOVE {x1} {y1}; input motionevent UP {x1} {y1}")
            time.sleep(2)

    def note() -> None:
        phone.tool("Note")
        phone.tap_page(480, 250)
        phone.wait("Sticky note")
        phone.type("remember units")
        width, height = phone.size()
        phone.tap(width // 2, height * 0.12)            # beside the sheet: must not lose the text
        time.sleep(1)
        phone.press("OK")
        expect(any("remember units" in f for f in notes()), "the note is not in the list")
        phone.tool("Select")
        phone.tap_page(484, 254)
        phone.wait(re.compile("Note: remember units"), 5)

    def free_text() -> None:
        phone.press("Menu")
        phone.pick("Tools", "Free text…")
        phone.tap_page(80, 700)
        phone.wait("Free text")
        phone.type("typed box")
        phone.press("OK")
        expect(any("typed box" in f for f in notes()), "the free text is not in the list")

    def stamp() -> None:
        phone.press("Stamp")
        phone.press("Approved")
        phone.tap_page(400, 720)
        expect(any("Stamp" in f for f in notes()), "no stamp in the list")

    def eraser() -> None:
        phone.tool("Draw")
        phone.drag_page(80, 620, 200, 640)
        before = len(notes())
        phone.tool("Eraser")
        phone.drag_page(120, 600, 150, 660)
        expect(len(notes()) == before - 1, "the eraser did not erase one mark")
        phone.press("Undo")
        expect(len(notes()) == before, "undo did not bring the mark back")
        phone.press("Redo")
        expect(len(notes()) == before - 1, "redo did nothing")

    def pinch() -> None:
        phone.tool("Draw")
        before = len(notes())
        zoom = next(t for t in phone.texts() if re.fullmatch(r"\d+%", t))
        width, height = phone.size()
        phone.pinch(width / 2, height / 2, width * 0.12, width * 0.42)
        now = next(t for t in phone.texts() if re.fullmatch(r"\d+%", t))
        print(f"    zoom {zoom} -> {now}", flush=True)
        phone.shot("pinched")
        expect(int(now[:-1]) > int(zoom[:-1]) * 1.4, f"pinching changed the zoom from {zoom} to {now}")
        expect(len(notes()) == before, "pinching with the pen left a mark")
        phone.press("Menu")
        phone.pick("View", "Fit width")

    def deep_zoom() -> None:
        for _ in range(9):
            phone.press("Zoom in", pause=0.4)
        time.sleep(4)
        phone.shot("zoomed")
        phone.press("Menu")
        phone.pick("View", "Fit width")

    def pen_color() -> None:
        phone.tool("Select")                # Draw while drawing opens its menu
        phone.tool("Draw")
        phone.hold("Draw")
        phone.press("Custom pen color…")
        phone.wait("OK")
        phone.press("#c81e1e")
        phone.shot("colour")
        phone.press("OK")
        phone.hold("Draw")
        phone.pick("Bold (5.5 pt)")
        phone.drag_page(80, 760, 300, 780)

    def select_text() -> None:
        phone.tool("Select")
        phone.hold_page(150, 104)
        phone.shot("held")
        if phone.find("Copy") is None or phone.find("More…") is None:
            phone.back()
        phone.wait("Copy", 6)
        phone.press(re.compile("Mark or edit the selection|More…"))
        phone.wait("Search selection", 8)
        phone.shot("selection-menu")
        phone.press("Highlight")
        phone.press("Green")
        phone.shot("marked")

    def eyedropper() -> None:
        phone.tool("Eyedropper")
        phone.tap_page(120, 104)

    def snapshot() -> None:
        phone.command("Snapshot region")
        phone.drag_page(80, 40, 400, 200)

    def page_menu() -> None:
        phone.tool("Select")
        phone.hold_page(520, 480)
        phone.wait("Write here", 8)
        phone.back()

    def save_all() -> None:
        pdf = phone.saved(path if phone.failures == [] else f"/data/data/{APP}/files/try/try.pdf")
        expect(pdf.page_count == 1 and len(pdf[0].get_drawings()) > 3, "the marks are not in the saved PDF")
        pdf[0].get_pixmap(dpi=110).save(out / "saved-tools.png")

    for name, action in (("text marks", text_marks), ("marker colour", marker_color), ("shapes", shapes),
                         ("move a shape", move_shape), ("note", note), ("free text", free_text), ("stamp", stamp),
                         ("eraser and undo", eraser), ("pinch with the pen", pinch), ("deep zoom", deep_zoom),
                         ("pen colour", pen_color), ("select text", select_text), ("eyedropper", eyedropper),
                         ("snapshot", snapshot), ("page menu", page_menu), ("save everything", save_all)):
        phone.check(name, action)


# -- writing: the format bar, editing, the keyboard ------------------------
def writing() -> None:
    ready()
    path = f"/data/data/{APP}/files/try/try.pdf"
    phone.recover = lambda: ready() and None

    def begin(x: float, y: float, text: str) -> None:
        phone.tool("Write")
        phone.tap_page(x, y)
        time.sleep(2)
        phone.type(text)
        time.sleep(2)

    def wrap() -> None:
        begin(75, 160, "The page table maps each virtual page to a frame, so two programs can use the "
                       "same address without seeing each other")
        text = words(phone.saved(path))
        expect("the page table maps" in text and "seeing each other" in text, f"text: {text[-300:]}")

    def formats() -> None:
        for name in ("Bold", "Italic", "Underline", "Strikeout"):
            phone.press(name, pause=0.7)
        for name in ("Red ink", "Larger writing", "Bulleted list", "Numbered list", "Bulleted list"):
            phone.press(name)
        for button, entry in (("Text background", "Soft yellow"), ("Alignment", "Align Center"),
                              ("Line spacing", "1.5× spacing"), ("Change case", "UPPERCASE")):
            phone.press(button)
            phone.pick(entry)
        phone.shot("formatted")
        phone.press("Clear formatting")

    def font() -> None:
        phone.command("Handwriting style")
        phone.wait("Writing font")
        phone.press("Caveat")
        phone.shot("fonts")
        phone.back()

    def symbol() -> None:
        phone.press("Insert symbol or date")
        phone.pick("Math & Science", "≈")

    def finish_and_reopen() -> None:
        phone.tool("Select")
        phone.tap_page(120, 160)
        phone.wait("Larger", 6)
        phone.shot("answer-selected")
        phone.press("Larger")
        phone.press("Smaller")
        phone.press(re.compile("^Delete$"))
        time.sleep(1)
        phone.press("Undo")

    def drag_answer() -> None:
        begin(75, 700, "move me")
        phone.tool("Select")
        phone.tap_page(90, 697)
        phone.drag_page(90, 697, 200, 620)
        line = next((b for b in phone.saved(path)[0].get_text("dict")["blocks"] for ln in b.get("lines", ())
                     for s in ln["spans"] if "move me" in s["text"].lower()), None)
        expect(line is not None and line["bbox"][1] < 660, f"the answer did not move: {line and line['bbox']}")

    def edit_print() -> None:
        phone.tool("Edit")
        phone.tap_page(200, 104, twice=True)
        time.sleep(3)
        phone.key("MOVE_END")
        phone.type(" EDITED")
        time.sleep(1)
        phone.shot("editing")
        phone.key("ENTER")
        time.sleep(2)
        text = words(phone.saved(path))
        expect(re.search(r"explain how virtual[^.]*edited", text), f"the line was not changed: {text[:200]}")

    def undo_while_typing() -> None:
        begin(75, 740, "one two")
        undone(2)
        phone.press("Redo")

    def finger_typing() -> None:
        """Every letter has to arrive, however fast the thumbs are."""
        if int(shell("getprop ro.build.version.sdk")) < 35:
            return                  # the keys lie elsewhere on older keyboards
        text = "the quick brown fox jumps over the lazy dog while seven kind wizards make toxic brew"
        phone.tool("Write")
        phone.tap_page(75, 340)
        time.sleep(2)
        phone.tap_keys(text)
        time.sleep(3)
        phone.shot("typed-by-finger")
        found = words(phone.saved(path))
        expect(text in found, f"typed by finger: {found[-160:]!r}")

    def burst_typing() -> None:
        """The engine is still busy with the first letters when the last one comes."""
        text = "processes share the machine and the kernel decides who runs next while others wait"
        for y in (400, 460, 520):
            phone.tool("Write")
            phone.tap_page(75, y)
            time.sleep(2)
            phone.burst(text)
            time.sleep(3)
        phone.shot("burst")
        found = words(phone.saved(path, 120))
        expect(found.count(text) == 3, f"typed at once: {found[-400:]!r}")

    def keyboard_away() -> None:
        begin(75, 780, "low line")
        phone.shot("low-line")
        phone.back()
        phone.back()

    def find() -> None:
        phone.press("Find")
        phone.wait("Search in document")
        phone.type("virtual")
        time.sleep(3)
        phone.wait(re.compile(r"^1/\d+"), 10)
        phone.press("Next match")
        phone.shot("found")
        phone.press("Close search")
        phone.gone("Search in document")

    for name, action in (("long answer", wrap), ("format bar", formats), ("symbol", symbol), ("font", font),
                         ("answer chip", finish_and_reopen), ("drag an answer", drag_answer),
                         ("edit the print", edit_print), ("undo while typing", undo_while_typing), ("typing with a finger", finger_typing),
                         ("typing at once", burst_typing),
                         ("line behind the keyboard", keyboard_away), ("find", find)):
        phone.check(name, action)


# -- menus: every entry once -----------------------------------------------
# These leave the app, close it, or are tried elsewhere with a real result.
SKIP = {"Command palette…", "Open…", "Quit", "Close tab", "Next tab", "Previous tab", "Open another PDF…", "No recent files"}
CLOSERS = ("Got it", "Cancel", "No", "OK", "Done", "Close search")
NEEDS_BACK = {"Sidebar", "Fullscreen", "Presentation", "Keyboard shortcuts", "Handwriting style…", "About InkPDF"}


def menu_titles() -> list[str]:
    source = MENUS.read_text(encoding="utf-8")
    body = source[source.index("fun appMenu"):source.index("fun InkApp.step")]
    titles = re.findall(r'\b(?:run|mode|colors|Entry)\("([^"]+)"(?!, children)', body)
    titles += ["Light", "Nord", "Sepia Paper", "Light Mocha", "Highlight", "Eyedropper", "Arrow", "Scroll", "Select"]
    return [t for t in dict.fromkeys(titles) if t not in SKIP]


def menus(half: int) -> None:
    ready()
    phone.recover = lambda: ready() and None

    def run(title: str) -> None:
        phone.command(title.rstrip("…"))
        time.sleep(1)
        if APP not in phone.in_front():
            phone.shot(f"outside-{re.sub(r'[^a-zA-Z]+', '-', title)}")
            phone.back()
            time.sleep(1)
            if APP not in phone.in_front():
                phone.back()
            phone.opened(30)
            return
        words = [t for t in phone.texts() if re.search(r"went wrong|failed:", t)]
        expect(not words, words[0] if words else "")
        phone.shot(re.sub(r"[^a-zA-Z]+", "-", title))
        for _ in range(3):
            nodes = phone.nodes()
            closer = next((node for label in CLOSERS if (node := phone.find(label, nodes))), None)
            if closer is None:
                break
            phone.tap(*middle(closer))
            time.sleep(1.2)
        if title in NEEDS_BACK and phone.find(re.compile("^(Menu|Command palette)$")) is None or title == "Sidebar":
            phone.back()
        phone.reveal("Command palette")
        phone.wait("Command palette", 10)

    for title in menu_titles()[half::2]:
        phone.check(f"menu {re.sub(r'[^a-zA-Z0-9 ]+', '', title)}", lambda title=title: run(title))


# -- files: the way PDFs really come in and go out -------------------------
def picker(name: str) -> None:
    """Chooses a file in Android's own picker."""
    time.sleep(3)
    node = phone.find(name)
    if node is None:
        phone.press(re.compile("Show roots|Open navigation drawer"), ours=False)
        phone.press("Downloads", ours=False)
        time.sleep(2)
    # The list still moves while it loads, so the first tap may miss.
    for _ in range(4):
        if (node := phone.find(name)) is None:
            break
        phone.tap(*middle(node))
        time.sleep(4)
        if APP in phone.in_front():
            break
    phone.opened()


def files() -> None:
    outside = "/sdcard/Download/exam paper.pdf"
    shell("mkdir -p /sdcard/Download /sdcard/Documents/pages")
    adb("push", str(DOTTED), "/sdcard/Download/exam paper.pdf")
    adb("push", str(SAMPLES / "d_dark_notes.pdf"), "/sdcard/Download/mark scheme.pdf")
    for name in ("exam paper.pdf", "mark scheme.pdf"):
        shell(f"am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d 'file:///sdcard/Download/{name}'",
              check=False)
        shell(f"content call --uri content://media --method scan_file --arg '/sdcard/Download/{name}'", check=False)
    phone.fresh()
    phone.launch()

    def return_to_app() -> None:
        for _ in range(4):
            if APP in phone.in_front():
                return
            phone.back()

    phone.recover = return_to_app

    def there(path: str) -> pymupdf.Document:
        return pymupdf.open(stream=adb("exec-out", f"cat '{path}'"), filetype="pdf")

    def pick_one() -> None:
        phone.press(re.compile("^Open PDF…$"), 240)
        picker("exam paper.pdf")

    def write_back() -> None:
        phone.tool("Write")
        phone.tap_page(75, 160)
        time.sleep(2)
        phone.type("written through")
        time.sleep(2)
        phone.press("Save")
        end = time.monotonic() + 40
        while "written through" not in words(there(outside)):
            expect(time.monotonic() < end, "the original file did not change")
            time.sleep(1)
        phone.shot("saved-outside")

    def save_copy() -> None:
        phone.command("Save a copy")
        phone.press(re.compile("^save$", re.I), ours=False)
        time.sleep(8)
        listed = shell("ls /sdcard/Download /sdcard/Documents")
        expect("exam paper-copy" in listed, f"no copy in {listed!r}")

    def export_png() -> None:
        phone.command("Export pages as PNG")
        time.sleep(3)
        phone.shot("folder-picker")
        if phone.find("Documents") is None:
            phone.press(re.compile("Show roots|Open navigation drawer"), ours=False)
            phone.shot("folder-roots")
            device = phone.find(re.compile("Android SDK|sdk_g?phone|Pixel|Internal|storage", re.I))
            phone.tap(*middle(device)) if device is not None else phone.press("Downloads", ours=False)
            time.sleep(2)
        if phone.find("Documents") is not None:
            phone.press("Documents", ours=False)
            phone.press("pages", ours=False)
        # Android 10 only offers the Downloads folder and words it differently.
        phone.press(re.compile("use this folder|allow access to", re.I), ours=False)
        phone.press(re.compile("^allow$", re.I), ours=False)
        time.sleep(8)
        listed = shell("ls /sdcard/Documents/pages /sdcard/Download")
        expect(".png" in listed, f"no pictures: {listed!r}")

    def second() -> None:
        phone.press("Open")
        picker("mark scheme.pdf")
        phone.wait(re.compile("^Close .*"), 10)

    def split() -> None:
        phone.command("Open mark scheme side by side")
        time.sleep(1)
        phone.shot("split-choice")
        others = [n for n in phone.nodes() if (n.get("text") or "").endswith(".pdf") or "exam" in (n.get("text") or "")]
        expect(others, "nothing to choose from")
        phone.tap(*middle(others[-1]))
        time.sleep(6)
        phone.shot("split")
        width, height = phone.size()
        phone.swipe(width / 2, height * .85, width / 2, height * .65)
        time.sleep(1)
        phone.command("Open mark scheme side by side")

    def printing() -> None:
        phone.command("Print")
        time.sleep(8)
        expect("printspooler" in phone.in_front().lower() or "print" in " ".join(phone.texts()).lower(),
               f"no print dialog: {phone.in_front()}")
        phone.shot("print")
        phone.back()
        phone.opened(30)

    def close_and_return() -> None:
        """Closing without saving must not lose what was typed."""
        phone.press(re.compile("^(. )?exam paper"))
        phone.tool("Write")
        phone.tap_page(75, 740)
        time.sleep(2)
        phone.type("not saved yet")
        time.sleep(2)
        phone.back()
        phone.back()
        phone.tool("Select")
        while (node := phone.find(re.compile("^Close .+pdf|^Close (?!search)"))) is not None:
            phone.tap(*middle(node))
            time.sleep(2)
        phone.shot("welcome")
        phone.press(re.compile("exam paper"))
        time.sleep(3)
        phone.shot("asked")
        phone.opened()
        phone.shot("reopened")
        path = shell(f"run-as {APP} find files/docs -name '*.pdf'").splitlines()
        expect(len(path) >= 2, f"copies: {path}")

    def shared() -> None:
        """From another app that lets InkPDF only read."""
        rows = shell("content query --uri content://media/external/file --projection _id:_display_name", check=False)
        number = re.search(r"_id=(\d+), _display_name=mark scheme\.pdf", rows)
        expect(number, "the file is not in Android's list")
        uri = f"content://media/external/file/{number[1]}"
        phone.fresh()
        shell(f"am start -W -a android.intent.action.SEND -t application/pdf --grant-read-uri-permission "
              f"--eu android.intent.extra.STREAM {uri} -d {uri} -n {APP}/.MainActivity")
        phone.opened(recover=False)
        phone.tool("Draw")
        width, height = phone.size()
        phone.swipe(width * .3, height * .5, width * .6, height * .55)
        time.sleep(1)
        phone.press("Save")
        phone.wait(re.compile("did not let InkPDF"), 20)

    for name, action in (("pick a file", pick_one), ("save into the original", write_back), ("save a copy", save_copy),
                         ("export pictures", export_png), ("second file", second), ("side by side", split),
                         ("print", printing), ("close without saving", close_and_return), ("shared file", shared)):
        phone.check(name, action)


# -- big and awkward PDFs --------------------------------------------------
def make_book() -> Path:
    path = made / "book.pdf"
    pdf = pymupdf.open()
    toc = []
    line = "Processes share the machine and the kernel decides who runs next. "
    for number in range(800):
        page = pdf.new_page()
        if number % 20 == 0:
            toc.append([1, f"Chapter {number // 20 + 1}", number + 1])
        page.insert_text((72, 60), f"Page {number + 1} of a long book", fontsize=14)
        for row in range(38):
            page.insert_text((72, 90 + row * 18), f"{row + 1}. {line}", fontsize=10)
        if number == 641:
            page.insert_text((72, 790), "the needle is here", fontsize=10)
    pdf.set_toc(toc)
    pdf.save(path, garbage=1, deflate=True)
    return path


def make_scan() -> Path:
    """Photographed pages: one large picture each and no text."""
    path = made / "scan.pdf"
    pdf = pymupdf.open()
    source = pymupdf.open(DOTTED)
    for number in range(16):
        picture = source[0].get_pixmap(dpi=300)
        picture.set_rect(pymupdf.IRect(200, 2000, 1800, 2000 + 60 * (number + 1)), (90, 120, 150))
        page = pdf.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=picture.tobytes("jpeg", jpg_quality=92))
    pdf.save(path)
    return path


def make_locked() -> Path:
    path = made / "locked.pdf"
    pdf = pymupdf.open(DOTTED)
    pdf.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="open sesame", owner_pw="owner")
    return path


def make_form() -> Path:
    path = made / "form.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    for number, (name, kind) in enumerate((("Name", pymupdf.PDF_WIDGET_TYPE_TEXT),
                                           ("Agree", pymupdf.PDF_WIDGET_TYPE_CHECKBOX))):
        page.insert_text((72, 100 + 50 * number), name)
        widget = pymupdf.Widget()
        widget.field_name, widget.field_type = name, kind
        widget.rect = pymupdf.Rect(150, 85 + 50 * number, 350 if number == 0 else 170, 105 + 50 * number)
        page.add_widget(widget)
    pdf.save(path)
    return path


def make_poster() -> Path:
    path = made / "poster.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page(width=2384, height=3370)
    for number in range(400):
        page.draw_line((0, number * 8), (2384, 3370 - number * 8), color=(number / 400, 0.3, 0.6))
    pdf.new_page(width=200, height=120).insert_text((20, 60), "tiny page")
    pdf.save(path)
    return path


def memory() -> int:
    """Megabytes the app holds."""
    text = shell(f"dumpsys meminfo {APP}")
    return int(re.search(r"TOTAL(?: PSS)?:?\s+(\d+)", text)[1]) // 1024


def big() -> None:
    book, scan = make_book(), make_scan()
    width, height = phone.size()

    def open_book() -> None:
        phone.fresh()
        began = time.monotonic()
        phone.open(book)
        phone.wait(re.compile(r"/ 800$"), 60)
        print(f"    800 pages after {time.monotonic() - began:.0f} s, {memory()} MB", flush=True)

    def fling() -> None:
        for _ in range(12):
            phone.swipe(width / 2, height * .75, width / 2, height * .3, 120)
        time.sleep(4)
        phone.shot("flung")
        phone.press("Go to page")
        phone.wait("Go to page")
        phone.key("MOVE_END")
        for _ in range(4):
            phone.key("DEL")
        phone.type("700")
        phone.press("OK")
        phone.wait("700 / 800", 20)
        time.sleep(4)
        print(f"    {memory()} MB", flush=True)

    def thumbnails() -> None:
        phone.press("Sidebar")
        for _ in range(25):
            phone.swipe(width * .4, height * .8, width * .4, height * .25, 150)
        time.sleep(8)
        used = memory()
        print(f"    {used} MB", flush=True)
        phone.shot("thumbnails")
        phone.press("Outline")
        phone.wait("Chapter 1", 20)
        phone.press("Chapter 3")
        phone.wait("41 / 800", 15)
        expect(used < 1100, f"{used} MB")

    def search() -> None:
        phone.press("Find")
        phone.wait("Search in document")
        phone.type("needle")
        phone.wait("1/1", 90)
        time.sleep(3)
        phone.wait("642 / 800", 10) if phone.find("Go to page") is not None else None
        phone.shot("needle")
        phone.press("Close search")

    def write_and_save() -> None:
        phone.tool("Write")
        phone.press("Menu")
        phone.pick("View", "Fit width")
        phone.tap(width / 2, height * .45)
        time.sleep(3)
        phone.type("deep inside")
        time.sleep(2)
        saved = phone.saved(f"/data/data/{APP}/files/try/book.pdf")
        expect(saved.page_count == 800, f"{saved.page_count} pages")
        expect(any("deep inside" in saved[i].get_text().lower() for i in range(630, 650)), "the words are missing")

    def layouts() -> None:
        for name in ("Two pages", "Book view", "Single page", "Continuous"):
            phone.press("Menu")
            phone.pick("View", name)
            time.sleep(3)
            phone.shot(name.replace(" ", "-"))

    def scanned() -> None:
        phone.fresh()
        phone.open(scan)
        for _ in range(10):
            phone.swipe(width / 2, height * .75, width / 2, height * .3, 200)
            time.sleep(0.5)
        time.sleep(6)
        print(f"    {memory()} MB", flush=True)
        phone.shot("scan")

    def locked() -> None:
        phone.fresh()
        phone.open(make_locked(), ready=False)
        phone.wait("Password required", 120)
        phone.type("wrong")
        phone.press("OK")
        time.sleep(3)
        phone.shot("wrong-password")
        phone.wait("Password required", 15)
        phone.type("open sesame")
        phone.press("OK")
        phone.wait("1 / 1", 30)

    def broken() -> None:
        path = made / "broken.pdf"
        path.write_bytes(b"this is not a PDF at all")
        phone.fresh()
        phone.open(path, ready=False)
        time.sleep(25)
        phone.shot("broken")
        expect(phone.running(), "a broken file ended the app")

    def form() -> None:
        phone.fresh()
        path = phone.open(make_form())
        phone.command("Fill form fields")
        phone.wait("Fill form fields")
        phone.shot("form")
        phone.press("Agree")
        nodes = [n for n in phone.nodes() if n.get("class") == "android.widget.EditText"]
        expect(nodes, "no text field")
        phone.tap(*middle(nodes[-1]))
        time.sleep(1)
        phone.type("Ada")
        phone.press("OK")
        time.sleep(2)
        values = {w.field_name: w.field_value for w in phone.saved(path)[0].widgets()}
        expect(values.get("Name") == "Ada" and values.get("Agree") not in ("Off", False, None), f"{values}")

    def poster() -> None:
        phone.fresh()
        phone.open(make_poster())
        for _ in range(4):
            phone.press("Zoom in", pause=0.5)
        time.sleep(8)
        print(f"    {memory()} MB", flush=True)

    for name, action in (("open 800 pages", open_book), ("fling and jump", fling), ("thumbnails", thumbnails),
                         ("search", search), ("write on page 642", write_and_save), ("page layouts", layouts),
                         ("scanned pages", scanned), ("locked file", locked), ("broken file", broken),
                         ("form", form), ("poster", poster)):
        phone.check(name, action)


# -- life: turning, being ended, other screens -----------------------------
def life() -> None:
    ready()

    def turn(side: int) -> None:
        shell("settings put system accelerometer_rotation 0")
        shell(f"settings put system user_rotation {side}")
        time.sleep(5)

    def landscape() -> None:
        phone.tool("Write")
        phone.tap_page(75, 160)
        time.sleep(2)
        phone.type("before the turn")
        time.sleep(1)
        turn(1)
        phone.shot("landscape-typing")
        phone.type(" and after")
        time.sleep(2)
        phone.shot("landscape-typed")
        phone.back()
        phone.shot("landscape")
        turn(0)
        text = words(phone.saved(f"/data/data/{APP}/files/try/try.pdf"))
        expect("before the turn and after" in text, f"text: {text[-200:]}")

    def ended() -> None:
        """Android ends apps in the background; nothing may be lost."""
        phone.tool("Write")
        phone.tap_page(75, 740)
        time.sleep(2)
        phone.type("typed but not saved")
        time.sleep(2)
        phone.key("HOME")
        time.sleep(5)
        shell(f"am kill {APP}")
        time.sleep(3)
        expect(not phone.running(), "Android did not end the app, so this proves nothing")
        phone.launch()
        time.sleep(20)
        phone.shot("restarted")
        phone.opened()
        text = words(phone.saved(f"/data/data/{APP}/files/try/try.pdf"))
        expect("typed but not saved" in text, f"text: {text[-200:]}")

    def leave_and_return() -> None:
        phone.key("HOME")
        time.sleep(2)
        phone.launch()
        phone.wait("Save", 20)
        phone.tool("Select")
        phone.back()
        time.sleep(2)
        phone.launch()
        phone.wait("Save", 60)

    def large_letters() -> None:
        shell("settings put system font_scale 1.3")
        time.sleep(5)
        phone.tool("Write")
        phone.shot("large-letters")
        phone.press("Settings")
        phone.shot("large-letters-settings")
        phone.back()
        shell("settings put system font_scale 1.0")
        time.sleep(4)

    def small_phone() -> None:
        shell("wm size 720x1280")
        shell("wm density 320")
        time.sleep(6)
        phone.tool("Write")
        phone.shot("small")
        phone.press("Menu")
        phone.pick("View")
        phone.shot("small-menu")
        phone.back()
        phone.back()
        phone.command("Insert blank page")
        phone.shot("small-insert")
        phone.press("Cancel") if phone.find("Cancel") else phone.back()
        shell("wm size reset")
        shell("wm density reset")
        time.sleep(4)

    def tablet() -> None:
        shell("wm size 1600x2560")
        shell("wm density 280")
        time.sleep(6)
        phone.shot("tablet")
        shell("wm size reset")
        shell("wm density reset")
        time.sleep(4)
        phone.wait("Save", 30)

    def timer() -> None:
        phone.command("Exam timer")
        phone.press("Start")
        time.sleep(3)
        expect(any(re.fullmatch(r"10[45]:\d\d", t) and t != "105:00" for t in phone.texts()), "the clock stands still")
        phone.press("Pause")
        phone.press("✕")

    def insert_pages() -> None:
        phone.command("Insert blank page")
        phone.wait("Paper style")
        phone.press("OK")
        phone.wait(re.compile(r"/ 2$"), 20)
        phone.command("Delete current page")
        phone.press("Yes")
        phone.wait(re.compile(r"/ 1$"), 20)

    def bookmarks() -> None:
        phone.press("Sidebar")
        phone.press("Marks")
        phone.press("Add")
        phone.wait("Add bookmark")
        phone.type(" here")
        phone.press("OK")
        phone.wait("Remove bookmark", 10)
        phone.back()

    try:
        for name, action in (("landscape", landscape), ("ended in the background", ended),
                             ("leave and return", leave_and_return), ("large letters", large_letters),
                             ("small phone", small_phone), ("tablet", tablet), ("exam timer", timer),
                             ("insert and delete pages", insert_pages), ("bookmarks", bookmarks)):
            phone.check(name, action)
    finally:
        for command in ("wm size reset", "wm density reset", "settings put system font_scale 1.0",
                        "settings put system user_rotation 0"):
            shell(command, check=False)


PARTS = {"basics": basics, "tools": tools, "writing": writing, "menus-1": lambda: menus(0),
         "menus-2": lambda: menus(1), "files": files, "big": big, "life": life}

unknown = [name for name in parts if name not in PARTS]
if unknown:
    sys.exit(f"Unknown part {unknown[0]}; there are {', '.join(PARTS)}")
print(shell("getprop ro.product.cpu.abilist").strip(), "Android", shell("getprop ro.build.version.release").strip(),
      flush=True)
adb("install", "-r", str(apk))
adb("logcat", "-G", "16M", check=False)
# Android 16 explains its handwriting in the middle of the test.
shell("settings put secure stylus_handwriting_enabled 0", check=False)
adb("logcat", "-c", check=False)
for part in parts:
    phone.recover = lambda: None
    try:
        PARTS[part]()
    except Exception as problem:  # noqa: BLE001 - the log and pictures matter most now
        phone.failures.append(f"{part}: {problem}")
        phone.shot(f"FAILED-{part}")
phone.finish()
