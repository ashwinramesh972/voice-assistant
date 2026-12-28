"""Tests for comparing words by sound."""

import pytest

from assistant.sound import sound_code, sounds_like


@pytest.mark.parametrize("name, heard_as", [
    ("crm", "serum"), ("c r m", "crm"), ("nova", "over"), ("claude", "cloud"), ("claude", "clawed"),
    ("h r", "aych are"), ("sales crm", "sails see our em"), ("notion", "nation"),
])
def test_words_that_sound_alike(name, heard_as):
    assert sounds_like(name, heard_as) >= 75


@pytest.mark.parametrize("name, other", [
    ("crm", "music"), ("nova", "calculator"), ("sales crm", "support desk"), ("claude", "window"),
])
def test_words_that_do_not_sound_alike(name, other):
    assert sounds_like(name, other) < 60


def test_words_split_in_another_place_are_the_same():
    assert sound_code("news paper") == sound_code("newspaper")


@pytest.mark.parametrize("text", ["", "123", "?!"])
def test_text_without_letters_sounds_like_nothing(text):
    assert sounds_like(text, "my app") == 0
    assert sounds_like("my app", text) == 0
