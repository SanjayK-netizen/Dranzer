# BLACK DRANZER — Personal Windows 11 AI Assistant

BLACK DRANZER is a JARVIS-inspired Windows 11 desktop AI assistant built with Python, PySide6, **NVIDIA NIM (`openai` SDK)**, **Google Gemini (`google-genai` SDK)**, SQLite, local offline Vosk wake-word detection, and Edge-TTS / Windows SAPI5 voice synthesis.

## Features
- **Dual Interfaces:**
  - Full-screen futuristic graphite-and-silver Dashboard (`F11` toggle) with rotating concentric HUD rings and reactive audio waveform.
  - Brushed-titanium Floating PC Bot with smoked-glass OLED visor, cursor-tracking eyes, blinking, aperture pulse, neural scan beam, 5-bar silver equalizer, taskbar edge roaming, and expandable Quick-Command Dock.
- **Dual AI Providers:**
  - **NVIDIA NIM (Default):** `https://integrate.api.nvidia.com/v1` with `nvidia/nemotron-3.5-super-vl-120b-a12b` (supports streaming, reasoning content separation, and image vision analysis).
  - **Google Gemini:** Official `google-genai` SDK with automatic 404 model fallback (`gemini-3.5-flash-lite` -> `gemini-3.5-flash` -> `gemini-3-flash-preview` -> `gemini-2.5-flash`).
- **Voice & Wake Word:**
  - Button-gated push-to-talk microphone capture (`sounddevice`, never continuously records).
  - Google STT (`SpeechRecognition`).
  - Neural British JARVIS voice (`en-GB-RyanNeural` via `edge-tts`) with automatic offline Windows SAPI5 (`pyttsx3`) fallback.
  - Opt-in offline wake-phrase detection (`vosk`) for **"Dranzer veliya vaaaa"** (with `"Dranzer"` retained as a fallback alias).
- **Social Media Studio:**
  - AI-assisted LinkedIn, X, Instagram, and YouTube post drafts with platform character counters.
  - Local SQLite content calendar for drafts and scheduled posts, due-post toast/voice reminders, Copy & Open Composer, and confirmation-gated optional X/LinkedIn/Instagram API publishing.
  - Scheduled posts are reminders, not automatic publishing; review and publish them yourself.
- **Focus Companion:**
  - Floating Bot offers 25-minute Focus, 50-minute Deep Work, and 5-minute Break timers, with a live countdown, progress arc, and completion alert.
  - Mini CPU/RAM halo reflects live resource usage, with context-aware low-battery/high-load/late-night prompts; timer commands include `start focus`, `start break`, and `stop timer`.
- **Optional Local Voice Matching:**
  - Enroll three microphone samples in Settings. MFCC/pitch matching runs locally before wake-up or transcription; only the aggregate profile is saved to the ignored `database/voiceprint.json`, never the recordings.
  - Relaxed/Balanced/Strict match thresholds are adjustable. This is a convenience filter, not secure authentication. Accepted push-to-talk audio is still sent to Google Speech Recognition for transcription.
- **Windows Integration:**
  - Off-thread telemetry (CPU, RAM, disk, battery, Wi-Fi/network, uptime, top memory processes).
  - Low-battery alert (`<=20%`), system tray notifications, single-instance guard, global hotkey (`Ctrl + Alt + A`), and Windows auto-start toggle.
  - Allowlisted apps, folders, settings panes, audio controls, web shortcuts, on-demand clipboard summary, active window inspection, and confirmation-gated power controls.
- **Memory & Timers:**
  - Thread-safe SQLite database storing conversations, preferences, personal notes, and countdown reminders with toast + voice alerts.

## Setup (Windows 11 PowerShell)

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
.\.venv\Scripts\pip install -r requirements.txt

# 3. Configure your API key(s) securely in .env
Copy-Item .env.example .env
notepad .env
# Add NVIDIA_API_KEY=... (and/or GEMINI_API_KEY=...)
```

## Optional: Offline "Dranzer veliya vaaaa" Wake-Word Model
```powershell
.\.venv\Scripts\python.exe -c "import zipfile, urllib.request; from pathlib import Path; d = Path('assets/models'); d.mkdir(parents=True, exist_ok=True); z = d / 'vosk.zip'; urllib.request.urlretrieve('https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip', z); zipfile.ZipFile(z).extractall(d); z.unlink(); print('Vosk model ready!')"
```

## Launch BLACK DRANZER
- **Background Mode (No CMD window):** Double-click `Start_BLACK_DRANZER.bat`
- **PowerShell (with logs):** `.\.venv\Scripts\python.exe main.py`
- **Global Shortcut:** `Ctrl + Alt + A` toggles the Floating PC Bot anywhere on Windows.
- **Full-Screen:** Press `F11` in the Dashboard.
- **Wake Word:** Enable wake-word listening, then say **“Dranzer veliya vaaaa”** (or **“Dranzer”** as a fallback alias).
- **Voice Matching:** Settings → Enroll My Voice...; turn the offline wake listener off while enrolling. Enable **Only My Voice** and choose the match sensitivity. Clear the stored profile from Settings at any time.
- **Quit Completely:** Right-click tray icon -> `Quit BLACK DRANZER`.

## Social Media Studio
Open **Social Studio** in the Dashboard, choose a platform and topic, then generate or edit the draft. Character limits are shown live. Save drafts locally, schedule a future reminder, or use **Copy & Open Composer** to review the post on the platform.

Direct API publishing is optional and requires your own platform credentials in `.env`:
- X: `X_ACCESS_TOKEN` with permission to create posts.
- LinkedIn: `LINKEDIN_ACCESS_TOKEN`, `LINKEDIN_AUTHOR_URN`, and a currently supported `LINKEDIN_VERSION`.
- Instagram: `IG_USER_ID`, `IG_ACCESS_TOKEN`, and the supported `IG_GRAPH_API_VERSION`; publishing requires a publicly reachable image URL.

The app asks for confirmation before each API publish. YouTube posts open YouTube Studio for manual publishing. Due scheduled posts only trigger a reminder; the app never publishes them unattended. Keep API tokens private and never commit `.env`.

## Focus Timer
Right-click the Floating PC Bot to start a 25-minute Focus, 50-minute Deep Work, or 5-minute Break timer. You can also type `start focus`, `start deep work`, `start break`, or `stop timer` in the Dashboard or Bot dock. The Bot displays a countdown and progress arc; completion triggers a toast and voice alert.

## Run Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

## Security Notes
- `.env` is gitignored and never overwritten.
- API keys are masked in logs/summaries, redacted from errors, and blocked from SQLite.
- Zero arbitrary shell execution; consequential actions (Task Manager, Terminal, Lock, Sleep, Shutdown, Restart) require explicit confirmation modals.
- Before sharing as a ZIP, exclude `.env`, `database/*.db*`, `database/voiceprint.json`, `.venv/`, and `__pycache__/`.
