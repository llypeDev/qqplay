"""Signed links to the files of a private media item.

The files of a private item (original, poster, storyboard, HLS playlists and
segments, subtitle tracks) are never sent to a request that only knows the
URL. Their links carry a token in the path::

    /media/s/<token>/media/2026/11/<uid>/hls/master.m3u8

The token is ``<window>.<signature>``. The signature is an HMAC over the item's
uid and the window number, keyed from SECRET_KEY with its own salt, so one
token covers the whole folder of an item. The relative paths inside the
playlists (``720p/index.m3u8``, ``seg_00001.ts``) inherit the prefix, so the
players need no change, and a page or a school's frame that fetches the bytes
without cookies or headers still works.

A window lasts ``MEDIA_SIGNED_URL_SECONDS``. A token made in window *w* is
accepted during *w* and during *w+1*, so whoever started watching just before a
window ends keeps at least one full window of playback. Every link made for an
item in the same window is identical, which keeps caches useful.

Only ``apps.media.serving`` checks tokens; ``apps.media.models`` signs the URLs
of private items. Public and unlisted items keep their plain URLs.
"""
import hmac
import re
import time

from django.conf import settings
from django.utils.crypto import salted_hmac

#: Names the key in the HMAC, so no other signature made with SECRET_KEY counts.
SALT = "qqplay-media-v1"
#: ``fullmatch``, not ``match`` with ``$``: ``$`` also matches before a final newline.
TOKEN_RE = re.compile(r"([0-9a-f]{1,12})\.([0-9a-f]{64})")


def _now() -> float:
    return time.time()


def window_seconds() -> int:
    return max(60, int(settings.MEDIA_SIGNED_URL_SECONDS))


def current_window(now: float | None = None) -> int:
    return int((_now() if now is None else now) // window_seconds())


def _signature(uid: str, window: int) -> str:
    return salted_hmac(SALT, f"{uid}:{window}", algorithm="sha256").hexdigest()


def token_for(uid: str) -> str:
    """The token for ``uid`` in the window that is current now."""
    window = current_window()
    return f"{window:x}.{_signature(uid, window)}"


def protect(uid: str, relative: str) -> str:
    """``relative`` (a path under MEDIA_ROOT) as a signed path for item ``uid``."""
    return f"s/{token_for(uid)}/{relative}"


def check(token: str, uid: str) -> int | None:
    """The window ``token`` was made in if it is valid for ``uid`` now, else ``None``."""
    match = TOKEN_RE.fullmatch(token or "")
    if match is None:
        return None
    window = int(match.group(1), 16)
    current = current_window()
    if window not in (current - 1, current):
        return None
    if not hmac.compare_digest(match.group(2), _signature(uid, window)):
        return None
    return window


def max_age(window: int) -> int:
    """Seconds until a token from ``window`` stops being accepted: the end of the next window."""
    end = (window + 2) * window_seconds()
    return max(0, int(end - _now()))
