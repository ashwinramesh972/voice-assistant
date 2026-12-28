"""Listens to the microphone and turns speech into text, offline.

Two recognisers share the work. Vosk listens live: it waits for the wake phrase, notices
when a sentence ends and finds the phrases it was told to expect. Moonshine then reads the
recorded sentence again and may use any word. understanding.py compares the two.
"""

import json
import queue
import re
import time
from array import array
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

import sherpa_onnx
import sounddevice as sd
from vosk import KaldiRecognizer, Model, SetLogLevel

from assistant.understanding import POLITE_WORDS, plain_words

# Built from this file's location, not the working directory, so the model is
# found however the assistant is started (project folder, Desktop shortcut, ...).
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
MODEL_DIR = MODELS_DIR / "vosk-model-small-en-us-0.15"
SENTENCE_MODEL_DIR = MODELS_DIR / "sherpa-onnx-moonshine-base-en-quantized-2026-02-27"
SAMPLE_RATE = 16000   # the small English model is trained on 16 kHz audio
CHUNK_SAMPLES = 1600  # 0.1 seconds, so the sound bars on screen move smoothly
MAX_SECONDS = 8       # stop listening after this, even if the user never goes quiet
MAX_SENTENCE_SECONDS = 9  # Moonshine returns nothing at all for longer recordings
QUIET_SHARE = 0.2     # speech starts this far up between the noise of the room and the loudest moment
SENTENCE_THREADS = 4  # reads a sentence in about 0.1 seconds
DEAD_MIC_SECONDS = 5  # no data at all for this long means the microphone is gone
UNKNOWN_WORD = "[unk]"
# Vosk rates every word it finds from 0 to 1. A request is certain if no word is below the first
# number and the average reaches the second: one unclear letter in "open x y z" is not a real doubt.
SURE_WORD = 0.6
SURE_AVERAGE = 0.85

# What the recogniser makes of a noise when it may use any word.
NOISE_WORDS = frozenset({"the", "a", "huh", "uh", "um", "hm", "hmm", "oh"})

WAKE_NAME = "ash"
WAKE_GREETINGS = ("hey", "hi", "hello", "okay")
WAKE_PHRASES = tuple(f"{greeting} {WAKE_NAME}" for greeting in WAKE_GREETINGS)
# Common words that sound similar. Without them the recogniser would have to
# choose between "hey ash" and nothing, and "pay cash" would wake the assistant.
WAKE_LOOKALIKES = (*WAKE_GREETINGS, WAKE_NAME, "josh", "ashley", "asha", "cash", "as", "ask", "hash", "crash",
                   "they", "say", "pay", "stay", "guys", "how", "can", "wait")
WAKE_LEAD_SECONDS = 0.2   # a little sound before the wake phrase helps to recognise it again
WAKE_MEMORY_SECONDS = 10  # how much recent sound is kept while waiting for the wake phrase
CALL_SECONDS = 2  # after "hey ash" and this much silence, the user is waiting for an answer

_model = None
_sentence_model = None


class SpeechInError(Exception):
    """Raised when listening is not possible (no model, no microphone)."""


@dataclass
class Heard:
    """One spoken sentence. The sound stays in memory only and is never saved."""

    text: str  # only what is on the list of expected phrases
    audio: bytes = b""
    is_certain: bool = False  # no doubt about the words that matter, and none that is not on the list
    is_call: bool = False  # the wake phrase and nothing after it


def _ignore(*_args) -> None:
    """Default for callbacks nobody asked for."""


def _never() -> bool:
    return False


def _get_model() -> Model:
    """Load the speech model once and reuse it: loading takes a second or two."""
    global _model
    if _model is None:
        if not MODEL_DIR.is_dir():
            raise SpeechInError(f"Speech model not found: {MODEL_DIR}")
        SetLogLevel(-1)  # hide Vosk's internal log lines in the terminal
        _model = Model(str(MODEL_DIR))
    return _model


def _get_sentence_model() -> sherpa_onnx.OfflineRecognizer | None:
    """Load Moonshine once and reuse it; None if it was not downloaded."""
    global _sentence_model
    if _sentence_model is None and SENTENCE_MODEL_DIR.is_dir():
        _sentence_model = sherpa_onnx.OfflineRecognizer.from_moonshine_v2(
            encoder=str(SENTENCE_MODEL_DIR / "encoder_model.ort"),
            decoder=str(SENTENCE_MODEL_DIR / "decoder_model_merged.ort"),
            tokens=str(SENTENCE_MODEL_DIR / "tokens.txt"),
            num_threads=SENTENCE_THREADS,
        )
    return _sentence_model


def prepare() -> None:
    """Load the speech models ahead of time, so the first listen starts at once."""
    _get_model()
    _get_sentence_model()


def find_microphones_again() -> None:
    """Make sounddevice look for microphones that were plugged in or removed since the start."""
    # sounddevice reads the device list only once and has no public way to refresh it.
    sd._terminate()
    sd._initialize()


def build_grammar(commands: list[dict], extra_phrases: Iterable[str] = ()) -> list[str]:
    """List everything the assistant should expect to hear, plus "[unk]".

    Limiting Vosk to this list makes recognition much more accurate for a fixed set of
    commands. The phrases stay whole, because Vosk learns from them which words follow
    each other: "switch to" is then followed by a project and not by a stray letter.
    "[unk]" stands for any other word, so that not all speech is forced into a command.
    """
    phrases = {phrase.lower() for command in commands for phrase in command["phrases"]}
    return sorted(phrases.union(extra_phrases)) + [UNKNOWN_WORD]


def _find_call(words: list[dict]) -> int | None:
    """Position of the "ash" in "hey ash", or in "ash, open my app"; None if the assistant was not called.

    "Hey ash" counts anywhere. The other ways also appear in talk that only sounds like them,
    so they must be clear and at the start of the sentence.
    """
    called = None
    for position, word in enumerate(words):
        if word["word"] != WAKE_NAME:
            continue
        if position and words[position - 1]["word"] == "hey":
            called = position
        elif position == 0 or (position == 1 and words[0]["word"] in WAKE_GREETINGS):
            if min(near["conf"] for near in words[:position + 1]) >= SURE_WORD:
                called = position
    return called


def _command_in(result_json: str, audio: bytes, skip: int = 0) -> Heard:
    """Read Vosk's result as a command, without a wake phrase in front of it.

    skip is where the command starts in the sound, if the wake phrase was found before.
    """
    words = json.loads(result_json).get("result", [])
    call = _find_call(words)
    if call is not None:
        skip = int(words[call]["end"] * SAMPLE_RATE) * 2
        words = words[call + 1:]
    known = [word["word"] for word in words if word["word"] != UNKNOWN_WORD]
    # Doubt about "can you" or "please" does not matter, only about the request itself.
    ratings = [word["conf"] for word in words if word["word"] not in POLITE_WORDS]
    is_certain = (bool(ratings) and len(known) == len(words) and min(ratings) >= SURE_WORD
                  and sum(ratings) / len(ratings) >= SURE_AVERAGE)
    return Heard(" ".join(known), audio[skip:], is_certain, is_call=not words and skip > 0)


def has_words(text: str) -> bool:
    """False for an empty text and for what a cough or a creaking chair is heard as."""
    return not NOISE_WORDS.issuperset(plain_words(text).split())


def is_request(known: str, said: str) -> bool:
    """False if nobody seems to have spoken to the assistant.

    In a conversation the microphone stays open. Steps, keys and a chair are then heard as
    a single word. Such a word only counts if it is on the word list or answers a question.
    """
    return not POLITE_WORDS.issuperset(known.split()) or len(plain_words(said).split()) > 1


def _without_lead_silence(audio: bytes) -> bytes:
    """Cut the silence before the first word: after a long one Moonshine often returns nothing."""
    levels = [loudness(chunk) for chunk in _split(audio)]
    if not levels:
        return audio
    # Every recording has quiet moments, at the latest after the sentence. They tell how loud the room is.
    room = sorted(levels)[len(levels) // 5]
    quiet = room + QUIET_SHARE * (max(levels) - room)
    first_loud = next((number for number, level in enumerate(levels) if level > quiet), 0)
    # One chunk of silence stays, so that a soft first sound is not cut off.
    return audio[max(0, first_loud - 1) * CHUNK_SAMPLES * 2:]


def _without_repeats(text: str) -> str:
    """Keep one of "Open my app. Open my app. Open my app.": Moonshine sometimes gets stuck."""
    return re.sub(r"\b(.+?)(?:\W+\1\b)+", r"\1", text, flags=re.IGNORECASE)


def _read_sentence(model: sherpa_onnx.OfflineRecognizer, audio: bytes) -> str:
    """Read a recorded sentence with Moonshine."""
    samples = array("h", _without_lead_silence(audio)[-MAX_SENTENCE_SECONDS * SAMPLE_RATE * 2:])
    stream = model.create_stream()
    stream.accept_waveform(SAMPLE_RATE, [sample / 32768 for sample in samples])
    model.decode_stream(stream)
    text = _without_repeats(stream.result.text.strip())
    # Sound without any speech is sometimes written in another alphabet.
    return text if re.search("[a-z0-9]", text, re.IGNORECASE) else ""


def transcribe(audio: bytes) -> str:
    """Read a recorded sentence again without a list, to find out what was really said."""
    sentence_model = _get_sentence_model()
    if sentence_model is not None:
        return _read_sentence(sentence_model, audio)

    # Without Moonshine, Vosk does this too. It is clearly less accurate.
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE)
    results = [recognizer.Result() for chunk in _split(audio) if recognizer.AcceptWaveform(chunk)]
    results.append(recognizer.FinalResult())
    return " ".join(json.loads(result)["text"] for result in results).strip()


def _split(audio: bytes) -> Iterator[bytes]:
    """Cut sound into the same chunks the microphone delivers (2 bytes per sample)."""
    size = CHUNK_SAMPLES * 2
    return (audio[start:start + size] for start in range(0, len(audio), size))


def loudness(chunk: bytes) -> float:
    """How loud a chunk is, from 0 (silence) to 1 (loudest possible)."""
    samples = array("h", chunk)
    return max(max(samples), -min(samples)) / 32768 if samples else 0.0


@contextmanager
def _microphone() -> Iterator[queue.Queue]:
    """Open the microphone; recorded chunks arrive in the queue until the block ends."""
    audio: queue.Queue = queue.Queue()

    def on_audio(data, frames, time_info, status):
        # Runs on sounddevice's own thread: only hand the bytes over.
        audio.put(bytes(data))

    try:
        with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=CHUNK_SAMPLES, dtype="int16",
                               channels=1, callback=on_audio):
            yield audio
    except sd.PortAudioError as exc:
        raise SpeechInError(f"Microphone not available: {exc}") from exc


def _microphone_chunks(audio: queue.Queue, should_stop: Callable[[], bool],
                       seconds: float | None = None, on_level: Callable[[float], None] = _ignore):
    """Yield audio chunks until the time is up (None = no limit) or should_stop() is true."""
    started = last_sound = time.monotonic()
    while not should_stop():
        now = time.monotonic()
        if seconds is not None and now - started > seconds:
            return
        try:
            chunk = audio.get(timeout=0.2)
        except queue.Empty:
            # A working microphone sends data even in a silent room.
            if now - last_sound > DEAD_MIC_SECONDS:
                raise SpeechInError("The microphone stopped sending sound") from None
            continue
        last_sound = now
        on_level(loudness(chunk))
        yield chunk


def _is_silent_since_call(recognizer: KaldiRecognizer) -> bool:
    """True if no word has followed the wake phrase so far."""
    words = json.loads(recognizer.PartialResult()).get("partial", "").rpartition(WAKE_NAME)[2]
    return not words.strip()


def _hear_sentence(audio: queue.Queue, grammar: list[str], should_stop, on_level,
                   start: bytes = b"", skip: int = 0) -> Heard:
    """Listen until the end of one sentence.

    start is sound recorded before this call that belongs to the sentence. Its first
    `skip` bytes are the wake phrase, which is not part of the command.
    """
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE, json.dumps([*WAKE_PHRASES, *grammar]))
    recognizer.SetWords(True)  # adds the time and the rating of every word to the result
    spoken = bytearray()
    call_ends = len(start) + int(CALL_SECONDS * SAMPLE_RATE) * 2
    for chunk in chain(_split(start), _microphone_chunks(audio, should_stop, MAX_SECONDS, on_level)):
        spoken += chunk
        # True after a short silence, including the silence before the user starts to speak.
        if not recognizer.AcceptWaveform(chunk):
            if skip and len(spoken) > call_ends and _is_silent_since_call(recognizer):
                return Heard("", bytes(spoken[skip:]), is_call=True)
            continue
        heard = _command_in(recognizer.Result(), bytes(spoken), skip)
        if heard.is_call and not skip:
            # Called again during a conversation: give the user the same moment to go on.
            skip = len(spoken) - len(heard.audio)
            call_ends = len(spoken) + int(CALL_SECONDS * SAMPLE_RATE) * 2
            continue
        # No known word: a new phrase, a noise, or silence. Reading the sound again
        # without the word list tells them apart; only a phrase ends the sentence.
        if heard.text or has_words(transcribe(heard.audio)):
            return heard
    return _command_in(recognizer.FinalResult(), bytes(spoken), skip)


def listen(grammar: list[str], should_stop: Callable[[], bool] = _never,
           on_level: Callable[[float], None] = _ignore) -> Heard:
    """Record one spoken command from the microphone.

    should_stop is asked about ten times a second and can end the recording early.
    on_level gets the loudness of every chunk, to show that the microphone works.
    """
    _get_model()  # may take a second, so load it before the microphone opens
    with _microphone() as audio:
        return _hear_sentence(audio, grammar, should_stop, on_level)


def _wake_recognizer() -> KaldiRecognizer:
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE, json.dumps([*WAKE_PHRASES, *WAKE_LOOKALIKES, UNKNOWN_WORD]))
    recognizer.SetWords(True)  # adds the time and the rating of every word to the result
    return recognizer


def record(seconds: float) -> bytes:
    """Record for a fixed time (used by the voice check)."""
    with _microphone() as audio:
        return b"".join(_microphone_chunks(audio, _never, seconds))


def words_near_call(audio: bytes) -> tuple[str, bool]:
    """What the wake phrase list makes of a recording, and whether it would wake the assistant."""
    recognizer = _wake_recognizer()
    results = [recognizer.Result() for chunk in _split(audio) if recognizer.AcceptWaveform(chunk)]
    results.append(recognizer.FinalResult())
    sentences = [json.loads(result).get("result", []) for result in results]
    return (" ".join(word["word"] for words in sentences for word in words),
            any(_find_call(words) is not None for words in sentences))


def listen_for_wake(grammar: list[str], should_stop: Callable[[], bool],
                    on_wake: Callable[[], None] = _ignore,
                    on_level: Callable[[float], None] = _ignore) -> Heard | None:
    """Wait for the wake phrase, then return the command that follows it.

    Works with and without a pause: "hey ash, open my app" or "hey ash" ... "open my app".
    If nothing follows for a moment, the result is only a call.
    The microphone stays open in between, so the start of the command is not lost.
    Returns None if should_stop() became true before the wake phrase was heard.
    """
    recognizer = _wake_recognizer()
    recent = bytearray()       # the sound of the current sentence
    recent_start = 0           # position of its first byte since the microphone opened

    with _microphone() as audio:
        for chunk in _microphone_chunks(audio, should_stop):
            recent += chunk
            if not recognizer.AcceptWaveform(chunk):
                too_much = len(recent) - WAKE_MEMORY_SECONDS * SAMPLE_RATE * 2
                if too_much > 0:
                    del recent[:too_much]
                    recent_start += too_much
                continue

            words = json.loads(recognizer.Result()).get("result", [])
            call = _find_call(words)
            if call is None:
                recent_start += len(recent)
                recent.clear()
                continue

            on_wake()
            # The sentence is read again from the wake phrase on, now with the command words.
            # Cutting the sound right after "ash" instead loses the "o" of "open" when there
            # is no pause, and starting earlier would take in what was said before.
            called, ended = words[max(0, call - 1)]["start"], words[call]["end"]
            start, end = (max(0, int(seconds * SAMPLE_RATE) * 2 - recent_start)
                          for seconds in (max(0.0, called - WAKE_LEAD_SECONDS), ended))
            return _hear_sentence(audio, grammar, should_stop, on_level, start=bytes(recent[start:]), skip=end - start)
    return None
