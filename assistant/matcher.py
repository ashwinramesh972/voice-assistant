"""Finds the command whose phrases are closest to what the user typed or said."""

from dataclasses import dataclass, field

from rapidfuzz import fuzz

RUN_THRESHOLD = 80      # at or above: confident enough to run the command
SUGGEST_THRESHOLD = 50  # at or above: ask "did you mean ...?"
TIE_MARGIN = 5          # if the top two are this close, ask instead of guessing
MAX_SUGGESTIONS = 3


@dataclass
class MatchResult:
    """What the matcher decided for one input."""

    status: str                 # "run", "suggest" or "unknown"
    command: dict | None = None  # the best command, if any
    score: float = 0.0           # similarity of the best command, 0-100
    suggestions: list[dict] = field(default_factory=list)


def normalize(text: str) -> str:
    """Lowercase and collapse extra spaces, so "  Open   MY APP " equals "open my app"."""
    return " ".join(text.lower().split())


def score_command(text: str, command: dict) -> float:
    """Score one command by its closest phrase.

    token_sort_ratio ignores word order ("app open" == "open app") but,
    unlike token_set_ratio, does not give 100 to a phrase that merely contains
    the input ("open" would otherwise match every command perfectly).
    """
    return max(fuzz.token_sort_ratio(text, normalize(phrase)) for phrase in command["phrases"])


def match(text: str, commands: list[dict]) -> MatchResult:
    """Decide whether to run a command, suggest some, or give up."""
    text = normalize(text)
    if not text or not commands:
        return MatchResult(status="unknown")

    ranked = sorted(
        ((score_command(text, command), command) for command in commands),
        key=lambda pair: pair[0],
        reverse=True,
    )
    best_score, best_command = ranked[0]
    runner_up_score = ranked[1][0] if len(ranked) > 1 else 0.0
    suggestions = [command for _, command in ranked[:MAX_SUGGESTIONS]]

    is_clear_winner = best_score - runner_up_score > TIE_MARGIN
    if best_score >= RUN_THRESHOLD and is_clear_winner:
        return MatchResult(status="run", command=best_command, score=best_score)

    if best_score >= SUGGEST_THRESHOLD:
        return MatchResult(status="suggest", command=best_command, score=best_score, suggestions=suggestions)

    return MatchResult(status="unknown", score=best_score, suggestions=suggestions)
