"""The conversation: turns one line of text into a reply.

The terminal and the window both use this class, so they behave the same.
It never prints, speaks or draws; the caller decides how to show a Reply.
"""

import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from assistant import small_talk
from assistant.actions import ActionError, run_action
from assistant.buttons import ButtonError, press_button
from assistant.matcher import MAX_CHOICES, NEGATIONS, STOP_WORDS, MatchResult, match, normalize, opening_commands
from assistant.memory import Memory
from assistant.projects import Projects
from assistant.sound import sounds_like
from assistant.understanding import POLITE_WORDS, Understood, plain_words, understand

HELP_WORD = "help"
YES_WORDS = frozenset({"yes", "yeah", "ok", "okay", "sure"})
NO_WORDS = frozenset({"no", "cancel", "none"}) | NEGATIONS
NUMBER_WORDS = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3, "four": 4,
                "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
NUMBER_FILLERS = frozenset({"number", "option"})

STATUS_QUESTIONS = ("what's running", "what is running", "which project is running", "is anything running")
STATUS_STARTS = frozenset({"what's", "whats", "what", "which", "anything"})
WAKE_SWITCH = {"start listening": True, "stop listening": False}
# "Open a project" names none, but is close to the phrase of any command like "open nova project".
ANY_PROJECT = re.compile(r"\b(?:open|start|launch|run|switch)"
                         r"(?: (?:to|up|a|an|the|my|any|some|one|of|new|other|another|different))* projects?"
                         r"(?: (?:for|me|please|now|right|also|too|then))*$")
# On the word list, or "open a project" would be heard as that phrase. They are written without
# the "a": after "open" it takes certainty away from names that are spelled out, like "open a b c".
ANY_PROJECT_PHRASES = frozenset({"open project", "start project", "open the project", "open another project"})

# The speech recogniser only hears what it has been told to expect. Every extra
# word makes mix-ups more likely (unusual project names were heard as "one" or
# "yes"), so the answer words are only added while a question is open.
CONTROL_PHRASES = ({HELP_WORD, "stop", "close", "don't", "do not"} | set(STATUS_QUESTIONS) | set(WAKE_SWITCH)
                   | small_talk.LISTEN_FOR)
# Without these, "hey, can you open my app for me" is forced into other words.
POLITE_PHRASES = frozenset({"hey", "can you", "could you", "please", "the", "for me", "i want to", "right now",
                            "also", "okay", "and then"})
# Things the assistant cannot do. If these were not expected, "delete my app" would be
# heard as the closest thing that is: "open my app".
DECOY_PHRASES = frozenset({"delete", "remove", "restart", "install", "update", "is anything wrong", "is anything new",
                           "open word", "open excel", "open chrome", "open outlook", "open teams", "open gmail",
                           "open youtube", "open zoom", "open the browser", "open the file",
                           "open the folder", "open the window", "open the door", "open the settings",
                           "open the camera", "open the calculator", "open the calendar", "open my email"})
CONTROL_WORDS = {word for phrase in CONTROL_PHRASES for word in phrase.split()} | STOP_WORDS | NEGATIONS
ANSWER_WORDS = YES_WORDS | NO_WORDS | NUMBER_FILLERS

# A phrase needs at least one other word to be worth remembering. The recogniser
# drops words it does not know, so "open" alone is what many sentences look like.
COMMON_WORDS = (CONTROL_WORDS | ANSWER_WORDS | set(NUMBER_WORDS)
                | {"open", "launch", "run", "show", "the", "a", "my", "please", "can", "it", "huh", "uh"})
MAX_LEARNED_WORDS = 6
SAME_THRESHOLD = 70  # two readings that sound this similar (0-100) are the same words


@dataclass
class Reply:
    """What the assistant answers to one input."""

    text: str                    # shown on screen
    spoken: str = ""             # said out loud when it differs from the text
    choices: list[dict] = field(default_factory=list)  # commands to pick from
    needs_confirm: bool = False  # waiting for a yes or no
    is_exit: bool = False        # the user said goodbye
    is_unsure: bool = False      # the request was not understood, or only guessed
    after: "Callable[[], Reply | None] | None" = None  # to do once this was said, e.g. start a dictation

    @property
    def speech(self) -> str:
        return self.spoken or self.text


def _without_politeness(text: str) -> str:
    """Drop the words that do not change an answer: "yes please" is "yes"."""
    return " ".join(word for word in text.split() if word not in POLITE_WORDS)


def _read_number(text: str) -> int | None:
    """Read "2", "two", "number two" or "the second one" as 2; None if the text is not a number."""
    words = [word for word in _without_politeness(text).split() if word not in NUMBER_FILLERS]
    if words[1:] == ["one"]:
        words = words[:1]
    if len(words) != 1:
        return None
    if words[0].isdecimal():
        return int(words[0])
    return NUMBER_WORDS.get(words[0])


def _is_yes(text: str) -> bool:
    # "Okay" is polite in "okay, open my app", but it is also an answer of its own.
    words = [word for word in text.split() if word in YES_WORDS or word not in POLITE_WORDS]
    return bool(words) and YES_WORDS.issuperset(words)


def _is_no(text: str) -> bool:
    return not NO_WORDS.isdisjoint(text.split())


def _is_bare_answer(text: str) -> bool:
    """True for "yes" or "no" and nothing else, which can also follow "Anything else?"."""
    return _without_politeness(text) == "no" or _is_yes(text)


def _asks_status(text: str) -> bool:
    """True for "what's running?", "which project is running right now?" and the like."""
    words = set(plain_words(text).split())
    return "running" in words and not STATUS_STARTS.isdisjoint(words)


def _names(command: dict) -> set[str]:
    """What a command can be called when picking it from a list: "sales crm" for "open sales crm"."""
    names = {command["name"].lower()} | {normalize(phrase).partition(" ")[2] for phrase in command["phrases"]}
    return names - {""}


@dataclass
class _Question:
    """An open yes/no question and what each answer does."""

    on_yes: Callable[[], Reply]
    on_no: Callable[[], Reply]


def _cancelled() -> Reply:
    return Reply("Okay, cancelled. Anything else?")


class Conversation:
    """Remembers what was just asked, so the next input can answer it."""

    def __init__(self, commands: list[dict], memory: Memory | None = None,
                 projects: Projects | None = None, run=run_action, press=press_button,
                 now=datetime.now, pick=random.choice):
        self.commands = commands
        self.memory = memory or Memory()
        self.projects = projects or Projects(commands)
        self._run, self._press = run, press
        self._now, self._pick = now, pick
        self._choices: list[dict] = []          # waiting for a pick from these
        self._has_guess = False                 # the first choice was suggested, so "yes" picks it
        self._question: _Question | None = None  # waiting for a yes or no
        self._asks_mood = False                 # just asked "how are you?"; any other request is fine too
        self._wording = ""                 # how the user asked for something that was not clear
        self._declined: set[str] = set()   # wordings the user does not want remembered

    @property
    def is_waiting(self) -> bool:
        """True while a question (pick one, or yes/no) is open."""
        return bool(self._choices) or self._question is not None

    @property
    def extra_phrases(self) -> frozenset[str]:
        """What to listen for right now, besides the command phrases."""
        phrases = {phrase for learned in self.memory.phrases.values() for phrase in learned}
        phrases |= CONTROL_PHRASES | POLITE_PHRASES | DECOY_PHRASES | ANY_PROJECT_PHRASES
        if self._asks_mood:
            phrases |= set(small_talk.MOOD_PHRASES)
        # Many people never say just "open my app". As a whole phrase this is heard more reliably,
        # for the decoys as well, or "can you open outlook" would be drawn to a command.
        requests = {phrase for command in self.commands for phrase in command["phrases"]}
        requests |= {phrase for phrase in DECOY_PHRASES if phrase.startswith("open ")} | ANY_PROJECT_PHRASES
        phrases |= {f"can you {phrase}" for phrase in requests}
        # "Open the calculator" is no decoy for someone who has a command for it: the command's
        # own phrase is then on the list as well, and the closer one is heard.
        for command in self.commands:
            openings = (normalize(phrase).partition(" ") for phrase in command["phrases"])
            phrases |= {f"switch to {target}" for action, _, target in openings if action == "open" and target}
        if self.is_waiting:
            phrases |= ANSWER_WORDS
        phrases |= {word for word, number in NUMBER_WORDS.items() if number <= len(self._choices)}
        for command in self._choices:
            phrases |= _names(command)
        return frozenset(phrases)

    def greet(self) -> Reply:
        """Start a conversation: once a day with "how are you?", otherwise with an offer to help."""
        now = self._now()
        today = now.date().isoformat()
        self.forget_question()
        if self.memory.greeted_on != today:
            try:
                self.memory.set_greeted_on(today)
            except OSError:
                pass  # asked again at the next start, which does no harm
            self._asks_mood = True
            return Reply(f"{small_talk.hello(now)} How are you feeling today?")
        if self._pick((True, False)):
            return self._ask(f"Hi {small_talk.NAME}. What brings you here? Should I open a project?",
                             self._offer_projects, lambda: Reply("Okay. I'm here if you need me."))
        return Reply(f"Welcome back, {small_talk.NAME}. What can I do for you?")

    def called(self) -> Reply:
        """Answer the wake phrase when nothing followed it."""
        return Reply(f"Yes, {small_talk.NAME}?")

    def _offer_projects(self) -> Reply:
        self.forget_question()
        self._wording = ""  # nothing to remember: the project is picked, not described
        projects = [command for command in self.commands if command.get("services")]
        self._choices = (projects or opening_commands(self.commands))[:MAX_CHOICES]
        return Reply("Sure. Which one?", choices=self._choices)

    def is_answered_by(self, said: str) -> bool:
        """True if this is an answer to what was just asked, even if it is a single word like "no"."""
        text = plain_words(said)
        return self._is_answer(text) or (self._asks_mood and small_talk.read_mood(text) is not None)

    def understand(self, known: str, said: str, is_certain: bool = False) -> Understood:
        """Make sense of two readings of one spoken sentence (see understanding.py)."""
        return understand(known, said, self.commands, self.memory.phrases, is_certain)

    def handle_speech(self, known: str, spoken: Understood) -> Reply:
        """Answer a spoken input. known holds only words from the list the recogniser was given."""
        known, wording = normalize(known), spoken.wording
        # A "no" counts from either reading, so a doubtful answer never starts anything.
        if self.is_waiting and (_is_no(known) or _is_no(wording)):
            return self.cancel()
        for text in (known, wording):
            if self._is_fixed_phrase(text):
                # The word list also finds "stop listening" or "hi" in talk that only sounds a bit
                # like it. Nothing is closed or switched off unless the second reading agrees.
                is_doubtful = self._is_goodbye(text) and not spoken.is_certain
                needs_both = (is_doubtful or text in WAKE_SWITCH or (len(text.split()) == 1 and text != HELP_WORD))
                if needs_both and not self._is_answer(text) and sounds_like(text, wording) < SAME_THRESHOLD:
                    continue
                return self.handle(text)
        # One reading without a name is enough. The word list is drawn to the names it knows, so it
        # rarely misses one, and asking once more than needed does no harm.
        nameless = [text for text in (wording, known) if self._asks_for_any_project(text)]
        if nameless and (STOP_WORDS | NEGATIONS).isdisjoint(f"{known} {wording}".split()):
            reply = self._offer_projects()
            reply.is_unsure = wording not in nameless
            return reply
        if self._asks_mood and spoken.result.status != "run" and not self._has_action(known, wording):
            return self._answer_mood(f"{known} {wording}")
        return self._handle_command(wording or known, spoken.result)

    def _asks_for_any_project(self, text: str) -> bool:
        """True for "open a project" and the like, which does not say which one."""
        text = plain_words(text)
        if not ANY_PROJECT.search(text) or not (STOP_WORDS | NEGATIONS).isdisjoint(text.split()):
            return False
        # "Open my project" may also be the phrase of a command.
        return all(_without_politeness(text) != _without_politeness(normalize(phrase))
                   for command in self.commands for phrase in command["phrases"])

    def _is_fixed_phrase(self, text: str) -> bool:
        """True for everything that is not a command: answers, questions about projects, small talk."""
        return (self._is_goodbye(text) or text == HELP_WORD or text in WAKE_SWITCH or _asks_status(text)
                or self._is_answer(text) or small_talk.kind_of(text) is not None or _is_bare_answer(text))

    def _is_goodbye(self, text: str) -> bool:
        # "No, thank you" answers an open question; without one it is a goodbye.
        return small_talk.is_goodbye(text) and not (self.is_waiting and _is_no(text))

    def _has_action(self, *texts: str) -> bool:
        """True if a text asks to open or stop something."""
        actions = STOP_WORDS | {normalize(phrase).split()[0] for command in self.commands for phrase in command["phrases"]}
        return any(not actions.isdisjoint(text.split()) for text in texts)

    def handle(self, text: str) -> Reply:
        """Answer one typed input."""
        text = normalize(text)
        if self._is_goodbye(plain_words(text)):
            self.forget_question()
            return Reply(small_talk.goodbye(text, self._now()), is_exit=True)

        if self.is_waiting:
            answer = self._read_answer(text)
            if answer:
                return answer
            # Not an answer to the question, so treat it as a new command.
            self.forget_question()

        if text == HELP_WORD:
            return self._help()
        if _asks_status(text):
            return Reply(self.projects.summary())
        if text in WAKE_SWITCH:
            return self.set_wake_word(WAKE_SWITCH[text])

        kind = small_talk.kind_of(plain_words(text))
        if kind:
            return self._small_talk(kind)
        if _is_bare_answer(text):
            return Reply("Okay. I'm here if you need me." if _is_no(text) else "Sure, what can I do for you?")
        if self._asks_for_any_project(text):
            return self._offer_projects()

        words = text.split()
        if words[:1] == ["switch"]:
            # Opening a project already offers to stop the one that is running.
            text = " ".join(["open", *words[2 if words[1:2] == ["to"] else 1:]])
        result = match(text, self.commands, self.memory.phrases)
        if self._asks_mood and result.status != "run" and not self._has_action(text):
            return self._answer_mood(plain_words(text))
        return self._handle_command(text, result)

    def _small_talk(self, kind: str) -> Reply:
        self.forget_question()
        if kind == small_talk.HELLO:
            return Reply(f"{small_talk.hello(self._now())} What can I do for you?")
        if kind == small_talk.HOW_ARE_YOU:
            self._asks_mood = True
            return Reply("I'm doing well, thank you. And how are you?")
        if kind == small_talk.WHO_ARE_YOU:
            return Reply("I'm Ash, your assistant. I open your projects, apps and websites.")
        if kind == small_talk.ARE_YOU_THERE:
            return Reply("Yes, I'm here. What can I do for you?")
        return self._help()

    def _answer_mood(self, text: str) -> Reply:
        self.forget_question()
        return Reply(small_talk.MOOD_ANSWERS[small_talk.read_mood(text)])

    def choose(self, number: int) -> Reply:
        """Pick a suggestion by its number (1 = first)."""
        if not self._choices:
            return Reply("There is nothing to choose from.")
        if not 1 <= number <= len(self._choices):
            count = len(self._choices)
            return Reply(f"Please pick a number from 1 to {count}.", choices=self._choices)
        command = self._choices[number - 1]
        self.forget_question()
        return self._start(command)

    def confirm(self, is_yes: bool) -> Reply:
        """Answer the open yes/no question."""
        question = self._question
        if question is None:
            return Reply("There is nothing to confirm.")
        self.forget_question()
        return question.on_yes() if is_yes else question.on_no()

    def cancel(self) -> Reply:
        """Answer the open question with "no", without running anything."""
        if self._question is not None:
            return self.confirm(False)
        self.forget_question()
        return _cancelled()

    def forget_question(self) -> None:
        self._choices = []
        self._has_guess = False
        self._question = None
        self._asks_mood = False

    def set_wake_word(self, is_on: bool) -> Reply:
        """Switch listening for the wake phrase on or off, also for the next start."""
        try:
            self.memory.set_wake_word(is_on)
        except OSError as exc:
            return Reply(f"I couldn't save that. ({exc})", "I couldn't save that")
        return Reply("Okay, I'm listening for \"Hey Ash\"." if is_on
                     else "Okay, I stopped listening for \"Hey Ash\". The shortcut still works.")

    def _ask(self, text: str, on_yes, on_no=_cancelled, spoken: str = "") -> Reply:
        self._question = _Question(on_yes, on_no)
        return Reply(text, spoken, needs_confirm=True)

    def _picked_number(self, text: str) -> int | None:
        """Which of the open choices the text picks, by number or by name; None if it picks none."""
        number = _read_number(text)
        if number is not None:
            return number
        if self._has_guess and _is_yes(text):
            return 1
        return next((number for number, command in enumerate(self._choices, start=1)
                     if not _names(command).isdisjoint((text, _without_politeness(text)))), None)

    def _is_answer(self, text: str) -> bool:
        """True if the text answers the open question."""
        if not self.is_waiting:
            return False
        if _is_no(text):
            return True
        return _is_yes(text) if self._question is not None else self._picked_number(text) is not None

    def _read_answer(self, text: str) -> Reply | None:
        """Use the text as the answer to the open question; None if it is not one."""
        # "No" is checked first: a mixed answer like "yes no" must not run anything.
        if _is_no(text):
            return self.cancel()
        if not self._is_answer(text):
            return None
        return self.confirm(True) if self._question is not None else self.choose(self._picked_number(text))

    def _handle_command(self, wording: str, result: MatchResult) -> Reply:
        self.forget_question()
        self._wording = ""
        if result.status == "run":
            return self._start(result.command)

        if result.suggestions:
            self._wording = wording
        if result.status == "suggest":
            self._choices = result.suggestions
            self._has_guess = True
            return Reply(f"Did you mean {self._choices[0]['name']}?", choices=self._choices, is_unsure=True)
        if self._has_own_words(self._wording):
            self._choices = result.suggestions
            return Reply(f"I don't know \"{self._wording}\" yet. Which one did you mean?",
                         "I don't know that yet. Which one did you mean?", choices=self._choices, is_unsure=True)
        return Reply("Sorry, I didn't get that. Type 'help' to see what I can do.",
                     "Sorry, I didn't get that", is_unsure=True)

    def _start(self, command: dict) -> Reply:
        """Run a command, asking first if it is risky or if another project is in the way."""
        name = command["name"]
        if command.get("confirm"):
            return self._ask(f"{name}: are you sure?", lambda: self._execute(command),
                             spoken=f"{name}. Are you sure?")
        if command.get("services"):
            reason, can_stop = self.projects.obstacle(command)
            if can_stop:
                return self._ask(f"{reason} Stop everything and open {name}?", lambda: self._switch(command))
            if reason:
                return self._offer_to_remember(command, reason)
        return self._execute(command)

    def _switch(self, command: dict) -> Reply:
        self.projects.switch_to(command)
        return self._offer_to_remember(command, f"Stopping everything, then opening {command['name']}.")

    def _execute(self, command: dict) -> Reply:
        name = command["name"]
        if command.get("stops_projects"):
            self.projects.stop_everything()
            return Reply("Okay, stopping everything.")
        try:
            self._run(command["action"], command["target"])
        except ActionError as exc:
            return Reply(f"Sorry, I couldn't open {name}. ({exc})", f"Sorry, I couldn't open {name}")
        if command.get("services"):
            self.projects.wait_until_ready(command)
        if command.get("press"):
            # Pressed after the reply was said, or a dictation would write down the assistant's own voice.
            return self._offer_to_remember(command, f"Okay, {name}.", lambda: self._press_button(command))
        # "Opening Stop everything" reads wrong, so confirmed commands get their own wording.
        text = f"Okay, running: {name}" if command.get("confirm") else f"Opening {name}..."
        return self._offer_to_remember(command, text)

    def _press_button(self, command: dict) -> Reply | None:
        """Press the button a command asks for in the program it opened."""
        try:
            self._press(**command["press"])
        except ButtonError as exc:
            button = command["press"]["button"]
            return Reply(f"I couldn't press \"{button}\": {exc}.", f"I couldn't press {button}")
        return None

    def _offer_to_remember(self, command: dict, text: str, after=None) -> Reply:
        """After an unclear request was resolved, ask whether to know it next time."""
        wording = self._wording
        self._wording = ""
        if not self._is_worth_remembering(wording) or command.get("confirm"):
            return Reply(text, after=after)

        def remember() -> Reply:
            try:
                self.memory.learn(command["name"], wording)
            except OSError as exc:
                return Reply(f"I couldn't save that. ({exc})", "I couldn't save that", after=after)
            return Reply("Okay, I'll remember that.", after=after)

        def decline() -> Reply:
            self._declined.add(wording)
            return Reply("Okay.", after=after)

        return self._ask(f"{text} Should I remember \"{wording}\" for {command['name']}?", remember, decline,
                         spoken=f"{text} Should I remember that for next time?")

    @staticmethod
    def _has_own_words(wording: str) -> bool:
        """True if the wording says more than "open the ..." and does not ask to stop anything."""
        words = set(wording.split())
        return not words <= COMMON_WORDS and words.isdisjoint(STOP_WORDS | NEGATIONS)

    def _is_worth_remembering(self, wording: str) -> bool:
        return (self._has_own_words(wording) and wording not in self._declined
                and len(wording.split()) <= MAX_LEARNED_WORDS)

    def _help(self) -> Reply:
        lines = [f"  {command['name']}: \"{command['phrases'][0]}\"" for command in self.commands]
        return Reply("\n".join(["I can:", *lines]), "Here is what I can do")
