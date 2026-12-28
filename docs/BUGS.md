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

## BUG-005 — "Stop sales crm" started Sales CRM

- **Found:** 2026-12-27, while checking v1 before adding a stop command
- **Fixed:** 2026-12-27
- **Symptom:** Typing "stop sales crm" opened the project (score 88). Saying it did too, and so did saying "don't open my app".
- **How it was found:** Ran a list of "stop …" inputs through the matcher and looked at the decision, without launching anything. For the spoken case, ran generated speech through the v1 code; the first guess (the word is dropped as unknown) turned out to be wrong.
- **Cause:** Two separate ones. Typed: "stop" and "open" share letters and the rest of the sentence is identical, so the score passed the run threshold of 80. Spoken: "stop" and "don't" weren't in the recogniser's word list. It then picks the closest word that is, so "stop" was heard as "start" (score 100) and "don't" as "dot" (score 82).
- **Fix:** Stop words and negations are compared separately from the score and added to the word list. Without an action word, the assistant asks instead of running (see DECISIONS 013).
- **Tested:** 11 new test cases failed before the fix and pass after it. Every configured phrase spoken in three Windows voices: no wrong command was run.
- **Lesson:** A similarity score is not understanding. Test what must *not* happen, not only what should, and check the explanation of a bug as carefully as the fix.

## BUG-006 — Adding "yes" and "one" to the word list made project names harder to recognise

- **Found:** 2026-12-27, while testing voice answers
- **Fixed:** 2026-12-27
- **Symptom:** Some unusual project names were suddenly heard as "one", "yes" or "all".
- **How it was found:** Spoke every configured phrase in three generated voices and compared the result with the v1 word list. 82 of 93 phrases were heard the same as before.
- **Cause:** The recogniser chooses the closest word from the list it is given. New short words became better matches for names it doesn't know.
- **Fix:** Answer words are only in the list while a question is open, and "all" was removed from the stop phrases (see DECISIONS 016).
- **Tested:** Same comparison again: 89 of 90 phrases heard the same as with the v1 word list. In the remaining one, one voice's "start" is heard as "stop", which opens nothing.
- **Lesson:** Adding a feature can quietly weaken an old one. Compare against the previous version, not only against expectations.

## BUG-007 — The question disappeared when its buttons were shown

- **Found:** 2026-12-27, in screenshots of the first full run of the window
- **Fixed:** 2026-12-27
- **Symptom:** The Yes and No buttons appeared, but "Stop everything: are you sure?" was scrolled out of view.
- **How it was found:** All tests passed; looking at a screenshot of the real window showed it.
- **Cause:** The window scrolled to the last line first and added the buttons after that. The buttons made the text area shorter, which pushed the last lines out of view.
- **Fix:** Scroll to the end whenever the text area changes size (`<Configure>` event).
- **Tested:** A test that fills the log, asks a question and checks that its line is visible. It failed before the fix.
- **Lesson:** Passing tests don't show what the user sees. Look at the real screen too.

## BUG-008 — The window tests were sometimes skipped without anyone noticing

- **Found:** 2026-12-27, when a final run said "108 passed, 10 skipped" instead of 118 passed
- **Fixed:** 2026-12-27
- **Symptom:** All 10 window tests were skipped in some runs, with the reason "no display".
- **How it was found:** Ran the same tests in a loop and printed the full skip reason: "Can't find a usable init.tcl", although the file exists.
- **Cause:** On Windows, creating a second `tk.Tk()` in one process sometimes fails. Another test created the first one. The fixture treated every tkinter error as "no display" and skipped.
- **Fix:** Only one real `tk.Tk()` in the whole test run, and an error there now fails the tests instead of skipping them. The app itself only ever creates one; 162 of 162 starts worked.
- **Tested:** Same loop before and after: skipped in 13 of 27 runs, then in 0 of 25.
- **Lesson:** A skipped test looks almost like a passed one. Don't catch an error more broadly than the case you mean.

## BUG-009 — "Open support crm" opened Sales CRM when one word was not understood

- **Found:** 2026-12-27, by speaking every configured phrase in three generated voices
- **Fixed:** 2026-12-27
- **Symptom:** In one voice, a command for one CRM project opened the other one.
- **Cause:** The project's name is an abbreviation the speech model doesn't know, so it was dropped. What was left, "open crm", was exactly a phrase of the other project: score 100.
- **Fix:** The recogniser marks words it doesn't know. If such a gap exists and one more word would turn the text into a phrase of a different command, the assistant asks instead of running.
- **Tested:** New tests failed before the fix. All 90 spoken phrases again: 80 right, 10 asked, 0 wrong.
- **Lesson:** A perfect score only says that the text matches, not that the text is complete.

## BUG-010 — Words spoken just before "hey ash" were taken as the command

- **Found:** 2026-12-27, by a test that says "okay so" first
- **Fixed:** 2026-12-27
- **Symptom:** "Okay so … hey ash, open my app" was understood as "okay".
- **Cause:** After the wake phrase the whole recording was read again. The first pause in it ended the sentence, before "hey ash" was reached.
- **Fix:** Start reading 0.2 seconds before the wake phrase. Vosk reports the time of every word.
- **Tested:** With and without words before it, and with pauses of 0, 0.4 and 1.5 seconds after it.
- **Lesson:** Test the messy version of the input. Nobody starts from perfect silence.

## BUG-011 — A second tray icon in the same process crashed Python

- **Found:** 2026-12-27, in the first run of the tray tests
- **Fixed:** 2026-12-27
- **Symptom:** "Windows fatal exception: access violation" instead of a Python error.
- **Cause:** Windows keeps a window class, including the address of its callback, until the process ends. The second icon reused the class of the first one, whose Python callback no longer existed.
- **Fix:** Unregister the class when the icon is removed, and stop with a normal error if registering fails.
- **Tested:** Every tray test creates and removes an icon in the same process.
- **Lesson:** With `ctypes`, Python can't see that Windows still uses an object. Whoever hands out a callback must also take it back.

## BUG-012 — The second reading of a sentence was sometimes empty

- **Found:** 2026-12-27, while comparing two recognisers on 968 generated sentences
- **Fixed:** 2026-12-27
- **Symptom:** For 14 sentences, Moonshine returned no text and no error, although Vosk understood them. The assistant then asked "Did you mean …?" for a perfectly clear command.
- **Cause:** Silence before the first word. Louder or quieter sound changed nothing, cutting the silence did.
- **Fix:** Cut the recording to 0.1 seconds before the first loud moment.
- **Tested:** All 968 sentences again: none empty.
- **Lesson:** A model can fail without saying so. Count the empty answers, not only the wrong ones.

## BUG-013 — A clear command was not understood in a room with some noise

- **Found:** 2026-12-27, with the voice check, the first test with a real voice in a real room
- **Fixed:** 2026-12-27
- **Symptom:** For 3 of 17 sentences the second reading was empty again, as in BUG-012, although every word was clear. "Open my app" was heard correctly and still led to a question.
- **Cause:** The fix for BUG-012 took everything below 12% of the loudest moment for silence. In my room the background noise reached 17%, because I didn't speak very loudly, so nothing was cut.
- **Fix:** The limit now starts at the noise of the room, taken from the quiet moments of the same recording, and not at zero.
- **Tested:** All 17 recordings and 1,364 generated ones: none empty, also not in 396 with added room noise.
- **Lesson:** Generated test speech is much cleaner than a room. A limit that is a share of the loudest sound silently assumes that there is no noise.

## BUG-014 — One phrase in the config made an abbreviation impossible to recognise

- **Found:** 2026-12-27, with the voice check
- **Fixed:** 2026-12-27
- **Symptom:** An abbreviation spoken letter by letter was heard as "dot ai s", every time.
- **Cause:** Another command had the phrase "open claude dot ai". With an Indian accent, its first two letters sound like "dot", so Vosk had a fitting word on its list and took it.
- **Fix:** Removed that phrase; "open claude website" does the same. All letters are now recognised.
- **Tested:** The same recordings before and after: from a doubtful "dot ai s" to all four letters without doubt.
- **Lesson:** In a small word list every phrase affects all the others. When a name is never understood, look at what is heard instead and which phrase brought that word in.

## BUG-015 — "How may I help you?", and then nobody listened

- **Found:** 2026-12-27, by using it
- **Fixed:** 2026-12-27
- **Symptom:** After the start, the assistant asked how it could help and ignored the answer. The text also appeared about two seconds before the voice. Started a second time, it didn't greet at all.
- **Cause:** The greeting was only a message at the end of the start. Showing it came first, then loading the voice, and loading the speech recognition last. A second start only opened the bar.
- **Fix:** Load the voice first and the recognition at the same time, greet, then start a conversation. A second start does the same. Time until it listens: 4.8 → 3.5 seconds plus the greeting, which now overlaps with the loading.
- **Tested:** With a simulated microphone: the first words after the greeting are answered.
- **Lesson:** Every part had passed its test. Only a test from the first second to the goodbye shows whether a conversation works.

## BUG-016 — "Open a project" opened a certain one

- **Found:** 2026-12-28, while trying phrases
- **Fixed:** 2026-12-28
- **Symptom:** "Open a project" names no project, but the assistant suggested the same one every time, and sometimes opened it. Typed, it opened it directly.
- **Cause:** One command had the phrase "open nova project". Compared letter by letter, "open a project" is almost the same. Spoken, that phrase was also the only one with "project" on the word list.
- **Fix:** A request for "a project", "another project" or "one of my projects" is recognised before any comparing and answered with the list of projects. "Open project" is on the word list as a phrase of its own.
- **Tested:** 54 such sentences in six Indian English voices, with and without room noise: 103 of 108 now ask which project, none opens one. "Open nova project" still works.
- **Lesson:** A similarity score can't see that the one word that matters is missing.
