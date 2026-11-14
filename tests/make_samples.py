"""Deterministic PDF sample generator for InkPDF automated tests."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pymupdf

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = Path(__file__).resolve().parent / "samples"
KALAM_FONT_PATH = ROOT_DIR / "inkipdf" / "assets" / "fonts" / "Kalam-Regular.ttf"

_FIXED_METADATA = {
    "producer": "InkPDF Sample Generator",
    "creator": "InkPDF",
    "creationDate": "D:20260101000000Z",
    "modDate": "D:20260101000000Z",
}

_KEY_ALIASES: dict[str, str] = {
    "a": "a",
    "a_dotted_text": "a",
    "dotted_text": "a",
    "exam_dotted_text": "a",
    "dotted": "a",
    "text_dotted": "a",
    "b": "b",
    "b_vector_dashed": "b",
    "vector_dashed": "b",
    "vector_dotted": "b",
    "exam_vector_dashed": "b",
    "vector": "b",
    "dashed": "b",
    "c": "c",
    "c_thin_rects": "c",
    "thin_rects": "c",
    "exam_thin_rects": "c",
    "thin_rectangles": "c",
    "rects": "c",
    "d": "d",
    "d_dark_notes": "d",
    "dark_notes": "d",
    "dark": "d",
    "dark_notes_subset": "d",
    "e": "e",
    "e_rotated": "e",
    "rotated": "e",
    "rotated_90": "e",
}


class SamplePaths(dict[str, Path]):
    """Dictionary of sample paths supporting both short ('a'..'e') and descriptive keys."""

    def _resolve_key(self, key: str) -> str:
        if super().__contains__(key):
            return key
        return _KEY_ALIASES.get(key.lower(), key)

    def __getitem__(self, key: str) -> Path:
        return super().__getitem__(self._resolve_key(key))

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return super().__contains__(self._resolve_key(key))

    def get(self, key: str, default: Path | None = None) -> Path | None:  # type: ignore[override]
        resolved = self._resolve_key(key)
        return super().get(resolved, default)

    def __iter__(self) -> Iterator[str]:
        return super().__iter__()


def _save_deterministic(doc: pymupdf.Document, path: Path) -> Path:
    """Save a PDF document deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.set_metadata(_FIXED_METADATA)
    doc.save(str(path), garbage=3, deflate=True, no_new_id=True)
    doc.close()
    return path


def build_sample_a(path: Path) -> Path:
    """(a) Fake exam paper using dotted answer lines made of '.' text."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)

    page.insert_text(
        (72.0, 64.0),
        "INKPDF PAST PAPER - SECTION A (TEXT DOTTED LINES)",
        fontsize=14.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )

    page.insert_text(
        (72.0, 108.0),
        "1. Explain how virtual memory page tables translate linear addresses: [4 marks]",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )
    dots = "." * 145
    for i in range(4):
        y = 140.0 + i * 24.0
        page.insert_text((72.0, y), dots, fontsize=11.0, fontname="helv", color=(0.2, 0.2, 0.2))

    page.insert_text(
        (72.0, 270.0),
        "2. State two reasons why copy-on-write reduces fork() overhead: [2 marks]",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )
    for i in range(4):
        y = 302.0 + i * 24.0
        page.insert_text((72.0, y), dots, fontsize=11.0, fontname="helv", color=(0.2, 0.2, 0.2))

    return _save_deterministic(doc, path)


def build_sample_b(path: Path) -> Path:
    """(b) Fake exam paper with vector dotted and dashed answer lines."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)

    page.insert_text(
        (72.0, 64.0),
        "INKPDF PAST PAPER - SECTION B (VECTOR DOTTED & DASHED LINES)",
        fontsize=14.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )
    page.insert_text(
        (72.0, 108.0),
        "1. Describe the role of the translation lookaside buffer (TLB):",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )

    shape = page.new_shape()
    # Block 1: 4 vector dotted lines (1.5 pt segment, 3.0 pt gap < 6 pt).
    for i in range(4):
        y = 140.0 + i * 24.0
        x = 72.0
        while x + 1.5 <= 523.0:
            shape.draw_line((x, y), (x + 1.5, y))
            x += 4.5

    page.insert_text(
        (72.0, 270.0),
        "2. Compare write-through and write-back cache policies:",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )

    # Block 2: 4 vector dashed lines (5.0 pt segment, 4.0 pt gap < 6 pt).
    for i in range(4):
        y = 302.0 + i * 24.0
        x = 72.0
        while x + 5.0 <= 523.0:
            shape.draw_line((x, y), (x + 5.0, y))
            x += 9.0

    shape.finish(color=(0.15, 0.15, 0.15), width=0.8)
    shape.commit()

    return _save_deterministic(doc, path)


def build_sample_c(path: Path) -> Path:
    """(c) Fake exam paper with thin-rectangle (< 1.5 pt tall) answer lines."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)

    page.insert_text(
        (72.0, 64.0),
        "INKPDF PAST PAPER - SECTION C (THIN RECTANGLE LINES)",
        fontsize=14.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )
    page.insert_text(
        (72.0, 108.0),
        "1. Derive the time complexity of merge sort on N elements:",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )

    shape = page.new_shape()
    for i in range(4):
        y = 140.0 + i * 24.0
        shape.draw_rect(pymupdf.Rect(72.0, y - 0.4, 523.0, y + 0.4))

    page.insert_text(
        (72.0, 270.0),
        "2. Explain why quicksort is in-place whereas standard merge sort is not:",
        fontsize=11.0,
        fontname="helv",
        color=(0.0, 0.0, 0.0),
    )
    for i in range(4):
        y = 302.0 + i * 24.0
        shape.draw_rect(pymupdf.Rect(72.0, y - 0.4, 523.0, y + 0.4))

    shape.finish(fill=(0.1, 0.1, 0.1), color=None)
    shape.commit()

    return _save_deterministic(doc, path)


def build_sample_d(path: Path) -> Path:
    """(d) Dark-themed notes page with white text and subset-embedded Kalam font."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)

    # Dark background fill: RGB (24, 26, 32)
    shape = page.new_shape()
    shape.draw_rect(page.rect)
    shape.finish(fill=(24.0 / 255.0, 26.0 / 255.0, 32.0 / 255.0), color=None)
    shape.commit()

    fontfile = str(KALAM_FONT_PATH) if KALAM_FONT_PATH.is_file() else None
    lines = [
        (72.0, 96.0, 18.0, "Dark Mode Study Notes - Lecture 4"),
        (72.0, 140.0, 14.0, "Key invariant: every red-black tree path has equal black height."),
        (72.0, 172.0, 14.0, "Rotations preserve the binary search tree ordering property."),
        (72.0, 204.0, 14.0, "Amortized rebalancing after insertion takes O(1) rotations."),
    ]
    for x, y, size, text in lines:
        page.insert_text(
            (x, y),
            text,
            fontsize=size,
            fontname="Kalam",
            fontfile=fontfile,
            color=(1.0, 1.0, 1.0),
            set_simple=True,
        )

    doc.subset_fonts()
    return _save_deterministic(doc, path)


def build_sample_e(path: Path) -> Path:
    """(e) 90-degree rotated page with text."""
    doc = pymupdf.open()
    page = doc.new_page(width=595.0, height=842.0)
    page.set_rotation(90)

    fontfile = str(KALAM_FONT_PATH) if KALAM_FONT_PATH.is_file() else None
    entries = [
        ((72.0, 96.0), 16.0, "Rotated Landscape Diagram Page (90 Degrees)"),
        ((72.0, 136.0), 12.0, "All coordinates in the viewer are normalized to page.rect display space."),
        ((72.0, 168.0), 12.0, "Selecting and editing this line preserves its rotated baseline."),
    ]
    for (x, y), size, text in entries:
        pt = pymupdf.Point(x, y) * page.derotation_matrix
        page.insert_text(
            pt,
            text,
            fontsize=size,
            fontname="Kalam" if fontfile else "helv",
            fontfile=fontfile,
            color=(0.05, 0.05, 0.05),
            rotate=90,
        )

    return _save_deterministic(doc, path)


def build_all(force: bool = False) -> dict[str, Path]:
    """Generate all 5 sample PDFs in tests/samples/ and return a mapping of sample keys to paths."""
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    builders = {
        "a": ("a_dotted_text.pdf", build_sample_a),
        "b": ("b_vector_dashed.pdf", build_sample_b),
        "c": ("c_thin_rects.pdf", build_sample_c),
        "d": ("d_dark_notes.pdf", build_sample_d),
        "e": ("e_rotated.pdf", build_sample_e),
    }
    result = SamplePaths()
    for key, (filename, builder) in builders.items():
        target = SAMPLES_DIR / filename
        if force or not target.exists():
            builder(target)
        result[key] = target
    return result


if __name__ == "__main__":
    paths = build_all(force=True)
    for sample_key, sample_path in paths.items():
        print(f"{sample_key}: {sample_path}")
