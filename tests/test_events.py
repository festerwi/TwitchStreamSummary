import json
import threading
import time
from datetime import datetime, timedelta, timezone

from twitch_stream_summary import cli, eventsub
from twitch_stream_summary.chat import ChatEvent, ChatMessage, parse_line
from twitch_stream_summary.summary import build_timeline, format_support, format_timeline

from conftest import live

TS = "tmi-sent-ts=1765400000000"
T0 = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)


def notice(tags, text=""):
    line = f"@{tags};{TS} :tmi.twitch.tv USERNOTICE #chan"
    return line + (f" :{text}" if text else "")


def test_sub_resub_gift_raid_lines():
    (sub,) = parse_line(notice("display-name=Ann;msg-id=sub;msg-param-sub-plan=Prime"))
    assert (sub.kind, sub.user, sub.tier) == ("sub", "Ann", "Prime")

    (resub,) = parse_line(notice("display-name=Bo;msg-id=resub;msg-param-cumulative-months=14;msg-param-sub-plan=1000", "love this stream"))
    assert (resub.kind, resub.amount, resub.tier, resub.text) == ("resub", 14, "1", "love this stream")

    (gift,) = parse_line(notice("display-name=Cy;msg-id=subgift;msg-param-recipient-display-name=Dee;msg-param-sub-plan=2000"))
    assert (gift.kind, gift.user, gift.recipient, gift.tier) == ("subgift", "Cy", "Dee", "2")

    (mystery,) = parse_line(notice("display-name=Cy;msg-id=submysterygift;msg-param-mass-gift-count=5;msg-param-sub-plan=1000"))
    assert (mystery.kind, mystery.amount) == ("mysterygift", 5)

    (raid,) = parse_line(notice("display-name=Crackly;login=crackly;msg-id=raid;msg-param-displayName=Crackly;msg-param-viewerCount=577"))
    assert (raid.kind, raid.user, raid.amount) == ("raid", "Crackly", 577)
    assert raid.time == datetime.fromtimestamp(1765400000, tz=timezone.utc)


def test_other_notices_are_ignored():
    assert parse_line(notice("display-name=Ann;msg-id=ritual")) == []
    assert parse_line(":tmi.twitch.tv CLEARCHAT #chan :someone") == []
    assert parse_line("@room-id=1 :tmi.twitch.tv ROOMSTATE #chan") == []


def test_cheer_gives_message_and_bits():
    msg, bits = parse_line(f"@bits=250;display-name=Eve;{TS} :eve!eve@eve.tmi.twitch.tv PRIVMSG #chan :Cheer250 great play")
    assert isinstance(msg, ChatMessage) and msg.text == "Cheer250 great play"
    assert (bits.kind, bits.user, bits.amount) == ("bits", "Eve", 250)


def test_plain_message_has_no_event():
    (msg,) = parse_line(f"@display-name=Ann;{TS} :ann!ann@ann.tmi.twitch.tv PRIVMSG #chan :hello")
    assert isinstance(msg, ChatMessage)


def ev(kind, user, amount=0, **kw):
    return ChatEvent(time=T0, kind=kind, user=user, amount=amount, **kw)


def test_support_section():
    events = [
        ev("sub", "A", tier="Prime"), ev("sub", "B", tier="1"),
        ev("resub", "C", 3), ev("resub", "D", 27),
        *[ev("subgift", "Gifty", recipient=f"r{i}") for i in range(5)], ev("subgift", "Other", recipient="x"),
        ev("mysterygift", "Gifty", 5),  # the individual gifts above are what's counted
        ev("bits", "E", 100), ev("bits", "E", 400), ev("bits", "F", 50),
        ev("raid", "Crackly", 577),
        ev("announcement", "Mod", text="Giveaway at 9!"),
    ]
    text = "\n".join(format_support(events))
    assert "**New subs:** 2 (1 with Prime)" in text
    assert "**Resubs:** 2 (longest: D, 27 months)" in text
    assert "**Gifted subs:** 6 from 2 gifters. Top: Gifty (5), Other (1)" in text
    assert "**Bits:** 550 from 2 cheerers. Top: E (500), F (50)" in text
    assert "**Raided by:** Crackly with 577 viewers" in text
    assert "Giveaway at 9!" in text
    assert format_support([]) == []


def test_timeline_merges_samples_and_changes():
    s = lambda m, title, game: {"time": T0 + timedelta(minutes=m), "title": title, "game": game}  # noqa: E731
    samples = [s(0, "Chill", "Just Chatting"), s(1, "Chill", "Just Chatting"), s(5, "Ranked", "Fortnite")]
    changes = [s(3.5, "Ranked", "Fortnite")]
    timeline = build_timeline(samples, changes)
    assert [(e["game"], e["time"]) for e in timeline] == [("Just Chatting", T0), ("Fortnite", T0 + timedelta(minutes=3.5))]
    text = "\n".join(format_timeline(timeline))
    assert "**Just Chatting**" in text and "**Fortnite**" in text and "onward" in text
    assert format_timeline(timeline[:1]) == []  # never changed: no section


def test_watch_saves_events_and_summary_shows_them(fake_twitch, tmp_path, monkeypatch):
    fake_twitch.streams["chan"] = live()

    def fake_read_chat(channel):
        yield ChatMessage(time=T0, user="a", text="hello there chat")
        yield ev("subgift", "Gifty", recipient="Ann", tier="1")
        yield ev("bits", "Eve", 300)

    monkeypatch.setattr(cli, "read_chat", fake_read_chat)
    monkeypatch.setattr(eventsub, "watch_events", lambda *a, **kw: None)
    seen = []
    messages = cli.watch("chan", tmp_path, None, True, on_event=seen.append)
    assert [e.kind for e in seen] == ["subgift", "bits"]
    assert "*** Gifty gifted a sub (tier 1) to Ann" in (tmp_path / "chat.txt").read_text(encoding="utf-8")
    text = cli.write_summary(tmp_path, "chan", messages).read_text(encoding="utf-8")
    assert "## Subs, bits and raids" in text and "**Bits:** 300" in text


def test_title_change_is_recorded(fake_twitch, tmp_path, monkeypatch):
    def fake_watch_events(channel, done, on_raid, on_update):
        on_update({"title": "Ranked now", "category_name": "Fortnite"})

    def fake_read_chat(channel):
        yield ChatMessage(time=T0, user="a", text="hello there chat")

    monkeypatch.setattr(cli, "read_chat", fake_read_chat)
    monkeypatch.setattr(eventsub, "watch_events", fake_watch_events)
    cli.watch("chan", tmp_path, None, True)
    time.sleep(0.05)
    change = json.loads((tmp_path / "changes.jsonl").read_text(encoding="utf-8"))
    assert (change["title"], change["game"]) == ("Ranked now", "Fortnite")


def test_eventsub_subscribes_to_both_and_reports_updates(fake_twitch):
    done, updates = threading.Event(), []
    t = threading.Thread(
        target=eventsub.watch_events,
        args=("chan", done, lambda e: None, updates.append),
        kwargs={"poll_seconds": 0.01},
    )
    t.start()
    end = time.monotonic() + 2
    while len(fake_twitch.subscriptions) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert [s["type"] for s in fake_twitch.subscriptions] == ["channel.raid", "channel.update"]
    assert fake_twitch.subscriptions[1]["condition"] == {"broadcaster_user_id": "id-chan"}
    fake_twitch.sockets[0].inbox.put({
        "metadata": {"message_type": "notification"},
        "payload": {"subscription": {"type": "channel.update"}, "event": {"title": "New", "category_name": "Art"}},
    })
    while not updates and time.monotonic() < end:
        time.sleep(0.01)
    done.set()
    t.join(2)
    assert updates[0]["category_name"] == "Art"
