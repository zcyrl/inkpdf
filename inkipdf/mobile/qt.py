"""Stand-ins for the few PyQt6 names InkPDF's shared logic uses.

There is no Qt on the phone.  The tools and ``DocumentTab`` only need points,
rectangles, colours, timers, signals, menus and simple dialogs, so those are
provided here and everything else stays the desktop's own code.  ``install``
must run before any other ``inkipdf`` module is imported.

Only what is really used exists; anything else fails loudly on purpose.
"""

from __future__ import annotations

import enum
import itertools
import sys
import types
from typing import Any, Callable

from .loop import LOOP


# -- signals and timers --------------------------------------------------
class _Bound:
    def __init__(self) -> None:
        self._slots: list[Callable[..., Any]] = []

    def connect(self, slot: Callable[..., Any]) -> None:
        self._slots.append(slot)

    def emit(self, *args: Any) -> None:
        for slot in list(self._slots):
            slot(*args)

    __call__ = emit     # a signal can be connected to another signal


class pyqtSignal:  # noqa: N801 (Qt naming)
    def __init__(self, *types_: Any) -> None:
        self._name = ""

    def __set_name__(self, owner: type, name: str) -> None:
        self._name = f"_signal_{name}"

    def __get__(self, instance: Any, owner: type) -> Any:
        if instance is None:
            return self
        bound = instance.__dict__.get(self._name)
        if bound is None:
            bound = instance.__dict__[self._name] = _Bound()
        return bound


class QTimer:
    def __init__(self, parent: Any = None) -> None:
        self.timeout = _Bound()
        self._interval = 0
        self._single = False
        self._run = 0           # a new number cancels whatever was scheduled
        self._active = False

    def setInterval(self, ms: int) -> None:
        self._interval = int(ms)

    def setSingleShot(self, single: bool) -> None:
        self._single = single

    def isActive(self) -> bool:
        return self._active

    def start(self, ms: int | None = None) -> None:
        if ms is not None:
            self._interval = int(ms)
        self._active = True
        self._run += 1
        self._schedule(self._run)

    def stop(self) -> None:
        self._active = False
        self._run += 1

    def _schedule(self, run: int) -> None:
        LOOP.at(self._interval / 1000.0, lambda: self._fire(run))

    def _fire(self, run: int) -> None:
        if run != self._run:
            return
        if self._single:
            self._active = False
        else:
            self._schedule(run)
        self.timeout.emit()

    @staticmethod
    def singleShot(ms: int, slot: Callable[[], Any]) -> None:
        LOOP.at(ms / 1000.0, slot)


# -- geometry ------------------------------------------------------------
class QPointF:
    __slots__ = ("_x", "_y")

    def __init__(self, x: Any = 0.0, y: float = 0.0) -> None:
        if isinstance(x, QPointF):
            x, y = x._x, x._y
        self._x, self._y = float(x), float(y)

    def x(self) -> float:
        return self._x

    def y(self) -> float:
        return self._y

    def __add__(self, other: "QPointF") -> "QPointF":
        return QPointF(self._x + other._x, self._y + other._y)

    def __sub__(self, other: "QPointF") -> "QPointF":
        return QPointF(self._x - other._x, self._y - other._y)

    def manhattanLength(self) -> float:
        return abs(self._x) + abs(self._y)

    def toPoint(self) -> "QPointF":
        return QPointF(round(self._x), round(self._y))

    def __repr__(self) -> str:
        return f"QPointF({self._x:g}, {self._y:g})"


class QRectF:
    __slots__ = ("_x", "_y", "_w", "_h")

    def __init__(self, *args: Any) -> None:
        if len(args) == 1:
            other = args[0]
            args = (other._x, other._y, other._w, other._h)
        elif len(args) == 2:
            a, b = args
            args = (a.x(), a.y(), b.x() - a.x(), b.y() - a.y())
        elif not args:
            args = (0.0, 0.0, 0.0, 0.0)
        self._x, self._y, self._w, self._h = (float(v) for v in args)

    def x(self) -> float:
        return self._x

    def y(self) -> float:
        return self._y

    left, top = x, y

    def width(self) -> float:
        return self._w

    def height(self) -> float:
        return self._h

    def right(self) -> float:
        return self._x + self._w

    def bottom(self) -> float:
        return self._y + self._h

    def center(self) -> QPointF:
        return QPointF(self._x + self._w / 2.0, self._y + self._h / 2.0)

    def isNull(self) -> bool:
        return self._w == 0.0 and self._h == 0.0

    def normalized(self) -> "QRectF":
        return QRectF(min(self._x, self.right()), min(self._y, self.bottom()),
                      abs(self._w), abs(self._h))

    def adjusted(self, x0: float, y0: float, x1: float, y1: float) -> "QRectF":
        return QRectF(self._x + x0, self._y + y0, self._w - x0 + x1, self._h - y0 + y1)

    def contains(self, x: Any, y: float | None = None) -> bool:
        if y is None:
            x, y = x.x(), x.y()
        if self.isNull():
            return False
        box = self.normalized()
        return box._x <= x <= box.right() and box._y <= y <= box.bottom()

    def intersects(self, other: "QRectF") -> bool:
        if self.isNull() or other.isNull():
            return False
        a, b = self.normalized(), other.normalized()
        return (a._x < b.right() and b._x < a.right()
                and a._y < b.bottom() and b._y < a.bottom())

    def united(self, other: "QRectF") -> "QRectF":
        if self.isNull():
            return QRectF(other)
        if other.isNull():
            return QRectF(self)
        x, y = min(self._x, other._x), min(self._y, other._y)
        return QRectF(x, y, max(self.right(), other.right()) - x,
                      max(self.bottom(), other.bottom()) - y)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, QRectF) and all(
            abs(a - b) < 1e-9 for a, b in zip(self.box(), other.box()))

    __hash__ = None  # type: ignore[assignment]

    def box(self) -> list[float]:
        """[x0, y0, x1, y1], the form everything is sent to the screen in."""
        return [self._x, self._y, self.right(), self.bottom()]

    def __repr__(self) -> str:
        return f"QRectF({self._x:g}, {self._y:g}, {self._w:g}, {self._h:g})"


class QColor:
    def __init__(self, *args: Any) -> None:
        self._rgb = (0, 0, 0)
        self._valid = False
        if len(args) >= 3:
            self._rgb = tuple(max(0, min(255, int(v))) for v in args[:3])  # type: ignore[assignment]
            self._valid = True
        elif args and isinstance(args[0], QColor):
            self._rgb, self._valid = args[0]._rgb, args[0]._valid
        elif args and isinstance(args[0], str):
            text = args[0].strip().removeprefix("#")
            if args[0].strip().startswith("#") and len(text) in (3, 6):
                if len(text) == 3:
                    text = "".join(char * 2 for char in text)
                try:
                    self._rgb = tuple(bytes.fromhex(text))  # type: ignore[assignment]
                    self._valid = True
                except ValueError:
                    pass

    def isValid(self) -> bool:
        return self._valid

    def red(self) -> int:
        return self._rgb[0]

    def green(self) -> int:
        return self._rgb[1]

    def blue(self) -> int:
        return self._rgb[2]

    def name(self) -> str:
        return "#%02x%02x%02x" % self._rgb

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, QColor)
                and (self._rgb, self._valid) == (other._rgb, other._valid))

    __hash__ = None  # type: ignore[assignment]


# -- names the code compares against ------------------------------------
_KEY_NAMES = (
    "Escape Tab Backtab Backspace Return Enter Insert Delete Home End Left Up Right Down "
    "PageUp PageDown Space BracketLeft BracketRight Plus Minus Equal"
).split() + [chr(c) for c in range(ord("A"), ord("Z") + 1)] + [str(d) for d in range(10)]
_Key = enum.IntEnum("Key", {f"Key_{name}": 1000 + i for i, name in enumerate(_KEY_NAMES)})


class _Mouse(enum.IntFlag):
    NoButton = 0
    LeftButton = 1
    RightButton = 2
    MiddleButton = 4


class _Modifier(enum.IntFlag):
    NoModifier = 0
    ShiftModifier = 1
    ControlModifier = 2
    AltModifier = 4


_Cursor = enum.Enum("CursorShape", "ArrowCursor IBeamCursor CrossCursor PointingHandCursor "
                                   "OpenHandCursor ClosedHandCursor SizeAllCursor")
_Orientation = enum.Enum("Orientation", "Horizontal Vertical")


class Qt:
    Key = _Key
    MouseButton = _Mouse
    KeyboardModifier = _Modifier
    CursorShape = _Cursor
    Orientation = _Orientation


# -- events the screen sends --------------------------------------------
class PointerEvent:
    """A touch, seen by the tools as the left mouse button."""

    def __init__(self, down: bool = True, modifiers: int = 0) -> None:
        self._buttons = _Mouse.LeftButton if down else _Mouse.NoButton
        self._modifiers = _Modifier(modifiers)

    def button(self) -> Any:
        return _Mouse.LeftButton

    def buttons(self) -> Any:
        return self._buttons

    def modifiers(self) -> Any:
        return self._modifiers


class KeyEvent:
    def __init__(self, key: str = "", text: str = "", modifiers: int = 0) -> None:
        self._key = getattr(_Key, f"Key_{key}", 0) if key else 0
        self._text = text
        self._modifiers = _Modifier(modifiers)

    def key(self) -> int:
        return self._key

    def text(self) -> str:
        return self._text

    def modifiers(self) -> Any:
        return self._modifiers


# -- clipboard, links, images -------------------------------------------
class QImage:
    """Pixels on their way to an Android bitmap (RGBA, tightly packed)."""

    def __init__(self, width: int, height: int, pixels: bytes) -> None:
        self.w, self.h, self.pixels = width, height, pixels

    def width(self) -> int:
        return self.w

    def height(self) -> int:
        return self.h


class _Clipboard:
    # Kotlin pushes the clipboard in before a paste, so reading never waits.
    incoming = ""

    def text(self) -> str:
        return self.incoming

    def setText(self, text: str) -> None:
        self.incoming = text
        LOOP.send({"type": "clipboard", "text": text}, None)

    def setImage(self, image: QImage) -> None:
        LOOP.send({"type": "clipboard_image", "width": image.w, "height": image.h}, image.pixels)


CLIPBOARD = _Clipboard()


class QGuiApplication:
    @staticmethod
    def clipboard() -> _Clipboard:
        return CLIPBOARD


class QUrl:
    def __init__(self, url: str) -> None:
        self.url = url

    @staticmethod
    def fromLocalFile(path: str) -> "QUrl":
        return QUrl(f"file://{path}")


class QDesktopServices:
    @staticmethod
    def openUrl(url: QUrl) -> None:
        LOOP.send({"type": "open_url", "url": url.url}, None)


# -- widgets -------------------------------------------------------------
class QWidget:
    def __init__(self, parent: Any = None) -> None:
        self._visible = True
        self._enabled = True

    def isVisible(self) -> bool:
        return self._visible

    def setVisible(self, visible: bool) -> None:
        self._visible = bool(visible)

    def setEnabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def setFocus(self) -> None:
        pass

    def setMinimumWidth(self, width: int) -> None:
        pass

    def setMaximumWidth(self, width: int) -> None:
        pass

    def deleteLater(self) -> None:
        pass


class QVBoxLayout:
    def __init__(self, parent: Any = None) -> None:
        pass

    def setContentsMargins(self, *margins: int) -> None:
        pass

    def setSpacing(self, spacing: int) -> None:
        pass

    def addWidget(self, widget: Any, stretch: int = 0) -> None:
        pass


class QSplitter(QWidget):
    splitterMoved = pyqtSignal(int, int)

    def __init__(self, orientation: Any = None, parent: Any = None) -> None:
        super().__init__(parent)

    def addWidget(self, widget: Any) -> None:
        pass

    def setStretchFactor(self, index: int, stretch: int) -> None:
        pass

    def setSizes(self, sizes: list[int]) -> None:
        pass


class _MenuAction:
    def __init__(self, text: str, slot: Callable[[], Any] | None) -> None:
        self.text, self.slot = text, slot
        self.enabled = True
        self.checked: bool | None = None

    def setEnabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def setCheckable(self, checkable: bool) -> None:
        self.checked = False if checkable else None

    def setChecked(self, checked: bool) -> None:
        self.checked = bool(checked)


class QMenu:
    """Collects its entries, then shows them as a sheet on the phone."""

    def __init__(self, parent: Any = None) -> None:
        self.title = ""
        self.entries: list[Any] = []

    def addAction(self, text: str, slot: Callable[[], Any] | None = None) -> _MenuAction:
        action = _MenuAction(text, slot)
        self.entries.append(action)
        return action

    def addMenu(self, title: str) -> "QMenu":
        menu = QMenu()
        menu.title = title
        self.entries.append(menu)
        return menu

    def addSeparator(self) -> None:
        self.entries.append(None)

    def _describe(self, ids: Any, actions: dict[int, _MenuAction]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for entry in self.entries:
            if entry is None:
                items.append({"separator": True})
            elif isinstance(entry, QMenu):
                items.append({"text": entry.title, "items": entry._describe(ids, actions)})
            else:
                number = next(ids)
                actions[number] = entry
                items.append({"id": number, "text": entry.text, "enabled": entry.enabled,
                              "checked": entry.checked})
        return items

    def exec(self, position: Any = None) -> None:
        actions: dict[int, _MenuAction] = {}
        items = self._describe(itertools.count(1), actions)
        x, y = position if isinstance(position, tuple) else (0.0, 0.0)
        chosen = LOOP.ask("menu", items=items, x=x, y=y)
        action = actions.get(chosen) if chosen else None
        if action is not None and action.slot is not None:
            action.slot()


# -- dialogs -------------------------------------------------------------
class _Button(enum.IntFlag):
    Yes = 1
    No = 2


class QMessageBox:
    StandardButton = _Button

    @staticmethod
    def question(parent: Any, title: str, text: str, buttons: Any = None) -> Any:
        return _Button.Yes if LOOP.ask("confirm", title=title, text=text) else _Button.No

    @staticmethod
    def information(parent: Any, title: str, text: str) -> None:
        LOOP.send({"type": "notice", "title": title, "text": text}, None)

    warning = critical = information


class QInputDialog:
    class EchoMode(enum.Enum):
        Normal = 0
        Password = 2

    @staticmethod
    def getText(parent: Any, title: str, label: str, echo: Any = None,
                text: str = "") -> tuple[str, bool]:
        value = LOOP.ask("text", title=title, label=label, text=text, multiline=False,
                         secret=echo is QInputDialog.EchoMode.Password)
        return ("", False) if value is None else (str(value), True)

    @staticmethod
    def getMultiLineText(parent: Any, title: str, label: str,
                         text: str = "") -> tuple[str, bool]:
        value = LOOP.ask("text", title=title, label=label, text=text, multiline=True, secret=False)
        return ("", False) if value is None else (str(value), True)

    @staticmethod
    def getDouble(parent: Any, title: str, label: str, value: float, low: float,
                  high: float, decimals: int = 1) -> tuple[float, bool]:
        answer = LOOP.ask("number", title=title, label=label, value=value,
                          min=low, max=high, decimals=decimals)
        if answer is None:
            return value, False
        return max(low, min(high, float(answer))), True


class QColorDialog:
    @staticmethod
    def getColor(initial: Any = None, parent: Any = None, title: str = "Colour") -> QColor:
        start = initial.name() if isinstance(initial, QColor) else "#1a3fb5"
        return QColor(LOOP.ask("color", title=title, color=start) or "")


class QFileDialog:
    """The phone answers with a private path and copies the file out afterwards."""

    @staticmethod
    def getSaveFileName(parent: Any, title: str, start: str, pattern: str = "") -> tuple[str, str]:
        name = start.replace("\\", "/").rsplit("/", 1)[-1]
        return LOOP.ask("save_file", title=title, name=name) or "", pattern

    @staticmethod
    def getExistingDirectory(parent: Any, title: str) -> str:
        return LOOP.ask("folder", title=title) or ""


class QApplication(QGuiApplication):
    pass


class _Unavailable:
    """Imported by shared code, but replaced on the phone before it is used."""


def install() -> None:
    names: dict[str, dict[str, Any]] = {
        "QtCore": dict(QPoint=QPointF, QPointF=QPointF, QRectF=QRectF, QTimer=QTimer,
                       Qt=Qt, QUrl=QUrl, pyqtSignal=pyqtSignal),
        "QtGui": dict(QColor=QColor, QDesktopServices=QDesktopServices,
                      QGuiApplication=QGuiApplication, QImage=QImage,
                      QMouseEvent=PointerEvent, QPainter=_Unavailable,
                      QPalette=_Unavailable),
        "QtWidgets": dict(QApplication=QApplication, QColorDialog=QColorDialog,
                          QFileDialog=QFileDialog, QInputDialog=QInputDialog, QMenu=QMenu,
                          QMessageBox=QMessageBox, QSplitter=QSplitter,
                          QVBoxLayout=QVBoxLayout, QWidget=QWidget),
        "QtPrintSupport": dict(QPrintDialog=_Unavailable, QPrinter=_Unavailable),
    }
    package = types.ModuleType("PyQt6")
    package.__path__ = []  # type: ignore[attr-defined]
    sys.modules["PyQt6"] = package
    for name, members in names.items():
        module = types.ModuleType(f"PyQt6.{name}")
        module.__dict__.update(members)
        setattr(package, name, module)
        sys.modules[f"PyQt6.{name}"] = module
