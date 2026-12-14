# Voice Assistant

A free, fully offline voice assistant for Windows that starts dev projects, apps and websites from a spoken or typed command. I built it to stop starting my local dev projects by hand every morning: one `.bat` launcher per project, and now one voice command per launcher.

```
Welcome Ashwin, how may I help you?
(press Enter to speak, or type a command; 'help' lists commands, 'exit' quits)
>
Listening... (speak now)
You said: open my app
Opening My App...
```

**Status:** v1 — works on Windows as a terminal app (voice + typed commands, spoken replies). No automated test suite yet; modules were tested with scripted inputs and generated speech.

## Features

- 🎤 **Voice commands:** press Enter, speak, and it stops by itself when you go quiet (offline speech recognition with Vosk).
- ⌨️ **Typed commands** work too.
- 🧠 **Handles variations and typos:** "open my app", "start my app", "app open my", "opn my ap".
- 🤔 **Asks when unsure:** "Did you mean: 1. My App 2. Shop API 3. Claude desktop?" instead of guessing.
- 🔊 **Talks back:** "Opening Shop API", "Sorry, I didn't get that".
- 🚀 **Opens anything:** `.bat` launchers, installed apps (including Microsoft Store apps), websites.
- 🧩 **Config-driven:** a new command is a new entry in `config/commands.json`, no code change.
- 🛡️ **Fails gracefully:** a missing file, no microphone or broken audio gives a clear message and the assistant keeps running.

## How it works

```
speech or typing → text → closest known phrase → its target → open it → confirm out loud
```

| Step | Module | How |
|---|---|---|
| Listen | `assistant/speech_in.py` | Vosk turns microphone audio into text, limited to the words used in the commands (plus `[unk]` for anything else), which makes recognition much more accurate. |
| Understand | `assistant/matcher.py` | `rapidfuzz` (`token_sort_ratio`) compares the text with every phrase of every command and scores each 0–100. |
| Act | `assistant/actions.py` | `os.startfile` (same as a double-click) for scripts and apps, `webbrowser.open` for URLs. |
| Speak | `assistant/speech_out.py` | `pyttsx3` with the built-in Windows voices. |
| Glue | `main.py` | The terminal loop: read → match → act → reply. |

**Matching rules** (constants at the top of `assistant/matcher.py`):

| Best score | What happens |
|---|---|
| ≥ 80 and more than 5 points ahead of the runner-up | Run it |
| 50–79, or a near-tie | "Did you mean …?" with the top 3 |
| < 50 | "Sorry, I didn't get that" |

**Some decisions and trade-offs** (full list with rejected options in [docs/DECISIONS.md](docs/DECISIONS.md)):

- **Scorer picked by testing, not guessing:** four `rapidfuzz` scorers were compared on real inputs. `token_set_ratio` scored "open crm" 100 for *two different* CRM projects; `WRatio` scored "open the moon" 85 (enough to run a project). `token_sort_ratio` handled typos and word order with the clearest gap to the second-best match.
- **Ask instead of guess:** running the wrong project is worse than asking once, so near-ties always become suggestions.
- **Vosk over Whisper:** a fixed command list on a laptop CPU with no GPU — grammar-limited Vosk is fast, offline and accurate for that.
- **Real bugs, documented:** e.g. the text-to-speech library silently skipped every sentence after the first (found by timing the calls: 3 s vs 0.15 s). See [docs/BUGS.md](docs/BUGS.md).

## Stack

Python 3.11 · [Vosk](https://alphacephei.com/vosk/) (`vosk-model-small-en-us-0.15`) · sounddevice · rapidfuzz · pyttsx3 (Windows SAPI voices)

## Run it locally

Requires Windows and Python 3.11+.

```powershell
git clone https://github.com/ashwinramesh972/voice-assistant.git
cd voice-assistant
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy config\commands.example.json config\commands.json
```

1. **Speech model (~40 MB, not in the repo):** download `vosk-model-small-en-us-0.15.zip` from https://alphacephei.com/vosk/models and unzip it so you have `models\vosk-model-small-en-us-0.15\`.
2. **Your commands:** edit `config/commands.json` to point at your own scripts, apps and websites (it's gitignored, so your paths stay local).
3. **Run:**

   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

   Press **Enter** on an empty line to speak, or type a command. `help` lists commands; `exit` or Ctrl+C quits.

**Optional:**
- Desktop shortcut: `powershell -ExecutionPolicy Bypass -File scripts\create_shortcut.ps1`
- Hear the installed voices: `.\.venv\Scripts\python.exe -m assistant.speech_out`, then set `VOICE_NAME` in `assistant/speech_out.py`.

**Tests:** no automated test suite yet.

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

- **Abbreviations:** made-up project abbreviations may not be in the speech model's vocabulary (Vosk skips them; with `SetLogLevel(0)` it logs "Ignoring word missing in vocabulary"). The model knows single letters, so add a spoken-letter phrase such as `"open x y z"`.
- **Store apps** have no `.exe` path: find the app ID with `Get-StartApps` in PowerShell and use `shell:AppsFolder\<AppID>`.

## Project layout

```
voice-assistant/
  main.py                    entry point: the terminal loop
  config/
    commands.example.json    example commands (copy to commands.json)
  assistant/
    config.py                loads and checks the commands file
    matcher.py               fuzzy matching + suggestions
    actions.py               run / app / url handlers
    speech_in.py             listening (Vosk)
    speech_out.py            speaking (pyttsx3)
  scripts/
    create_shortcut.ps1      Desktop shortcut
  docs/
    DECISIONS.md             design decisions: chosen, rejected, why
    BUGS.md                  real bugs: symptom, cause, fix, lesson
```

## How it was built

Built step by step with AI pair programming ([Claude Code](https://claude.com/claude-code)): I made the design decisions, reviewed and explained back every module, and practised debugging on both real and deliberately planted bugs. Each step was tested before moving on.

---

Built by **Ashwin P** · [Portfolio](https://ashwin-p.vercel.app/)
