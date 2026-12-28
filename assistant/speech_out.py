"""Speaks text aloud, offline.

The natural voice is Supertonic, a small speech model. If it was not downloaded or fails,
a voice built into Windows takes over, so the assistant can always answer.

Run `python -m assistant.speech_out` to hear every voice, or add a number to hear one.
"""

import re
import sys
from array import array
from functools import lru_cache
from pathlib import Path

import pyttsx3
import sherpa_onnx
import sounddevice as sd

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "sherpa-onnx-supertonic-tts-int8-2026-03-06"
VOICE = 0         # 0-4 are female, 5-9 are male
SPEED = 1.05      # 1 is normal
QUALITY_STEPS = 5  # more steps sound slightly better but take longer
THREADS = 4
REMEMBERED_SENTENCES = 50  # these are spoken without a delay; about 0.2 MB each

WINDOWS_VOICE_NAME = "Zira"  # part of the name of the voice that is used as a backup
WINDOWS_RATE = 175           # its speed in words per minute

_model = None
_is_backup_reported = False
_disabled = False


def _get_model() -> sherpa_onnx.OfflineTts | None:
    """Load the natural voice once and reuse it; None if it was not downloaded."""
    global _model
    if _model is None and MODEL_DIR.is_dir():
        files = sherpa_onnx.OfflineTtsSupertonicModelConfig(
            duration_predictor=str(MODEL_DIR / "duration_predictor.int8.onnx"),
            text_encoder=str(MODEL_DIR / "text_encoder.int8.onnx"),
            vector_estimator=str(MODEL_DIR / "vector_estimator.int8.onnx"),
            vocoder=str(MODEL_DIR / "vocoder.int8.onnx"),
            tts_json=str(MODEL_DIR / "tts.json"),
            unicode_indexer=str(MODEL_DIR / "unicode_indexer.bin"),
            voice_style=str(MODEL_DIR / "voice.bin"),
        )
        model = sherpa_onnx.OfflineTtsModelConfig(supertonic=files, num_threads=THREADS)
        _model = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))
    return _model


def prepare() -> None:
    """Load the natural voice ahead of time, so the first answer is not late.

    A voice that cannot be loaded is reported by speak(), which also has a backup.
    """
    try:
        _get_model()
    except Exception:
        pass


def _speakable(text: str) -> str:
    """Write a text the way it should be read: "CRM" letter by letter, no dots at the end of "Opening..."."""
    text = re.sub(r"\b[A-Z]{2,5}\b", lambda match: " ".join(match[0]), text)
    return text.replace("...", ".")


@lru_cache(maxsize=REMEMBERED_SENTENCES)
def _make_sound(text: str, voice: int) -> tuple[int, bytes]:
    """Turn a sentence into sound: the samples per second and the 16-bit samples."""
    settings = sherpa_onnx.GenerationConfig()
    settings.sid = voice
    settings.speed = SPEED
    settings.num_steps = QUALITY_STEPS
    settings.extra = {"lang": "en"}
    audio = _get_model().generate(_speakable(text), settings)
    if not audio.samples:
        raise RuntimeError("the voice made no sound")
    samples = array("h", (int(max(-1.0, min(1.0, sample)) * 32767) for sample in audio.samples))
    return audio.sample_rate, samples.tobytes()


def _play(sample_rate: int, sound: bytes) -> None:
    """Play sound and wait until it has finished."""
    with sd.RawOutputStream(samplerate=sample_rate, channels=1, dtype="int16") as speaker:
        speaker.write(sound)
        speaker.stop()  # waits for the end; leaving the block alone would cut it off


def _speak_with_windows(text: str) -> None:
    """Say the text with a built-in Windows voice.

    A fresh engine is made for every sentence: with pyttsx3 2.99 on Windows a
    reused engine only speaks the first sentence and silently skips the rest.
    """
    engine = pyttsx3.init()
    engine.setProperty("rate", WINDOWS_RATE)
    for voice in engine.getProperty("voices"):
        if WINDOWS_VOICE_NAME.lower() in voice.name.lower():
            engine.setProperty("voice", voice.id)
            break
    engine.say(text)
    engine.runAndWait()
    engine.stop()
    # Drop the engine so the next call really gets a new one
    # (pyttsx3.init() hands back the same engine while it is still alive).
    del engine


def speak(text: str, voice: int = VOICE) -> str | None:
    """Say the text out loud and wait until it has finished.

    Returns a message for the user if the voice just changed or had to be turned off.
    """
    global _disabled, _is_backup_reported
    if _disabled or not text.strip():
        return None

    problem = "it is not installed, see the README"
    try:
        if _get_model() is not None:
            _play(*_make_sound(text, voice))
            return None
    except Exception as exc:
        problem = str(exc)

    try:
        _speak_with_windows(text)
    except Exception as exc:
        # Speaking is an extra: every message is also shown, so if audio
        # fails (no speakers, broken voice) the assistant keeps working silently.
        _disabled = True
        return f"Voice turned off: {exc}"
    if _is_backup_reported:
        return None
    _is_backup_reported = True
    return f"Using the Windows voice, because the natural voice doesn't work: {problem}"


def main(arguments: list[str]) -> None:
    """Voice demo: every voice, or only the given one, says a few typical sentences."""
    model = _get_model()
    if model is None:
        print("The natural voice is not installed, see the README.")
        return
    for voice in ([int(arguments[0])] if arguments else range(model.num_speakers)):
        print(f"Voice {voice}")
        problem = speak("Welcome Ashwin, how may I help you? Opening My App.", voice)
        if problem:
            print(problem)


if __name__ == "__main__":
    main(sys.argv[1:])
