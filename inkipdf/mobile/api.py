"""Everything Kotlin may call: ``start`` once, then ``send`` JSON messages.

Events come back through the listener as ``onEvent(json, bytes or None)``, on
a background thread.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import types
from pathlib import Path
from typing import Any

from . import qt
from .loop import LOOP

_main: Any = None


def _replace(name: str, **members: Any) -> None:
    """Put a phone module where shared code imports a desktop one."""
    module = types.ModuleType(f"inkipdf.{name}")
    module.__dict__.update(members)
    sys.modules[f"inkipdf.{name}"] = module
    parent, _, leaf = f"inkipdf.{name}".rpartition(".")
    setattr(importlib.import_module(parent), leaf, module)


def _install() -> None:
    qt.install()
    from . import fonts, parts

    sys.modules["inkipdf.fonts_ui"] = fonts
    setattr(sys.modules["inkipdf"], "fonts_ui", fonts)
    _replace("sidebar", Sidebar=parts.Sidebar)
    _replace("find_bar", FindBar=parts.FindBar)
    _replace("forms", FormFillerDialog=parts.FormFillerDialog)
    _replace("page_dialog", InsertPageDialog=parts.InsertPageDialog)
    _replace("viewer.view", PdfView=parts.MobileView)
    _replace("viewer.tile_cache", TileCache=parts.TileCache)
    _replace("pdf_thread", PdfWorker=object)


def start(listener: Any, files_dir: str, cache_dir: str) -> None:
    global _main
    if _main is not None:
        # Android rebuilt the screen but kept the process: show it again.
        _main.listener = listener
        LOOP.post(_main.resend)
        return
    os.environ["XDG_CONFIG_HOME"] = str(files_dir)
    os.environ["XDG_CACHE_HOME"] = str(files_dir)    # recovery data must survive cache cleaning
    os.environ.setdefault("HOME", str(files_dir))
    os.environ["TMPDIR"] = str(cache_dir)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    _install()
    from .app import MobileMain

    _main = MobileMain(listener, Path(cache_dir))
    threading.Thread(target=_main.worker.run, name="inkpdf-pdf", daemon=True).start()
    LOOP.start()
    LOOP.post(_main.hello)


def send(message: str) -> None:
    data = json.loads(message)
    kind = data.pop("type")
    if kind == "reply":
        LOOP.reply(int(data["id"]), data.get("value"))
    elif kind == "render":
        # Straight to the PDF thread: pages keep appearing behind an open dialog.
        _main.render(data)
    else:
        LOOP.post(lambda: _main.receive(kind, data))
