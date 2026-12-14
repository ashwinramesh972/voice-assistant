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
- **Why:** The launchers find their own folder with `%~dp0`, so they don't care which folder they're started from — a plain double-click equivalent is enough and is one line. `os.startfile` also opens Store apps like Claude desktop by app ID. (Windows only; Linux would need its own launcher — see the open question in README.)

## 006 — New-project launchers are generated as real `.bat` files (Phase 2)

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
