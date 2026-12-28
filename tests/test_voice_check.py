"""Tests for the voice check. Nothing may be opened by it."""

import pytest

from assistant import voice_check
from assistant.memory import Memory
from assistant.speech_in import Heard
from assistant.voice_check import NOTHING, STATUS, sentences, understood_as


def test_every_command_is_asked_for(commands):
    lines = sentences(commands)
    assert {name for _, name in lines} == {STATUS, NOTHING, *(command["name"] for command in commands)}
    assert len({sentence for sentence, _ in lines}) == len(lines)


@pytest.mark.parametrize("known, said, expected", [
    ("open my app", "Open my app.", ("My App", False)),
    ("stop everything", "Stop everything.", ("Stop everything", False)),
    ("which project is running", "Which project is running?", (STATUS, False)),
    ("open my app", "Open the window.", ("My App", True)),   # it would ask first
    ("", "huh", (NOTHING, False)),
])
def test_what_was_understood(commands, opened, known, said, expected):
    assert understood_as(commands, Memory(), Heard(known), said) == expected
    assert opened == []


def test_the_wake_phrase_can_be_checked_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(voice_check, "RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(voice_check.speech_in, "record", lambda seconds: b"\0\0" * 100)
    answers = iter([("hey ash", True)] * 5 + [("hey as", False)])
    monkeypatch.setattr(voice_check.speech_in, "words_near_call", lambda audio: next(answers))
    voice_check.check_calls()
    assert "awake: 5 of 6" in capsys.readouterr().out
    assert len(list(tmp_path.glob("call-*.wav"))) == 6 and (tmp_path / "calls.json").is_file()
