"""Tests for speaking, without making any sound."""

from types import SimpleNamespace

import pytest

from assistant import speech_out


class FakeVoice:
    """Stands in for the natural voice; every sentence becomes two samples."""

    num_speakers = 2

    def __init__(self, samples=(0.5, -2.0)):
        self.samples, self.sentences = list(samples), []

    def generate(self, text, settings):
        self.sentences.append(text)
        return SimpleNamespace(samples=self.samples, sample_rate=44100)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """Start every test with nothing loaded, remembered or turned off."""
    speech_out._make_sound.cache_clear()
    for name, value in (("_model", None), ("_is_backup_reported", False), ("_disabled", False)):
        monkeypatch.setattr(speech_out, name, value)
    yield
    speech_out._make_sound.cache_clear()


@pytest.fixture
def played(monkeypatch) -> list:
    sounds = []
    monkeypatch.setattr(speech_out, "_play", lambda sample_rate, sound: sounds.append((sample_rate, sound)))
    return sounds


@pytest.fixture
def windows(monkeypatch) -> list[str]:
    """Collect what the Windows voice would say."""
    sentences = []
    monkeypatch.setattr(speech_out, "_speak_with_windows", sentences.append)
    return sentences


@pytest.fixture
def voice(monkeypatch) -> FakeVoice:
    fake = FakeVoice()
    monkeypatch.setattr(speech_out, "_model", fake)
    return fake


def test_the_natural_voice_speaks(voice, played, windows):
    assert speech_out.speak("Hello") is None
    assert played == [(44100, b"\xff\x3f\x01\x80")]  # too loud samples are limited, not wrapped around
    assert windows == []


def test_a_repeated_sentence_is_not_made_again(voice, played):
    speech_out.speak("Hello")
    speech_out.speak("Hello")
    assert voice.sentences == ["Hello"]
    assert len(played) == 2


@pytest.mark.parametrize("text, spoken", [
    ("Opening Sales CRM...", "Opening Sales C R M."),
    ("I'm ready.", "I'm ready."),
    ("A new phrase", "A new phrase"),
])
def test_text_is_written_the_way_it_is_read(text, spoken):
    assert speech_out._speakable(text) == spoken


def test_without_the_model_the_windows_voice_speaks_and_says_so_once(monkeypatch, tmp_path, played, windows):
    monkeypatch.setattr(speech_out, "MODEL_DIR", tmp_path / "missing")
    assert "not installed" in speech_out.speak("One")
    assert speech_out.speak("Two") is None
    assert windows == ["One", "Two"]
    assert played == []


def test_a_broken_natural_voice_is_replaced_and_tried_again(voice, monkeypatch, windows):
    sounds = []

    def play(sample_rate, sound):
        if not sounds:
            sounds.append("broken")
            raise OSError("no speakers")
        sounds.append(sound)

    monkeypatch.setattr(speech_out, "_play", play)
    assert "no speakers" in speech_out.speak("One")
    assert speech_out.speak("Two") is None
    assert windows == ["One"]
    assert len(sounds) == 2


def test_a_voice_that_makes_no_sound_is_replaced(voice, played, windows):
    voice.samples = []
    assert "no sound" in speech_out.speak("One")
    assert windows == ["One"]


def test_without_any_voice_the_assistant_stays_silent(monkeypatch, tmp_path):
    def broken(text):
        raise OSError("no speakers")

    monkeypatch.setattr(speech_out, "MODEL_DIR", tmp_path / "missing")
    monkeypatch.setattr(speech_out, "_speak_with_windows", broken)
    assert speech_out.speak("One") == "Voice turned off: no speakers"
    assert speech_out.speak("Two") is None


def test_a_voice_that_cannot_be_loaded_does_not_stop_the_start(monkeypatch, tmp_path):
    monkeypatch.setattr(speech_out, "MODEL_DIR", tmp_path)  # the folder exists, but the files do not
    monkeypatch.setattr(speech_out.sherpa_onnx, "OfflineTts", lambda config: 1 / 0)
    speech_out.prepare()


def test_an_empty_text_is_not_spoken(voice, played):
    assert speech_out.speak("  ") is None
    assert played == []
