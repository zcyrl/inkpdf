"""Page-level editing: deleting pages and inserting blank grid pages."""

from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
import pytest
from PyQt6.QtWidgets import QApplication

from inkipdf import pdf_ops
from inkipdf.session.ops import annot_op, page_delete_op, page_insert_op, write_op


LINED = {
    "pattern": "lined",
    "spacing_mm": 8.0,
    "margin_mm": 12.0,
    "color": [138, 143, 152],
    "line_width": 0.5,
    "header": False,
    "title": "",
    "name_date": False,
}


def _doc_with_pages(count: int) -> pymupdf.Document:
    doc = pymupdf.open()
    for index in range(count):
        page = doc.new_page(width=595.0, height=842.0)
        page.insert_text((72.0, 90.0), f"page {index + 1}", fontsize=14)
    return doc


def _texts(doc: pymupdf.Document) -> list[str]:
    return [page.get_text("text").strip() for page in doc]


def test_delete_pages_removes_middle_page_and_keeps_the_rest() -> None:
    doc = _doc_with_pages(3)
    pdf_ops.apply_operation(doc, page_delete_op([1]).to_dict(), {})

    assert doc.page_count == 2
    assert _texts(doc) == ["page 1", "page 3"]


def test_delete_pages_refuses_to_remove_every_page() -> None:
    doc = _doc_with_pages(2)
    pdf_ops.apply_operation(doc, page_delete_op([0, 1]).to_dict(), {})

    assert doc.page_count == 2
    assert _texts(doc) == ["page 1", "page 2"]


def test_insert_blank_pages_with_grid_draws_rules() -> None:
    doc = _doc_with_pages(1)
    op = page_insert_op(0, 2, 595.0, 842.0, LINED)
    pdf_ops.apply_operation(doc, op.to_dict(), {})

    assert doc.page_count == 3
    first = doc[0]
    assert first.rect.width == 595.0
    assert first.rect.height == 842.0
    assert first.get_text("text").strip() == ""
    assert len(first.get_drawings()) >= 1
    samples = first.get_pixmap(dpi=72).samples
    assert any(value < 240 for value in samples)
    # The original page is now third.
    assert doc[2].get_text("text").strip() == "page 1"


def test_insert_header_draws_title_and_name_date() -> None:
    doc = _doc_with_pages(1)
    grid = dict(LINED, header=True, title="Biology notes", name_date=True)
    pdf_ops.apply_operation(
        doc, page_insert_op(1, 1, 595.0, 842.0, grid).to_dict(), {}
    )

    text = doc[1].get_text("text")
    assert "Biology notes" in text
    assert "Name" in text
    assert "Date" in text


def test_content_created_before_an_insert_is_shifted_with_its_page() -> None:
    doc = _doc_with_pages(2)
    write = write_op(
        1,
        [{"text": "answer", "x": 80.0, "y": 200.0, "size": 14.0}],
        "",
        "helv",
        (0, 0, 0),
        1.0,
        0,
    )
    insert = page_insert_op(0, 1, 595.0, 842.0, LINED)

    for op in (write, insert):
        pdf_ops.apply_operation(doc, op.to_dict(), {})

    assert doc.page_count == 3
    assert "page 2" in doc[2].get_text("text")
    assert "answer" in doc[2].get_text("text")
    assert "answer" not in doc[1].get_text("text")


def test_deleting_a_page_drops_its_outline_entry() -> None:
    doc = _doc_with_pages(3)
    doc.set_toc([[1, "One", 1], [1, "Two", 2], [1, "Three", 3]])
    pdf_ops.apply_operation(doc, page_delete_op([1]).to_dict(), {})
    pdf_ops.sanitize_toc(doc)

    toc = doc.get_toc(simple=True)
    assert [entry[1] for entry in toc] == ["One", "Three"]
    assert all(1 <= entry[2] <= doc.page_count for entry in toc)


def test_grid_page_map_follows_later_inserts_and_deletes() -> None:
    ops = [
        page_insert_op(0, 2, 595.0, 842.0, LINED).to_dict(),
        page_delete_op([0]).to_dict(),
    ]
    assert pdf_ops.grid_page_map(ops, 3) == {0: "lined"}
    assert pdf_ops.grid_page_map([], 3) == {}


def test_write_page_map_tracks_page_structure_changes() -> None:
    kept = write_op(
        2,
        [{"text": "kept", "x": 20.0, "y": 40.0, "size": 12.0}],
        "",
        "helv",
        (0, 0, 0),
        1.0,
        0,
    )
    gone = write_op(
        1,
        [{"text": "gone", "x": 20.0, "y": 40.0, "size": 12.0}],
        "",
        "helv",
        (0, 0, 0),
        1.0,
        0,
    )
    insert = page_insert_op(0, 1, 595.0, 842.0, LINED)
    delete = page_delete_op([2])

    mapping = pdf_ops.write_page_map(
        [op.to_dict() for op in (kept, gone, insert, delete)]
    )
    assert mapping[kept.id] == 2
    assert mapping[gone.id] is None


# -- worker plumbing -----------------------------------------------------


def _make_pdf(path, pages: int = 3) -> None:
    doc = pymupdf.open()
    for index in range(pages):
        page = doc.new_page(width=595.0, height=842.0)
        page.insert_text((72.0, 90.0), f"page {index + 1}", fontsize=14)
    doc.save(path)
    doc.close()


def _worker_events(worker):
    events = []
    worker.result.connect(lambda kind, payload: events.append((kind, payload)))
    return events


def test_open_document_reports_geometry_after_page_ops(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path)
    worker = PdfWorker()
    events = _worker_events(worker)
    op = page_delete_op([1])
    worker._open_document(
        {
            "doc_id": "d1",
            "base_path": str(path),
            "path": str(path),
            "ops": [op.to_dict()],
        }
    )
    open_done = [payload for kind, payload in events if kind == "open_done"][0]
    assert open_done["page_count"] == 2
    assert len(open_done["pages"]) == 2
    worker._close_document({"doc_id": "d1"})


def test_rebuild_reports_new_page_geometry_and_grid_pages(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path)
    worker = PdfWorker()
    events = _worker_events(worker)
    worker._open_document(
        {"doc_id": "d2", "base_path": str(path), "path": str(path), "ops": []}
    )
    insert = page_insert_op(1, 2, 595.0, 842.0, LINED)
    worker._rebuild({"doc_id": "d2", "ops": [insert.to_dict()]})

    rebuilt = [payload for kind, payload in events if kind == "rebuilt"][-1]
    assert rebuilt["page_count"] == 5
    assert len(rebuilt["pages"]) == 5
    assert rebuilt["pages"][1] == {"width": 595.0, "height": 842.0, "rotation": 0}
    state = worker._docs["d2"]
    assert state.grid_pages == {1: "lined", 2: "lined"}
    worker._close_document({"doc_id": "d2"})


def test_lined_grid_pages_keep_their_answer_lines(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=1)
    worker = PdfWorker()
    events = _worker_events(worker)
    worker._open_document(
        {"doc_id": "d6", "base_path": str(path), "path": str(path), "ops": []}
    )
    insert = page_insert_op(0, 1, 595.0, 842.0, LINED)
    worker._rebuild({"doc_id": "d6", "ops": [insert.to_dict()]})
    worker._detect_lines({"doc_id": "d6", "page": 0, "token": 1})
    lines = [payload for kind, payload in events if kind == "lines"][-1]
    assert len(lines["lines"]) > 5
    worker._close_document({"doc_id": "d6"})


def test_squared_grid_pages_are_not_detected_as_answer_lines(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=1)
    worker = PdfWorker()
    events = _worker_events(worker)
    worker._open_document(
        {"doc_id": "d3", "base_path": str(path), "path": str(path), "ops": []}
    )
    grid = dict(LINED, pattern="squared", spacing_mm=5.0)
    insert = page_insert_op(0, 1, 595.0, 842.0, grid)
    worker._rebuild({"doc_id": "d3", "ops": [insert.to_dict()]})
    worker._detect_lines({"doc_id": "d3", "page": 0, "token": 0})
    lines = [payload for kind, payload in events if kind == "lines"][-1]
    assert lines["lines"] == []
    worker._close_document({"doc_id": "d3"})


def test_save_writes_page_edits_to_the_pdf(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=3)
    worker = PdfWorker()
    _worker_events(worker)
    worker._open_document(
        {"doc_id": "d5", "base_path": str(path), "path": str(path), "ops": []}
    )
    insert = page_insert_op(1, 1, 595.0, 842.0, LINED)
    delete = page_delete_op([2])
    ops = [insert.to_dict(), delete.to_dict()]
    worker._rebuild({"doc_id": "d5", "ops": ops})
    target = tmp_path / "saved.pdf"
    worker._save({"doc_id": "d5", "path": str(target), "ops": ops})

    out = pymupdf.open(target)
    try:
        assert out.page_count == 3
        assert out[1].get_text("text").strip() == ""
        assert "page 3" in out[2].get_text("text")
        assert all("page 2" not in page.get_text("text") for page in out)
    finally:
        out.close()
    worker._close_document({"doc_id": "d5"})


def test_save_flattens_ink_into_page_content(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=1)
    worker = PdfWorker()
    _worker_events(worker)
    worker._open_document(
        {"doc_id": "d9", "base_path": str(path), "path": str(path), "ops": []}
    )
    ink = annot_op(
        0,
        "Ink",
        strokes=[[[90.0, 180.0], [160.0, 230.0]]],
        width=2.0,
        color=[20, 20, 20],
        opacity=1.0,
    )
    ops = [ink.to_dict()]
    target = tmp_path / "flat.pdf"
    worker._save(
        {"doc_id": "d9", "path": str(target), "ops": ops, "flatten": True}
    )

    out = pymupdf.open(target)
    try:
        assert list(out[0].annots() or []) == []
        assert len(out[0].get_drawings()) >= 1
        samples = out[0].get_pixmap(dpi=72).samples
        assert any(value < 240 for value in samples)
    finally:
        out.close()
    worker._close_document({"doc_id": "d9"})


def test_export_answers_puts_text_on_the_shifted_final_page(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=2)
    worker = PdfWorker()
    _worker_events(worker)
    worker._open_document(
        {"doc_id": "d4", "base_path": str(path), "path": str(path), "ops": []}
    )
    write = write_op(
        1,
        [{"text": "shifted answer", "x": 80.0, "y": 200.0, "size": 14.0}],
        "",
        "helv",
        (0, 0, 0),
        1.0,
        0,
    )
    insert = page_insert_op(0, 1, 595.0, 842.0, LINED)
    ops = [write.to_dict(), insert.to_dict()]
    worker._rebuild({"doc_id": "d4", "ops": ops})
    target = tmp_path / "answers.pdf"
    worker._export_answers(
        {"doc_id": "d4", "path": str(target), "ops": ops}
    )

    out = pymupdf.open(target)
    try:
        assert out.page_count == 3
        assert "shifted answer" not in out[0].get_text("text")
        assert "shifted answer" not in out[1].get_text("text")
        assert "shifted answer" in out[2].get_text("text")
    finally:
        out.close()
    worker._close_document({"doc_id": "d4"})


def test_export_answers_includes_ink_on_the_shifted_final_page(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=2)
    worker = PdfWorker()
    _worker_events(worker)
    worker._open_document(
        {"doc_id": "d7", "base_path": str(path), "path": str(path), "ops": []}
    )
    ink = annot_op(
        1,
        "Ink",
        strokes=[[[90.0, 180.0], [160.0, 230.0]]],
        width=2.0,
        color=[20, 20, 20],
        opacity=1.0,
    )
    insert = page_insert_op(0, 1, 595.0, 842.0, LINED)
    ops = [ink.to_dict(), insert.to_dict()]
    worker._rebuild({"doc_id": "d7", "ops": ops})
    target = tmp_path / "answers.pdf"
    worker._export_answers({"doc_id": "d7", "path": str(target), "ops": ops})

    out = pymupdf.open(target)
    try:
        assert out.page_count == 3
        assert list(out[0].annots() or []) == []
        assert list(out[1].annots() or []) == []
        assert list(out[2].annots() or []) == []
        assert len(out[2].get_drawings()) >= 1
        samples = out[2].get_pixmap(dpi=72).samples
        assert any(value < 240 for value in samples)
    finally:
        out.close()
    worker._close_document({"doc_id": "d7"})


def test_export_answers_skips_markup_and_reports_an_empty_export(tmp_path) -> None:
    from inkipdf.pdf_thread import PdfWorker

    path = tmp_path / "base.pdf"
    _make_pdf(path, pages=1)
    worker = PdfWorker()
    events = _worker_events(worker)
    worker._open_document(
        {"doc_id": "d8", "base_path": str(path), "path": str(path), "ops": []}
    )
    highlight = annot_op(
        0,
        "Highlight",
        quads=[[72.0, 72.0, 200.0, 90.0]],
        color=[255, 220, 0],
        opacity=0.4,
    )
    target = tmp_path / "nothing.pdf"
    worker._export_answers(
        {"doc_id": "d8", "path": str(target), "ops": [highlight.to_dict()]}
    )

    done = [payload for kind, payload in events if kind == "export_done"][-1]
    assert done["empty"] is True
    assert not target.exists()
    worker._close_document({"doc_id": "d8"})


# -- DocumentTab integration ---------------------------------------------


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def _wait_for(qapp, predicate, timeout: float = 8.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    qapp.processEvents()
    assert predicate()


def _open_window(tmp_path):
    from inkipdf.main_window import MainWindow
    from inkipdf.pdf_thread import PdfWorker
    from inkipdf.settings import Settings

    path = tmp_path / "pages.pdf"
    _make_pdf(path, pages=3)
    worker = PdfWorker()
    worker.start()
    win = MainWindow(Settings(), worker)
    win.show()
    win.open_path(path)
    tab = win.current_tab()
    _wait_for(QApplication.instance(), lambda: tab is not None and tab.opened_ok)
    return win, tab


def test_delete_page_updates_view_and_undo_restores(qapp, tmp_path) -> None:
    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        assert tab.page_count == 3
        tab.jump_to_page(1)
        tab.delete_pages([1], confirm=False)
        _wait_for(qapp, lambda: tab.page_count == 2 and len(tab.view.pages) == 2)

        assert tab.sidebar.thumb_list.count() == 2
        assert tab.view.current_page == 1

        tab.undo_action()
        _wait_for(qapp, lambda: tab.page_count == 3 and len(tab.view.pages) == 3)
        assert tab.sidebar.thumb_list.count() == 3
    finally:
        if win is not None:
            win.close()


def test_insert_blank_pages_focuses_new_page(qapp, tmp_path) -> None:
    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        tab.insert_blank_pages(1, 2, 595.0, 842.0, LINED)
        _wait_for(qapp, lambda: tab.page_count == 5 and len(tab.view.pages) == 5)

        assert tab.view.current_page == 1
        assert tab.sidebar.thumb_list.count() == 5

        tab.undo_action()
        _wait_for(qapp, lambda: tab.page_count == 3)
    finally:
        if win is not None:
            win.close()


def test_page_insert_wins_over_an_earlier_non_structural_rebuild(qapp, tmp_path) -> None:
    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        tab.set_answers_visible(False)
        tab.insert_blank_pages(1, 1, 595.0, 842.0, LINED)
        _wait_for(qapp, lambda: tab.page_count == 4 and len(tab.view.pages) == 4)
        assert tab.sidebar.thumb_list.count() == 4
    finally:
        if win is not None:
            win.close()


def test_bookmarks_shift_with_page_edits_and_return_on_undo(qapp, tmp_path) -> None:
    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        tab.bookmarks = [{"page": 2, "title": "last"}]
        tab.delete_pages([0], confirm=False)
        _wait_for(qapp, lambda: tab.page_count == 2)
        assert tab.bookmarks[0]["page"] == 1

        tab.undo_action()
        _wait_for(qapp, lambda: tab.page_count == 3)
        assert tab.bookmarks[0]["page"] == 2

        tab.redo_action()
        _wait_for(qapp, lambda: tab.page_count == 2)
        assert tab.bookmarks[0]["page"] == 1
    finally:
        if win is not None:
            win.close()


def test_inserted_page_keeps_typed_content_on_its_shifted_page(qapp, tmp_path) -> None:
    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        tab.insert_blank_pages(0, 1, 595.0, 842.0, LINED)
        _wait_for(qapp, lambda: tab.page_count == 4)

        answer = write_op(
            0,
            [{"text": "answer on page one", "x": 80.0, "y": 200.0, "size": 14.0}],
            "",
            "helv",
            (0, 0, 0),
            1.0,
            0,
        )
        tab.push_op(answer)
        _wait_for(qapp, lambda: len(tab.active_write_ops()) == 1)
        assert tab.op_page(answer) == 0

        # Inserting another page before it shifts the displayed page number,
        # while the worker still places the text on the same physical page.
        tab.insert_blank_pages(0, 1, 595.0, 842.0, LINED)
        _wait_for(qapp, lambda: tab.page_count == 5)
        assert tab.op_page(tab.active_write_ops()[0]) == 1
    finally:
        if win is not None:
            win.close()


def test_annotation_stays_on_its_content_when_pages_shift(qapp, tmp_path) -> None:
    from inkipdf.session.ops import annot_op

    win = tab = None
    try:
        win, tab = _open_window(tmp_path)
        annot = annot_op(
            0,
            "Ink",
            strokes=[[[100.0, 100.0], [130.0, 118.0]]],
            width=2.0,
            color=[200, 30, 30],
        )
        tab.push_op(annot)
        _wait_for(qapp, lambda: tab.annotation_at(0, 100.0, 100.0) is not None)

        tab.insert_blank_pages(0, 1, 595.0, 842.0, LINED)
        _wait_for(qapp, lambda: tab.page_count == 4)
        assert tab.annotation_at(0, 100.0, 100.0) is None
        assert tab.annotation_at(1, 100.0, 100.0) is not None

        tab.delete_pages([1], confirm=False)
        _wait_for(qapp, lambda: tab.page_count == 3)
        assert tab.annotation_at(0, 100.0, 100.0) is None
        assert tab._active_annotation_map() == {}

        tab.undo_action()
        _wait_for(qapp, lambda: tab.page_count == 4)
        assert tab.annotation_at(1, 100.0, 100.0) is not None
    finally:
        if win is not None:
            win.close()


# -- dialog and context menu ---------------------------------------------


def test_insert_dialog_returns_page_size_and_grid(qapp) -> None:
    from inkipdf.page_dialog import InsertPageDialog

    dialog = InsertPageDialog(
        None,
        anchor=2,
        position="after",
        page_count=5,
        current_size=(595.0, 842.0),
        defaults={"title": "Physics", "pattern": "squared", "spacing_mm": 4.0},
    )
    try:
        dialog.count_spin.setValue(3)
        values = dialog.values()
        assert values["at"] == 3
        assert values["count"] == 3
        assert values["width"] == pytest.approx(595.0, abs=1.0)
        assert values["height"] == pytest.approx(842.0, abs=1.0)
        assert values["grid"]["pattern"] == "squared"
        assert values["grid"]["spacing_mm"] == pytest.approx(4.0)
        assert values["defaults"]["title"] == "Physics"
        preview = dialog.preview.grab()
        assert preview.width() > 100 and preview.height() > 100
    finally:
        dialog.close()


def test_insert_page_defaults_survive_settings_round_trip(tmp_path) -> None:
    from inkipdf.settings import Settings

    defaults = {
        "pattern": "dotted",
        "spacing_mm": 6.5,
        "margin_mm": 14.0,
        "color": "#334455",
        "header": True,
        "name_date": True,
        "page_size": "a4",
        "orientation": "landscape",
        "custom_width_mm": 250.0,
        "custom_height_mm": 180.0,
        "title": "Revision",
    }
    path = tmp_path / "settings.toml"
    Settings(insert_page_defaults=defaults).save(path)
    loaded = Settings.load(path)
    assert loaded.insert_page_defaults == defaults


def test_thumb_context_menu_emits_insert_and_delete(qapp, monkeypatch) -> None:
    from PyQt6.QtWidgets import QMenu

    from inkipdf.sidebar import Sidebar

    sidebar = Sidebar()
    sidebar.populate_thumbnails(4)
    inserts = []
    deletes = []
    sidebar.page_insert_requested.connect(lambda page, where: inserts.append((page, where)))
    sidebar.pages_delete_requested.connect(lambda pages: deletes.append(pages))
    calls = []

    def fake_exec(self, *_args, **_kwargs):
        calls.append([action.text() for action in self.actions()])
        index = 1 if len(calls) == 1 else 3
        return self.actions()[index]

    monkeypatch.setattr(QMenu, "exec", fake_exec)
    first = sidebar.thumb_list.item(1)
    pos = sidebar.thumb_list.visualItemRect(first).center()
    sidebar._thumb_menu(pos)
    assert inserts == [(1, "after")]

    # Two selected pages -> the delete action targets both.
    sidebar.thumb_list.clearSelection()
    for row in (1, 2):
        sidebar.thumb_list.item(row).setSelected(True)
    sidebar._thumb_menu(sidebar.thumb_list.visualItemRect(first).center())
    assert deletes == [[1, 2]]
    assert any("Delete 2 pages" in text for text in calls[-1])
    sidebar.close()


