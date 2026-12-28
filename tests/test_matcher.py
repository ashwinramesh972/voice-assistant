"""Tests for deciding which command a piece of text means."""

import pytest

from assistant.matcher import match, normalize


def names(result) -> list[str]:
    return [command["name"] for command in result.suggestions]


def test_normalize_ignores_case_and_extra_spaces():
    assert normalize("  Open   MY APP ") == "open my app"


@pytest.mark.parametrize("text, expected", [
    ("open my app", "My App"),
    ("OPEN  My App", "My App"),
    ("start sales crm", "Sales CRM"),
    ("app open my", "My App"),        # word order does not matter
    ("opn my ap", "My App"),          # typos, even in the action word
    ("stop everything", "Stop everything"),
])
def test_clear_match_runs(commands, text, expected):
    result = match(text, commands)
    assert (result.status, result.command["name"]) == ("run", expected)


def test_near_tie_asks_instead_of_guessing(commands):
    result = match("open crm", commands)
    assert result.status == "suggest"
    assert {"Sales CRM", "Support CRM"} <= set(names(result))


@pytest.mark.parametrize("text", ["", "   ", "xyz"])
def test_nonsense_is_unknown(commands, text):
    assert match(text, commands).status == "unknown"


def test_no_commands_is_unknown():
    assert match("open my app", []).status == "unknown"


@pytest.mark.parametrize("text", ["stop sales crm", "close sales crm", "stop my app", "kill support crm", "stop"])
def test_stop_never_runs_or_suggests_starting_a_project(commands, text):
    result = match(text, commands)
    assert result.status == "suggest"
    assert names(result) == ["Stop everything"]


def test_stop_without_any_stop_command_is_unknown(commands):
    only_projects = [command for command in commands if command["name"] != "Stop everything"]
    result = match("stop sales crm", only_projects)
    assert (result.status, result.suggestions) == ("unknown", [])


@pytest.mark.parametrize("text", ["open everything", "start all projects"])
def test_open_never_matches_a_stop_command(commands, text):
    result = match(text, commands)
    assert result.status != "run"
    assert "Stop everything" not in names(result)


@pytest.mark.parametrize("text", ["don't open my app", "do not open my app", "never open sales crm",
                                  "don't stop everything"])
def test_negation_does_nothing(commands, text):
    result = match(text, commands)
    assert result.status == "unknown"
    assert result.suggestions == []


def test_name_without_an_action_word_only_suggests(commands):
    # It is not clear what should happen to it, so ask first.
    result = match("support crm", commands)
    assert result.status == "suggest"
    assert names(result)[0] == "Support CRM"


def test_learned_phrases_need_the_whole_sentence(commands):
    learned = {"Sales CRM": ["the money thing"]}
    assert match("the money thing", commands, learned).command["name"] == "Sales CRM"
    assert match("the money thing please", commands, learned).status != "run"
