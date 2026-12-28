"""Tests for turning speech into text.

The spoken tests use the real speech model on generated speech instead of a
microphone. They are skipped when the model or a Windows voice is missing.
"""

import json
import queue
import time
import wave
from array import array
from types import SimpleNamespace

import pytest

from assistant import speech_in
from assistant.config import COMMANDS_FILE, load_commands
from assistant.conversation import ANSWER_WORDS, Conversation
from assistant.memory import Memory


def test_grammar_has_every_whole_phrase_and_the_unknown_word(commands):
    grammar = speech_in.build_grammar(commands, ("help",))
    assert {"open my app", "open sales crm", "help", "[unk]"} <= set(grammar)
    assert "crm" not in grammar


def rated(*words: str | tuple[str, float]) -> str:
    """A result the way Vosk writes it: every word with its rating (1 if not given) and half a second long."""
    pairs = [(word, 1.0) if isinstance(word, str) else word for word in words]
    return json.dumps({"text": " ".join(word for word, _ in pairs),
                       "result": [{"word": word, "conf": conf, "start": number / 2, "end": number / 2 + 0.5}
                                  for number, (word, conf) in enumerate(pairs)]})


@pytest.mark.parametrize("text, known, is_call", [
    ("open my app", "open my app", False),
    ("[unk] my app", "my app", False),
    ("hey ash open my app", "open my app", False),
    ("[unk] hey ash open my app", "open my app", False),  # what came before the wake phrase does not count
    ("ash can you open my app", "can you open my app", False),
    ("okay open my app", "okay open my app", False),
    ("hey ash", "", True), ("hi ash", "", True), ("hello ash", "", True), ("okay ash", "", True), ("ash", "", True),
    ("hey", "hey", False), ("open ash", "open ash", False), ("open hello ash", "open hello ash", False), ("hey ash [unk]", "", False), ("", "", False),
])
def test_command_is_read_from_the_result(text, known, is_call):
    heard = speech_in._command_in(rated(*text.split()), b"")
    assert (heard.text, heard.is_call) == (known, is_call)


def test_a_doubtful_name_alone_is_no_call():
    assert not speech_in._command_in(rated(("ash", 0.4)), b"").is_call
    assert not speech_in._command_in(rated(("hello", 0.4), "ash"), b"").is_call
    assert speech_in._command_in(rated(("hey", 0.4), ("ash", 0.4)), b"").is_call


def test_the_sound_of_the_wake_phrase_is_cut_off():
    second = b"\1\0" * speech_in.SAMPLE_RATE
    assert len(speech_in._command_in(rated("hey", "ash", "open"), second * 3).audio) == 2 * len(second)
    assert len(speech_in._command_in(rated("open"), second * 3, skip=1000).audio) == 3 * len(second) - 1000


@pytest.mark.parametrize("known, said, is_one", [
    ("open my app", "", True), ("", "The money thing.", True), ("yes", "", True),
    ("", "Um", False), ("", "Alright.", False), ("the", "", False), ("", "", False),
])
def test_noises_are_no_requests(known, said, is_one):
    assert speech_in.is_request(known, said) is is_one


@pytest.mark.parametrize("quiet_chunks, left", [(0, 0), (1, 1), (8, 1)])
def test_long_silence_before_the_first_word_is_cut(quiet_chunks, left):
    chunk = speech_in.CHUNK_SAMPLES
    quiet, loud = array("h", [50] * chunk).tobytes(), array("h", [9000] * chunk).tobytes()
    assert speech_in._without_lead_silence(quiet * quiet_chunks + loud + quiet) == quiet * left + loud + quiet


def test_the_noise_of_the_room_is_silence_too():
    chunk = speech_in.CHUNK_SAMPLES
    # A room at 5% and a quiet speaker at 28%, with one small click before the first word.
    room, click, speech = (array("h", [level] * chunk).tobytes() for level in (1600, 2600, 9200))
    audio = room * 6 + click + room * 5 + speech * 8 + room * 5
    assert speech_in._without_lead_silence(audio) == room + speech * 8 + room * 5


def test_silence_alone_and_no_sound_at_all_stay_as_they_are():
    assert speech_in._without_lead_silence(b"") == b""
    assert speech_in._without_lead_silence(bytes(9600)) == bytes(9600)


@pytest.mark.parametrize("text, once", [
    ("Open my app. Open my app. Open my app.", "Open my app."),
    ("Switch to our switch to our", "Switch to our"),
    ("Open my app", "Open my app"),
    ("", ""),
])
def test_a_sentence_that_is_repeated_counts_once(text, once):
    assert speech_in._without_repeats(text) == once


@pytest.mark.parametrize("written, text", [(" Open my app. ", "Open my app."), ("拿拿拿", ""), ("...", "")])
def test_only_readable_text_counts(written, text):
    stream = SimpleNamespace(accept_waveform=lambda *_: None, result=SimpleNamespace(text=written))
    model = SimpleNamespace(create_stream=lambda: stream, decode_stream=lambda _: None)
    assert speech_in._read_sentence(model, bytes(3200)) == text


def test_without_the_sentence_model_the_other_one_reads_the_sentence(hear, monkeypatch, tmp_path):
    heard = hear("launch the money report")
    monkeypatch.setattr(speech_in, "_sentence_model", None)
    monkeypatch.setattr(speech_in, "SENTENCE_MODEL_DIR", tmp_path / "missing")
    assert "money" in speech_in.transcribe(heard.audio)


def test_recording_ends_early_when_stopped():
    assert list(speech_in._microphone_chunks(queue.Queue(), lambda: True)) == []


def test_recording_ends_when_the_time_is_up():
    audio = queue.Queue()
    audio.put(b"\0\0")
    assert list(speech_in._microphone_chunks(audio, lambda: False, seconds=0.1)) == [b"\0\0"]


def test_a_silent_microphone_is_not_a_dead_one(monkeypatch):
    monkeypatch.setattr(speech_in, "DEAD_MIC_SECONDS", 0.1)
    with pytest.raises(speech_in.SpeechInError, match="stopped sending"):
        list(speech_in._microphone_chunks(queue.Queue(), lambda: False))


def test_loudness():
    assert speech_in.loudness(b"") == 0
    assert speech_in.loudness(array("h", [0, 0]).tobytes()) == 0
    assert speech_in.loudness(array("h", [100, -32768]).tobytes()) == 1


class FakeMicrophone:
    """Delivers prepared sound the way sounddevice does, but without waiting for real time."""

    sound = b""

    def __init__(self, blocksize, callback, **_):
        self._size, self._callback = blocksize * 2, callback

    def __enter__(self):
        for start in range(0, len(self.sound), self._size):
            self._callback(self.sound[start:start + self._size], 0, None, None)

    def __exit__(self, *_):
        pass


@pytest.fixture(scope="module")
def say(tmp_path_factory):
    """Return a function that turns a sentence into sound with a Windows voice."""
    pyttsx3 = pytest.importorskip("pyttsx3")
    if not speech_in.MODEL_DIR.is_dir():
        pytest.skip("speech model not installed")
    path = tmp_path_factory.mktemp("speech") / "sentence.wav"

    def _say(sentence: str) -> tuple[int, bytes]:
        try:
            engine = pyttsx3.init()
        except Exception as exc:
            pytest.skip(f"no Windows voice: {exc}")
        engine.setProperty("rate", 175)
        engine.save_to_file(sentence, str(path))
        engine.runAndWait()
        engine.stop()
        del engine
        with wave.open(str(path)) as file:
            return file.getframerate(), file.readframes(file.getnframes())

    return _say


@pytest.fixture
def play(say, monkeypatch):
    """Return a function that lets the fake microphone "hear" sentences and pauses (in seconds)."""
    monkeypatch.setattr(speech_in.sd, "RawInputStream", FakeMicrophone)

    def _play(*parts: str | float) -> None:
        rate, _ = say("yes")
        monkeypatch.setattr(speech_in, "SAMPLE_RATE", rate)
        sounds = [say(part)[1] if isinstance(part, str) else b"\0\0" * int(rate * part) for part in (*parts, 2)]
        monkeypatch.setattr(FakeMicrophone, "sound", b"".join(sounds))

    return _play


@pytest.fixture(scope="module")
def grammar() -> list[str]:
    commands = load_commands(COMMANDS_FILE.with_name("commands.example.json"))
    return speech_in.build_grammar(commands, Conversation(commands).extra_phrases | ANSWER_WORDS | {"one"})


@pytest.fixture
def hear(play, grammar):
    def _hear(sentence: str) -> speech_in.Heard:
        play(sentence)
        return speech_in.listen(grammar)
    return _hear


def give_up_after(seconds: float):
    deadline = time.monotonic() + seconds
    return lambda: time.monotonic() > deadline


@pytest.mark.parametrize("parts", [("hey ash open my app",), ("hey ash", 0.4, "open my app"), ("hey ash", 1.5, "open my app"),
                                   (12, "okay so", "hey ash open my app"), ("ash can you open my app",),
                                   ("hello ash", 0.4, "open my app")])
def test_wake_phrase_with_and_without_a_pause(play, grammar, parts):
    play(*parts)
    woken = []
    heard = speech_in.listen_for_wake(grammar, give_up_after(8), on_wake=lambda: woken.append(True))
    assert woken == [True]
    assert heard.text.endswith("open my app")


def test_the_wake_phrase_alone_is_a_call(play, grammar):
    play("hey ash", 4)
    heard = speech_in.listen_for_wake(grammar, give_up_after(8))
    assert heard.is_call and heard.text == ""


@pytest.mark.parametrize("sentence, is_awake", [("hey ash", True), ("okay ash", True), ("pay cash", False)])
def test_a_recorded_call_can_be_checked(play, sentence, is_awake):
    play(sentence)
    assert speech_in.words_near_call(speech_in.record(1))[1] is is_awake


@pytest.mark.parametrize("parts, known, is_call", [
    (("hey ash", 4), "", True), (("hey ash", 1, "open my app"), "open my app", False),
    (("hey ash can you open my app",), "can you open my app", False)])
def test_calling_again_during_a_conversation(play, grammar, parts, known, is_call):
    play(*parts)
    heard = speech_in.listen(grammar)
    assert (heard.text, heard.is_call) == (known, is_call)


@pytest.mark.parametrize("sentence", ["open my app", "pay cash", "hey how are you", "they crashed the server"])
def test_other_sentences_do_not_wake_the_assistant(play, grammar, sentence):
    play(sentence)
    assert speech_in.listen_for_wake(grammar, give_up_after(1.5), on_wake=pytest.fail) is None


def test_new_words_are_found_by_the_second_reading(hear):
    heard = hear("launch the money report")
    assert "money" not in heard.text
    assert "money" in speech_in.transcribe(heard.audio)


@pytest.mark.parametrize("sentence, expected", [
    ("open my app", "open my app"),
    ("hey can you open my app for me please", "hey can you open my app for me please"),
    ("stop everything", "stop everything"),
    ("number one", "number one"),
    ("yes", "yes"),
    ("no", "no"),
    ("cancel", "cancel"),
])
def test_spoken_sentence_is_understood(hear, sentence, expected):
    assert hear(sentence).text == expected


def test_spoken_words_that_must_not_start_a_project(hear, commands, opened):
    conversation = Conversation(commands, Memory(phrases={"My App": ["my app"]}))
    for sentence in ("stop my app", "don't open my app", "delete my app"):
        heard = hear(sentence)
        conversation.handle_speech(heard.text, conversation.understand(heard.text, speech_in.transcribe(heard.audio)))
        conversation.forget_question()
    assert opened == []


@pytest.mark.parametrize("result, is_certain", [
    (rated("open", "sales", ("crm", 0.97)), True),
    (rated("open", ("sales", 0.5), "crm"), False),              # one doubtful word is enough
    (rated("open", "x", ("y", 0.9), ("z", 0.7)), True),         # a slightly unclear letter is not
    (rated(("open", 0.8), ("sales", 0.7), ("crm", 0.8)), False),  # nothing is really clear
    (rated(("can", 0.4), ("you", 0.6), "open", "crm"), True),   # unless it does not change the request
    (rated("please"), False),
    (rated("open", "[unk]", "app"), False),                     # so is a word that is not on the list
    (rated(("hey", 0.5), ("ash", 0.6), "open", "app"), True),   # the wake phrase does not count
    (json.dumps({"text": "open app"}), False),            # no ratings at all
    (json.dumps({"text": ""}), False),
])
def test_doubt_about_the_request_is_noticed(result, is_certain):
    assert speech_in._command_in(result, b"").is_certain is is_certain
