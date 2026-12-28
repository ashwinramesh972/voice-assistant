"""Tests for the tray icon and the shortcut, with a real (invisible) window.

The window class and the shortcut are changed, so an assistant that is really
running is not disturbed.
"""

import queue
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from assistant import tray as module
from assistant.tray import ACTIVATE, GREET, HELP, QUIT, TOGGLE_WAKE, Tray

F23, F24 = 0x86, 0x87  # keys no keyboard has


@pytest.fixture
def reported() -> queue.Queue:
    return queue.Queue()


@pytest.fixture
def tray(reported, monkeypatch):
    monkeypatch.setattr(module, "CLASS_NAME", "VoiceAssistantTest")
    monkeypatch.setattr(module, "SHORTCUTS", {module.SHORTCUT_TEXT: (module.NO_REPEAT, F24), "Ctrl+Alt+A": (module.NO_REPEAT, F23)})
    tray = Tray(lambda *event: reported.put(event))
    assert tray.start() == ""
    yield tray
    tray.stop()
    assert not tray._thread.is_alive()


def post(tray, message: int, lparam: int = 0) -> None:
    tray._user32.PostMessageW(tray._window, message, 0, lparam)


def test_shortcut_and_click_open_the_bar(tray, reported):
    post(tray, module.WM_HOTKEY)
    post(tray, module.WM_ICON, module.WM_LBUTTONUP)
    assert [reported.get(timeout=5), reported.get(timeout=5)] == [(ACTIVATE,), (ACTIVATE,)]


def test_a_second_start_finds_the_first_one(tray, reported):
    assert module.activate_running_assistant()
    assert reported.get(timeout=5) == (GREET,)  # like a first start


def test_no_running_assistant_is_found_after_it_has_ended(tray):
    tray.stop()
    assert not module.activate_running_assistant()


@pytest.mark.parametrize("second_key, problem", [
    (F23, "Click the icon"), (0x85, "Press Ctrl+Alt+A instead")])  # both are taken, or only the first one
def test_a_taken_shortcut_is_reported(tray, monkeypatch, second_key, problem):
    monkeypatch.setattr(module, "CLASS_NAME", "VoiceAssistantTest2")
    monkeypatch.setitem(module.SHORTCUTS, "Ctrl+Alt+A", (module.NO_REPEAT, second_key))
    second = Tray(lambda *event: None)
    try:
        assert problem in second.start()
    finally:
        second.stop()
        monkeypatch.setattr(module, "CLASS_NAME", "VoiceAssistantTest")


@pytest.mark.parametrize("choice, event", [
    (module.MENU_TALK, (ACTIVATE,)), (module.MENU_WAKE, (TOGGLE_WAKE, False)),
    (module.MENU_HELP, (HELP,)), (module.MENU_QUIT, (QUIT,))])
def test_menu(tray, reported, monkeypatch, choice, event):
    class User32:
        """The real functions, except that the menu closes at once with a choice."""
        def __getattr__(self, name):
            return getattr(real, name)

        def TrackPopupMenu(self, *_):
            return choice

    real = tray._user32
    monkeypatch.setattr(tray, "_user32", User32())
    tray.show_state(True, "on")
    post(tray, module.WM_ICON, module.WM_RBUTTONUP)
    assert reported.get(timeout=5) == event
