"""Twitch EventSub over a WebSocket: outgoing raids and title/game changes, as they happen.

- channel.raid (from the channel): Twitch chat doesn't announce an outgoing raid in the raiding
  channel (only the channel being raided gets a notice), so this is how a raid out is noticed.
- channel.update: the streamer changed the stream's title or game.

Both need a signed-in user but no extra permissions.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable

from twitch_stream_summary import twitch_api

EVENTSUB_URL = "wss://eventsub.wss.twitch.tv/ws?keepalive_timeout_seconds=30"


def _connect(url: str, timeout: float):
    """Open a WebSocket. Tests replace this."""
    import websocket  # websocket-client

    return websocket.create_connection(url, timeout=timeout)


def _recv(ws) -> dict | None:
    """The next message as JSON, or None if nothing arrived before the socket's timeout."""
    import websocket

    try:
        text = ws.recv()
    except websocket.WebSocketTimeoutException:
        return None
    return json.loads(text) if text else {}


def watch_events(
    channel: str,
    done: threading.Event,
    on_raid: Callable[[dict], None],
    on_update: Callable[[dict], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
    poll_seconds: float = 1.0,
    retry_seconds: float = 15.0,
) -> None:
    """Until `done` is set, report `channel`'s title/game changes to `on_update(event)` and its
    outgoing raid to `on_raid(event)`; watching ends after a raid.

    A raid event has to_broadcaster_user_login, to_broadcaster_user_name and viewers; an update
    event has title and category_name. Lost connections are retried; failures are reported to
    `on_error` and never stop the program.
    """
    try:
        broadcaster = twitch_api.user_id(channel)
    except twitch_api.TwitchError as e:
        if on_error:
            on_error(e)
        return
    if not broadcaster:
        return

    url = EVENTSUB_URL
    subscribed_session = None
    while not done.is_set():
        ws = None
        try:
            ws = _connect(url, timeout=poll_seconds)
            keepalive = 30.0
            silent = 0.0
            while not done.is_set():
                msg = _recv(ws)
                if msg is None:
                    silent += poll_seconds
                    if silent > keepalive + 10:
                        raise ConnectionError("Twitch EventSub went quiet")
                    continue
                silent = 0.0
                kind = (msg.get("metadata") or {}).get("message_type")
                payload = msg.get("payload") or {}
                if kind == "session_welcome":
                    session = payload["session"]
                    keepalive = float(session.get("keepalive_timeout_seconds") or keepalive)
                    # After a reconnect message the subscription moves with the session by
                    # itself; a brand new session needs it again.
                    if session["id"] != subscribed_session:
                        twitch_api.subscribe(
                            "channel.raid", "1", {"from_broadcaster_user_id": broadcaster}, session["id"]
                        )
                        twitch_api.subscribe(
                            "channel.update", "2", {"broadcaster_user_id": broadcaster}, session["id"]
                        )
                        subscribed_session = session["id"]
                elif kind == "session_reconnect":
                    url = payload["session"]["reconnect_url"]
                    break
                elif kind == "notification":
                    event_type = (payload.get("subscription") or {}).get("type")
                    if event_type == "channel.raid":
                        on_raid(payload.get("event") or {})
                        return
                    if event_type == "channel.update" and on_update:
                        on_update(payload.get("event") or {})
        except twitch_api.SignInNeeded as e:
            if on_error:
                on_error(e)
            return
        except Exception as e:  # network trouble: wait, then start a fresh session
            if on_error:
                on_error(e)
            url = EVENTSUB_URL
            subscribed_session = None
            done.wait(retry_seconds)
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
