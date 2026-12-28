"""Tests for the terminal version, with scripted typing and no sound."""

import pytest

from assistant import terminal
from assistant.conversation import Reply
from assistant.speech_in import Heard


def hear(line: str) -> Heard:
    """The "sound" is the sentence itself, so that the second reading can find it again."""
    return Heard(line, line.encode())


@pytest.fixture
def run(commands, monkeypatch, capsys):
    """Run the terminal with the given typed and spoken lines; return what was printed."""
    def _run(typed, heard=(), transcript=""):
        typed, heard = iter(typed), iter(heard)

        def next_line(prompt=""):
            line = next(typed)
            if isinstance(line, type):
                raise line
            return line

        monkeypatch.setattr("builtins.input", next_line)
        monkeypatch.setattr(terminal, "listen", lambda grammar: hear(next(heard)))
        monkeypatch.setattr(terminal, "transcribe", lambda audio: transcript or audio.decode())
        monkeypatch.setattr(terminal, "speak", lambda text: None)
        # The real greeting depends on the day and asks a question of its own.
        monkeypatch.setattr(terminal.Conversation, "greet", lambda _conversation: Reply("Hello."))
        terminal.run_terminal(commands)
        return capsys.readouterr().out
    return _run


def test_typed_and_spoken_commands(run, opened):
    output = run(["open my app", "", "exit"], heard=["open sales crm"])
    assert opened == ["my-app", "sales-crm"]
    assert "You said: Open Sales CRM" in output
    assert output.endswith("See you later, Ashwin!\n")


def test_pick_a_suggestion_by_voice(run, opened):
    output = run(["open crm", "", "exit"], heard=["number one"])
    assert "  1. " in output
    assert len(opened) == 1


def test_ctrl_c_at_a_question_cancels_only_the_question(run, opened):
    output = run(["stop everything", KeyboardInterrupt, "open my app", "exit"])
    assert "Okay, cancelled." in output
    assert opened == ["my-app"]


@pytest.mark.parametrize("key", [KeyboardInterrupt, EOFError])
def test_ctrl_c_or_ctrl_z_at_the_prompt_quits(run, key):
    assert run([key]).endswith("Bye!\n")


def test_yes_or_no_is_explained(run, opened):
    assert "(yes / no)" in run(["stop everything", "no", "exit"])
    assert opened == []


def test_new_words_are_found_by_the_second_reading(run, opened):
    output = run(["", "2", "no", "exit"], heard=[""], transcript="the money thing")
    assert "You said: the money thing" in output
    assert len(opened) == 1


def test_silence_is_reported(run):
    assert "I didn't hear anything." in run(["", "exit"], heard=[""], transcript="huh")
