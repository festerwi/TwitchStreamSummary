"""A simple window for the program, used by the Windows .exe.

Sign in with Twitch first (required), then ask for a channel, confirm it's live, show chat and
the viewer count as they arrive, and show the summary when the user stops.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from twitch_stream_summary import __version__, twitch_api
from twitch_stream_summary.chat import ChatMessage, normalize_channel
from twitch_stream_summary.cli import OFFLINE_MINUTES, save_imported, session_folder, watch, write_summary
from twitch_stream_summary.importer import load_chat_file

APP_NAME = "Twitch Stream Summary"
MAX_CHAT_LINES = 2000  # keep the window responsive on busy channels


def output_folder() -> Path:
    """Where sessions are saved: Documents\\Twitch Stream Summary."""
    return Path.home() / "Documents" / APP_NAME


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.events: queue.Queue = queue.Queue()
        self.stop_event: threading.Event | None = None
        self.worker: threading.Thread | None = None
        self.count = 0
        self.close_when_done = False
        self.sign_in_cancel: threading.Event | None = None
        self.stream_ended = False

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
        self.sign_in_button = ttk.Button(top, text="Sign in with Twitch", command=self.sign_in)

        self.status_var = tk.StringVar(value="Type a channel name (for example: shroud) and click Start watching.")
        ttk.Label(root, textvariable=self.status_var, padding=(10, 0)).pack(fill="x")

        self.text = scrolledtext.ScrolledText(root, wrap="word", state="disabled", font=("Segoe UI", 10))
        self.text.pack(fill="both", expand=True, padx=10, pady=8)

        bottom = ttk.Frame(root, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        self.count_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.count_var).pack(side="left")
        self.viewers_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.viewers_var).pack(side="left", padx=12)
        self.sign_out_button = ttk.Button(bottom, text="Sign out", command=self.sign_out)
        self.sign_out_button.pack(side="right")
        self.import_button = ttk.Button(bottom, text="Import past broadcast...", command=self.import_file)
        self.import_button.pack(side="right", padx=6)
        ttk.Button(bottom, text="Open saved chats", command=self.open_folder).pack(side="right")

        self.signed_in = False
        self.show_signed_in(twitch_api.signed_in())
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
        state = "disabled" if busy or not self.signed_in else "normal"
        self.start_button.configure(state=state)
        self.channel_entry.configure(state=state)
        self.import_button.configure(state=state)
        self.stop_button.configure(state="normal" if watching else "disabled")
        self.sign_out_button.configure(state="disabled" if busy or not self.signed_in else "normal")

    def run_in_background(self, target, *args) -> None:
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    # ----- Twitch sign-in (required) -----

    def show_signed_in(self, signed_in: bool) -> None:
        self.signed_in = signed_in
        if signed_in:
            self.sign_in_button.pack_forget()
            self.status_var.set("Type a channel name (for example: shroud) and click Start watching.")
            self.set_busy(False)
            self.channel_entry.focus_set()
            return
        self.set_busy(False)
        self.sign_in_button.pack(side="right")
        self.sign_in_button.configure(state="normal" if twitch_api.available() else "disabled")
        if twitch_api.available():
            self.status_var.set("Sign in with Twitch to start. Your password stays with Twitch.")
            self.set_text(
                "This program needs you to sign in with your Twitch account once. It uses the sign-in\n"
                "only to read public stream information (whether a channel is live, its viewer count,\n"
                "title and game). It can't chat or change anything on your account.\n\n"
                "Click Sign in with Twitch to start."
            )
        else:
            self.status_var.set("This copy of the program has no Twitch app set up, so it can't sign in.")

    def sign_in(self) -> None:
        self.sign_in_button.configure(state="disabled")
        self.status_var.set("Asking Twitch for a sign-in code...")
        self.sign_in_cancel = threading.Event()
        self.run_in_background(self.sign_in_worker, self.sign_in_cancel)

    def sign_in_worker(self, cancel: threading.Event) -> None:
        try:
            device = twitch_api.start_sign_in()
            self.events.put(("sign_in_code", device))
            ok = twitch_api.finish_sign_in(device, cancelled=cancel.is_set)
        except (twitch_api.TwitchError, OSError) as e:
            self.events.put(("sign_in_failed", f"Couldn't sign in: {e}"))
            return
        if ok:
            self.events.put(("signed_in",))
        elif not cancel.is_set():
            self.events.put(("sign_in_failed", "Sign-in didn't finish. Click Sign in with Twitch to try again."))

    def on_sign_in_code(self, device: dict) -> None:
        url = device["verification_uri"]
        self.set_text(
            "Your browser should open Twitch's sign-in page. If it doesn't, go to:\n\n"
            f"    {url}\n\n"
            f"Check that Twitch shows this code, then click Activate / Authorize:\n\n"
            f"    {device['user_code']}\n\n"
            "This window continues by itself once you've approved it."
        )
        self.status_var.set("Waiting for you to approve the sign-in on Twitch...")
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def sign_out(self) -> None:
        if messagebox.askyesno(APP_NAME, "Sign out of Twitch? You'll need to sign in again to use the program."):
            twitch_api.sign_out()
            self.show_signed_in(False)

    # ----- watching live chat -----

    def start(self) -> None:
        channel = normalize_channel(self.channel_var.get())
        if not channel:
            messagebox.showinfo(APP_NAME, "Please type a Twitch channel name first.")
            return
        self.channel_var.set(channel)
        self.set_busy(True)
        self.status_var.set(f"Checking whether {channel} is live...")
        self.run_in_background(self.check_live, channel)

    def check_live(self, channel: str) -> None:
        try:
            info = twitch_api.stream_info(channel)
        except twitch_api.SignInNeeded:
            self.events.put(("signed_out",))
            return
        except twitch_api.TwitchError:
            self.events.put(("live", channel, None))
            return
        self.events.put(("live", channel, info if info else False))

    def on_live_result(self, channel: str, live: dict | bool | None) -> None:
        """`live` is the stream's info when live, False when not live, None if the check failed."""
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

    def begin_watching(self, channel: str, live: dict | bool | None) -> None:
        folder = session_folder(output_folder(), channel)
        self.count = 0
        self.count_var.set("Messages: 0")
        self.set_text("")
        self.set_busy(True, watching=True)
        if isinstance(live, dict):
            self.show_stream(live)
            title = f": {live['title']}" if live.get("title") else ""
            state = f"is live{title}"
        else:
            self.viewers_var.set("")
            state = "isn't live"
        self.stream_ended = False
        self.status_var.set(
            f"{channel} {state}. Watching chat... Click Stop and summarize when you're done"
            + (
                f", or it stops by itself when the channel raids out or {OFFLINE_MINUTES} minutes after the stream ends."
                if live
                else "."
            )
        )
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
                on_stream=lambda info: self.events.put(("stream", info)),
                on_stream_end=lambda reason: self.events.put(("stream_ended", reason)),
                on_event=lambda e: self.events.put(("event", e)),
            )
            self.events.put(("summarizing", len(messages)))
            path = write_summary(folder, channel, messages)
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
            path = write_summary(folder, channel, chat.messages)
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
                elif kind == "event":
                    self.append_line(data[0].line())
                elif kind == "stream":
                    self.show_stream(data[0])
                elif kind == "stream_ended":
                    self.stream_ended = True
                    self.stop_button.configure(state="disabled")
                    self.stream_ended = data[0]
                    self.status_var.set(f"Watching stopped: {data[0]}. Writing the summary...")
                elif kind == "sign_in_code":
                    self.on_sign_in_code(data[0])
                elif kind == "signed_in":
                    self.set_text("Signed in with Twitch.")
                    self.show_signed_in(True)
                elif kind == "sign_in_failed":
                    self.status_var.set(data[0])
                    self.sign_in_button.configure(state="normal")
                elif kind == "signed_out":
                    messagebox.showinfo(APP_NAME, "Your Twitch sign-in expired. Please sign in again.")
                    self.show_signed_in(False)
                elif kind == "message":
                    msg: ChatMessage = data[0]
                    self.count += 1
                    self.count_var.set(f"Messages: {self.count}")
                    self.append_line(msg.line())
                elif kind == "error":
                    self.status_var.set(data[0] + " Click Stop and summarize to finish.")
                elif kind == "summarizing":
                    if not self.stream_ended:
                        self.status_var.set(f"Stopped after {data[0]} messages. Writing the summary...")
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

    def show_stream(self, info: dict | None) -> None:
        # Twitch's API counts this channel only. When channels stream together, twitch.tv shows
        # their combined "Total Viewers" instead, which the API doesn't provide.
        self.viewers_var.set(f"Viewers on this channel: {info['viewers']:,}" if info else "Viewers: offline")

    def show_summary(self, text: str, folder: Path) -> None:
        self.set_busy(False)
        self.stop_event = None
        self.set_text(text)
        self.text.see("1.0")
        note = f"Summary saved in {folder}"
        if self.stream_ended:
            note = f"Stopped because {self.stream_ended}.  " + note
        self.status_var.set(note)
        if self.close_when_done:
            self.root.destroy()

    # ----- other buttons -----

    def open_folder(self) -> None:
        folder = output_folder()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)  # Windows only, like the .exe

    def on_close(self) -> None:
        if self.sign_in_cancel:
            self.sign_in_cancel.set()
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
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
