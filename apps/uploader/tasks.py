"""Housekeeping for abandoned uploads.

A browser that never finishes leaves a part file behind. Celery beat runs
:func:`purge_stale_uploads` every hour; ``manage.py purge_uploads`` does the same
for deployments without beat.

And the media that stayed pending after its completion (:func:`requeue_stuck_media`).
"""
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.media.models import Media

from . import services
from .models import UploadSession


def purge(max_age_hours: int | None = None) -> int:
    hours = max_age_hours if max_age_hours is not None else settings.UPLOAD_SESSION_TTL_HOURS
    cutoff = timezone.now() - timedelta(hours=hours)
    removed = 0
    for session in UploadSession.objects.filter(completed=False, updated_at__lt=cutoff):
        session.discard_part()
        session.delete()
        removed += 1
    return removed


@shared_task(name="uploads.purge_stale")
def purge_stale_uploads() -> int:
    return purge()


#: A pending item untouched this long is queued once more (and the same window
#: after that, failed). A queued message that is still waiting in the queue after
#: this long can run twice: the encoder then does the same work again, with the
#: same result. process_media does not check the state when it starts.
STUCK_AFTER = timedelta(minutes=30)
BATCH = 200


@shared_task(name="uploader.requeue_stuck_media", ignore_result=True)
def requeue_stuck_media() -> int:
    """Queue once more the pending items idle for STUCK_AFTER; fail those that were
    already queued again and still have not started. Returns how many were acted on.
    Each item is locked while it is decided, so an item that starts meanwhile is left
    alone. The completion queues the encoder once it commits (services.queue_processing):
    a queue that refuses the job fails the item at once; this sweep covers a queue that
    accepted the job and then lost it."""
    cutoff = timezone.now() - STUCK_AFTER
    acted = 0
    idle = Media.objects.filter(state=Media.State.PENDING, updated_at__lt=cutoff).values_list("pk", flat=True)
    for pk in list(idle[:BATCH]):
        with transaction.atomic():
            media = Media.objects.select_for_update().filter(pk=pk, state=Media.State.PENDING).first()
            if media is None:
                continue  # it started, or ended, since the query
            if media.redispatched_at is None:
                media.redispatched_at = timezone.now()
                media.save(update_fields=["redispatched_at"])
                transaction.on_commit(lambda pk=pk: services.queue_processing(pk))
            elif media.redispatched_at < cutoff:
                media.state = Media.State.FAILED
                media.failure_reason = _("It did not start after it was queued again: send it again.")
                media.save(update_fields=["state", "failure_reason"])
            else:
                continue
        acted += 1
    return acted
