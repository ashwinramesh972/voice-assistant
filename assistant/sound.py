"""Compares words by how they sound instead of how they are spelled.

A speech recogniser writes a name it has never seen as ordinary words that sound
the same: "open nova" arrives as "open over" and "CRM" as "serum". The letters differ,
the sounds hardly do.
"""

import re

from rapidfuzz import fuzz

# How a letter is said on its own, for abbreviations such as "crm" or "h r".
LETTER_NAMES = {
    "a": "ay", "b": "bee", "c": "see", "d": "dee", "e": "ee", "f": "ef", "g": "jee", "h": "aych", "i": "ai",
    "j": "jay", "k": "kay", "l": "el", "m": "em", "n": "en", "o": "oh", "p": "pee", "q": "kyoo", "r": "ar",
    "s": "ess", "t": "tee", "u": "yoo", "v": "vee", "w": "dubelyoo", "x": "eks", "y": "wai", "z": "zee",
}
# Spellings that stand for another sound, in the order they are replaced.
SPELLINGS = (("tch", "ch"), ("ph", "f"), ("gh", ""), ("ck", "k"), ("qu", "kw"), ("x", "ks"), ("ce", "se"),
             ("ci", "si"), ("cy", "si"), ("ch", "s"), ("sh", "s"), ("th", "t"))
# Letters that accents and recognisers mix up share one symbol. "h" is often not heard at all.
SOUND_GROUPS = {"a": "A", "e": "A", "i": "A", "o": "A", "u": "A", "b": "P", "p": "P", "d": "T", "t": "T",
                "c": "K", "g": "K", "k": "K", "q": "K", "f": "F", "v": "F", "j": "S", "s": "S", "z": "S",
                "m": "N", "n": "N", "l": "L", "r": "R", "w": "W"}


def _word_code(word: str) -> str:
    if len(word) == 1 or not re.search("[aeiouy]", word):
        word = "".join(LETTER_NAMES.get(letter, "") for letter in word)
    word = re.sub(r"(?<=[a-z]{2}[^aeiouy])e$", "", word)  # not heard at the end: "code", "drive"
    for spelling, sound in SPELLINGS:
        word = word.replace(spelling, sound)
    # "y" starts "young" with a sound of its own, but is a vowel in "any".
    return "".join("Y" if letter == "y" and position == 0 else "A" if letter == "y" else SOUND_GROUPS.get(letter, "")
                   for position, letter in enumerate(word))


def sound_code(text: str) -> str:
    """Write a text as a rough code of its sounds; texts that sound alike get similar codes.

    Spaces are left out, because recognisers also split words in the wrong place.
    """
    code = "".join(_word_code(word) for word in text.lower().split())
    return re.sub(r"(.)\1+", r"\1", code)


def sounds_like(text: str, other: str) -> float:
    """How similar two texts sound, from 0 to 100."""
    code, other_code = sound_code(text), sound_code(other)
    return fuzz.ratio(code, other_code) if code and other_code else 0.0
