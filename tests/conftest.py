"""A fake Twitch for all tests: signed in by default, and no network calls."""

import urllib.parse

import pytest

from twitch_stream_summary import twitch_api


class FakeTwitch:
    def __init__(self):
        self.streams = {}  # login -> stream info as the API returns it
        self.valid_tokens = {"token-1"}
        self.pending_polls = 1  # "authorization_pending" answers before sign-in succeeds
        self.deny = False
        self.calls = []
        self.next_token = 2

    def request(self, method, url, form=None, headers=None, timeout=15):
        self.calls.append((method, url, form))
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
        if url.startswith(twitch_api.STREAMS_URL):
            if headers.get("Authorization", "").removeprefix("Bearer ") not in self.valid_tokens:
                return 401, {"message": "Invalid OAuth token"}
            login = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["user_login"][0]
            return 200, {"data": [self.streams[login]] if login in self.streams else []}
        raise AssertionError(f"unexpected request {url}")


@pytest.fixture(autouse=True)
def fake_twitch(monkeypatch, tmp_path_factory):
    fake = FakeTwitch()
    monkeypatch.setenv("TWITCH_CLIENT_ID", "test-client")
    monkeypatch.setenv("APPDATA", str(tmp_path_factory.mktemp("appdata")))
    monkeypatch.setattr(twitch_api, "_request", fake.request)
    twitch_api.save_login({"access_token": "token-1", "refresh_token": "refresh-ok", "expires_at": 4e9})
    return fake


def live(viewers=1234, title="Big stream", game="Fortnite"):
    return {"viewer_count": viewers, "title": title, "game_name": game, "started_at": "2026-12-10T18:00:00Z"}
