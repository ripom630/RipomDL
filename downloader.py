"""RipomDL — multi-part segmented file downloader.

Features:
- HEAD request to get total size and check Accept-Ranges support.
- Splits the file into N parts (default 8) and downloads them in
  parallel threads with HTTP Range headers, for IDM-style speed.
- Saves progress to a .json state file next to the download, so a
  download can be paused and resumed even after the app is closed.
- Falls back to a single-thread download when the server does not
  support ranges, or when the size is unknown.
- Pause / resume / cancel via threading.Event flags.
- Progress callback reports (downloaded_bytes, total_bytes,
  speed_bytes_per_sec, eta_seconds, status).
"""

import json
import os
import threading
import time

import requests

# Part files are stored as "<dest>.part0", "<dest>.part1", ...
# The state file is "<dest>.ripomdl.json".


def _part_path(dest, index):
    return "%s.part%d" % (dest, index)


def _state_path(dest):
    return dest + ".ripomdl.json"


def _load_state(dest):
    path = _state_path(dest)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def _save_state(dest, state):
    try:
        with open(_state_path(dest), "w", encoding="utf-8") as f:
            json.dump(state, f)
    except Exception:
        pass


def _remove_state(dest):
    for suffix in (".ripomdl.json",):
        try:
            os.remove(dest + suffix)
        except OSError:
            pass


def probe(url, timeout=15):
    """Return (total_bytes_or_None, supports_ranges_bool, filename_hint)."""
    try:
        resp = requests.head(url, allow_redirects=True, timeout=timeout)
        resp.raise_for_status()
        total = resp.headers.get("Content-Length")
        total = int(total) if total and total.isdigit() else None
        ranges = "bytes" in resp.headers.get("Accept-Ranges", "").lower()
        name = None
        disp = resp.headers.get("Content-Disposition", "")
        if "filename=" in disp:
            name = disp.split("filename=", 1)[1].strip().strip('"').strip("'")
        return total, ranges, name
    except Exception:
        return None, False, None


class FileDownloader:
    """One download job. Run .start() in its own thread."""

    def __init__(self, url, dest, connections=8, on_progress=None):
        self.url = url
        self.dest = dest
        self.connections = max(1, int(connections))
        self.on_progress = on_progress  # callback(downloaded, total, speed, eta, status)
        self.pause_event = threading.Event()   # set = paused
        self.cancel_event = threading.Event()  # set = cancelled
        self.status = "queued"
        self.total = None
        self.downloaded = 0
        self._lock = threading.Lock()
        self._start_time = None
        self._last_emit = 0.0
        self.error = None

    # -- public controls -------------------------------------------------
    def pause(self):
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

    # -- progress ---------------------------------------------------------
    def _emit(self, force=False):
        if not self.on_progress:
            return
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

    def _wait_if_paused(self):
        while self.pause_event.is_set() and not self.cancel_event.is_set():
            time.sleep(0.1)
            self._emit()

    # -- main entry -------------------------------------------------------
    def start(self):
        self._start_time = time.time()
        self.status = "downloading"
        try:
            total, ranges, _name = probe(self.url)
            self.total = total
            if total and ranges and self.connections > 1 and total > 1024 * 1024:
                self._download_multipart(total)
            else:
                self._download_single(total)
            if self.cancel_event.is_set():
                self.status = "cancelled"
            elif self.status != "error":
                self.status = "completed"
                self._cleanup_parts()
        except Exception as exc:  # noqa: BLE001 - report any failure
            self.error = str(exc)
            self.status = "error"
        finally:
            self._emit(force=True)
        return self.status

    # -- single-thread download (fallback / unknown size) -----------------
    def _download_single(self, total):
        state = _load_state(self.dest)
        start = 0
        if state and state.get("mode") == "single":
            start = int(state.get("downloaded", 0))
        mode = "ab" if start > 0 else "wb"
        headers = {}
        if start > 0:
            headers["Range"] = "bytes=%d-" % start
        with requests.get(self.url, headers=headers, stream=True, timeout=30) as resp:
            resp.raise_for_status()
            if total is None:
                length = resp.headers.get("Content-Length")
                self.total = int(length) + start if length and length.isdigit() else None
            self.downloaded = start
            with open(self.dest, mode) as f:
                for chunk in resp.iter_content(chunk_size=64 * 1024):
                    if self.cancel_event.is_set():
                        return
                    self._wait_if_paused()
                    if not chunk:
                        continue
                    f.write(chunk)
                    with self._lock:
                        self.downloaded += len(chunk)
                    _save_state(self.dest, {
                        "mode": "single", "downloaded": self.downloaded,
                        "total": self.total, "url": self.url,
                    })
                    self._emit()
        _remove_state(self.dest)

    # -- multi-part download ----------------------------------------------
    def _download_multipart(self, total):
        parts = self.connections
        part_size = total // parts
        state = _load_state(self.dest)
        done = [0] * parts
        if state and state.get("mode") == "multi" and len(state.get("done", [])) == parts:
            done = [int(x) for x in state["done"]]
        self.downloaded = sum(done)

        threads = []
        errors = []

        def worker(index):
            start = index * part_size
            end = total - 1 if index == parts - 1 else (index + 1) * part_size - 1
            start += done[index]
            if start > end:
                return
            headers = {"Range": "bytes=%d-%d" % (start, end)}
            try:
                with requests.get(self.url, headers=headers, stream=True, timeout=30) as resp:
                    resp.raise_for_status()
                    with open(_part_path(self.dest, index), "ab") as f:
                        for chunk in resp.iter_content(chunk_size=64 * 1024):
                            if self.cancel_event.is_set():
                                return
                            self._wait_if_paused()
                            if not chunk:
                                continue
                            f.write(chunk)
                            with self._lock:
                                done[index] += len(chunk)
                                self.downloaded += len(chunk)
                            _save_state(self.dest, {
                                "mode": "multi", "done": done,
                                "total": total, "url": self.url,
                                "parts": parts,
                            })
                            self._emit()
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    errors.append(str(exc))

        for i in range(parts):
            t = threading.Thread(target=worker, args=(i,), daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join()

        if self.cancel_event.is_set():
            return
        if errors:
            raise RuntimeError(errors[0])
        if self.downloaded < total:
            raise RuntimeError("Download incomplete: %d of %d bytes" % (self.downloaded, total))

        # Merge parts in order.
        with open(self.dest, "wb") as out:
            for i in range(parts):
                with open(_part_path(self.dest, i), "rb") as pf:
                    while True:
                        chunk = pf.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
        _remove_state(self.dest)

    def _cleanup_parts(self):
        for i in range(self.connections):
            try:
                os.remove(_part_path(self.dest, i))
            except OSError:
                pass


def guess_filename(url, dest_folder):
    """Best-effort file name from the URL, without downloading."""
    name = url.rstrip("/").split("/")[-1].split("?")[0].split("#")[0]
    name = name or "download"
    if "." not in name:
        name += ".bin"
    # Avoid overwriting an existing file.
    base, ext = os.path.splitext(name)
    candidate = os.path.join(dest_folder, name)
    n = 1
    while os.path.exists(candidate) or os.path.exists(candidate + ".ripomdl.json"):
        candidate = os.path.join(dest_folder, "%s (%d)%s" % (base, n, ext))
        n += 1
    return candidate
