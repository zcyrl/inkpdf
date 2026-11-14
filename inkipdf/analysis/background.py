"""Background color detection for text replacement and pixel sampling."""

from __future__ import annotations

from typing import Any, Iterable

import numpy as np
import pymupdf


def _color_float_to_rgb(
    fill: Iterable[float],
    opacity: float | None = None,
    base: tuple[int, int, int] = (255, 255, 255),
) -> tuple[int, int, int] | None:
    """Convert a PyMuPDF drawing fill tuple (0..1 floats) to an RGB 0..255 tuple."""
    vals = [float(v) for v in fill]
    if not vals:
        return None
    if len(vals) == 1:
        g = max(0.0, min(1.0, vals[0]))
        rgb = (g, g, g)
    elif len(vals) == 3:
        rgb = (
            max(0.0, min(1.0, vals[0])),
            max(0.0, min(1.0, vals[1])),
            max(0.0, min(1.0, vals[2])),
        )
    elif len(vals) >= 4:
        c, m, y, k = (max(0.0, min(1.0, v)) for v in vals[:4])
        rgb = (
            (1.0 - c) * (1.0 - k),
            (1.0 - m) * (1.0 - k),
            (1.0 - y) * (1.0 - k),
        )
    else:
        return None

    alpha = 1.0 if opacity is None else max(0.0, min(1.0, float(opacity)))
    if alpha <= 0.05:
        return None

    r = int(round((rgb[0] * alpha + (base[0] / 255.0) * (1.0 - alpha)) * 255.0))
    g = int(round((rgb[1] * alpha + (base[1] / 255.0) * (1.0 - alpha)) * 255.0))
    b = int(round((rgb[2] * alpha + (base[2] / 255.0) * (1.0 - alpha)) * 255.0))
    return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))


def _drawing_display_rect(page: pymupdf.Page, raw_rect: Any) -> pymupdf.Rect:
    """Return a drawing bounding rectangle in page display space."""
    rect = pymupdf.Rect(raw_rect).normalize()
    if page.rotation:
        rect = (rect * page.rotation_matrix).normalize()
    return rect


def _topmost_fill_color(
    page: pymupdf.Page,
    target: pymupdf.Rect,
    fallback: tuple[int, int, int],
) -> tuple[int, int, int] | None:
    """Return the color of the topmost filled vector drawing containing target."""
    try:
        drawings = page.get_drawings()
    except Exception:
        return None

    tol = 1.5
    matched_color: tuple[int, int, int] | None = None
    for drawing in drawings:
        fill = drawing.get("fill")
        raw_rect = drawing.get("rect")
        if fill is None or raw_rect is None:
            continue
        d_rect = _drawing_display_rect(page, raw_rect)
        if d_rect.width < 2.0 or d_rect.height < 2.0:
            continue
        if (
            d_rect.x0 - tol <= target.x0
            and d_rect.y0 - tol <= target.y0
            and d_rect.x1 + tol >= target.x1
            and d_rect.y1 + tol >= target.y1
        ):
            base = matched_color if matched_color is not None else fallback
            color = _color_float_to_rgb(fill, drawing.get("fill_opacity"), base=base)
            if color is not None:
                matched_color = color
    return matched_color


def _sample_ring_median(
    page: pymupdf.Page,
    target: pymupdf.Rect,
) -> tuple[int, int, int] | None:
    """Render a small strip/ring around target and return median non-text pixel RGB."""
    pad_x = 8.0
    pad_y = 4.0
    outer = (
        pymupdf.Rect(
            target.x0 - pad_x,
            target.y0 - pad_y,
            target.x1 + pad_x,
            target.y1 + pad_y,
        )
        & page.rect
    )
    if outer.is_empty or outer.width < 1.0 or outer.height < 1.0:
        return None

    try:
        pix = page.get_pixmap(
            clip=outer,
            alpha=False,
            colorspace=pymupdf.csRGB,
        )
    except Exception:
        return None

    w, h, stride = pix.width, pix.height, pix.stride
    if w <= 0 or h <= 0:
        return None

    raw = np.frombuffer(pix.samples, dtype=np.uint8)
    arr = raw.reshape(h, stride)[:, : w * 3].reshape(h, w, 3)

    mask = np.ones((h, w), dtype=bool)

    # Mask out the target text bbox itself.
    ix0 = max(0, int(np.floor(target.x0 - outer.x0)))
    iy0 = max(0, int(np.floor(target.y0 - outer.y0)))
    ix1 = min(w, int(np.ceil(target.x1 - outer.x0)))
    iy1 = min(h, int(np.ceil(target.y1 - outer.y0)))
    if ix1 > ix0 and iy1 > iy0:
        mask[iy0:iy1, ix0:ix1] = False

    # Also mask out any other word bounding boxes that intersect outer.
    try:
        words = page.get_text("words")
    except Exception:
        words = []

    for item in words:
        w_rect = _drawing_display_rect(page, item[:4])
        if not w_rect.intersects(outer):
            continue
        wx0 = max(0, int(np.floor(w_rect.x0 - outer.x0)))
        wy0 = max(0, int(np.floor(w_rect.y0 - outer.y0)))
        wx1 = min(w, int(np.ceil(w_rect.x1 - outer.x0)))
        wy1 = min(h, int(np.ceil(w_rect.y1 - outer.y0)))
        if wx1 > wx0 and wy1 > wy0:
            mask[wy0:wy1, wx0:wx1] = False

    samples = arr[mask]
    if samples.shape[0] == 0:
        # Fallback to left/right and top/bottom 1-pixel border of the clip.
        borders = [arr[:, :1].reshape(-1, 3), arr[:, -1:].reshape(-1, 3)]
        if h >= 2:
            borders.append(arr[:1, :].reshape(-1, 3))
            borders.append(arr[-1:, :].reshape(-1, 3))
        samples = np.concatenate(borders, axis=0)

    if samples.shape[0] == 0:
        return None

    med = np.median(samples, axis=0)
    return (
        max(0, min(255, int(round(float(med[0]))))),
        max(0, min(255, int(round(float(med[1]))))),
        max(0, min(255, int(round(float(med[2]))))),
    )


def background_color(
    page: pymupdf.Page,
    bbox: tuple[float, float, float, float],
    fallback: tuple[int, int, int] = (255, 255, 255),
) -> tuple[int, int, int]:
    """Resolve background RGB (0..255) under bbox via vector fills or pixel ring median."""
    target = pymupdf.Rect(bbox).normalize()
    fill_color = _topmost_fill_color(page, target, fallback=fallback)
    if fill_color is not None:
        return fill_color

    sampled = _sample_ring_median(page, target)
    if sampled is not None:
        return sampled

    return fallback


def sample_pixel(page: pymupdf.Page, x: float, y: float) -> tuple[int, int, int]:
    """Sample the rendered RGB color (0..255) of a single point on the page."""
    rect = page.rect
    if rect.is_empty:
        return (255, 255, 255)
    px = max(float(rect.x0), min(float(rect.x1) - 0.5, float(x)))
    py = max(float(rect.y0), min(float(rect.y1) - 0.5, float(y)))
    clip = pymupdf.Rect(px, py, px + 1.0, py + 1.0) & rect
    if clip.is_empty:
        clip = pymupdf.Rect(px - 0.5, py - 0.5, px + 0.5, py + 0.5) & rect
    try:
        pix = page.get_pixmap(clip=clip, alpha=False, colorspace=pymupdf.csRGB)
        if pix.width > 0 and pix.height > 0:
            c = pix.pixel(0, 0)
            return (int(c[0]), int(c[1]), int(c[2]))
    except Exception:
        pass
    return (255, 255, 255)
