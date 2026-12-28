"""Runs everything slow (listening, launching, speaking) on one background thread.

The bar must stay responsive, so it never does this work itself. It adds
jobs to one queue and reads what happened from another:

    bar  -- jobs -->   worker thread
    bar  <-- events -- worker thread

One thread does one job at a time, so the assistant never listens to its own voice,
and only this thread touches the Conversation, so it needs no locks.

While there is nothing to do, the thread listens. In a conversation it listens for the next
request, until the user says goodbye. Otherwise it waits for the wake phrase, if that is on.
"""

import queue
import threading
import time
from dataclasses import dataclass
from typing import Any

from assistant import speech_in, speech_out
from assistant.conversation import Conversation, Reply
from assistant.speech_in import Heard, SpeechInError, build_grammar, is_request

# Event kinds
STATUS = "status"  # value: one of the states below
HEARD = "heard"    # value: the text that was understood
REPLY = "reply"    # value: a Reply to show
NEWS = "news"      # value: something that happened by itself, e.g. "My App is ready"
NOTE = "note"      # value: a problem or hint, shown but not spoken
LEVEL = "level"    # value: how loud the microphone is right now, 0 to 1
EARS = "ears"      # value: "on", "off", or why waiting for the wake phrase is not possible
EXIT = "exit"      # the conversation is over; value: whether the wake phrase starts the next one

# States
READY = "Ready"
LISTENING = "Listening..."
WORKING = "Working..."
SPEAKING = "Speaking..."

EARS_ON = "on"
EARS_OFF = "off"
RETRY_SECONDS = 15  # how long to wait before trying a missing microphone again
QUESTION_SECONDS = 30  # a forgotten question must not wait for a "yes" forever
CALL_TRIES = 3  # something that sounded like the wake phrase may be followed by nothing this often
SPOKEN_DOUBTS = 2  # after this many unclear sentences in a row, the user is probably talking to someone else


@dataclass
class Event:
    """Something that happened on the worker thread."""

    kind: str
    value: Any = None


class Worker:
    """ears and voice are the speech modules; the tests pass stand-ins without any sound."""

    def __init__(self, conversation: Conversation, ears=speech_in, voice=speech_out):
        self.events: queue.Queue[Event] = queue.Queue()
        self._jobs: queue.Queue = queue.Queue()
        self._conversation = conversation
        self._ears, self._voice = ears, voice
        self._ears_state = ""
        self._is_talking = False       # a conversation is open: listen again after every answer
        self._is_typing = False        # the user is typing, so the microphone waits
        self._tries: int | None = None  # how often nothing may be heard before the conversation ends; None = always
        self._doubts = 0               # unclear sentences in a row
        self._asked_at = 0.0           # when the open question was asked
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="assistant-worker", daemon=True)
        # Projects report from their own thread, so this must only queue a job.
        conversation.projects.report = self.announce

    # --- Called by the bar. These only queue work, so they return at once. ---

    def start(self, greet: bool = True, problem: str = "") -> None:
        self._thread.start()
        self._jobs.put(lambda: self._prepare(greet, problem))

    def greet(self) -> None:
        """Start a conversation with a greeting, unless there is one already."""
        self._jobs.put(self._greet)

    def submit(self, text: str) -> None:
        self._jobs.put(lambda: self._read(text))

    def choose(self, number: int) -> None:
        self._jobs.put(lambda: self._show(self._conversation.choose(number)))

    def confirm(self, is_yes: bool) -> None:
        self._jobs.put(lambda: self._show(self._conversation.confirm(is_yes)))

    def hear(self) -> None:
        """Start a conversation, or go on with it after typing."""
        self._jobs.put(self._begin_talk)

    def stop_listening(self) -> None:
        """Close the microphone while the user types."""
        # Any waiting job also ends a recording (see _has_job).
        self._jobs.put(lambda: setattr(self, "_is_typing", True))

    def dismiss(self) -> None:
        """End the conversation and drop the open question."""
        self._jobs.put(self._end_talk)

    def set_wake_word(self, is_on: bool) -> None:
        self._jobs.put(lambda: self._show(self._conversation.set_wake_word(is_on)))

    def announce(self, text: str) -> None:
        self._jobs.put(lambda: self._announce(text))

    def close(self, timeout: float = 3.0) -> None:
        """Stop the thread; jobs still waiting in the queue are dropped."""
        self._closing.set()
        self._conversation.projects.close()
        self._jobs.put(None)  # ends the current recording or wakes the waiting thread
        if self._thread.is_alive():
            self._thread.join(timeout)

    # --- Runs on the worker thread. ---

    def _loop(self) -> None:
        while True:
            job = self._next_job()
            if self._closing.is_set():
                return
            if job != self._listen_on:
                self._emit(STATUS, WORKING)
            try:
                job()
            except Exception as exc:
                # An uncaught error would end the thread and leave the bar
                # waiting forever, so report it and carry on with the next job.
                self._emit(NOTE, f"Something went wrong: {exc}")
                if job == self._listen_on:
                    self._is_talking = False  # or it would fail again at once, over and over
            self._emit(STATUS, READY)

    def _has_job(self) -> bool:
        return not self._jobs.empty()

    def _next_job(self):
        """Return the next job. Until there is one, go on listening or wait for the wake phrase."""
        if self._is_talking and not self._is_typing and not self._has_job():
            return self._listen_on
        while not self._has_job() and self._conversation.memory.wake_word:
            self._set_ears(EARS_ON)
            try:
                heard = self._ears.listen_for_wake(self._grammar(), self._has_job, self._woken, self._level)
            except Exception as exc:
                # Laptops lose their microphone all the time (headset switched off, sleep).
                # Keep trying quietly; a job that arrives meanwhile is done at once.
                self._set_ears(f"Can't listen: {exc}")
                try:
                    return self._jobs.get(timeout=RETRY_SECONDS)
                except queue.Empty:
                    self._ears.find_microphones_again()
                    continue
            if heard is not None:
                return lambda: self._answer_call(heard)
        if not self._conversation.memory.wake_word:
            self._set_ears(EARS_OFF)
        return self._jobs.get()

    def _emit(self, kind: str, value: Any = None) -> None:
        self.events.put(Event(kind, value))

    def _level(self, loudness: float) -> None:
        self._emit(LEVEL, loudness)

    def _set_ears(self, state: str) -> None:
        if state != self._ears_state:
            self._ears_state = state
            self._emit(EARS, state)

    def _woken(self) -> None:
        self._emit(STATUS, LISTENING)

    def _grammar(self) -> list[str]:
        return build_grammar(self._conversation.commands, self._conversation.extra_phrases)

    def _prepare(self, greet: bool, problem: str) -> None:
        """Load everything, then greet the user. The microphone gets ready while the greeting is spoken."""
        if greet:
            self._emit(REPLY, Reply("One moment..."))
        problems = [problem] if problem else []

        def load_ears():
            try:
                self._ears.prepare()
            except SpeechInError as exc:
                problems.append(f"Can't listen: {exc}. You can still type commands.")

        loading = threading.Thread(target=load_ears, name="assistant-loading", daemon=True)
        loading.start()
        self._voice.prepare()  # first, so that the greeting is seen and heard at the same time
        if greet and not self._has_job():
            self._greet()
        loading.join()
        for text in problems:
            self._emit(NOTE, text)

    # The conversation

    def _begin_talk(self, tries: int | None = None) -> None:
        self._is_talking, self._is_typing = True, False
        self._tries, self._doubts = tries, 0

    def _end_talk(self) -> None:
        self._is_talking = self._is_typing = False
        self._conversation.forget_question()

    def _leave(self) -> None:
        """End the conversation and hide the bar."""
        self._end_talk()
        self._emit(EXIT, self._conversation.memory.wake_word)

    def _greet(self) -> None:
        if not self._is_talking:
            self._begin_talk()
            self._show(self._conversation.greet())

    def _read(self, text: str) -> None:
        """Answer a typed input."""
        self._is_typing = False
        self._show(self._conversation.handle(text))

    def _answer_call(self, heard: Heard) -> None:
        """Answer the wake phrase and what followed it.

        Other words can sound like the wake phrase. Such a conversation ends by itself if nothing useful follows.
        """
        self._begin_talk(CALL_TRIES)
        self._answer(heard)

    def _listen_on(self) -> None:
        """Listen for the next thing the user says."""
        heard = self._hear_once()
        if heard is not None:
            self._answer(heard)

    def _show(self, reply: Reply) -> None:
        """Send a reply to the bar and say it out loud."""
        self._emit(REPLY, reply)
        self._asked_at = time.monotonic()
        self._doubts = self._doubts + 1 if reply.is_unsure else 0
        if self._doubts <= SPOKEN_DOUBTS:
            self._say(reply.speech)
        if reply.is_exit:
            self._leave()
        if reply.after:
            problem = reply.after()
            if problem:
                self._show(problem)
            else:
                # Another program listens now, such as a dictation. It must have the user for itself.
                self._leave()

    def _say(self, text: str) -> None:
        self._emit(STATUS, SPEAKING)
        problem = self._voice.speak(text)
        if problem:
            self._emit(NOTE, problem)

    def _announce(self, text: str) -> None:
        """Tell the user something that is not an answer, such as "My App is ready"."""
        # News would replace the open question and its buttons; a note leaves them alone.
        self._emit(NOTE if self._conversation.is_waiting else NEWS, text)
        self._say(text)

    def _answer(self, heard: Heard) -> None:
        """Answer what was heard, or do nothing if nobody spoke."""
        if heard.is_call:
            self._show(self._conversation.called())
            self._use_up_try()
            return
        said = self._ears.transcribe(heard.audio)
        if not is_request(heard.text, said) and not self._conversation.is_answered_by(said):
            self._nothing_heard()
            return
        spoken = self._conversation.understand(heard.text, said, heard.is_certain)
        self._emit(HEARD, spoken.text)
        reply = self._conversation.handle_speech(heard.text, spoken)
        self._show(reply)
        if reply.is_unsure:
            self._use_up_try()
        else:
            self._tries = None  # a real conversation

    def _use_up_try(self) -> None:
        """Count a call that led to nothing."""
        if self._tries is not None and self._is_talking:
            self._tries -= 1
            if self._tries < 0:
                self._leave()

    def _hear_once(self) -> Heard | None:
        """Record one input; None if it was interrupted or listening is not possible."""
        self._emit(STATUS, LISTENING)
        try:
            heard = self._ears.listen(self._grammar(), self._has_job, self._level)
        except SpeechInError as exc:
            self._is_talking = False  # or it would fail again at once, over and over
            self._emit(NOTE, f"Can't listen: {exc}. You can still type commands.")
            return None
        # A waiting job means the user clicked, typed or dismissed instead of speaking.
        return None if self._has_job() else heard

    def _nothing_heard(self) -> None:
        """Stay silent and go on listening. Only an old question is dropped."""
        if self._conversation.is_waiting and time.monotonic() - self._asked_at > QUESTION_SECONDS:
            self._conversation.forget_question()
            self._emit(REPLY, Reply("Never mind. I'm still here."))
        self._use_up_try()
