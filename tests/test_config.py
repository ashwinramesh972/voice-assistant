"""Tests for loading and checking the commands file."""

import json

import pytest

from assistant.config import ConfigError, load_commands
from assistant.config import COMMANDS_FILE

VALID = {"name": "My App", "phrases": ["open my app"], "action": "run", "target": "my-app.bat"}


def write(tmp_path, content: str):
    path = tmp_path / "commands.json"
    path.write_text(content, encoding="utf-8")
    return path


def test_valid_file_loads(tmp_path):
    assert load_commands(write(tmp_path, json.dumps([VALID]))) == [VALID]


def test_example_file_is_valid():
    assert load_commands(COMMANDS_FILE.with_name("commands.example.json"))


def test_missing_file_says_what_to_do(tmp_path):
    with pytest.raises(ConfigError, match="commands.example.json"):
        load_commands(tmp_path / "nope.json")


def test_broken_json_is_reported(tmp_path):
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_commands(write(tmp_path, "[{"))


@pytest.mark.parametrize("key", ["name", "phrases", "action", "target"])
def test_missing_key_is_named(tmp_path, key):
    command = {k: v for k, v in VALID.items() if k != key}
    with pytest.raises(ConfigError, match=f"Command #1 is missing: {key}"):
        load_commands(write(tmp_path, json.dumps([command])))


@pytest.mark.parametrize("phrases", [[], ["open my app", "  "]])
def test_empty_phrases_are_rejected(tmp_path, phrases):
    with pytest.raises(ConfigError, match="My App"):
        load_commands(write(tmp_path, json.dumps([VALID | {"phrases": phrases}])))


def test_services_are_accepted(tmp_path):
    project = VALID | {"services": [{"name": "backend", "port": 5000, "folder": "C:\\my-app"}]}
    assert load_commands(write(tmp_path, json.dumps([project]))) == [project]


@pytest.mark.parametrize("service", [{}, {"name": "backend", "port": "5000", "folder": "x"}, {"name": "backend", "port": 5000}])
def test_incomplete_services_are_rejected(tmp_path, service):
    with pytest.raises(ConfigError, match="My App.*service"):
        load_commands(write(tmp_path, json.dumps([VALID | {"services": [service]}])))


def test_a_button_to_press_is_accepted(tmp_path):
    command = VALID | {"press": {"program": "chat.exe", "button": "Dictate"}}
    assert load_commands(write(tmp_path, json.dumps([command]))) == [command]


@pytest.mark.parametrize("press", ["Dictate", {}, {"button": "Dictate"}, {"program": "chat.exe", "button": 5},
                                   {"program": "chat.exe", "button": "Dictate", "times": "2"}])
def test_an_incomplete_button_is_rejected(tmp_path, press):
    with pytest.raises(ConfigError, match="My App.*program and a button"):
        load_commands(write(tmp_path, json.dumps([VALID | {"press": press}])))
