"""Pytest configuration and shared fixtures for InkPDF tests."""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

# The app saves settings, base copies and crash recovery as it runs.  Without
# this every test run replaced the developer's real ~/.config/inkpdf settings
# with defaults.  Must happen before anything imports inkipdf.
_SANDBOX = tempfile.mkdtemp(prefix="inkpdf-tests-")
os.environ["XDG_CONFIG_HOME"] = str(Path(_SANDBOX) / "config")
os.environ["XDG_CACHE_HOME"] = str(Path(_SANDBOX) / "cache")
# Forced, not a default: a Wayland session exports QT_QPA_PLATFORM=wayland and
# the tests would then open dozens of real windows on the desktop.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
atexit.register(shutil.rmtree, _SANDBOX, ignore_errors=True)

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.make_samples import build_all


@pytest.fixture(scope="session")
def sample_paths() -> dict[str, Path]:
    """Ensure deterministic sample PDFs exist in tests/samples/ and return their paths."""
    return build_all(force=False)
