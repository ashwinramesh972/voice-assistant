"""Loads the command list from config/commands.json."""

import json
from pathlib import Path

COMMANDS_FILE = Path(__file__).resolve().parent.parent / "config" / "commands.json"
REQUIRED_KEYS = ("name", "phrases", "action", "target")
PRESS_KEYS = {"program", "button"}
SERVICE_KEYS = {"name": str, "port": int, "folder": str}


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
        if not all(phrase.strip() for phrase in command["phrases"]):
            raise ConfigError(f"Command '{command['name']}' has an empty phrase")
        for service in command.get("services", []):
            if not all(isinstance(service.get(key), kind) for key, kind in SERVICE_KEYS.items()):
                raise ConfigError(f"Command '{command['name']}' has a service without a name, "
                                  f"a port number or a folder")
        press = command.get("press")
        if press is not None and not (isinstance(press, dict) and set(press) == PRESS_KEYS
                                      and all(isinstance(value, str) for value in press.values())):
            raise ConfigError(f"Command '{command['name']}' needs a program and a button in \"press\"")

    return commands
