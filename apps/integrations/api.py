"""The API for a school's server: its lives, their attendance, its people.

Every request carries ``Authorization: Bearer <token>``: the same kind of
token the site makes for its students (tokens.py), with ``"scope": "api"``
instead of a person, valid for an hour at most. It acts for the integration's
owner, on the owner's lives and videos and on the integration's people only.

    GET    /api/integrations/v1/                          the integration itself
    GET    /api/integrations/v1/lives/                    the lives, newest first
    POST   /api/integrations/v1/lives/                    schedule one
    GET    /api/integrations/v1/lives/<id>/               one, with its stream key
    PATCH  /api/integrations/v1/lives/<id>/               change it
    DELETE /api/integrations/v1/lives/<id>/               delete it (not on air)
    POST   /api/integrations/v1/lives/<id>/end/           end it
    GET    /api/integrations/v1/lives/<id>/attendance/    who watched, how long
    GET    /api/integrations/v1/videos/                   the videos ready to show
    GET    /api/integrations/v1/videos/<id>/progress/     who watched, how much
    POST   /api/integrations/v1/students/<id>/block/      and .../unblock/
    DELETE /api/integrations/v1/students/<id>/            forget (?keep_messages=1)
"""
from __future__ import annotations

import json
from functools import wraps

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt

from apps.live import attendance, services
from apps.live.models import Live, parse_groups
from apps.media.models import Media

from . import enrolments, identities, tokens
from . import progress as watching
from .models import ContentRef
from .webhooks import live_data

VISIBILITIES = {choice for choice, _label in Media.Visibility.choices}

#: The version of the school's contract this platform speaks (docs/contrato-escola.md).
CONTRACT = 1


def _error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"detail": message}, status=status)


def _contract_answer(code: str, message: str, status: int) -> JsonResponse:
    """An error of the contract's routes: code and message, and detail for the callers
    that read it (docs/contrato-escola.md, section 4)."""
    return JsonResponse({"code": code, "message": message, "detail": message}, status=status)


class BadBody(Exception):
    """A request body that is not a JSON object, or holds what no field may.
    Raised by ``_body``; the views answer it with 400 (see ``server_api``)."""

    def __init__(self, message: str, code: str = "bad_json", field: str = ""):
        super().__init__(message)
        self.message = message
        self.code = code
        self.field = field


#: PostgreSQL refuses a NUL character in text; a lone surrogate cannot be stored.
NUL = "\x00"
#: How deep a body may nest. Deeper is refused before anything walks it.
MAX_DEPTH = 64


def _body_problem(value) -> str:
    """What is wrong with a decoded body, or '': "nul" (PostgreSQL refuses a NUL
    character in text, which would be a 500), "nested" (too deep), "encoding"
    (a lone surrogate, which cannot be stored). Walks the body with a stack, so a
    deeply nested body cannot exhaust the Python stack."""
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            return "nested"
        if isinstance(item, str):
            if NUL in item:
                return "nul"
            try:
                item.encode("utf-8")
            except UnicodeEncodeError:
                return "encoding"
        elif isinstance(item, dict):
            for key, child in item.items():
                stack.append((key, depth + 1))
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
    return ""


def _checked_body(data: dict) -> dict:
    """The decoded body, or BadBody with the field "body" when it cannot be stored.
    Every route that reads a JSON body goes through here (see _body)."""
    problem = _body_problem(data)
    if problem == "nul":
        raise BadBody(_("Text cannot contain the NUL character."), "invalid", "body")
    if problem == "nested":
        raise BadBody(_("The body is nested too deeply."), "invalid", "body")
    if problem == "encoding":
        raise BadBody(_("Text must be valid Unicode."), "invalid", "body")
    return data


def _unstorable(text: str) -> bool:
    """True for text PostgreSQL cannot store: a NUL character (psycopg refuses it
    with a DataError, a 500), or a lone surrogate (not valid UTF-8)."""
    if NUL in text:
        return True
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def _input_refusal(kwargs: dict, query):
    """Refuses what cannot be stored before any query runs: a path identifier (404,
    as if no such item existed) or a query value (400, naming its field). None when
    every value can be stored. The body is checked by _body."""
    for value in kwargs.values():
        if isinstance(value, str) and _unstorable(value):
            return JsonResponse(
                {"detail": _("Text cannot contain the NUL character."), "code": "not_found"}, status=404,
            )
    for key, values in query.lists():
        if any(_unstorable(value) for value in values):
            return JsonResponse(
                {"detail": _("Text cannot contain the NUL character."), "code": "invalid", "field": key},
                status=400,
            )
    return None


def server_api(view=None, *, refuse_input: bool = True, contract: bool = False):
    """Authenticate the site's server; the view gets the integration.

    With refuse_input (the old routes), text in the path and the query that PostgreSQL
    cannot store is refused before any query (_input_refusal). The content routes pass
    False: they answer such text themselves, as 400 (content_api._contained).

    With contract (the contract's routes, docs/contrato-escola.md section 4), every
    error answer carries code and message (and detail, as before). The old routes keep
    their answers unchanged.
    """
    if view is None:
        return lambda inner: server_api(inner, refuse_input=refuse_input, contract=contract)


    @csrf_exempt
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        token = header[7:].strip() if header[:7].lower() == "bearer " else ""
        try:
            integration = tokens.verify_api(token)
        except tokens.TokenError as error:
            if contract:
                return _contract_answer("unauthorized", str(error), 401)
            return _error(str(error), 401)
        refusal = _input_refusal(kwargs, request.GET) if refuse_input else None
        if refusal is not None:
            refusal["Cache-Control"] = "no-store"
            return refusal
        try:
            response = view(request, integration, *args, **kwargs)
        except BadBody as bad:
            answer = {"detail": bad.message, "code": bad.code}
            if bad.field:
                answer["field"] = bad.field
            if contract:
                answer["message"] = bad.message
                answer.setdefault("field", "body")
            response = JsonResponse(answer, status=400)
        except RequestDataTooBig:  # the body is over what Django reads at once
            response = JsonResponse({"detail": _("The body is too large."), "code": "too_large"}, status=413)
        response["Cache-Control"] = "no-store"
        return response

    return wrapper


def _page(request, total: int, size: int) -> int:
    """The page a request asks for (?page=), from 1 to the one after the last:
    a number past any page there is gets an empty answer, not an error."""
    try:
        page = int(request.GET.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    pages = -(-total // size)
    return min(max(1, page), pages + 1)


def _shared_with(integration, queryset, link: str):
    """What this integration may see of the owner's objects. Content another school
    made (ContentRef; link is "live_id" or "media_id") is that school's alone; the
    owner's own objects are shared, as they always were."""
    elsewhere = ContentRef.objects.exclude(integration=integration).filter(**{f"{link}__isnull": False})
    return queryset.exclude(pk__in=elsewhere.values(link))


def _body(request) -> dict:
    """The request's JSON object. Anything else is refused (BadBody), so a
    PATCH with a broken body does not answer 200 having changed nothing. Text
    that cannot be stored (NUL, a lone surrogate) is refused too: _checked_body."""
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError) as exc:
        raise BadBody(_("The body must be a JSON object.")) from exc
    if not isinstance(data, dict):
        raise BadBody(_("The body must be a JSON object."))
    return _checked_body(data)


def _live_out(live: Live, with_stream: bool = False) -> dict:
    data = live_data(live)
    data["description"] = live.description
    data["chat"] = live.chat_enabled
    data["record"] = live.record
    data["peak_viewers"] = live.peak_viewers
    if with_stream:
        data["stream"] = {"server": live.ingest_url, "key": live.encoder_key}
    return data


def _apply(live: Live, data: dict) -> str:
    """Copy the given fields onto the live; an error message, or ''."""
    if "title" in data:
        title = str(data.get("title") or "").strip()[:255]
        if not title:
            return _("The live needs a title.")
        live.title = title
    if "description" in data:
        live.description = str(data.get("description") or "")[:5000]
    if "visibility" in data:
        if not isinstance(data["visibility"], str) or data["visibility"] not in VISIBILITIES:
            return _("visibility is public, unlisted or private.")
        live.visibility = data["visibility"]
    if "scheduled_for" in data:
        value = data.get("scheduled_for")
        if value in (None, ""):
            live.scheduled_for = None
        else:
            try:
                parsed = parse_datetime(str(value))
            except ValueError:  # well formed, but no such day or hour
                parsed = None
            if parsed is None or timezone.is_naive(parsed):
                return _("scheduled_for is a date and time with its time zone, such as 2026-11-20T19:00:00-03:00.")
            live.scheduled_for = parsed
    if "classes" in data:
        classes = data.get("classes") or []
        groups = ", ".join(parse_groups(classes if isinstance(classes, (list, str)) else []))
        if len(groups) > Live._meta.get_field("groups").max_length:
            return _("Too many classes for one live.")
        live.groups = groups
    if "chat" in data:
        live.chat_enabled = bool(data["chat"])
    if "record" in data:
        live.record = bool(data["record"])
    return ""


@server_api
def about(request, integration):
    """Which integration the token speaks for, and the sites it lists: what a
    plugin shows to say "connected", or to say which address is missing."""
    if request.method != "GET":
        return _error(_("Not allowed."), 405)
    return JsonResponse({
        # The school's "Testar conexão" reads these at the top (contract, section 3).
        "name": integration.name,
        "key": integration.key,
        "sites": integration.origin_list,
        "contract": [CONTRACT],
        "portal": settings.PORTAL_NAME,
        # The WordPress plugin reads the integration from here (wordpress/qqplay/includes/admin.php).
        "integration": {
            "name": integration.name,
            "key": integration.key,
            "sites": integration.origin_list,
            "email_login": integration.email_login,
        },
    })


@server_api
def lives(request, integration):
    if request.method == "GET":
        found = (
            _shared_with(integration, Live.objects.filter(owner_id=integration.owner_id), "live_id")
            .select_related("recording").order_by("-created_at")
        )
        status = request.GET.get("status")
        if status:
            found = found.filter(status=status)
        return JsonResponse({"lives": [_live_out(live) for live in found[:100]]})
    if request.method != "POST":
        return _error(_("Not allowed."), 405)
    live = Live(owner_id=integration.owner_id, visibility=Media.Visibility.PRIVATE)
    data = _body(request)
    if "title" not in data:
        return _error(_("The live needs a title."))
    problem = _apply(live, data)
    if problem:
        return _error(problem)
    live.save()
    return JsonResponse(_live_out(live, with_stream=True), status=201)


def _owned(integration, uid: str):
    return (
        _shared_with(integration, Live.objects.filter(owner_id=integration.owner_id, uid=uid), "live_id")
        .select_related("recording").first()
    )


def _school_refusal(message: str, field: str) -> JsonResponse:
    return JsonResponse({"detail": message, "code": "invalid", "field": field}, status=400)


@server_api
def live_detail(request, integration, uid: str):
    live = _owned(integration, uid)
    if live is None:
        return _error(_("No such live."), 404)
    if request.method == "GET":
        return JsonResponse(_live_out(live, with_stream=True))
    if request.method == "PATCH":
        data = _body(request)
        if ContentRef.objects.filter(live=live).exists():
            # A live the school made stays private and in its classes: the school sends both.
            if "visibility" in data and data["visibility"] != Media.Visibility.PRIVATE:
                return _school_refusal(_("A live from the school is always private."), "visibility")
            classes = data.get("classes")
            if "classes" in data and parse_groups(classes if isinstance(classes, (list, str)) else []) != live.group_list:
                return _school_refusal(_("The classes of a live from the school come from the school."), "classes")
        problem = _apply(live, data)
        if problem:
            return _error(problem)
        live.save()
        return JsonResponse(_live_out(live, with_stream=True))
    if request.method == "DELETE":
        if live.is_on_air:
            return _error(_("End the live before deleting it."), 409)
        live.delete()
        return JsonResponse({"deleted": uid})
    return _error(_("Not allowed."), 405)


@server_api
def live_end(request, integration, uid: str):
    if request.method != "POST":
        return _error(_("Not allowed."), 405)
    live = _owned(integration, uid)
    if live is None:
        return _error(_("No such live."), 404)
    services.end(live)
    live.refresh_from_db()
    return JsonResponse(_live_out(live))


@server_api
def live_attendance(request, integration, uid: str):
    live = _owned(integration, uid)
    if live is None:
        return _error(_("No such live."), 404)
    rows = [
        {
            "student": row["site_id"],
            "name": row["name"],
            "joined_at": row["first_seen"].isoformat(),
            "last_seen_at": row["last_seen"].isoformat(),
            "minutes": row["minutes"],
            "messages": row["messages"],
        }
        for row in attendance.report(live)
        if row["integration_id"] == str(integration.pk)
    ]
    return JsonResponse({"live": live.uid, "attendance": rows})


@server_api
def videos(request, integration):
    found = (
        _shared_with(integration, Media.objects.filter(owner_id=integration.owner_id, state=Media.State.READY), "media_id")
        .filter(Q(kind=Media.Kind.VIDEO) | Q(kind=Media.Kind.AUDIO))
        .order_by("-created_at")[:200]
    )
    return JsonResponse({"videos": [
        {
            "id": media.uid,
            "title": media.title,
            "kind": media.kind,
            "visibility": media.visibility,
            "duration": media.duration_seconds,
            "created_at": media.created_at.isoformat(),
        }
        for media in found
    ]})


#: Students in one answer about a video's progress.
PROGRESS_PAGE = 200


@server_api
def video_progress(request, integration, uid: str):
    """Who watched a video, how much of it, and who completed it: only the
    people who came through this integration.

    GET ?ctx=<the lesson's id, as its token named it>
                                          only what was watched in that lesson
                                          (and "" with no ctx: what was watched
                                          outside a lesson)
        ?student=<their id on the site>   one student (an empty list if they
                                          never played it)
        ?completed=1                      only who completed it (0: who did not)
        ?page=2                           200 at a time, most watched first
    """
    if request.method != "GET":
        return _error(_("Not allowed."), 405)
    media = _shared_with(integration, Media.objects.filter(owner_id=integration.owner_id, uid=uid), "media_id").first()
    if media is None:
        return _error(_("No such video."), 404)
    lesson = request.GET.get("ctx")
    if lesson is not None and not tokens.CONTEXT_RE.fullmatch(lesson):
        return _school_refusal(_("The lesson (ctx) is not a valid id."), "ctx")
    found = watching.people(media, integration, context=lesson or "")
    student_id = request.GET.get("student")
    if student_id is not None:
        found = found.filter(identity__external_id=student_id[:200])
    completed = request.GET.get("completed")
    if completed in ("0", "1"):
        found = found.filter(completed_at__isnull=completed == "0")
    total = found.count()
    page = _page(request, total, PROGRESS_PAGE)
    rows = found[(page - 1) * PROGRESS_PAGE: page * PROGRESS_PAGE]
    return JsonResponse({
        "video": media.uid,
        "ctx": lesson or "",
        "duration": round(float(media.duration_seconds or 0), 1),
        "complete_at": watching.COMPLETE_PERCENT,
        "total": total,
        "page": page,
        "progress": [
            {
                "student": row.identity.external_id,
                "name": row.identity.name,
                "ctx": row.context,
                **watching.as_data(row, media),
                "started_at": row.first_seen.isoformat(),
                "last_seen_at": row.last_seen.isoformat(),
            }
            for row in rows
        ],
    })


@server_api
def student(request, integration, external_id: str, action: str = ""):
    identity = identities.find(integration, external_id)
    if identity is None:
        return _error(_("No such student."), 404)
    if request.method == "POST" and action in ("block", "unblock"):
        identities.block(identity, action == "block")
        return JsonResponse({"student": external_id, "blocked": action == "block"})
    if request.method == "DELETE" and not action:
        identities.erase(identity, keep_messages=request.GET.get("keep_messages") == "1")
        return JsonResponse({"student": external_id, "deleted": True})
    return _error(_("Not allowed."), 405)


def _enrolment_out(enrolment) -> dict:
    return {
        "email": enrolment.email,
        "name": enrolment.name,
        "id": enrolment.external_id,
        "classes": list(enrolment.groups or []),
        "teacher": enrolment.is_moderator,
        "active": enrolment.is_active,
        "source": enrolment.source,
        "updated_at": enrolment.updated_at.isoformat(),
    }


def _enrol(integration, item) -> tuple[dict | None, bool]:
    if not isinstance(item, dict):
        return None, False
    classes = item.get("classes")
    enrolment, created = enrolments.upsert(
        integration, item.get("email"),
        name=item.get("name") if isinstance(item.get("name"), str) else None,
        classes=classes if isinstance(classes, (list, str)) else None,
        teacher=item.get("teacher") if isinstance(item.get("teacher"), bool) else None,
        external_id=item.get("id") if isinstance(item.get("id"), (str, int)) else None,
        active=item.get("active") is not False,
        source="api",
    )
    return (_enrolment_out(enrolment) if enrolment else None), created


@server_api
def enrolment_list(request, integration):
    """The people enrolled, for schools whose students sign in by e-mail.

    GET  ?q=<part of an e-mail or name>&page=2     200 at a time
    POST one {"email", "name", "classes", "teacher", "id", "active"} or
         {"enrolments": [ ...up to 1000 of them ]}: each is added or
         brought up to date; "active": false turns the access off
    """
    if request.method == "GET":
        found = integration.enrolments.all()
        search = (request.GET.get("q") or "").strip()[:80]
        if search:
            found = found.filter(Q(email__icontains=search) | Q(name__icontains=search))
        total = found.count()
        page = _page(request, total, 200)
        rows = found[(page - 1) * 200: page * 200]
        return JsonResponse({"total": total, "page": page, "enrolments": [_enrolment_out(row) for row in rows]})
    if request.method != "POST":
        return _error(_("Not allowed."), 405)
    data = _body(request)
    if isinstance(data.get("enrolments"), list):
        added = updated = 0
        bad = []
        for index, item in enumerate(data["enrolments"][:1000]):
            out, created = _enrol(integration, item)
            if out is None:
                bad.append(index)
            elif created:
                added += 1
            else:
                updated += 1
        return JsonResponse({"added": added, "updated": updated, "bad": bad})
    out, created = _enrol(integration, data)
    if out is None:
        return _error(_("That does not look like an e-mail address."))
    return JsonResponse(out, status=201 if created else 200)


@server_api
def enrolment_detail(request, integration, email: str):
    """GET one; DELETE takes them off the list (and ends their session)."""
    enrolment = enrolments.find(integration, email)
    if enrolment is None:
        return _error(_("No such enrolment."), 404)
    if request.method == "GET":
        return JsonResponse(_enrolment_out(enrolment))
    if request.method == "DELETE":
        enrolments.remove(enrolment)
        return JsonResponse({"deleted": enrolment.email})
    return _error(_("Not allowed."), 405)
