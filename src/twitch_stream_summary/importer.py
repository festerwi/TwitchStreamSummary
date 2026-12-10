"""Read chat from past broadcasts that was downloaded with another tool.

Twitch's official API can't fetch old chat, so past broadcasts are handled by importing a file
saved by one of these tools:

- TwitchDownloader (GUI or TwitchDownloaderCLI ``chatdownload``), JSON output
- chat-downloader (``chat_downloader <url> --output chat.json``), JSON output
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from twitch_stream_summary.chat import ChatMessage


@dataclass
class ImportedChat:
    channel: str | None
    title: str | None
    started: datetime | None
    messages: list[ChatMessage]


def _parse_time(value: str) -> datetime:
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _from_twitchdownloader(data: dict) -> ImportedChat:
    messages = []
    for c in data.get("comments") or []:
        commenter = c.get("commenter") or {}
        message = c.get("message") or {}
        text = message.get("body")
        if text is None:
            text = "".join(f.get("text", "") for f in message.get("fragments") or [])
        user = commenter.get("display_name") or commenter.get("name") or "unknown"
        emotes = [
            f.get("text", "").strip()
            for f in message.get("fragments") or []
            if f.get("emoticon") and f.get("text", "").strip()
        ]
        if c.get("created_at"):
            messages.append(
                ChatMessage(time=_parse_time(c["created_at"]), user=user, text=text, emotes=emotes)
            )
    streamer = data.get("streamer") or {}
    video = data.get("video") or {}
    channel = streamer.get("login") or streamer.get("name")
    started = _parse_time(video["created_at"]) if video.get("created_at") else None
    return ImportedChat(channel=channel, title=video.get("title"), started=started, messages=messages)


def _from_chat_downloader(items: list) -> ImportedChat:
    messages = []
    for item in items:
        if not isinstance(item, dict) or "message" not in item or "timestamp" not in item:
            continue
        author = item.get("author") or {}
        user = author.get("display_name") or author.get("name") or "unknown"
        # chat-downloader timestamps are microseconds since 1970.
        time = datetime.fromtimestamp(item["timestamp"] / 1_000_000, tz=timezone.utc)
        emotes = [
            e["name"]
            for e in item.get("emotes") or []
            if isinstance(e, dict) and e.get("name")
            for _ in range(max(1, len(e.get("locations") or [])))
        ]
        messages.append(ChatMessage(time=time, user=user, text=item["message"] or "", emotes=emotes))
    return ImportedChat(channel=None, title=None, started=None, messages=messages)


def load_chat_file(path: Path) -> ImportedChat:
    """Load a downloaded chat file, detecting which tool made it."""
    with path.open(encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, dict) and "comments" in data:
        chat = _from_twitchdownloader(data)
    elif isinstance(data, list):
        chat = _from_chat_downloader(data)
    else:
        raise ValueError(
            f"{path.name} isn't a chat file this program recognizes. "
            "Use the JSON output of TwitchDownloader or chat-downloader."
        )
    chat.messages.sort(key=lambda m: m.time)
    if chat.started is None and chat.messages:
        chat.started = chat.messages[0].time
    return chat
