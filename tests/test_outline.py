"""Tests for outline extraction (embedded, link TOC, heading fallback) and Sidebar Tab 2."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pymupdf
from PyQt6.QtWidgets import QApplication

from inkipdf import pdf_ops
from inkipdf.analysis.outline import (
    extract_best_toc,
    extract_embedded_toc,
    extract_heading_toc,
    extract_link_toc,
)
from inkipdf.main_window import MainWindow
from inkipdf.pdf_thread import PdfWorker
from inkipdf.session.ops import page_delete_op
from inkipdf.settings import Settings
from inkipdf.sidebar import Sidebar
from inkipdf.ui_theme import apply_theme, get_theme


_KEEP_APP: QApplication | None = None


def _app() -> QApplication:
    global _KEEP_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    inst = QApplication.instance()
    if isinstance(inst, QApplication):
        return inst
    _KEEP_APP = QApplication([])
    return _KEEP_APP


def test_embedded_toc_preserves_containers_and_drops_empty_containers() -> None:
    doc = pymupdf.open()
    for i in range(3):
        p = doc.new_page()
        p.insert_text((72, 72), f"Page {i + 1}")
    doc.set_toc([
        [1, "Unit 1", -1],
        [2, "Chapter 1", 1],
        [2, "Chapter 2", 2],
        [1, "Empty Unit", -1],
        [2, "Broken Leaf", -1],
    ])

    toc = extract_embedded_toc(doc)
    assert toc == [
        [1, "Unit 1", -1],
        [2, "Chapter 1", 1],
        [2, "Chapter 2", 2],
    ]

    # Deleting page 2 should drop Chapter 2, keep Unit 1 + Chapter 1, and drop Empty Unit.
    pdf_ops.apply_operation(doc, page_delete_op([1]).to_dict(), {})
    pdf_ops.sanitize_toc(doc)
    assert extract_embedded_toc(doc) == [
        [1, "Unit 1", -1],
        [2, "Chapter 1", 1],
    ]


def test_extract_link_toc_from_clickable_contents_page() -> None:
    doc = pymupdf.open()
    for i in range(10):
        p = doc.new_page()
        p.insert_text((72, 72), f"Body page {i + 1}")

    toc_page = doc[0]
    rows = [
        ("Unit 1: Foundations .............. 2", 72.0, 100.0, 1, False),
        ("1.1 Cell Structure ............... 3", 92.0, 130.0, 2, False),
        ("Unit 2: Metabolism ............... 6", 72.0, 160.0, 5, False),
        ("2.1 Enzymes", 92.0, 190.0, 7, True),  # link only over right-aligned page number
    ]
    for label, x0, y0, target_idx, page_num_only in rows:
        toc_page.insert_text((x0, y0), label, fontsize=12)
        if page_num_only:
            toc_page.insert_text((450.0, y0), str(target_idx + 1), fontsize=12)
            link_rect = pymupdf.Rect(445.0, y0 - 14.0, 480.0, y0 + 4.0)
        else:
            link_rect = pymupdf.Rect(x0 - 2.0, y0 - 14.0, 460.0, y0 + 4.0)
        toc_page.insert_link(
            {
                "kind": pymupdf.LINK_GOTO,
                "from": link_rect,
                "page": target_idx,
                "to": pymupdf.Point(72.0, 72.0),
            }
        )

    doc = pymupdf.open(stream=doc.tobytes(), filetype="pdf")
    toc = extract_link_toc(doc)
    assert [entry[1] for entry in toc] == [
        "Unit 1: Foundations",
        "1.1 Cell Structure",
        "Unit 2: Metabolism",
        "2.1 Enzymes",
    ]
    assert [entry[2] for entry in toc] == [2, 3, 6, 8]
    assert toc[0][0] == 1
    assert toc[1][0] > toc[0][0]
    assert toc[2][0] == 1
    assert toc[3][0] > toc[2][0]


def test_extract_heading_toc_units_chapters_subtopics_and_dedup() -> None:
    doc = pymupdf.open()
    for i in range(14):
        doc.new_page()

    # Page 0: Printed non-clickable Table of Contents page.
    p0 = doc[0]
    p0.insert_text((72, 72), "Table of Contents", fontsize=20, fontname="hebo")
    for idx, line in enumerate([
        "Unit 1: Cell Biology .................. 2",
        "Chapter 1: Cell Structure ............. 2",
        "1.1 Microscopy ........................ 2",
        "1.2 Organelles ........................ 4",
        "Unit 2: Biological Molecules .......... 7",
        "Chapter 2: Carbohydrates .............. 7",
    ]):
        p0.insert_text((72, 120 + idx * 24), line, fontsize=11)

    def _add_body(page: pymupdf.Page, y_start: float, count: int = 8) -> None:
        for k in range(count):
            page.insert_text(
                (72, y_start + k * 18),
                "Biological membranes regulate transport across the cell surface.",
                fontsize=10.5,
            )

    # Repeating global running header across content pages.
    for idx in range(1, 14):
        doc[idx].insert_text((72, 28), "Biology 9700 Complete Notes", fontsize=11, fontname="hebo")
        _add_body(doc[idx], 320, count=6)

    # Unit 1 + Chapter 1 starting on page 2 (index 1).
    doc[1].insert_text((72, 80), "Unit 1: Cell Biology", fontsize=22, fontname="hebo")
    doc[1].insert_text((72, 120), "Chapter 1: Cell Structure", fontsize=17, fontname="hebo")
    doc[1].insert_text((72, 160), "1.1 Microscopy", fontsize=13.5, fontname="hebo")

    # Per-chapter running header on pages 3..5 (indices 2..4) must be deduplicated.
    for idx in (2, 3, 4):
        doc[idx].insert_text((72, 52), "Chapter 1: Cell Structure", fontsize=17, fontname="hebo")
    doc[3].insert_text((72, 110), "1.2 Organelles", fontsize=13.5, fontname="hebo")

    # Unit 2 + Chapter 2 starting on page 7 (index 6).
    doc[6].insert_text((72, 80), "Unit 2: Biological Molecules", fontsize=22, fontname="hebo")
    doc[6].insert_text((72, 120), "Chapter 2: Carbohydrates", fontsize=17, fontname="hebo")
    doc[6].insert_text((72, 160), "2.1 Monosaccharides", fontsize=13.5, fontname="hebo")

    toc = extract_heading_toc(doc)
    titles = [entry[1] for entry in toc]
    assert "Biology 9700 Complete Notes" not in titles
    assert titles == [
        "Unit 1: Cell Biology",
        "Chapter 1: Cell Structure",
        "1.1 Microscopy",
        "1.2 Organelles",
        "Unit 2: Biological Molecules",
        "Chapter 2: Carbohydrates",
        "2.1 Monosaccharides",
    ]
    assert [entry[2] for entry in toc] == [2, 2, 2, 4, 7, 7, 7]
    # Unit level < Chapter level < Subtopic level
    assert toc[0][0] < toc[1][0] < toc[2][0]
    assert toc[4][0] < toc[5][0] < toc[6][0]


def test_empty_pdf_and_sidebar_states() -> None:
    app = _app()
    apply_theme(app, get_theme("dark-espresso"))

    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    toc, source = extract_best_toc(doc)
    assert toc == []
    assert source == "none"

    sb = Sidebar()
    sb.resize(260, 480)
    sb.setCurrentWidget(sb.outline)
    sb.show()
    app.processEvents()

    sb.set_outline_loading(True)
    app.processEvents()
    assert not sb.outline.isVisible()
    assert sb.outline_empty.isVisible()
    assert sb.outline_empty.text() == "Scanning outline…"

    sb.set_outline([], source="none")
    app.processEvents()
    assert not sb.outline.isVisible()
    assert not sb.outline_hint.isVisible()
    assert sb.outline_empty.isVisible()
    assert sb.outline_empty.text() == "No outline in this PDF"


def test_sidebar_container_click_jumps_to_first_child_page() -> None:
    app = _app()
    apply_theme(app, get_theme("light-mocha"))

    sb = Sidebar()
    sb.set_outline([
        [1, "Unit 1", -1],
        [2, "Chapter 1", 3],
        [2, "Chapter 2", 5],
    ])
    jumped: list[int] = []
    sb.page_requested.connect(jumped.append)

    unit_item = sb.outline.topLevelItem(0)
    assert unit_item is not None
    unit_item.setExpanded(False)
    sb._outline_clicked(unit_item, 0)
    assert unit_item.isExpanded()
    assert jumped == [2]  # 1-based page 3 -> 0-based index 2


def test_document_tab_async_outline_fallback(tmp_path: Path) -> None:
    app = _app()
    settings = Settings()
    settings.theme = "dark-espresso"
    settings.sidebar_visible = True
    apply_theme(app, get_theme("dark-espresso"))

    pdf_path = tmp_path / "notes_no_toc.pdf"
    doc = pymupdf.open()
    for i in range(4):
        doc.new_page()
        for k in range(6):
            doc[i].insert_text((72, 240 + k * 18), "Cell membrane structure and transport notes.", fontsize=10.5)
    doc[0].insert_text((72, 80), "Unit 1: Cell Biology", fontsize=22, fontname="hebo")
    doc[0].insert_text((72, 120), "Chapter 1: Cell Membranes", fontsize=16, fontname="hebo")
    doc[2].insert_text((72, 80), "Unit 2: Genetics", fontsize=22, fontname="hebo")
    doc[2].insert_text((72, 120), "Chapter 2: DNA Replication", fontsize=16, fontname="hebo")
    doc.save(pdf_path)
    doc.close()

    worker = PdfWorker()
    worker.start()
    try:
        win = MainWindow(settings, worker)
        win.resize(1100, 760)
        win.show()
        win.open_path(pdf_path)

        deadline = time.monotonic() + 6.0
        tab = None
        while time.monotonic() < deadline:
            app.processEvents()
            tab = win.current_tab()
            if tab is not None and tab.opened_ok and tab.outline_loaded:
                break
            time.sleep(0.02)

        assert tab is not None and tab.opened_ok and tab.outline_loaded
        tab.sidebar.setCurrentWidget(tab.sidebar.outline)
        app.processEvents()

        assert tab.sidebar.outline.isVisible()
        assert tab.sidebar.outline_hint.isVisible()
        assert tab.sidebar.outline_hint.text() == "Auto-detected outline"
        assert tab.sidebar.outline.topLevelItemCount() == 2
        unit1 = tab.sidebar.outline.topLevelItem(0)
        unit2 = tab.sidebar.outline.topLevelItem(1)
        assert unit1.text(0) == "Unit 1: Cell Biology"
        assert unit2.text(0) == "Unit 2: Genetics"
        assert unit2.child(0).text(0) == "Chapter 2: DNA Replication"

        tab.sidebar._outline_clicked(unit2.child(0), 0)
        app.processEvents()
        assert tab.view.current_page == 2
        win.close()
    finally:
        worker.stop()
        worker.wait(2000)
