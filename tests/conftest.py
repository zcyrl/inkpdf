"""Pytest configuration and shared fixtures for InkPDF tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.make_samples import build_all


@pytest.fixture(scope="session")
def sample_paths() -> dict[str, Path]:
    """Ensure deterministic sample PDFs exist in tests/samples/ and return their paths."""
    return build_all(force=False)
