from datetime import datetime, timedelta, timezone

from twitch_stream_summary.chat import ChatMessage
from twitch_stream_summary.digest import find_busy_moments, find_topics, find_votes
from twitch_stream_summary.summary import compute_stats, format_stats

T0 = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)


def msg(seconds, user, text):
    return ChatMessage(time=T0 + timedelta(seconds=seconds), user=user, text=text)


def test_topics_need_several_people_and_prefer_phrases():
    messages = [
        msg(0, "a", "the boss fight is so hard"),
        msg(10, "b", "this boss fight took forever"),
        msg(20, "c", "boss fight round three lets go"),
        msg(30, "d", "pizza time for me"),
        msg(40, "d", "pizza pizza pizza again"),  # one person repeating isn't a topic
    ]
    topics = find_topics(messages, set())
    assert topics[0]["term"] == "boss fight"
    assert topics[0]["people"] == 3
    assert len(topics[0]["quotes"]) == 2
    assert all("pizza" not in t["term"] for t in topics)


def test_emotes_and_mentions_are_not_topics():
    messages = [msg(i, u, "@streamer happyh57Love so cute") for i, u in enumerate("abc")]
    terms = [t["term"] for t in find_topics(messages, {"happyh57Love"})]
    assert "cute" in terms
    assert not any("happyh57love" in t or "streamer" in t for t in terms)


def test_busy_moment_found():
    messages = [msg(60 * i, f"u{i}", "just chatting here") for i in range(10)]
    messages += [msg(300 + i, f"p{i}", "LETS GO clutch") for i in range(12)]
    messages.sort(key=lambda m: m.time)
    moments = find_busy_moments(messages, set())
    assert len(moments) == 1
    assert moments[0]["count"] >= 12
    assert "clutch" in moments[0]["said"]


def test_votes_with_question():
    messages = [
        msg(0, "asker", "should she play another round?"),
        msg(10, "a", "yes"),
        msg(12, "b", "YES!"),
        msg(14, "c", "no"),
        msg(15, "a", "yes"),  # counted once
        msg(16, "d", "maybe"),
    ]
    votes = find_votes(messages)
    assert len(votes) == 1
    assert votes[0]["question"].user == "asker"
    assert votes[0]["counts"] == {"yes": 2, "no": 1, "maybe": 1}


def test_summary_has_written_part_and_stats():
    messages = [msg(i * 5, f"user{i % 4}", "the boss fight is wild") for i in range(8)]
    out = format_stats("chan", compute_stats(messages, channel="chan"))
    for heading in ("## Overview", "## Main topics", "## Top chatters", "## Most used words", "## Most used emotes"):
        assert heading in out
    assert "boss fight" in out
