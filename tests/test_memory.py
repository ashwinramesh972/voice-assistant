"""Tests for what is remembered between two starts."""

import pytest

from assistant.config import ConfigError
from assistant.memory import Memory


def test_everything_survives_a_restart(tmp_path):
    path = tmp_path / "memory.json"
    memory = Memory.load(path)
    assert memory.wake_word is True and memory.phrases == {}
    memory.set_wake_word(False)
    memory.learn("Sales CRM", "the money thing")
    memory.set_greeted_on("2026-05-04")
    again = Memory.load(path)
    assert again.greeted_on == "2026-05-04"
    assert again.wake_word is False
    assert again.phrases == {"Sales CRM": ["the money thing"]}
    assert [file.name for file in tmp_path.iterdir()] == ["memory.json"]  # no draft left behind


def test_a_phrase_belongs_to_one_command_only():
    memory = Memory()
    memory.learn("Sales CRM", "the money thing")
    memory.learn("Support CRM", "the money thing")
    memory.learn("Support CRM", "the money thing")
    assert memory.phrases == {"Sales CRM": [], "Support CRM": ["the money thing"]}


@pytest.mark.parametrize("content", ["{", "[]", '{"phrases": 5}'])
def test_a_damaged_file_is_reported_and_not_overwritten(tmp_path, content):
    path = tmp_path / "memory.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match="memory.json is damaged"):
        Memory.load(path)
    assert path.read_text(encoding="utf-8") == content
