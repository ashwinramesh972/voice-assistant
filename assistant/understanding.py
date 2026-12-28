"""Works out which command was meant from two readings of the same spoken sentence.

The first reading ("known") may only use words from a list. It gets the names right, but
it can also find a command in a sentence that has nothing to do with one.
The second reading ("said") may use any word. It follows normal sentences well, but writes
a name it does not know as something that sounds like it: "open nova" becomes "open over".

One covers the weak side of the other, so a command only runs if both readings fit it.
The second reading is much weaker for some accents ("open nova" becomes "urban over"). So it
counts less when the word list found exactly a command and had no doubt about it.
"""

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from assistant.matcher import (
    MAX_CHOICES, MAX_SUGGESTIONS, NEGATIONS, STOP_WORDS, MatchResult, normalize, opening_commands,
)
from assistant.sound import sound_code, sounds_like

KNOWN_WEIGHT = 0.6      # the known reading counts a little more, because it can spell the names
RUN_THRESHOLD = 80      # at or above, the two readings together are good enough to run a command
CLEAR_LEAD = 10         # the best command must be this much ahead of the next one
SAID_THRESHOLD = 50     # below this, the second reading is about something else
SHORT_SAID_THRESHOLD = 70  # the same for short names, which are soon one sound away from an ordinary word
SHORT_CODE = 4          # a name with at most this many sounds is short
SAID_ALONE = 60         # needed from the second reading if it has no action word such as "open"
CERTAIN_THRESHOLD = 40  # how much both sentences must sound alike if the known reading has no doubt
CERTAIN_NAME_THRESHOLD = 45  # the same for the name alone, if the second reading has "open" or "stop" in it
SUGGEST_THRESHOLD = 40  # at or above: ask "did you mean ...?"
LEARNED_THRESHOLD = 90  # how closely a sentence must sound like a phrase the user taught
LEARNED_KNOWN_THRESHOLD = 85  # the same if the word list found exactly that phrase

# Words around a request that do not change what is asked: "hey, can you open my app for me please?"
POLITE_WORDS = frozenset({"hey", "can", "could", "you", "please", "i", "want", "the", "my", "for", "me", "now",
                          "right", "to", "up", "okay", "ok", "and", "then", "also", "too"})
POLITE_STARTS = frozenset({"hey", "can", "could", "you", "please", "i", "want", "okay", "ok", "and", "then", "also", "now"})
# "Close all the projects" and "close every project" are the same request, and so are
# "switch to my app" and "open my app": opening already offers to stop what is running.
SAME_WORDS = {"all": "every", "projects": "project", "switch": "open"}


@dataclass
class Understood:
    """What was made of one spoken sentence."""

    text: str     # the corrected sentence, to show on screen
    wording: str  # what was said word for word, in plain lowercase words
    result: MatchResult
    is_certain: bool = False  # the word list had no doubt


@dataclass
class _Request:
    """A sentence split into its parts: "please | open | my app"."""

    lead: list[str]     # the words before the action word
    action: str | None  # "open", "stop" ...; None if there is no action word
    target: str         # what it is about


@dataclass
class _Fit:
    """How well one command fits both readings, 0-100 each."""

    command: dict
    action: str = ""
    target: str = ""
    known: float = 0.0
    said: float = 0.0

    @property
    def score(self) -> float:
        return KNOWN_WEIGHT * self.known + (1 - KNOWN_WEIGHT) * self.said


def _without_hesitation(words: list[str]) -> list[str]:
    """Drop the "uh" before a request. The word list has no "uh", so it arrives as a stray letter: "a can you"."""
    first = next((number for number, word in enumerate(words) if len(word) > 1), 0)
    return words[first:] if words[first:first + 1] and words[first] in POLITE_STARTS else words


def plain_words(sentence: str) -> str:
    """Lowercase, without punctuation: "Open C.R.M., please." becomes "open c r m please"."""
    return " ".join(re.sub(r"[^\w' ]", " ", sentence.lower().replace("’", "'")).split())


def _split_request(words: list[str], actions: frozenset[str]) -> _Request:
    """Find the action word, also if it is only written the way it sounds ("upon" for "open")."""
    found = [(position, SAME_WORDS.get(action, action)) for position, word in enumerate(words) for action in actions
             if word == action or (len(word) > 3 and sound_code(word) == sound_code(action))]
    if not found:
        return _Request([], None, _target(words))
    first, action = found[0]
    # "Open nova ... open my app": who starts again means the second one.
    last = max(position for position, again in found if again == action)
    return _Request(words[:first], action, _target(words[last + 1:]))


def _target(words: list[str]) -> str:
    """The words after the action word, without the polite ones around them."""
    words = [SAME_WORDS.get(word, word) for word in words if word != "the"]
    while words and words[0] in ("to", "my", "up"):
        words = words[1:]
    while words and words[-1] in POLITE_WORDS:
        words = words[:-1]
    return " ".join(words)


def _wants_stop(action: str) -> bool:
    return action in STOP_WORDS


def _fit(command: dict, known: _Request, said: _Request, actions: frozenset[str]) -> _Fit:
    """Compare one command with both readings, using its closest phrase.

    Phrases that do the opposite of what was heard are left out: "close all projects"
    must not be compared with "open my project".
    """
    best = _Fit(command)
    heard = {_wants_stop(request.action) for request in (known, said) if request.action}
    for phrase in command["phrases"]:
        request = _split_request(normalize(phrase).split(), actions)
        if heard and request.action and _wants_stop(request.action) not in heard:
            continue
        fit = _Fit(command, request.action or "", request.target,
                   known=fuzz.ratio(known.target, request.target) if known.target else 0.0,
                   said=max(sounds_like(said.target, request.target), fuzz.ratio(said.target, request.target))
                   if said.target else 0.0)
        if fit.score > best.score:
            best = fit
    return best


def _is_contradicted(fit: _Fit, known: _Request, said: _Request) -> bool:
    """True if one of the readings asks for the opposite, or if something odd comes first."""
    # Opening and stopping sound alike in both readings, so they must not contradict each other.
    # A command that can only be stopped ("stop everything") needs just one of them.
    heard = [request.action for request in (known, said) if request.action]
    agreeing = [action for action in heard if _wants_stop(action) == _wants_stop(fit.action)]
    if not agreeing or (len(agreeing) < len(heard) and not _wants_stop(fit.action)):
        return True
    # "Do not" can arrive as "to now": unexpected words in front of the action word are a warning.
    return bool(known.lead) and (known.lead[0] not in POLITE_STARTS or not POLITE_WORDS.issuperset(known.lead))


def _exact_fit(fits: list[_Fit], known: _Request, said: _Request) -> _Fit | None:
    """The only command the known reading matches word for word, if nothing speaks against it."""
    exact = [fit for fit in fits if fit.known == 100]
    if len(exact) != 1 or _is_contradicted(exact[0], known, said):
        return None
    # With the action word understood, the name after it can be trusted a little too:
    # "open the garage" is not "open claude", even if the word list has nothing closer.
    if said.action and exact[0].said < CERTAIN_NAME_THRESHOLD:
        return None
    return exact[0]


def _is_sure(fits: list[_Fit], known: _Request, said: _Request) -> bool:
    """True if the best command may run without asking."""
    best = fits[0]
    is_short = len(sound_code(best.target)) <= SHORT_CODE
    if best.score < RUN_THRESHOLD or best.said < (SHORT_SAID_THRESHOLD if is_short else SAID_THRESHOLD):
        return False
    if len(fits) > 1 and best.score - fits[1].score < CLEAR_LEAD:
        return False
    # A name that is missing from the word list leaves a gap: "open [?] crm" looks like
    # "open crm". The second reading still hears it and then fits the other command better.
    if any(fit.said >= best.said + CLEAR_LEAD for fit in fits[1:]):
        return False
    if _is_contradicted(best, known, said):
        return False
    return said.action is not None or best.said >= SAID_ALONE


def _learned_command(known: str, said: str, commands: list[dict], learned: dict[str, list[str]]) -> dict | None:
    """The command the user taught this sentence for, if any.

    Finding the phrase with the word list is not enough: "email my app" also contains "my app".
    """
    for command in commands:
        for phrase in learned.get(command["name"], ()):
            needed = LEARNED_KNOWN_THRESHOLD if phrase == known else LEARNED_THRESHOLD
            if phrase == said or sounds_like(said, phrase) >= needed:
                return command
    return None


def _corrected(best: _Fit, known: _Request, said: _Request, actions: frozenset[str]) -> str:
    """The request with the right name in it: "open over" is shown as "Open Nova"."""
    name = best.command["name"]
    if name.lower().split()[0] in actions:
        return name  # "Stop everything" needs no other action word
    heard = [request.action for request in (known, said) if request.action]
    return f"{(heard or [best.action])[0].capitalize()} {name}"


def understand(known: str, said: str, commands: list[dict], learned: dict[str, list[str]] | None = None,
               is_certain: bool = False) -> Understood:
    """Compare both readings with every command and decide: run, suggest or give up.

    is_certain means that the word list had no doubt about the words that matter in the known reading.
    """
    known, wording = normalize(known), plain_words(said)
    sentence = said.strip() or known

    def understood(status: str, **details) -> Understood:
        return Understood(sentence, wording, MatchResult(status, **details), is_certain)

    known_words, said_words = _without_hesitation(known.split()), wording.split()
    is_negated = [not NEGATIONS.isdisjoint(words) for words in (known_words, said_words)]
    if not commands or all(is_negated) or not (known or wording):
        return understood("unknown")

    taught = None if any(is_negated) else _learned_command(known, wording, commands, learned or {})
    if taught:
        return understood("run", command=taught, score=100.0)

    actions = STOP_WORDS | {"switch"} | {normalize(phrase).split()[0] for command in commands for phrase in command["phrases"]}
    known_request, said_request = _split_request(known_words, actions), _split_request(said_words, actions)
    fits = sorted((_fit(command, known_request, said_request, actions) for command in commands),
                  key=lambda fit: fit.score, reverse=True)
    if is_certain and not any(is_negated) and sounds_like(known, wording) >= CERTAIN_THRESHOLD:
        exact = _exact_fit(fits, known_request, said_request)
        if exact:
            sentence = _corrected(exact, known_request, said_request, actions)
            return understood("run", command=exact.command, score=100.0)

    best = fits[0]
    if not any(is_negated) and _is_sure(fits, known_request, said_request):
        sentence = _corrected(best, known_request, said_request, actions)
        return understood("run", command=best.command, score=best.score)

    if best.score >= SUGGEST_THRESHOLD:
        close = [fit.command for fit in fits[:MAX_SUGGESTIONS] if fit.score >= SUGGEST_THRESHOLD]
        return understood("suggest", command=best.command, score=best.score, suggestions=close)
    if any(is_negated) or any(request.action and _wants_stop(request.action)
                              for request in (known_request, said_request)):
        return understood("unknown", score=best.score)
    return understood("unknown", score=best.score,
                      suggestions=opening_commands([fit.command for fit in fits])[:MAX_CHOICES])
