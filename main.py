"""Entry point: starts the bar in the background, or the terminal version with --terminal."""

import argparse
import sys

from assistant.config import ConfigError, load_commands
from assistant.memory import Memory


def show_start_error(message: str, in_terminal: bool) -> None:
    """Report an error that stops the assistant from starting."""
    if in_terminal:
        print(message)
        return
    # The Desktop shortcut starts without a console, so print() would be invisible.
    from tkinter import Tk, messagebox
    root = Tk()
    root.withdraw()
    messagebox.showerror("Voice Assistant", message)
    root.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description="Voice assistant that opens projects, apps and websites.")
    parser.add_argument("--terminal", action="store_true", help="run in the terminal instead of the background")
    parser.add_argument("--quiet", action="store_true", help="start without a greeting (used when Windows starts)")
    args = parser.parse_args()

    try:
        commands = load_commands()
        memory = Memory.load()
    except ConfigError as exc:
        show_start_error(f"Can't start: {exc}", args.terminal)
        return 1

    # Imported here so each version only loads what it needs.
    if args.terminal:
        from assistant.terminal import run_terminal
        run_terminal(commands, memory)
        return 0

    from assistant.tray import activate_running_assistant
    if activate_running_assistant():
        return 0  # a second start only opens the bar of the first one
    from assistant.bar import run_bar
    run_bar(commands, memory, greet=not args.quiet)
    return 0


if __name__ == "__main__":
    sys.exit(main())
