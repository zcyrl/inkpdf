# SPEC: InkPDF, a fast Linux PDF reader with direct-write mode and style-matched text editing

You are building a desktop PDF reader/editor for Arch Linux (Wayland first, X11 must work too). Work milestone by milestone (see the end). Never leave placeholders or TODO stubs in finished milestones. Run the app after every milestone and fix errors before moving on.

## 1. Fixed tech stack
- Python 3.12+, PyQt6 (QGraphicsView-based viewer), PyMuPDF >= 1.24 (`import pymupdf`), fontTools, numpy, Pillow (optional), pytesseract (optional OCR).
- Packaging: single `pyproject.toml`, entry point `inkpdf`, run with `python -m inkipdf`. Use the system packages (pacman), and a venv with `--system-site-packages` if extras are needed.
- Type hints everywhere, small modules (<400 lines each), no giant files. Use dataclasses for models.

## 2. Architecture
inkpdf/
  app.py (QApplication, args, theme)
  main_window.py (menus, toolbars, sidebar, tabs)
  pdf_thread.py (single owner of all PyMuPDF calls)
  viewer/ (view.py, page_item.py, tile_cache.py, selection.py, search.py)
  tools/ (base.py, select.py, highlight.py, draw.py, shapes.py, note.py, write.py, edit_text.py, eyedropper.py)
  analysis/ (lines.py, text_style.py, fonts.py, background.py)
  session/ (ops.py, undo.py, store.py)
  assets/fonts/ (handwriting TTFs)
  tests/ (make_samples.py + pytest tests)

CRITICAL threading rule: PyMuPDF Documents are not thread-safe. ALL PyMuPDF calls live on ONE dedicated worker thread (QThread with a job queue). The GUI thread never touches a Document; it sends jobs and receives results through signals (QImage, word lists, detected lines, search hits). Cancel stale render jobs when the user scrolls or zooms.

## 3. Performance rules (a 250-page PDF must feel instant)
- Open in under 300 ms: load metadata and page sizes only, render lazily.
- Render only visible pages plus 2 pages ahead and behind. Show a fast low-res placeholder first, then the sharp render. Render at devicePixelRatio for HiDPI.
- LRU pixmap cache with a configurable memory budget (default 512 MB). Tile pages when zoom is above 200%.
- Convert pixmaps to QImage with `QImage(pix.samples, w, h, pix.stride, Format_RGB888)` and `.copy()` it so the buffer stays valid.
- Cache per-page words, lines, and drawings after the first analysis, and invalidate that cache when the page is edited.
- Smooth kinetic scrolling, touchpad pinch-zoom, Ctrl+scroll zoom.
- Handle page rotation: use `page.rotation` and `page.derotation_matrix` when converting between view and PDF coordinates.

## 4. Standard reader features (must match Okular and more)
- Continuous scroll, single page, two-page, and book view; fit width, fit page, 25-800% zoom; rotate view.
- Sidebar tabs: thumbnails, outline/TOC, bookmarks, annotations list, search results.
- Search (Ctrl+F): all matches highlighted, next/previous, case and whole-word toggles, result count, match list in the sidebar.
- Go to page (Ctrl+G), back/forward history, clickable internal and external links, remember the last page and zoom per file.
- Tabs for multiple PDFs, recent files, drag-and-drop open, open from the CLI (`inkpdf file.pdf`).
- Dark mode UI plus an "invert page colors" toggle, plus a sepia/paper mode. Presentation mode (F5), fullscreen (F11).
- Print (QPrinter), save a copy, export pages as PNG, copy a page region as an image (snapshot tool).
- Fill AcroForm fields (text, checkbox, radio, dropdown).
- Document properties dialog, and a password prompt for encrypted PDFs.
- Keyboard: arrows, PgUp/PgDn, Space, Home/End, optional vim keys (j/k/gg/G) toggle in settings.
- Settings stored in ~/.config/inkpdf/settings.toml.

## 5. Text layer: selection, copy, search
- On page load, cache `page.get_text("words")` plus block/line numbers. Selection maps the drag rectangle to words in reading order (handle multi-column correctly).
- Double-click selects a word, triple-click a line, quadruple-click a paragraph. Shift+click extends.
- Selected text gets a translucent blue overlay. Ctrl+C copies clean text (dehyphenate line breaks optionally).
- Right-click menu on a selection: Copy, Highlight (color submenu), Underline, Strikeout, Squiggly, Edit text, Search selection, Add note.
- If a page has no text layer (scanned), offer OCR with tesseract in the background and create an invisible text layer so selection and search work.

## 6. Annotations (real PDF annotations so other readers show them)
- Highlight, underline, strikeout, squiggly (use `add_highlight_annot` etc. with quads from the selection), with a color palette and opacity.
- Sticky note (popup), free text, ink/freehand with pressure-free smoothing, line, arrow, rectangle, ellipse, stamps.
- Select, move, resize, recolor, delete any annotation. The annotation list sidebar jumps to the annotation.
- Unlimited undo/redo (Ctrl+Z / Ctrl+Shift+Z) across all tools.

## 7. SIGNATURE FEATURE: Direct-Write mode (type straight onto answer lines, NO text boxes)
Goal: the user opens a past paper, presses W, clicks on a blank answer line, and just types. Text appears on the line as if handwritten. No boxes, no dialogs, no handles while typing.

7.1 Automatic answer-line detection (analysis/lines.py), run lazily per page in the worker thread:
  a) Vector lines: scan `page.get_drawings()` for horizontal segments (|dy| < 0.6 pt) longer than 40 pt, and for rectangles thinner than 1.5 pt. Dotted and dashed lines are often drawn as MANY tiny segments, so merge collinear segments with the same y (tolerance 0.8 pt) and gaps smaller than 6 pt into one line.
  b) Text-drawn lines: spans where >= 70% of characters are '.', '_', '…', '-', or '—' and the length >= 8 chars. Use the span bbox as the line.
  c) Group lines into answer blocks: consecutive lines with similar x-extent and vertical gaps within 1.4x the median pitch. Store the pitch per block.
  d) Return `AnswerLine(page, x0, x1, y, block_id, pitch)`. Add a debug overlay (F12) drawing detected lines in magenta and word boxes in cyan, so detection can be verified visually.

7.2 Click behavior:
  - Find the nearest line within 14 pt vertically and inside [x0-6, x1+6] horizontally. Snap the baseline to about `line.y - 1.5 pt`, and start x at the click x clamped to the line.
  - If no line is near, place the baseline at the click position (free placement). Still no box.
  - Clicking on already-written text re-opens it for editing.

7.3 Typing behavior (a thin blinking caret is the only UI):
  - Characters appear live, rendered with the chosen handwriting font.
  - Auto-wrap: when text passes x1 of the line, continue on the next line of the same block (or the next pitch step below if none).
  - Enter = move to the start of the next line in the block. Shift+Enter = new row below at free pitch.
  - Up/Down move the caret between lines, Left/Right/Home/End, Backspace and Ctrl+Backspace (delete word) work across line joins, Delete works.
  - Tab = jump to the first line of the next answer block (next question). Shift+Tab goes back.
  - Esc ends typing. The undo unit is one typing run.
  - Default font size = block pitch x 0.7 so letters sit inside the line spacing. Ctrl+Plus/Minus changes the size and a setting makes the size persistent.
  - Overlay rendering uses QFont with the same TTF, `PreferNoHinting`, so on-screen layout matches what gets saved. After commit, burn into the page and re-render the tile so WYSIWYG is exact.

7.4 Handwriting look (toolbar popover):
  - Fonts: all TTFs in assets/fonts/ and ~/.local/share/fonts/ filtered by a "handwriting" tag list (Caveat, Patrick Hand, Kalam, Homemade Apple), with live preview.
  - Ink presets: ballpoint blue (#1a3fb5), black gel, graphite/pencil gray with slight transparency, red (marking). Alt+1..4 switch quickly. Custom color picker.
  - Optional realism toggle (off by default): +-0.4 pt baseline jitter, +-1.5% size jitter, +-1.5 degree rotation, tiny letter-spacing variance, slight slant. Implement via per-glyph placement with a seeded RNG so re-saving gives identical output.

7.5 Saving writes: draw with `pymupdf.TextWriter` + `pymupdf.Font(fontfile=...)` so the font is embedded and the text is real, selectable text. Honor page rotation with the derotation matrix.

## 8. SIGNATURE FEATURE: Edit existing text with font/color/size matching
Goal: the user selects existing text (or presses E and double-clicks a line), edits it in place, and the result is visually indistinguishable from the original.

8.1 Analyze (analysis/text_style.py): use `page.get_text("dict")` and read from each span: `font`, `size`, `color` (sRGB int to RGB), `flags` (bit1 = italic, bit4 = bold, bit3 = monospaced, bit2 = serif), `origin` (the exact baseline start), `bbox`, `ascender/descender`. Also read the character spacing and horizontal scale where possible.
8.2 Font resolution (analysis/fonts.py), in this order:
  1. `page.get_fonts()` + `doc.extract_font(xref)`. Strip the subset prefix (e.g. "ABCDEF+") for the family name. Use fontTools to check whether the embedded font has glyphs for every new character. If yes, reuse it directly.
  2. If it's a subset missing glyphs, search the system for the same family with `fc-list` / `fc-match "Family:weight=:slant="`, and use the full font file if found.
  3. Otherwise fall back to the closest match by family + bold/italic/mono/serif flags among installed fonts, finally to bundled Noto Sans / DejaVu. Tell the user via a small status-bar message which font was used.
8.3 Background resolution (analysis/background.py): the notes PDFs may be dark themed, so never assume white. Find the filled rectangle/path under the span via `get_drawings()` (the topmost fill that contains the span bbox) and use its color. Fall back to the median color of the rendered pixels around the bbox, excluding text pixels. Handle gradients and images by sampling a thin strip left and right of the text.
8.4 Replace pipeline: (1) mask the old text with `add_redact_annot(bbox, fill=background)` then `apply_redactions(images=PDF_REDACT_IMAGE_NONE, graphics=PDF_REDACT_LINE_ART_NONE)` so images and background art are not damaged; (2) write the new text with TextWriter at the original `origin` with the resolved font, size, color, and bold/italic. If the new text is wider than the old, compress the spacing up to -6%, then scale up to -8% horizontally, then warn. Keep the baseline identical.
8.5 UX: double-click a line in Edit mode and edit it in place (caret on the page, live preview, Enter commits, Esc cancels). Edits are per line; mention the limitation of no paragraph reflow in v1 and add best-effort paragraph re-wrap as a later milestone.

## 9. Style eyedropper (I)
Click any text on the page and copy its font, size, color, and bold/italic into the current Write/Edit style so new text matches it exactly. Also a pixel color picker for backgrounds.

## 10. Session and saving model (non-destructive)
- Keep the original PDF untouched in a cache dir (~/.cache/inkpdf/<sha256>/base.pdf) and store every write run, text edit, and annotation as an operation list in a sidecar `<name>.inkpdf.json`. Ops carry ids so they stay re-editable after closing and reopening.
- Ctrl+S: save the sidecar and write a baked PDF to the file (incremental save when possible; make a one-time `.bak` first). Autosave to a recovery file every 30 s and offer recovery after a crash.
- Reopening a file that has a sidecar and cached base restores everything as editable. If the cache is missing, the file still opens normally, with the baked content as plain page content.
- Ctrl+E: export a flattened PDF. Also export "answers only" as a separate PDF and a PNG per page.
- Use `garbage=3, deflate=True` on full saves, and warn when a font cannot be embedded.

## 11. Extra features for studying with past papers
- Exam timer: countdown overlay (configurable minutes, e.g. 105 min), color changes in the last 10 minutes, pause/resume.
- Split view: open the paper and its mark scheme side by side with optional synced page scrolling.
- Toggle visibility of all written answers (to practice again on a clean paper) and a one-click "clear my answers".
- Per-question jump list built from detected answer blocks, plus a quick marks tally note in the margin.
- Optional reading ruler/line focus and a distraction-free mode.

## 12. UI and shortcuts
- Clean dark UI following the system palette, a compact toolbar, collapsible sidebar (F9), status bar showing page, zoom, mode, and active font.
- W write, S select/browse, H highlight, U underline, X strikeout, N note, D draw, E edit text, I eyedropper, T timer, Ctrl+Shift+I invert, F12 debug overlay, Ctrl+Tab next tab.

## 13. Edge cases that must work
Rotated pages, mixed page sizes, encrypted PDFs, PDFs with no text layer, huge PDFs (500+ pages), RTL text, ligatures, very small or large fonts, documents with the same fonts subset-embedded, pages with transparent backgrounds, and cancellation of renders on fast scrolling.

## 14. Tests
tests/make_samples.py generates sample PDFs: (a) a fake exam paper with dotted lines made of '.' text, (b) with vector dotted/dashed lines, (c) with thin-rectangle lines, (d) a dark-themed notes page with embedded subset fonts, (e) a rotated page. pytest checks: line detection counts, snapping position, round-trip save/reload, style matching (font name, size, color equal after an edit), and no crashes on the edge cases.

## 15. Milestones (stop after each, tell me how to test it)
M1: App shell, async rendering, scroll/zoom, thumbnails, outline, page jump, open files and tabs, dark mode, remember position.
M2: Text layer: selection, copy, search with highlights, links.
M3: Annotations (highlight/underline/strike/notes/ink/shapes) + undo/redo + sidecar session model + save.
M4: Answer-line detection + Direct-Write mode with fonts, colors, wrapping, keys, debug overlay, saving into the PDF.
M5: Text analysis + Edit text with font/color/background matching + eyedropper.
M6: Study extras (timer, split view with mark scheme, toggle answers, forms, OCR, print, presentation, export).
M7: Performance profiling on a 500-page PDF, polish, settings dialog, packaging, README with install and run commands.

## 16. Agent rules
- Do not rewrite whole files to fix small bugs, make targeted edits.
- After each milestone: run the app, run pytest, show me the exact terminal commands to launch and test.
- If a PyMuPDF API differs from what you expect, check `help(pymupdf.Page.<method>)` in a Python shell instead of guessing.
- If you hit a blocker, state it plainly and propose the smallest workaround.
