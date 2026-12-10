"""A simple window for the program, used by the Windows .exe.

Ask for a channel, confirm it's live, show chat as it arrives, and show the summary
when the user stops.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from twitch_stream_summary import __version__
from twitch_stream_summary.chat import ChatMessage, normalize_channel
from twitch_stream_summary.cli import save_imported, session_folder, watch, write_summary
from twitch_stream_summary.importer import load_chat_file
from twitch_stream_summary.live import is_live

APP_NAME = "Twitch Stream Summary"
MAX_CHAT_LINES = 2000  # keep the window responsive on busy channels
NO_KEY_NOTE = "no working Claude API key"


def output_folder() -> Path:
    """Where sessions are saved: Documents\\Twitch Stream Summary."""
    return Path.home() / "Documents" / APP_NAME


def settings_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    return base / "TwitchStreamSummary" / "settings.json"


def load_api_key() -> None:
    """Use a saved Claude API key if none is set in the environment."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return
    try:
        key = json.loads(settings_path().read_text(encoding="utf-8")).get("anthropic_api_key")
    except (OSError, ValueError):
        return
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key


def save_api_key(key: str) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"anthropic_api_key": key}), encoding="utf-8")
    if key:
        os.environ["ANTHROPIC_API_KEY"] = key
    else:
        os.environ.pop("ANTHROPIC_API_KEY", None)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.count = 0
        self.close_when_done = False

        root.title(f"{APP_NAME} {__version__}")
        root.geometry("820x600")
        root.minsize(560, 400)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        top = ttk.Frame(root, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Twitch channel to watch:").pack(side="left")
        self.channel_var = tk.StringVar()
        self.channel_entry = ttk.Entry(top, textvariable=self.channel_var, width=30)
        self.channel_entry.pack(side="left", padx=6)
        self.channel_entry.bind("<Return>", lambda e: self.start())
        self.start_button = ttk.Button(top, text="Start watching", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(top, text="Stop and summarize", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=6)

        self.status_var = tk.StringVar(value="Type a channel name (for example: shroud) and click Start watching.")
        ttk.Label(root, textvariable=self.status_var, padding=(10, 0)).pack(fill="x")

        self.text = scrolledtext.ScrolledText(root, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.text.pack(fill="both", expand=True, padx=10, pady=8)

        bottom = ttk.Frame(root, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        self.count_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.count_var).pack(side="left")
        ttk.Button(bottom, text="Claude API key...", command=self.set_api_key).pack(side="right")
        self.import_button = ttk.Button(bottom, text="Import past broadcast...", command=self.import_file)
        self.import_button.pack(side="right", padx=6)
        ttk.Button(bottom, text="Open saved chats", command=self.open_folder).pack(side="right")

        self.channel_entry.focus_set()
        root.after(100, self.poll)

    # ----- helpers -----

    def set_text(self, text: str) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("end", text)
        self.text.configure(state="disabled")

    def append_line(self, line: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n")
        lines = int(self.text.index("end-1c").split(".")[0])
        if lines > MAX_CHAT_LINES:
            self.text.delete("1.0", f"{lines - MAX_CHAT_LINES}.0")
        self.text.see("end")
        self.text.configure(state="disabled")

    def set_busy(self, busy: bool, watching: bool = False) -> None:
        state = "disabled" if busy else "normal"
        self.start_button.configure(state=state)
        self.channel_entry.configure(state=state)
        self.import_button.configure(state=state)
        self.stop_button.configure(state="normal" if watching else "disabled")

    def run_in_background(self, target, *args) -> None:
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    # ----- watching live chat -----

    def start(self) -> None:
        channel = normalize_channel(self.channel_var.get())
        if not channel:
            messagebox.showinfo(APP_NAME, "Please type a Twitch channel name first.")
            return
        self.channel_var.set(channel)
        self.set_busy(True)
        self.status_var.set(f"Checking whether {channel} is live...")
        self.run_in_background(lambda: self.events.put(("live", channel, is_live(channel))))

    def on_live_result(self, channel: str, live: bool | None) -> None:
        if live is False:
            go = messagebox.askyesno(
                APP_NAME,
                f"{channel} isn't live right now, or there's no channel with that name.\n\n"
                "Watch the chat anyway?",
            )
        elif live is None:
            go = messagebox.askyesno(
                APP_NAME, f"Couldn't check whether {channel} is live.\n\nWatch the chat anyway?"
            )
        else:
            go = True
        if not go:
            self.set_busy(False)
            self.status_var.set("Type a channel name and click Start watching.")
            return
        self.begin_watching(channel, live)

    def begin_watching(self, channel: str, live: bool | None) -> None:
        folder = session_folder(output_folder(), channel)
        self.count = 0
        self.count_var.set("Messages: 0")
        self.set_text("")
        self.set_busy(True, watching=True)
        state = "is live" if live else "isn't live"
        self.status_var.set(f"{channel} {state}. Watching chat... Click Stop and summarize when you're done.")
        self.stop_event = threading.Event()
        self.run_in_background(self.watch_and_summarize, channel, folder, self.stop_event)

    def watch_and_summarize(self, channel: str, folder: Path, stop: threading.Event) -> None:
        try:
            messages = watch(
                channel,
                folder,
                minutes=None,
                quiet=True,
                stop=stop,
                on_message=lambda m: self.events.put(("message", m)),
                on_error=lambda e: self.events.put(("error", f"Lost connection to Twitch chat: {e}")),
            )
            self.events.put(("summarizing", len(messages)))
            path = write_summary(folder, channel, messages, use_ai=True)
            self.events.put(("summary", path.read_text(encoding="utf-8"), folder))
        except Exception as e:  # show any failure instead of dying silently
            self.events.put(("failed", f"Something went wrong: {e}", folder))

    def stop(self) -> None:
        if self.stop_event:
            self.stop_event.set()
            self.stop_button.configure(state="disabled")
            self.status_var.set("Stopping...")

    # ----- past broadcasts -----

    def import_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose a chat file downloaded with TwitchDownloader or chat-downloader",
            filetypes=[("Chat files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            chat = load_chat_file(Path(path))
        except (OSError, ValueError) as e:
            messagebox.showerror(APP_NAME, f"Couldn't read that file:\n\n{e}")
            return
        channel = normalize_channel(chat.channel or "")
        if not channel:
            channel = normalize_channel(
                simpledialog.askstring(APP_NAME, "Which channel is this chat from?", parent=self.root) or ""
            )
            if not channel:
                return
        self.channel_var.set(channel)
        self.set_busy(True)
        self.set_text("")
        title = f' "{chat.title}"' if chat.title else ""
        self.status_var.set(f"Imported {len(chat.messages)} messages from {channel}{title}. Writing summary...")
        self.run_in_background(self.summarize_import, chat, channel)

    def summarize_import(self, chat, channel: str) -> None:
        folder = None
        try:
            folder = save_imported(chat, channel, output_folder())
            path = write_summary(folder, channel, chat.messages, use_ai=True)
            self.events.put(("summary", path.read_text(encoding="utf-8"), folder))
        except Exception as e:
            self.events.put(("failed", f"Something went wrong: {e}", folder))

    # ----- events from background threads -----

    def poll(self) -> None:
        try:
            while True:
                kind, *data = self.events.get_nowait()
                if kind == "live":
                    self.on_live_result(*data)
                elif kind == "message":
                    msg: ChatMessage = data[0]
                    self.count += 1
                    self.count_var.set(f"Messages: {self.count}")
                    self.append_line(msg.line())
                elif kind == "error":
                    self.status_var.set(data[0] + " Click Stop and summarize to finish.")
                elif kind == "summarizing":
                    self.status_var.set(
                        f"Stopped after {data[0]} messages. Writing the summary"
                        " (the Claude part can take a minute)..."
                    )
                elif kind == "summary":
                    self.show_summary(*data)
                elif kind == "failed":
                    self.set_busy(False)
                    self.status_var.set(data[0])
                    if self.close_when_done:
                        self.root.destroy()
                        return
        except queue.Empty:
            pass
        self.root.after(150, self.poll)

    def show_summary(self, text: str, folder: Path) -> None:
        self.set_busy(False)
        self.stop_event = None
        self.set_text(text)
        self.text.see("1.0")
        note = f"Summary saved in {folder}"
        if NO_KEY_NOTE in text:
            note += "  |  For the written summary, add a key with Claude API key..."
        self.status_var.set(note)
        if self.close_when_done:
            self.root.destroy()

    # ----- other buttons -----

    def open_folder(self) -> None:
        folder = output_folder()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)  # Windows only, like the .exe

    def set_api_key(self) -> None:
        current = "A key is saved." if os.environ.get("ANTHROPIC_API_KEY") else "No key is set."
        key = simpledialog.askstring(
            APP_NAME,
            "The written summary (main ideas and notable moments) is made by Claude and needs your own\n"
            "Anthropic API key, from https://platform.claude.com. Usage is billed to your account.\n"
            f"{current} Paste a new key, or leave empty and click OK to remove it.\n\n"
            "The key is saved for your Windows user only, on this computer.",
            parent=self.root,
            show="*",
        )
        if key is None:
            return
        save_api_key(key.strip())
        messagebox.showinfo(APP_NAME, "Key saved." if key.strip() else "Key removed.")

    def on_close(self) -> None:
        if self.stop_event and not self.stop_event.is_set():
            answer = messagebox.askyesnocancel(
                APP_NAME,
                "Still watching chat. Stop and write the summary before closing?\n\n"
                "Yes: summarize, then close.  No: close now (the chat so far stays saved).",
            )
            if answer is None:
                return
            if answer:
                self.close_when_done = True
                self.stop()
                return
        self.root.destroy()


def main() -> None:
    # A windowed .exe has no console; make stray prints harmless.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    load_api_key()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
