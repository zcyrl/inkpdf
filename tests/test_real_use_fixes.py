"""Real-world regression tests covering rendering, navigation, annotations, writing and lifecycle fixes."""

from __future__ import annotations

import os
import time
import tomllib
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication

from inkipdf import fonts_ui, icons, pdf_ops
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.session.ops import annot_op, edit_op, write_op
from inkipdf.settings import Settings
from inkipdf.split_window import SideWindow
from inkipdf.tools.scroll import ScrollTool
from inkipdf.ui_theme import apply_theme, get_theme


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def _spin(qapp: QApplication, predicate, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    qapp.processEvents()
    return bool(predicate())


def _make_multipage_pdf(path: Path, pages: int = 12) -> Path:
    doc = pymupdf.open()
    for i in range(pages):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 60), f"Heading Page {i + 1}", fontsize=18)
        for r in range(20):
            p.insert_text((72, 110 + r * 32), f"Row {r + 1} on page {i + 1}: alpha beta gamma delta.", fontsize=11)
        p.insert_text((72, 780), f"BottomMarker_{i + 1} unique footer text", fontsize=12)
        p.draw_line((72, 740), (500, 740))
    doc.save(str(path))
    doc.close()
    return path


def test_no_pending_render_leak_and_deep_zoom_tile_and_thumb_size(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_multipage_pdf(tmp_path / "multi.pdf", pages=10)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1200, 800)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None
        assert _spin(qapp, lambda: tab.view.pages[0].image is not None)

        # Rapid zoom + scroll changes must never leak _pending entries
        for z in (1.5, 1.2, 1.8, 1.0):
            tab.view.set_zoom(z)
            qapp.processEvents()
        tab.view.go_to_page(3)
        tab.view.go_to_page(0)
        assert _spin(qapp, lambda: len(tab.view._pending) == 0 and tab.view.pages[0].image is not None)

        # Thumbnail must be rendered at thumbnail scale (~150px), not 595px full page
        assert _spin(qapp, lambda: tab.sidebar.thumb_list.item(0).icon().pixmap(600, 600).width() <= 320)
        thumb_w = tab.sidebar.thumb_list.item(0).icon().pixmap(600, 600).width()
        assert 100 <= thumb_w <= 320

        # Deep zoom (500%) produces a sharp clipped viewport tile
        tab.view.set_zoom(5.0)
        assert _spin(qapp, lambda: tab.view.pages[0].tile_image is not None)
        assert tab.view.pages[0].tile_rect is not None

        # Switching between already-loaded pages must not spam words/links jobs
        tab.view.set_zoom(1.0)
        tab.ensure_page_data(0)
        tab.ensure_page_data(1)
        assert _spin(qapp, lambda: 0 in tab.view.words and 1 in tab.view.words and 0 in tab.view.links and 1 in tab.view.links)
        counts: dict[str, int] = {}
        orig_submit = worker.submit
        def spy(kind: str, **kw):
            counts[kind] = counts.get(kind, 0) + 1
            return orig_submit(kind, **kw)
        worker.submit = spy  # type: ignore[assignment]
        for idx in (1, 0, 1, 0):
            tab.view.go_to_page(idx)
            qapp.processEvents()
        assert counts.get("words", 0) == 0
        assert counts.get("links", 0) == 0
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)


def test_rect_ellipse_hollow_and_freetext_background_preserved() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    amap: dict[str, list[int]] = {}
    pdf_ops.apply_operation(
        doc,
        annot_op(0, "Rect", rect=[60, 60, 260, 140], color=[220, 40, 40], width=2.0, opacity=1.0).to_dict(),
        amap,
    )
    pdf_ops.apply_operation(
        doc,
        annot_op(0, "Ellipse", rect=[300, 60, 460, 140], color=[40, 80, 220], width=2.0, opacity=1.0).to_dict(),
        amap,
    )
    pdf_ops.apply_operation(
        doc,
        annot_op(
            0, "FreeText", rect=[60, 200, 260, 250], content="Hello", fontsize=12,
            color=[20, 20, 20], background=[255, 255, 255], opacity=1.0,
        ).to_dict(),
        amap,
    )
    pix = page.get_pixmap(alpha=False)
    # Interior of Rect & Ellipse must remain white (hollow outline, not opaque solid fill)
    assert pix.pixel(160, 100) == (255, 255, 255)
    assert pix.pixel(380, 100) == (255, 255, 255)
    # FreeText background must remain white, not overwritten with text color
    assert pix.pixel(240, 225) == (255, 255, 255)
    doc.close()


def test_line_annotation_hit_test_finite_segment(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_multipage_pdf(tmp_path / "line.pdf", pages=1)
    worker = PdfWorker()
    win = MainWindow(Settings(), worker)
    try:
        win.open_path(pdf)
        tab = win.current_tab()
        assert tab is not None
        op = annot_op(0, "Line", p1=[100.0, 100.0], p2=[200.0, 100.0], color=[200, 0, 0], width=2.0)
        tab.undo.push(op)
        tab._recompute_op_pages()
        # Midpoint hits
        assert tab.annotation_at(0, 150.0, 100.0) is not None
        # Point far beyond segment along extended infinite line MUST NOT hit
        assert tab.annotation_at(0, 400.0, 100.0) is None
        assert tab.annotation_at(0, 20.0, 100.0) is None
    finally:
        win.close()


def test_rotated_page_links_and_realism_write_and_empty_fontfile(qapp: QApplication, tmp_path: Path) -> None:
    pdf = tmp_path / "rot.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.set_rotation(90)
    page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 50, 150, 70), "uri": "https://example.org"})
    doc.save(str(pdf))
    doc.close()

    # Worker link coordinates must match PyMuPDF display coordinates (not double-rotated)
    worker = PdfWorker()
    got_links: list = []
    worker.result.connect(lambda k, p: got_links.append(p) if k == "links" else None)
    worker.start()
    try:
        worker.submit("open_document", doc_id="r1", base_path=str(pdf), path=str(pdf), ops=[])
        worker.submit("links", doc_id="r1", page=0)
        assert _spin(qapp, lambda: len(got_links) == 1)
        rect = got_links[0]["links"][0]["rect"]
        # Rect(50, 50, 150, 70) rotated 90 deg on 595x842 is (772, 50, 792, 150)
        assert 760 <= rect[0] <= 780 and 45 <= rect[1] <= 55
    finally:
        worker.stop()
        worker.wait(2000)

    # Rotated realism write advances words horizontally instead of stacking, and empty fontfile works
    doc2 = pymupdf.open()
    p2 = doc2.new_page(width=595, height=842)
    p2.set_rotation(90)
    op = write_op(0, [{"text": "Alpha Beta", "x": 100.0, "y": 100.0, "size": 16.0}], "", "helv", (0, 0, 0), 1.0, 90, realism=True, seed=7).to_dict()
    pdf_ops.apply_operation(doc2, op, {})
    words = p2.get_text("words")
    assert len(words) >= 2
    r0 = (pymupdf.Rect(words[0][:4]) * p2.rotation_matrix).normalize()
    r1 = (pymupdf.Rect(words[1][:4]) * p2.rotation_matrix).normalize()
    assert r1.x0 > r0.x0 + 20.0, f"Words stacked on rotated page: {r0} vs {r1}"
    doc2.close()


def test_search_scrolls_to_hit_highlights_active_and_enter_flushes(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_multipage_pdf(tmp_path / "search.pdf", pages=4)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1100, 700)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None
        tab.view.set_zoom(2.0)
        qapp.processEvents()

        # FindBar.open("text") emits search exactly once
        emitted: list[str] = []
        tab.find_bar.search_requested.connect(lambda q, c, w: emitted.append(q))
        tab.find_bar.open("BottomMarker_3")
        assert _spin(qapp, lambda: tab.search.done and len(tab.search.hits) == 1)
        assert len(emitted) == 1
        assert tab.view.current_page == 2
        assert tab.view.pages[2].active_search_rect is not None
        # Viewport must have scrolled near the bottom marker (y=780), not stuck at top of page 2
        vp_scene = tab.view.mapToScene(tab.view.viewport().rect()).boundingRect()
        hit_scene_y = tab.view.pages[2].pos().y() + tab.search.hits[0].rect.center().y() * tab.view.zoom
        assert vp_scene.top() <= hit_scene_y <= vp_scene.bottom()

        # Typing into FindBar and immediately pressing Return flushes debounce instead of no-op
        tab.find_bar.edit.setText("BottomMarker_1")
        assert tab.find_bar._debounce.isActive()
        tab.find_bar.edit.returnPressed.emit()
        assert not tab.find_bar._debounce.isActive()
        assert _spin(qapp, lambda: tab.search.done and tab.search.query == "BottomMarker_1" and len(tab.search.hits) == 1)
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)


def test_spread_navigation_scroll_double_click_and_rotated_zoom(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_multipage_pdf(tmp_path / "spread.pdf", pages=6)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1200, 800)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None

        # Two-page mode: next_page advances from spread [0,1] to [2,3]
        win.set_page_mode("two")
        tab.view.go_to_page(0)
        win.next_page()
        assert tab.view.current_page == 2
        win.next_page()
        assert tab.view.current_page == 4
        win.previous_page()
        assert tab.view.current_page == 2

        # Book mode: [0] -> [1,2] -> [3,4]
        win.set_page_mode("book")
        tab.view.go_to_page(0)
        win.next_page()
        assert tab.view.current_page == 1
        win.next_page()
        assert tab.view.current_page == 3

        # ScrollTool handles double-click without AttributeError
        win.set_tool("scroll")
        assert isinstance(tab.tool, ScrollTool)
        assert tab.tool.mouse_double_click(0, QPointF(100, 100), None) is False

        # Rotated view zoom stays anchored
        win.set_page_mode("continuous")
        tab.view.go_to_page(0)
        tab.view.set_zoom(1.5)
        tab.view.rotate_view(90)
        pos = tab.view.viewport().rect().center()
        item0, pt0 = tab.view.item_at_view(pos)
        if item0 is not None and pt0 is not None:
            tab.view.set_zoom(2.2, pos)
            item1, pt1 = tab.view.item_at_view(pos)
            assert item1 is not None and pt1 is not None
            assert item1.index == item0.index
            assert abs(pt1.x() - pt0.x()) < 3.0 and abs(pt1.y() - pt0.y()) < 3.0
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)


def test_write_tool_undo_kerning_reflow_and_edit_text_caret_click(qapp: QApplication, tmp_path: Path) -> None:
    pdf = _make_multipage_pdf(tmp_path / "write.pdf", pages=2)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1200, 850)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None

        # Kerning accuracy check on Caveat (previously drifted by 7+ pt)
        caveat = next(p for name, p in fonts_ui.discover_handwriting_fonts() if "caveat" in name.lower())
        fam = fonts_ui.register_font(caveat)
        sample = "AVATAR Wave To Yo Hello World"
        expected_w = fonts_ui.metrics_for(fam).horizontalAdvance(sample) * 14.0 / 100.0
        assert fonts_ui.text_width(fam, sample, 14.0) == pytest.approx(expected_w, abs=0.02)

        # In-editor text undo/redo, word jump, and source_text reflow preservation
        win.set_tool("write")
        wtool = tab.tool
        wtool._pending = (0, 72.0, 200.0)
        wtool._begin(0, [])
        wtool._insert("One two three")
        assert wtool.text == "One two three"
        wtool._insert(" four")
        assert wtool.text == "One two three four"
        # Ctrl+Z undoes typing (not document op!)
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier))
        assert wtool.text == "One two three"
        # Ctrl+Y redoes typing
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier))
        assert wtool.text == "One two three four"
        # Ctrl+Left jumps a word back
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.ControlModifier))
        assert wtool.text[: wtool.caret] == "One two three "
        # Ctrl+Delete deletes forward word
        tab.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier))
        assert wtool.text == "One two three "

        # Long paragraph wraps onto multiple lines, commits with commit_overlay, and preserves source_text
        wtool._select_all_active()
        long_para = " ".join(["handwriting"] * 18)
        wtool._insert(long_para)
        assert len(wtool.rows) >= 2
        wtool._commit()
        ops = tab.active_write_ops()
        assert len(ops) == 1
        assert ops[0].data.get("source_text") == long_para
        assert tab.view.pages[0].commit_lines  # zero-flicker overlay active immediately after commit!

        # Re-editing preserves unwrapped source_text (no forced hard newlines)
        tab.edit_write_op(ops[0].id)
        assert _spin(qapp, lambda: tab.tool.active)
        assert "\n" not in tab.tool.text
        assert tab.tool.text == long_para
        tab.tool._cancel()

        # EditTextTool: clicking INSIDE active edited line repositions caret instead of closing
        win.set_tool("edit")
        etool = tab.tool
        etool._picked(0, {
            "found": True,
            "style": {"text": "Hello World", "font": "Helvetica", "size": 14.0, "color": [0, 0, 0],
                      "bbox": [72.0, 100.0, 200.0, 118.0], "origin": [72.0, 114.0], "bold": False, "italic": False},
            "line": {"text": "Hello World", "bbox": [72.0, 100.0, 200.0, 118.0], "spans": [{"origin": [72.0, 114.0]}]},
            "font": {"fontfile": None, "display_name": "Helvetica"},
            "background": [255, 255, 255],
        })
        assert etool.active and etool.caret == len("Hello World")
        click_ev = QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(80, 108),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        etool.mouse_press(0, QPointF(80.0, 108.0), click_ev)
        assert etool.active, "Clicking inside edited line must reposition caret, not close editor"
        assert etool.caret < len("Hello World")
        etool._cancel(switch=False)
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)


def test_settings_toml_escaping_qcolor_welcome_and_side_window_cleanup(qapp: QApplication, tmp_path: Path) -> None:
    # Settings TOML escapes newlines and tabs cleanly
    s = Settings()
    s.insert_page_defaults = {"title": "Exam\nNotes\tPart 1"}
    cfg = tmp_path / "settings.toml"
    s.save(cfg)
    parsed = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert parsed["insert_page_defaults"]["title"] == "Exam\nNotes\tPart 1"

    # QColor is imported in main_window (custom color pickers don't NameError)
    import inkipdf.main_window as mw
    assert hasattr(mw, "QColor")

    # Welcome screen visible when 0 tabs open, hidden when tab opens
    pdf = _make_multipage_pdf(tmp_path / "doc.pdf", pages=3)
    worker = PdfWorker()
    worker.start()
    settings = Settings()
    settings.last_files = [str(pdf)]
    win = MainWindow(settings, worker)
    win.resize(1100, 750)
    win.show()
    try:
        assert win._welcome.isVisibleTo(win._root)
        # open_dialog with 0 tabs open and last_files populated must not crash
        from unittest.mock import patch
        from PyQt6.QtWidgets import QFileDialog
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(pdf)], "PDF (*.pdf)")) as mock_dlg:
            win.open_dialog()
            assert mock_dlg.called
            assert mock_dlg.call_args[0][2] == str(pdf.parent)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        assert not win._welcome.isVisibleTo(win._root)

        tab = win.current_tab()
        assert tab is not None
        # save_copy must NOT clear tab.dirty
        tab.dirty = True
        copy_path = tmp_path / "copy.pdf"
        worker.submit("save", doc_id=tab.doc_id, path=str(copy_path), ops=[], flatten=True, is_copy=True)
        assert _spin(qapp, lambda: copy_path.exists())
        assert tab.dirty is True

        # SideWindow close disconnects sync cleanly without RuntimeError
        side_tab = win.current_tab()
        assert side_tab is not None
        from inkipdf.document_tab import DocumentTab
        import uuid
        prepared = win._prepare_document(pdf)
        assert prepared is not None
        sha, base_path, sess = prepared
        other = DocumentTab(win, worker, win.settings, pdf, uuid.uuid4().hex, sha, base_path, sess)
        other.begin_open("")
        sw = SideWindow(win, other)
        win.side_windows.append(sw)
        slot1 = lambda p, t=other: win._sync_page(p, t)
        tab.view.page_changed.connect(slot1)
        win._side_links[sw] = [(tab.view.page_changed, slot1)]
        sw.closed.connect(win._side_closed)
        sw.close()
        other.deleteLater()
        qapp.processEvents()
        # Scrolling main tab must not crash
        tab.view.go_to_page(1)
        tab.view.go_to_page(2)

        # Dynamic icon update persists across theme switch
        win._set_write_align("center")
        win.apply_theme_choice("dark")
        assert any(ref() is win.align_btn and name == "align_center" for ref, name in icons._registry)
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)
        apply_theme(qapp, get_theme("light-mocha"))


def test_ink_segment_hollow_rect_native_annots_eraser_and_scrollable_forms(qapp: QApplication, tmp_path: Path) -> None:
    from PyQt6.QtWidgets import QScrollArea
    from inkipdf.forms import FormFillerDialog
    from inkipdf.session.ops import annot_op

    # Long form wraps in a QScrollArea so buttons remain accessible
    many_fields = [{"name": f"field_{i}", "type": "Text", "value": f"v{i}"} for i in range(25)]
    dlg = FormFillerDialog(many_fields)
    assert dlg.findChild(QScrollArea) is not None
    assert len(dlg.values()) == 25

    # PDF with a pre-existing native PDF sticky note from another reader
    pdf = tmp_path / "with_native_note.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "Teacher feedback sample page", fontsize=13)
    note = page.add_text_annot((200, 200), "Great derivation on step 2!")
    note.set_info(title="Prof. Ada", content="Great derivation on step 2!")
    note.update()
    doc.save(pdf)
    doc.close()

    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1100, 750)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None
        assert _spin(qapp, lambda: 0 in tab.native_annots and len(tab.native_annots[0]) == 1)
        assert tab.native_annotation_at(0, 205.0, 205.0) is not None

        # Clicking native sticky note in SelectTool displays its content
        win.set_tool("select")
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(205, 205),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        tab.tool.mouse_press(0, QPointF(205.0, 205.0), ev)
        assert "Great derivation on step 2!" in win.status_label.text()
        assert tab.sidebar.annot_list.count() >= 1
        assert "Great derivation on step 2!" in tab.sidebar.annot_list.item(0).text()

        # Ink segment hit-test hits midpoint between distant vertices
        ink = annot_op(0, "Ink", strokes=[[[80.0, 300.0], [280.0, 300.0]]], width=2.0, color=[200, 30, 30])
        tab.push_op(ink)
        assert tab.annotation_at(0, 180.0, 300.0) is not None
        assert tab.annotation_at(0, 180.0, 330.0) is None

        # Hollow Rect hits border, NOT interior (lets users select text inside boxes)
        box = annot_op(0, "Rect", rect=[100.0, 400.0, 300.0, 520.0], color=[200, 30, 30], width=2.0)
        tab.push_op(box)
        assert tab.annotation_at(0, 100.0, 460.0) is not None  # left edge
        assert tab.annotation_at(0, 200.0, 460.0) is None      # hollow interior

        # Eraser must ignore right-click
        win.set_tool("eraser")
        rclick = QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(180, 300),
            Qt.MouseButton.RightButton, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier,
        )
        assert tab.tool.mouse_press(0, QPointF(180.0, 300.0), rclick) is False
        assert tab.annotation_at(0, 180.0, 300.0) is not None
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)


def test_full_real_use_write_annotate_save_reopen_roundtrip(qapp: QApplication, tmp_path: Path) -> None:
    """End-to-end real workflow: Direct-Write + annotations + insert page + save + reopen."""
    from inkipdf.session.ops import annot_op

    pdf = _make_multipage_pdf(tmp_path / "exam_roundtrip.pdf", pages=2)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.resize(1100, 750)
    win.show()
    try:
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab = win.current_tab()
        assert tab is not None

        # 1. Direct-Write handwriting paragraph
        win.set_tool("write")
        wtool = tab.tool
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(90, 260),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        wtool.mouse_press(0, QPointF(90.0, 260.0), press)
        assert _spin(qapp, lambda: wtool.active)
        wtool._insert("Conservation of momentum holds in isolated systems.")
        wtool._commit()
        assert len(tab.active_write_ops()) == 1

        # 2. Add highlight + sticky note
        tab.push_op(annot_op(0, "Highlight", quads=[[72.0, 70.0, 220.0, 88.0]], color=[255, 224, 90], opacity=0.4))
        tab.push_op(annot_op(0, "Text", point=[450.0, 120.0], content="Review before final", color=[255, 200, 40]))

        # 3. Insert a lined blank page after page 1
        tab.insert_blank_pages(1, 1, 595.0, 842.0, {"pattern": "lined", "spacing_mm": 8.0, "margin_mm": 10.0})
        assert _spin(qapp, lambda: tab.page_count == 3)

        # 4. Save document + wait until clean
        saved_flag = {"done": False}
        tab.saved.connect(lambda _t: saved_flag.__setitem__("done", True))
        tab.save_document()
        assert _spin(qapp, lambda: saved_flag["done"], timeout=4.0)
        assert tab.dirty is False

        # Verify saved PDF actually has 3 pages and embedded written text
        saved_doc = pymupdf.open(pdf)
        assert saved_doc.page_count == 3
        assert "Conservation" in saved_doc[0].get_text("text")
        saved_doc.close()

        # 5. Close tab and reopen — Direct-Write text must still be editable!
        win.close_current_tab()
        assert _spin(qapp, lambda: win.current_tab() is None)
        win.open_path(pdf)
        assert _spin(qapp, lambda: win.current_tab() is not None and win.current_tab().opened_ok)
        tab2 = win.current_tab()
        assert tab2 is not None
        assert tab2.page_count == 3
        assert len(tab2.active_write_ops()) == 1
        tab2.edit_write_op(tab2.active_write_ops()[0].id)
        assert _spin(qapp, lambda: tab2.tool.active)
        assert tab2.tool.text == "Conservation of momentum holds in isolated systems."
        tab2.tool._cancel()
    finally:
        win.close()
        worker.stop()
        worker.wait(2000)
