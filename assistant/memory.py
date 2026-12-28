"""What the assistant remembers between two starts, such as the wake word switch and learned phrases."""

import json
import os
from pathlib import Path

from assistant.config import ConfigError

MEMORY_FILE = Path(__file__).resolve().parent.parent / "config" / "memory.json"


class Memory:
    """Saved in config/memory.json, which can also be edited by hand."""

    def __init__(self, path: Path | None = None, wake_word: bool = True,
                 phrases: dict[str, list[str]] | None = None, greeted_on: str = ""):
        self._path = path  # None: remember only until the assistant is closed
        self.wake_word = wake_word
        self.phrases = phrases or {}  # command name -> phrases taught by the user
        self.greeted_on = greeted_on  # the last day the user was asked how they feel, e.g. "2026-01-31"

    @classmethod
    def load(cls, path: Path = MEMORY_FILE) -> "Memory":
        """Read the file; a missing file means nothing has been remembered yet."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(path, bool(data.get("wake_word", True)), dict(data.get("phrases", {})),
                       str(data.get("greeted_on", "")))
        except FileNotFoundError:
            return cls(path)
        except (ValueError, AttributeError, TypeError) as exc:
            # Starting with an empty memory would overwrite the file at the next change.
            raise ConfigError(f"{path.name} is damaged: {exc}. Fix it, or delete it to start fresh.") from exc

    def set_wake_word(self, is_on: bool) -> None:
        self.wake_word = is_on
        self._save()

    def set_greeted_on(self, day: str) -> None:
        self.greeted_on = day
        self._save()

    def learn(self, name: str, phrase: str) -> None:
        """Remember that this phrase means the named command, and no other one."""
        for phrases in self.phrases.values():
            if phrase in phrases:
                phrases.remove(phrase)
        self.phrases.setdefault(name, []).append(phrase)
        self._save()

    def _save(self) -> None:
        if self._path is None:
            return
        # Written to a second file first: a crash halfway must not damage the real one.
        draft = self._path.with_suffix(".tmp")
        content = {"wake_word": self.wake_word, "greeted_on": self.greeted_on, "phrases": self.phrases}
        draft.write_text(json.dumps(content, indent=2), encoding="utf-8")
        os.replace(draft, self._path)
