"""Checks how well the assistant understands your voice. It opens nothing.

Run in a terminal:  python -m assistant.voice_check
Only the wake phrase:  python -m assistant.voice_check --call

It shows one sentence after the other, you say it, and it shows what was understood.
The recordings are kept in the recordings/ folder on this computer, so that other speech
models or settings can be compared with the same voice. Delete the folder at any time.
"""

import json
import sys
import wave
from pathlib import Path

from assistant import speech_in
from assistant.config import ConfigError, load_commands
from assistant.conversation import Conversation
from assistant.memory import Memory

RECORDINGS_DIR = Path(__file__).resolve().parent.parent / "recordings"

STATUS = "What's running"  # stands for the questions that no command answers
NOTHING = "nothing"        # expected for sentences that must not open anything
STATUS_SENTENCES = ("which project is running", "what's running")
OTHER_SENTENCES = ("call me back tomorrow", "what time is the meeting")
POLITE_SENTENCES = 4       # so many commands are also asked for in a whole, polite sentence
CALLS = ("hey ash", "hey ash", "hey ash", "ash", "okay ash", "hello ash")
CALL_SECONDS = 3


def sentences(commands: list[dict]) -> list[tuple[str, str]]:
    """What to say, and what the assistant should make of it."""
    lines = [(sentence, STATUS) for sentence in STATUS_SENTENCES]
    lines += [(command["phrases"][0], command["name"]) for command in commands]
    lines += [(f"can you {command['phrases'][0]} please", command["name"]) for command in commands[:POLITE_SENTENCES]]
    return lines + [(sentence, NOTHING) for sentence in OTHER_SENTENCES]


def understood_as(commands: list[dict], memory: Memory, heard: speech_in.Heard, said: str) -> tuple[str, bool]:
    """Which command would run, and whether the assistant would ask first."""
    started: list[str] = []
    # Without services and buttons nothing on the computer is looked at, stopped or pressed.
    plain = [{key: command[key] for key in ("name", "phrases", "action")} | {"target": command["name"]}
             for command in commands]
    conversation = Conversation(plain, Memory(phrases=memory.phrases), run=lambda _action, name: started.append(name))
    if not speech_in.is_request(heard.text, said):
        return NOTHING, False
    reply = conversation.handle_speech(heard.text, conversation.understand(heard.text, said, heard.is_certain))
    if started:
        return started[0], False
    if reply.choices:
        return reply.choices[0]["name"], True
    return (STATUS, False) if reply.text == conversation.projects.summary() else (NOTHING, False)


def save(title: str, audio: bytes) -> str:
    """Keep one recording; returns its file name."""
    name = f"{title}.wav"
    with wave.open(str(RECORDINGS_DIR / name), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(speech_in.SAMPLE_RATE)
        file.writeframes(audio)
    return name


def save_results(name: str, results: list[dict]) -> None:
    with open(RECORDINGS_DIR / name, "w", encoding="utf-8") as file:
        json.dump(results, file, indent=2, ensure_ascii=False)


def check_calls() -> None:
    """Find out whether the wake phrase is recognised."""
    print(f"Call the assistant the way you normally speak, each time within {CALL_SECONDS} seconds.\n")
    results = []
    for number, sentence in enumerate(CALLS, start=1):
        print(f"{number}. Say:  {sentence}")
        audio = speech_in.record(CALL_SECONDS)
        heard, is_awake = speech_in.words_near_call(audio)
        print(f"         {'awake' if is_awake else 'not recognised'}  (heard: {heard or 'nothing'})\n")
        results.append({"file": save(f"call-{number}", audio), "sentence": sentence, "heard": heard, "is_awake": is_awake})
    save_results("calls.json", results)
    print(f"awake: {sum(result['is_awake'] for result in results)} of {len(results)}")


def main(arguments: list[str]) -> int:
    try:
        commands, memory = load_commands(), Memory.load()
        print("Loading...")
        speech_in.prepare()
    except (ConfigError, speech_in.SpeechInError) as exc:
        print(f"Can't start: {exc}")
        return 1

    RECORDINGS_DIR.mkdir(exist_ok=True)
    if "--call" in arguments:
        try:
            check_calls()
        except (speech_in.SpeechInError, KeyboardInterrupt) as exc:
            print(f"Stopped. {exc}")
        return 0

    lines = sentences(commands)
    grammar = speech_in.build_grammar(commands, Conversation(commands, memory).extra_phrases)
    print(f"Say each sentence the way you normally speak. {len(lines)} sentences, nothing will be opened.")
    print(f"The recordings stay on this computer: {RECORDINGS_DIR}\n")

    results, counts = [], {"understood": 0, "asked, right one first": 0, "not understood": 0}
    try:
        for number, (sentence, expected) in enumerate(lines, start=1):
            print(f"{number:2}. Say:  {sentence}")
            heard = speech_in.listen(grammar)
            said = speech_in.transcribe(heard.audio)
            got, is_question = understood_as(commands, memory, heard, said)
            if expected == NOTHING:
                is_right = is_question or got == NOTHING
                outcome = "understood" if is_right else "not understood"
            elif got == expected:
                outcome = "asked, right one first" if is_question else "understood"
            else:
                outcome = "not understood"
            counts[outcome] += 1
            print(f"         {outcome}  (heard: {said or heard.text or 'nothing'})\n")
            results.append({"file": save(f"{number:02}", heard.audio), "sentence": sentence, "expected": expected,
                            "known": heard.text, "is_certain": heard.is_certain, "said": said, "got": got,
                            "outcome": outcome})
    except speech_in.SpeechInError as exc:
        print(f"Can't listen: {exc}")
    except KeyboardInterrupt:
        print("\nStopped.")

    save_results("results.json", results)
    print(", ".join(f"{outcome}: {count}" for outcome, count in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
