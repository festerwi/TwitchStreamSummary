"""Sign in with Twitch, required to use the program, and used to check whether a channel is
live and to read its viewer count, title and game.

Uses Twitch's device code sign-in for a *public* app: the program shows a short code, the user
approves it on Twitch's own website, and Twitch gives the program a read-only token. The
program never sees the user's password, and a public app has no secret to protect, so the
Client ID below is safe to ship inside the .exe.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

# The Client ID of the Twitch app registered for this program (Client Type: Public).
# TWITCH_CLIENT_ID in the environment overrides it, e.g. for testing another app.
CLIENT_ID = "hau61bfy3woebb35lozn9q65abndun"

DEVICE_URL = "https://id.twitch.tv/oauth2/device"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
STREAMS_URL = "https://api.twitch.tv/helix/streams"
USERS_URL = "https://api.twitch.tv/helix/users"
SUBSCRIPTIONS_URL = "https://api.twitch.tv/helix/eventsub/subscriptions"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
SCOPES = ""  # reading public stream info needs no extra permissions


class TwitchError(Exception):
    pass


class SignInNeeded(TwitchError):
    """The user isn't signed in, or the sign-in expired."""


def client_id() -> str:
    return os.environ.get("TWITCH_CLIENT_ID") or CLIENT_ID


def available() -> bool:
    """True when this copy of the program has a Twitch app to sign in with."""
    return bool(client_id())


def token_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    return base / "TwitchStreamSummary" / "twitch_login.json"


def load_login() -> dict | None:
    try:
        data = json.loads(token_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("access_token") else None


def save_login(data: dict | None) -> None:
    path = token_path()
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def signed_in() -> bool:
    return available() and load_login() is not None


def _request(method: str, url: str, form: dict | None = None, headers: dict | None = None,
             timeout: float = 15, json_body: dict | None = None) -> tuple[int, dict]:
    """Send a request and return (HTTP status, JSON body). Tests replace this."""
    headers = dict(headers or {})
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    else:
        data = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except ValueError:
            body = {}
        return e.code, body


def _login_from(body: dict) -> dict:
    return {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token"),
        "expires_at": time.time() + float(body.get("expires_in") or 0),
    }


def start_sign_in() -> dict:
    """Ask Twitch for a sign-in code. Returns user_code, verification_uri, device_code,
    interval and expires_in."""
    if not available():
        raise TwitchError("This copy of the program has no Twitch app set up.")
    status, body = _request("POST", DEVICE_URL, {"client_id": client_id(), "scopes": SCOPES})
    if status != 200 or "device_code" not in body:
        raise TwitchError(body.get("message") or f"Twitch answered {status}")
    return body


def finish_sign_in(device: dict, cancelled: Callable[[], bool] = lambda: False,
                   sleep: Callable[[float], None] = time.sleep) -> bool:
    """Wait until the user approves the code on Twitch's website, then save the login.
    Returns False if it was cancelled, denied or the code expired."""
    interval = float(device.get("interval") or 5)
    deadline = time.monotonic() + float(device.get("expires_in") or 1800)
    form = {
        "client_id": client_id(),
        "scopes": SCOPES,
        "device_code": device["device_code"],
        "grant_type": DEVICE_GRANT,
    }
    while time.monotonic() < deadline and not cancelled():
        status, body = _request("POST", TOKEN_URL, form)
        if status == 200 and "access_token" in body:
            save_login(_login_from(body))
            return True
        message = str(body.get("message", ""))
        if message == "slow_down":
            interval += 5
        elif message != "authorization_pending":
            return False  # denied, expired or invalid
        sleep(interval)
    return False


def sign_out() -> None:
    save_login(None)


def _refresh(login: dict) -> dict:
    if not login.get("refresh_token"):
        raise SignInNeeded("Twitch sign-in expired.")
    status, body = _request(
        "POST",
        TOKEN_URL,
        {"client_id": client_id(), "grant_type": "refresh_token", "refresh_token": login["refresh_token"]},
    )
    if status != 200 or "access_token" not in body:
        save_login(None)
        raise SignInNeeded("Twitch sign-in expired. Sign in again.")
    new = _login_from(body)
    save_login(new)
    return new


def _api(method: str, url: str, json_body: dict | None = None) -> tuple[int, dict]:
    """Call the Twitch API as the signed-in user, refreshing the sign-in when it expires.

    Raises SignInNeeded when not signed in, TwitchError when Twitch can't be reached.
    """
    login = load_login()
    if not available() or login is None:
        raise SignInNeeded("Not signed in to Twitch.")
    if login.get("expires_at", 0) - time.time() < 60:
        login = _refresh(login)
    for attempt in range(2):
        headers = {"Client-Id": client_id(), "Authorization": f"Bearer {login['access_token']}"}
        try:
            status, body = _request(method, url, headers=headers, json_body=json_body)
        except (urllib.error.URLError, OSError) as e:
            raise TwitchError(f"Couldn't reach Twitch: {e}") from e
        if status == 401 and attempt == 0:
            login = _refresh(login)
            continue
        return status, body
    raise SignInNeeded("Twitch sign-in expired. Sign in again.")


def stream_info(channel: str) -> dict | None:
    """The channel's live stream: viewers, title, game and started_at. None when it isn't live
    (or there's no such channel).

    Raises SignInNeeded when not signed in, TwitchError for other failures.
    """
    status, body = _api("GET", f"{STREAMS_URL}?{urllib.parse.urlencode({'user_login': channel})}")
    if status != 200:
        raise TwitchError(body.get("message") or f"Twitch answered {status}")
    streams = body.get("data") or []
    if not streams:
        return None
    s = streams[0]
    return {
        "viewers": int(s.get("viewer_count") or 0),
        "title": s.get("title") or "",
        "game": s.get("game_name") or "",
        "started_at": s.get("started_at") or "",
    }


def user_id(channel: str) -> str | None:
    """The channel's numeric Twitch ID, or None if there's no such channel."""
    status, body = _api("GET", f"{USERS_URL}?{urllib.parse.urlencode({'login': channel})}")
    if status != 200:
        raise TwitchError(body.get("message") or f"Twitch answered {status}")
    users = body.get("data") or []
    return users[0]["id"] if users else None


def subscribe_raids(broadcaster_id: str, session_id: str) -> None:
    """Ask Twitch to send this EventSub WebSocket session the channel's outgoing raids."""
    status, body = _api(
        "POST",
        SUBSCRIPTIONS_URL,
        json_body={
            "type": "channel.raid",
            "version": "1",
            "condition": {"from_broadcaster_user_id": broadcaster_id},
            "transport": {"method": "websocket", "session_id": session_id},
        },
    )
    if status not in (202, 409):  # 409: already subscribed on this session
        raise TwitchError(body.get("message") or f"Twitch answered {status}")
