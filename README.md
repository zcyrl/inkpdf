# InkPDF

A fast Linux PDF reader for exam papers and handwritten notes, built with PyQt6 and
PyMuPDF. It supports ordinary reading/annotation, a **Direct-Write** mode that lets you
type straight onto printed answer lines in a handwriting font, and **Edit text** mode
that replaces existing PDF text while matching its font, size, colour and background.

## Install

Arch Linux packages used by the app:

```bash
sudo pacman -S --needed python-pyqt6 python-pymupdf python-fonttools python-numpy tesseract
```

Create the project environment (or use an existing Python 3.12+ environment):

```bash
cd /home/vom/inkpdf
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e .
```

`pymupdf` and `fonttools` can also be installed inside the venv with
`.venv/bin/pip install pymupdf fonttools` if the distro packages are unavailable.
OCR needs `pytesseract` and Pillow:

```bash
.venv/bin/pip install -e '.[ocr]'
```

## Run

```bash
cd /home/vom/inkpdf
.venv/bin/python -m inkipdf file.pdf
# or, after pip install -e .
.venv/bin/inkpdf file.pdf
```

Both `python -m inkipdf` (the main package) and `python -m inkpdf` (a tiny
compatibility alias) work. `--page N` opens at page N. PDFs can also be opened from the File menu,
recent-files list, drag-and-drop, or the command line.

## Install as a desktop app

```bash
cd /home/vom/inkpdf
./packaging/install-desktop.sh
```

This installs a launcher in `~/.local/share/applications/inkpdf.desktop`, the
hand-drawn orange fountain-pen icon into the user's hicolor theme at every common
size (plus SVG), a `~/.local/bin/inkpdf` command, and refreshes the desktop/icon
caches. InkPDF then appears in the application launcher and opens PDFs from the
file manager through its PDF MIME association.

The icon is also bundled in `inkipdf/assets/icons/` and is set as the Qt window
icon, so it works even when the desktop theme is not refreshed yet.

## Test

```bash
cd /home/vom/inkpdf
.venv/bin/python -m pytest -q
.venv/bin/python tests/make_samples.py
```

`tests/make_samples.py` writes the deterministic fixtures used by the test suite to
`tests/samples/` (dotted text lines, vector dashed/dotted lines, thin rectangles, a
dark notes page with an embedded subset font, and a rotated page).

## Reading

- Continuous, single-page, two-page and book layouts; fit width/page; 25–800 % zoom;
  rotate-view action.
- Thumbnails, outline, bookmarks, annotation list, search results and answer-block
  jump list in the sidebar.
- Search with case/whole-word toggles, result list and all-matches highlighting.
- Text selection with word/line/paragraph multi-click, Shift+click extension and copy.
- Page editing: delete pages or insert blank notebook pages for fresh practice paper —
  right-click a thumbnail (Ctrl/Shift-click selects several) or use the Page menu.
  Undo restores deleted content; saved PDFs contain the new page structure.
- Internal links, external URLs, file links, back/forward page history, remembered page
  and zoom per file, tabs, recent files and drag-and-drop.
- Office-suite layout: ☰ app menu (all Ctrl shortcuts unchanged), header bar with the
  centred document title, an icon tool row with a wrapping layout (no collapse chevron),
  and page/zoom controls in the status bar. All icons are vector glyphs drawn from the
  active theme's palette at 4× and downsampled for crisp edges (`inkipdf/icons.py`).
- Six UI themes — Light Mocha, Light, Dark Mocha, Dark, Nord, Sepia Paper — switched live
  from the header theme button, the View menu or Settings; Light Mocha is the default.
- Inverted/sepia page modes, presentation (F5), fullscreen (F11), reading ruler.
- Page forms (text, checkbox, radio, dropdown), OCR for scanned pages, printing,
  PNG export, flattened-PDF export, “answers only” export (typed writing, ink,
  shapes and notes), and a snapshot-region tool that puts a dragged page region
  on the clipboard.

## Writing and editing

- **W**: Direct-Write. Click an answer line and type; the text is laid out on the line,
  wraps onto the following answer line, and is committed as real, selectable PDF text
  with an embedded font. Esc finishes the run. Tab / Shift+Tab move to the next or
  previous group of answer lines, Ctrl+S saves without losing the caret, and accents work
  through dead keys, Compose and input methods. Clicking your own writing again re-opens
  it for editing.
- **E**: Edit text. Double-click an existing text line, edit it in place, Enter commits
  and Esc cancels. Ink colour, font and background are resolved from the page; the old
  text is masked with a redaction whose fill matches the page background, then the new
  text is written at the original baseline with spacing/width compression when needed.
- **I**: Eyedropper. Click text to copy its font/size/colour into the writing style, or
  click empty space to pick a pixel colour.
- Ink toolbar popover: bundled Caveat, Patrick Hand, Kalam and Homemade Apple fonts,
  blue/black/pencil/red presets, custom colour, size and optional realism jitter.
- Annotations: highlight, underline, strikeout, squiggly, sticky notes, free text,
  freehand ink, lines/arrows, rectangles, ellipses and an approved stamp. `Alt+drag`
  moves an annotation; the Notes sidebar can delete or recolour one. Ctrl+Z /
  Ctrl+Shift+Z undo and redo every edit.
- **G**: Eraser. Click or drag over anything added in the session — typed answers,
  ink strokes, shapes, highlights, notes — to remove it. Only session content is
  erased; the original PDF is untouched and every removal is undoable.

## Page editing

- **Cut pages:** right-click a thumbnail in the Pages panel and choose
  **Delete page…**; Ctrl/Shift-click selects several thumbnails first. The Page menu
  deletes the current page. Deletion asks for confirmation, always leaves at least one
  page, and Ctrl+Z restores the page, its writing and its annotations.
- **Insert blank pages:** right-click a thumbnail and choose insert before/after, or use
  **Page → Insert blank page…** (`Ctrl+Shift+N`). Choose the position, number of pages,
  page size (match the current page, A4, US Letter or custom millimetres), orientation,
  paper style — blank, lined, squared, dotted, graph or music staff — spacing, margin,
  line colour and an optional title/name/date header. The dialog has a live preview and
  remembers the last options used.
- The new pages are ordinary PDF pages: they scroll, print, export, accept handwriting,
  annotations and form edits. Lined pages snap handwriting to their rules; the dense
  squared/dotted/graph/staff patterns stay free-form, and answer-block scanning ignores
  generated stationery pages.
- Page structure edits are operations like every other edit: undo/redo, save, reopen and
  crash recovery all rebuild the same pages. Saved bookmarks shift with the pages and
  are restored when the edit is undone.

## Study tools

- Exam timer (Ctrl+T) with pause/reset/configurable minutes and warning colours.
- Open a mark scheme side by side; page navigation is synced when enabled in Settings.
- Hide all written answers for a clean practice paper, or clear them in one step.
- Scan answer blocks into the Questions sidebar for per-question jumps.
- OCR a scanned page into an invisible text layer so selection/search work.

## Shortcuts

| Key | Action |
| --- | --- |
| W / S / H / U / X / N / D / E / I / G | write, select, highlight, underline, strikeout, note, draw, edit text, eyedropper, eraser |
| Ctrl+T | exam timer |
| Ctrl+K | command palette (search every action, a page number or a recent file) |
| F1 | keyboard cheat sheet (built from the live shortcuts) |
| ← / → | previous / next page |
| Ctrl+F / Ctrl+G | find / go to page |
| Ctrl+Shift+N | insert blank page |
| Ctrl+S / Ctrl+Shift+E | save / export a flattened copy |
| Ctrl+P | print |
| Ctrl+Z / Ctrl+Shift+Z | undo / redo |
| Ctrl+O / Ctrl+W / Ctrl+Q | open / close tab / quit |
| Ctrl+Tab | next tab |
| Ctrl+1 / Ctrl+2 / Ctrl+0 | fit width / fit page / actual size |
| Ctrl+scroll or Ctrl++/− | zoom |
| F5 / F11 / F9 | presentation / fullscreen / sidebar |
| Ctrl+Shift+L or F12 | show detected answer lines |
| Alt+1..4 | ink presets while writing |
| Ctrl+[ / Ctrl+] | handwriting size while writing (Ctrl+= / Ctrl+- always zoom) |
| Alt+Left/Right | page history |

## Session model

The original PDF is never edited in place by an operation. On first open a pristine copy
is kept under `~/.cache/inkpdf/<sha256>/base.pdf`. Edits (write runs, text replacements,
annotations, form values and page inserts/deletes) are stored as an operation list next
to the PDF as `<name>.inkpdf.json`. Reopening restores the operations on top of the pristine base so
they stay editable. Ctrl+S writes the sidecar and a baked PDF (a one-time `.bak` is made);
a recovery file is autosaved every 30 s and offered after a crash. If the sidecar or base
cache is missing, the baked PDF opens as ordinary page content.

Settings live in `~/.config/inkpdf/settings.toml`.

## Architecture

- `inkipdf/pdf_thread.py` — the single QThread that owns every `pymupdf.Document`.
  The GUI sends jobs and receives QImages, words, links, search hits and operation
  results through signals. Render generations and tokens discard stale work.
- `inkipdf/page_dialog.py` — insert-blank-pages dialog with a live QPainter grid preview.
- `inkipdf/pdf_ops.py` — operation application, including page insert/delete and the
  notebook-grid painter (batched vector paths for speed).
- `inkipdf/viewer/` — QGraphicsView viewer, page items, word selection, search models,
  LRU image cache.
- `inkipdf/analysis/` — answer-line detection, text-style extraction, background/font
  resolution.
- `inkipdf/tools/typing_engine.py` — text buffer, undo and line layout (no Qt);
  `typing_base.py` adds the keyboard/mouse handling Write and Edit text share.
- `inkipdf/tools/` — select, markup, ink, shapes, notes, Direct-Write, edit-text and
  eyedropper tools.
- `inkipdf/session/` — operations, undo stack, sidecar/recovery storage.
- `inkipdf/assets/fonts/` — bundled handwriting TTFs.

## Known limitations

- Page editing covers delete and blank-page insert; rotating, cropping, reordering,
  extracting and merging pages are not implemented yet.
- Bookmark renumbering around page edits is best-effort if bookmarks are changed
  between a page edit and its undo.
- Text editing is per line; there is no paragraph reflow in this version.
- The split view opens the mark scheme in a second, tiled window rather than an internal
  pane.
- Annotation resize handles are not implemented; annotations can be moved, recoloured
  and deleted.
- Very high zoom uses a high-resolution full-page render with a memory cap rather than
  an explicit tile grid.
- OCR quality and column order depend on Tesseract and PyMuPDF’s text extraction.
