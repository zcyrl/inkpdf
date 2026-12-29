"""The Android app and the Python engine must use the same names.

The two sides only meet at run time on a phone, so a misspelt message would
otherwise stay unnoticed until somebody tapped that very button.
"""
from __future__ import annotations

import inspect
import re
from dataclasses import fields
from pathlib import Path

import pytest

from inkipdf.mobile import app as engine
from inkipdf.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
KOTLIN = ROOT / "android-app/app/src/main/java/com/inkpdf/android"
SOURCE = "\n".join(p.read_text(encoding="utf-8") for p in sorted(KOTLIN.glob("*.kt")))
MOBILE = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "inkipdf/mobile").glob("*.py")))
# These two bypass the main loop; see ``api.send``.
DIRECT = {"reply", "render"}
APP = next(c for c in vars(engine).values()
           if inspect.isclass(c) and hasattr(c, "_get_command"))


def names(pattern: str) -> set[str]:
    found = set(re.findall(pattern, SOURCE))
    assert found, f"nothing matches {pattern}"
    return found


def test_every_message_has_a_receiver() -> None:
    for message in names(r'link\.send\(\s*"(\w+)"') - DIRECT:
        assert hasattr(APP, f"_get_{message}"), message


def test_message_fields_are_parameters() -> None:
    calls = re.findall(r'link\.send\(\s*"(\w+)"((?:[^()]|\([^()]*\))*)\)', SOURCE)
    assert len(calls) > 15
    for message, rest in calls:
        if message in DIRECT:
            continue
        known = inspect.signature(getattr(APP, f"_get_{message}")).parameters
        for field in re.findall(r'"(\w+)" to ', rest):
            assert field in known, f"{message}.{field}"


def test_render_request_is_complete() -> None:
    sent = set(re.findall(r'"(\w+)" to ', re.search(r'link\.send\("render",(.*?)\)\n', SOURCE, re.S)[1]))
    body = inspect.getsource(APP.render)
    read = set(re.findall(r'data(?:\.get\(|\[)"(\w+)"', body))
    assert sent == read


def test_commands_exist() -> None:
    body = inspect.getsource(APP._get_command)
    used = names(r'command\(\s*"(\w+)"') | names(r'\brun\("[^"]*", "(\w+)"')
    assert len(used) > 40
    for command in used:
        assert f'"{command}"' in body, command


def test_panel_actions_exist() -> None:
    body = inspect.getsource(APP._get_panel)
    for action in names(r'(?:\bpanel|\bgo)\("(\w+)"') | names(r'"what" to "(\w+)"'):
        assert f'"{action}"' in body, action


def test_settings_exist() -> None:
    known = {f.name for f in fields(Settings)}
    used = names(r'setting\("(\w+)"') | names(r'settings\.opt\w+\("(\w+)"')
    assert used <= known, used - known


def test_the_screen_handles_every_event() -> None:
    handled = names(r'"(\w+)" ->') | names(r'"(\w+)", "\w+"')
    sent = set(re.findall(r'"type": "(\w+)"', MOBILE)) | set(re.findall(r'emit\("(\w+)"', MOBILE))
    assert len(sent) > 10, sent
    assert sent <= handled, sent - handled


@pytest.mark.parametrize("name", sorted(set(re.findall(r'BarButton\([^,\n]*, "(\w+)"(?! \+)', SOURCE))))
def test_icons_exist(name: str) -> None:
    assert re.search(rf'"{name}" to', (KOTLIN / "IconPaths.kt").read_text(encoding="utf-8")), name
