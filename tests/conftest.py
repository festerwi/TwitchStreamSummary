"""A fake Twitch for all tests: signed in by default, and no network calls."""

import queue
import urllib.parse

import pytest

from twitch_stream_summary import eventsub, twitch_api


class FakeTwitch:
    def __init__(self):
        self.streams = {}  # login -> stream info as the API returns it
        self.valid_tokens = {"token-1"}
        self.pending_polls = 1  # "authorization_pending" answers before sign-in succeeds
        self.deny = False
        self.calls = []
        self.next_token = 2
        self.subscriptions = []

    def request(self, method, url, form=None, headers=None, timeout=15, json_body=None):
        self.calls.append((method, url, form if json_body is None else json_body))
        if url == twitch_api.DEVICE_URL:
            return 200, {
                "device_code": "dev-code",
                "user_code": "ABCD-EFGH",
                "verification_uri": "https://www.twitch.tv/activate?device-code=ABCD-EFGH",
                "interval": 0,
                "expires_in": 60,
            }
        if url == twitch_api.TOKEN_URL:
            if form["grant_type"] == twitch_api.DEVICE_GRANT:
                if self.deny:
                    return 400, {"message": "access_denied"}
                if self.pending_polls:
                    self.pending_polls -= 1
                    return 400, {"message": "authorization_pending"}
            elif form["grant_type"] == "refresh_token" and form["refresh_token"] != "refresh-ok":
                return 400, {"message": "Invalid refresh token"}
            token = f"token-{self.next_token}"
            self.next_token += 1
            self.valid_tokens = {token}
            return 200, {"access_token": token, "refresh_token": "refresh-ok", "expires_in": 14000}
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.valid_tokens:
            return 401, {"message": "Invalid OAuth token"}
        if url.startswith(twitch_api.USERS_URL):
            login = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["login"][0]
            return 200, {"data": [{"id": f"id-{login}", "login": login}]}
        if url == twitch_api.SUBSCRIPTIONS_URL:
            self.subscriptions.append(json_body)
            return 202, {"data": [{"id": "sub-1", "status": "enabled"}]}
        if url.startswith(twitch_api.STREAMS_URL):
            login = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["user_login"][0]
            return 200, {"data": [self.streams[login]] if login in self.streams else []}
        raise AssertionError(f"unexpected request {url}")


class FakeSocket:
    """A fake EventSub WebSocket: sends a welcome, then whatever the test queues."""

    def __init__(self, server, url):
        self.server, self.url = server, url
        self.inbox = queue.Queue()
        self.closed = False
        n = len(server.sockets)
        self.inbox.put(welcome(f"session-{n}"))
        server.sockets.append(self)

    def recv(self):
        try:
            return self.inbox.get(timeout=0.01)
        except queue.Empty:
            return None

    def close(self):
        self.closed = True


def welcome(session_id, reconnect_url=None):
    return {
        "metadata": {"message_type": "session_welcome"},
        "payload": {"session": {"id": session_id, "keepalive_timeout_seconds": 30, "reconnect_url": reconnect_url}},
    }


def raid_notification(to="Crackly", viewers=500):
    return {
        "metadata": {"message_type": "notification", "subscription_type": "channel.raid"},
        "payload": {
            "subscription": {"type": "channel.raid"},
            "event": {"to_broadcaster_user_login": to.lower(), "to_broadcaster_user_name": to, "viewers": viewers},
        },
    }


@pytest.fixture(autouse=True)
def fake_twitch(monkeypatch, tmp_path_factory):
    fake = FakeTwitch()
    fake.sockets = []
    monkeypatch.setattr(eventsub, "_connect", lambda url, timeout: FakeSocket(fake, url))
    monkeypatch.setattr(eventsub, "_recv", lambda ws: ws.recv())
    monkeypatch.setenv("TWITCH_CLIENT_ID", "test-client")
    monkeypatch.setenv("APPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.setattr(twitch_api, "_request", fake.request)
    twitch_api.save_login({"access_token": "token-1", "refresh_token": "refresh-ok", "expires_at": 4e9})
    return fake


def live(viewers=1234, title="Big stream", game="Fortnite"):
    return {"viewer_count": viewers, "title": title, "game_name": game, "started_at": "2026-12-10T18:00:00Z"}
