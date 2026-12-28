# Voice Assistant

A free, fully offline voice assistant for Windows that starts dev projects, apps and websites from a spoken or typed command. Say "Hey Ash" or press Ctrl+Shift+A, a small bar appears at the bottom of the screen, and the conversation goes on until you say "thank you". I built it to stop starting my local dev projects by hand every morning: one `.bat` launcher per project, and now one voice command per launcher.

```
Good morning, Ashwin. How are you feeling today?
You said: a bit tired
I'm sorry to hear that. Take it slowly today. What can I do for you?
You said: can you switch to shop api
My App is running. Stop everything and open Shop API?      [Yes] [No]
You said: yes
Stopping everything, then opening Shop API.
...
Shop API is ready.
You said: thank you for the day
You're welcome, Ashwin. Have a nice evening!
```

**Status:** works on Windows, in the background or in the terminal, with an automated test suite. Speech is tested with generated voices in many accents and with recordings of my own voice; other real voices haven't been measured.

## Features

- 💬 **A conversation, not single commands:** after every answer it listens again, so "open my app also" needs no new "Hey Ash". Only "thank you", "bye", Escape or the ✕ end it. A "no" doesn't.
- 🙂 **Small talk:** it greets you, asks once a day how you feel, offers to open a project and answers "how are you?". All answers are written in the code; there is no language model.
- 🪟 **Small bar:** appears above the taskbar, shows what it heard and shrinks to a small sign while nobody talks. It never takes the keyboard focus while you type somewhere else.
- 👋 **"Hey Ash":** hands-free, also in one breath ("Hey Ash, open my app") and as "hi", "hello" or "okay Ash". Called without a request, it answers "Yes?". Runs offline on the laptop; can be switched off in the tray menu or by saying "stop listening".
- ⌨️ **Ctrl+Shift+A** (or Ctrl+Alt+A) opens the bar from any program. Speak, or just start typing.
- 🔁 **Switches projects:** if another project is using the port, it offers to stop everything and open the new one.
- ✅ **Says when a project is ready:** it waits until the backend and frontend really answer, and names the part that doesn't. "What's running?" works too.
- 🧠 **Learns your words:** say something it doesn't know, pick what you meant, and it offers to remember the phrase.
- 🎯 **Understands normal sentences:** "uh, can you open my app for me please?" works, and a name that was heard wrong is corrected by its sound ("open serum" → Open CRM).
- 🎙️ **Starts dictation in another program:** "start claude voice" opens Claude and presses its Dictate button, so you can talk right away.
- 🗣️ **Natural voice,** also offline, with ten voices to choose from.
- 🤔 **Asks when unsure** instead of guessing: "Did you mean My App?", and "open a project" asks which one. Handles typos and word order: "opn my ap", "app open my". Answer by voice ("yes", "the second one"), click or keyboard.
- 🛑 **Careful with "stop":** "stop everything" only runs after a clear yes, and "stop my app" or "don't open my app" never open it.
- 🧩 **Config-driven:** a new command is a new entry in `config/commands.json`, no code change. Opens `.bat` launchers, installed apps (including Microsoft Store apps) and websites.
- 🛡️ **Fails gracefully:** a missing file, a lost microphone or broken audio gives a clear message and the assistant keeps running.

## How it works

```
"hey ash" / shortcut → read the sentence twice → command that fits both → ask if unsure or risky → open it → say when it's ready
```

| Step | Module | How |
|---|---|---|
| Listen | `assistant/speech_in.py` | Vosk listens live, limited to the phrases of the commands (plus `[unk]` for anything else). It also waits for the wake phrase, with a second, tiny word list. Moonshine then reads the recorded sentence again and may use any word. |
| Understand speech | `assistant/understanding.py`, `assistant/sound.py` | Compares both readings with every command, the second one by sound. A command only runs if it fits both, or if Vosk found exactly that command without any doubt and the second reading doesn't speak against it. |
| Understand typing | `assistant/matcher.py` | `rapidfuzz` (`token_sort_ratio`) compares the text with every phrase of every command and scores each 0–100. |
| Converse | `assistant/conversation.py`, `assistant/small_talk.py` | Turns text into a reply and remembers the open question (pick one, or yes/no). Greetings, moods and goodbyes have their own word lists. Shared by the bar and the terminal. |
| Act | `assistant/actions.py` | `os.startfile` (same as a double-click) for scripts and apps, `webbrowser.open` for URLs. |
| Press a button | `assistant/buttons.py` | Finds the button by its name through UI Automation, the interface Windows offers to screen readers. |
| Manage projects | `assistant/projects.py` | Finds out which project is behind a port, switches between projects, waits until one is ready. |
| Speak | `assistant/speech_out.py` | Supertonic, a small neural voice. A built-in Windows voice (`pyttsx3`) takes over if it is missing or fails. |
| Show | `assistant/bar.py`, `assistant/tray.py` | A borderless tkinter window; the tray icon and global shortcut use the Windows API through `ctypes`. |
| Stay responsive | `assistant/worker.py` | Listening, launching and speaking run on one background thread. It also keeps the conversation open. |

**Threads:** the bar never does slow work, and no other thread touches it. They only exchange messages:

```
bar        -- jobs (queue) -->    worker: listen, launch, speak, wait for "hey ash"
bar        <-- events (queue) --  worker, tray icon
projects   -- "ready" (job) -->   worker
```

One worker does one job at a time, so the assistant can't hear its own voice and the shared state needs no locks.

**Two readings of every spoken sentence.** Each recogniser is good at what the other one is bad at:

| Said | Vosk, with the list of phrases | Moonshine, any word | Result |
|---|---|---|---|
| "open sales CRM" | open sales crm | Open sails serum. | sounds the same → Open Sales CRM |
| "open the window" | open my app | Open the window. | sounds different → asks |
| "start my app" | stop my app | Start my app. | contradiction → asks |
| "open nova", strong accent | open nova, no doubt about any word | Urban over. | the first reading is sure → Open Nova |

To compare by sound, `sound.py` writes both texts as a rough code in which similar sounds share a letter ("CRM" and "serum" both become `SARAN`), and compares the codes.

**Matching rules for typed text** (constants at the top of `assistant/matcher.py`):

| Best score | What happens |
|---|---|
| ≥ 80, more than 5 points ahead of the runner-up, and an action word such as "open" was said | Run it |
| 50–79, or a near-tie | "Did you mean …?" with the best one, and the top 3 to pick from |
| < 50 | "I don't know that yet. Which one did you mean?" and an offer to remember it |

"Stop" and "don't" are compared separately from the score: "stop my app" and "open my app" are almost the same letters, but must never be confused.

**Some decisions and trade-offs** (full list with rejected options in [docs/DECISIONS.md](docs/DECISIONS.md)):

- **Two small recognisers instead of one big one:** a larger model (Parakeet, 0.6 billion parameters) still wrote unusual project names wrong, took about 9 times as long and needed about 570 MB more memory. Two small ones that check each other read a sentence in about 0.1 seconds.
- **Whole phrases in the word list, not single words:** Vosk learns from the list which words follow each other. "Switch to" is then followed by a project name and not by a stray letter.
- **Which project is running?** Several projects use port 5000, so the port alone says nothing. The assistant follows the process behind the port up to the first shell and looks for the project's folder.
- **Ask instead of guess:** running the wrong project is worse than asking once, so near-ties always become suggestions. If the two readings disagree, it asks as well.
- **The word list changes with the conversation:** adding "yes" and "one" made unusual project names harder to recognise, so those words are only added while a question is open.
- **Scorer picked by testing, not guessing:** four `rapidfuzz` scorers were compared on real inputs. `token_set_ratio` scored "open crm" 100 for *two different* CRM projects; `WRatio` scored "open the moon" 85 (enough to run a project). `token_sort_ratio` handled typos and word order with the clearest gap to the second-best match.
- **Real bugs, documented:** e.g. the text-to-speech library silently skipped every sentence after the first (found by timing the calls: 3 s vs 0.15 s). See [docs/BUGS.md](docs/BUGS.md).
- **Doubt counts more than a better model:** for Indian accents the free reading was the weak side, and three other models were not much better or even worse. Vosk rates every word it finds, and those ratings separated real commands from other sentences far better.

**Privacy:** speech is processed on the laptop and never saved, except when you run the voice check yourself. While "Hey Ash" is on, the microphone stays open; the tray icon is blue then, and grey when it is off. It is also open during a conversation, as long as the bar is on the screen. Only the switch, the day of the last "how are you?" and the phrases you chose to teach it are stored, in `config/memory.json`. What you answer about your mood is not.

**Measured on an i3 laptop** (no graphics card):

- Waiting for "Hey Ash": about 490 MB of memory and 0.9% of the processor. In generated Indian voices with room noise, "Hey Ash" was recognised in 43 of 48 sentences, and 4 of 714 other sentences woke it by mistake. "Ash" alone is too short to be reliable. A conversation that began by mistake ends by itself.
- **My own voice** (Indian accent, laptop microphone, some background noise): 17 of 17 sentences ran directly. The first try gave 10 of 17; the recordings showed what to fix, so this is not an independent test.
- **Generated voices:** 876 spoken requests in 38 voices, most with a strong foreign accent: 89% ran the right command directly, the rest asked first, one opened the wrong thing. In 488 other sentences ("open the window", "delete my app") nothing was opened.
- **With added room noise,** 312 of these requests in Indian accents: 78% directly, two wrong.
- The voice needs about one second for a new sentence; a repeated one is instant.

## Stack

Python 3.11 · [Vosk](https://alphacephei.com/vosk/) · [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with [Moonshine](https://github.com/moonshine-ai/moonshine) (listening) and [Supertonic](https://github.com/supertone-inc/supertonic) (speaking) · sounddevice · rapidfuzz · pyttsx3 · tkinter · pytest

## Run it locally

Requires Windows and Python 3.11.4 or newer.

```powershell
git clone https://github.com/ashwinramesh972/voice-assistant.git
cd voice-assistant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy config\commands.example.json config\commands.json
```

1. **Speech models (about 240 MB, not in the repo):** `.\.venv\Scripts\python.exe scripts\get_models.py` downloads the three models from their official pages into `models/` and checks them. Only Vosk is required: without the other two, the assistant understands less and speaks with a Windows voice.
2. **Your commands:** edit `config/commands.json` to point at your own scripts, apps and websites (it's gitignored, so your paths stay local).
3. **Run:**

   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

   It greets you, listens, and stays until you say "thank you". Then it waits in the background, with an icon near the clock, for "Hey Ash" or Ctrl+Shift+A. `help` lists the commands. Right-click the icon to switch "Hey Ash" off or to quit. Add `--terminal` to run it in the terminal instead.

**Optional:**
- Desktop shortcut: `powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1`. Add `-StartWithWindows` to start it quietly every time you sign in.
- Check how well it understands *you*: `.\.venv\Scripts\python.exe -m assistant.voice_check` shows about 20 sentences to say and opens nothing. Add `--call` to check only "Hey Ash". The recordings stay in `recordings/` on your computer (gitignored), to compare settings or models with your own voice.
- Hear the ten voices: `.\.venv\Scripts\python.exe -m assistant.speech_out`, then set `VOICE` in `assistant/speech_out.py`.

**Tests:**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

521 tests cover matching, comparing by sound, the conversation, small talk, learning, project switching, the background thread, the bar, the tray icon and speech recognition. The functions that open, stop or press things are replaced in every test, so running them never touches a project. Speech tests use the real models on generated speech and are skipped if they aren't installed.

## Commands config

```json
{
  "name": "My App",
  "phrases": ["open my app", "start my app", "launch my app"],
  "action": "run",
  "target": "%USERPROFILE%\\Desktop\\dev-launcher\\my-app.bat"
}
```

| `action` | Opens | Example `target` |
|---|---|---|
| `run` | a script (`.bat` …) | `%USERPROFILE%\\Desktop\\dev-launcher\\my-app.bat` |
| `app` | an installed program or Store app | `notepad.exe`, `shell:AppsFolder\\<AppID>` |
| `url` | a website in the default browser | `https://github.com` |

- **Projects:** add `services` to get "is ready", "what's running?" and switching. `folder` is where the service runs from:

  ```json
  "services": [
    {"name": "backend", "port": 5000, "folder": "%USERPROFILE%\\projects\\my-app"},
    {"name": "frontend", "port": 3000, "folder": "%USERPROFILE%\\projects\\my-app\\frontend"}
  ]
  ```

  Mark the command that stops all projects with `"stops_projects": true`; switching uses it.
- **Buttons:** add `press` to press a button in the program after opening it, by the name a screen reader would read out:

  ```json
  "press": {"program": "claude.exe", "button": "Dictate"}
  ```

- **Confirmation:** add `"confirm": true` to a command that should ask "are you sure?" first.
- **Abbreviations:** made-up project abbreviations may not be in the speech model's vocabulary (Vosk skips them; with `SetLogLevel(0)` it logs "Ignoring word missing in vocabulary"). The model knows single letters, so add a spoken-letter phrase such as `"open x y z"`. For a made-up name, add a phrase of ordinary words that sound the same: `"open note ion"`.
- **If a name is never understood,** look at what the voice check heard instead: a word from another command's phrase may be taking its place. Changing that phrase helps more than adding new ones.
- **Store apps** have no `.exe` path: find the app ID with `Get-StartApps` in PowerShell and use `shell:AppsFolder\<AppID>`.

## Project layout

```
voice-assistant/
  main.py                    entry point: background, or terminal with --terminal
  assets/                    tray icons
  config/
    commands.example.json    example commands (copy to commands.json)
  assistant/
    config.py                loads and checks the commands file
    matcher.py               fuzzy matching + suggestions for typed text
    understanding.py         finds the command that fits both readings of a sentence
    sound.py                 compares words by how they sound
    conversation.py          text in, reply out; remembers the open question
    actions.py               run / app / url handlers
    buttons.py               presses a button in another program
    projects.py              what is running, switching, waiting until ready
    memory.py                learned phrases and the wake word switch
    small_talk.py            greetings, "how are you?" and goodbyes
    worker.py                background thread for the slow work
    bar.py                   the bar
    tray.py                  tray icon and global shortcut
    terminal.py              the terminal version
    speech_in.py             listening and wake phrase (Vosk, Moonshine)
    speech_out.py            speaking (Supertonic, or a Windows voice)
    voice_check.py           shows how well it understands your voice
  scripts/
    get_models.py            downloads and checks the speech models
    create_shortcut.ps1      Desktop shortcut, start with Windows
  tests/                     pytest suite
  docs/
    DECISIONS.md             design decisions: chosen, rejected, why
    BUGS.md                  real bugs: symptom, cause, fix, lesson
```

## How it was built

Built step by step with AI pair programming ([Claude Code](https://claude.com/claude-code)): I made the design decisions, tested it with my own voice, and practised debugging on both real and deliberately planted bugs. Each step was tested before moving on.

---

Built by **Ashwin P** · [Portfolio](https://ashwin-p.vercel.app/)
