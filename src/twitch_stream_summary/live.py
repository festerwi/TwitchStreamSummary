"""Check whether a Twitch channel is live, without a Twitch login.

Twitch's official API needs a registered developer app, so this uses the public preview
image Twitch shows on its site: a live channel has a real preview, and an offline (or
nonexistent) channel is redirected to a placeholder image.
"""

from __future__ import annotations

import urllib.error
import urllib.request

PREVIEW_URL = "https://static-cdn.jtvnw.net/previews-ttv/live_user_{channel}-80x45.jpg"


def is_live(channel: str, timeout: float = 10) -> bool | None:
    """True if live, False if not live (or no such channel), None if the check failed."""
    try:
        with urllib.request.urlopen(PREVIEW_URL.format(channel=channel), timeout=timeout) as r:
            return "404_preview" not in r.geturl()
    except (urllib.error.URLError, OSError):
        return None
