"""Entry point: takes spoken or typed commands in the terminal and runs the matching action."""

import sys

from assistant.actions import ActionError, run_action
from assistant.config import ConfigError, load_commands
from assistant.matcher import match
from assistant.speech_in import SpeechInError, build_grammar, listen
from assistant.speech_out import speak

EXIT_WORDS = {"exit", "quit", "bye"}
CONTROL_WORDS = (*EXIT_WORDS, "help")


def say(text: str, spoken: str | None = None) -> None:
    """Print the text and say it out loud (optionally a shorter spoken version)."""
    print(text)
    speak(spoken or text)


def execute(command: dict) -> None:
    """Run one command and report the result."""
    say(f"Opening {command['name']}...")
    try:
        run_action(command["action"], command["target"])
    except ActionError as exc:
        say(f"Sorry, I couldn't open {command['name']}. ({exc})", f"Sorry, I couldn't open {command['name']}")


def choose_suggestion(suggestions: list[dict]) -> dict | None:
    """Show numbered suggestions and return the one picked, or None to cancel."""
    say("Did you mean:", "Did you mean one of these?")
    for number, command in enumerate(suggestions, start=1):
        print(f"  {number}. {command['name']}")
    try:
        answer = input("Pick a number (Enter to cancel): ").strip()
    except (EOFError, KeyboardInterrupt):
        # Ctrl+C here only cancels the suggestion; the main prompt keeps running.
        print()
        return None

    if answer.isdigit() and 1 <= int(answer) <= len(suggestions):
        return suggestions[int(answer) - 1]
    return None


def hear_command(grammar: list[str]) -> str:
    """Listen for one spoken command; return "" if nothing usable was heard."""
    print("Listening... (speak now)")
    try:
        text = listen(grammar)
    except SpeechInError as exc:
        print(f"Can't listen: {exc}. You can still type commands.")
        return ""
    except KeyboardInterrupt:
        # Ctrl+C while listening only cancels this recording.
        print()
        return ""

    if not text:
        say("I didn't hear anything.", "I didn't catch that")
        return ""
    print(f"You said: {text}")
    return text


def show_help(commands: list[dict]) -> None:
    """List every command with an example phrase."""
    print("I can:")
    for command in commands:
        print(f"  {command['name']:20} e.g. \"{command['phrases'][0]}\"")


def main() -> int:
    try:
        commands = load_commands()
    except ConfigError as exc:
        print(f"Can't start: {exc}")
        return 1

    grammar = build_grammar(commands, CONTROL_WORDS)

    say("Welcome Ashwin, how may I help you?")
    print("(press Enter to speak, or type a command; 'help' lists commands, 'exit' quits)")

    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            # Ctrl+C / Ctrl+Z ends the session quietly instead of showing a traceback.
            print()
            break

        if not text:
            text = hear_command(grammar)
            if not text:
                continue
        if text.lower() in EXIT_WORDS:
            break
        if text.lower() == "help":
            show_help(commands)
            continue

        result = match(text, commands)
        if result.status == "run":
            execute(result.command)
        elif result.status == "suggest":
            picked = choose_suggestion(result.suggestions)
            if picked:
                execute(picked)
        else:
            say("Sorry, I didn't get that. Type 'help' to see what I can do.", "Sorry, I didn't get that")

    say("Bye!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
