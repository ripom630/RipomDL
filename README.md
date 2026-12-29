# RipomDL

A free personal download manager for Windows — an IDM alternative
built just for Ripom. Files and YouTube videos, fast multi-part
downloading, pause / resume. No account, no ads, no telemetry.

## Features

- **Fast downloads** — files are split into 8 parts (changeable:
  4 / 8 / 12 / 16) and downloaded in parallel with HTTP Range
  headers, IDM-style. Falls back to a single connection when a
  server does not support ranges.
- **Pause / resume** — pause any download, close the app, open it
  again later and resume. Progress is saved to a `.ripomdl.json`
  state file next to the download, so resume works across restarts.
- **YouTube videos** — paste a youtube.com / youtu.be link and pick
  a quality: Best (merged mp4), 1080p, 720p, or Audio only (mp3).
  Downloads use yt-dlp, which is bundled as a pip dependency —
  you never install yt-dlp yourself.
- **ffmpeg note** — merging video + audio into one mp4, and making
  mp3 audio, needs ffmpeg. If ffmpeg is not on your PC, RipomDL
  downloads the best single-file format instead and says so in the
  download status. To get merging + mp3, install ffmpeg once
  (for example `winget install Gyan.FFmpeg`) and restart RipomDL.
- **Download list** — file name, size, %, speed, ETA and status,
  with Pause / Resume / Cancel / Remove per download, and an
  Open Folder button.
- **Settings** — download folder (default: your Windows Downloads
  folder) and max connections, saved between runs.
- **Chrome extension** — right-click any link, video or audio and
  choose "Download with RipomDL", or use the popup. See below.
- **Clean dark UI** — a normal desktop window. No island, no pill.

## How to use (the exe)

1. Download `RipomDL.exe` from Releases.
2. Double-click it to run. No Python needed.
3. Paste a file link or a YouTube link in the box at the top,
   pick the YouTube quality if it is a video, and click
   **Add Download**.
4. Select a download in the list to Pause, Resume, Cancel or
   Remove it. **Open Folder** opens your download folder.

Windows SmartScreen will warn because the exe is unsigned —
click **More info → Run anyway**.

## Chrome extension

The extension sends links from Chrome to the RipomDL app. The app
must be running for it to work — it listens on
`http://127.0.0.1:8765` on your own PC only.

**Install it:**

1. Open `chrome://extensions` in Chrome.
2. Turn on **Developer mode** (top-right switch).
3. Click **Load unpacked**.
4. Pick the `extension` folder from this project.
5. Keep RipomDL running — the extension talks to the app on
   your own computer only.

**Use it:**

- Right-click a link, video, audio or page → **Download with RipomDL**.
- Or click the RipomDL icon in the toolbar: it shows the current
  tab's URL and a **Download with RipomDL** button, plus whether
  the app is running.
- **"Intercept all downloads"** (in the popup, off by default):
  when on, Chrome downloads are cancelled and sent to RipomDL
  instead. Leave it off unless you want RipomDL to handle
  everything.

If the extension says "RipomDL is not running", open the app first.

## Build it yourself (Windows)

```
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name RipomDL main.py
```

Or run `build_exe.bat`. The exe lands in `dist\RipomDL.exe`.
GitHub Actions builds the same exe on every push to `main` and
publishes it as release `v1.0.0` (see
`.github/workflows/build-exe.yml`).

## Files

- `main.py` — tkinter window, dark theme, download list, settings.
- `downloader.py` — multi-part segmented downloader, pause/resume
  state, Range fallback.
- `youtube.py` — YouTube support via yt-dlp, quality picker,
  ffmpeg fallback.
- `server.py` — tiny local HTTP server (127.0.0.1:8765) for the
  Chrome extension: `POST /add`, `GET /ping`.
- `extension/` — Chrome extension (Manifest V3): `manifest.json`,
  `background.js`, `popup.html`, `popup.js`.
- `requirements.txt` — requests, yt-dlp, PyInstaller.
- `build_exe.bat` — one-command Windows build.
- `.github/workflows/build-exe.yml` — GitHub Actions build + release.

## Notes

- Built with Python 3.12 + tkinter only (plus requests and yt-dlp).
  No Electron, no web view.
- **Not tested on Windows yet** — the code was syntax-checked on
  Linux only. Multi-part downloading, pause/resume, YouTube
  downloads and the exe build still need testing on a Windows PC.
