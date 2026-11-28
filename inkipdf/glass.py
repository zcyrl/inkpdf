"""Translucent frosted glass, progressive blur backdrops, and oval tab chrome."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QPoint, QRect, QRectF, QSizeF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QImage, QLinearGradient, QPainter,
                         QPaintEvent)
from PyQt6.QtWidgets import (QStackedWidget, QTabBar, QWidget)

from .ui_theme import active_theme, parse_color_rgba


def _downsample_box(image: QImage, width: int, height: int) -> QImage:
    """Two-step smooth downscale for clean frosted Gaussian-like blur."""
    w = max(2, int(width))
    h = max(2, int(height))
    if image.width() <= 0 or image.height() <= 0:
        return QImage()
    return image.scaled(
        w,
        h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class ProgressiveBlurOverlay(QWidget):
    """Translucent frosted backdrop that renders progressive blur over scrolling PDFs.

    Sits beneath the floating top chrome or bottom status bar and above the full-bleed
    document stack.  Passes pointer events through so clicks near the feathered edge
    reach the page viewer underneath.
    """

    def __init__(
        self,
        edge: str,
        tab_provider: Callable[[], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if edge not in {"top", "bottom"}:
            raise ValueError(f"Unsupported edge: {edge}")
        self.edge = edge
        self._tab_provider = tab_provider
        self._solid_extent = 0
        self._feather = 36 if edge == "top" else 26
        self._dirty = True
        self._capturing = False
        self._cached: QImage | None = None
        self._mask_cache_key: tuple[int, int, int] | None = None
        self._mask_cache: list[QImage] = []
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(36)
        self._refresh_timer.timeout.connect(self._apply_refresh)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    @property
    def solid_extent(self) -> int:
        return self._solid_extent

    @property
    def feather_extent(self) -> int:
        return self._feather

    def set_solid_extent(self, pixels: int) -> None:
        pixels = max(0, int(pixels))
        if pixels == self._solid_extent:
            return
        self._solid_extent = pixels
        self.invalidate()

    def invalidate(self) -> None:
        self._dirty = True
        self._cached = None
        self.update()

    def schedule_refresh(self) -> None:
        """Coalesce high-frequency scroll/render events to ~60 Hz blur updates."""
        self._dirty = True
        if not self.isVisible():
            return
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _apply_refresh(self) -> None:
        self._dirty = True
        if self.isVisible():
            self.update()

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._dirty = True
        self._cached = None

    def _capture_underlying(self, width: int, height: int) -> QImage | None:
        """Render a lightweight 1/4-scale snapshot of the scene region behind this overlay."""
        if self._capturing:
            return None
        tab = self._tab_provider()
        if tab is None:
            return None
        view = getattr(tab, "view", None)
        if view is None or not view.isVisible():
            return None
        viewport = view.viewport()
        scene = view.scene()
        if viewport is None or scene is None:
            return None
        self._capturing = True
        try:
            theme = active_theme()
            div = 4.0
            bw = max(12, int(width / div))
            bh = max(12, int(height / div))
            base = QImage(bw, bh, QImage.Format.Format_ARGB32_Premultiplied)
            base.fill(Qt.GlobalColor.transparent)

            painter = QPainter(base)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            host = self.parentWidget()
            if host is not None and view.isVisible():
                ov_tl = self.mapTo(host, QPoint(0, 0))
                vp_tl = viewport.mapTo(host, QPoint(0, 0))
                ov_in_host = QRect(ov_tl.x(), ov_tl.y(), width, height)
                vp_in_host = QRect(vp_tl.x(), vp_tl.y(), viewport.width(), viewport.height())
                inter = ov_in_host.intersected(vp_in_host)
                if inter.width() > 1 and inter.height() > 1:
                    vp_rect = QRect(
                        inter.x() - vp_tl.x(),
                        inter.y() - vp_tl.y(),
                        inter.width(),
                        inter.height(),
                    )
                    target = QRectF(
                        (inter.x() - ov_tl.x()) / div,
                        (inter.y() - ov_tl.y()) / div,
                        inter.width() / div,
                        inter.height() / div,
                    )
                    scene_rect = view.mapToScene(vp_rect).boundingRect()
                    if scene_rect.width() > 0.5 and scene_rect.height() > 0.5:
                        scene.render(painter, target, scene_rect)

            sidebar = getattr(tab, "sidebar", None)
            if sidebar is not None and sidebar.isVisible() and host is not None:
                ov_tl = self.mapTo(host, QPoint(0, 0))
                sb_tl = sidebar.mapTo(host, QPoint(0, 0))
                ov_in_host = QRect(ov_tl.x(), ov_tl.y(), width, height)
                sb_in_host = QRect(sb_tl.x(), sb_tl.y(), sidebar.width(), sidebar.height())
                inter_sb = ov_in_host.intersected(sb_in_host)
                if inter_sb.width() > 1 and inter_sb.height() > 1:
                    sb_target = QRectF(
                        (inter_sb.x() - ov_tl.x()) / div,
                        (inter_sb.y() - ov_tl.y()) / div,
                        inter_sb.width() / div,
                        inter_sb.height() / div,
                    )
                    painter.fillRect(sb_target, parse_color_rgba(theme.panel))

            painter.end()
            return base
        finally:
            self._capturing = False

    def _get_masks(self, bw: int, bh: int, solid_frac: float, feather_frac: float) -> list[QImage]:
        key = (bw, bh, self._solid_extent)
        if self._mask_cache_key == key and len(self._mask_cache) == 3:
            return self._mask_cache
        if self.edge == "top":
            stop_sets = [
                [(0.0, 220), (solid_frac, 210), (solid_frac + 0.50 * feather_frac, 118), (1.0, 0)],
                [(0.0, 230), (solid_frac, 200), (solid_frac + 0.35 * feather_frac, 95),
                 (solid_frac + 0.68 * feather_frac, 0), (1.0, 0)],
                [(0.0, 238), (max(0.0, solid_frac - 0.04), 215),
                 (solid_frac + 0.30 * feather_frac, 0), (1.0, 0)],
            ]
        else:
            top_feather = 1.0 - solid_frac
            stop_sets = [
                [(0.0, 0), (0.50 * top_feather, 118), (top_feather, 210), (1.0, 220)],
                [(0.0, 0), (0.32 * top_feather, 0), (0.65 * top_feather, 95),
                 (top_feather, 200), (1.0, 230)],
                [(0.0, 0), (max(0.0, top_feather - 0.30 * top_feather), 0),
                 (min(1.0, top_feather + 0.04), 215), (1.0, 238)],
            ]
        masks: list[QImage] = []
        for stops in stop_sets:
            mask = QImage(bw, bh, QImage.Format.Format_ARGB32_Premultiplied)
            mask.fill(Qt.GlobalColor.transparent)
            mp = QPainter(mask)
            grad = QLinearGradient(0.0, 0.0, 0.0, float(bh))
            for pos, alpha in stops:
                grad.setColorAt(max(0.0, min(1.0, pos)), QColor(255, 255, 255, max(0, min(255, alpha))))
            mp.fillRect(mask.rect(), QBrush(grad))
            mp.end()
            masks.append(mask)
        self._mask_cache_key = key
        self._mask_cache = masks
        return masks

    def _masked_band(self, mip: QImage, mask: QImage) -> QImage:
        band = _downsample_box(mip, mask.width(), mask.height())
        bp = QPainter(band)
        bp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        bp.drawImage(0, 0, mask)
        bp.end()
        return band

    def _rebuild_cache(self, width: int, height: int) -> QImage:
        theme = active_theme()
        out = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)

        solid_frac = max(0.05, min(0.95, self._solid_extent / max(1.0, float(height))))
        feather_frac = max(0.02, 1.0 - solid_frac)

        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        base = self._capture_underlying(width, height)
        if base is not None:
            soft = _downsample_box(base, max(12, base.width() // 2), max(12, base.height() // 2))
            med = _downsample_box(soft, max(8, soft.width() // 2), max(8, soft.height() // 2))
            deep = _downsample_box(med, max(6, int(med.width() * 0.55)), max(6, int(med.height() * 0.55)))
            bw = max(8, width // 4)
            bh = max(8, height // 4)
            masks = self._get_masks(bw, bh, solid_frac, feather_frac)
            # Composite all 3 progressive blur tiers at 1/4 res first, then scale once.
            comp = QImage(bw, bh, QImage.Format.Format_ARGB32_Premultiplied)
            comp.fill(Qt.GlobalColor.transparent)
            cp = QPainter(comp)
            cp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            for mip, mask in zip((soft, med, deep), masks):
                band = self._masked_band(mip, mask)
                cp.drawImage(0, 0, band)
            cp.end()
            painter.drawImage(QRectF(0.0, 0.0, float(width), float(height)), comp)

        # Frosted glass tint gradient over the progressive blur — melts into clear content.
        c_top = parse_color_rgba(theme.chrome)
        c_mid = parse_color_rgba(theme.chrome_fade)
        c_tail = QColor(c_mid.red(), c_mid.green(), c_mid.blue(), int(c_mid.alpha() * 0.28))
        c_zero = QColor(c_mid.red(), c_mid.green(), c_mid.blue(), 0)

        tint = QLinearGradient(0.0, 0.0, 0.0, float(height))
        if self.edge == "top":
            tint.setColorAt(0.0, c_top)
            tint.setColorAt(solid_frac, c_mid)
            tint.setColorAt(min(1.0, solid_frac + 0.45 * feather_frac), c_tail)
            tint.setColorAt(1.0, c_zero)
        else:
            top_feather = max(0.02, 1.0 - solid_frac)
            tint.setColorAt(0.0, c_zero)
            tint.setColorAt(max(0.0, top_feather * 0.55), c_tail)
            tint.setColorAt(top_feather, c_mid)
            tint.setColorAt(1.0, c_top)
        painter.fillRect(0, 0, width, height, QBrush(tint))

        painter.end()
        return out

    def paintEvent(self, event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        if self._cached is None or self._dirty or self._cached.size() != self.size():
            self._cached = self._rebuild_cache(w, h)
            self._dirty = False

        painter = QPainter(self)
        painter.drawImage(0, 0, self._cached)

        # Subtle 1px specular highlight along the outer window edge only —
        # no hard line across the progressive blur apron.
        specular = parse_color_rgba(active_theme().glass_edge)
        if self.edge == "top":
            painter.fillRect(0, 0, w, 1, specular)
        else:
            painter.fillRect(0, max(0, h - 1), w, 1, specular)
        painter.end()


class TabArea(QWidget):
    """Drop-in replacement for QTabWidget with detaching QTabBar + QStackedWidget."""

    currentChanged = pyqtSignal(int)
    tabCloseRequested = pyqtSignal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.bar = QTabBar(self)
        self.bar.setObjectName("docTabBar")
        self.bar.setDrawBase(False)
        self.bar.setDocumentMode(True)
        self.bar.setTabsClosable(True)
        self.bar.setMovable(True)
        self.bar.setExpanding(False)
        self.bar.setElideMode(Qt.TextElideMode.ElideRight)
        self.bar.setUsesScrollButtons(True)
        self.bar.setShape(QTabBar.Shape.RoundedNorth)

        self.stack = QStackedWidget(self)
        self._widgets: list[QWidget] = []

        self.bar.currentChanged.connect(self._on_bar_current_changed)
        self.bar.tabCloseRequested.connect(self.tabCloseRequested)
        self.bar.tabMoved.connect(self._on_tab_moved)
        self.bar.installEventFilter(self)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        from PyQt6.QtCore import QEvent

        if obj is self.bar and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.MiddleButton:
                idx = self.bar.tabAt(event.position().toPoint())
                if idx >= 0:
                    self.tabCloseRequested.emit(idx)
                    return True
        return super().eventFilter(obj, event)

    def tabBar(self) -> QTabBar:
        return self.bar

    def stackWidget(self) -> QStackedWidget:
        return self.stack

    def count(self) -> int:
        return len(self._widgets)

    def currentIndex(self) -> int:
        return self.bar.currentIndex()

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= index < len(self._widgets):
            self.bar.setCurrentIndex(index)
            self.stack.setCurrentWidget(self._widgets[index])

    def currentWidget(self) -> QWidget | None:
        idx = self.bar.currentIndex()
        if 0 <= idx < len(self._widgets):
            return self._widgets[idx]
        return None

    def widget(self, index: int) -> QWidget | None:
        if 0 <= index < len(self._widgets):
            return self._widgets[index]
        return None

    def indexOf(self, widget: QWidget) -> int:
        try:
            return self._widgets.index(widget)
        except ValueError:
            return -1

    def addTab(self, widget: QWidget, label: str) -> int:
        self.stack.addWidget(widget)
        self._widgets.append(widget)
        index = self.bar.addTab(label)
        if self.bar.currentIndex() == index:
            self.stack.setCurrentWidget(widget)
        return index

    def removeTab(self, index: int) -> None:
        if not (0 <= index < len(self._widgets)):
            return
        widget = self._widgets.pop(index)
        self.bar.removeTab(index)
        self.stack.removeWidget(widget)
        cur = self.bar.currentIndex()
        if 0 <= cur < len(self._widgets):
            self.stack.setCurrentWidget(self._widgets[cur])

    def setTabText(self, index: int, text: str) -> None:
        self.bar.setTabText(index, text)

    def tabText(self, index: int) -> str:
        return self.bar.tabText(index)

    def setTabToolTip(self, index: int, tip: str) -> None:
        self.bar.setTabToolTip(index, tip)

    def _on_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if 0 <= from_idx < len(self._widgets) and 0 <= to_idx < len(self._widgets):
            widget = self._widgets.pop(from_idx)
            self._widgets.insert(to_idx, widget)

    def _on_bar_current_changed(self, index: int) -> None:
        if 0 <= index < len(self._widgets):
            self.stack.setCurrentWidget(self._widgets[index])
        self.currentChanged.emit(index)
