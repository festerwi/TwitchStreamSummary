import json
import threading
import time

from twitch_stream_summary import cli, eventsub, twitch_api

from conftest import live, raid_notification
from test_cli import msg


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_stops_after_stream_offline_for_a_while(fake_twitch, tmp_path):
    fake_twitch.streams["chan"] = live()
    done, stop, ended = threading.Event(), threading.Event(), []
    t = threading.Thread(
        target=cli.record_stream,
        args=("chan", tmp_path, done, None, 0.01),
        kwargs={"stop": stop, "offline_after": 0.1, "on_end": ended.append},
    )
    t.start()
    wait_for(lambda: (tmp_path / "stream.jsonl").exists())
    del fake_twitch.streams["chan"]  # stream ends
    wait_for(stop.is_set)
    assert "offline" in ended[0]
    done.set()
    t.join(2)


def test_brief_drop_does_not_stop(fake_twitch, tmp_path):
    fake_twitch.streams["chan"] = live()
    done, stop = threading.Event(), threading.Event()
    t = threading.Thread(
        target=cli.record_stream,
        args=("chan", tmp_path, done, None, 0.01),
        kwargs={"stop": stop, "offline_after": 0.5},
    )
    t.start()
    wait_for(lambda: (tmp_path / "stream.jsonl").exists())
    del fake_twitch.streams["chan"]
    time.sleep(0.1)
    fake_twitch.streams["chan"] = live()  # back before the wait is over
    time.sleep(0.6)
    assert not stop.is_set()
    done.set()
    t.join(2)


def test_never_live_does_not_auto_stop(fake_twitch, tmp_path):
    done, stop = threading.Event(), threading.Event()
    t = threading.Thread(
        target=cli.record_stream,
        args=("chan", tmp_path, done, None, 0.01),
        kwargs={"stop": stop, "offline_after": 0.05},
    )
    t.start()
    time.sleep(0.3)
    assert not stop.is_set()
    done.set()
    t.join(2)


def test_raid_out_is_noticed(fake_twitch):
    done, raided = threading.Event(), []
    t = threading.Thread(target=eventsub.watch_events, args=("chan", done, raided.append), kwargs={"poll_seconds": 0.01})
    t.start()
    wait_for(lambda: fake_twitch.subscriptions)
    sub = fake_twitch.subscriptions[0]
    assert sub["type"] == "channel.raid"
    assert sub["condition"] == {"from_broadcaster_user_id": "id-chan"}
    assert sub["transport"] == {"method": "websocket", "session_id": "session-0"}
    fake_twitch.sockets[0].inbox.put(raid_notification("Crackly", 512))
    t.join(2)
    assert raided[0]["to_broadcaster_user_name"] == "Crackly"
    assert fake_twitch.sockets[0].closed


def test_raid_watch_follows_reconnect(fake_twitch):
    done, raided = threading.Event(), []
    t = threading.Thread(target=eventsub.watch_events, args=("chan", done, raided.append), kwargs={"poll_seconds": 0.01})
    t.start()
    wait_for(lambda: fake_twitch.subscriptions)
    fake_twitch.sockets[0].inbox.put(
        {"metadata": {"message_type": "session_reconnect"},
         "payload": {"session": {"id": "session-0", "reconnect_url": "wss://example.invalid/new"}}}
    )
    wait_for(lambda: len(fake_twitch.sockets) == 2)
    assert fake_twitch.sockets[1].url == "wss://example.invalid/new"
    fake_twitch.sockets[1].inbox.put(raid_notification())
    t.join(2)
    assert raided


def test_watch_stops_on_raid_and_summary_mentions_it(fake_twitch, tmp_path, monkeypatch):
    fake_twitch.streams["chan"] = live()

    def fake_read_chat(channel):
        yield msg("hello there chat", "a")
        while True:
            yield None

    monkeypatch.setattr(cli, "read_chat", fake_read_chat)
    monkeypatch.setattr(eventsub, "watch_events", lambda channel, done, on_raid, on_update: on_raid(
        {"to_broadcaster_user_name": "Crackly", "viewers": 512}))
    reasons = []
    messages = cli.watch("chan", tmp_path, None, True, on_stream_end=reasons.append)
    assert reasons == ["chan raided Crackly"]
    assert json.loads((tmp_path / "raid.json").read_text())["to"] == "Crackly"
    text = cli.write_summary(tmp_path, "chan", messages).read_text(encoding="utf-8")
    assert "**Ended with a raid:** to Crackly with 512 viewers" in text


def test_keep_watching_turns_auto_stop_off(monkeypatch, tmp_path):
    seen = {}

    def fake_watch(channel, folder, minutes, quiet, **kw):
        seen.update(kw)
        return []

    monkeypatch.setattr(cli, "watch", fake_watch)
    assert cli.main(["chan", "--out", str(tmp_path), "--keep-watching"]) == 0
    assert seen["offline_minutes"] is None
    assert cli.main(["chan", "--out", str(tmp_path / "second")]) == 0
    assert seen["offline_minutes"] == cli.OFFLINE_MINUTES == 3


def test_sign_in_problem_stops_raid_watch_quietly(fake_twitch):
    twitch_api.sign_out()
    errors = []
    eventsub.watch_events("chan", threading.Event(), lambda e: None, on_error=errors.append)
    assert isinstance(errors[0], twitch_api.SignInNeeded)


def test_checks_every_30_seconds_until_live_then_every_minute(fake_twitch, tmp_path, monkeypatch):
    waits = []
    done = threading.Event()

    def fake_wait(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            fake_twitch.streams["chan"] = live()  # goes live
        if len(waits) == 4:
            done.set()
        return done.is_set()

    monkeypatch.setattr(done, "wait", fake_wait)
    cli.record_stream("chan", tmp_path, done)
    assert waits == [30, 30, 60, 60]
