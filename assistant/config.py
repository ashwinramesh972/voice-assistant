"""Loads the command list from config/commands.json."""

import json
from pathlib import Path

COMMANDS_FILE = Path(__file__).resolve().parent.parent / "config" / "commands.json"
REQUIRED_KEYS = ("name", "phrases", "action", "target")


class ConfigError(Exception):
    """Raised when the commands file is missing or badly formed."""


def load_commands(path: Path = COMMANDS_FILE) -> list[dict]:
    """Read and check the commands file, returning a list of command dicts."""
    try:
        with open(path, encoding="utf-8") as file:
            commands = json.load(file)
    except FileNotFoundError as exc:
        raise ConfigError(
            f"Commands file not found: {path}. "
            f"Copy config/commands.example.json to config/commands.json and edit it."
        ) from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid JSON: {exc}") from exc

    # Check every entry up front, so a typo in the file shows up at startup
    # instead of when that one command is used.
    for number, command in enumerate(commands, start=1):
        missing = [key for key in REQUIRED_KEYS if key not in command]
        if missing:
            raise ConfigError(f"Command #{number} is missing: {', '.join(missing)}")
        if not command["phrases"]:
            raise ConfigError(f"Command '{command['name']}' has no phrases")

    return commands
