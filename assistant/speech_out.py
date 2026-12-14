"""Speaks text aloud using the voices built into Windows (offline, via pyttsx3).

Run `python -m assistant.speech_out` to hear every installed voice.
"""

import pyttsx3

VOICE_NAME = "Zira"  # part of a voice's name, e.g. "David", "Zira" or "Hazel"; "" = Windows default
RATE = 175        # speaking speed in words per minute (pyttsx3 default is 200)

_disabled = False


def _new_engine(voice_name: str = VOICE_NAME):
    """Create a speech engine set to our voice and speed.

    A fresh engine is made for every sentence: with pyttsx3 2.99 on Windows a
    reused engine only speaks the first sentence and silently skips the rest.
    """
    engine = pyttsx3.init()
    engine.setProperty("rate", RATE)
    if voice_name:
        for voice in engine.getProperty("voices"):
            if voice_name.lower() in voice.name.lower():
                engine.setProperty("voice", voice.id)
                break
    return engine


def speak(text: str, voice_name: str = VOICE_NAME) -> None:
    """Say the text out loud and wait until it has finished."""
    global _disabled
    if _disabled:
        return
    try:
        engine = _new_engine(voice_name)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
        # Drop the engine so the next call really gets a new one
        # (pyttsx3.init() hands back the same engine while it is still alive).
        del engine
    except Exception as exc:
        # Speaking is an extra: every message is also printed, so if audio
        # fails (no speakers, broken voice) the assistant keeps working silently.
        _disabled = True
        print(f"(Voice turned off: {exc})")


def list_voices() -> list[str]:
    """Names of the voices installed on this PC."""
    engine = pyttsx3.init()
    names = [voice.name for voice in engine.getProperty("voices")]
    engine.stop()
    return names


if __name__ == "__main__":
    # Voice demo: each installed voice says the greeting once.
    for name in list_voices():
        print(f"Now speaking: {name}")
        speak("Welcome Ashwin, how may I help you?", voice_name=name)
