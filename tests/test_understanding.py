"""Tests for finding the command that was meant from two readings of one sentence."""

import pytest

from assistant.understanding import plain_words, understand


@pytest.fixture
def commands(commands) -> list[dict]:
    """The usual commands plus a short name that is easily confused with other words."""
    return [*commands, {"name": "Nova", "phrases": ["open nova", "start nova"], "action": "url", "target": "nova"}]


def names(understood) -> list[str]:
    return [command["name"] for command in understood.result.suggestions]


@pytest.mark.parametrize("known, said, name", [
    ("open my app", "Open my app.", "My App"),
    ("open nova", "Open over.", "Nova"),                               # a name written the way it sounds
    ("open sales crm", "Open sails serum.", "Sales CRM"),
    ("hey can you start my app for me", "Hey, can you start my app for me?", "My App"),
    ("i want to open sales crm", "I want to open sales CRM now.", "Sales CRM"),
    ("switch to support crm", "Switch to support CRM.", "Support CRM"),
    ("open nova open sales crm", "Open nova, open sales CRM.", "Sales CRM"),  # started again
    ("can you open sales crm", "Can you open sales CRM?", "Sales CRM"),
    ("a can you open sales crm", "Uh, can you open sales CRM?", "Sales CRM"),  # "uh" arrives as a letter
    ("open support crm", "Upon support CRM", "Support CRM"),           # "open" written the way it sounds
    ("stop everything", "Start everything.", "Stop everything"),       # there is nothing else to do with it
    ("close my project", "Please close all the projects.", "Stop everything"),
])
def test_a_sentence_that_fits_in_both_readings_runs(commands, known, said, name):
    understood = understand(known, said, commands)
    assert understood.result.status == "run"
    assert understood.result.command["name"] == name


@pytest.mark.parametrize("known, said", [
    ("open nova", "Open the window."),            # the word list found a command that nobody said
    ("open nova", "Open word."),
    ("my app", "Delete my app."),
    ("open my app", "I closed the app yesterday."),
    ("start sales crm", "Stop sales CRM."),       # open or stop?
    ("stop sales crm", "Start sales CRM."),
    ("to now start my app", "To start my app."),  # "do not start my app"
    ("open my app", "Don't open my app."),
    ("don't open my app", "Open my app."),
    ("don't open my app", "Don't open my app."),
    ("open my app stop my app", "Open my app, stop my app."),
    ("a don't open my app", "Uh, don't open my app."),
    ("restart can you open my app", "Restart, can you open my app."),  # a word is not an "uh"
    ("open my app", ""),
    ("", "Open the calculator."),
    ("", ""),
])
def test_anything_doubtful_does_not_run(commands, known, said):
    assert understand(known, said, commands).result.status != "run"


def test_a_name_the_word_list_misses_is_asked_for(commands):
    # Without "support" on the list, "open support crm" looks exactly like "open crm".
    commands[1]["phrases"].append("open crm")
    assert understand("open crm", "Open CRM.", commands).result.command["name"] == "Sales CRM"
    understood = understand("open crm", "Open support CRM.", commands)
    assert understood.result.status == "suggest"
    assert {"Sales CRM", "Support CRM"} <= set(names(understood))


def test_the_best_guess_comes_first(commands):
    assert names(understand("open nova", "Open now.", commands))[0] == "Nova"


def test_an_unknown_request_lists_what_can_be_opened(commands):
    understood = understand("", "Do the usual, please.", commands)
    assert understood.result.status == "unknown"
    assert "My App" in names(understood)
    assert "Stop everything" not in names(understood)


@pytest.mark.parametrize("known, said, shown", [
    ("open nova", "Open over.", "Open Nova"),
    ("start sales crm", "Start sales serum", "Start Sales CRM"),
    ("stop everything", "Stop everything.", "Stop everything"),
    ("", "Open the calculator.", "Open the calculator."),  # nothing to correct
])
def test_the_corrected_sentence_is_shown(commands, known, said, shown):
    assert understand(known, said, commands).text == shown


@pytest.mark.parametrize("known, said, status", [
    ("the money thing", "The money thing.", "run"),
    ("", "The many thing.", "run"),                    # written differently, sounds the same
    ("the money thing", "Email the money thing to me.", "unknown"),
    ("the money thing", "Don't do the money thing.", "unknown"),
])
def test_a_learned_phrase_is_recognised_by_its_sound(commands, known, said, status):
    learned = {"Sales CRM": ["the money thing"]}
    assert (understand(known, said, commands, learned).result.status == "run") == (status == "run")


def test_no_commands_at_all():
    assert understand("open my app", "Open my app.", []).result.status == "unknown"


def test_plain_words():
    assert plain_words("Open C.R.M., please – don’t wait!") == "open c r m please don't wait"


@pytest.mark.parametrize("known, said, name", [
    ("open nova", "Urban over", "Nova"),           # the second reading fails, but the first has no doubt
    ("open nova", "A bun of her", "Nova"),
    ("can you open sales crm please", "Then you up on shell", "Sales CRM"),
])
def test_a_reading_without_doubt_needs_less_support(commands, known, said, name):
    assert understand(known, said, commands).result.status != "run"
    understood = understand(known, said, commands, is_certain=True)
    assert understood.result.status == "run"
    assert understood.result.command["name"] == name


@pytest.mark.parametrize("known, said", [
    ("open my app", "Open the garage."),        # a different name after "open"
    ("open my app", "Stop my app."),
    ("open my app", "Don't open my app."),
    ("don't open my app", "Open my app."),
    ("to now start my app", "To start my app."),
    ("open my app", "The meeting is at five."),  # does not sound like it at all
    ("open my app", ""),
    ("open my", "Open my"),                     # not a whole command
])
def test_even_without_doubt_some_things_do_not_run(commands, known, said):
    assert understand(known, said, commands, is_certain=True).result.status != "run"
