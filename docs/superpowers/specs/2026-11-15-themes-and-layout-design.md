# Design: office-suite theme system and layout rearrangement (2026-11-15)

## Intent

Restyle InkPDF's whole Qt chrome to the calm office-suite look from the user's
ONLYOFFICE reference screenshots, add a proper theme system (6 themes,
Light Mocha default), and rearrange the layout to match the references:
header bar with centred document title, tools row, left navigation panel,
page/zoom controls in the status bar.

## Decisions (user-picked)

- Default theme: **Light Mocha** (warm cream, like the lighthouse-doc screenshot).
- Line-up: **Core 4 + 2 extras** — Light Mocha, Light, Dark Mocha, Dark, Nord, Sepia Paper.
- Layout: rearranged, not just recoloured.

## Approaches considered

1. **One stylesheet per theme** (copy-paste variations) — rejected: six near-identical
   50-line blocks to keep in sync.
2. **Token-driven template** (chosen) — one `string.Template` stylesheet filled from a
   `Theme` dataclass of colour tokens plus a matching `QPalette`. New themes are data.
3. QSS-only runtime theme swap without palette — rejected: unstyled widgets
   (checkboxes, Fusion details) would keep stale colours.

## Implementation map

- **Eraser tool (G, eraser icon):** `tools/eraser.py` deletes session content the
  eraser passes over — typed runs via `rewrite(lines=[])`, annotations via
  `delete_annot` — so every removal is a normal undoable operation.
- `inkipdf/ui_theme.py` — `Theme` tokens (window/chrome/panel/card/border/text/muted/
  accent/canvas/timer…), six `THEMES`, `apply_theme()` (palette + stylesheet),
  `active_theme()` for painters, generated plain-× tab close icon per theme.
- `inkipdf/main_window.py` — standalone `QMenu` tree popped by a ☰ header button
  (shortcuts unchanged, ApplicationShortcut context); header bar (☰, sidebar,
  undo/redo, open/save | centred title | find, Theme ▾, fullscreen, settings);
  tools row (modes, writing controls, Shapes ▾); status bar carries page nav + zoom;
  `apply_theme_choice()` re-themes chrome, swatches, canvases and timers live.
- `inkipdf/viewer/view.py` (canvas brush + `update_theme()`), `page_item.py`
  (page placeholder fill), `sidebar.py` (thumbnail placeholders), `timer_overlay.py`
  (`refresh_theme()`), `settings_dialog.py` + `settings.py` (`theme` field,
  legacy `dark` value still valid).

## Non-goals

No layout change to the document tab area, no re-colouring of page content or
annotation/ink colours, no behaviour changes beyond switching.
