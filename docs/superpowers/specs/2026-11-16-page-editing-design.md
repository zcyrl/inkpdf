# Design: page editing — delete pages and insert blank grid pages (2026-11-16)

## Intent

Add document-level page editing to InkPDF, for cutting pages out of a PDF and
building fresh practice paper. The confirmed scope is:

- **Cut whole pages** — delete the current page or a multi-page selection from
  the document.
- **Insert blank pages** — one or more at a chosen position, with a custom
  notebook grid (lined, squared, dotted, graph, staff), page size, margin,
  colour and an optional name/date/title header.

Every page edit is undoable. The original PDF stays untouched; edits remain a
replayable operation stack, and saving writes the final page structure.

Page rotation is deliberately deferred: notes and annotations created before a
rotation keep coordinates in the old display frame, so hit-testing, moving,
erasing and answers-only export would all need per-op coordinate transforms.
View rotation (`Ctrl+Shift+R`) is unaffected.

## Decisions (user-picked)

- Page edits are **operations in the existing undo stream**, not a separate
  virtual page table and not destructive edits to the working PDF.
- "Cutting pages" means **removing whole pages**, not cropping the page area.
- UI surface: a **Page menu** in the app menu plus a **thumbnail context menu**
  with multi-selection.

## Goals

- Delete selected pages with confirmation; refuse to delete every page.
- Insert N blank pages before/after the current page or at the end, focused on
  the first inserted page.
- Generate the grid in the worker from a serializable spec so undo, save,
  reopen and recovery reproduce the same page.
- Keep annotations, typed answers and other content correctly attached when
  pages before them are inserted or removed.
- Refresh the viewer, thumbnails, page count, outline, caches and page
  navigation after a structural edit.
- Ctrl+Z / Ctrl+Shift+Z undo and redo page edits, including restoring deleted
  page content.
- Remember the last used insert-page options in settings.

## Non-goals

- Cropping/trimming page margins, page resizing, page rotation, page reordering,
  page extraction, splitting or merging documents. These can reuse the same
  operation model later; rotation additionally needs per-op coordinate
  translation as described above.
- Editing the PDF file in place. The operation stack and pristine base cache
  remain the source of truth.
- Perfect bookmark renumbering across arbitrary interleaved bookmark edits.
  Bookmarks get a best-effort remap for the page edit that changes them, with
  before/after snapshots stored on that operation for undo/redo.
- Cross-reference links that point at shifted pages. PyMuPDF shifts outline
  targets automatically; outline entries whose target page was deleted are
  dropped during rebuild/save. Internal link targets are left as-is.

## Approaches considered

1. **Page edits as operations in the existing undo stream (chosen).** A delete
   or insert is an `Operation` replayed in order with content ops. Undo
   is the existing "pop and rebuild from the pristine base". Deleted page
   content and annotations come back on undo because they are replayed from the
   base before the delete. Page indices in ops remain creation-time coordinates;
   the GUI translates them to current page numbers for display and hit-testing.
2. **Virtual page table applied only at save.** Rejected: every render, search,
   words, link, thumbnail and annotation request would need index mapping, and
   the mapping would have to persist in the session. More surface for subtle
   bugs than the operation stream.
3. **Mutate the working PDF and snapshot it for undo.** Rejected: breaks the
   pristine-original guarantee; undo of a delete would need whole-document
   snapshots and recovery/save-copy semantics become unclear.

## Operation model

All ops use the existing `session.ops.Operation` envelope. `page` is a
creation-time page index for every op. Page ops are ordinary stack entries, so
undo order is chronological.

### New kinds

```text
page_insert  page = insert_at
             data = {
               count: int,                 # 1..20
               width: float, height: float # points, page box
               grid: {
                 pattern: "blank"|"lined"|"squared"|"dotted"|"graph"|"staff",
                 spacing_mm: float,        # pattern's base spacing
                 margin_mm: float,
                 color: [r,g,b],
                 line_width: float,        # points
                 header: bool,
                 title: str,
                 name_date: bool
               }
             }

page_delete  page = min(indices)
             data = { pages: [int, ...] }  # creation-time indices
```

### Worker application (`pdf_ops.apply_operation`)

- `page_insert`: clamp count/size to sane bounds; `doc.new_page(pno=insert_at,
  width=width, height=height)` count times, drawing the grid on each.
- `page_delete`: deduplicate, sort descending, delete each index in range. If
  the request would remove every page, skip it (the GUI refuses this too).
- Unknown/out-of-range indices are skipped or clamped. The rebuild already
  collects per-op exceptions as warnings.

Because replay is sequential, existing behaviour is preserved: a write/annot
op created before an insert applies to the page that content was on, and the
insert then shifts it. An op created after the insert uses the current index
and is correct. `annot_map` is rebuilt from scratch on every structural rebuild,
so xrefs never go stale.

### Page-index translation in the GUI

Worker replay is correct with creation-time indices, but the GUI must show and
hit-test content on its **current** page. `DocumentTab` keeps
`_op_pages: dict[op_id, int | None]` recomputed from the op stack after every
push/undo/redo/rebuild:

- content op: starts at its stored `page`;
- later `page_insert` before/at that index: shift by `count`;
- later `page_delete` containing the index: mark `None` (deleted);
- later `page_delete` before it: subtract the number deleted below it.

All GUI uses of an op's page must go through `op_page(op)` /
`page_of_op_id(op_id)`:

- `active_write_ops`, `find_write_target`, `select_write_op`, move/resize/
  restyle/edit/delete-write flows;
- `_refresh_annotations`, `_active_annotation_map`, `annotation_at`, recolor
  and delete-annotation flows;
- eraser hit-testing;
- selected-write highlight in `PdfView`.

New rewrite/modify/delete ops are created with the **current page** the user is
acting on, never the target op's stored creation-time page. This keeps replay
correct because those new ops are appended after all page ops that already
shifted the document.

### Bookmarks and outline

- PyMuPDF adjusts the document outline when deleting/inserting pages; the
  worker returns the fresh TOC on rebuild and the sidebar refreshes it.
- `DocumentTab.bookmarks` pages are remapped when a page op is pushed
  (shift below insert/delete; clamp to a surviving page when a bookmarked page
  is deleted). The page op's `data` stores `bookmarks_before` and
  `bookmarks_after` snapshots; undo/redo restores the matching snapshot. This
  is best-effort if the user edits bookmarks between a page op and its undo.
- History (`Back`/`Forward`) is reset to the current page after a structural
  change.

## Grid page drawing

All layout units in the spec are millimetres; `pdf_ops` converts to points with
`72 / 25.4`. Page size is stored in points.

- **Lined** — horizontal rules every `spacing_mm` (default 8 mm).
- **Squared** — full grid every `spacing_mm` (default 5 mm).
- **Dotted** — dotted horizontal and vertical rules every `spacing_mm`
  (default 5 mm), drawn as one batched dashed vector path so a page builds in
  milliseconds.
- **Graph** — minor lines at `spacing_mm / 5`, heavier major lines every
  `spacing_mm` (default 5 mm major, 1 mm minor).
- **Staff** — groups of 5 lines at 2 mm within a stave, staves every 12 mm.
- **Blank** — no marks.

Margins are respected on all four sides. Default colour is soft grey
`#8a8f98`, line width 0.5 pt for minor lines, 0.7 pt for major rules. The
header, when enabled, reserves a band at the top with an optional centred
title (bold Helvetica 12 pt) and a `Name: ______   Date: ______` line
(Helvetica 9 pt), then the grid starts below it. Built-in PDF fonts are used so
a generated page never depends on a system font.

All rules are accumulated in a `pymupdf.Shape` and committed as one path per
colour/width group. Drawing each line and especially each dot separately took
0.1–40 seconds per page; the batched path takes 5–35 ms.

Grid drawing must be deterministic: identical op data produces identical
pages on rebuild/reopen.

### Generated pages and study scanning

`pdf_ops.grid_page_map()` simulates page inserts/deletes over the operation
list and records the final page index of every generated page. The worker uses
it so:

- **lined** pages keep their detected rules — Direct-Write snaps to them;
- **squared, dotted, graph and staff** pages report no answer lines, keeping
  writing free-form instead of snapping to a dense lattice;
- **Scan answer blocks** skips every generated page, so stationery never
  appears as an exam question.

## Insert-page dialog and menu

New `inkipdf/page_dialog.py`:

- Position: before current / after current / at end (anchor page passed in).
- Count: 1–20.
- Page size: match current page (default), A4, US Letter, custom W×H in mm.
- Orientation for fixed sizes: portrait/landscape.
- Paper style: blank, lined, squared, dotted, graph, staff.
- Spacing and margin in mm; colour swatch via `QColorDialog`.
- Header: checkbox, optional title text, name/date row checkbox.
- Live preview widget drawn with QPainter (white page, chosen grid/colour/
  header). No PyMuPDF calls on the GUI thread.
- Last used options persist in a new `Settings.insert_page_defaults` dict
  (saved through the existing TOML writer).

`main_window` adds a **Page** menu after Edit:

- Insert blank page… — `Ctrl+Shift+N`
- Delete current page… (confirmation; no shortcut to avoid clashing with text editing)

Sidebar thumbnails:

- `QListWidget` extended selection (Ctrl/Shift click), existing click-to-jump
  unchanged.
- Custom context menu on the thumbnails: Insert blank page before…, Insert
  blank page after…, Delete N page(s)…. Right-clicking an unselected item
  selects it first, so the action targets what the user pointed at, and the
  menu keeps an existing multi-selection.
- Delete always confirms with the page count and a reminder that Ctrl+Z
  undoes it. The last remaining page cannot be deleted; the action is disabled
  and the model also refuses it.

## Rebuild / refresh plumbing

The worker currently computes page geometry before replaying ops and does not
refresh it after `_rebuild`. Change:

- `_open_document`: replay ops first, then compute `pages`, page count, TOC and
  metadata from the final working doc. Emit the same `open_done` shape.
- `_rebuild`: after replay, refresh `state.pages`, `state.toc`, and emit
  `rebuilt` with `pages`, `page_count`, `toc` (plus warnings). Compute the TOC
  after page ops so PyMuPDF's automatic shifts are included.
- `DocumentTab.push_op`: for `page_*` kinds call `_rebuild(structural=True)`
  instead of incremental `apply_op`; mark a structural rebuild pending and
  disable the viewer/thumbnail interaction until `_on_rebuilt`. The worker
  echoes `structural` on `rebuilt`, so an earlier answer/undo rebuild that is
  still queued cannot clear the pending flag or consume the geometry refresh.
- `_on_rebuilt`: if page structure changed:
  - update `page_count`, call a new `PdfView.replace_pages(pages, keep_page)`
    that rebuilds page items while preserving zoom and mode and clamps the
    current page;
  - invalidate all page-image cache entries for the doc
    (`view.cache.invalidate_doc(doc_id)`);
  - repopulate thumbnails, refresh outline and bookmarks;
  - clear `_words_requested`, `_links_requested`, `lines_cache`,
    `text_lines_cache`, `_thumb_requested`, `_thumb_queue`;
  - clear search state/results and the answer-block list;
  - rebuild the op-page map, refresh annotations, reset history, update the
    status bar and the current tab title;
  - focus the first inserted page or the page replacing a deleted current page;
  - re-enable interaction.

`PdfView.replace_pages(pages, keep_page)` shares item construction with
`set_document` but does not reset zoom, mode or scroll more than needed.
Rendering requests made while a structural rebuild is pending are ignored
(they would hit the old document); the view is re-enabled in `_on_rebuilt`.

## Save / export

- Save already replays `ops` onto a fresh copy of the base, so page ops are
  written into the saved PDF. No extra save format is needed.
- `export_answers` currently maps write ops by stored page index, which is
  wrong once later page ops shift the document. Compute each effective
  write/rewrite op's **final** page by simulating page ops over the op list
  (same shift/delete rules), then draw only those answers onto blank pages
  matching the final page count/sizes.
- Export PNG and print already walk the final worker document and are
  unaffected.

## Edge cases

- Delete every page: refused; keep at least one.
- Delete pages while the current page is in the selection: move to the nearest
  surviving page at or after the deleted range.
- Insert at page 0/end and in single/two-page modes: page items rebuild and
  fit mode is preserved.
- Typed text, ink and highlights on a deleted page disappear with it and come
  back on undo; they are never remapped onto another page.
- Answers hidden (`show_answers=False`): page ops still apply; hidden write
  ops are filtered from replay exactly as today.
- Encrypted base PDFs: replay authenticates before applying ops, as today.
- A session with page ops restored from a sidecar: geometry and page count are
  computed after replay, so thumbnails and navigation match the saved session.
- Multiple structural edits in one session: each is one undo step; bookmarks
  and the op-page map follow the whole chain.

## Tests

New `tests/test_page_edit.py`:

1. `pdf_ops`: delete a middle page, check page count and remaining text;
   deleting all pages is refused.
2. `pdf_ops`: insert two A4 lined pages at index 0, check page count, sizes,
   drawings present, deterministic re-apply.
3. `pdf_ops`: replay content op + insert before it; content lands on the
   shifted page.
4. `DocumentTab` integration (offscreen, worker): push a delete, wait for
   `rebuilt`, verify `page_count`, `view.pages`, sidebar rows and status; undo
   restores page count and content; redo deletes again.
5. Insert from the tab: page count grows, first inserted page is current,
   thumbnails repopulate, save produces a PDF with the new page count.
6. Bookmark remap on delete/insert and snapshot restore on undo/redo.
7. `export_answers` with a write before a page insert produces the answer on
   the shifted final page.
8. Dialog values/preview, settings round-trip, and thumbnail context-menu
   signals for insert and multi-page delete.

Run the full existing suite (57 tests) afterwards; it must stay green.

## Implementation map

- `inkipdf/session/ops.py` — `page_insert_op`, `page_delete_op`
  constructors and `current_page_map` for GUI page translation.
- `inkipdf/pdf_ops.py` — page insert/delete application, grid painter,
  `grid_page_map`, `write_page_map` and TOC sanitising.
- `inkipdf/pdf_thread.py` — replay-before-geometry, rebuilt page payload, TOC
  refresh, export-answer page mapping.
- `inkipdf/document_tab.py` — page commands, op-page map, bookmark snapshots,
  structural rebuild handling, focus/caches/history.
- `inkipdf/viewer/view.py` — `replace_pages`.
- `inkipdf/sidebar.py` — thumbnail multi-select, context menu, page-edit
  signals.
- `inkipdf/page_dialog.py` — insert-page dialog + preview.
- `inkipdf/settings.py` — `insert_page_defaults`.
- `inkipdf/main_window.py` — Page menu and shortcuts.
- `README.md`, this design record — user-facing docs.

## Risks

- The op-page map is the subtle core; every GUI use of `op.page` must be
  audited. Tests must combine a page edit with typed text and annotations both
  before and after it.
- Structural rebuilds are asynchronous. Leaving the view enabled mid-rebuild
  can request renders from the old document; gate interaction until
  `rebuilt` arrives.
- Deleting pages that hold annotations exercises `annot_map` rebuilding;
  always rebuild from the base for `page_*` ops, never apply them incrementally.
- Tile-cache and search/word caches are keyed by page index; they must be
  invalidated or they will show the old page in the new position.
