"""The school's content on QQplay, kept in step by the school's server.

Each video, audio or PDF lesson is a media item, each course or class a
playlist, each online class a live. The school is the source of truth: it
sends its desired state under its own ids (``external_id``), and sending the
same request twice changes nothing, because an external id names one object
(``ContentRef``). The token is the one of api.py (``"scope": "api"``), and the
objects belong to the integration's owner.

    POST   media/uploads/                              start sending a file
    GET    media/uploads/<upload_id>/                  where it got to (resume)
    PUT    media/uploads/<upload_id>/chunk/?index=N    one part, in order
    POST   media/uploads/<upload_id>/complete/         the media item (201)
    DELETE media/uploads/<upload_id>/                  cancel it and its bytes
    GET    media/by-ref/<external_id>/
    GET    media/<uid>/     PATCH (title, description)     DELETE
    PUT    media/<uid>/subtitles/<lang>/                WebVTT or SubRip, 1 MB
    DELETE media/<uid>/subtitles/<lang>/
    GET    playlists/                                   the integration's, 200 at a time
    PUT    playlists/by-ref/<external_id>/              the items, in order (201 or 200)
    GET    playlists/by-ref/<external_id>/
    DELETE playlists/by-ref/<external_id>/              the media items stay
    PUT    lives/by-ref/<external_id>/                  always private (201 or 200)
    GET    lives/by-ref/<external_id>/
    DELETE lives/by-ref/<external_id>/                  409 while on air

Everything here is found through the integration's own ``ContentRef`` links.
A ``uid`` route answers 404 for a media item that this integration did not
create, even when another integration of the same owner did: that is what
keeps two integrations of one owner apart. Errors are ``{"code", "message"}``,
with the field that failed when one did, and no error of these routes is an
HTML page: anything unexpected comes back as ``server_error``.
"""
from __future__ import annotations

import logging
import re
import shutil
from collections import Counter
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, SuspiciousFileOperation
from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.live.models import Live
from apps.media import subtitles as subs
from apps.media.models import Media, Playlist, PlaylistItem, Subtitle, SubtitleCue
from apps.uploader import services
from apps.uploader.services import UploadRefused

from .api import NUL, BadBody, _apply, _body, _live_out, _page, server_api
from .models import ApiUpload, ContentRef, WebhookDelivery

logger = logging.getLogger(__name__)

MEDIA = ContentRef.Kind.MEDIA
PLAYLIST = ContentRef.Kind.PLAYLIST
LIVE = ContentRef.Kind.LIVE

MAX_TOTAL_SIZE = 4 * 1024 * 1024 * 1024
API_KINDS = (Media.Kind.VIDEO, Media.Kind.AUDIO, Media.Kind.DOCUMENT)
MAX_SUBTITLE_BYTES = 1024 * 1024
MAX_DESCRIPTION = 10000
#: Playlists in one answer about the integration's playlists.
PAGE = 200
PDF_MAGIC = b"%PDF-"

EXTERNAL_ID = re.compile(r"\S{1,200}")
LANGUAGE = re.compile(r"[a-z]{2,3}(-[a-z0-9]{1,8})*")
# -- answers ----------------------------------------------------------------

def _coded(code: str, message: str, status: int = 400, **extra) -> JsonResponse:
    """An answer of the content API. Every 400 names its field; "body" is the
    whole request when no single field is the problem."""
    if status == 400:
        extra.setdefault("field", "body")
    return JsonResponse({"code": code, "message": message, **extra}, status=status)


def _invalid(message: str, field: str = "") -> JsonResponse:
    return _coded("invalid", message, 400, **({"field": field} if field else {}))


def _not_found(message: str) -> JsonResponse:
    return _coded("not_found", message, 404)


def _not_allowed() -> JsonResponse:
    return _coded("not_allowed", _("Not allowed."), 405)


def _refusal(error: UploadRefused) -> JsonResponse:
    return _coded(error.code or "invalid", error.message, error.status, **error.extra)


def _exists(integration, media: Media, external_id: str) -> JsonResponse:
    return _coded(
        "exists", _("There is already a media item under this external id."), 409,
        media=_media_out(media, external_id, integration),
    )


class _Invalid(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class _Taken(Exception):
    def __init__(self, media: Media):
        super().__init__(media.uid)
        self.media = media


def _contained(view):
    """Every failure of a content route comes back as JSON, never as Django's
    HTML error page: a refused body, an unsafe file name, or anything else
    (logged, and answered with a generic ``server_error``)."""

    @wraps(view)
    def wrapper(request, integration, *args, **kwargs):
        for value in kwargs.values():
            if isinstance(value, str) and NUL in value:
                return _invalid(_("Text cannot contain the NUL character."))
        try:
            return view(request, integration, *args, **kwargs)
        except BadBody as bad:
            return _coded(bad.code, bad.message, 400, field=bad.field or "body")
        except RequestDataTooBig:  # over what Django reads at once: the same answer as a size limit
            return _coded("too_large", _("The body is too large."), 413)
        except SuspiciousFileOperation:
            return _invalid(_("That file name is not allowed."), "filename")
        except Exception:  # noqa: BLE001 - the answer must be JSON, whatever broke
            logger.exception("content API request failed")
            return _coded("server_error", _("The server could not finish the request."), 500)

    return wrapper


def _api(view):
    """A content route: the school's token, then the JSON guarantees above."""
    return server_api(_contained(view))


# -- values -----------------------------------------------------------------


def _json(request) -> dict:
    """The JSON object of a content request: _body checks what can be stored."""
    return _body(request)


def _external_id(value) -> str | None:
    if isinstance(value, str) and EXTERNAL_ID.fullmatch(value) and not value.endswith("/"):
        return value
    return None


def _title(value) -> str:
    return value.strip()[:255] if isinstance(value, str) else ""


def _description(value) -> str:
    return value[:MAX_DESCRIPTION] if isinstance(value, str) else ""


def _file_name(value) -> str:
    """The last part of the name the school sent, or '' when there is no name:
    '', '.' and '..' are not files."""
    if not isinstance(value, str):
        return ""
    # Trailing dots and spaces are not part of a name (Windows drops them), so
    # "aula.pdf." is a PDF: the extension is checked on the name as it is kept.
    name = re.split(r"[\\/]", value.strip())[-1].strip().rstrip(" .")[:255]
    return "" if name in ("", ".", "..") else name


def _language(raw: str) -> str | None:
    value = (raw or "").strip().lower().replace("_", "-")
    return value if len(value) <= 16 and LANGUAGE.fullmatch(value) else None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _declared(request) -> int:
    try:
        return int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return 0


# -- what the objects look like ---------------------------------------------

def _media_out(media: Media, external_id: str | None, integration) -> dict:
    # The school's frame: a private item opens to its people once they sign in (?school=).
    return {
        "id": media.uid,
        "external_id": external_id,
        "kind": media.kind,
        "title": media.title,
        "description": media.description,
        "state": media.state,
        "failure_reason": media.failure_reason,
        "duration": round(float(media.duration_seconds or 0), 1),
        "visibility": media.visibility,
        "created_at": media.created_at.isoformat(),
        "embed_url": (
            settings.SITE_URL + reverse("core:embed", args=[media.uid])
            + "?" + urlencode({"school": integration.key})
        ),
    }


def _playlist_out(playlist: Playlist, external_id: str | None) -> dict:
    return {
        "id": playlist.uid,
        "external_id": external_id,
        "title": playlist.title,
        "description": playlist.description,
        "visibility": playlist.visibility,
        "items": [
            {"id": entry.media.uid, "title": entry.media.title, "kind": entry.media.kind, "position": entry.position}
            for entry in playlist.entries.select_related("media")
        ],
        "url": settings.SITE_URL + reverse("core:playlist", args=[playlist.uid]),
    }


# -- lookups ----------------------------------------------------------------

def _ref(integration, kind: str, external_id: str, lock: bool = False) -> ContentRef | None:
    # No select_related here: a locked query may not join a nullable side.
    found = ContentRef.objects.filter(integration=integration, kind=kind, external_id=external_id)
    if lock:
        found = found.select_for_update()
    return found.first()


def _owned_media(integration, uid: str) -> Media | None:
    """A media item this integration created (it has a link of its own to it).
    Another integration's item, even of the same owner, is simply not there."""
    return (
        Media.objects.filter(owner_id=integration.owner_id, uid=uid, content_refs__integration=integration)
        .first()
    )


def _external_of(integration, media: Media) -> str | None:
    return (
        ContentRef.objects.filter(integration=integration, kind=MEDIA, media=media)
        .values_list("external_id", flat=True).first()
    )


def _claim(integration, kind: str, external_id: str, write):
    """The object an external id names, written by ``write(obj)``: ``obj`` is
    None when there is none yet, and ``write`` returns the object it saved.
    Created with its link in one transaction. Two requests racing for the same
    id: the database lets one create it, and the other runs again and finds it.
    Returns (object, created)."""
    for attempt in (1, 2):
        try:
            with transaction.atomic():
                ref = _ref(integration, kind, external_id, lock=True)
                if ref is None:
                    obj = write(None)
                    ContentRef.objects.create(
                        integration=integration, kind=kind, external_id=external_id, **{kind: obj},
                    )
                    return obj, True
                return write(ref.target), False
        except IntegrityError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def _set_items(playlist: Playlist, medias: list[Media]) -> None:
    """Make the playlist hold exactly these media items, in this order, changing
    only what differs from what it holds."""
    wanted = [media.pk for media in medias]
    PlaylistItem.objects.filter(playlist=playlist).exclude(media_id__in=wanted).delete()
    current = {item.media_id: item for item in PlaylistItem.objects.filter(playlist=playlist)}
    fresh = []
    for position, media in enumerate(medias):
        item = current.get(media.pk)
        if item is None:
            fresh.append(PlaylistItem(playlist=playlist, media=media, position=position))
        elif item.position != position:
            PlaylistItem.objects.filter(pk=item.pk).update(position=position)
    PlaylistItem.objects.bulk_create(fresh)


def put_playlist(integration, external_id: str, title: str, description: str, medias: list[Media]):
    """The playlist under this external id holds exactly these media items, in
    this order, and is always private. Returns (playlist, created)."""

    def write(playlist):
        if playlist is None:
            playlist = Playlist(owner_id=integration.owner_id)
        playlist.title = title[:255]
        playlist.description = description
        playlist.visibility = Media.Visibility.PRIVATE
        playlist.save()
        _set_items(playlist, medias)
        return playlist

    # Whatever the studio did to these items, the school's content stays private.
    Media.objects.filter(pk__in=[media.pk for media in medias]).exclude(
        visibility=Media.Visibility.PRIVATE,
    ).update(visibility=Media.Visibility.PRIVATE)
    return _claim(integration, PLAYLIST, external_id, write)


# -- uploads ----------------------------------------------------------------

def _upload_of(integration, upload_id) -> ApiUpload | None:
    return ApiUpload.objects.select_related("session").filter(integration=integration, session_id=upload_id).first()


def _is_pdf(upload: ApiUpload) -> bool:
    with upload.session.part_path.open("rb") as handle:
        return handle.read(len(PDF_MAGIC)) == PDF_MAGIC


def _refuse(upload: ApiUpload, message: str) -> None:
    """Turn the upload away for good: its bytes go, and the upload says why."""
    upload.refused_reason = message[:200]
    upload.save(update_fields=["refused_reason"])
    upload.session.discard_part()


@_api
def upload_start(request, integration):
    """POST {external_id, kind, title, description?, filename, total_size, chunk_size?}"""
    if request.method != "POST":
        return _not_allowed()
    data = _json(request)

    external_id = _external_id(data.get("external_id"))
    if external_id is None:
        return _invalid(_("The external id has 1 to 200 characters, with no spaces."), "external_id")
    kind = data.get("kind")
    if kind not in API_KINDS:
        return _invalid(_("kind is video, audio or document."), "kind")
    title = _title(data.get("title"))
    if not title:
        return _invalid(_("The media item needs a title."), "title")
    filename = _file_name(data.get("filename"))
    if not filename:
        return _invalid(_("The file needs a name."), "filename")
    if kind == Media.Kind.DOCUMENT and not filename.lower().endswith(".pdf"):
        return _invalid(_("A document is a PDF file (.pdf)."), "kind")
    if kind != Media.Kind.DOCUMENT and filename.lower().endswith(".pdf"):
        return _invalid(_("A PDF is sent as kind document."), "kind")
    total_size = data.get("total_size")
    if _is_int(total_size) and total_size > MAX_TOTAL_SIZE:
        return _coded("too_large", _("The file is larger than 4 GB."), 413)
    if not _is_int(total_size) or total_size < 1:
        return _invalid(_("total_size is the file's size in bytes."), "total_size")
    chunk_size = data.get("chunk_size", services.DEFAULT_CHUNK)
    if not _is_int(chunk_size):
        return _invalid(_("chunk_size is a whole number of bytes."), "chunk_size")

    existing = _ref(integration, MEDIA, external_id)
    if existing is not None and existing.media.state != Media.State.FAILED:
        return _exists(integration, existing.media, external_id)

    try:
        session = services.start(
            integration.owner, filename=filename, total_size=total_size, chunk_size=chunk_size,
        )
    except UploadRefused as error:
        return _refusal(error)
    ApiUpload.objects.create(
        session=session, integration=integration, external_id=external_id, kind=kind,
        title=title, description=_description(data.get("description")),
    )
    return JsonResponse(
        {"upload_id": str(session.id), "chunk_size": session.chunk_size, "next_index": session.next_index},
        status=201,
    )


@_api
def upload_detail(request, integration, upload_id):
    upload = _upload_of(integration, upload_id)
    if upload is None:
        return _not_found(_("No such upload."))
    session = upload.session
    if request.method == "DELETE":
        if session.completed:
            return _coded("completed", _("This upload was already completed."), 400)
        session.discard_part()
        session.delete()
        return HttpResponse(status=204)
    if request.method != "GET":
        return _not_allowed()
    # The part file is the truth: if bytes were lost, the next part starts again.
    on_disk = session.bytes_on_disk()
    if not session.completed and on_disk != session.received_bytes:
        session.realign(on_disk)
    return JsonResponse({
        "upload_id": str(session.id),
        "received": session.received_bytes,
        "next_index": session.next_index,
        "total_size": session.total_size,
        "refused": upload.refused_reason or None,
    })


@_api
def upload_chunk(request, integration, upload_id):
    if request.method != "PUT":
        return _not_allowed()
    upload = _upload_of(integration, upload_id)
    if upload is None:
        return _not_found(_("No such upload."))
    if upload.refused_reason:
        return _coded("refused", upload.refused_reason, 400)
    try:
        index = int(request.GET.get("index", ""))
    except ValueError:
        return _invalid(_("The index query parameter is required."), "index")
    try:
        services.write_part(upload.session, index, request, _declared(request))
    except UploadRefused as error:
        return _refusal(error)
    return JsonResponse({"next_index": upload.session.next_index})


def _store(integration, upload: ApiUpload) -> Media:
    """The media item the upload becomes, filed under its external id. A failed
    item under that id is replaced in place (same uid, same playlists); any
    other item under it refuses the upload."""
    session = upload.session
    with transaction.atomic():
        ref = _ref(integration, MEDIA, upload.external_id, lock=True)
        if ref is None:
            media = Media(
                owner_id=integration.owner_id,
                title=upload.title,
                description=upload.description,
                kind=upload.kind,
                visibility=Media.Visibility.PRIVATE,
                original_name=session.filename,
                size_bytes=session.total_size,
            )
            media.save()
            try:
                with transaction.atomic():
                    ContentRef.objects.create(
                        integration=integration, kind=MEDIA, external_id=upload.external_id, media=media,
                    )
            except IntegrityError:
                taken = _ref(integration, MEDIA, upload.external_id)
                raise _Taken(taken.media) from None
        else:
            media = ref.media
            if media.state != Media.State.FAILED:
                raise _Taken(media)
            _renew(media, upload)
        services.attach(session, media)
    return media


def _renew(media: Media, upload: ApiUpload) -> None:
    """Empty a failed item so the new file can take its place: the old file and
    everything derived from it go, the uid and the playlists stay."""
    folder = media.media_directory()
    if folder is not None and folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    media.file = ""
    media.poster = ""
    media.hls_playlist = ""
    media.storyboard = ""
    media.storyboard_meta = {}
    media.kind = upload.kind
    media.title = upload.title
    media.description = upload.description
    media.original_name = upload.session.filename
    media.size_bytes = upload.session.total_size
    media.duration_seconds = 0
    media.width = media.height = 0
    media.visibility = Media.Visibility.PRIVATE
    media.state = Media.State.PENDING
    media.failure_reason = ""
    media.published_at = None
    media.save()


def _queue_processing(media_pk) -> None:
    """Start the encoder on a media item. If the queue refuses the job, the item
    is marked failed with the reason, so a new upload may replace it (see _renew)."""
    from apps.media.tasks import process_media

    try:
        process_media.delay(str(media_pk))
    except Exception:  # noqa: BLE001 - whatever the broker raised, the item must not stay pending
        logger.exception("media %s could not be queued for processing", media_pk)
        Media.objects.filter(pk=media_pk).update(
            state=Media.State.FAILED,
            failure_reason=_("The file arrived, but it could not be queued for processing: send it again."),
        )


@_api
def upload_complete(request, integration, upload_id):
    if request.method != "POST":
        return _not_allowed()
    upload = _upload_of(integration, upload_id)
    if upload is None:
        return _not_found(_("No such upload."))
    if upload.refused_reason:
        return _coded("refused", upload.refused_reason, 400)
    try:
        services.ensure_complete(upload.session)
    except UploadRefused as error:
        return _refusal(error)
    if upload.kind == Media.Kind.DOCUMENT and not _is_pdf(upload):
        message = _("The file is not a PDF: it does not start with %PDF-.")
        _refuse(upload, message)
        return _coded("invalid", message, 400, field="kind")
    try:
        media = _store(integration, upload)
    except _Taken as taken:
        return _exists(integration, taken.media, upload.external_id)
    services.discard(upload.session)

    # Queued once the completion is committed; a queue that refuses the job marks
    # the item failed, so it is not left pending for good (see _queue_processing).
    transaction.on_commit(lambda: _queue_processing(media.pk))
    media.refresh_from_db()
    # The school's playlists that list this item join it now (school_events.py).
    from .school_events import media_arrived

    media_arrived(integration, upload.external_id)
    return JsonResponse({"media": _media_out(media, upload.external_id, integration)}, status=201)


# -- media items ------------------------------------------------------------

@_api
def media_by_ref(request, integration, external_id: str):
    if request.method != "GET":
        return _not_allowed()
    ref = _ref(integration, MEDIA, external_id)
    if ref is None:
        return _not_found(_("No such media item."))
    return JsonResponse({"media": _media_out(ref.media, external_id, integration)})


@_api
def media_detail(request, integration, uid: str):
    media = _owned_media(integration, uid)
    if media is None:
        return _not_found(_("No such media item."))
    if request.method == "GET":
        return JsonResponse({"media": _media_out(media, _external_of(integration, media), integration)})
    if request.method == "PATCH":
        data = _json(request)
        if "title" in data:
            title = _title(data["title"])
            if not title:
                return _invalid(_("The media item needs a title."), "title")
            media.title = title
        if "description" in data:
            media.description = _description(data["description"])
        media.save(update_fields=["title", "description", "updated_at"])
        return JsonResponse({"media": _media_out(media, _external_of(integration, media), integration)})
    if request.method == "DELETE":
        delete_media(integration, media)
        return HttpResponse(status=204)
    return _not_allowed()


def delete_media(integration, media: Media) -> None:
    """Delete a media item, and the news kept about its viewers (webhooks.py)."""
    with transaction.atomic():
        WebhookDelivery.objects.filter(
            integration__owner_id=integration.owner_id,
            event="video.completed",
            subject__startswith=f"{media.uid}:",
        ).delete()
        media.delete()


@_api
def media_subtitles(request, integration, uid: str, lang: str):
    media = _owned_media(integration, uid)
    if media is None:
        return _not_found(_("No such media item."))
    language = _language(lang)
    if language is None:
        return _invalid(_("The language is a code such as pt-BR or en."), "lang")
    if request.method == "DELETE":
        Subtitle.objects.filter(media=media, language=language).delete()
        return HttpResponse(status=204)
    if request.method != "PUT":
        return _not_allowed()

    raw = request.read(MAX_SUBTITLE_BYTES + 1)
    if len(raw) > MAX_SUBTITLE_BYTES:
        return _coded("too_large", _("A subtitle file is 1 MB or smaller."), 413)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _invalid(_("The subtitles must be UTF-8 text."), "body")
    if NUL in text:
        return _invalid(_("Text cannot contain the NUL character."), "body")
    try:
        cues = subs.parse(text)
    except ValueError:
        cues = []
    if not cues:
        return _invalid(_("No cues could be read: send WebVTT or SubRip."), "body")

    with transaction.atomic():
        subtitle, created = Subtitle.objects.get_or_create(
            media=media, language=language, defaults={"label": ""},
        )
        if not created:
            subtitle.cues.all().delete()
        subtitle.save()
        SubtitleCue.objects.bulk_create([
            SubtitleCue(
                subtitle=subtitle, position=position,
                start_ms=cue["start_ms"], end_ms=cue["end_ms"], text=cue["text"],
            )
            for position, cue in enumerate(cues)
        ])
    return JsonResponse({"lang": language, "cues": len(cues)})


# -- playlists --------------------------------------------------------------

@_api
def playlist_list(request, integration):
    if request.method != "GET":
        return _not_allowed()
    found = (
        ContentRef.objects.filter(integration=integration, kind=PLAYLIST)
        .select_related("playlist").order_by("-created_at", "-id")
    )
    total = found.count()
    page = _page(request, total, PAGE)
    rows = found[(page - 1) * PAGE: page * PAGE]
    return JsonResponse({
        "total": total,
        "page": page,
        "playlists": [_playlist_out(row.playlist, row.external_id) for row in rows],
    })


@_api
def playlist_by_ref(request, integration, external_id: str):
    """PUT {title, description?, items: [media uid, in order]}: the playlist holds
    exactly these items. A media item may be there once; each must be one this
    integration created, of any kind. Its visibility is always private."""
    if request.method == "GET":
        ref = _ref(integration, PLAYLIST, external_id)
        if ref is None:
            return _not_found(_("No such playlist."))
        return JsonResponse({"playlist": _playlist_out(ref.playlist, external_id)})
    if request.method == "DELETE":
        ref = _ref(integration, PLAYLIST, external_id)
        if ref is None:
            return _not_found(_("No such playlist."))
        ref.playlist.delete()
        return HttpResponse(status=204)
    if request.method != "PUT":
        return _not_allowed()
    if _external_id(external_id) is None:
        return _invalid(_("The external id has 1 to 200 characters, with no spaces."), "external_id")

    data = _json(request)
    title = _title(data.get("title"))
    if not title:
        return _invalid(_("The playlist needs a title."), "title")
    items = data.get("items")
    if not isinstance(items, list) or not all(isinstance(uid, str) for uid in items):
        return _invalid(_("items is a list of media item ids, in order."), "items")
    repeated = sorted(uid for uid, count in Counter(items).items() if count > 1)
    if repeated:
        return _coded("duplicate_items", _("A media item is in the playlist once."), 400, duplicates=repeated)

    owned = {
        media.uid: media
        for media in Media.objects.filter(
            owner_id=integration.owner_id, uid__in=items, content_refs__integration=integration,
        )
    }
    invalid = [uid for uid in items if uid not in owned]
    if invalid:
        return _coded("invalid_items", _("These are not media items of yours."), 400, invalid=invalid)
    medias = [owned[uid] for uid in items]
    description = _description(data.get("description"))

    playlist, created = put_playlist(integration, external_id, title, description, medias)
    return JsonResponse(
        {"playlist": _playlist_out(playlist, external_id)}, status=201 if created else 200,
    )


# -- lives ------------------------------------------------------------------

#: What a live is when the school does not say otherwise (PUT replaces it all).
LIVE_DEFAULTS = {
    "description": "",
    "scheduled_for": None,
    "classes": [],
    "chat": True,
    "record": True,
}


@_api
def live_by_ref(request, integration, external_id: str):
    """PUT {title, description?, scheduled_for?, classes?, chat?, record?} as
    POST lives/ takes them, and always private: a live from the school is never
    public or unlisted, and so is its recording. A field left out goes back to
    its default."""
    if request.method == "GET":
        ref = _ref(integration, LIVE, external_id)
        if ref is None:
            return _not_found(_("No such live."))
        return JsonResponse({"live": _live_out(ref.live, with_stream=True)})
    if request.method == "DELETE":
        ref = _ref(integration, LIVE, external_id)
        if ref is None:
            return _not_found(_("No such live."))
        if ref.live.is_on_air:
            return _coded("on_air", _("End the live before deleting it."), 409)
        ref.live.delete()
        return HttpResponse(status=204)
    if request.method != "PUT":
        return _not_allowed()
    if _external_id(external_id) is None:
        return _invalid(_("The external id has 1 to 200 characters, with no spaces."), "external_id")

    data = _json(request)
    if "title" not in data:
        return _invalid(_("The live needs a title."), "title")
    if "visibility" in data and data["visibility"] != Media.Visibility.PRIVATE:
        return _invalid(_("A live from the school is always private: visibility is private."), "visibility")
    fields = {**LIVE_DEFAULTS, **data, "visibility": Media.Visibility.PRIVATE}

    def write(live: Live | None):
        if live is None:
            live = Live(owner_id=integration.owner_id)
        problem = _apply(live, fields)
        if problem:
            raise _Invalid(problem)
        live.save()
        return live

    try:
        live, created = _claim(integration, LIVE, external_id, write)
    except _Invalid as bad:
        return _invalid(bad.message)
    return JsonResponse({"live": _live_out(live, with_stream=True)}, status=201 if created else 200)
