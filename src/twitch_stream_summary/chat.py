"""Read a Twitch channel's chat anonymously over Twitch IRC.

Twitch lets anyone read chat without logging in by using a "justinfan" nickname,
so no Twitch account or API key is needed.
"""

from __future__ import annotations

import random
import socket
import ssl
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

HOST = "irc.chat.twitch.tv"
PORT = 6697


@dataclass
class ChatMessage:
    time: datetime
    user: str
    text: str
    # Emote names used in the message, once per use, when the source says which words are emotes.
    emotes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time"] = self.time.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ChatMessage":
        return cls(
            time=datetime.fromisoformat(d["time"]),
            user=d["user"],
            text=d["text"],
            emotes=list(d.get("emotes") or []),
        )

    def line(self) -> str:
        return f"[{self.time.astimezone().strftime('%H:%M:%S')}] {self.user}: {self.text}"


def parse_tags(raw: str) -> dict[str, str]:
    tags = {}
    for part in raw.split(";"):
        key, _, value = part.partition("=")
        tags[key] = value.replace("\\s", " ").replace("\\:", ";").replace("\\\\", "\\")
    return tags


def parse_emotes(tag: str, text: str) -> list[str]:
    """Emote names from Twitch's emotes tag, e.g. "25:0-4,12-16/1902:6-10"."""
    found: list[tuple[int, str]] = []
    for group in filter(None, tag.split("/")):
        _emote_id, _, ranges = group.partition(":")
        for r in filter(None, ranges.split(",")):
            start, _, end = r.partition("-")
            if not (start.isdigit() and end.isdigit()):
                continue
            name = text[int(start):int(end) + 1]
            if name and not any(c.isspace() for c in name):
                found.append((int(start), name))
    return [name for _, name in sorted(found)]


def parse_privmsg(line: str, now: datetime | None = None) -> ChatMessage | None:
    """Turn one raw IRC line into a ChatMessage, or None if it isn't a chat message."""
    tags: dict[str, str] = {}
    if line.startswith("@"):
        raw_tags, _, line = line[1:].partition(" ")
        tags = parse_tags(raw_tags)
    if not line.startswith(":"):
        return None
    prefix, _, rest = line[1:].partition(" ")
    command, _, rest = rest.partition(" ")
    if command != "PRIVMSG":
        return None
    _channel, _, text = rest.partition(" :")
    user = tags.get("display-name") or prefix.split("!", 1)[0]
    if text.startswith("\x01ACTION ") and text.endswith("\x01"):
        text = text[8:-1]  # "/me" messages
    if "tmi-sent-ts" in tags and tags["tmi-sent-ts"].isdigit():
        time = datetime.fromtimestamp(int(tags["tmi-sent-ts"]) / 1000, tz=timezone.utc)
    else:
        time = now or datetime.now(timezone.utc)
    return ChatMessage(time=time, user=user, text=text, emotes=parse_emotes(tags.get("emotes", ""), text))


def normalize_channel(name: str) -> str:
    name = name.strip().lower()
    for prefix in ("https://", "http://", "www.", "twitch.tv/"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name.lstrip("#").strip("/").split("/")[0]


def read_chat(channel: str, timeout: float = 1.0) -> Iterator[ChatMessage | None]:
    """Yield chat messages from a channel forever.

    Yields None roughly every `timeout` seconds when chat is quiet, so callers can
    check for a time limit without waiting for the next message.
    """
    ctx = ssl.create_default_context()
    with socket.create_connection((HOST, PORT), timeout=30) as raw:
        with ctx.wrap_socket(raw, server_hostname=HOST) as sock:
            def send(msg: str) -> None:
                sock.sendall((msg + "\r\n").encode("utf-8"))

            send("CAP REQ :twitch.tv/tags")
            send("PASS SCHMOOPIIE")
            send(f"NICK justinfan{random.randint(10000, 99999)}")
            send(f"JOIN #{channel}")
            sock.settimeout(timeout)

            buffer = ""
            while True:
                try:
                    data = sock.recv(4096)
                except (socket.timeout, TimeoutError):
                    yield None
                    continue
                if not data:
                    raise ConnectionError("Twitch closed the connection.")
                buffer += data.decode("utf-8", errors="replace")
                *lines, buffer = buffer.split("\r\n")
                for line in lines:
                    if line.startswith("PING"):
                        send("PONG" + line[4:])
                        continue
                    msg = parse_privmsg(line)
                    if msg:
                        yield msg
