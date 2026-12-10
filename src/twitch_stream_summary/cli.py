"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from twitch_stream_summary import __version__
from twitch_stream_summary.chat import ChatMessage, normalize_channel, read_chat
from twitch_stream_summary.importer import ImportedChat, load_chat_file
from twitch_stream_summary.summary import ai_summary, compute_stats, format_stats


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twitch-stream-summary",
        description="Watch a Twitch channel's chat, save it, and summarize it when you stop. "
        "For past broadcasts, import chat downloaded with TwitchDownloader or chat-downloader.",
    )
    parser.add_argument("channel", nargs="?", help="channel to watch (asked for if left out)")
    parser.add_argument("--minutes", type=float, help="stop automatically after this many minutes")
    parser.add_argument("--out", default="chats", help="folder that session folders go in (default: chats)")
    parser.add_argument("--no-ai", action="store_true", help="skip the Claude summary, statistics only")
    parser.add_argument("--quiet", action="store_true", help="don't print chat messages as they arrive")
    parser.add_argument(
        "--summarize",
        metavar="FOLDER",
        help="re-summarize a saved session folder instead of watching chat",
    )
    parser.add_argument(
        "--import",
        dest="import_file",
        metavar="FILE",
        help="summarize a past broadcast's chat from a TwitchDownloader or chat-downloader JSON file",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def ask_channel() -> str:
    while True:
        try:
            name = normalize_channel(input("Which Twitch channel do you want to watch? "))
        except (EOFError, KeyboardInterrupt):
            print()
            return ""
        if name:
            return name
        print("Please enter a channel name (for example: shroud).")


def session_folder(
    out: Path, channel: str, now: datetime | None = None, exist_ok: bool = False
) -> Path:
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    folder = out / channel / stamp
    folder.mkdir(parents=True, exist_ok=exist_ok)
    return folder


def load_messages(folder: Path) -> list[ChatMessage]:
    path = folder / "chat.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [ChatMessage.from_dict(json.loads(line)) for line in f if line.strip()]


def write_summary(folder: Path, channel: str, messages: list[ChatMessage], use_ai: bool) -> Path:
    text = format_stats(channel, compute_stats(messages, channel=channel))
    if use_ai and messages:
        print("Asking Claude to summarize the chat...")
        try:
            text += "\n" + ai_summary(channel, messages) + "\n"
        except Exception as e:  # keep the stats even if the AI step fails
            if "authentication" in str(e).lower() or type(e).__name__ == "AuthenticationError":
                print(
                    "No working Claude API key was found, so the summary has statistics only.\n"
                    "To get the written summary, set the ANTHROPIC_API_KEY environment variable"
                    " (see the README).",
                    file=sys.stderr,
                )
                text += "\n_Claude summary unavailable: no working Claude API key._\n"
            else:
                print(f"Claude summary failed: {e}", file=sys.stderr)
                text += f"\n_Claude summary unavailable: {type(e).__name__}._\n"
    path = folder / "summary.md"
    path.write_text(text, encoding="utf-8")
    return path


def import_chat(path: Path, channel_arg: str | None, out: Path) -> tuple[str, Path, list[ChatMessage]]:
    chat = load_chat_file(path)
    channel = normalize_channel(channel_arg or chat.channel or "") or ask_channel()
    if not channel:
        raise ValueError("No channel given.")
    folder = save_imported(chat, channel, out)
    title = f' "{chat.title}"' if chat.title else ""
    print(f"Imported {len(chat.messages)} messages from #{channel}{title} into {folder}")
    return channel, folder, chat.messages


def save_imported(chat: ImportedChat, channel: str, out: Path) -> Path:
    """Save an imported chat as a session folder and return the folder."""
    # Name the folder after when the broadcast started, in local time.
    started = chat.started.astimezone() if chat.started else None
    folder = session_folder(out, channel, started, exist_ok=True)
    with (folder / "chat.jsonl").open("w", encoding="utf-8") as jsonl, \
         (folder / "chat.txt").open("w", encoding="utf-8") as txt:
        for msg in chat.messages:
            jsonl.write(json.dumps(msg.to_dict(), ensure_ascii=False) + "\n")
            txt.write(msg.line() + "\n")
    return folder


def watch(
    channel: str,
    folder: Path,
    minutes: float | None,
    quiet: bool,
    stop: threading.Event | None = None,
    on_message: Callable[[ChatMessage], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> list[ChatMessage]:
    """Save chat until `stop` is set, Ctrl+C is pressed or `minutes` pass.

    The window version passes its own `stop` event and `on_message` callback and runs this
    in a background thread, where Ctrl+C handling isn't possible or needed.
    """
    messages: list[ChatMessage] = []
    deadline = time.monotonic() + minutes * 60 if minutes else None
    stop = stop or threading.Event()
    if not quiet:
        print(f"Watching #{channel}. Saving to {folder}")
        print("Press Ctrl+C to stop and summarize." + (f" Stopping after {minutes:g} min." if minutes else ""))
    # Ctrl+C only sets the stop flag, which the loop checks at least once a second. On Windows,
    # letting it raise KeyboardInterrupt inside the chat loop can end the program before the
    # summary is written.
    in_main_thread = threading.current_thread() is threading.main_thread()
    if in_main_thread:
        previous_handler = signal.signal(signal.SIGINT, lambda signum, frame: stop.set())
    with (folder / "chat.jsonl").open("a", encoding="utf-8") as jsonl, \
         (folder / "chat.txt").open("a", encoding="utf-8") as txt:
        try:
            for msg in read_chat(channel):
                if stop.is_set():
                    break
                if msg is not None:
                    messages.append(msg)
                    jsonl.write(json.dumps(msg.to_dict(), ensure_ascii=False) + "\n")
                    txt.write(msg.line() + "\n")
                    jsonl.flush()
                    txt.flush()
                    if on_message:
                        on_message(msg)
                    if not quiet:
                        print(msg.line())
                if deadline and time.monotonic() >= deadline:
                    break
        except KeyboardInterrupt:
            pass
        except (OSError, ConnectionError) as e:
            if on_error:
                on_error(e)
            else:
                print(f"Lost connection to Twitch chat: {e}", file=sys.stderr)
        finally:
            if in_main_thread:
                signal.signal(signal.SIGINT, previous_handler)
    if not quiet:
        print(f"\nStopped. Captured {len(messages)} messages.")
    return messages


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.summarize:
        folder = Path(args.summarize)
        messages = load_messages(folder)
        channel = folder.resolve().parent.name
        path = write_summary(folder, channel, messages, use_ai=not args.no_ai)
        print(path.read_text(encoding="utf-8"))
        return 0

    if args.import_file:
        try:
            channel, folder, messages = import_chat(Path(args.import_file), args.channel, Path(args.out))
        except (OSError, ValueError) as e:
            print(f"Couldn't import {args.import_file}: {e}", file=sys.stderr)
            return 1
    else:
        channel = normalize_channel(args.channel) if args.channel else ask_channel()
        if not channel:
            print("No channel given.", file=sys.stderr)
            return 1
        folder = session_folder(Path(args.out), channel)
        messages = watch(channel, folder, args.minutes, args.quiet)

    path = write_summary(folder, channel, messages, use_ai=not args.no_ai)
    print()
    print(path.read_text(encoding="utf-8"))
    print(f"Saved to {folder.resolve()}")
    return 0


def run() -> int:
    """Entry point for the packaged Windows program.

    When someone double-clicks the .exe, the console window would close as soon as the
    program ends, so wait for Enter before closing.
    """
    double_clicked = getattr(sys, "frozen", False) and len(sys.argv) == 1
    try:
        return main()
    finally:
        if double_clicked:
            try:
                input("\nPress Enter to close this window.")
            except (EOFError, KeyboardInterrupt):
                pass


if __name__ == "__main__":
    raise SystemExit(main())
