# Decisions

Each design decision: what was chosen, what was rejected, and why. Newest at the bottom.

> Examples use generic project names (My App, Sales CRM, Support CRM …) instead of my real ones. Scores quoted were measured with the original names.

---

## 001 — Use the existing `.bat` launchers instead of starting projects from Python

- **Date:** 2026-12-10
- **Chosen:** The assistant only runs the launchers in `Desktop\dev-launcher` (`my-app.bat`, `sales-crm.bat`, …).
- **Rejected:** Re-implementing project startup (Docker, venv, npm, VS Code) inside the assistant.
- **Why:** The launchers already work and handle the hard parts (starting Docker and waiting for MySQL, Windows Terminal tabs, skipping the shared auth service if it's running). The assistant stays small, and every project can still be started with a double-click when the assistant isn't running.

## 002 — Build a typed prototype before adding voice

- **Date:** 2026-12-10
- **Chosen:** First version takes typed commands; voice comes later.
- **Rejected:** Starting with microphone + speech-to-text.
- **Why:** Voice only turns speech into text — the real work is understanding the text and running the right thing. Typing makes that part fast to test (no talking to the mic each time) and needs only one small library (`rapidfuzz`).

## 003 — Understand commands by closest match against a phrase list

- **Date:** 2026-12-10
- **Chosen:** Each command in `commands.json` has several phrases; the input is compared with all of them (`rapidfuzz`) and the closest one wins. Unsure → "did you mean …?".
- **Rejected:** A fixed pattern like `open {project_name}` with exact words.
- **Why:** The basic idea is the same (what to do + which project), but closest-match also handles other wordings ("start my app", "launch my app") and typos ("opn my ap") without extra rules.

## 004 — Look up targets in a list, don't search the folder

- **Date:** 2026-12-10
- **Chosen:** The path to run comes from `commands.json`.
- **Rejected:** Searching `dev-launcher` for a file whose name matches the spoken word.
- **Why:** Allows nicknames ("crm" → `sales-crm.bat`), and helper scripts in the same folder (`common\tab.bat`, `fix-shortcuts.bat`) can never be run by accident.

## 005 — Open targets the same way a double-click does

- **Date:** 2026-12-10
- **Chosen:** `os.startfile(path)` for scripts and apps; `webbrowser.open(url)` for websites.
- **Rejected:** `subprocess.Popen` with `cmd /c`.
- **Why:** The launchers find their own folder with `%~dp0`, so they don't care which folder they're started from — a plain double-click equivalent is enough and is one line. `os.startfile` also opens Store apps like Claude desktop by app ID. (Windows only; Linux would need its own launcher.)

## 006 — New-project launchers are generated as real `.bat` files (planned, not built)

- **Date:** 2026-12-10
- **Chosen:** "Create a new project startup" generates `<project>.bat` in `dev-launcher` from a template and adds its command automatically.
- **Rejected:** The assistant storing project settings and starting projects itself, with no file.
- **Why:** A real file keeps the one-click workflow: when something needs to be done quickly, or the assistant isn't running, the `.bat` can simply be double-clicked.

## 007 — Score with `rapidfuzz` `token_sort_ratio`

- **Date:** 2026-12-10
- **Chosen:** `fuzz.token_sort_ratio` — a command's score is its best phrase's score.
- **Rejected:** `token_set_ratio`, `WRatio`, plain `ratio`.
- **Why:** Picked by testing all four on the real commands with 12 sample inputs:
  - `token_set_ratio` gives 100 whenever one text contains the other, so "open crm" scored 100 for *both* CRMs, "open claude" 100 for *both* Claude commands, and "open" 100 for everything — unusable.
  - `WRatio` is too generous: "open the moon" scored 85.5, which is above the run threshold.
  - `ratio` and `token_sort_ratio` gave almost the same scores, but `token_sort_ratio` also ignores word order ("app open" = "open app") and left a bigger gap to the second-best command (e.g. a two-typo input: 82 vs 63 instead of 82 vs 75).

## 008 — Thresholds: run ≥ 80, suggest 50–79, otherwise unknown; never guess on a near-tie

- **Date:** 2026-12-10
- **Chosen:** Score ≥ 80 *and* more than 5 points ahead of the runner-up → run. Score ≥ 50 → suggest the top 3. Below 50 → "didn't get that" (top 3 still returned so the UI can offer them). Values are constants at the top of `matcher.py`.
- **Rejected:** Always running the best match.
- **Why:** Running the wrong project is worse than asking once. The tie rule stops similar commands (Sales CRM vs Support CRM) from being picked by luck.
- **Known weakness (to tune later):** every phrase starts with "open", so that shared word lifts every score. "open the moon" gets 62 and shows suggestions instead of "didn't get that", and a project name said on its own (61) only suggests that project instead of running it.

## 009 — Ctrl+C at the suggestion prompt cancels the suggestion, not the program

- **Date:** 2026-12-10
- **Chosen:** Catch `KeyboardInterrupt` / `EOFError` inside `choose_suggestion()` and return `None` (cancel), going back to the `> ` prompt.
- **Rejected:** Letting it travel up to `main()` so Ctrl+C quits the whole program.
- **Why:** At the suggestion prompt, Ctrl+C most likely means "not what I wanted" — cancelling that one choice keeps the assistant running for the next command. Found as BUG-001.

## 010 — Speak with pyttsx3, one fresh engine per sentence, and never let speech break the app

- **Date:** 2026-12-10
- **Chosen:** `pyttsx3` with the built-in Windows voices (David, Zira, Hazel), speed 175 words/min, voice set by `VOICE_NAME` in `speech_out.py`. A new engine for each sentence. If speech fails, it is turned off and the assistant keeps working (every message is also printed).
- **Rejected:** Piper (natural neural voice, but a ~60 MB model and another library — can be swapped in later behind the same `speak()` function); calling Windows SAPI directly through `pywin32` (Windows-only); one reused engine (see BUG-002).
- **Why:** Free, offline and already on the PC, so the MVP gets a voice with one small library. Creating an engine per sentence costs a fraction of a second but is the only way that reliably speaks every sentence. Speaking blocks the program for ~2 s per sentence; that's fine in the terminal and moves to a background thread when the microphone and window arrive.

## 011 — Listen with Vosk: offline, limited to the command words, push-to-talk with Enter

- **Date:** 2026-12-14
- **Chosen:** Vosk with `vosk-model-small-en-us-0.15` (~40 MB), recording 16 kHz mono from the microphone with `sounddevice`. The recogniser is given a grammar: every word used in the command phrases, plus `exit`/`quit`/`bye`/`help`, plus `[unk]` for anything else. Press Enter on an empty line to speak; listening stops when Vosk detects the end of a sentence (a short silence) or after 8 seconds. `[unk]` words are dropped from the heard text.
- **Rejected:** `faster-whisper` (better at free speech, but heavier on this i3 laptop with no GPU, and free speech isn't needed for a command list); always-listening / wake word (later phase); no grammar (more mistakes on short commands).
- **Why:** A fixed command list is exactly what grammar-limited Vosk is good at: fast, offline, accurate. `[unk]` keeps unexpected speech from being forced into a command word. Tested with generated speech: "please open sales crm" → "open sales crm", "what is the weather today" → nothing.
- **Found while testing:** the model doesn't know made-up abbreviations used as project names (Vosk logs "Ignoring word missing in vocabulary"), but it knows single letters. So spoken-letter phrases were added to `commands.json` (e.g. "open c m s" next to "open cms"). Typed commands still use the short form.

## 012 — v1 is a voice assistant in the terminal; the window moves to v1.1

- **Date:** 2026-12-14
- **Chosen:** v1 = voice + typed commands in the terminal, spoken replies, a Desktop shortcut, pushed to GitHub.
- **Rejected:** Building the tkinter window with suggestion buttons in the same day.
- **Why:** The window needs threading (so it doesn't freeze while listening or speaking) — a topic worth learning properly rather than rushing. A working terminal voice assistant is a complete, usable v1.

## 013 — Compare "stop" and "don't" separately from the score, and never run without an action word

- **Date:** 2026-12-27
- **Chosen:** Three rules on top of the fuzzy score: (1) a phrase only counts if it and the input agree on stopping (`STOP_WORDS`); (2) any negation ("don't", "not", "never") means do nothing; (3) without an action word such as "open", only suggest, never run. Any "stop …" offers the stop command.
- **Rejected:** Raising the run threshold (typos like "opn my ap" score 82, "stop sales crm" scored 88, so no number separates them); an LLM for intent (far too heavy for one distinction).
- **Why:** A character score measures how similar the letters are, not what the words mean. Rule 3 is needed because speech recognition drops words it doesn't know, so "delete sales crm" arrives as "sales crm". Found as BUG-005.
- **Trade-off:** Saying only a full project name used to run it sometimes; now it always asks.

## 014 — One `Conversation` class behind both the terminal and the window

- **Date:** 2026-12-27
- **Chosen:** `conversation.py` takes text and returns a `Reply` (text, choices, needs a yes/no). It remembers the open question but never prints, speaks or draws. `terminal.py` and `window.py` only show replies. The window is the default; `--terminal` keeps the v1 version.
- **Rejected:** Copying the loop from `main.py` into the window; dropping the terminal version.
- **Why:** The rules exist once, so the two versions can't drift apart, and they can be tested without a screen or a microphone.
- **Changed from v1:** At a question, Enter now means "listen to my answer"; type "cancel" or press Ctrl+C to cancel.

## 015 — tkinter window with one background thread and two queues

- **Date:** 2026-12-27
- **Chosen:** All slow work (listening, launching, speaking) runs on one worker thread. The window puts jobs in one queue; the worker puts events in another, and the window checks it every 50 ms.
- **Rejected:** Doing the work in the button handler (the window freezes for up to 8 s while listening); a new thread per action (it could listen while it is speaking and hear itself, and shared state would need locks); a GUI library such as PyQt (a large dependency for one small window).
- **Why:** tkinter may only be used from the thread that created it, so the worker must not touch widgets; a queue is the safe way to hand data between threads. One thread does one job at a time, so no locks are needed. Measured in a full run: longest pause in the window 47 ms.

## 016 — Listen for answers automatically, and expect answer words only then

- **Date:** 2026-12-27
- **Chosen:** When a spoken command leads to a question, the assistant listens again by itself ("number one", "yes"). "Yes", "no" and the numbers are in the recogniser's word list only while a question is open. A typed command never opens the microphone.
- **Rejected:** One word list for everything (it made project names worse, see BUG-006); always listening.
- **Why:** The recogniser picks the closest word it was told to expect, so every extra word is a chance for a mix-up.

## 017 — "Stop everything" reuses the existing script and always asks first

- **Date:** 2026-12-27
- **Chosen:** A command with `"confirm": true` in the config needs a clear yes. "Stop everything" is such a command and runs the existing stop script. Anything containing a "no" cancels; any other answer is treated as a new command.
- **Rejected:** Killing processes from Python (repeats what the script does, same reasoning as 001); a hard-coded check for the word "stop" (a config flag works for any risky command).
- **Why:** The script force-closes dev servers, so a misheard word must not be enough to run it.

## 018 — pytest, with the real launchers replaced in every test

- **Date:** 2026-12-27
- **Chosen:** `pytest` as a development-only dependency (`requirements-dev.txt`). A fixture in `conftest.py` replaces the functions that open things for every test automatically. Speech tests run the real model on generated speech.
- **Rejected:** `unittest` (built in, but testing many inputs needs much more code); replacing the launchers only in the tests that need it (one forgotten test would start Docker and servers).
- **Why:** Safe by default: a new test can't launch anything by mistake.

## 019 — A small bar with a tray icon instead of a window

- **Date:** 2026-12-27
- **Chosen:** The assistant runs in the background. A borderless tkinter bar appears above the taskbar when it is needed (shortcut, wake phrase, news about a project) and hides itself again. A tray icon shows whether it is listening and has the menu with "Quit". Replaces the window from 014/015; the worker thread and the two queues stayed the same.
- **Rejected:** Keeping both the window and the bar (two interfaces to maintain for one job); Electron or PyQt for a more polished look (a large dependency); `pystray` for the icon (one more library, while about 200 lines of `ctypes` also cover the shortcut).
- **Why:** An assistant is used for a few seconds at a time, in the middle of other work. A window has to be found, opened and closed.
- **Details that matter:** The bar only takes the keyboard focus after a key press or click. When it appears by itself the user may be typing elsewhere, and a stray Enter must not answer a question. A question that is left alone for 30 seconds is dropped, so a later "yes" can't confirm it.

## 020 — "Hey Ash" with the speech model that is already there

- **Date:** 2026-12-27
- **Chosen:** While there is nothing to do, the worker thread listens for "hey ash" with a second, tiny Vosk word list: the phrase itself plus 18 words that sound similar. The sentence is then read again with the command words, so "hey ash, open my app" works in one breath. Can be switched off in the tray menu or by saying "stop listening", and the choice is remembered.
- **Rejected:** openWakeWord or Porcupine (better wake word engines, but a new dependency and a model trained for this phrase); listening with the full command list all the time (any conversation could contain a command).
- **Why:** No new dependency, and one thread owns the microphone, so the assistant still can't hear itself.
- **Measured on an i3 laptop:** about 190 MB of memory and 0.7% of the processor (5.6% of one core) while waiting. "Hey ashley" also wakes it; that only opens the bar.
- **Trade-off:** The microphone is open all the time. Sound is only kept in memory, for at most the current sentence.

## 021 — A project is "running" when the program on its port belongs to its folder

- **Date:** 2026-12-27
- **Chosen:** A command can list its `services` (name, port, folder). For every port in use, the assistant looks up the program behind it and its parent processes, and searches their paths and command lines for the project folder. The search ends at the first shell. A service that two projects share is ignored for this question.
- **Rejected:** Remembering what was opened last (wrong as soon as a project is started by hand or stopped elsewhere); checking only the port (several projects use port 5000); `psutil` (easier, but a new dependency for one lookup).
- **Why the first shell:** One terminal window can hold tabs of several projects, so everything above the shell may belong to another project.

## 022 — Switching projects stops everything first, after one question

- **Date:** 2026-12-27
- **Chosen:** Opening a project while another one uses its port asks "Shop is running. Stop everything and open Blog?". After a yes, the stop script runs to its end, the port is checked again, and only then the project is opened. "Switch to …" is the same as "open …". When every service answers over HTTP, the assistant says that the project is ready; after a time limit it names the service that doesn't answer.
- **Rejected:** Starting as soon as the port is free (the stop script is still shutting down the database that the new project needs); stopping only the other project (would repeat the stop script in Python, see 017).
- **Why a separate thread:** Starting can take minutes. The worker stays free for other commands and gets the result as one more job in its queue.

## 023 — Learn new phrases by listening twice

- **Date:** 2026-12-27
- **Chosen:** When a sentence is not clear, the same recording is read a second time without the word list. After the user picks what was meant, the assistant offers to remember the phrase; its words join the word list, so it is understood directly next time. Saved in `config/memory.json`.
- **Rejected:** Adding phrases automatically (one wrong pick would stay wrong); fuzzy matching on learned phrases (they are often short and unusual, so only an exact match runs).
- **Why twice:** With the word list, unknown words are dropped: "the money report" would arrive as nothing at all. Without it, common commands are recognised much worse. Each reading does what it is good at.
- **Never offered:** phrases with "stop" or "don't", phrases made only of words like "open the", and anything for a command that needs a confirmation.

## 024 — Two recognisers check each other

- **Date:** 2026-12-27
- **Chosen:** Vosk reads a sentence with the list of expected phrases, Moonshine reads the same recording with any word. `understanding.py` scores every command against both, and a command only runs if it fits both. Otherwise the assistant asks "Did you mean …?" with its best guess first. Replaces the second reading with Vosk from 023, which only happened for unclear sentences.
- **Rejected:** A larger model alone. Parakeet 0.6B still wrote unusual project names as ordinary words, took 0.79 s per sentence instead of 0.09 s, and its test used 822 MB of memory instead of 250 MB. Vosk alone with a better list: it finds a command in "open the window" as well.
- **Why:** Their mistakes are different. The list knows the names but hears commands everywhere; free recognition follows normal sentences but has never seen the names.
- **Measured** (generated voices, most with a strong foreign accent, quiet room noise): on the same 324 requests, 51% ran directly before and 80% now; wrong commands went from 2 to 0. In all three test sets together: 78% of 564 requests ran directly, 0 wrong, and none of 404 other sentences opened anything. When it asked, the right command was first in 112 of 119 cases.
- **How the limits were chosen:** on half of the voices of the first two sets. The other half and a third set with new voices and new sentences were only used to check them.
- **Trade-off:** about 490 MB of memory instead of 190 MB (this includes the new voice), and it asks more often than it has to for very short names.

## 025 — Compare names by sound, with a small code of our own

- **Date:** 2026-12-27
- **Chosen:** `sound.py` turns a text into a code in which sounds that are often mixed up share a letter, reads abbreviations letter by letter and ignores spaces. The codes are compared with `rapidfuzz`.
- **Rejected:** Soundex and Metaphone (made for single English surnames; they keep the first letter and drop most vowels, which is too little for short names); a pronunciation dictionary (project names are not in it).
- **Why:** The second reading writes "CRM" as "serum". The letters have little in common, the sounds nearly everything.
- **Details that matter:** Short names need a higher similarity, because they are soon one sound away from an ordinary word.
- **Changes 023:** a learned phrase no longer has to match word for word when it is spoken; it has to sound at least 90% the same. For typed text nothing changed.

## 026 — The word list holds whole phrases, polite words and decoys

- **Date:** 2026-12-27
- **Chosen:** Vosk gets "open my app" as one entry instead of three words, plus polite phrases ("can you", "for me") and a few things the assistant can't do ("delete", "restart").
- **Rejected:** Single words (the version before). "Switch to" was often followed by a stray letter, and a polite sentence came back empty.
- **Why:** Vosk builds a small language model from the list, so whole phrases teach it which words follow each other. The decoys keep "delete my app" from being heard as "open my app".

## 027 — A neural voice that runs on the laptop

- **Date:** 2026-12-27
- **Chosen:** Supertonic through sherpa-onnx, the same library that runs Moonshine, so one new dependency covers both. The last 50 sentences are kept in memory and play at once. If the voice fails, a Windows voice says the sentence.
- **Rejected:** Kokoro (3 to 7 seconds per sentence on this laptop); Kitten (2 to 4 seconds); Piper (the fastest, but it needs an older version of the library); an online voice (not offline, not free).
- **Measured:** about one second for a new sentence. Two of the ten voices were read back by the recogniser with 98% of the letters right; one of them is the default.

## 028 — One script downloads all models

- **Date:** 2026-12-27
- **Chosen:** `scripts/get_models.py` uses only the standard library, downloads from the official pages and compares every file with the published checksum before unpacking it.
- **Rejected:** Three manual downloads in the README (easy to unpack into the wrong folder); the models in the repo (240 MB).

## 029 — A command without any doubt needs less support from the second reading

- **Date:** 2026-12-27
- **Chosen:** Vosk rates every word it finds from 0 to 1. If it found exactly a command, no word that matters is rated below 0.6 and the average is at least 0.85, the second reading only has to sound roughly similar and must not speak against it (the opposite action, "don't", or a clearly different name). Otherwise the rule from 024 still applies.
- **Rejected:** Another model for the second reading. On 216 generated sentences in Indian accents, Moonshine led to 81% direct commands, Parakeet 110M to 84% and Whisper base to 68%, and both are slower. The small Vosk model for Indian English instead of the US one: 72% against 87% on 150 requests in Indian accents, partly because it doesn't know words like "CRM". A longer list of 53 ordinary words for Vosk: it avoided two wrong answers but cost nine right ones.
- **Why:** Moonshine is the weak side for these accents: it wrote "open claude" as "urban cloth". Vosk with the word list had the right command almost every time and knew when it did not.
- **Measured:** in Indian accents 88% of 162 requests ran directly (81% before), in other accents 87% of 564 (78% before). None of 458 other sentences opened anything. On 150 further requests in Indian accents that were not used for tuning: 87%, none opened the wrong thing.
- **Changed after the first real voice:** The first version wanted 0.95 for every word. In an abbreviation spoken letter by letter one letter is often a little unclear, so it asked too much. With the new limits all 17 sentences of that voice run directly (10 before, together with BUG-013 and BUG-014), and 89% of 876 generated requests. One of them opened the wrong thing: "open claude in the browser" opened the app.
- **Trade-off:** The decision now depends on ratings that only make sense for this model. Another Vosk model needs a new measurement.

## 030 — Decoys are whole requests

- **Date:** 2026-12-27
- **Chosen:** Requests people often make but that are not configured ("open chrome", "open the calculator", "is anything wrong") are in Vosk's list as whole phrases, next to the single decoy words from 026.
- **Why:** Without them, "open word" was heard as the closest command on the list, and without doubt. The decoys give Vosk something better to choose, so the rule from 029 stays safe.
- **Trade-off:** The list can never be complete. An app that is missing is usually still caught by the second reading.

## 031 — Buttons in other programs are pressed by name

- **Date:** 2026-12-27
- **Chosen:** `buttons.py` finds a button through UI Automation, the interface Windows offers to screen readers, and presses it after the program was opened. The name is in the config (`press`), so it is not tied to one program. `comtypes` was already installed for `pyttsx3`.
- **Rejected:** A mouse click at a fixed position (breaks when the window moves); a keyboard shortcut (the program had none for its button); Windows' own dictation (a different recogniser than the one the user likes).
- **Order matters:** The button is pressed after the reply was spoken. The other way round, the dictation would write down the assistant's own voice.
- **Trade-off:** If the program renames its button, the command reports that it could not press it, and the name in the config has to be changed.

## 032 — A voice check that keeps its recordings

- **Date:** 2026-12-27
- **Chosen:** `python -m assistant.voice_check` lets the user say every command once and saves the recordings locally, outside git.
- **Why:** All numbers so far come from generated voices. With recordings of the real voice, a change can be measured on the same sentences before and after, without speaking them again.
- **Trade-off:** It is the only place where speech is stored, so it says so before the first sentence.

## 033 — "Can you open ..." is on the word list as a whole

- **Date:** 2026-12-27
- **Chosen:** Every command phrase, and every decoy that starts with "open", is also listed with "can you" in front. Single letters before a polite start are dropped, because "uh" is not on the list and arrives as "a" or "r". Common apps such as Outlook and YouTube are new decoys.
- **Why:** This is how the assistant is really spoken to. Before, the "uh" counted as an unexpected word in front of the request, which is a sign of "don't".
- **Rejected:** A lower limit for the name in the second reading: it answered 2 more of 144 requests directly, but "open the garage" had opened a program with it before.
- **Measured** (six Indian English voices): 78% of 144 "can you ..." requests ran directly before, 84% now, none wrong. Of 240 requests for things that are not configured, 7 opened something, all near-twins in sound such as "the cloud" and "Claude".

## 034 — A conversation stays open until the user ends it

- **Date:** 2026-12-27
- **Chosen:** After every answer the worker listens again. Only a goodbye ("thank you", "bye", "please close it"), Escape, the ✕ or the shortcut end it. Silence and "no" don't. Before, the bar closed three seconds after each answer.
- **Why:** Closing after "no" felt like being hung up on, and "open the other one also" needed a new "Hey Ash".
- **What an open microphone needs:**
  - Single words that only the free reading hears are ignored: a chair or a key press becomes a word like "Alright".
  - After two unclear sentences in a row, further ones are shown but not answered aloud. The user is probably talking to someone else.
  - A forgotten yes/no question is dropped after 30 seconds, so a "yes" on the phone can't stop the projects.
  - If something only sounded like the wake phrase, the conversation ends by itself.
  - Starting a dictation in another program ends the conversation, because that program needs the user for itself.
- **The bar shrinks** to its sound bars after six quiet seconds. At full size it would cover the text field of the program below it.
- **Rejected:** Closing after some minutes of silence (safer, but the request was that only a goodbye closes it).

## 035 — Four ways to call the assistant

- **Date:** 2026-12-27
- **Chosen:** "Hey", "hi", "hello" and "okay Ash" all work, and "Ash" as the first word of a sentence. "Hey Ash" counts anywhere; the others only at the start of a sentence and if they were heard clearly. Followed by silence, it answers "Yes?".
- **Rejected:** Letting Moonshine confirm the call: it writes "hey ash" as "P.S." or "Yes". More similar-sounding words on the list ("has", "yes", "his"): real calls dropped from 89 to 54 of 96.
- **Measured** (six Indian English voices with room noise): "hey ash" 43 of 48, the other greetings 15 of 18 instead of 8. "Ash" alone is still weak (2 of 6): it is too short.
- **Trade-off:** 4 of 714 other sentences woke it by mistake. With "hey ash" alone it was 0 of 396.

## 036 — Prepared small talk, no language model

- **Date:** 2026-12-27
- **Chosen:** Greetings, moods and goodbyes are word lists with written answers in `small_talk.py`. "How are you feeling?" is asked once a day, so it stays friendly instead of becoming a routine. The answer is not stored.
- **Rejected:** A local language model: too slow and too big for this laptop next to two speech models, and it could promise things the assistant can't do.
- **Small talk is not on Vosk's word list,** only the goodbyes are. With "good morning" and "what can you do" on it, "claude" was heard as "good" and "uh, can you" as "what can you": 112 instead of 121 of 144 "can you ..." requests. The second reading finds small talk alone, a little less often.
- **Also: a certain goodbye needs only one reading.** Closing the bar by mistake does no harm; opening a project does.

## 037 — One reading without a name is enough to ask

- **Date:** 2026-12-28
- **Chosen:** If either reading is "open a project" without a name, the assistant asks which one, even if the other reading looks like a command. For running a command, both readings are still needed.
- **Why:** The two mistakes are not equal: asking once too often costs a second, opening the wrong project costs minutes.
- **On the word list without the "a":** With "open a project" on it, a name that is spelled out and starts with other letters was heard with less certainty: one of 17 recordings of a real voice asked instead of running. With "open project" and "open the project" all 17 run, and the new sentences are understood just as well (103 instead of 102 of 108).
- **Trade-off:** In 2 of 36 cases "open nova project" lost its name in the noise and was answered with the list. The project is on it. The longer list also costs a little elsewhere: one of 876 requests opened the wrong thing (none before), and 8 instead of 7 of 240 requests for things that are not configured opened something.
