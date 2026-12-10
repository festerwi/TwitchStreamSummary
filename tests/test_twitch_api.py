import json

import pytest

from twitch_stream_summary import cli, twitch_api
from twitch_stream_summary.summary import compute_stats, format_stats

from conftest import live
from test_cli import msg


def test_stream_info_live_and_offline(fake_twitch):
    fake_twitch.streams["happyhappygal"] = live(viewers=5000, title="Ranked", game="Fortnite")
    assert twitch_api.stream_info("happyhappygal") == {
        "viewers": 5000, "title": "Ranked", "game": "Fortnite", "started_at": "2026-12-10T18:00:00Z"
    }
    assert twitch_api.stream_info("sleepy") is None


def test_expired_token_is_refreshed(fake_twitch):
    fake_twitch.valid_tokens = {"something-else"}  # token-1 no longer accepted
    fake_twitch.streams["x"] = live()
    assert twitch_api.stream_info("x")["viewers"] == 1234
    assert twitch_api.load_login()["access_token"] == "token-2"


def test_failed_refresh_signs_out(fake_twitch):
    twitch_api.save_login({"access_token": "old", "refresh_token": "bad", "expires_at": 0})
    with pytest.raises(twitch_api.SignInNeeded):
        twitch_api.stream_info("x")
    assert not twitch_api.signed_in()


def test_not_signed_in():
    twitch_api.sign_out()
    assert not twitch_api.signed_in()
    with pytest.raises(twitch_api.SignInNeeded):
        twitch_api.stream_info("x")


def test_device_sign_in(fake_twitch):
    twitch_api.sign_out()
    device = twitch_api.start_sign_in()
    assert device["user_code"] == "ABCD-EFGH"
    assert twitch_api.finish_sign_in(device, sleep=lambda s: None)
    assert twitch_api.signed_in()
    sent = [c[2] for c in fake_twitch.calls if c[1] == twitch_api.TOKEN_URL]
    assert all("client_secret" not in f for f in sent)  # public app: no secret anywhere


def test_denied_sign_in(fake_twitch):
    twitch_api.sign_out()
    fake_twitch.deny = True
    assert not twitch_api.finish_sign_in(twitch_api.start_sign_in(), sleep=lambda s: None)
    assert not twitch_api.signed_in()


def test_no_client_id(monkeypatch):
    monkeypatch.delenv("TWITCH_CLIENT_ID")
    monkeypatch.setattr(twitch_api, "CLIENT_ID", "")
    assert not twitch_api.available() and not twitch_api.signed_in()
    assert cli.main(["--summarize", "nowhere"]) == 1


def test_viewers_recorded_and_summarized(fake_twitch, tmp_path):
    import threading

    fake_twitch.streams["chan"] = live(viewers=100, title="Chill", game="Art")
    done = threading.Event()
    seen = []

    def on_stream(info):
        seen.append(info)
        fake_twitch.streams["chan"] = live(viewers=300, title="Chill", game="Art")
        if len(seen) == 2:
            done.set()

    cli.record_stream("chan", tmp_path, done, on_stream, every=0.01)
    samples = cli.load_stream_samples(tmp_path)
    assert [s["viewers"] for s in samples] == [100, 300]
    out = format_stats("chan", compute_stats([msg("hello there chat", "a")], channel="chan", stream=samples))
    assert "**Stream:** Chill (Art)" in out
    assert "peak 300" in out and "average 200" in out
    assert json.loads((tmp_path / "stream.jsonl").read_text().splitlines()[0])["title"] == "Chill"
