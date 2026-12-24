# Fab Voice Studio

A Windows desktop app that turns Bangla and English scripts into speech, for voice-overs, audiobooks and video.

[![Tests](https://github.com/Safiqultuhin055/Fab-Voice-Studio/actions/workflows/tests.yml/badge.svg)](https://github.com/Safiqultuhin055/Fab-Voice-Studio/actions/workflows/tests.yml)

![The Studio screen: a Bangla script on the left, suggestions from the script helper on the right](docs/screenshots/helper-light.png)

- **Five speech engines:** Edge TTS, Piper (offline), Google Gemini, ElevenLabs and Azure Speech. In hybrid mode the app offers an offline voice when the online one fails.
- **Bangla read correctly:** years, dates, money, phone numbers and short forms are spoken the way people say them.
- **Script helper:** finds bookish Bangla and suggests how a person would say it.
- **Paragraph by paragraph:** change one paragraph and only that one is made again. Older takes are kept.
- **Export** as MP3, WAV, SRT or VTT, with even loudness and word-by-word timing where the engine gives it.

## Run it

You need Windows 10 or 11, Python 3.12 or later, and `ffmpeg` on PATH (`winget install Gyan.FFmpeg`).

```powershell
git clone https://github.com/Safiqultuhin055/Fab-Voice-Studio.git
cd Fab-Voice-Studio
.\setup.bat      # once: makes two virtual environments and installs the pinned packages
.\run.bat        # every time
```

**As an installed app:** `packaging\build.py` makes `dist\FabVoiceStudio-Setup-1.0.0.exe`, see [Work on it](#work-on-it). The installer needs no administrator password and no Python. Windows may warn that the publisher is unknown, because the installer is not code-signed.

## Use it

1. Write or paste a script. A blank line starts a new paragraph.
2. Press **Generate speech** (Ctrl+Enter). Only new or changed paragraphs are made. A bar above the button shows how many percent is done, and each paragraph shows its own percent. Gemini, ElevenLabs and Azure send a paragraph in one piece, so with them the percent moves once per paragraph.
   A new Bangla script starts with the voice Brian and the preset **Bangla conversation**.
   For lively YouTube-style Bangla, choose the preset **Bangla content audio** (Pradeep). For Bangla that sounds like a person chatting, choose **Bangla conversation** (Brian). Each sets voice, speed, pitch and pauses together.
   Write the way people talk: short sentences, commas where you would breathe, and real question marks. The voice follows them.
   For Bangla, the **Helper** tab beside the script finds what does not sound spoken: old written forms (*তাহার → তার*), bookish words (*প্রদান করা → দেওয়া*), sentences over 18 words, and missing commas, question marks and full stops. Press **Use**, **Show** or **Skip** on each one. Undo takes a change back, and a skipped one stays away in that script.
3. Listen, then **Export** (Ctrl+E) as MP3, WAV, SRT or VTT.

| Key | Does |
|---|---|
| Ctrl+Enter | Generate, or stop |
| Ctrl+K | Choose a voice |
| Space | Play or pause, when no text box has the cursor |
| Ctrl+E, Ctrl+S | Export, save |
| Ctrl+Z, Ctrl+Y | Undo, redo |
| Alt+Up, Alt+Down | Move the paragraph |

## Engines

| Engine | Needs | Your text goes to | Word highlight |
|---|---|---|---|
| Edge TTS | Internet | Microsoft | Each word |
| Piper | One download in Settings | Nobody, it stays on the PC | Each sentence |
| Google Gemini | Internet and your key (free tier, then paid) | Google | None |
| ElevenLabs | Internet and your key (paid) | ElevenLabs | Each word |
| Azure Speech | Internet, your key and region | Microsoft Azure | Whole paragraph |

**Before you sell the app or audio made with it:** Edge TTS is an unofficial route to Microsoft's voices. Azure Speech is the licensed way to use the same voices. The Bangla Piper voices require a credit line; **Settings, Copy audio credits** gives you the text.

**Voices that talk like a person in Bangla:** five of the Edge voices marked *multilingual* (Andrew, Brian, Ava, Emma, William) also speak Bangla. They are in the Bangla voice list with the note *Speaks Bangla*. With Google Gemini you can also choose how it is said: chatty, excited, calm and so on.

**The script helper** works on the PC and sends nothing. It follows fixed rules and word lists and does not understand meaning, so read each suggestion before you use it. For a long sentence with no safe place to break, it only points; you decide where to cut.

**Google Gemini's free tier is not private:** Google may use the text and audio to improve its products, and people may read them. Do not send private scripts with a free key.

Keys are kept in Windows Credential Manager, never in a file or the log.

## Where things are

Scripts, takes, the library and downloaded voices are in `%LOCALAPPDATA%\FabVoiceStudio`. Updating or uninstalling the app does not touch them. Set `FAB_VOICE_HOME` to keep them somewhere else. Exports go to `Music\Fab Voice Studio` unless you change it.

## Work on it

```powershell
.\.venv\Scripts\python.exe -m pytest                 # no internet needed
.\.venv\Scripts\python.exe -m pytest -m live         # real services; engines without a key are skipped
.\.venv\Scripts\ruff.exe check src tests packaging
.\.venv\Scripts\mypy.exe
.\.venv\Scripts\python.exe packaging\build.py        # app folder and installer in dist\ (needs NSIS)
```

`"Fab Voice Studio.exe" --check report.json` tests an installed copy without opening a window.

| Folder | Holds |
|---|---|
| `src/fab_voice_studio/text` | Reading numbers, dates and money aloud; sentences; matching timings to words; the script helper's rules (`spoken.py`) |
| `src/fab_voice_studio/engines` | One file per speech service, all with the same interface |
| `src/fab_voice_studio/services` | Generation, voices, hybrid rules, export, library |
| `src/fab_voice_studio/audio` | Trimming, loudness, joining, subtitles |
| `src/fab_voice_studio/storage` | SQLite database |
| `src/fab_voice_studio/ui` | The window (PySide6) |
| `workers/piper_worker` | Piper, run as a separate program because it is GPL |
| `packaging` | Release build and installer |
| `docs/screenshots` | Every screen in light and dark |
| `prototype` | The clickable design the app was built from. Open `index.html` in a browser |

To add an engine, implement `SpeechEngine` in `engines/base.py`, list it in `context.py`, and add it to `tests/contract`. The interface draws its controls from the engine's `Capabilities`.

`Masterprompt_v2.md` is the specification. `Masterprompt.txt` is the first version of it.

## Where the app differs from the specification

- **Loudness** is measured, corrected and measured again, instead of using FFmpeg's `loudnorm` filter. This keeps word timings exact, and changing the target needs no new speech.
- **Deleting from the Library** moves the file to the Recycle Bin once Undo has expired, not at the moment of deletion.
- **Edge TTS** gets two requests at a time, not three. It starts dropping connections when many arrive close together.
- **Word times** are lined up with the sound after each request, because Edge reports Bangla words about 0.1 s early.
- **Voice pitch** was measured again with the app's own method, so some Hz values differ slightly from the specification's table.

## Licence

© 2026 DBL Digital. No open-source licence has been chosen, so the usual copyright rules apply to the app's own code. The Piper worker is GPL-3.0-or-later. Other parts keep their own licences, listed in [NOTICE.md](NOTICE.md).
