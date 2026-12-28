"""Tests for the conversation: answers, suggestions, confirmations, small talk."""

from datetime import datetime

import pytest

from assistant.buttons import ButtonError
from assistant.actions import ActionError
from assistant.conversation import Conversation
from assistant.memory import Memory


@pytest.fixture
def conversation(commands) -> Conversation:
    return Conversation(commands)


def speak(conversation, known, said, is_certain=False):
    """Answer one spoken sentence: what the word list made of it, and what was said."""
    return conversation.handle_speech(known, conversation.understand(known, said, is_certain))


def test_clear_command_runs(conversation, opened):
    reply = conversation.handle("open my app")
    assert reply.text == "Opening My App..."
    assert opened == ["my-app"]
    assert not conversation.is_waiting


@pytest.mark.parametrize("text", ["", "two", "the", "don't open my app"])
def test_text_without_a_meaning_of_its_own_is_not_understood(conversation, opened, text):
    reply = conversation.handle(text)
    assert "didn't get that" in reply.text
    assert not conversation.is_waiting
    assert opened == []


def test_unknown_phrase_asks_which_command_was_meant(conversation, opened):
    reply = conversation.handle("xyz")
    assert 'don\'t know "xyz"' in reply.text
    assert [command["name"] for command in reply.choices] == ["My App", "Sales CRM", "Support CRM"]  # nothing that stops
    assert opened == []


def test_failed_launch_is_reported_and_the_conversation_goes_on(commands):
    def broken(action, target):
        raise ActionError("File not found: x")

    conversation = Conversation(commands, run=broken)
    reply = conversation.handle("open my app")
    assert reply.text == "Sorry, I couldn't open My App. (File not found: x)"
    assert "File not found" not in reply.speech  # details are shown, not read aloud
    assert conversation.handle("help").text.startswith("I can:")


@pytest.mark.parametrize("answer", ["2", "two", "number two", "Second", "option 2"])
def test_pick_a_suggestion(conversation, opened, answer):
    choices = conversation.handle("open crm").choices
    conversation.handle(answer)
    assert opened == [choices[1]["target"]]


@pytest.mark.parametrize("answer", ["support crm", "Support CRM"])
def test_pick_a_suggestion_by_its_name(conversation, opened, answer):
    conversation.handle("open crm")
    conversation.handle(answer)
    assert opened == ["support-crm"]


@pytest.mark.parametrize("answer", ["0", "7", "number 9"])
def test_number_out_of_range_asks_again(conversation, opened, answer):
    choices = conversation.handle("open crm").choices
    reply = conversation.handle(answer)
    assert reply.choices == choices
    assert conversation.is_waiting
    assert opened == []


@pytest.mark.parametrize("answer", ["no", "cancel", "none", "don't"])
def test_cancel_a_suggestion(conversation, opened, answer):
    conversation.handle("open crm")
    assert conversation.handle(answer).text.startswith("Okay, cancelled.")
    assert not conversation.is_waiting
    assert opened == []


def test_new_command_replaces_an_open_question(conversation, opened):
    conversation.handle("open crm")
    conversation.handle("open my app")
    assert opened == ["my-app"]
    assert not conversation.is_waiting


def test_number_without_a_question_runs_nothing(conversation, opened):
    conversation.handle("two")
    assert conversation.choose(1).text == "There is nothing to choose from."
    assert opened == []


def test_picking_twice_runs_once(conversation, opened):
    # A double-click on a suggestion button arrives as two picks.
    conversation.handle("open crm")
    conversation.choose(1)
    conversation.choose(1)
    assert len(opened) == 1


def test_confirm_command_asks_first(conversation, opened):
    reply = conversation.handle("stop everything")
    assert reply.needs_confirm
    assert opened == []
    conversation.handle("yes")
    assert opened == ["stop-all"]


@pytest.mark.parametrize("answer", ["no", "cancel", "yes no", "don't", "never"])
def test_anything_with_a_no_cancels(conversation, opened, answer):
    conversation.handle("stop everything")
    assert conversation.handle(answer).text.startswith("Okay, cancelled.")
    assert opened == []


@pytest.mark.parametrize("answer", ["", "maybe", "two", "yes open", "stop everything"])
def test_only_a_clear_yes_confirms(conversation, opened, answer):
    conversation.handle("stop everything")
    conversation.handle(answer)
    assert "stop-all" not in opened


def test_late_yes_does_nothing(conversation, opened):
    conversation.handle("stop everything")
    conversation.handle("help")
    conversation.handle("yes")
    assert conversation.confirm(True).text == "There is nothing to confirm."
    assert opened == []


def test_stop_one_project_offers_stop_everything_then_confirms(conversation, opened):
    reply = conversation.handle("stop my app")
    assert [command["name"] for command in reply.choices] == ["Stop everything"]
    assert conversation.handle("yes").needs_confirm  # picked, but still not run
    assert opened == []
    conversation.handle("yes")
    assert opened == ["stop-all"]


@pytest.mark.parametrize("text", ["exit", "Quit", " bye "])
def test_exit_always_works(conversation, text):
    conversation.handle("stop everything")
    assert conversation.handle(text).is_exit
    assert not conversation.is_waiting


# --- Learning the user's own words ---

def teach(conversation, wording: str, name: str, answer: str = "yes"):
    """Say something unclear, pick the command that was meant and answer the offer."""
    choices = conversation.handle(wording).choices
    offer = conversation.choose([command["name"] for command in choices].index(name) + 1)
    assert f'remember "{wording}" for {name}' in offer.text
    return conversation.handle(answer)


def test_a_remembered_phrase_runs_at_once(conversation, opened):
    teach(conversation, "the money thing", "Sales CRM")
    assert opened == ["sales-crm"]
    conversation.handle("The money  thing")
    assert opened == ["sales-crm", "sales-crm"]


def test_no_means_not_remembered_and_not_asked_again(conversation):
    teach(conversation, "the money thing", "Sales CRM", answer="no")
    assert conversation.memory.phrases == {}
    conversation.handle("the money thing")
    assert not conversation.choose(1).needs_confirm


def test_the_spoken_words_are_remembered_not_the_understood_part(conversation):
    # The word list only had "launch"; the second reading heard the whole sentence.
    speak(conversation, "launch", "Launch the money thing.")
    conversation.choose(2)
    conversation.handle("yes")
    assert ["launch the money thing"] in conversation.memory.phrases.values()
    assert "launch the money thing" in conversation.extra_phrases


def test_a_learned_phrase_with_another_word_in_it_does_not_run(commands, opened):
    conversation = Conversation(commands, Memory(phrases={"Sales CRM": ["sales crm"]}))
    speak(conversation, "sales crm", "Email sales CRM.")
    assert opened == []
    conversation.cancel()
    speak(conversation, "sales crm", "Sales CRM.")
    assert opened == ["sales-crm"]


@pytest.mark.parametrize("wording", ["open", "open the", "stop the money thing", "don't open that thing",
                                     "a sentence that is much too long to be a command"])
def test_what_is_never_offered_to_be_remembered(conversation, wording):
    if speak(conversation, "open crm", wording).choices:
        conversation.choose(1)
    assert not conversation.is_waiting


def test_a_stop_command_is_never_learned(conversation):
    conversation.handle("stop my app")
    conversation.choose(1)
    conversation.confirm(True)
    assert not conversation.is_waiting


def test_a_full_disk_does_not_stop_the_conversation(commands, monkeypatch):
    memory = Memory()
    monkeypatch.setattr(memory, "_save", lambda: (_ for _ in ()).throw(OSError("disk full")))
    conversation = Conversation(commands, memory)
    assert "couldn't save" in teach(conversation, "the money thing", "Sales CRM").text
    assert "couldn't save" in conversation.set_wake_word(False).text


# --- Wake word switch ---

def test_wake_word_can_be_switched_by_voice(conversation, opened):
    conversation.handle("stop listening")
    assert conversation.memory.wake_word is False
    conversation.handle("start listening")
    assert conversation.memory.wake_word is True
    assert opened == []


# --- Projects ---

class FakeProjects:
    """Stands in for Projects and records what it is asked to do."""

    def __init__(self, reason: str = "", can_stop: bool = False):
        self._obstacle = (reason, can_stop)
        self.calls: list[tuple] = []

    def summary(self):
        return "Shop is running."

    def obstacle(self, command):
        return self._obstacle

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *(command["name"] for command in args)))


@pytest.fixture
def project_commands(commands):
    commands[0]["services"] = [{"name": "backend", "port": 5000, "folder": "C:\\my-app"}]
    commands[3]["stops_projects"] = True
    return commands


def test_opening_a_project_waits_until_it_is_ready(project_commands, opened):
    projects = FakeProjects()
    Conversation(project_commands, projects=projects).handle("open my app")
    assert opened == ["my-app"]
    assert projects.calls == [("wait_until_ready", "My App")]


@pytest.mark.parametrize("text", ["open my app", "switch to my app", "switch my app", "switch two my app"])
def test_a_running_project_is_only_stopped_after_a_yes(project_commands, opened, text):
    projects = FakeProjects("Shop is running.", can_stop=True)
    conversation = Conversation(project_commands, projects=projects)
    assert conversation.handle(text).text == "Shop is running. Stop everything and open My App?"
    assert projects.calls == []
    conversation.handle("yes")
    assert projects.calls == [("switch_to", "My App")]
    assert opened == []  # opened later, once everything has stopped


def test_no_leaves_the_running_project_alone(project_commands, opened):
    projects = FakeProjects("Shop is running.", can_stop=True)
    conversation = Conversation(project_commands, projects=projects)
    conversation.handle("switch to my app")
    conversation.handle("no")
    assert projects.calls == [] and opened == []


def test_a_project_that_cannot_be_opened_now_says_why(project_commands, opened):
    conversation = Conversation(project_commands, projects=FakeProjects("My App is already running."))
    assert conversation.handle("open my app").text == "My App is already running."
    assert not conversation.is_waiting and opened == []


def test_a_new_phrase_can_be_remembered_after_a_switch(project_commands):
    conversation = Conversation(project_commands, projects=FakeProjects("Shop is running.", can_stop=True))
    conversation.handle("the money thing")
    conversation.choose(1)
    assert "remember" in conversation.handle("yes").text
    conversation.handle("yes")
    assert conversation.memory.phrases == {"My App": ["the money thing"]}


def test_a_new_phrase_can_be_remembered_for_a_project_that_already_runs(project_commands, opened):
    conversation = Conversation(project_commands, projects=FakeProjects("My App is already running."))
    conversation.handle("the money thing")
    assert conversation.choose(1).text == 'My App is already running. Should I remember "the money thing" for My App?'
    assert opened == []


def test_stop_everything_is_done_by_projects(project_commands, opened):
    projects = FakeProjects()
    conversation = Conversation(project_commands, projects=projects)
    conversation.handle("stop everything")
    assert projects.calls == []
    conversation.handle("yes")
    assert projects.calls == [("stop_everything",)] and opened == []


def test_whats_running(project_commands):
    assert Conversation(project_commands, projects=FakeProjects()).handle("What's running").text == "Shop is running."


# --- Spoken input ---

def test_a_spoken_command_runs_and_keeps_its_polite_words_out(conversation, opened):
    speak(conversation, "hey can you open my app for me", "Hey, can you open my app for me?")
    assert opened == ["my-app"]


@pytest.mark.parametrize("answer", ["yes", "yes please", "Yeah, sure."])
def test_yes_picks_the_suggested_command(conversation, opened, answer):
    first = conversation.handle("open crm").choices[0]
    speak(conversation, answer.lower().strip(".").replace(",", ""), answer)
    assert opened == [first["target"]]


def test_yes_picks_nothing_when_nothing_was_suggested(conversation, opened):
    conversation.handle("xyz")
    speak(conversation, "yes", "Yes.")
    assert opened == []


@pytest.mark.parametrize("answer", ["the second one", "number two please", "two"])
def test_pick_with_a_natural_answer(conversation, opened, answer):
    choices = conversation.handle("open crm").choices
    speak(conversation, answer, answer)
    assert opened == [choices[1]["target"]]


@pytest.mark.parametrize("known, said", [("yes", "No."), ("no", "Yes."), ("yes", "No, don't do that.")])
def test_a_no_in_either_reading_stops_nothing(conversation, opened, known, said):
    conversation.handle("stop everything")
    assert speak(conversation, known, said).text.startswith("Okay, cancelled.")
    assert opened == []


@pytest.mark.parametrize("known, said", [
    ("what's running right now", "What's running right now?"),
    ("which project is running", "Witch project is wronging?"),
    ("start", "What is running?"),
])
def test_spoken_question_about_projects(conversation, known, said):
    assert speak(conversation, known, said).text == conversation.projects.summary()


def test_choices_can_be_picked_by_name(conversation):
    conversation.handle("open crm")
    assert {"sales crm", "support crm", "one", "two", "yes"} <= conversation.extra_phrases
    conversation.cancel()
    assert not {"sales crm", "one", "yes"} & conversation.extra_phrases


@pytest.mark.parametrize("known, said, is_on", [
    ("stop listening", "Stop listening.", False),
    ("stop listening", "Stop listing.", False),
    ("stop listening", "The office is closed on Monday.", True),
    ("stop listening", "", True),
])
def test_listening_is_only_switched_off_if_both_readings_agree(conversation, known, said, is_on):
    speak(conversation, known, said)
    assert conversation.memory.wake_word is is_on


@pytest.mark.parametrize("known, said, is_certain, is_exit", [
    ("bye", "Bye!", False, True), ("bye", "Buy some milk today.", False, False), ("bye", "Buy some milk today.", True, False),
    ("good night", "What am I", False, False), ("good night", "What am I", True, True),
])
def test_a_doubtful_goodbye_needs_both_readings(conversation, known, said, is_certain, is_exit):
    assert speak(conversation, known, said, is_certain).is_exit is is_exit


DICTATION = {"name": "Chat dictation", "phrases": ["start dictation"], "action": "url", "target": "chat",
             "press": {"program": "chat.exe", "button": "Dictate"}}


def with_dictation(commands, press) -> Conversation:
    return Conversation([*commands, DICTATION], press=press)


def test_a_button_is_pressed_only_after_the_reply(commands, opened):
    pressed = []
    reply = with_dictation(commands, lambda program, button: pressed.append((program, button))).handle("start dictation")
    assert opened == ["chat"] and pressed == []
    assert reply.after() is None
    assert pressed == [("chat.exe", "Dictate")]


def test_a_missing_button_is_reported(commands):
    def press(**_):
        raise ButtonError("it isn't available right now")
    reply = with_dictation(commands, press).handle("start dictation")
    assert "Dictate" in reply.after().text


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_the_button_waits_for_the_question_about_remembering(commands, answer):
    pressed = []
    conversation = with_dictation(commands, lambda **button: pressed.append(button))
    conversation.handle("the talking thing")
    number = [command["name"] for command in conversation._choices].index("Chat dictation") + 1
    question = conversation.choose(number)
    assert question.needs_confirm and question.after is None
    conversation.handle(answer).after()
    assert len(pressed) == 1


def test_a_command_without_a_button_has_nothing_left_to_do(commands):
    assert Conversation(commands).handle("open my app").after is None


def test_a_polite_request_is_expected_as_a_whole(commands):
    phrases = Conversation(commands).extra_phrases
    assert {"can you open my app", "can you stop everything", "can you open outlook"} <= phrases


# --- Small talk ---

MORNING, EVENING = datetime(2026, 5, 4, 9), datetime(2026, 5, 4, 19)


def talk(commands, now=MORNING, offers_project=True, **options) -> Conversation:
    return Conversation(commands, now=lambda: now, pick=lambda _choices: offers_project, **options)


@pytest.fixture
def named_project(commands) -> list[dict]:
    """The commands, with a phrase that is almost "open a project"."""
    commands[0]["phrases"].append("open nova project")
    return commands


@pytest.mark.parametrize("text", [
    "open a project", "Can you open a project?", "uh, can you open a project for me please", "start project",
    "open another project", "open one of my projects", "switch to a different project", "I'm fine, open a project",
])
def test_a_project_without_a_name_asks_which_one(named_project, opened, text):
    for answer in (lambda c: c.handle(text), lambda c: speak(c, "open nova project", text, is_certain=True)):
        conversation = talk(named_project)
        reply = answer(conversation)
        assert reply.text == "Sure. Which one?" and opened == []
        assert "Stop everything" not in [command["name"] for command in reply.choices]
    assert conversation.handle("sales crm").text == "Opening Sales CRM..."  # and does not offer to remember it


@pytest.mark.parametrize("known, said, is_unsure", [
    ("open nova project", "Open a project.", False),
    ("open a project", "Often a project.", True),  # close to "open nova project" in both readings
    ("open project", "Arbonne party.", True),
])
def test_one_reading_without_a_name_is_enough_to_ask(named_project, opened, known, said, is_unsure):
    reply = speak(talk(named_project), known, said, is_certain=True)
    assert reply.text == "Sure. Which one?" and reply.is_unsure == is_unsure and opened == []


def test_the_word_list_knows_a_project_without_a_name(commands):
    phrases = Conversation(commands).extra_phrases
    assert {"open project", "can you open project"} <= phrases
    assert not any(phrase.startswith("open a ") for phrase in phrases)  # it blurs spelled-out names


def test_a_project_with_a_name_still_opens(named_project, opened):
    talk(named_project).handle("open nova project")
    for said in ("Open Nova project.", "Can you open Nova project, please?"):
        speak(talk(named_project), "open nova project", said, is_certain=True)
    assert opened == ["my-app"] * 3


@pytest.mark.parametrize("text", ["don't open a project", "stop a project", "close all projects", "a project",
                                  "open the project folder"])
def test_other_sentences_about_projects_do_not_offer_a_list_of_them(named_project, opened, text):
    assert talk(named_project).handle(text).text != "Sure. Which one?"
    assert opened == []


def test_a_heard_stop_is_not_turned_into_an_offer_to_open(named_project, opened):
    reply = speak(talk(named_project), "stop all projects", "Start a project.", is_certain=True)
    assert reply.text != "Sure. Which one?" and opened == []


def test_a_command_may_be_called_project(commands, opened):
    commands[0]["phrases"].append("open my project")
    talk(commands).handle("open my project")
    speak(talk(commands), "open my project", "Open my project.", is_certain=True)
    assert opened == ["my-app", "my-app"]


def test_an_older_wording_is_not_remembered_for_a_picked_project(commands):
    conversation = talk(commands)
    conversation.handle("begin the thing")
    conversation.handle("open a project")
    assert "remember" not in conversation.handle("1").text


def test_how_are_you_is_asked_once_a_day(commands):
    memory = Memory()
    assert talk(commands, memory=memory).greet().text == "Good morning, Ashwin. How are you feeling today?"
    assert "What brings you here?" in talk(commands, EVENING, memory=memory).greet().text
    tomorrow = datetime(2026, 5, 5, 14)
    assert talk(commands, tomorrow, memory=memory).greet().text == "Good afternoon, Ashwin. How are you feeling today?"


@pytest.mark.parametrize("known, said, answer", [
    ("i'm fine", "I'm fine.", "Glad"),
    ("not bad", "Not bad.", "Glad"),
    ("not so good", "Not so good.", "sorry"),
    ("a bit tired", "A bit tired.", "sorry"),
    ("good", "Good, but I am tired.", "sorry"),
    ("", "I slept in a tent.", "Thanks for telling me"),
])
def test_the_answer_to_how_are_you(commands, opened, known, said, answer):
    conversation = talk(commands)
    conversation.greet()
    assert "i'm fine" in conversation.extra_phrases
    assert answer in speak(conversation, known, said).text
    assert "i'm fine" not in conversation.extra_phrases
    assert opened == []


def test_single_words_only_count_as_an_answer(commands):
    conversation = talk(commands)
    assert not conversation.is_answered_by("Good.") and not conversation.is_answered_by("No.")
    conversation.greet()
    assert conversation.is_answered_by("Tired.") and not conversation.is_answered_by("Alright.")
    conversation.handle("stop everything")
    assert conversation.is_answered_by("No.") and not conversation.is_answered_by("Tired.")


def test_how_are_you_can_be_ignored(commands, opened):
    conversation = talk(commands)
    conversation.greet()
    assert speak(conversation, "open my app", "Open my app.").text == "Opening My App..."
    conversation.greet()
    assert conversation.handle("open crm").choices  # an unclear request is not a mood
    assert opened == ["my-app"]


def test_offered_projects_can_be_picked(commands, opened):
    conversation = talk(commands, memory=Memory(greeted_on="2026-05-04"))
    assert conversation.greet().needs_confirm
    reply = conversation.handle("yes")
    assert [command["name"] for command in reply.choices] == ["My App", "Sales CRM", "Support CRM"]
    conversation.handle("sales crm")
    assert opened == ["sales-crm"]


def test_declining_the_offer_is_no_problem(commands, opened):
    conversation = talk(commands, memory=Memory(greeted_on="2026-05-04"))
    conversation.greet()
    assert conversation.handle("no").text == "Okay. I'm here if you need me."
    assert not conversation.is_waiting


def test_sometimes_nothing_is_offered(commands):
    conversation = talk(commands, offers_project=False, memory=Memory(greeted_on="2026-05-04"))
    assert conversation.greet().text == "Welcome back, Ashwin. What can I do for you?"
    assert not conversation.is_waiting


@pytest.mark.parametrize("text, answer", [
    ("hello", "Good morning, Ashwin."), ("hi ash", "Good morning, Ashwin."), ("good evening", "Good morning, Ashwin."),
    ("How are you?", "And how are you?"), ("who are you", "I'm Ash"), ("what can you do", "I can:"),
    ("are you there", "Yes, I'm here."), ("yes", "Sure"), ("no", "I'm here if you need me"), ("okay", "Sure"),
])
def test_small_talk(commands, text, answer):
    assert answer in talk(commands).handle(text).text


@pytest.mark.parametrize("text, answer", [
    ("thank you", "You're welcome, Ashwin. See you later!"),
    ("okay thank you for the day", "You're welcome, Ashwin. Have a nice evening!"),
    ("Thank you so much, Ash. Bye!", "You're welcome, Ashwin. See you later!"),
    ("good night", "Good night, Ashwin."),
    ("please close it", "See you later, Ashwin!"), ("that's all for today", "See you later, Ashwin!"),
    ("no thank you", "You're welcome, Ashwin. See you later!"), ("exit", "See you later, Ashwin!"),
])
def test_goodbyes(commands, text, answer):
    reply = talk(commands, EVENING).handle(text)
    assert reply.is_exit and reply.text == answer


@pytest.mark.parametrize("text", ["close everything", "thank you open my app", "close my app", "no", "okay", "today",
                                  "see you open my app"])
def test_requests_are_no_goodbyes(commands, text):
    assert not talk(commands).handle(text).is_exit


def test_no_thank_you_only_answers_an_open_question(conversation, opened):
    conversation.handle("stop everything")
    assert not speak(conversation, "no thank you", "No, thank you.").is_exit
    assert opened == []


@pytest.mark.parametrize("known, said", [("hi", "He is in a meeting."), ("hello", "The yellow one."), ("close", "Cloudy.")])
def test_one_doubtful_word_is_no_small_talk(conversation, known, said):
    reply = speak(conversation, known, said)
    assert reply.is_unsure and not reply.is_exit


@pytest.mark.parametrize("known, said", [
    ("open my app also", "Open my app also."), ("okay open my app too", "Okay, open my app too."),
    ("and then can you open my app", "And then can you open my app?"),
])
def test_a_request_can_go_on_from_the_last_one(conversation, opened, known, said):
    speak(conversation, known, said)
    assert opened == ["my-app"]


def test_the_day_is_remembered_even_if_it_cannot_be_saved(commands, monkeypatch):
    memory = Memory()
    monkeypatch.setattr(memory, "_save", lambda: (_ for _ in ()).throw(OSError("read-only")))
    assert "feeling" in talk(commands, memory=memory).greet().text
    assert "feeling" not in talk(commands, memory=memory).greet().text
