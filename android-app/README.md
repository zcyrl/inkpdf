# InkPDF for Android

A native Android (Kotlin + Jetpack Compose) edition of the desktop InkPDF app in the
parent directory — a 1:1 replica of its features, themes and session model, adapted
where phones differ from PCs (touch instead of mouse/keyboard, narrow/portrait-first
screens, the on-screen keyboard, SAF storage instead of file paths).

## Build

```bash
cd android-app
./gradlew assembleDebug
./gradlew testDebugUnitTest
adb install app/build/outputs/apk/debug/app-debug.apk
```

Requires JDK 17+, Android SDK 35 (`platforms;android-35`, `build-tools;35.0.0`).

## What maps to what

| Desktop (PyQt6/PyMuPDF) | Android (Compose/PDFBox) |
| --- | --- |
| `pdf_thread.py` single worker thread | `PdfEngine` single-thread executor; every PdfRenderer/PDFBox call runs there |
| PyMuPDF rendering | Android `PdfRenderer` (+ PDFBox fallback renderer for encrypted files) |
| PyMuPDF op application (`pdf_ops.py`) | `PdfBoxOps` — same op kinds, same coordinates model (display space, y down) |
| `<name>.inkpdf.json` sidecar + sha256 base cache + recovery | identical layout/schema in app storage (plus best-effort beside-file copy via SAF) |
| `settings.toml` | SharedPreferences JSON, identical fields/defaults |
| `ui_theme.py` six themes | `theme/InkTheme.kt` — same tokens (light-mocha default) |
| `icons.py` QPainter glyphs | Compose Canvas glyphs in `InkIcons.kt`, same 18-unit geometry |
| `analysis/lines.py` detection | `analysis/Lines.kt` + content-stream `PathCollector`, same thresholds, incl. raster scan for scanned pages |
| Tesseract OCR | ML Kit on-device text recognition → invisible text layer |
| QPrinter | Android print framework via `InkPdfPrintAdapter` |

## Phone adaptations (PC → phone)

- **Layout**: office-suite chrome is kept (header, tool pill, format row, oval tabs,
  status bar) but reflowed: the tool pill and format row scroll horizontally instead
  of wrapping off-screen; low-frequency header actions (Timer, Split, Palette,
  Presentation, Settings) move to the ⋮ overflow; the ☰ menu becomes a full-width
  bottom sheet with the same File/Edit/Page/View/Tools/Go/Help groups.
- **Sidebar**: docked panel at ≥600dp wide (tablet/landscape); overlay drawer with
  scrim in portrait. Section strip gains text labels under the icons.
- **Keyboard accommodation** (the big one): the root column takes the IME inset
  (`adjustResize` + `imePadding`), Direct-Write positions an invisible IME field at
  the caret and auto-scrolls the page so the caret stays above the keyboard, the
  find bar anchors above the keyboard, and every text prompt is an IME-padded sheet
  with a Done action. `Esc` becomes **Done** (commit) / **Back** (finish run or
  cancel edit, following PC semantics); `Tab` becomes the **⤓ Next** format-bar
  button; double-click becomes double-tap; Ctrl/Shift-click multi-select becomes
  long-press multi-select in Pages.
- **Gestures**: two fingers always pinch-zoom/pan and cancel the in-progress tool
  gesture; one finger pans (Scroll), selects/drag-selects (Select), or drives the
  active tool. Single-page/two/book paging swipes between units.
- **Split view**: the desktop's second tiled window becomes two panes (side-by-side
  in landscape/wide, stacked in portrait) with the same synced-scroll setting.
- **Files**: SAF pickers replace paths (Open, Save a copy, exports, PNG directory,
  mark scheme); PDFs also open via VIEW/SEND intents, and recent files persist
  across restarts. Drag-and-drop is replaced by those intents.
- **Shortcuts dialog** becomes **Gestures & shortcuts**; external keyboards still
  get the PC shortcuts (W/S/H…, Ctrl+F/Z/S/O…, F5/F11/F9/F12, arrows).
- **Progressive glass blur** is dropped for perf; the same translucent theme tokens
  are used without backdrop blur.
- **Edit-text masking** paints the resolved page background over the old glyphs
  (paper-whiteout) instead of a true PDF redaction, so the masked text remains in
  the text layer underneath (documented trade-off of the Android PDF stack).
- **Stamps/Freetext** are drawn as appearance streams on markup annotations so
  they render in every reader.
- **Zoom %** is relative to fit-width (the phone default), presets 25–400%.

## Features (parity checklist)

Direct-Write with answer-line snapping, wrapping, block jumps, bundled
handwriting fonts (all 13), ink presets, realism jitter, bold/italic/underline/
strikeout/highlight shading, align/spacing/lists/case/symbols; style-matched
Edit text with font/background resolution and width compression; eyedropper;
selection (word/line via double/triple tap, drag range) + copy; highlight/
underline/strikeout/squiggly/sticky/free-text/ink/shapes/stamp; eraser (session
content only); unlimited undo/redo; continuous/single/two/book layouts, fit
width/page, 10–1200% zoom, rotate view, invert/sepia page modes, presentation
and fullscreen; thumbnails (multi-delete), outline (embedded + auto-detected),
bookmarks, annotations list (delete/recolour/move), search results, answer-block
scan; tabs, recent files, remembered page/zoom; internal/external links with
history; page insert (blank/lined/squared/dotted/graph/staff + header + preview)
and delete; forms; OCR; exam timer; mark-scheme split; show/hide & clear answers;
word count; command palette; document properties; print, PNG export, flattened
export, answers-only export, snapshot-to-clipboard; six themes.
