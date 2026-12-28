"""The terminal version of the assistant: type a command, or press Enter to speak."""

from assistant.conversation import Conversation, Reply
from assistant.memory import Memory
from assistant.speech_in import SpeechInError, build_grammar, is_request, listen, transcribe
from assistant.speech_out import speak


def show(reply: Reply) -> None:
    """Print a reply with its numbered choices, and say it out loud."""
    print(reply.text)
    for number, command in enumerate(reply.choices, start=1):
        print(f"  {number}. {command['name']}")
    if reply.choices:
        print("(type or say a number, or 'cancel')")
    if reply.needs_confirm:
        print("(yes / no)")
    problem = speak(reply.speech)
    if problem:
        print(f"({problem})")
    next_reply = reply.after() if reply.after else None
    if next_reply:
        show(next_reply)


def hear(conversation: Conversation) -> Reply | None:
    """Listen for one spoken input and answer it; None if nothing usable was heard."""
    print("Listening... (speak now)")
    try:
        heard = listen(build_grammar(conversation.commands, conversation.extra_phrases))
        said = transcribe(heard.audio)
    except SpeechInError as exc:
        print(f"Can't listen: {exc}. You can still type commands.")
        return None
    except KeyboardInterrupt:
        # Ctrl+C while listening only cancels this recording.
        print()
        return None

    if heard.is_call:
        return conversation.called()
    if not is_request(heard.text, said) and not conversation.is_answered_by(said):
        show(Reply("I didn't hear anything.", "I didn't catch that"))
        return None
    spoken = conversation.understand(heard.text, said, heard.is_certain)
    print(f"You said: {spoken.text}")
    return conversation.handle_speech(heard.text, spoken)


def run_terminal(commands: list[dict], memory: Memory | None = None) -> None:
    """Read, answer and repeat until the user exits."""
    conversation = Conversation(commands, memory)
    # Printed only: this arrives on another thread, while the main one may be speaking.
    conversation.projects.report = lambda text: print(f"\n{text}\n> ", end="", flush=True)

    show(conversation.greet())
    print("(press Enter to speak, or type a command; 'help' lists commands, 'exit' quits)")

    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt) as exc:
            print()
            if isinstance(exc, KeyboardInterrupt) and conversation.is_waiting:
                # Ctrl+C at a question only cancels the question.
                show(conversation.cancel())
                continue
            # Ctrl+C / Ctrl+Z ends the session quietly instead of showing a traceback.
            show(Reply("Bye!"))
            return

        if text:
            reply = conversation.handle(text)
        else:
            reply = hear(conversation)
            if reply is None:
                continue
        show(reply)
        if reply.is_exit:
            return
