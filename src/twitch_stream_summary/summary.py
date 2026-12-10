"""Turn a list of chat messages into a summary: a written part (see digest.py) plus statistics."""

from __future__ import annotations

import re
from collections import Counter
from datetime import timedelta

from twitch_stream_summary.chat import ChatEvent, ChatMessage
from twitch_stream_summary.digest import build_summary


STOPWORDS = set(
    """a an and are as at be but by can do for from get got had has have he her him his how i i'm
    if in is it it's its just like me my no not of oh ok on or so that the their them then there
    they this to u up us was we what when who why will with yeah yes you your im dont thats lol""".split()
)

KEEP_ONE_WORD = {"yes", "no", "maybe"}

# Twitch labels its own emotes in live chat, but not BetterTTV/FrankerFaceZ/7TV emotes, so the
# popular ones are listed here. Matched with exact capitalization: "Clap" is an emote, "clap" a word.
KNOWN_EMOTES = set(
    """Kappa KappaPride Keepo LUL PogChamp Kreygasm BibleThump ResidentSleeper NotLikeThis
    CurseLit DoritosChip TwitchUnity HeyGuys SeemsGood VoHiYo CoolStoryBob DansGame SMOrc 4Head
    WutFace Jebaited PJSalt BloodTrail KomodoHype TPFufun PopCorn GlitchCat MingLee FBtouchdown
    TwitchConHYPE StinkyCheese BOP NomNom PotFriend TableHere FailFish OpieOP Kreygasm
    KEKW OMEGALUL LULW monkaS monkaW Pog PogU POGGERS Sadge PepeHands PepeLaugh catJAM peepoClap
    WeirdChamp widepeepoHappy FeelsGoodMan FeelsBadMan FeelsStrongMan Pepega 5Head ICANT Aware
    Clueless Copium Stare ratJAM xdd Okayge Bedge HUH GIGACHAD BatChest NOTED EZ Clap PauseChamp
    monkaHmm peepoHappy peepoSad modCheck Kekw""".split()
)
# Chat bots seen on many channels. Accounts whose name ends in "bot" are treated as bots too.
KNOWN_BOTS = set(
    """nightbot streamelements streamlabs fossabot moobot wizebot botrix sery_bot soundalerts
    kofistreambot pokemoncommunitygame streamstickers blerp own3d tangiabot frostytoolsdotcom
    lumiastream deepbot coebot phantombot ankhbot mixitupbot botisimo commanderroot
    creatisbot pretzelrocks songlistbot""".split()
)
# A user posting the same message pattern this many times (ignoring @names and numbers) is
# treated as automated, e.g. a channel's "@viewer has ate their daily taco! You've ate 83 tacos".
REPEAT_LIMIT = 3

def is_meaningful(text: str) -> bool:
    """True for messages worth summarizing: more than one word, or a one-word yes/no/maybe."""
    words = text.split()
    if len(words) > 1:
        return True
    if len(words) == 1:
        return words[0].strip(".,!?;:'\"").lower() in KEEP_ONE_WORD
    return False


def filter_messages(messages: list[ChatMessage]) -> list[ChatMessage]:
    return [m for m in messages if is_meaningful(m.text)]


def is_bot_account(user: str) -> bool:
    name = user.lower()
    return name in KNOWN_BOTS or name.endswith("bot")


def message_pattern(text: str) -> str:
    """The message with @names and numbers blanked out, so templated messages match."""
    text = re.sub(r"@\w+", "@", text.lower())
    text = re.sub(r"\d+", "#", text)
    return " ".join(text.split())


def split_bots(
    messages: list[ChatMessage], channel: str | None = None
) -> tuple[list[ChatMessage], list[ChatMessage]]:
    """Split messages into (people, bots). Bots are known bot accounts, the channel's own
    account (streamers' accounts mostly post command and bot output), and any user's messages
    that repeat the same pattern REPEAT_LIMIT or more times."""
    channel = (channel or "").lower()
    patterns = Counter((m.user.lower(), message_pattern(m.text)) for m in messages)
    people, bots = [], []
    for m in messages:
        automated = patterns[(m.user.lower(), message_pattern(m.text))] >= REPEAT_LIMIT
        own_account = bool(channel) and m.user.lower() == channel
        (bots if automated or own_account or is_bot_account(m.user) else people).append(m)
    return people, bots


def summary_messages(messages: list[ChatMessage], channel: str | None = None) -> list[ChatMessage]:
    """The messages the summary is based on: no bots, no one-word replies except yes/no/maybe."""
    return filter_messages(split_bots(messages, channel)[0])


def is_emote(token: str, known: set[str]) -> bool:
    return token in known or token in KNOWN_EMOTES


def split_words_and_emotes(
    messages: list[ChatMessage], known: set[str]
) -> tuple[list[str], list[str]]:
    """All words (lowercase, without stopwords) and all emotes used in the messages."""
    words, emotes = [], []
    for m in messages:
        for token in m.text.split():
            if is_emote(token, known):
                emotes.append(token)
            else:
                words.extend(
                    w
                    for w in re.findall(r"[\w']+", token.lower())
                    if len(w) > 2 and w not in STOPWORDS and not w.isdigit()
                )
    return words, emotes


def stream_stats(samples: list[dict]) -> dict | None:
    """Peak and average viewers, plus the latest title and game, from samples saved while
    watching."""
    if not samples:
        return None
    peak = max(samples, key=lambda s: s["viewers"])
    last = samples[-1]
    return {
        "title": last.get("title") or "",
        "game": last.get("game") or "",
        "peak": peak["viewers"],
        "peak_time": peak["time"],
        "average": round(sum(s["viewers"] for s in samples) / len(samples)),
    }


def compute_stats(
    messages: list[ChatMessage], top: int = 10, channel: str | None = None, stream: list[dict] | None = None
) -> dict:
    if not messages:
        return {"count": 0, "stream": stream_stats(stream or [])}
    people, bots = split_bots(messages, channel)
    kept = filter_messages(people)
    users = Counter(m.user for m in people)
    # Emotes Twitch labeled in any message are recognized everywhere else too.
    known = {e for m in messages for e in m.emotes}
    words = Counter(split_words_and_emotes(kept, known)[0])
    # Emote counts include one-word messages, since emote spam is mostly one-word.
    emotes = Counter(split_words_and_emotes(people, known)[1])
    per_minute = Counter(m.time.replace(second=0, microsecond=0) for m in people or messages)
    busiest, busiest_count = per_minute.most_common(1)[0]
    start, end = messages[0].time, messages[-1].time
    return {
        "count": len(messages),
        "kept": len(kept),
        "bots": len(bots),
        "chatters": len(users),
        "start": start,
        "end": end,
        "duration": end - start,
        "top_chatters": users.most_common(top),
        "top_words": words.most_common(top),
        "top_emotes": emotes.most_common(top),
        "busiest_minute": busiest,
        "busiest_count": busiest_count,
        "stream": stream_stats(stream or []),
        "written": build_summary(people, kept, known | KNOWN_EMOTES, busiest),
    }


def _hm(t) -> str:
    return t.astimezone().strftime("%H:%M")


def _top(counter: Counter, n: int = 3) -> str:
    return ", ".join(f"{name} ({count:,})" for name, count in counter.most_common(n))


def format_support(events: list[ChatEvent]) -> list[str]:
    """Markdown lines for subs, gifted subs, bits, incoming raids and announcements."""
    by_kind: dict[str, list[ChatEvent]] = {}
    for e in events:
        by_kind.setdefault(e.kind, []).append(e)
    lines = []
    subs = by_kind.get("sub", [])
    if subs:
        prime = sum(e.tier == "Prime" for e in subs)
        lines.append(f"- **New subs:** {len(subs):,}" + (f" ({prime:,} with Prime)" if prime else ""))
    resubs = by_kind.get("resub", [])
    if resubs:
        longest = max(resubs, key=lambda e: e.amount)
        lines.append(f"- **Resubs:** {len(resubs):,} (longest: {longest.user}, {longest.amount} months)")
    gifts = by_kind.get("subgift", [])
    if gifts:
        gifters = Counter(e.user for e in gifts)
        lines.append(
            f"- **Gifted subs:** {len(gifts):,} from {len(gifters):,} gifter{'s' if len(gifters) != 1 else ''}."
            f" Top: {_top(gifters)}"
        )
    bits = by_kind.get("bits", [])
    if bits:
        cheerers: Counter = Counter()
        for e in bits:
            cheerers[e.user] += e.amount
        lines.append(f"- **Bits:** {sum(cheerers.values()):,} from {len(cheerers):,} cheerer{'s' if len(cheerers) != 1 else ''}. Top: {_top(cheerers)}")
    for e in by_kind.get("raid", []):
        lines.append(f"- **Raided by:** {e.user} with {e.amount:,} viewer{'' if e.amount == 1 else 's'} at {_hm(e.time)}")
    for e in by_kind.get("announcement", [])[:5]:
        lines.append(f"- **Announcement** at {_hm(e.time)} from {e.user}: {e.text}")
    return ["## Subs, bits and raids", "", *lines, ""] if lines else []


def build_timeline(samples: list[dict], changes: list[dict]) -> list[dict]:
    """When the title or game changed: from the once-a-minute samples plus the changes Twitch
    reported the moment they happened. Each entry has time, title and game."""
    entries = sorted(
        ({"time": d["time"], "title": d.get("title") or "", "game": d.get("game") or ""} for d in [*samples, *changes]),
        key=lambda d: d["time"],
    )
    timeline: list[dict] = []
    for e in entries:
        if not timeline or (e["title"], e["game"]) != (timeline[-1]["title"], timeline[-1]["game"]):
            timeline.append(e)
    return timeline


def format_timeline(timeline: list[dict]) -> list[str]:
    """Markdown lines listing title/game changes; nothing when they never changed."""
    if len(timeline) < 2:
        return []
    lines = ["## Title and game", ""]
    for i, e in enumerate(timeline):
        end = f" to {_hm(timeline[i + 1]['time'])}" if i + 1 < len(timeline) else " onward"
        game = f"**{e['game']}**" if e["game"] else "(no game)"
        lines.append(f"- {_hm(e['time'])}{end}: {game}, \"{e['title']}\"")
    return [*lines, ""]


def _fmt_duration(d: timedelta) -> str:
    total = int(d.total_seconds())
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s}s" if h else f"{m}m {s}s"


def format_stats(channel: str, stats: dict) -> str:
    stream = []
    if stats.get("stream"):
        s = stats["stream"]
        if s["title"]:
            stream.append(f"- **Stream:** {s['title']}" + (f" ({s['game']})" if s["game"] else ""))
        stream.append(
            f"- **Viewers on this channel:** peak {s['peak']:,} at {s['peak_time'].astimezone().strftime('%H:%M')},"
            f" average {s['average']:,} (channels streaming together are counted separately)"
        )
    if stats.get("raid"):
        r = stats["raid"]
        viewers = f" with {r['viewers']:,} viewers" if r.get("viewers") else ""
        stream.append(f"- **Ended with a raid:** to {r['to']}{viewers} at {r['time'].astimezone().strftime('%H:%M')}")
    extra = [*format_timeline(stats.get("timeline") or []), *format_support(stats.get("events") or [])]
    if not stats["count"]:
        return "\n".join(
            [f"# Chat summary: {channel}", "", *stream, "", "No chat messages were captured.", "", *extra]
        )
    local = lambda t: t.astimezone().strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    lines = [
        f"# Chat summary: {channel}",
        "",
        *stream,
        f"- **Captured:** {local(stats['start'])} to {local(stats['end'])} ({_fmt_duration(stats['duration'])})",
        f"- **Messages:** {stats['count']}, {stats['kept']} used for the summary"
        f" ({stats['bots']} from bots, the channel's own account or repeated automated messages skipped;"
        " one-word messages other than yes/no/maybe skipped)",
        f"- **Unique chatters:** {stats['chatters']}",
        f"- **Busiest minute:** {stats['busiest_minute'].astimezone().strftime('%H:%M')}"
        f" ({stats['busiest_count']} messages)",
        "",
        *stats["written"],
        *extra,
        "## Top chatters",
        "",
        *[f"{i}. {user} ({n})" for i, (user, n) in enumerate(stats["top_chatters"], 1)],
        "",
        "## Most used words",
        "",
        ", ".join(f"{w} ({n})" for w, n in stats["top_words"]) or "(none)",
        "",
        "## Most used emotes",
        "",
        ", ".join(f"{e} ({n})" for e, n in stats["top_emotes"]) or "(none)",
        "",
    ]
    return "\n".join(lines)

