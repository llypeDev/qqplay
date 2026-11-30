"""The school's content events: contract 1, section 4 of docs/contrato-escola.md.

The school sends the whole state of one thing (a path, a course version, a
media item that is gone, a training), with a ``revision`` that only grows for
that thing and an ``event_id`` that names the message:

* the same ``event_id`` again is answered as the first time and applied once
  (``SchoolReceipt``, kept 30 days: the purge task removes older ones);
* a ``revision`` not above the last one applied for that thing is ``stale``
  and changes nothing (``SchoolRevision``, which outlives the receipts).

What each thing becomes here. The school does not know, and need not know:

* a course version is kept, and the family's playlist ``course:<family>``
  holds the video, audio and PDF lessons of its highest published version, in
  order, each as the media item the school sent under ``media:<media_id>``. A
  family with no published version (drafts, reviews, archived ones) has an
  empty playlist, under the title of its highest version: nothing that is not
  published is played. A lesson whose file has not arrived yet is left out,
  and joins the playlist when it does (``media_arrived``);
* a path is kept, and its playlist ``path:<id>`` holds the playable media of
  its courses, in the order of the stages and of ``course_ids``, each media
  item once;
* an online training is the live ``event:<id>``, always private and for its
  class ``ev-<id>``. Cancelling it, or sending it as presential (it stopped
  being online), deletes the live if it never went on air and ends it
  otherwise; with no live there is nothing to do.

Every playlist and live made here is private: the school's content never
shows in the catalogue, nor in a list of unlisted content.

Every event changes the database inside one transaction that first locks the
integration's row, so the events of one school run one at a time, and the
playlists a change touches are read and written by the same request.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _

from apps.live import services
from apps.live.models import Live
from apps.media.models import Media

from .api import CONTRACT, BadBody, _apply, _checked_body
from .content_api import (
    LIVE,
    LIVE_DEFAULTS,
    MEDIA,
    PLAYLIST,
    _api,
    _claim,
    _coded,
    _is_int,
    _not_allowed,
    _ref,
    delete_media,
    put_playlist,
)
from .models import (
    ContentRef,
    Integration,
    SchoolCourseVersion,
    SchoolPath,
    SchoolReceipt,
    SchoolRebuild,
    SchoolRevision,
)

#: Largest body a school event may have.
logger = logging.getLogger(__name__)

MAX_BODY = 1024 * 1024
#: How long an answer is kept for a repeated event_id (see purge_receipts).
RECEIPT_DAYS = 30
MAX_TITLE = 255
MAX_NAME = 100
MAX_SHORT = 50
MAX_TEXT = 10000
MAX_NUMBER = 10**9
MAX_REVISION = 2**63 - 1
#: A training's class is "ev-<id>", and classes are kept to 60 characters.
MAX_EVENT_ID = 57

SCHOOL_ID = re.compile(r"[^\s,]{1,180}")
EVENT_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

COURSE_STATUSES = ("draft", "review", "approved", "published", "archived")
PUBLISHED = "published"
LESSON_KINDS = ("video", "audio", "pdf", "text", "quiz")
#: The lessons whose file is a media item of the platform.
PLAYABLE = ("video", "audio", "pdf")
MODALITIES = ("online", "presencial")
#: The statuses of a training in the contract (section 4). "cancelado" cancels it.
EVENT_STATUSES = ("agendado", "realizado", "cancelado")
CANCELLED = "cancelado"
MEDIA_PREFIX = "media:"

#: The thing each type of event is about: its revisions are kept per thing.
ENTITY = {
    "path.upserted": "path",
    "path.deleted": "path",
    "course.upserted": "course",
    "media.deleted": "media",
    "event.upserted": "event",
    "event.cancelled": "event",
}


# -- validation -------------------------------------------------------------

def _bad(field: str) -> BadBody:
    return BadBody(_("%(field)s is missing or not valid.") % {"field": field}, "invalid", field)


def _dict(value, field: str) -> dict:
    if not isinstance(value, dict):
        raise _bad(field)
    return value


def _list(obj: dict, key: str, field: str) -> list:
    value = obj.get(key)
    if not isinstance(value, list):
        raise _bad(field)
    return value


def _text(obj: dict, key: str, field: str, limit: int, blank: bool = False) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or len(value) > limit or (not blank and not value.strip()):
        raise _bad(field)
    return value


def _as_id(value, field: str) -> str:
    if not isinstance(value, str) or not SCHOOL_ID.fullmatch(value):
        raise _bad(field)
    return value


def _ids(obj: dict, key: str, field: str) -> list[str]:
    return [_as_id(item, f"{field}.{index}") for index, item in enumerate(_list(obj, key, field))]


def _number(obj: dict, key: str, field: str, low: int, high: int) -> int:
    value = obj.get(key)
    if not _is_int(value) or not low <= value <= high:
        raise _bad(field)
    return value


def _choice(obj: dict, key: str, field: str, options: tuple) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or value not in options:
        raise _bad(field)
    return value


def _moment(obj: dict, key: str, field: str):
    """A date and time that says its time zone, as a datetime."""
    value = obj.get(key)
    if not isinstance(value, str):
        raise _bad(field)
    try:
        moment = parse_datetime(value)
    except ValueError:  # well formed, but no such day or hour
        moment = None
    if moment is None or timezone.is_naive(moment):
        raise _bad(field)
    return moment


def _path(data: dict) -> dict:
    stages = []
    for index, raw in enumerate(_list(data, "stages", "data.stages")):
        base = f"data.stages.{index}"
        stage = _dict(raw, base)
        stages.append({
            "id": _as_id(stage.get("id"), f"{base}.id"),
            "name": _text(stage, "name", f"{base}.name", MAX_TITLE),
            "course_ids": _ids(stage, "course_ids", f"{base}.course_ids"),
        })
    return {
        "id": _as_id(data.get("id"), "data.id"),
        "title": _text(data, "title", "data.title", MAX_TITLE),
        "description": _text(data, "description", "data.description", MAX_TEXT, blank=True),
        "type": _text(data, "type", "data.type", MAX_SHORT),
        "status": _text(data, "status", "data.status", MAX_SHORT),
        "stages": stages,
    }


def _course(data: dict) -> dict:
    lessons = []
    for index, raw in enumerate(_list(data, "lessons", "data.lessons")):
        base = f"data.lessons.{index}"
        lesson = _dict(raw, base)
        media_id = lesson.get("media_id")
        lessons.append({
            "id": _as_id(lesson.get("id"), f"{base}.id"),
            "title": _text(lesson, "title", f"{base}.title", MAX_TITLE, blank=True),
            "kind": _choice(lesson, "kind", f"{base}.kind", LESSON_KINDS),
            "position": _number(lesson, "position", f"{base}.position", 0, MAX_NUMBER),
            "media_id": None if media_id is None else _as_id(media_id, f"{base}.media_id"),
        })
    return {
        "id": _as_id(data.get("id"), "data.id"),
        "family_id": _as_id(data.get("family_id"), "data.family_id"),
        "version": _number(data, "version", "data.version", 1, MAX_NUMBER),
        "title": _text(data, "title", "data.title", MAX_TITLE),
        "description": _text(data, "description", "data.description", MAX_TEXT, blank=True),
        "area": _text(data, "area", "data.area", MAX_NAME, blank=True),
        "status": _choice(data, "status", "data.status", COURSE_STATUSES),
        "lessons": lessons,
    }


def _event(data: dict) -> dict:
    event_id = _as_id(data.get("id"), "data.id")
    if len(event_id) > MAX_EVENT_ID:
        raise BadBody(
            _("The training id is too long for a class name: 57 characters at most."), "invalid", "data.id",
        )
    starts = _moment(data, "starts_at", "data.starts_at")
    ends = _moment(data, "ends_at", "data.ends_at")
    if ends < starts:
        raise _bad("data.ends_at")
    return {
        "id": event_id,
        "title": _text(data, "title", "data.title", MAX_TITLE),
        "description": _text(data, "description", "data.description", MAX_TEXT, blank=True),
        "modality": _choice(data, "modality", "data.modality", MODALITIES),
        "starts_at": starts.isoformat(),
        "status": _event_status(data),
    }


def _event_status(data: dict) -> str:
    """One of the statuses of the contract, in lower case (the platform does not
    tell case apart): anything else is refused."""
    value = data.get("status")
    if not isinstance(value, str) or value.lower() not in EVENT_STATUSES:
        raise _bad("data.status")
    return value.lower()


def _only_id(data: dict) -> dict:
    return {"id": _as_id(data.get("id"), "data.id")}


def _event_only_id(data: dict) -> dict:
    """The id of a training that is cancelled: the same limit as a training's id,
    since its live keeps a link named after it."""
    payload = _only_id(data)
    if len(payload["id"]) > MAX_EVENT_ID:
        raise BadBody(
            _("The training id is too long for a class name: 57 characters at most."), "invalid", "data.id",
        )
    return payload


#: The data each type carries. Fields the platform does not keep (an answer key,
#: a person's name) are not read at all, so they never reach the database.
SCHEMAS = {
    "path.upserted": _path,
    "path.deleted": _only_id,
    "course.upserted": _course,
    "media.deleted": _only_id,
    "event.upserted": _event,
    "event.cancelled": _event_only_id,
}


# -- the endpoint -----------------------------------------------------------

@_api
def school_event(request, integration):
    """POST one event: {contract, event_id, occurred_at, type, revision, data}."""
    if request.method != "POST":
        return _not_allowed()
    raw = request.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        return _coded("too_large", _("A school event is 1 MB or smaller."), 413)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise BadBody(_("The body must be a JSON object.")) from exc
    if not isinstance(body, dict):
        raise BadBody(_("The body must be a JSON object."))
    _checked_body(body)

    # Anything but the contract version this platform speaks is unsupported,
    # whatever else the event holds: its other fields may mean something else.
    contract = body.get("contract")
    if not _is_int(contract) or contract != CONTRACT:
        return _coded("contract_unsupported", _("This version of the contract is not supported here."), 409)

    event_id = body.get("event_id")
    if not isinstance(event_id, str) or not EVENT_ID.fullmatch(event_id):
        raise _bad("event_id")
    _moment(body, "occurred_at", "occurred_at")
    kind = body.get("type")
    if not isinstance(kind, str) or kind not in SCHEMAS:
        raise _bad("type")
    revision = _number(body, "revision", "revision", 1, MAX_REVISION)
    data = _dict(body.get("data"), "data")
    payload = SCHEMAS[kind](data)
    return JsonResponse(_record(integration, event_id.lower(), kind, revision, payload))


# -- applying an event ------------------------------------------------------

def _receipt(integration, event_id: str):
    return SchoolReceipt.objects.filter(integration=integration, event_id=event_id).first()


def _last_revision(integration, entity: str, school_id: str):
    return SchoolRevision.objects.filter(integration=integration, entity=entity, school_id=school_id).first()


def _record(integration, event_id: str, kind: str, revision: int, payload: dict) -> dict:
    """Apply one event once, and answer it. Returns the answer body.

    A repeated event_id gets the answer of its first delivery. A revision that
    is not above the last one applied is stale. Two requests racing for the
    same thing: the second one's insert fails, and it runs again and sees the
    first one's work (the same pattern as content_api._claim)."""
    entity, school_id = ENTITY[kind], payload["id"]
    for attempt in (1, 2):
        try:
            with transaction.atomic():
                Integration.objects.select_for_update().filter(pk=integration.pk).first()
                receipt = _receipt(integration, event_id)
                if receipt is not None:
                    return receipt.answer
                last = _last_revision(integration, entity, school_id)
                if last is not None and last.revision >= revision:
                    answer = {"applied": False, "reason": "stale"}
                else:
                    answer = {"applied": True, "refs": HANDLERS[kind](integration, payload)}
                    if last is None:
                        SchoolRevision.objects.create(
                            integration=integration, entity=entity, school_id=school_id, revision=revision,
                        )
                    else:
                        last.revision = revision
                        last.updated_at = timezone.now()
                        last.save(update_fields=["revision", "updated_at"])
                SchoolReceipt.objects.create(integration=integration, event_id=event_id, kind=kind, answer=answer)
                return answer
        except IntegrityError:
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def _handle_path(integration, data: dict) -> dict:
    path, _created = SchoolPath.objects.update_or_create(
        integration=integration, school_id=data["id"],
        defaults={
            "title": data["title"], "description": data["description"], "status": data["status"],
            "stages": data["stages"],
        },
    )
    refresh_path(integration, path)
    return {}


def _handle_path_deleted(integration, data: dict) -> dict:
    SchoolPath.objects.filter(integration=integration, school_id=data["id"]).delete()
    _drop_playlist(integration, f"path:{data['id']}")
    return {}


def _handle_course(integration, data: dict) -> dict:
    # The family the version was in before, too: its playlist may have to change.
    families = {data["family_id"]}
    before = SchoolCourseVersion.objects.filter(integration=integration, school_id=data["id"]).first()
    if before is not None:
        families.add(before.family_id)
    SchoolCourseVersion.objects.update_or_create(
        integration=integration, school_id=data["id"],
        defaults={
            "family_id": data["family_id"],
            "version": data["version"],
            "status": data["status"],
            "title": data["title"],
            "description": data["description"],
            "lessons": data["lessons"],
        },
    )
    refresh_families(integration, families)
    return {}


def _handle_media_deleted(integration, data: dict) -> dict:
    ref = _ref(integration, MEDIA, f"{MEDIA_PREFIX}{data['id']}")
    if ref is not None:
        delete_media(integration, ref.media)  # its playlists let go of it on their own...
    # ...and each playlist that listed it is rebuilt, so the order has no gap.
    refresh_families(integration, families_using_media(integration, data["id"]))
    return {}


def _handle_event(integration, data: dict) -> dict:
    # A training that is cancelled, or that stopped being online (the school
    # sends it as presential), loses its live. With no live there is nothing to do.
    if data["status"] == CANCELLED or data["modality"] != "online":
        _end_live(integration, data["id"])
        return {}
    fields = {
        **LIVE_DEFAULTS,
        "title": data["title"],
        "description": data["description"],
        "scheduled_for": data["starts_at"],
        "classes": [f"ev-{data['id']}"],
        "visibility": Media.Visibility.PRIVATE,
    }

    def write(live):
        if live is None:
            live = Live(owner_id=integration.owner_id)
        problem = _apply(live, fields)
        if problem:
            raise BadBody(problem, "invalid", "data")
        live.visibility = Media.Visibility.PRIVATE  # whatever the studio did, it stays private
        live.save()
        return live

    live = _claim(integration, LIVE, f"event:{data['id']}", write)[0]
    return {"live": {"id": live.uid, "embed_url": _live_embed_url(integration, live)}}


def _handle_event_cancelled(integration, data: dict) -> dict:
    _end_live(integration, data["id"])
    return {}


HANDLERS = {
    "path.upserted": _handle_path,
    "path.deleted": _handle_path_deleted,
    "course.upserted": _handle_course,
    "media.deleted": _handle_media_deleted,
    "event.upserted": _handle_event,
    "event.cancelled": _handle_event_cancelled,
}


def _end_live(integration, school_id: str) -> None:
    """A cancelled training (or one that stopped being online): deleted if it never
    went on air, ended otherwise. An aired live keeps its link, renamed, with its
    recording, so the training's next live (back online) is a new one."""
    ref = _ref(integration, LIVE, f"event:{school_id}", lock=True)
    if ref is None:
        return
    live = ref.live
    if live.is_on_air or live.started_at is not None:
        services.end(live)  # False when it had already ended
        ref.external_id = f"event:{school_id}#{live.uid}"
        ref.save(update_fields=["external_id"])
    else:
        live.delete()


def _live_embed_url(integration, live: Live) -> str:
    return settings.SITE_URL + reverse("live:embed", args=[live.uid]) + "?" + urlencode({"school": integration.key})


# -- playlists ----------------------------------------------------------------

def _drop_playlist(integration, external_id: str) -> None:
    ref = _ref(integration, PLAYLIST, external_id)
    if ref is not None:
        ref.playlist.delete()  # the media items stay


def _chosen_version(integration, family_id: str):
    """The version a family's playlist follows: the highest published one. None
    when the family has none (only drafts, reviews or archived versions, or no
    version at all): the course then has no items, and it is in no path."""
    published = [
        version for version in SchoolCourseVersion.objects.filter(integration=integration, family_id=family_id)
        if version.status == PUBLISHED
    ]
    return max(published, key=lambda version: (version.version, version.school_id), default=None)


def _lesson_media(integration, lessons: list[dict]) -> list[Media]:
    """The media items of the playable lessons, in position order, each once.
    A lesson whose file is not on the platform yet is left out."""
    playable = sorted(
        (lesson for lesson in lessons if lesson["kind"] in PLAYABLE and lesson["media_id"]),
        key=lambda lesson: lesson["position"],
    )
    externals = [f"{MEDIA_PREFIX}{lesson['media_id']}" for lesson in playable]
    found = {
        ref.external_id: ref.media
        for ref in ContentRef.objects.filter(
            integration=integration, kind=MEDIA, external_id__in=externals,
        ).select_related("media")
    }
    medias, seen = [], set()
    for external in externals:
        media = found.get(external)
        if media is not None and media.pk not in seen:
            seen.add(media.pk)
            medias.append(media)
    return medias


def _path_media(integration, stages: list[dict]) -> list[Media]:
    medias, seen = [], set()
    for stage in stages:
        for family_id in stage["course_ids"]:
            version = _chosen_version(integration, family_id)
            if version is None:
                continue
            for media in _lesson_media(integration, version.lessons):
                if media.pk not in seen:
                    seen.add(media.pk)
                    medias.append(media)
    return medias


def refresh_course(integration, family_id: str) -> None:
    external_id = f"course:{family_id}"
    version = _chosen_version(integration, family_id)
    if version is not None:
        put_playlist(
            integration, external_id, f"Curso: {version.title}", version.description,
            _lesson_media(integration, version.lessons),
        )
        return
    # No published version: the course keeps its playlist, empty, under the
    # title of its highest version. No version at all: the playlist goes.
    latest = (
        SchoolCourseVersion.objects.filter(integration=integration, family_id=family_id)
        .order_by("-version", "-school_id").first()
    )
    if latest is None:
        _drop_playlist(integration, external_id)
    else:
        put_playlist(integration, external_id, f"Curso: {latest.title}", latest.description, [])


def refresh_path(integration, path: SchoolPath) -> None:
    # A path that is not published (a draft, a review) keeps its playlist, empty,
    # as a course without a published version does (refresh_course).
    medias = _path_media(integration, path.stages) if path.status == PUBLISHED else []
    put_playlist(
        integration, f"path:{path.school_id}", f"Trilha: {path.title}", path.description, medias,
    )


def refresh_families(integration, families) -> None:
    """Rebuild the playlists of these course families, and of every path that
    uses one of them."""
    families = set(families)
    for family_id in sorted(families):
        refresh_course(integration, family_id)
    if not families:
        return
    for path in SchoolPath.objects.filter(integration=integration):
        if families & {family for stage in path.stages for family in stage["course_ids"]}:
            refresh_path(integration, path)


def families_using_media(integration, school_media_id: str) -> set[str]:
    rows = SchoolCourseVersion.objects.filter(integration=integration).values_list("family_id", "lessons")
    return {
        family_id
        for family_id, lessons in rows
        if any(lesson.get("media_id") == school_media_id for lesson in lessons)
    }


def media_arrived(integration, external_id: str) -> None:
    """A media item of the school finished arriving on the platform (content_api).
    What it owes is written in the arrival's own transaction (SchoolRebuild): the
    playlists that list it must follow it. The task that does it is queued once
    the transaction commits, so the upload's answer does not wait for it. If the
    queue loses the message or the task fails, the mark stays and the periodic
    sweep does the rebuild."""
    if not external_id.startswith(MEDIA_PREFIX):
        return
    SchoolRebuild.objects.update_or_create(
        integration=integration, external_id=external_id, defaults={"requested_at": timezone.now()},
    )
    transaction.on_commit(lambda: _queue_rebuild(integration.pk, external_id))


def _queue_rebuild(integration_pk: int, external_id: str) -> None:
    """Hand the rebuild to the queue. If the queue refuses it, the rebuild runs
    here, so the playlists still follow the item."""
    from .tasks import rebuild_school_playlists

    try:
        rebuild_school_playlists.delay(integration_pk, external_id)
    except Exception:  # noqa: BLE001 - whatever the broker raised, the rebuild must happen
        logger.exception("the rebuild for %s could not be queued; running it now", external_id)
        try:
            rebuild_school_playlists(integration_pk, external_id)
        except Exception:  # noqa: BLE001 - the upload is already stored; the next school event fixes the playlists
            logger.exception("the playlists of %s were not rebuilt", external_id)


def rebuild_for_media(integration, external_id: str) -> None:
    """The playlists that list this school media item hold it now, or no longer
    hold it. Idempotent: running it again changes nothing. Under the integration's
    row lock, as the school's events are."""
    with transaction.atomic():
        Integration.objects.select_for_update().filter(pk=integration.pk).first()
        refresh_families(integration, families_using_media(integration, external_id[len(MEDIA_PREFIX):]))


# -- housekeeping -----------------------------------------------------------

def purge_receipts() -> int:
    """Remove the answers kept for events older than RECEIPT_DAYS. The revisions
    stay: an old event sent again is stale, so it still changes nothing."""
    cutoff = timezone.now() - timedelta(days=RECEIPT_DAYS)
    removed, _details = SchoolReceipt.objects.filter(created_at__lt=cutoff).delete()
    return removed
