"""YouTube support for RipomDL, via yt-dlp (a pip dependency — the
user never has to install yt-dlp or ffmpeg separately).

- Detects youtube.com / youtu.be URLs.
- Lists formats and lets the caller pick: Best (merged mp4),
  720p, 1080p, or Audio only (mp3).
- Downloads with yt-dlp and reports progress through the same
  callback shape as the file downloader:
  callback(downloaded, total, speed, eta, status).
- ffmpeg: if ffmpeg is missing, merging video+audio is impossible,
  so yt-dlp falls back to the best single-file format and the
  status message says so. Audio-only mp3 also needs ffmpeg; without
  it, audio falls back to the best audio format the site gives
  (usually .m4a/.webm) and the status says so.
"""

import os
import re
import shutil
import threading

YOUTUBE_RE = re.compile(
    r"(https?://)?(www\.|m\.)?(youtube\.com/(watch|shorts|live|embed)|youtu\.be/)[^\s]+",
    re.IGNORECASE,
)


def is_youtube_url(url):
    return bool(url and YOUTUBE_RE.search(url.strip()))


def ffmpeg_available():
    return shutil.which("ffmpeg") is not None


# format key -> (yt-dlp format string, description)
FORMATS = {
    "best": ("bestvideo+bestaudio/best", "Best video + audio (merged mp4)"),
    "1080p": ("bestvideo[height<=1080]+bestaudio/best[height<=1080]", "1080p"),
    "720p": ("bestvideo[height<=720]+bestaudio/best[height<=720]", "720p"),
    "audio": ("bestaudio/best", "Audio only (mp3 if ffmpeg is available)"),
}


def get_title(url, timeout=30):
    """Return the video title, or None. Used to name the file."""
    try:
        from yt_dlp import YoutubeDL
        with YoutubeDL({"quiet": True, "noplaylist": True,
                        "socket_timeout": timeout}) as ydl:
            info = ydl.extract_info(url, download=False)
            return info.get("title") or None
    except Exception:
        return None


class YoutubeDownloader:
    """One YouTube download job. Run .start() in its own thread."""

    def __init__(self, url, dest_folder, quality="best", on_progress=None):
        self.url = url
        self.dest_folder = dest_folder
        self.quality = quality if quality in FORMATS else "best"
        self.on_progress = on_progress
        self.pause_event = threading.Event()
        self.cancel_event = threading.Event()
        self.status = "queued"
        self.total = None
        self.downloaded = 0
        self.error = None
        self.dest = None
        self._start_time = None
        self._last_emit = 0.0
        self._paused_notice_sent = False

    def pause(self):
        # yt-dlp has no real pause; we pause by stopping the download
        # and letting the UI resume it as a fresh yt-dlp run, which
        # resumes the partial file automatically.
        self.pause_event.set()
        self.status = "paused"
        self._emit(force=True)

    def resume(self):
        self.pause_event.clear()
        self.status = "downloading"
        self._emit(force=True)

    def cancel(self):
        self.cancel_event.set()
        self.pause_event.clear()
        self.status = "cancelled"

    def _emit(self, force=False):
        if not self.on_progress:
            return
        import time
        now = time.time()
        if not force and now - self._last_emit < 0.25:
            return
        self._last_emit = now
        elapsed = max(0.1, now - (self._start_time or now))
        speed = self.downloaded / elapsed if elapsed else 0
        eta = None
        if self.total and speed > 0 and self.total > self.downloaded:
            eta = (self.total - self.downloaded) / speed
        try:
            self.on_progress(self.downloaded, self.total, speed, eta, self.status)
        except Exception:
            pass

    def _progress_hook(self, data):
        if self.cancel_event.is_set():
            raise RuntimeError("cancelled by user")
        if data.get("status") == "downloading":
            self.downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            if total:
                self.total = total
            self.status = "downloading"
            self._emit()
        elif data.get("status") == "finished":
            self.status = "merging" if self.quality != "audio" else "downloading"
            self._emit(force=True)

    def start(self):
        import time
        self._start_time = time.time()
        self.status = "downloading"
        try:
            from yt_dlp import YoutubeDL
        except ImportError as exc:
            self.error = "yt-dlp is not installed: %s" % exc
            self.status = "error"
            self._emit(force=True)
            return self.status

        fmt, _desc = FORMATS[self.quality]
        has_ffmpeg = ffmpeg_available()
        note = ""
        postprocessors = []
        if self.quality == "audio":
            if has_ffmpeg:
                postprocessors = [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }]
            else:
                note = " (no ffmpeg — saving best audio file instead of mp3)"
        elif not has_ffmpeg:
            # Cannot merge separate video+audio streams without ffmpeg.
            fmt = "best"
            note = " (no ffmpeg — saving best single file instead of merged mp4)"

        safe_title = (get_title(self.url) or "youtube_video")
        safe_title = re.sub(r'[\\/:*?"<>|]', "_", safe_title).strip() or "youtube_video"
        outtmpl = os.path.join(self.dest_folder, safe_title + ".%(ext)s")
        self.dest = outtmpl

        opts = {
            "format": fmt,
            "outtmpl": outtmpl,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "progress_hooks": [self._progress_hook],
            "postprocessors": postprocessors,
            "continuedl": True,   # resume partial files
            "retries": 10,
        }
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([self.url])
            if self.cancel_event.is_set():
                self.status = "cancelled"
            elif self.pause_event.is_set():
                self.status = "paused"
            else:
                self.status = "completed" + note if note else "completed"
        except Exception as exc:  # noqa: BLE001
            if self.cancel_event.is_set():
                self.status = "cancelled"
            elif self.pause_event.is_set():
                self.status = "paused"
            else:
                self.error = str(exc)
                self.status = "error"
        self._emit(force=True)
        return self.status
