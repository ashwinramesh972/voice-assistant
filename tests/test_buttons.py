"""Tests for pressing a button in another program. The window itself is always a stand-in."""

from types import SimpleNamespace

import comtypes
import pytest

from assistant import buttons
from assistant.buttons import ButtonError, press_button

BUTTON = SimpleNamespace(CurrentIsEnabled=True)
GREY_BUTTON = SimpleNamespace(CurrentIsEnabled=False)


@pytest.fixture
def screen(monkeypatch):
    """screen(...) sets what each look at the screen finds; the last one repeats. Returns what was pressed."""
    monkeypatch.setattr(buttons, "RETRY_SECONDS", 0.001)

    def _screen(*looks) -> list:
        left, pressed = list(looks), []

        def find(*_):
            look = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(look, Exception):
                raise look
            return look

        monkeypatch.setattr(buttons, "_find", find)
        monkeypatch.setattr(buttons, "_press", lambda _uia, button: pressed.append(button))
        return pressed

    return _screen


@pytest.mark.parametrize("looks", [
    [BUTTON],
    [None, None, BUTTON],                                  # the program is still starting
    [GREY_BUTTON, BUTTON],
    [comtypes.COMError(-1, "window closed", None), BUTTON],  # the window changed while it was searched
])
def test_the_button_is_pressed_once_as_soon_as_it_is_there(screen, looks):
    pressed = screen(*looks)
    press_button("chat.exe", "Dictate", timeout=5)
    assert pressed == [BUTTON]


@pytest.mark.parametrize("look", [None, GREY_BUTTON, comtypes.COMError(-1, "window closed", None)])
def test_a_button_that_never_appears_is_an_error(screen, look):
    pressed = screen(look)
    with pytest.raises(ButtonError):
        press_button("chat.exe", "Dictate", timeout=0.05)
    assert pressed == []


def test_the_program_is_known_by_its_file_name():
    import os
    import sys
    assert buttons._program_of(os.getpid()) == os.path.basename(sys._base_executable).lower()
    assert buttons._program_of(0) == ""
