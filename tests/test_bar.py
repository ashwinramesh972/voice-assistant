"""Tests for the bar: real tkinter widgets with a fake worker."""

import queue
import tkinter as tk

import pytest

from assistant import bar as module
from assistant.bar import Bar
from assistant.conversation import Reply
from assistant.tray import ACTIVATE, GREET, HELP, QUIT, TOGGLE_WAKE
from assistant.worker import (EARS, EXIT, HEARD, LEVEL, LISTENING, NEWS, NOTE, READY, REPLY, SPEAKING, STATUS,
                              WORKING, Event)


class FakeWorker:
    """Records what the bar asks for."""

    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *args))


class FakeTray:
    def __init__(self):
        self.states: list[tuple] = []

    def show_state(self, *state):
        self.states.append(state)


@pytest.fixture(scope="module")
def root():
    # The only real tk.Tk() in the test suite: on Windows, creating a second one in
    # the same process sometimes fails with "Can't find a usable init.tcl".
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def bar(root, monkeypatch):
    # The bar must not appear on the screen or take the focus while the tests run.
    monkeypatch.setattr(module, "_show_without_focus", lambda window: None)
    monkeypatch.setattr(tk.Toplevel, "focus_force", lambda window: focused.append(window))
    monkeypatch.setattr(Bar, "_is_under_mouse", lambda bar: False)
    focused = []
    bar = Bar(tk.Toplevel(root), FakeWorker())
    bar.focused = focused
    yield bar
    if bar.is_open:
        bar.close()


def send(bar, *events: Event) -> None:
    for event in events:
        bar.worker.events.put(event)
    bar._poll()


def wait(bar, seconds: float) -> None:
    bar._count_down(seconds)


def choices(bar) -> list[tk.Button]:
    return bar.choices_frame.winfo_children()


def press(bar, char: str) -> None:
    event = tk.Event()
    event.char = char
    bar._start_typing(event)


def test_starts_hidden(bar):
    assert not bar.is_visible


def test_shortcut_opens_the_bar_and_listens(bar):
    send(bar, Event(ACTIVATE), Event(ACTIVATE))
    assert bar.is_visible and bar.focused
    assert bar.worker.calls == [("hear",)]  # pressing twice does not listen twice


def test_shortcut_while_listening_closes_the_bar(bar):
    send(bar, Event(ACTIVATE), Event(STATUS, LISTENING), Event(ACTIVATE))
    assert not bar.is_visible
    assert bar.worker.calls == [("hear",), ("dismiss",)]


def test_a_closed_bar_is_not_opened_again_by_late_events(bar):
    # Escape right after the shortcut: the worker has already started to listen.
    send(bar, Event(ACTIVATE))
    bar.dismiss()
    send(bar, Event(STATUS, LISTENING), Event(REPLY, Reply("Opening My App...")))
    assert not bar.is_visible
    send(bar, Event(STATUS, READY), Event(STATUS, LISTENING))  # the wake phrase, later
    assert bar.is_visible


def test_wake_phrase_opens_the_bar_without_taking_the_focus(bar):
    send(bar, Event(STATUS, LISTENING))
    assert bar.is_visible
    assert bar.focused == []  # the user may be typing in another program
    assert bar.message["text"] == "Listening..."


def test_background_work_does_not_open_the_bar(bar):
    send(bar, Event(STATUS, WORKING), Event(STATUS, READY), Event(EARS, "on"))
    assert not bar.is_visible


def test_heard_text_and_answer_are_shown(bar):
    send(bar, Event(STATUS, LISTENING), Event(HEARD, "open my app"), Event(REPLY, Reply("Opening My App...")))
    assert bar.you["text"] == "You said: open my app"
    assert bar.message["text"] == "Opening My App..."


def test_bar_hides_itself_after_an_answer(bar):
    send(bar, Event(REPLY, Reply("Opening My App...")), Event(STATUS, SPEAKING))
    wait(bar, 100)
    assert bar.is_visible  # still speaking
    send(bar, Event(STATUS, READY))
    wait(bar, module.HIDE_SECONDS - 1)
    assert bar.is_visible
    wait(bar, 2)
    assert not bar.is_visible


def test_a_question_stays_longer_and_is_dropped_when_the_bar_hides(bar):
    send(bar, Event(REPLY, Reply("Are you sure?", needs_confirm=True)), Event(STATUS, READY))
    wait(bar, module.HIDE_NOTE_SECONDS + 1)
    assert bar.is_visible
    wait(bar, module.HIDE_QUESTION_SECONDS)
    assert not bar.is_visible
    assert bar.worker.calls == [("dismiss",)]  # a "yes" tomorrow must not count


def test_bar_does_not_hide_under_the_mouse(bar, monkeypatch):
    monkeypatch.setattr(Bar, "_is_under_mouse", lambda bar: True)
    send(bar, Event(REPLY, Reply("Opening My App...")), Event(STATUS, READY))
    wait(bar, 100)
    assert bar.is_visible


def test_suggestion_buttons_pick_their_own_number(bar, commands):
    send(bar, Event(REPLY, Reply("Did you mean:", choices=commands[:3])))
    assert [button["text"] for button in choices(bar)] == ["1. My App", "2. Sales CRM", "3. Support CRM"]
    choices(bar)[1].invoke()
    assert bar.worker.calls == [("choose", 2)]
    assert choices(bar) == []  # gone at once, so it cannot be clicked twice


@pytest.mark.parametrize("index, is_yes", [(0, True), (1, False)])
def test_confirm_buttons(bar, index, is_yes):
    send(bar, Event(REPLY, Reply("Are you sure?", needs_confirm=True)))
    choices(bar)[index].invoke()
    assert bar.worker.calls == [("confirm", is_yes)]


def test_question_stays_readable_while_listening_for_its_answer(bar, commands):
    send(bar, Event(REPLY, Reply("Did you mean:", choices=commands[:2])), Event(STATUS, LISTENING),
         Event(NOTE, "No answer heard"))
    assert bar.message["text"] == "Did you mean:"
    assert bar.note["text"] == "No answer heard"
    assert len(choices(bar)) == 2


def test_next_answer_removes_old_buttons(bar, commands):
    send(bar, Event(REPLY, Reply("Did you mean:", choices=commands[:2])), Event(REPLY, Reply("Opening My App...")))
    assert choices(bar) == []


def test_news_is_not_shown_as_an_answer(bar):
    send(bar, Event(HEARD, "open my app"), Event(REPLY, Reply("Opening My App...")), Event(NEWS, "My App is ready."))
    assert bar.message["text"] == "My App is ready."
    assert bar.you["text"] == ""


def test_typing_replaces_listening(bar):
    send(bar, Event(STATUS, LISTENING))
    press(bar, "o")
    assert bar.worker.calls == [("stop_listening",)]
    bar.entry.insert("end", "pen my app ")
    send(bar, Event(STATUS, READY))
    wait(bar, 100)
    assert bar.is_visible  # not while the user is typing
    bar.press_enter()
    assert bar.worker.calls[-1] == ("submit", "open my app")
    assert not bar.entry.winfo_manager()


@pytest.mark.parametrize("char", ["", "\r", "\x1b"])
def test_other_keys_do_not_start_typing(bar, char):
    send(bar, Event(STATUS, LISTENING))
    press(bar, char)
    assert not bar.entry.winfo_manager()


@pytest.mark.parametrize("wake_word, hint", [(True, 'Say "Hey Ash" or press Ctrl+Shift+A'), (False, "Press Ctrl+Shift+A")])
def test_goodbye_hides_the_bar_but_keeps_the_assistant(bar, wake_word, hint):
    send(bar, Event(REPLY, Reply("See you later!", is_exit=True)), Event(EXIT, wake_word), Event(STATUS, READY))
    assert bar.note["text"].startswith(hint)
    wait(bar, module.HIDE_SECONDS + 1)
    assert not bar.is_visible and bar.is_open


# --- During a conversation ---

def test_the_last_answer_stays_while_the_next_request_is_recorded(bar):
    send(bar, Event(STATUS, LISTENING), Event(HEARD, "open my app"), Event(REPLY, Reply("Opening My App...")),
         Event(STATUS, READY), Event(STATUS, LISTENING))
    assert bar.message["text"] == "Opening My App..."
    assert "thank you" in bar.note["text"]


def test_the_bar_shrinks_in_silence_but_never_hides(bar):
    send(bar, Event(REPLY, Reply("Opening My App...")), Event(STATUS, READY), Event(STATUS, LISTENING))
    wait(bar, module.SHRINK_SECONDS + 1)
    assert bar.is_visible and bar._is_small
    send(bar, Event(STATUS, READY), Event(STATUS, LISTENING))  # nobody spoke
    wait(bar, 1000)
    assert bar.is_visible and bar._is_small


def test_the_small_bar_shows_all_sound_bars(bar):
    send(bar, Event(STATUS, LISTENING))
    bar._set_small(True)
    bar.root.update_idletasks()
    assert bar.root.winfo_reqwidth() <= bar._px(module.SMALL_WIDTH)


@pytest.mark.parametrize("event", [Event(HEARD, "open my app"), Event(REPLY, Reply("Yes?")), Event(NOTE, "No microphone"),
                                   Event(NEWS, "My App is ready.")])
def test_anything_new_shows_the_whole_bar_again(bar, event):
    send(bar, Event(STATUS, LISTENING))
    wait(bar, module.SHRINK_SECONDS)
    assert bar._is_small
    send(bar, event)
    assert not bar._is_small and bar.lines.winfo_manager()


def test_the_bar_does_not_shrink_while_a_question_is_open(bar):
    send(bar, Event(REPLY, Reply("Are you sure?", needs_confirm=True)), Event(STATUS, LISTENING))
    wait(bar, module.SHRINK_SECONDS + 1)
    assert not bar._is_small


def test_the_mouse_shows_the_whole_bar(bar, monkeypatch):
    send(bar, Event(STATUS, LISTENING))
    wait(bar, module.SHRINK_SECONDS)
    monkeypatch.setattr(Bar, "_is_under_mouse", lambda bar: True)
    wait(bar, 0.1)
    assert not bar._is_small


def test_a_problem_is_not_replaced_by_a_hint(bar):
    send(bar, Event(REPLY, Reply("Hi.")), Event(NOTE, "Voice turned off"), Event(STATUS, READY), Event(STATUS, LISTENING))
    assert bar.note["text"] == "Voice turned off"


def test_starting_the_assistant_again_greets(bar):
    send(bar, Event(GREET))
    assert bar.is_visible and bar.worker.calls == [("greet",)]


def test_nothing_typed_goes_on_listening(bar):
    send(bar, Event(STATUS, LISTENING))
    press(bar, "o")
    bar.entry.delete(0, "end")
    bar.press_enter()
    assert bar.worker.calls == [("stop_listening",), ("hear",)]


def test_tray_menu(bar):
    send(bar, Event(HELP), Event(TOGGLE_WAKE, False))
    assert bar.worker.calls == [("submit", "help"), ("set_wake_word", False)]
    send(bar, Event(QUIT))
    assert not bar.is_open


def test_tray_icon_shows_whether_it_listens(bar):
    bar.tray = FakeTray()
    send(bar, Event(EARS, "on"), Event(EARS, "off"), Event(EARS, "Can't listen: unplugged"))
    assert bar.tray.states == [(True, "on"), (False, "off"), (False, "Can't listen: unplugged")]


def test_sound_bars_follow_the_voice(bar):
    def height():
        left, top, right, bottom = bar.sound.coords(bar._bars[2])
        return bottom - top

    send(bar, Event(STATUS, LISTENING), Event(LEVEL, 0.0))
    quiet = height()
    send(bar, Event(LEVEL, 0.3))
    assert height() > quiet * 3


@pytest.mark.parametrize("amount", [1, 3, 9])
def test_bar_grows_with_its_buttons_and_stays_on_the_screen(bar, commands, amount):
    bar.root.attributes("-alpha", 0.0)  # tkinter only measures windows that are open
    bar.root.deiconify()
    send(bar, Event(REPLY, Reply("Did you mean:", choices=(commands * 3)[:amount])))
    bar._place()
    bar.root.update()
    left, top, right, bottom = module._work_area(bar.root)
    width, height, x, y = (int(part) for part in bar.root.geometry().replace("x", "+").split("+"))
    assert top <= y and y + height < bottom and left < x and x + width < right
    assert height >= sum(button.winfo_reqheight() for button in choices(bar)[::2 if amount > 3 else 1])
