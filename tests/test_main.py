"""Tests for starting the assistant."""

import sys
import tkinter
from tkinter import messagebox
from unittest.mock import Mock

import pytest

import main
from assistant import bar, tray
from assistant.config import ConfigError
from assistant.memory import Memory


@pytest.fixture
def broken_config(monkeypatch):
    def fail():
        raise ConfigError("Commands file not found")
    monkeypatch.setattr(main, "load_commands", fail)


def test_config_error_is_printed_in_the_terminal(broken_config, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["main.py", "--terminal"])
    assert main.main() == 1
    assert "Can't start: Commands file not found" in capsys.readouterr().out


def test_config_error_opens_a_message_box_without_a_terminal(broken_config, monkeypatch):
    shown = []
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(tkinter, "Tk", Mock())  # see the root fixture in test_bar.py
    monkeypatch.setattr(messagebox, "showerror", lambda title, message: shown.append(message))
    assert main.main() == 1
    assert shown == ["Can't start: Commands file not found"]


@pytest.fixture
def started(monkeypatch) -> list[dict]:
    """Replace the bar with a list that records how it would be started."""
    calls = []
    monkeypatch.setattr(main, "load_commands", lambda: [])
    monkeypatch.setattr(main.Memory, "load", classmethod(lambda cls: Memory()))
    monkeypatch.setattr(bar, "run_bar", lambda commands, memory, **options: calls.append(options))
    return calls


@pytest.mark.parametrize("arguments, greet", [([], True), (["--quiet"], False)])
def test_starts_the_bar(started, monkeypatch, arguments, greet):
    monkeypatch.setattr(sys, "argv", ["main.py", *arguments])
    monkeypatch.setattr(tray, "activate_running_assistant", lambda: False)
    assert main.main() == 0
    assert started == [{"greet": greet}]


def test_a_second_start_only_opens_the_first_one(started, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(tray, "activate_running_assistant", lambda: True)
    assert main.main() == 0
    assert started == []
