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
from twitch_stream_summary.chat import ChatEvent, ChatMessage, normalize_channel, read_chat
from twitch_stream_summary.importer import ImportedChat, load_chat_file
from twitch_stream_summary import eventsub, twitch_api
from twitch_stream_summary.summary import build_timeline, compute_stats, format_stats


# Stop watching once a stream that was live has been offline this long.
OFFLINE_MINUTES = 3
# How often to check the stream: more often while waiting for it to start.
START_CHECK_SECONDS = 30
LIVE_CHECK_SECONDS = 60


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="twitch-stream-summary",
        description="Watch a Twitch channel's chat, save it, and summarize it when you stop. "
        "For past broadcasts, import chat downloaded with TwitchDownloader or chat-downloader.",
    )
    parser.add_argument("channel", nargs="?", help="channel to watch (asked for if left out)")
    parser.add_argument("--minutes", type=float, help="stop automatically after this many minutes")
    parser.add_argument("--out", default="chats", help="folder that session folders go in (default: chats)")
    parser.add_argument(
        "--keep-watching",
        action="store_true",
        help=f"don't stop by itself when the stream has been offline for {OFFLINE_MINUTES} minutes",
    )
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
    parser.add_argument("--sign-out", action="store_true", help="sign out of Twitch and exit")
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


def load_stream_samples(folder: Path) -> list[dict]:
    """Viewer count samples saved while watching (stream.jsonl), oldest first."""
    path = folder / "stream.jsonl"
    if not path.exists():
        return []
    samples = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                samples.append({**d, "time": datetime.fromisoformat(d["time"])})
            except (ValueError, KeyError):
                continue
    return samples


def load_events(folder: Path) -> list[ChatEvent]:
    """Subs, gifts, cheers, raids and announcements saved while watching (events.jsonl)."""
    path = folder / "events.jsonl"
    if not path.exists():
        return []
    events = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                events.append(ChatEvent.from_dict(json.loads(line)))
            except (ValueError, TypeError, KeyError):
                continue
    return events


def load_changes(folder: Path) -> list[dict]:
    """Title/game changes Twitch reported while watching (changes.jsonl)."""
    path = folder / "changes.jsonl"
    if not path.exists():
        return []
    changes = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                changes.append({**d, "time": datetime.fromisoformat(d["time"])})
            except (ValueError, KeyError):
                continue
    return changes


def load_raid(folder: Path) -> dict | None:
    try:
        raid = json.loads((folder / "raid.json").read_text(encoding="utf-8"))
        return {**raid, "time": datetime.fromisoformat(raid["time"])}
    except (OSError, ValueError, KeyError):
        return None


def write_summary(folder: Path, channel: str, messages: list[ChatMessage]) -> Path:
    samples = load_stream_samples(folder)
    stats = compute_stats(messages, channel=channel, stream=samples)
    stats["raid"] = load_raid(folder)
    stats["events"] = load_events(folder)
    stats["timeline"] = build_timeline(samples, load_changes(folder))
    text = format_stats(channel, stats)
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
    on_stream: Callable[[dict | None], None] | None = None,
    sample_seconds: float = LIVE_CHECK_SECONDS,
    offline_minutes: float | None = OFFLINE_MINUTES,
    on_stream_end: Callable[[str], None] | None = None,
    on_event: Callable[[ChatEvent], None] | None = None,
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
    done = threading.Event()
    threading.Thread(
        target=record_stream,
        args=(channel, folder, done, on_stream, sample_seconds),
        kwargs={
            "stop": stop,
            "offline_after": offline_minutes * 60 if offline_minutes else None,
            "on_end": on_stream_end,
        },
        daemon=True,
    ).start()
    # Title/game changes, and an outgoing raid, which ends the stream (and, with auto-stop on,
    # the session).
    def on_update(event: dict) -> None:
        change = {
            "time": datetime.now().astimezone().isoformat(),
            "title": event.get("title") or "",
            "game": event.get("category_name") or "",
        }
        with (folder / "changes.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(change, ensure_ascii=False) + "\n")

    def on_raid(event: dict) -> None:
        raid = {
            "time": datetime.now().astimezone().isoformat(),
            "to": event.get("to_broadcaster_user_name") or event.get("to_broadcaster_user_login") or "",
            "viewers": event.get("viewers"),
        }
        (folder / "raid.json").write_text(json.dumps(raid, ensure_ascii=False), encoding="utf-8")
        if offline_minutes:
            if on_stream_end:
                on_stream_end(f"{channel} raided {raid['to']}")
            stop.set()

    threading.Thread(
        target=eventsub.watch_events, args=(channel, done, on_raid, on_update), daemon=True
    ).start()
    in_main_thread = threading.current_thread() is threading.main_thread()
    if in_main_thread:
        previous_handler = signal.signal(signal.SIGINT, lambda signum, frame: stop.set())
    with (folder / "chat.jsonl").open("a", encoding="utf-8") as jsonl, \
         (folder / "chat.txt").open("a", encoding="utf-8") as txt, \
         (folder / "events.jsonl").open("a", encoding="utf-8") as events:
        try:
            for msg in read_chat(channel):
                if stop.is_set():
                    break
                if isinstance(msg, ChatEvent):
                    events.write(json.dumps(msg.to_dict(), ensure_ascii=False) + "\n")
                    txt.write(msg.line() + "\n")
                    events.flush()
                    txt.flush()
                    if on_event:
                        on_event(msg)
                    if not quiet:
                        print(msg.line())
                elif msg is not None:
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
            done.set()
            if in_main_thread:
                signal.signal(signal.SIGINT, previous_handler)
    if not quiet:
        print(f"\nStopped. Captured {len(messages)} messages.")
    return messages


def record_stream(
    channel: str,
    folder: Path,
    done: threading.Event,
    on_stream: Callable[[dict | None], None] | None = None,
    every: float = LIVE_CHECK_SECONDS,
    stop: threading.Event | None = None,
    offline_after: float | None = None,
    on_end: Callable[[str], None] | None = None,
    start_every: float = START_CHECK_SECONDS,
) -> None:
    """Every `every` seconds until `done` is set, save the stream's viewer count, title and game
    to stream.jsonl. Samples are only saved while the channel is live. Until the stream has been
    live, it checks every `start_every` seconds instead, to notice the start sooner.

    Auto-stop: once the stream has been live and then stays offline for `offline_after`
    seconds, call `on_end` and set `stop`. The wait lets a stream that drops briefly come back
    without ending the session. Failed checks (no internet) don't count as offline.
    """
    seen_live = False
    offline_since: float | None = None
    while not done.is_set():
        try:
            info = twitch_api.stream_info(channel)
        except twitch_api.TwitchError:
            info = None  # sign-in expired or Twitch unreachable: try again next time
        else:
            if info is not None:
                seen_live = True
                offline_since = None
            elif seen_live and offline_after is not None and stop is not None:
                offline_since = offline_since or time.monotonic()
                if time.monotonic() - offline_since >= offline_after:
                    if on_end:
                        on_end(f"the stream has been offline for {offline_after / 60:g} minutes")
                    stop.set()
                    return
            if info is not None:
                sample = {"time": datetime.now().astimezone().isoformat(), **info}
                with (folder / "stream.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps(sample, ensure_ascii=False) + "\n")
            if on_stream:
                on_stream(info)
        done.wait(every if seen_live else min(every, start_every))


def console_sign_in() -> bool:
    """Make sure the user is signed in to Twitch, walking them through it if needed."""
    if not twitch_api.available():
        print("This copy of the program has no Twitch app set up (see README).", file=sys.stderr)
        return False
    if twitch_api.signed_in():
        return True
    try:
        device = twitch_api.start_sign_in()
    except (twitch_api.TwitchError, OSError) as e:
        print(f"Couldn't start Twitch sign-in: {e}", file=sys.stderr)
        return False
    print("Sign in with Twitch to use this program (read-only; your password stays with Twitch).")
    print(f"Open {device['verification_uri']} and enter the code {device['user_code']}")
    try:
        import webbrowser

        webbrowser.open(device["verification_uri"])
    except Exception:
        pass
    print("Waiting for you to approve it on Twitch... (Ctrl+C to cancel)")
    try:
        ok = twitch_api.finish_sign_in(device)
    except KeyboardInterrupt:
        ok = False
    print("Signed in." if ok else "Sign-in didn't finish.", file=sys.stdout if ok else sys.stderr)
    return ok


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Windows consoles can't show every character (emoji in chat); show ? rather than crash.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    if args.sign_out:
        twitch_api.sign_out()
        print("Signed out of Twitch.")
        return 0
    if not console_sign_in():
        return 1

    if args.summarize:
        folder = Path(args.summarize)
        messages = load_messages(folder)
        channel = folder.resolve().parent.name
        path = write_summary(folder, channel, messages)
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
        try:
            info = twitch_api.stream_info(channel)
        except twitch_api.TwitchError as e:
            print(f"Couldn't check whether {channel} is live: {e}", file=sys.stderr)
        else:
            if info:
                print(f"{channel} is live with {info['viewers']:,} viewers: {info['title']}")
            else:
                print(f"{channel} isn't live right now (or there's no channel with that name). Watching chat anyway.")
        folder = session_folder(Path(args.out), channel)
        messages = watch(
            channel,
            folder,
            args.minutes,
            args.quiet,
            offline_minutes=None if args.keep_watching else OFFLINE_MINUTES,
            on_stream_end=lambda reason: print(f"\nEnding the session: {reason}."),
        )

    path = write_summary(folder, channel, messages)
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
