"""Listens to the microphone and turns speech into text (offline, via Vosk)."""

import json
import queue
import time
from pathlib import Path

import sounddevice as sd
from vosk import KaldiRecognizer, Model, SetLogLevel

# Built from this file's location, not the working directory, so the model is
# found however the assistant is started (project folder, Desktop shortcut, ...).
MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "vosk-model-small-en-us-0.15"
SAMPLE_RATE = 16000   # the small English model is trained on 16 kHz audio
MAX_SECONDS = 8       # stop listening after this, even if the user never goes quiet
UNKNOWN_WORD = "[unk]"

_model = None


class SpeechInError(Exception):
    """Raised when listening is not possible (no model, no microphone)."""


def _get_model() -> Model:
    """Load the speech model once and reuse it: loading takes a second or two."""
    global _model
    if _model is None:
        if not MODEL_DIR.is_dir():
            raise SpeechInError(f"Speech model not found: {MODEL_DIR}")
        SetLogLevel(-1)  # hide Vosk's internal log lines in the terminal
        _model = Model(str(MODEL_DIR))
    return _model


def build_grammar(commands: list[dict], extra_words: tuple[str, ...] = ()) -> list[str]:
    """List every word the assistant should expect, plus "[unk]".

    Limiting Vosk to these words makes recognition much more accurate for a
    fixed set of commands. "[unk]" stands for any other word, so unexpected
    speech is not forced into the closest command word.
    """
    words = set(extra_words)
    for command in commands:
        for phrase in command["phrases"]:
            words.update(phrase.lower().split())
    return sorted(words) + [UNKNOWN_WORD]


def _text_from(result_json: str) -> str:
    """Pull the recognised text out of Vosk's JSON and drop unknown words."""
    text = json.loads(result_json).get("text", "")
    return " ".join(word for word in text.split() if word != UNKNOWN_WORD)


def recognise(recognizer: KaldiRecognizer, chunks) -> str:
    """Feed audio chunks to Vosk until it hears the end of a sentence.

    Vosk reports an end of sentence after a short silence. Silence before the
    user starts speaking gives an empty result, so keep listening in that case.
    """
    for chunk in chunks:
        if recognizer.AcceptWaveform(chunk):
            text = _text_from(recognizer.Result())
            if text:
                return text
    return _text_from(recognizer.FinalResult())


def _microphone_chunks(audio: queue.Queue, deadline: float):
    """Yield audio chunks from the queue until the deadline passes."""
    while time.monotonic() < deadline:
        try:
            yield audio.get(timeout=0.5)
        except queue.Empty:
            continue


def listen(grammar: list[str]) -> str:
    """Record one spoken command from the microphone and return it as text."""
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE, json.dumps(grammar))
    audio: queue.Queue = queue.Queue()

    def on_audio(data, frames, time_info, status):
        # Runs on sounddevice's own thread: only hand the bytes over.
        audio.put(bytes(data))

    try:
        with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=4000, dtype="int16",
                               channels=1, callback=on_audio):
            return recognise(recognizer, _microphone_chunks(audio, time.monotonic() + MAX_SECONDS))
    except sd.PortAudioError as exc:
        raise SpeechInError(f"Microphone not available: {exc}") from exc
