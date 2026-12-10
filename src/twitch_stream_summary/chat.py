"""Read a Twitch channel's chat, and its sub, gift, cheer and raid notices, anonymously over Twitch IRC.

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


@dataclass
class ChatEvent:
    """Something chat shows besides messages: a sub, gift, cheer, incoming raid or announcement.

    kind is one of: sub, resub, subgift, mysterygift, bits, raid, announcement.
    """

    time: datetime
    kind: str
    user: str  # who subscribed, gifted, cheered or raided
    amount: int = 0  # bits cheered, raid viewers, subs in a mystery gift, months for a resub
    tier: str = ""  # "Prime", "1", "2" or "3" for subs
    recipient: str = ""  # who received a gifted sub
    text: str = ""  # the message that came with it, if any

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time"] = self.time.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ChatEvent":
        return cls(**{**d, "time": datetime.fromisoformat(d["time"])})

    def line(self) -> str:
        when = self.time.astimezone().strftime("%H:%M:%S")
        if self.tier == "Prime":
            tier = " with Prime"
        elif self.tier:
            tier = f" (tier {self.tier})"
        else:
            tier = ""
        what = {
            "sub": f"{self.user} subscribed{tier}",
            "resub": f"{self.user} resubscribed{tier} for {self.amount} months",
            "subgift": f"{self.user} gifted a sub{tier} to {self.recipient}",
            "mysterygift": f"{self.user} is gifting {self.amount} subs{tier}",
            "bits": f"{self.user} cheered {self.amount:,} bits",
            "raid": f"{self.user} raided with {self.amount:,} viewer{'' if self.amount == 1 else 's'}",
            "announcement": f"Announcement from {self.user}",
        }.get(self.kind, f"{self.user}: {self.kind}")
        return f"[{when}] *** {what}" + (f": {self.text}" if self.text else "")


USERNOTICE_KINDS = {
    "sub": "sub",
    "resub": "resub",
    "subgift": "subgift",
    "submysterygift": "mysterygift",
    "raid": "raid",
    "announcement": "announcement",
}


def _tier(plan: str) -> str:
    return "Prime" if plan == "Prime" else plan[:1] if plan[:1] in ("1", "2", "3") else ""


def _int(value: str) -> int:
    return int(value) if value.isdigit() else 0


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


def parse_line(line: str, now: datetime | None = None) -> list[ChatMessage | ChatEvent]:
    """Everything one raw IRC line holds: a chat message, a cheer (message plus bits event), or a
    sub/gift/raid/announcement event. Other lines give an empty list."""
    msg = parse_privmsg(line, now)
    if msg is not None:
        out: list[ChatMessage | ChatEvent] = [msg]
        tags = parse_tags(line[1:].partition(" ")[0]) if line.startswith("@") else {}
        bits = _int(tags.get("bits", ""))
        if bits:
            out.append(ChatEvent(time=msg.time, kind="bits", user=msg.user, amount=bits))
        return out
    event = parse_usernotice(line, now)
    return [event] if event else []


def parse_usernotice(line: str, now: datetime | None = None) -> ChatEvent | None:
    """A USERNOTICE line (sub, resub, gift, raid, announcement) as a ChatEvent."""
    if not line.startswith("@"):
        return None
    raw_tags, _, rest = line[1:].partition(" ")
    tags = parse_tags(raw_tags)
    _prefix, _, rest = rest.partition(" ")
    command, _, rest = rest.partition(" ")
    kind = USERNOTICE_KINDS.get(tags.get("msg-id", ""))
    if command != "USERNOTICE" or not kind:
        return None
    text = rest.partition(" :")[2]
    ts = tags.get("tmi-sent-ts", "")
    if ts.isdigit():
        time = datetime.fromtimestamp(int(ts) / 1000, tz=timezone.utc)
    else:
        time = now or datetime.now(timezone.utc)
    user = tags.get("display-name") or tags.get("login") or "unknown"
    amount = 0
    if kind == "resub":
        amount = _int(tags.get("msg-param-cumulative-months", ""))
    elif kind == "mysterygift":
        amount = _int(tags.get("msg-param-mass-gift-count", ""))
    elif kind == "raid":
        user = tags.get("msg-param-displayName") or tags.get("msg-param-login") or user
        amount = _int(tags.get("msg-param-viewerCount", ""))
    return ChatEvent(
        time=time,
        kind=kind,
        user=user,
        amount=amount,
        tier=_tier(tags.get("msg-param-sub-plan", "")),
        recipient=tags.get("msg-param-recipient-display-name", ""),
        text=text,
    )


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


def read_chat(channel: str, timeout: float = 1.0) -> Iterator[ChatMessage | ChatEvent | None]:
    """Yield chat messages and events (subs, gifts, cheers, raids) from a channel forever.

    Yields None roughly every `timeout` seconds when chat is quiet, so callers can
    check for a time limit without waiting for the next message.
    """
    ctx = ssl.create_default_context()
    with socket.create_connection((HOST, PORT), timeout=30) as raw:
        with ctx.wrap_socket(raw, server_hostname=HOST) as sock:
            def send(msg: str) -> None:
                sock.sendall((msg + "\r\n").encode("utf-8"))

            # tags: names, times, emotes, bits. commands: sub/gift/raid notices (USERNOTICE).
            send("CAP REQ :twitch.tv/tags twitch.tv/commands")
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
                    yield from parse_line(line)
