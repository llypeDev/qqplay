"""Serve uploaded media with byte-range support.

Django's ``static.serve`` answers 200 with the whole file regardless of the
``Range`` header. Browsers need 206 to seek inside a progressive file, and iOS
Safari refuses to play video without it. This view implements the subset of
RFC 7233 that matters: a single range, open-ended ranges and suffix ranges.

Behind a web server that understands ``X-Accel-Redirect`` (Caddy in
``docker-compose.prod.yml``, or nginx), set ``MEDIA_ACCEL_REDIRECT``: this view
still finds the file and decides the headers it goes out with, and the server
sends the bytes, answering ranges and slow connections without holding a
worker of the application.

Every request reaches this module, so it is the gate. The files of a private
item are answered 404 on a plain ``/media/`` link and served only on a signed
one, ``/media/s/<token>/...`` (see apps/media/signing.py). The check runs
before the file is handed over, so a signed link is never a bypass.
"""
import mimetypes
import os
import posixpath
import re
from urllib.parse import quote

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils._os import safe_join

from . import signing
from .access import LINK_VISIBILITY
from .models import Media, Subtitle

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
#: Longest number a Range may carry: 18 digits is far beyond any file.
MAX_RANGE_DIGITS = 18

# Python's mimetypes does not know these on every platform.
EXTRA_TYPES = {
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
    ".vtt": "text/vtt; charset=utf-8",
    ".m4s": "video/iso.segment",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".m4a": "audio/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".weba": "audio/webm",
    ".ogv": "video/ogg",
    ".oga": "audio/ogg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".heic": "image/heic",
}


def content_type_for(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in EXTRA_TYPES:
        return EXTRA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


#: Types a browser may render inline from our origin. Anything else (HTML,
#: JavaScript, XML…) is downloaded instead, so an upload can never run script
#: with the portal's cookies.
INLINE_PREFIXES = ("video/", "audio/", "image/")
INLINE_TYPES = {
    "application/pdf",
    "application/vnd.apple.mpegurl",
    "text/vtt; charset=utf-8",
}

#: Applied to every media response. Harmless for <video> and <img>, which
#: ignore it, and it neuters an SVG or text file opened directly.
SANDBOX_POLICY = "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'"


def _harden(response, content_type: str, filename: str) -> None:
    response["X-Content-Type-Options"] = "nosniff"
    inline = content_type in INLINE_TYPES or (
        content_type.startswith(INLINE_PREFIXES) and content_type != "image/svg+xml"
    )
    if content_type == "image/svg+xml":
        inline = True  # shown as a picture, but sandboxed below
    if not inline:
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    if content_type != "application/pdf":
        # Chrome's PDF viewer will not run inside a sandboxed document.
        response["Content-Security-Policy"] = SANDBOX_POLICY


def _hand_over(full_path: str, content_type: str, filename: str) -> HttpResponse:
    """An empty answer telling the web server in front which file to send.

    The server copies the headers set here and handles ``Range`` and
    conditional requests itself, so none of that happens in this process.
    """
    relative = os.path.relpath(full_path, os.path.abspath(str(settings.MEDIA_ROOT)))
    prefix = settings.MEDIA_ACCEL_REDIRECT.rstrip("/")
    response = HttpResponse(content_type=content_type)
    response["X-Accel-Redirect"] = f"{prefix}/{quote(relative.replace(os.sep, '/'))}"
    _harden(response, content_type, filename)
    return response


class _LimitedReader:
    """Hands out at most ``length`` bytes, so a partial response stops there."""

    def __init__(self, handle, length: int):
        self.handle = handle
        self.remaining = length

    def read(self, size: int = -1) -> bytes:
        if self.remaining <= 0:
            return b""
        if size is None or size < 0:
            size = self.remaining
        chunk = self.handle.read(min(size, self.remaining))
        self.remaining -= len(chunk)
        return chunk

    def close(self) -> None:
        self.handle.close()


#: Folders under MEDIA_ROOT with an owner or a purpose of their own: ``media``
#: (one folder per item: original, poster, HLS, storyboard), ``subtitles`` (track
#: files) and ``uploads`` (parts of uploads still arriving).
PROTECTED_ROOTS = ("media", "subtitles", "uploads")

#: ``media/AAAA/MM/<uid>/...``: an item's own folder. The uid is written in lower case.
MEDIA_FOLDER_RE = re.compile(r"^media/\d{4}/\d{2}/([A-Za-z0-9_-]+)/")

#: The only shape a path under ``media/`` takes: ``media/AAAA/MM/<uid in lower case>/<file>``
#: and below. Anything else under ``media/`` (a short name, a capital) is refused.
CANONICAL_MEDIA_RE = re.compile(r"^media/\d{4}/\d{2}/[0-9a-z_-]+/[^/]+(/[^/]+)*$")
#: ``subtitles/AAAA/MM/<file>``, the folder Django writes track files to.
CANONICAL_SUBTITLES_RE = re.compile(r"^subtitles/\d{4}/\d{2}/[^/]+$")


def normalised(path: str) -> str:
    """The path the file is read from, written the one way every check sees it.

    ``media//2026/..`` and ``media/../media/2026/..`` name the same file as the
    plain path, so the owner is looked up on this form and the same form is
    delivered.
    """
    return posixpath.normpath(path.replace("\\", "/"))


def refused_spelling(path: str) -> bool:
    """True for a spelling that names a protected folder another way: another
    case (``MEDIA/``), a trailing dot or space on any segment, a uid in capitals.

    Windows reads those as the same folder, so they are refused on every
    system, and the owner check never has to guess what a name means.
    """
    # A tilde is the 8.3 short name Windows gives a folder (``GL4AY9~1`` for a uid,
    # ``SUBTIT~1`` for subtitles). Django strips ``~`` from every stored name, so
    # no real file has one, and any path that has one is refused.
    if "~" in path:
        return True
    head = path.split("/", 1)[0]
    if head.lower().rstrip(". ") not in PROTECTED_ROOTS:
        return False
    if head not in PROTECTED_ROOTS:
        return True
    if any(segment != segment.rstrip(". ") for segment in path.split("/")):
        return True
    if head == "media":
        # Every legitimate path under media/ is the item's own folder in canonical form.
        return not CANONICAL_MEDIA_RE.match(path)
    if head == "subtitles":
        return not CANONICAL_SUBTITLES_RE.match(path)
    return False


def owning_media(path: str):
    """The item whose file ``path`` is, or ``None`` when no item owns it.

    ``path`` must be ``normalised``. An item's files live in its own folder.
    Subtitle tracks live in ``subtitles/AAAA/MM/``, outside that folder, so they
    are found through the track row that points at them. Anything else (avatars,
    uploads in progress) belongs to no item.
    """
    match = MEDIA_FOLDER_RE.match(path)
    if match:
        return Media.objects.filter(uid=match.group(1)).first()
    if path.startswith("subtitles/"):
        track = Subtitle.objects.select_related("media").filter(file=path).first()
        return track.media if track else None
    return None


def serve_media(request, path: str):
    """A link without a token. Files of a private item are not served here,
    whatever their name: they answer 404 until the owner's signed link is used."""
    path = normalised(path)
    if refused_spelling(path):
        raise Http404("media not found")
    owner = owning_media(path)
    if owner is not None and owner.visibility not in LINK_VISIBILITY:
        raise Http404("media not found")
    return _deliver(request, path)


def serve_signed_media(request, token: str, path: str):
    """``/media/s/<token>/<path>``: a file of one item, while its token is valid.

    The token must be the item's own (the uid is read from the path), so a
    token for one video opens nothing of another. The answer may be cached
    privately until the token stops being accepted.
    """
    path = normalised(path)
    if refused_spelling(path):
        raise Http404("media not found")
    owner = owning_media(path)
    window = signing.check(token, owner.uid) if owner is not None else None
    if window is None:
        raise Http404("media not found")
    response = _deliver(request, path)
    response["Cache-Control"] = f"private, max-age={signing.max_age(window)}"
    return response


#: Folders under MEDIA_ROOT that hold work in progress, not files to send.
#: ``uploads/<session>/part.bin`` is an upload still arriving (deleted once the
#: item is created). Nothing under these folders is served, with or without a
#: token: the gate is in ``_deliver``, which both routes go through.
WORK_FOLDERS = ("uploads",)


def is_work_folder(path: str) -> bool:
    # Case and the trailing dots and spaces Windows ignores are folded, so
    # ``Uploads/`` or ``uploads./`` cannot name the same folder by another spelling.
    head = path.split("/", 1)[0].lower().rstrip(". ")
    return head in WORK_FOLDERS


def _deliver(request, path: str):
    if is_work_folder(path):
        raise Http404("media not found")
    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), path)
    except Exception as exc:  # noqa: BLE001 - anything odd here is a 404
        raise Http404("media not found") from exc

    if not os.path.isfile(full_path):
        raise Http404("media not found")

    content_type = content_type_for(full_path)
    filename = os.path.basename(full_path).replace('"', "")

    if settings.MEDIA_ACCEL_REDIRECT:
        return _hand_over(full_path, content_type, filename)

    size = os.path.getsize(full_path)
    header = request.headers.get("Range", "").strip()
    match = RANGE_RE.match(header) if header else None

    if match is None or (match.group(1) == "" and match.group(2) == ""):
        response = FileResponse(open(full_path, "rb"), content_type=content_type)
        response["Accept-Ranges"] = "bytes"
        response["Content-Length"] = str(size)
        _harden(response, content_type, filename)
        return response

    first, last = match.group(1), match.group(2)

    if len(first) > MAX_RANGE_DIGITS or len(last) > MAX_RANGE_DIGITS:
        # Beyond any real file. Refused before int(): a long string of digits
        # would otherwise hit Python's limit on int conversion and answer 500.
        unsatisfiable = HttpResponse(status=416)
        unsatisfiable["Content-Range"] = f"bytes */{size}"
        return unsatisfiable

    if first == "" and (int(last) == 0 or size == 0):
        unsatisfiable = HttpResponse(status=416)
        unsatisfiable["Content-Range"] = f"bytes */{size}"
        return unsatisfiable

    if first == "":
        # Suffix range: the last N bytes.
        length = min(int(last), size)
        start = size - length
        end = size - 1
    else:
        start = int(first)
        if start >= size:
            unsatisfiable = HttpResponse(status=416)
            unsatisfiable["Content-Range"] = f"bytes */{size}"
            return unsatisfiable
        end = min(int(last), size - 1) if last else size - 1
        if end < start:
            invalid = HttpResponse(status=416)
            invalid["Content-Range"] = f"bytes */{size}"
            return invalid

    length = end - start + 1

    handle = open(full_path, "rb")
    handle.seek(start)

    response = FileResponse(_LimitedReader(handle, length), content_type=content_type)
    response.status_code = 206
    response["Accept-Ranges"] = "bytes"
    response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Content-Length"] = str(length)
    _harden(response, content_type, filename)
    return response
