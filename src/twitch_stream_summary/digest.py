"""A written summary of chat built from the messages themselves, with no AI.

It finds what several people talked about (main topics, with real quotes), when chat got much
busier than usual (busiest moments), and how chat answered yes/no/maybe questions (votes).
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from twitch_stream_summary.chat import ChatMessage

# Common words that never make a topic on their own.
TOPIC_STOPWORDS = set(
    """a about above after again against all almost also am an and any are aren't around as at back
    be because been before being below between both but by came can can't cannot come could couldn't
    did didn't do does doesn't doing don't done down during each even ever every few for from get
    gets getting go goes going gone gonna got gotta had hadn't has hasn't have haven't having he he'd
    he'll he's her here here's hers herself him himself his how how's i i'd i'll i'm i've if in into
    is isn't it it's its itself just know let let's like lot lots made make makes many may me might
    more most much must my myself need needs never new no nor not now of off oh ok okay on once one
    only or other our ours ourselves out over own pretty probably put really right said same say says
    see seen she she'd she'll she's should shouldn't since so some something still such sure take than
    that that's the their theirs them themselves then there there's these they they'd they'll they're
    they've thing things think this those though thought through to too took two under until up upon
    us use used very want wants was wasn't way we we'd we'll we're we've well went were weren't what
    what's when when's where where's which while who who's whom why why's will with won't would
    wouldn't yeah yes yet you you'd you'll you're you've your yours yourself yourselves
    im dont thats youre ive ill cant wont didnt doesnt isnt wasnt arent u ur ya yall y'all lol lmao
    lmfao rofl haha hahaha hehe xd omg wow oh ooh ah ahh hmm hm um uh yep yup nope nah yea ye ok k
    hi hey hello bye gn gm ty thx pls plz idk tbh imo btw fr rn ngl lowkey literally actually maybe
    stream chat today tonight time guys guy everyone anyone someone good nice cool great bad
    fun funny awesome amazing true real big little bit kinda sorta gonna wanna""".split()
)

MAX_TOPICS = 6
MAX_MOMENTS = 3
MAX_VOTES = 5
QUOTE_LENGTH = 140
VOTE_WORDS = {"yes", "no", "maybe"}


def _local(t: datetime) -> str:
    return t.astimezone().strftime("%H:%M")


def _content_words(text: str, emotes: set[str]) -> list[str | None]:
    """Lowercase words in order, with None where an emote, @name, link or common word was,
    so that two-word phrases are only made from words that stood next to each other."""
    out: list[str | None] = []
    for token in text.split():
        if token in emotes or token.startswith("@") or "://" in token:
            out.append(None)
            continue
        for w in re.findall(r"[a-z0-9']+", token.lower()):
            w = w.strip("'")
            ok = len(w) > 2 and not w.isdigit() and w not in TOPIC_STOPWORDS
            out.append(w if ok else None)
    return out


def _terms(m: ChatMessage, emotes: set[str]) -> set[str]:
    words = _content_words(m.text, emotes)
    terms = {w for w in words if w}
    terms.update(f"{a} {b}" for a, b in zip(words, words[1:]) if a and b and a != b)
    return terms


def _quote(m: ChatMessage) -> str:
    text = " ".join(m.text.split())
    if len(text) > QUOTE_LENGTH:
        text = text[: QUOTE_LENGTH - 3].rstrip() + "..."
    return f'[{_local(m.time)}] {m.user}: "{text}"'


def find_topics(messages: list[ChatMessage], emotes: set[str]) -> list[dict]:
    """Words and phrases that several different people used, best first."""
    by_term: dict[str, list[ChatMessage]] = defaultdict(list)
    terms_of: dict[int, set[str]] = {}
    for i, m in enumerate(messages):
        terms_of[i] = _terms(m, emotes)
        for t in terms_of[i]:
            by_term[t].append(m)

    candidates = []
    for term, msgs in by_term.items():
        people = {m.user.lower() for m in msgs}
        if len(people) < 2:
            continue  # one person repeating something isn't a topic
        score = len(people) + 0.25 * (len(msgs) - len(people))
        if " " in term:
            score *= 1.5  # a phrase says more than a single word
        candidates.append((score, term, msgs, people))
    candidates.sort(key=lambda c: (-c[0], c[1]))

    topics: list[dict] = []
    used_words: set[str] = set()
    used_messages: set[int] = set()
    for score, term, msgs, people in candidates:
        words = set(term.split())
        if words & used_words:
            continue  # already covered by a chosen topic
        if sum(id(m) in used_messages for m in msgs) * 2 >= len(msgs):
            continue  # mostly the same messages as a chosen topic
        used_words |= words
        used_messages |= {id(m) for m in msgs}
        topics.append({"term": term, "messages": msgs, "people": len(people)})
        if len(topics) == MAX_TOPICS:
            break

    chosen = {t["term"] for t in topics}
    for topic in topics:
        # Quotes: messages from different people, preferring ones that say a bit more and touch
        # on other topics too.
        def quality(m: ChatMessage) -> float:
            tokens = m.text.split()
            n = len(tokens)
            emote_share = sum(t in emotes for t in tokens) / max(n, 1)
            others = len((_terms(m, emotes) & chosen) - {topic["term"]})
            length = 1.0 if 4 <= n <= 25 else 0.4
            return others + length + min(n, 12) / 24 - 2 * emote_share

        quotes, seen = [], set()
        for m in sorted(topic["messages"], key=quality, reverse=True):
            if m.user.lower() not in seen and "://" not in m.text:
                quotes.append(m)
                seen.add(m.user.lower())
            if len(quotes) == 2:
                break
        topic["quotes"] = sorted(quotes, key=lambda m: m.time)
        topic["first"] = min(m.time for m in topic["messages"])
        topic["last"] = max(m.time for m in topic["messages"])
    return topics


def find_busy_moments(messages: list[ChatMessage], emotes: set[str]) -> list[dict]:
    """Minutes when chat was much busier than its usual pace."""
    if not messages:
        return []
    minute = lambda t: t.replace(second=0, microsecond=0)  # noqa: E731
    counts = Counter(minute(m.time) for m in messages)
    start, end = minute(messages[0].time), minute(messages[-1].time)
    span = int((end - start).total_seconds() // 60) + 1
    if span < 5:
        return []  # too short to say what "usual" is
    all_minutes = [counts.get(start + timedelta(minutes=i), 0) for i in range(span)]
    usual = max(1.0, statistics.median(all_minutes))
    busy = [t for t, n in counts.items() if n >= max(5, 2 * usual)]
    busy.sort(key=lambda t: -counts[t])

    moments = []
    for t in busy:
        if any(abs((t - m["time"]).total_seconds()) <= 120 for m in moments):
            continue  # part of a moment already listed
        window = [m for m in messages if abs((minute(m.time) - t).total_seconds()) <= 60]
        said: Counter = Counter()
        for m in window:
            seen = set()
            for token in m.text.split():
                key = token if token in emotes else token.lower().strip(".,!?")
                if key and key not in seen and (token in emotes or (len(key) > 2 and key not in TOPIC_STOPWORDS)):
                    said[key] += 1
                    seen.add(key)
        moments.append(
            {
                "time": t,
                "count": counts[t],
                "usual": usual,
                "said": [w for w, n in said.most_common(3) if n >= 2],
            }
        )
        if len(moments) == MAX_MOMENTS:
            break
    return sorted(moments, key=lambda m: m["time"])


def _vote_word(text: str) -> str | None:
    words = text.split()
    if len(words) != 1:
        return None
    w = words[0].strip(".,!?;:'\"").lower()
    return w if w in VOTE_WORDS else None


def find_votes(messages: list[ChatMessage]) -> list[dict]:
    """Bursts of yes/no/maybe answers, with the chat question they answered if there was one."""
    answers = [(m, _vote_word(m.text)) for m in messages]
    answers = [(m, w) for m, w in answers if w]
    groups: list[list[tuple[ChatMessage, str]]] = []
    for m, w in answers:
        if groups and (m.time - groups[-1][-1][0].time).total_seconds() <= 60:
            groups[-1].append((m, w))
        else:
            groups.append([(m, w)])

    votes = []
    for group in groups:
        voters: dict[str, str] = {}
        for m, w in group:
            voters[m.user.lower()] = w  # count each person once, using their last answer
        if len(voters) < 3:
            continue
        first = group[0][0].time
        questions = [
            m
            for m in messages
            if m.text.rstrip().endswith("?")
            and timedelta(0) <= first - m.time <= timedelta(seconds=120)
        ]
        votes.append(
            {
                "time": first,
                "question": questions[-1] if questions else None,
                "counts": Counter(voters.values()),
            }
        )
    votes.sort(key=lambda v: -sum(v["counts"].values()))
    return sorted(votes[:MAX_VOTES], key=lambda v: v["time"])


def build_summary(
    people: list[ChatMessage], kept: list[ChatMessage], emotes: set[str], busiest: datetime | None
) -> list[str]:
    """Markdown lines for the written part of the summary.

    `people` is chat without bots (used for activity), `kept` is the same without one-word
    messages except yes/no/maybe (used for topics and votes).
    """
    topics = find_topics(kept, emotes)
    moments = find_busy_moments(people, emotes)
    votes = find_votes(kept)

    lines = ["## Overview", ""]
    if topics:
        names = [f"**{t['term']}**" for t in topics[:3]]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        lines.append(f"The main topics in chat were {listed}.")
    else:
        lines.append("Chat didn't settle on any topic that several people talked about.")
    if moments:
        lines.append(f"Chat was busiest around {', '.join(_local(m['time']) for m in moments)}.")
    elif busiest:
        lines.append(f"Chat was busiest around {_local(busiest)}.")
    if votes:
        n = len(votes)
        lines.append(f"Chat answered {n} yes/no question{'s' if n > 1 else ''}.")
    lines.append("")

    lines += ["## Main topics", ""]
    if not topics:
        lines += ["(none found)", ""]
    for i, t in enumerate(topics, 1):
        when = _local(t["first"])
        if _local(t["last"]) != when:
            when += f" to {_local(t['last'])}"
        lines.append(
            f"{i}. **{t['term']}**: {len(t['messages'])} messages from {t['people']} people ({when})"
        )
        lines += [f"   - {_quote(q)}" for q in t["quotes"]]
    lines.append("")

    if moments:
        lines += ["## Busiest moments", ""]
        for m in moments:
            line = f"- **{_local(m['time'])}**: {m['count']} messages in a minute (usually about {m['usual']:.0f})"
            if m["said"]:
                line += ". Chat was saying " + ", ".join(m["said"])
            lines.append(line)
        lines.append("")

    if votes:
        lines += ["## Chat votes", ""]
        for v in votes:
            counts = ", ".join(f"{w} {v['counts'][w]}" for w in ("yes", "no", "maybe") if v["counts"][w])
            if v["question"]:
                q = v["question"]
                lines.append(f'- **{_local(v["time"])}** {q.user} asked "{" ".join(q.text.split())}": {counts}')
            else:
                lines.append(f"- **{_local(v['time'])}** chat answered a question (probably asked on stream): {counts}")
        lines.append("")
    return lines
