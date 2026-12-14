# Bugs

Real bugs found while building: what happened, how it was found, why, and how it was fixed. Newest at the bottom.

> Examples use generic project names (My App, Sales CRM, Support CRM …) instead of my real ones. Scores quoted were measured with the original names.

---

## BUG-001 — Ctrl+C at the suggestion prompt crashed the program

- **Found:** 2026-12-10, while testing the typed prototype (`main.py`)
- **Fixed:** 2026-12-10
- **Symptom:** Type `my app` → the assistant shows "Did you mean: 1. My App …" and waits at `Pick a number (Enter to cancel):`. Pressing Ctrl+C there printed a traceback and the program crashed. Ctrl+C at the normal `> ` prompt quit cleanly with "Bye!".
- **How I found it:** Ran the program, reached the second prompt, pressed Ctrl+C, and compared it with Ctrl+C at the main prompt. Then read how both prompts call `input()`.
- **Cause:** Ctrl+C raises a `KeyboardInterrupt` exception (Ctrl+Z raises `EOFError`). In `main()`, `input("> ")` is wrapped in `try/except (EOFError, KeyboardInterrupt)`. In `choose_suggestion()`, `input("Pick a number…")` had no `try/except`, so the exception travelled up to `main()` — where the `try` only covered the first `input()` — and nothing caught it. The `if/else` checks only handle values the user types (a number, letters, Enter); exceptions need `try/except`.
- **Fix:** Wrapped the `input()` in `choose_suggestion()` in the same `try/except`; on Ctrl+C / Ctrl+Z it returns `None`, which cancels the suggestion and goes back to the `> ` prompt (see DECISIONS 009).
- **Tested:** Simulated Ctrl+C and Ctrl+Z at the suggestion prompt: both cancel, the next command (`open sales crm`) still runs, `exit` quits with code 0.
- **Lesson:** Every `input()` can raise an exception, not just the first one.

## BUG-002 — Only the first sentence was spoken

- **Found:** 2026-12-10, while adding speech (`assistant/speech_out.py`)
- **Fixed:** 2026-12-10
- **Symptom:** The greeting was spoken, but every sentence after it was silent. No error was shown.
- **How I found it:** Timed each `speak()` call. The first took ~3 s, the next ones only ~0.15 s — far too short to say "Opening Sales CRM". A silent bug with no error is easy to miss by ear; measuring made it obvious.
- **Cause:** The first version created one pyttsx3 engine and reused it for every sentence. With pyttsx3 2.99 on Windows, `runAndWait()` on a reused engine returns immediately after the first time and says nothing. Calling `engine.stop()` after each sentence did not help.
- **Fix:** Create a fresh engine for every sentence and delete it afterwards (`pyttsx3.init()` returns the same engine while the old one is still alive, so the `del` matters).
- **Tested:** Compared three approaches with timings — reused engine (silent after first), reused + `stop()` (still silent), new engine per sentence (every sentence ~1.5–2.6 s, all heard). Re-ran the terminal-loop tests with speech muted: all pass.
- **Lesson:** A library can fail silently. When something "seems to work", measure it.
