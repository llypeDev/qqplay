"""News for a school's server: a live started, ended, its recording is ready,
a student completed a video.

Each item is a JSON POST to the integration's webhook address, signed with
its secret like GitHub's webhooks, so the server can tell it comes from here:

    X-QQplay-Event: live.started
    X-QQplay-Delivery: <id>
    X-QQplay-Signature: sha256=<HMAC-SHA256 of the body with the secret>

    {"event": "live.started", "sent_at": "...", "live": {...}}

The same news about the same live goes out once. A failed delivery is tried
again a few times, further and further apart.

A video someone watched to the end (progress.py) is told the same way, once
per person, video and lesson, to the integration that person came through.
"ctx" is the lesson, when the person was in one (tokens.py); it is left out
otherwise:

    {"event": "video.completed", "sent_at": "...", "student": "<their id on
     the site>", "ctx": "<the lesson>", "video": {"id", "title", "duration",
     "url"}, "progress": {"seconds", "duration", "percent", "position",
     "completed", "completed_at"}}
"""
from __future__ import annotations

import hashlib
import hmac
import json

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .models import ContentRef, Integration, WebhookDelivery

EVENTS = ("live.started", "live.ended", "recording.ready", "video.completed", "test")


def signature(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _iso(value):
    return value.isoformat() if value else None


def live_data(live) -> dict:
    site = settings.SITE_URL
    recording = None
    if live.recording_id and live.recording is not None:
        recording = {
            "id": live.recording.uid,
            "state": live.recording.state,
            "url": site + reverse("core:media", args=[live.recording.uid]),
        }
    return {
        "id": live.uid,
        "title": live.title,
        "status": live.status,
        "visibility": live.visibility,
        "classes": live.group_list,
        "scheduled_for": _iso(live.scheduled_for),
        "started_at": _iso(live.started_at),
        "ended_at": _iso(live.ended_at),
        "url": site + live.get_absolute_url(),
        "recording": recording,
    }


def notify(live, event: str) -> list[WebhookDelivery]:
    """Queue the news for every active integration of the live's owner that
    has a webhook, once per live and event."""
    from .tasks import deliver_webhook

    deliveries = []
    recipients = Integration.objects.filter(owner_id=live.owner_id, is_active=True).exclude(webhook_url="")
    school_ids = list(ContentRef.objects.filter(live=live).values_list("integration_id", flat=True))
    if school_ids:  # a live a school made is that school's alone
        recipients = recipients.filter(pk__in=school_ids)
    for integration in recipients:
        if WebhookDelivery.objects.filter(integration=integration, event=event, subject=live.uid).exists():
            continue
        payload = {"event": event, "sent_at": timezone.now().isoformat(), "live": live_data(live)}
        try:
            with transaction.atomic():
                delivery = WebhookDelivery.objects.create(
                    integration=integration, event=event, subject=live.uid, url=integration.webhook_url,
                    payload=payload,
                )
        except IntegrityError:  # another process saw the same thing happen first
            continue
        deliveries.append(delivery)
        transaction.on_commit(lambda pk=delivery.pk: deliver_webhook.delay(pk))
    return deliveries


def video_data(media) -> dict:
    return {
        "id": media.uid,
        "title": media.title,
        "duration": round(float(media.duration_seconds or 0), 1),
        "url": settings.SITE_URL + reverse("core:media", args=[media.uid]),
    }


def notify_completed(record) -> WebhookDelivery | None:
    """Queue the news that a person completed a video (a VideoProgress whose
    ``completed_at`` was just set), for the integration they came through.
    Once per person and video, whatever calls this twice."""
    from . import progress
    from .tasks import deliver_webhook

    identity = record.identity
    integration = identity.integration
    if not integration.is_active or not integration.webhook_url:
        return None
    media = record.media
    payload = {
        "event": "video.completed",
        "sent_at": timezone.now().isoformat(),
        "student": identity.external_id,
        "video": video_data(media),
        "progress": progress.as_data(record, media),
    }
    if record.context:
        payload["ctx"] = record.context
    try:
        with transaction.atomic():
            delivery = WebhookDelivery.objects.create(
                integration=integration, event="video.completed",
                subject=completed_subject(media.uid, identity.pk, record.context),
                url=integration.webhook_url, payload=payload,
            )
    except IntegrityError:  # told already
        return None
    transaction.on_commit(lambda: deliver_webhook.delay(delivery.pk))
    return delivery


def completed_subject(media_uid: str, identity_id, context: str = "") -> str:
    """What a video.completed delivery is about: the video, the person and,
    when there is one, the lesson (as a short hash, so the subject stays within
    its length). A video's id has no colon in it, so the person is all there is
    after it, and the lesson's hash is the last part."""
    if not context:
        return f"{media_uid}:{identity_id}"
    return f"{media_uid}:{identity_id}:{hashlib.sha256(context.encode()).hexdigest()[:16]}"


def forget_person(identity) -> int:
    """Take away the news kept about a person who is being forgotten: each
    video.completed delivery names them and says what they watched, and the
    page could send it again. Their lessons' news too: the person is the
    segment before the lesson's hash, or the last one with none."""
    return WebhookDelivery.objects.filter(
        Q(subject__endswith=completed_subject("", identity.pk)) | Q(subject__contains=f":{identity.pk}:"),
        integration_id=identity.integration_id, event="video.completed",
    ).delete()[0]


def send_test(integration) -> WebhookDelivery:
    from .tasks import deliver_webhook

    payload = {
        "event": "test",
        "sent_at": timezone.now().isoformat(),
        "integration": {"key": integration.key, "name": integration.name},
    }
    delivery = WebhookDelivery.objects.create(
        integration=integration, event="test", url=integration.webhook_url, payload=payload,
    )
    transaction.on_commit(lambda: deliver_webhook.delay(delivery.pk))
    return delivery


def _person_deleted(sender, instance, **kwargs):
    forget_person(instance)


def _person_going(sender, instance, **kwargs):
    """Before a person's row goes, however it is asked for (one delete, a
    queryset, the cascade of an integration), the row is held: Django deletes
    their records of progress before the row itself, and the records must
    wait for the person as they do in a notice (progress.lock_person)."""
    from . import progress

    progress.lock_person(instance)


def connect() -> None:
    """Listen to the lives (apps.live.signals); called when the app is ready."""
    from django.db.models.signals import post_delete, pre_delete

    from apps.live import signals

    from .models import ExternalIdentity

    # However a person goes (forgotten on the integration's page, deleted in
    # the Admin, or their account deleted and they with it), the news kept
    # about them goes too.
    pre_delete.connect(_person_going, sender=ExternalIdentity, dispatch_uid="integrations.person_locked")
    post_delete.connect(_person_deleted, sender=ExternalIdentity, dispatch_uid="integrations.person_deleted")
    signals.live_started.connect(_started, dispatch_uid="integrations.live_started")
    signals.live_ended.connect(_ended, dispatch_uid="integrations.live_ended")
    signals.recording_ready.connect(_recording, dispatch_uid="integrations.recording_ready")


def _started(sender, live, **kwargs):
    notify(live, "live.started")


def _ended(sender, live, **kwargs):
    notify(live, "live.ended")


def _recording(sender, live, **kwargs):
    notify(live, "recording.ready")


def body_of(delivery: WebhookDelivery) -> bytes:
    payload = dict(delivery.payload)
    payload["delivery"] = str(delivery.pk)
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
