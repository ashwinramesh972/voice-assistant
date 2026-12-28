"""Finds the command whose phrases are closest to what the user typed."""

from dataclasses import dataclass, field

from rapidfuzz import fuzz

RUN_THRESHOLD = 80      # at or above: confident enough to run the command
SUGGEST_THRESHOLD = 50  # at or above: ask "did you mean ...?"
TIE_MARGIN = 5          # if the top two are this close, ask instead of guessing
MAX_SUGGESTIONS = 3
MAX_CHOICES = 9         # the longest list to pick from when nothing comes close
ACTION_WORD_THRESHOLD = 75  # "opn" still counts as "open" (86), but "stop" is not "start" (67)

# "stop my app" and "open my app" are almost the same letters, so the score alone
# cannot tell them apart. These words are compared separately.
STOP_WORDS = frozenset({"stop", "close", "kill", "quit", "exit"})
NEGATIONS = frozenset({"don't", "dont", "not", "never"})


@dataclass
class MatchResult:
    """What the matcher decided for one input."""

    status: str                  # "run", "suggest" or "unknown"
    command: dict | None = None  # the best command, if any
    score: float = 0.0           # similarity of the best command, 0-100
    suggestions: list[dict] = field(default_factory=list)


def normalize(text: str) -> str:
    """Lowercase and collapse extra spaces, so "  Open   MY APP " equals "open my app"."""
    return " ".join(text.lower().split())


def _wants_stop(text: str) -> bool:
    """True if the text asks to stop something rather than open it."""
    return not STOP_WORDS.isdisjoint(text.split())


def _has_action_word(text: str, command: dict) -> bool:
    """True if the text contains one of the command's own first words ("open", "start" ...).

    Compared loosely, so a typo in the action word still counts.
    """
    action_words = {normalize(phrase).split()[0] for phrase in command["phrases"]}
    return any(fuzz.ratio(word, action) >= ACTION_WORD_THRESHOLD
               for word in text.split() for action in action_words)


def score_command(text: str, command: dict) -> float:
    """Score one command by its closest phrase.

    token_sort_ratio ignores word order ("app open" == "open app") but,
    unlike token_set_ratio, does not give 100 to a phrase that merely contains
    the input ("open" would otherwise match every command perfectly).

    Phrases with the opposite meaning (stop vs open) are left out; a command
    with no phrase left scores 0.
    """
    phrases = [normalize(phrase) for phrase in command["phrases"]]
    same_meaning = [phrase for phrase in phrases if _wants_stop(phrase) == _wants_stop(text)]
    return max((fuzz.token_sort_ratio(text, phrase) for phrase in same_meaning), default=0.0)


def opening_commands(commands: list[dict]) -> list[dict]:
    """The commands that open something. Stop commands are never guessed from a stray sentence."""
    return [command for command in commands
            if any(not _wants_stop(normalize(phrase)) for phrase in command["phrases"])]


def match(text: str, commands: list[dict], learned: dict[str, list[str]] | None = None) -> MatchResult:
    """Decide whether to run a command, suggest some, or give up.

    learned holds the user's own phrases by command name. They were confirmed by the
    user, so they run without any scoring, but only when they match word for word.
    """
    text = normalize(text)
    if not text or not commands:
        return MatchResult(status="unknown")
    if not NEGATIONS.isdisjoint(text.split()):
        # "don't open my app" must never open it, however well the rest matches.
        return MatchResult(status="unknown")

    for command in commands:
        if learned and text in learned.get(command["name"], ()):
            return MatchResult(status="run", command=command, score=100.0)

    ranked = sorted(
        ((score_command(text, command), command) for command in commands),
        key=lambda pair: pair[0],
        reverse=True,
    )
    best_score, best_command = ranked[0]
    runner_up_score = ranked[1][0] if len(ranked) > 1 else 0.0
    suggestions = [command for score, command in ranked[:MAX_SUGGESTIONS] if score > 0]

    # "delete my app" contains "my app". Without an action word that the command knows,
    # ask instead of assuming "open".
    is_clear_winner = best_score - runner_up_score > TIE_MARGIN
    if best_score >= RUN_THRESHOLD and is_clear_winner and _has_action_word(text, best_command):
        return MatchResult(status="run", command=best_command, score=best_score)

    # There is no way to stop a single project, so any "stop ..." offers the stop
    # commands (the only ones scored above 0), even when the wording is far off.
    can_offer_stop = _wants_stop(text) and best_score > 0
    if best_score >= SUGGEST_THRESHOLD or can_offer_stop:
        return MatchResult(status="suggest", command=best_command, score=best_score, suggestions=suggestions)

    if _wants_stop(text):
        return MatchResult(status="unknown")
    # Nothing comes close: list everything that opens something, so the user can
    # show which one was meant.
    choices = opening_commands([command for _, command in ranked])
    return MatchResult(status="unknown", score=best_score, suggestions=choices[:MAX_CHOICES])
