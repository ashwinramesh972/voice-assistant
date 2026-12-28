"""The small bar at the bottom of the screen. It stays as long as a conversation goes on.

While nobody says anything it shrinks to a small sign that the microphone is open.

tkinter may only be used from the thread that created it. The worker and the tray
icon therefore never touch a widget; the bar picks up their events with a timer (_poll).
"""

import ctypes
import queue
import sys
import tkinter as tk
from ctypes import wintypes

from assistant.conversation import Conversation, Reply
from assistant.memory import Memory
from assistant.tray import ACTIVATE, GREET, HELP, QUIT, SHORTCUT_TEXT, TOGGLE_WAKE, Tray
from assistant.worker import (EARS, EARS_ON, EXIT, HEARD, LEVEL, LISTENING, NEWS, NOTE, READY, REPLY, SPEAKING,
                              STATUS, WORKING, Event, Worker)

POLL_MS = 40          # while the bar is visible; also the speed of its animations
POLL_HIDDEN_MS = 120  # while it is hidden, to use less power
HIDE_SECONDS = 3      # after a goodbye or some news
HIDE_NOTE_SECONDS = 7      # after a problem or a list, which take longer to read
HIDE_QUESTION_SECONDS = 30  # a forgotten question must not wait for a "yes" forever
SHRINK_SECONDS = 6  # of silence in a conversation; the bar would cover what the user is working on

LISTENING_TEXT = "Listening..."
LISTENING_HINT = 'Listening... Say "thank you" when you are done.'

WIDTH = 460
SMALL_WIDTH = 70
MARGIN = 18  # distance to the taskbar
SLIDE = 14   # how far the bar moves up while it appears

BACKGROUND = "#12161d"
PANEL = "#1f2632"
TEXT = "#e6eaf0"
MUTED = "#8b95a5"
ACCENT = "#4c8dff"
STATUS_COLORS = {READY: "#3fb97f", LISTENING: ACCENT, WORKING: "#f2b84b", SPEAKING: "#3fb97f"}
FONT = ("Segoe UI", 12)
SMALL_FONT = ("Segoe UI", 10)
SOUND_BARS = (0.45, 0.8, 1.0, 0.7, 0.4)  # relative heights, highest in the middle


class Bar:
    def __init__(self, root: tk.Tk, worker: Worker):
        self.root = root
        self.worker = worker
        self.tray: Tray | None = None  # connected later; the tests run without one
        self.status = READY
        self.is_open = True
        self.is_visible = False
        self._scale = root.winfo_fpixels("1i") / 96  # 1.25 on a display scaled to 125%
        self._shown = 0.0        # 0 = hidden, 1 = fully visible, in between while it moves
        self._level = 0.0        # loudness, falling slowly so the sound bars do not flicker
        self._hide_in: float | None = None  # seconds until the bar hides; None = stay
        self._has_question = False
        self._has_hint = False   # the note is only a hint, so a problem may replace it
        self._is_small = False
        self._quiet_for = 0.0    # seconds of silence in a conversation
        self._hear_requested = False
        self._is_dismissed = False  # closed by the user, while the worker is still finishing

        root.withdraw()
        root.overrideredirect(True)  # no title bar and no taskbar button
        root.configure(bg=BACKGROUND)
        root.attributes("-topmost", True)
        root.bind("<Escape>", lambda _event: self.dismiss())
        root.bind("<Key>", self._start_typing)

        top = tk.Frame(root, bg=BACKGROUND)
        top.pack(fill="x", padx=self._px(16), pady=self._px(12))
        self.sound = tk.Canvas(top, width=self._px(38), height=self._px(34), bg=BACKGROUND, highlightthickness=0)
        self.sound.pack(side="left", padx=(0, self._px(12)))
        self._bars = [self.sound.create_line(0, 0, 0, 0, width=self._px(4), capstyle="round") for _ in SOUND_BARS]
        self.close_button = close = tk.Label(top, text="✕", bg=BACKGROUND, fg=MUTED, font=SMALL_FONT, cursor="hand2")
        close.pack(side="right", padx=(self._px(12), 0))
        close.bind("<Button-1>", lambda _event: self.dismiss())

        self.lines = lines = tk.Frame(top, bg=BACKGROUND)
        lines.pack(side="left", fill="x", expand=True)
        wrap = self._px(WIDTH - 130)
        self.you = tk.Label(lines, bg=BACKGROUND, fg=MUTED, font=SMALL_FONT, anchor="w", justify="left", wraplength=wrap)
        self.message = tk.Label(lines, bg=BACKGROUND, fg=TEXT, font=FONT, anchor="w", justify="left", wraplength=wrap)
        self.entry = tk.Entry(lines, bg=PANEL, fg=TEXT, insertbackground=TEXT, font=FONT, relief="flat")
        self.entry.bind("<Return>", self.press_enter)
        self.note = tk.Label(lines, bg=BACKGROUND, fg=MUTED, font=SMALL_FONT, anchor="w", justify="left", wraplength=wrap)
        self.message.pack(fill="x")

        self.choices_frame = tk.Frame(root, bg=BACKGROUND)
        root.update_idletasks()  # creates the real window, which the next line needs
        _round_corners(root)
        self._poll()

    # --- User actions ---

    def activate(self) -> None:
        """The shortcut or the tray icon: open the bar and listen, or close it again."""
        self._is_dismissed = False
        if self.is_visible and self.status == LISTENING:
            self.dismiss()
            return
        self.show(take_focus=True)
        # Pressed again while it is still speaking: one waiting request is enough.
        if not self._hear_requested:
            self._hear_requested = True
            self.worker.hear()

    def press_enter(self, _event=None) -> None:
        text = self.entry.get().strip()
        self._stop_typing()
        if text:
            self._set_line(self.you, f"You: {text}")
            self.worker.submit(text)
        else:
            self.worker.hear()  # nothing typed after all, so go on listening

    def pick(self, number: int, name: str) -> None:
        self._clear_choices()
        self._set_line(self.you, f"You: {name}")
        self.worker.choose(number)

    def answer(self, is_yes: bool) -> None:
        self._clear_choices()
        self._set_line(self.you, "You: yes" if is_yes else "You: no")
        self.worker.confirm(is_yes)

    def dismiss(self) -> None:
        """Hide the bar, stop listening and drop the open question."""
        self._is_dismissed = True
        self.worker.dismiss()
        self._clear_choices()
        self._stop_typing()
        self.hide()

    def close(self) -> None:
        self.is_open = False
        self.root.destroy()

    def _start_typing(self, event) -> None:
        """The first typed letter turns the message into a text field."""
        if self.entry.winfo_ismapped() or not event.char.isprintable() or not event.char:
            return
        self._set_small(False)
        self.message.pack_forget()
        self._set_line(self.note, "")
        self.entry.pack(fill="x", ipady=self._px(4))
        self.entry.insert("end", event.char)
        self.entry.focus_set()
        self.worker.stop_listening()  # typing and speaking at the same time would answer twice
        self._place()

    def _stop_typing(self) -> None:
        self.entry.delete(0, "end")
        if self.entry.winfo_manager():
            self.entry.pack_forget()
            self.message.pack(fill="x")
            self.root.focus_set()

    # --- Showing and hiding ---

    def show(self, take_focus: bool = False) -> None:
        """Show the bar. Only a key press or click may take the focus: when the bar appears
        by itself, the user may be typing in another program."""
        self._hide_in = None
        if not self.is_visible:
            self.is_visible = True
            self._set_small(False)
            self._set_line(self.you, "")
            self._set_line(self.note, "")
            self._set_line(self.message, LISTENING_TEXT)
            if self._shown == 0:
                self.root.attributes("-alpha", 0.0)
            self._place()
            _show_without_focus(self.root)
        if take_focus:
            self.root.focus_force()

    def hide(self) -> None:
        self.is_visible = False  # _animate fades it out
        self._hide_in = None

    def _px(self, size: float) -> int:
        return round(size * self._scale)

    def _place(self) -> None:
        """Put the bar in the middle above the taskbar. It grows upwards when it gets taller."""
        self.root.update_idletasks()
        left, _top, right, bottom = _work_area(self.root)
        width, height = self._px(SMALL_WIDTH if self._is_small else WIDTH), self.root.winfo_reqheight()
        x = (left + right - width) // 2
        y = bottom - height - self._px(MARGIN) + round((1 - self._shown) * self._px(SLIDE))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _set_small(self, is_small: bool) -> None:
        """Shrink to the sound bars, or show the text again."""
        self._quiet_for = 0.0
        if is_small == self._is_small:
            return
        self._is_small = is_small
        self.sound.pack_configure(padx=0 if is_small else (0, self._px(12)))  # or the last bars are cut off
        if is_small:
            self.lines.pack_forget()
            self.close_button.pack_forget()
        else:
            self.close_button.pack(side="right", padx=(self._px(12), 0))
            self.lines.pack(side="left", fill="x", expand=True)
        self._place()

    def _animate(self) -> None:
        target = 1.0 if self.is_visible else 0.0
        if self._shown != target:
            step = 0.25 if self.is_visible else -0.34
            self._shown = min(1.0, max(0.0, self._shown + step))
            self.root.attributes("-alpha", self._shown)
            self._place()
            if self._shown == 0:
                self.root.withdraw()
        if self._shown:
            self._draw_sound()

    def _draw_sound(self) -> None:
        """Bars that move with the microphone while listening, and rest as dots otherwise."""
        self._level *= 0.85
        loud = min(1.0, self._level * 4) if self.status == LISTENING else 0.0
        middle, step = self._px(17), self._px(7.5)
        for index, (bar, share) in enumerate(zip(self._bars, SOUND_BARS)):
            x = self._px(4) + index * step
            half = self._px(1 + 13 * share * loud)
            self.sound.coords(bar, x, middle - half, x, middle + half)
            self.sound.itemconfigure(bar, fill=STATUS_COLORS[self.status])

    def _count_down(self, seconds: float) -> None:
        """Hide the bar once nothing has happened for a while, or shrink it during a conversation."""
        if not self.is_visible:
            return
        if self.entry.winfo_manager() or self._is_under_mouse():
            self._set_small(False)  # the user is typing or about to click
            return
        if self._hide_in is None:
            if self.status == LISTENING and not self._has_question:
                self._quiet_for += seconds
                if self._quiet_for >= SHRINK_SECONDS:
                    self._set_small(True)
            return
        self._hide_in -= seconds
        if self._hide_in <= 0:
            self.dismiss()

    def _is_under_mouse(self) -> bool:
        x, y = self.root.winfo_pointerxy()
        left, top = self.root.winfo_rootx(), self.root.winfo_rooty()
        return left <= x < left + self.root.winfo_width() and top <= y < top + self.root.winfo_height()

    # --- Events from the worker and the tray icon ---

    def _poll(self) -> None:
        """Handle every waiting event, then look again shortly."""
        interval = POLL_MS if self._shown or self.is_visible else POLL_HIDDEN_MS
        try:
            while self.is_open:
                self._handle_event(self.worker.events.get_nowait())
        except queue.Empty:
            self._animate()
            self._count_down(interval / 1000)
        finally:
            if self.is_open:
                self.root.after(interval, self._poll)

    def _handle_event(self, event: Event) -> None:
        kind, value = event.kind, event.value
        if kind == STATUS:
            self._set_status(value)
        elif kind == LEVEL:
            self._level = max(self._level, value)
        elif kind in (HEARD, REPLY, NOTE) and self._is_dismissed:
            pass  # belongs to what the user has just closed
        elif kind == HEARD:
            self._set_small(False)
            self._set_line(self.note, "")
            self._set_line(self.you, f"You said: {value}")
        elif kind == REPLY:
            self._show_reply(value)
        elif kind == NEWS:
            self._show_reply(Reply(value))
            self._set_line(self.you, "")  # not an answer to the last thing the user said
        elif kind == NOTE:
            self.show()
            self._set_small(False)
            self._has_hint = False
            self._set_line(self.note, value)
        elif kind == EARS and self.tray:
            self.tray.show_state(value == EARS_ON, value)
        elif kind == EXIT:
            # Only the conversation is over; "Quit" in the tray menu ends the assistant.
            self._show_hint(f'Say "Hey Ash" or press {SHORTCUT_TEXT} when you need me.' if value
                            else f"Press {SHORTCUT_TEXT} when you need me.")
        elif kind == ACTIVATE:
            self.activate()
        elif kind == GREET:
            self._is_dismissed = False
            self.show(take_focus=True)
            self.worker.greet()
        elif kind == HELP:
            self._is_dismissed = False
            self.show(take_focus=True)
            self.worker.submit("help")
        elif kind == TOGGLE_WAKE:
            self.worker.set_wake_word(value)
        elif kind == QUIT:
            self.close()

    def _set_status(self, status: str) -> None:
        self.status = status
        if status == LISTENING:
            self._hear_requested = False
            if self._is_dismissed:
                return
            self.show()
            # The last answer stays readable while the next request is recorded.
            if self.message["text"] != LISTENING_TEXT and not self.note["text"]:
                self._show_hint(LISTENING_HINT)
        elif status == READY:
            self._is_dismissed = False
            if not self.is_visible:
                return
            if self._has_question:
                self._hide_in = HIDE_QUESTION_SECONDS
            else:
                has_problem = self.note["text"] and not self._has_hint
                self._hide_in = HIDE_NOTE_SECONDS if has_problem or "\n" in self.message["text"] else HIDE_SECONDS

    def _show_hint(self, text: str) -> None:
        self._has_hint = True
        self._set_line(self.note, text)

    def _show_reply(self, reply: Reply) -> None:
        self.show()
        self._set_small(False)
        self._clear_choices()
        self._set_line(self.note, "")
        self._set_line(self.message, reply.text)
        for number, command in enumerate(reply.choices, start=1):
            name = command["name"]
            # number and name are bound as defaults: a plain closure would make
            # every button use the values of the last loop round.
            self._add_choice(f"{number}. {name}", lambda number=number, name=name: self.pick(number, name))
        if reply.needs_confirm:
            self._add_choice("Yes", lambda: self.answer(True))
            self._add_choice("No", lambda: self.answer(False))
        self._has_question = bool(reply.choices) or reply.needs_confirm
        self._place_choices(columns=2 if reply.needs_confirm or len(reply.choices) > 3 else 1)

    # --- Widgets ---

    def _set_line(self, label: tk.Label, text: str) -> None:
        """Change one line of the bar; empty lines take no space."""
        label.configure(text=text)
        if label is not self.message:
            if not text:
                label.pack_forget()
            elif label is self.you:
                label.pack(fill="x", before=self._main_widget())
            else:
                label.pack(fill="x")
        if self.is_visible:
            self._place()

    def _main_widget(self) -> tk.Widget:
        """The message, or the text field that has taken its place."""
        return self.entry if self.entry.winfo_manager() else self.message

    def _add_choice(self, text: str, command) -> None:
        tk.Button(self.choices_frame, text=text, command=command, bg=PANEL, fg=TEXT, font=SMALL_FONT, relief="flat",
                  bd=0, activebackground=ACCENT, activeforeground=TEXT, pady=self._px(6), cursor="hand2",
                  takefocus=False)

    def _place_choices(self, columns: int) -> None:
        buttons = self.choices_frame.winfo_children()
        if buttons:
            for index, button in enumerate(buttons):
                button.grid(row=index // columns, column=index % columns, sticky="ew",
                            padx=self._px(4), pady=(0, self._px(8)))
            self.choices_frame.columnconfigure(0, weight=1, uniform="choices")
            self.choices_frame.columnconfigure(1, weight=columns - 1, uniform="choices" if columns == 2 else "")
            self.choices_frame.pack(fill="x", padx=self._px(12), pady=(0, self._px(6)))
        self._place()

    def _clear_choices(self) -> None:
        self._has_question = False
        for button in self.choices_frame.winfo_children():
            button.destroy()
        self.choices_frame.pack_forget()


def _show_without_focus(root: tk.Tk) -> None:
    """Make the window visible while the user keeps typing in the program they are in."""
    if sys.platform != "win32":
        root.deiconify()
        return
    user32 = ctypes.windll.user32
    active = user32.GetForegroundWindow()
    root.deiconify()  # on Windows this also takes the focus
    root.attributes("-topmost", True)
    if active and user32.GetForegroundWindow() != active:
        user32.SetForegroundWindow(active)


def _round_corners(root: tk.Tk) -> None:
    """Ask Windows 11 for its own smooth corners and shadow; older versions ignore this."""
    try:
        window = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        corner_preference, rounded = 33, ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(window, corner_preference, ctypes.byref(rounded), 4)
    except (AttributeError, OSError):
        pass


def _work_area(root: tk.Tk) -> tuple[int, int, int, int]:
    """The part of the main screen that is not covered by the taskbar."""
    area = wintypes.RECT()
    get_work_area = 0x0030
    try:
        if ctypes.windll.user32.SystemParametersInfoW(get_work_area, 0, ctypes.byref(area), 0):
            return area.left, area.top, area.right, area.bottom
    except AttributeError:
        pass  # not Windows
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def _use_sharp_text() -> None:
    """Ask Windows not to stretch the window on scaled displays, which blurs the text."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass  # not Windows, or already set


def run_bar(commands: list[dict], memory: Memory, greet: bool = True) -> None:
    """Run in the background until the user chooses "Quit" in the tray menu."""
    _use_sharp_text()
    worker = Worker(Conversation(commands, memory))
    root = tk.Tk()
    root.title("Voice Assistant")
    bar = Bar(root, worker)

    tray = Tray(lambda kind, value=None: worker.events.put(Event(kind, value)))
    problem = tray.start()
    bar.tray = tray
    worker.start(greet, problem)
    try:
        root.mainloop()
    finally:
        tray.stop()
        worker.close()
