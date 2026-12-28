"""Greetings, "how are you?" and goodbyes: what makes a conversation out of single commands.

Every answer is written here. Nothing is made up by a language model, so the
assistant stays offline and never says anything unexpected.
"""

import re
from datetime import datetime

NAME = "Ashwin"

HELLO = "hello"
HOW_ARE_YOU = "how are you"
WHO_ARE_YOU = "who are you"
WHAT_CAN_YOU_DO = "what can you do"
ARE_YOU_THERE = "are you there"

SMALL_TALK = {
    HELLO: ("hello", "hi", "hey", "good morning", "good afternoon", "good evening"),
    HOW_ARE_YOU: ("how are you", "how are you doing", "how are you today", "how is it going"),
    WHO_ARE_YOU: ("who are you", "what is your name", "what's your name"),
    WHAT_CAN_YOU_DO: ("what can you do", "what can i say"),
    ARE_YOU_THERE: ("are you there", "can you hear me"),
}

THANKS = ("thank you", "thanks")
GOODBYE_PHRASES = (*THANKS, "bye", "bye bye", "goodbye", "good night", "exit", "quit", "that's all", "that is all",
                   "see you", "see you later", "see you soon", "see you tomorrow", "go to sleep", "you can go",
                   "close", "close it", "you can close", "we are done", "i am done", "i'm done")
# What may stand around a goodbye without changing it: "okay, thank you so much for today".
GOODBYE_EXTRAS = ("for the day", "for today", "for your help", "for now", "so much", "very much", "okay", "ok", "no",
                  "and", "so", "then", "now", "please", "ash", NAME.lower())
# What the word list should expect. "Good morning" and "what can you do" are missing on purpose: with them
# "claude" was heard as "good", and "uh, can you" as "what can you". The second reading finds them alone.
LISTEN_FOR = frozenset({"thank you", "thanks", "thank you for the day", "thank you for today", "okay thank you", "bye",
                        "that's all", "see you later", "close it", "exit", "quit"})

GOOD, BAD = "good", "bad"
MOOD_WORDS = {
    GOOD: frozenset({"good", "great", "fine", "well", "happy", "nice", "awesome", "amazing", "excellent", "perfect",
                     "fantastic", "better"}),
    BAD: frozenset({"bad", "tired", "sad", "sick", "stressed", "sleepy", "exhausted", "worried", "terrible", "ill",
                    "low", "bored"}),
}
# What to listen for while "how are you?" is open.
MOOD_PHRASES = ("good", "very good", "i am good", "i'm good", "fine", "i am fine", "i'm fine", "great", "feeling great",
                "feeling good", "i am happy", "not bad", "not good", "not so good", "not great", "bad", "tired",
                "a bit tired", "i am tired", "i'm tired", "a little tired", "sad", "sick", "stressed", "okay", "so so")
MOOD_ANSWERS = {
    GOOD: "Glad to hear that! What should we start with?",
    BAD: "I'm sorry to hear that. Take it slowly today. What can I do for you?",
    None: "Thanks for telling me. What can I do for you?",
}


def _any_of(phrases: tuple[str, ...]) -> str:
    """A search pattern for any of the phrases, the longest first."""
    return "|".join(re.escape(phrase) for phrase in sorted(phrases, key=len, reverse=True))


_GOODBYE = re.compile(rf"(?:\b(?:{_any_of(GOODBYE_EXTRAS)})\b ?)*\b(?:{_any_of(GOODBYE_PHRASES)})\b"
                      rf"(?: ?\b(?:{_any_of(GOODBYE_PHRASES + GOODBYE_EXTRAS)})\b)*")


def is_goodbye(text: str) -> bool:
    """True if the text says goodbye and nothing else: "thank you, open my app" is a request."""
    return _GOODBYE.fullmatch(text) is not None


def _day_part(now: datetime) -> str:
    return "morning" if 4 <= now.hour < 12 else "afternoon" if 12 <= now.hour < 17 else "evening"


def goodbye(text: str, now: datetime) -> str:
    """The answer to a goodbye."""
    if "good night" in text:
        return f"Good night, {NAME}."
    if not any(thanks in text for thanks in THANKS):
        return f"See you later, {NAME}!"
    if re.search(r"\b(?:day|today)\b", text) and _day_part(now) == "evening":
        return f"You're welcome, {NAME}. Have a nice evening!"
    return f"You're welcome, {NAME}. See you later!"


def hello(now: datetime) -> str:
    return f"Good {_day_part(now)}, {NAME}."


def kind_of(text: str) -> str | None:
    """Which kind of small talk this is, or None."""
    text = re.sub(r"^(?:hey|okay|ok) (?=.)|(?<=.) (?:ash|today)$", "", text)
    return next((kind for kind, phrases in SMALL_TALK.items() if text in phrases), None)


def read_mood(text: str) -> str | None:
    """GOOD, BAD, or None if the text does not say how the user feels."""
    words = text.replace("n't", " not").split()
    moods = set()
    for position, word in enumerate(words):
        is_negated = "not" in words[max(0, position - 3):position]
        for mood, opposite in ((GOOD, BAD), (BAD, GOOD)):
            if word in MOOD_WORDS[mood]:
                moods.add(opposite if is_negated else mood)
    # "Good, but tired" deserves a kind answer rather than a cheerful one.
    return BAD if BAD in moods else GOOD if moods else None
