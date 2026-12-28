"""Tests for the background worker, with fake listening and speaking."""

import threading
import time
from types import SimpleNamespace

import pytest

from assistant import worker as module
from assistant.conversation import Conversation, Reply
from assistant.memory import Memory
from assistant.speech_in import Heard, SpeechInError
from assistant.worker import EARS, EXIT, HEARD, LEVEL, LISTENING, NEWS, NOTE, READY, REPLY, STATUS, Event, Worker

QUIET = "quiet"  # only in the tests: the microphone is open and nobody says anything


class Setup:
    """A running worker with a stand-in for the speech_in module.

    Its microphone "hears" the given lines, one per listen, and then stays open in silence.
    `woken` holds what follows the wake phrase; without any, waiting for it just goes on.
    """

    def __init__(self, commands, heard=(), woken=(), speak=None, prepare=None, transcript="", memory=None, greet=False):
        self.heard, self.woken = list(heard), list(woken)
        self.transcript = transcript
        self.spoken: list[str] = []
        self.threads: set[str] = set()
        self.grammars: list[list[str]] = []
        self.searches = 0
        self.prepare = prepare or (lambda: None)
        self.conversation = Conversation(commands, memory or Memory(wake_word=False))
        self.speak = speak or self._speak
        self.worker = Worker(self.conversation, ears=self,
                             voice=SimpleNamespace(speak=self.speak, prepare=lambda: None))
        self.worker.start(greet)
        self.start_events = self.until_quiet() if greet else self.until_ready()

    # The same functions as in speech_in

    def listen(self, grammar, should_stop, on_level):
        self.grammars.append(grammar)
        self.threads.add(threading.current_thread().name)
        on_level(0.5)
        if not self.heard:
            self.worker.events.put(Event(QUIET))
            while not should_stop():
                time.sleep(0.001)
            return Heard("")
        return self._next(self.heard, should_stop)

    def listen_for_wake(self, grammar, should_stop, on_wake, on_level):
        while not self.woken:
            if should_stop():
                return None
            time.sleep(0.001)
        heard = self._next(self.woken, should_stop)
        on_wake()
        return heard

    def transcribe(self, audio):
        return audio.decode() or self.transcript

    def find_microphones_again(self):
        self.searches += 1

    @staticmethod
    def _next(lines, should_stop):
        line = lines.pop(0) if lines else ""
        if isinstance(line, Exception):
            raise line
        line = line(should_stop) if callable(line) else line
        # The "sound" is the sentence itself, so that the second reading can find it again.
        return Heard(line, line.encode()) if isinstance(line, str) else line

    def _speak(self, text):
        self.threads.add(threading.current_thread().name)
        self.spoken.append(text)

    def until_ready(self) -> list:
        """Collect events up to the end of the current job."""
        return self._until(lambda event: event.kind == STATUS and event.value == READY)

    def until_quiet(self) -> list:
        """Collect events until everything was heard and answered and the conversation goes on."""
        return self._until(lambda event: event.kind == QUIET)

    def _until(self, is_last) -> list:
        events = [self.worker.events.get(timeout=5)]
        while not is_last(events[-1]):
            events.append(self.worker.events.get(timeout=5))
        return events

    def say(self, *lines) -> list:
        """Start a conversation with these sentences; returns what happened."""
        self.heard += lines
        self.worker.hear()
        return self.until_quiet()


def values(events, kind) -> list:
    return [event.value for event in events if event.kind == kind]


@pytest.fixture
def start(commands):
    started = []

    def _start(**kwargs) -> Setup:
        started.append(Setup(commands, **kwargs))
        return started[-1]

    yield _start
    for setup in started:
        setup.worker.close()


def test_slow_work_runs_on_the_worker_thread(start):
    setup = start()
    setup.say("open my app")
    assert setup.threads == {"assistant-worker"}


def test_typed_command_runs_and_is_spoken(start, opened):
    setup = start()
    setup.worker.submit("open my app")
    events = setup.until_ready()
    assert opened == ["my-app"]
    assert values(events, REPLY)[0].text == "Opening My App..."
    assert setup.spoken == ["Opening My App..."]


# --- A conversation goes on until the user ends it ---

def test_the_next_request_needs_no_wake_phrase(start, opened):
    setup = start()
    events = setup.say("open my app", "open sales crm")
    assert values(events, HEARD) == ["Open My App", "Open Sales CRM"]
    assert opened == ["my-app", "sales-crm"]


def test_no_does_not_end_the_conversation(start, opened):
    setup = start()
    events = setup.say("stop everything", "no", "open my app")
    assert EXIT not in [event.kind for event in events]
    assert opened == ["my-app"]


def test_silence_does_not_end_the_conversation_and_is_not_answered(start):
    setup = start(transcript="huh")
    events = setup.say("", "", "", "", "", "")
    assert values(events, REPLY) == [] and EXIT not in [event.kind for event in events]
    assert setup.spoken == []


@pytest.mark.parametrize("goodbye", ["thank you", "thank you for the day", "bye"])
def test_goodbye_ends_the_conversation(start, goodbye):
    setup = start()
    setup.heard.append(goodbye)
    setup.worker.hear()
    setup.until_ready()
    events = setup.until_ready()
    assert values(events, EXIT) == [False]  # the wake phrase is off in this test
    setup.heard.append("open my app")       # nobody listens any more
    setup.worker.submit("help")
    assert LISTENING not in values(setup.until_ready(), STATUS)


def test_a_question_is_answered_by_voice(start, opened):
    setup = start()
    events = setup.say("open crm", "number one")
    assert values(events, HEARD) == ["open crm", "number one"]
    assert len(opened) == 1


def test_answer_words_are_only_expected_while_a_question_is_open(start):
    setup = start()
    setup.say("open crm", "cancel")
    first, second = setup.grammars[:2]
    assert "stop" in first and "one" not in first and "yes" not in first
    assert {"one", "yes", "cancel", "open my app"} <= set(second)


def test_typed_question_does_not_open_the_microphone(start):
    setup = start(heard=["yes"])
    setup.worker.submit("stop everything")
    events = setup.until_ready()
    assert LISTENING not in values(events, STATUS)


def test_silence_after_a_question_keeps_it_open(start, opened):
    setup = start()
    events = setup.say("stop everything", "")
    assert len(values(events, REPLY)) == 1  # no second reply, which would remove the buttons
    setup.worker.confirm(True)
    setup.until_quiet()
    assert opened == ["stop-all"]


def test_a_no_that_only_the_second_reading_hears_still_counts(start, opened):
    setup = start()
    setup.say("stop everything", Heard("", b"No."))
    assert setup.spoken[-1].startswith("Okay, cancelled.")
    setup.say(Heard("", b"No."), Heard("", b"Yes."))  # without a question it may be any noise
    assert len(setup.spoken) == 2 and opened == []


def test_an_old_question_is_dropped(start, opened, monkeypatch):
    monkeypatch.setattr(module, "QUESTION_SECONDS", -1)
    setup = start()
    events = setup.say("stop everything", "", "yes")
    assert values(events, REPLY)[1].text == "Never mind. I'm still here."
    assert opened == []


def test_talk_that_is_not_for_the_assistant_is_answered_only_twice(start):
    setup = start(transcript="we should order lunch")
    events = setup.say("", "", "", "")
    assert len(values(events, REPLY)) == 4  # still shown
    assert len(setup.spoken) == module.SPOKEN_DOUBTS
    setup.say("open my app")
    assert setup.spoken[-1] == "Opening My App..."


def record_until_interrupted(started: threading.Event):
    """A recording that only ends when the worker is asked to do something else."""
    def record(should_stop):
        started.set()
        deadline = time.monotonic() + 5
        while not should_stop():
            assert time.monotonic() < deadline, "the recording was never stopped"
            time.sleep(0.001)
        return "open"  # half a sentence, which must be ignored
    return record


@pytest.mark.parametrize("stop", ["stop_listening", "dismiss"])
def test_the_microphone_closes_for_typing_and_when_the_bar_is_closed(start, stop):
    setup = start()
    setup.say()
    getattr(setup.worker, stop)()
    setup.until_ready()
    events = setup.until_ready()
    assert values(events, REPLY) == [] and setup.spoken == []
    time.sleep(0.02)
    assert setup.worker.events.empty()


def test_the_conversation_goes_on_after_typing(start, opened):
    setup = start()
    setup.say()
    setup.worker.stop_listening()
    setup.heard.append("open sales crm")
    setup.worker.submit("open my app")
    setup.until_quiet()
    assert opened == ["my-app", "sales-crm"]


def test_a_click_while_listening_counts_at_once(start, opened):
    listening = threading.Event()
    setup = start(heard=["open crm", record_until_interrupted(listening)])
    setup.worker.hear()
    assert listening.wait(5)
    setup.worker.choose(1)
    setup.until_quiet()
    assert len(opened) == 1


def test_dismissing_drops_the_question(start, opened):
    setup = start()
    setup.worker.submit("stop everything")
    setup.until_ready()
    setup.worker.dismiss()
    setup.until_ready()
    setup.worker.submit("yes")
    setup.until_ready()
    assert opened == []


def test_no_microphone_is_reported_once_and_typing_still_works(start, opened):
    setup = start(heard=[SpeechInError("Microphone not available")])
    setup.worker.hear()
    setup.until_ready()
    assert "Microphone not available" in values(setup.until_ready(), NOTE)[0]
    setup.worker.submit("open my app")
    assert LISTENING not in values(setup.until_ready(), STATUS)
    assert opened == ["my-app"]


# --- The start ---

def test_the_greeting_is_followed_by_listening(start, opened):
    setup = start(greet=True, heard=["i'm fine", "open my app"])
    replies = [reply.text for reply in values(setup.start_events, REPLY)]
    assert replies[0] == "One moment..."
    assert "How are you feeling today?" in replies[1]
    assert replies[2].startswith("Glad to hear that!")
    assert opened == ["my-app"]


def test_starting_again_greets_but_not_in_the_middle_of_a_conversation(start):
    setup = start()
    setup.worker.greet()
    setup.until_quiet()
    setup.worker.greet()
    setup.until_quiet()
    assert len(setup.spoken) == 1


def test_a_quiet_start_says_nothing(start):
    setup = start()
    assert values(setup.start_events, REPLY) == [] and setup.spoken == []


def test_missing_speech_model_is_reported_at_start(start):
    def no_model():
        raise SpeechInError("Speech model not found")

    setup = start(prepare=no_model)
    assert "You can still type" in values(setup.start_events, NOTE)[0]


def test_unexpected_error_does_not_end_the_worker(start, opened):
    setup = start(heard=[RuntimeError("boom")])
    setup.worker.hear()
    setup.until_ready()
    assert values(setup.until_ready(), NOTE) == ["Something went wrong: boom"]
    setup.worker.submit("open my app")
    setup.until_ready()
    assert opened == ["my-app"]


def test_speech_problem_is_shown(start):
    setup = start(speak=lambda text: "Voice turned off: no speakers")
    setup.worker.submit("help")
    assert values(setup.until_ready(), NOTE) == ["Voice turned off: no speakers"]


def test_close_drops_waiting_jobs(commands, opened):
    speaking, finish = threading.Event(), threading.Event()

    def slow_speak(text):
        speaking.set()
        finish.wait(5)

    worker = Worker(Conversation(commands, Memory(wake_word=False)),
                    ears=SimpleNamespace(prepare=lambda: None),
                    voice=SimpleNamespace(speak=slow_speak, prepare=lambda: None))
    worker.start()
    assert speaking.wait(5)
    worker.submit("open my app")   # waits behind the greeting
    worker.close(timeout=0)        # the assistant is closed meanwhile
    finish.set()
    worker.close()
    assert not worker._thread.is_alive()
    assert opened == []


# --- Waiting for the wake phrase ---

def test_wake_phrase_with_a_command_runs_it(start, opened):
    setup = start(memory=Memory())
    setup.woken.append("open my app")
    events = setup.until_quiet()  # and the conversation goes on
    assert values(events, STATUS)[0] == LISTENING  # this is what makes the bar appear
    assert values(events, HEARD) == ["Open My App"]
    assert opened == ["my-app"]


def test_the_wake_phrase_alone_is_answered(start, opened):
    setup = start(memory=Memory(), heard=["open my app", "", "", "", ""])
    setup.woken.append(Heard("", is_call=True))
    setup.until_quiet()
    assert setup.spoken == ["Yes, Ashwin?", "Opening My App..."]


def test_a_wrong_wake_up_ends_by_itself(start):
    setup = start(memory=Memory(), heard=[""] * module.CALL_TRIES)
    setup.woken.append(Heard("", is_call=True))
    events = setup._until(lambda event: event.kind == EXIT)
    assert events[-1].value is True  # the wake phrase starts the next conversation
    assert setup.spoken == ["Yes, Ashwin?"]


def test_jobs_are_done_while_waiting_for_the_wake_phrase(start, opened):
    setup = start(memory=Memory())
    setup.worker.submit("open my app")
    setup.until_ready()
    setup.woken.append("open sales crm")
    setup.until_quiet()
    assert opened == ["my-app", "sales-crm"]


def test_switching_the_wake_word_off_closes_the_microphone(start, opened):
    setup = start(memory=Memory())
    setup.worker.set_wake_word(False)
    events = setup.until_ready()
    while EARS not in [event.kind for event in events]:
        events.append(setup.worker.events.get(timeout=5))
    assert values(events, EARS)[-1] == "off"
    setup.woken.append("open my app")
    setup.worker.submit("help")
    setup.until_ready()
    assert opened == []


def test_a_lost_microphone_is_tried_again(start, opened, monkeypatch):
    monkeypatch.setattr(module, "RETRY_SECONDS", 0.01)
    setup = start(memory=Memory())
    setup.woken += [SpeechInError("unplugged"), RuntimeError("driver"), "open my app"]
    events = setup.until_quiet()
    assert "Can't listen: unplugged" in values(events, EARS)
    assert setup.searches == 2
    assert opened == ["my-app"]


# --- Words that are not on the word list ---

def test_a_sentence_without_known_words_is_still_answered(start):
    setup = start(transcript="the money thing")
    events = setup.say("", "cancel")
    assert values(events, HEARD) == ["the money thing", "cancel"]
    assert "don't know" in values(events, REPLY)[0].text


def test_a_new_phrase_is_learned_by_voice(start, opened):
    setup = start(transcript="the money thing")
    setup.say("", "number one", "yes")
    assert len(opened) == 1
    assert list(setup.conversation.memory.phrases.values()) == [["the money thing"]]
    setup.say()  # from now on its words are on the list
    assert "the money thing" in setup.grammars[-1]


# --- News from the projects thread ---

def test_news_is_shown_and_spoken(start):
    setup = start()
    setup.conversation.projects.report("Shop is ready.")
    assert values(setup.until_ready(), NEWS) == ["Shop is ready."]
    assert setup.spoken[-1] == "Shop is ready."


def test_news_does_not_replace_an_open_question(start, opened):
    setup = start()
    setup.worker.submit("stop everything")
    setup.until_ready()
    setup.conversation.projects.report("Shop is ready.")
    events = setup.until_ready()
    assert values(events, NOTE) == ["Shop is ready."] and values(events, NEWS) == []
    setup.worker.confirm(True)
    setup.until_ready()
    assert opened == ["stop-all"]


def test_loudness_is_passed_on(start):
    assert values(start().say("help"), LEVEL) == [0.5, 0.5]


def test_what_comes_after_a_reply_waits_until_it_was_said(start):
    order = []
    setup = start(speak=order.append)
    setup.conversation.handle = lambda _text: Reply("Okay.", after=lambda: order.append("pressed"))
    setup.worker.submit("start dictation")
    setup.until_ready()
    assert order == ["Okay.", "pressed"]


def test_a_dictation_gets_the_microphone_for_itself(start):
    setup = start()
    setup.conversation.handle_speech = lambda *_: Reply("Okay.", after=lambda: None)
    setup.heard.append("start dictation")
    setup.worker.hear()
    setup.until_ready()
    assert EXIT in [event.kind for event in setup.until_ready()]


def test_a_problem_after_the_reply_is_shown_and_spoken(start):
    setup = start()
    setup.conversation.handle = lambda _text: Reply("Okay.", after=lambda: Reply("No such button."))
    setup.worker.submit("start dictation")
    assert [reply.text for reply in values(setup.until_ready(), REPLY)] == ["Okay.", "No such button."]
    assert setup.spoken == ["Okay.", "No such button."]


def test_a_reading_without_doubt_is_passed_on(start, opened):
    setup = start()
    setup.say(Heard("open my app", b"Up a mile", is_certain=True))
    assert opened == ["my-app"]
