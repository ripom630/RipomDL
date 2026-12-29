"""RipomDL — a personal IDM alternative for Windows.

Files + YouTube videos, fast multi-part download, pause / resume.
Clean dark window UI (no island, no pill).

Run:  python main.py
Exe:  build with build_exe.bat / GitHub Actions — no Python needed.
"""

import json
import os
import platform
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from downloader import FileDownloader, guess_filename
from youtube import FORMATS, YoutubeDownloader, is_youtube_url

try:
    from server import PORT, start_server
    HAVE_SERVER = True
except Exception:
    HAVE_SERVER = False
    PORT = 8765

# ---------------------------------------------------------------- theme
BG = "#1a1d23"
PANEL = "#23272f"
CARD = "#2b303a"
TEXT = "#e8eaed"
MUTED = "#9aa0a6"
ACCENT = "#4f8cff"
ACCENT_DARK = "#3a6fd8"
GREEN = "#34a853"
RED = "#ea4335"
BORDER = "#3a4048"

APP_NAME = "RipomDL"
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".ripomdl-settings.json")


def default_download_folder():
    home = os.path.expanduser("~")
    for candidate in (os.path.join(home, "Downloads"), home):
        if os.path.isdir(candidate):
            return candidate
    return home


def load_settings():
    settings = {"download_folder": default_download_folder(), "connections": 8}
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            settings.update(saved)
    except Exception:
        pass
    if not os.path.isdir(settings.get("download_folder", "")):
        settings["download_folder"] = default_download_folder()
    try:
        settings["connections"] = max(1, min(16, int(settings.get("connections", 8))))
    except Exception:
        settings["connections"] = 8
    return settings


def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f)
    except Exception:
        pass


def fmt_size(n):
    if n is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%.1f TB" % n


def fmt_speed(bps):
    if not bps:
        return "—"
    return fmt_size(bps) + "/s"


def fmt_eta(seconds):
    if seconds is None:
        return "—"
    seconds = int(seconds)
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm %02ds" % (seconds // 60, seconds % 60)
    return "%dh %02dm" % (seconds // 3600, (seconds % 3600) // 60)


# ---------------------------------------------------------------- job
class Job:
    """One row in the download list."""

    def __init__(self, url, kind, dest, worker, quality=""):
        self.url = url
        self.kind = kind  # "file" or "youtube"
        self.dest = dest
        self.worker = worker
        self.quality = quality
        self.name = os.path.basename(dest) if dest else url
        self.total = None
        self.downloaded = 0
        self.speed = 0
        self.eta = None
        self.status = "queued"
        self.thread = None


# ---------------------------------------------------------------- app
class RipomDLApp:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.jobs = []          # list[Job]
        self.ui_queue = queue.Queue()
        self.server = None

        root.title(APP_NAME + " — Download Manager")
        root.geometry("920x560")
        root.minsize(760, 420)
        root.configure(bg=BG)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG, foreground=TEXT,
                        font=("Segoe UI", 15, "bold"))
        style.configure("TButton", background=CARD, foreground=TEXT,
                        borderwidth=1, relief="flat", padding=(10, 6),
                        font=("Segoe UI", 10))
        style.map("TButton", background=[("active", "#3a4048")])
        style.configure("Accent.TButton", background=ACCENT, foreground="white",
                        font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", ACCENT_DARK)])
        style.configure("TEntry", fieldbackground=CARD, foreground=TEXT,
                        borderwidth=1, insertcolor=TEXT, padding=6)
        style.configure("TCombobox", fieldbackground=CARD, foreground=TEXT,
                        background=CARD, padding=4)
        style.configure("Treeview", background=CARD, foreground=TEXT,
                        fieldbackground=CARD, rowheight=28,
                        borderwidth=0, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background=PANEL, foreground=TEXT,
                        font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.map("Treeview", background=[("selected", "#3d4a5c")])
        style.configure("Horizontal.TProgressbar", background=ACCENT,
                        troughcolor=PANEL, borderwidth=0)

        # -- header ------------------------------------------------------
        header = ttk.Frame(root)
        header.pack(fill="x", padx=16, pady=(14, 4))
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(side="left")
        self.server_label = ttk.Label(
            header, text="Extension server: starting…", style="Muted.TLabel")
        self.server_label.pack(side="right", pady=4)

        ttk.Label(root, text="Fast multi-part downloads with pause / resume — files and YouTube videos.",
                  style="Muted.TLabel").pack(anchor="w", padx=16)

        # -- add bar -----------------------------------------------------
        add = ttk.Frame(root)
        add.pack(fill="x", padx=16, pady=10)
        self.url_entry = ttk.Entry(add, font=("Segoe UI", 11))
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.url_entry.insert(0, "Paste a file link or YouTube link here…")
        self.url_entry.bind("<FocusIn>", self._clear_placeholder)
        self.url_entry.bind("<Return>", lambda _e: self.add_download())

        self.quality_var = tk.StringVar(value="best")
        quality_box = ttk.Combobox(add, textvariable=self.quality_var,
                                   values=list(FORMATS.keys()), width=8,
                                   state="readonly")
        quality_box.pack(side="left", padx=(8, 0))
        ttk.Label(add, text="YouTube quality", style="Muted.TLabel").pack(side="left", padx=(4, 0))

        ttk.Button(add, text="Add Download", style="Accent.TButton",
                   command=self.add_download).pack(side="left", padx=(10, 0))

        # -- list --------------------------------------------------------
        cols = ("name", "size", "progress", "speed", "eta", "status")
        self.tree = ttk.Treeview(root, columns=cols, show="headings", selectmode="browse")
        for col, heading, width in (
                ("name", "File", 300), ("size", "Size", 90),
                ("progress", "%", 70), ("speed", "Speed", 110),
                ("eta", "ETA", 80), ("status", "Status", 150)):
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor="w" if col == "name" else "center")
        self.tree.pack(fill="both", expand=True, padx=16)

        self.progress = ttk.Progressbar(root, orient="horizontal", mode="determinate",
                                        style="Horizontal.TProgressbar")
        self.progress.pack(fill="x", padx=16, pady=(6, 0))

        # -- buttons -----------------------------------------------------
        btns = ttk.Frame(root)
        btns.pack(fill="x", padx=16, pady=10)
        for label, cmd in (("Pause", self.pause_selected),
                           ("Resume", self.resume_selected),
                           ("Cancel", self.cancel_selected),
                           ("Remove", self.remove_selected),
                           ("Open Folder", self.open_folder)):
            ttk.Button(btns, text=label, command=cmd).pack(side="left", padx=(0, 8))

        settings = ttk.Frame(root)
        settings.pack(fill="x", padx=16, pady=(0, 14))
        ttk.Label(settings, text="Download folder:", style="Muted.TLabel").pack(side="left")
        self.folder_label = ttk.Label(settings, text=self.settings["download_folder"],
                                      style="Muted.TLabel")
        self.folder_label.pack(side="left", padx=(6, 0))
        ttk.Button(settings, text="Change…", command=self.change_folder).pack(side="left", padx=(8, 0))
        ttk.Label(settings, text="Connections:", style="Muted.TLabel").pack(side="left", padx=(16, 0))
        self.conn_var = tk.StringVar(value=str(self.settings["connections"]))
        conn_box = ttk.Combobox(settings, textvariable=self.conn_var,
                                values=["4", "8", "12", "16"], width=4, state="readonly")
        conn_box.pack(side="left", padx=(4, 0))
        conn_box.bind("<<ComboboxSelected>>", self._save_connections)

        # -- local server for the Chrome extension -----------------------
        if HAVE_SERVER:
            try:
                self.server = start_server(
                    lambda url: self.ui_queue.put(("add_url", url)))
                self.server_label.config(
                    text="Extension server: running on 127.0.0.1:%d" % PORT)
            except Exception as exc:  # noqa: BLE001
                self.server_label.config(text="Extension server: failed (%s)" % exc)
        else:
            self.server_label.config(text="Extension server: unavailable")

        self.root.after(200, self._pump_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- helpers ---------------------------------------------------------
    def _clear_placeholder(self, _event=None):
        if self.url_entry.get() == "Paste a file link or YouTube link here…":
            self.url_entry.delete(0, "end")

    def _save_connections(self, _event=None):
        try:
            self.settings["connections"] = int(self.conn_var.get())
            save_settings(self.settings)
        except ValueError:
            pass

    def _on_close(self):
        save_settings(self.settings)
        self.root.destroy()

    def _pump_queue(self):
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "add_url":
                    self.url_entry.delete(0, "end")
                    self.url_entry.insert(0, payload)
                    self.add_download()
                elif kind == "progress":
                    job = payload
                    self._refresh_row(job)
        except queue.Empty:
            pass
        self.root.after(200, self._pump_queue)

    def _refresh_row(self, job):
        try:
            idx = self.jobs.index(job)
        except ValueError:
            return
        item = self.tree.get_children()[idx]
        pct = ""
        if job.total:
            pct = "%.1f%%" % (100.0 * job.downloaded / job.total)
            self.progress["value"] = 100.0 * job.downloaded / job.total
        self.tree.item(item, values=(
            job.name, fmt_size(job.total), pct,
            fmt_speed(job.speed), fmt_eta(job.eta), job.status))

    # -- downloads -------------------------------------------------------
    def add_download(self, url=None):
        url = (url or self.url_entry.get() or "").strip()
        if not url or url.startswith("Paste a file"):
            messagebox.showinfo(APP_NAME, "Paste a download link first.")
            return
        if not url.startswith("http"):
            url = "https://" + url
        folder = self.settings["download_folder"]

        if is_youtube_url(url):
            worker = YoutubeDownloader(url, folder, quality=self.quality_var.get())
            job = Job(url, "youtube", "", worker, quality=self.quality_var.get())
            job.name = "YouTube video — " + url.split("?")[0].split("/")[-1][:40]
            worker.on_progress = lambda d, t, s, e, st, j=job: self._on_progress(j, d, t, s, e, st)
        else:
            dest = guess_filename(url, folder)
            worker = FileDownloader(url, dest, connections=self.settings["connections"])
            job = Job(url, "file", dest, worker)
            job.name = os.path.basename(dest)
            worker.on_progress = lambda d, t, s, e, st, j=job: self._on_progress(j, d, t, s, e, st)

        self.jobs.append(job)
        self.tree.insert("", "end", values=(job.name, "—", "", "—", "—", "queued"))
        job.thread = threading.Thread(target=self._run_job, args=(job,), daemon=True)
        job.thread.start()
        self.url_entry.delete(0, "end")

    def _on_progress(self, job, downloaded, total, speed, eta, status):
        job.downloaded = downloaded
        job.total = total
        job.speed = speed
        job.eta = eta
        job.status = status
        if job.kind == "youtube" and job.worker.dest:
            base = os.path.basename(job.worker.dest)
            if base and not base.startswith("youtube"):
                job.name = base.replace(".%(ext)s", "")
        self.ui_queue.put(("progress", job))

    def _run_job(self, job):
        job.status = "downloading"
        job.worker.start()
        job.status = job.worker.status
        if job.status.startswith("completed") and job.kind == "youtube":
            job.status = job.worker.status
        self.ui_queue.put(("progress", job))
        if job.worker.error:
            self.ui_queue.put(("progress", job))

    # -- selected-row actions --------------------------------------------
    def _selected_job(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo(APP_NAME, "Select a download first.")
            return None
        return self.jobs[self.tree.index(sel[0])]

    def pause_selected(self):
        job = self._selected_job()
        if job:
            job.worker.pause()
            job.status = "paused"
            self._refresh_row(job)

    def resume_selected(self):
        job = self._selected_job()
        if not job:
            return
        if job.status == "paused" and job.kind == "file":
            job.worker.resume()
            job.status = "downloading"
            self._refresh_row(job)
        elif job.status in ("paused", "cancelled", "error") and job.kind == "youtube":
            # yt-dlp resumes partial files automatically on a fresh run.
            job.worker = YoutubeDownloader(job.url, self.settings["download_folder"],
                                           quality=job.quality or "best")
            job.worker.on_progress = lambda d, t, s, e, st, j=job: self._on_progress(j, d, t, s, e, st)
            job.thread = threading.Thread(target=self._run_job, args=(job,), daemon=True)
            job.thread.start()
        elif job.status in ("paused", "cancelled", "error"):
            job.worker = FileDownloader(job.url, job.dest,
                                        connections=self.settings["connections"])
            job.worker.on_progress = lambda d, t, s, e, st, j=job: self._on_progress(j, d, t, s, e, st)
            job.thread = threading.Thread(target=self._run_job, args=(job,), daemon=True)
            job.thread.start()

    def cancel_selected(self):
        job = self._selected_job()
        if job:
            job.worker.cancel()
            job.status = "cancelled"
            self._refresh_row(job)

    def remove_selected(self):
        job = self._selected_job()
        if not job:
            return
        if job.status == "downloading":
            messagebox.showinfo(APP_NAME, "Cancel the download before removing it.")
            return
        idx = self.jobs.index(job)
        self.tree.delete(self.tree.get_children()[idx])
        self.jobs.remove(job)

    def change_folder(self):
        folder = filedialog.askdirectory(initialdir=self.settings["download_folder"])
        if folder:
            self.settings["download_folder"] = folder
            self.folder_label.config(text=folder)
            save_settings(self.settings)

    def open_folder(self):
        folder = self.settings["download_folder"]
        try:
            if platform.system() == "Windows":
                os.startfile(folder)  # noqa: S606 - user-chosen folder
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, "Could not open folder: %s" % exc)


def main():
    root = tk.Tk()
    RipomDLApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
