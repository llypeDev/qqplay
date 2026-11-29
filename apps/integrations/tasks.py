"""Background work for integrations: the person's picture from their site."""
import logging

from datetime import timedelta

from celery import shared_task
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import net, pictures, webhooks
from .models import ExternalIdentity, Integration, SchoolRebuild, WebhookDelivery

#: Seconds before each new try of a failed delivery.
WEBHOOK_BACKOFF = (30, 120, 600, 1800)

logger = logging.getLogger(__name__)


@shared_task(name="integrations.fetch_picture", ignore_result=True)
def fetch_picture(identity_id: int) -> str:
    identity = ExternalIdentity.objects.select_related("user").filter(pk=identity_id).first()
    if identity is None:
        return "gone"
    try:
        return "stored" if pictures.apply(identity) else "cleared"
    except (pictures.PictureError, ValidationError) as exc:
        # The initials stay; the next sign-in with a new address tries again.
        logger.info("picture for %s not used: %s", identity, exc)
        return "failed"


@shared_task(name="integrations.deliver_webhook", bind=True, max_retries=len(WEBHOOK_BACKOFF), ignore_result=True)
def deliver_webhook(self, delivery_id: int) -> str:
    delivery = WebhookDelivery.objects.select_related("integration").filter(pk=delivery_id).first()
    if delivery is None or delivery.ok:
        return "gone"
    integration = delivery.integration
    body = webhooks.body_of(delivery)
    headers = {
        "Content-Type": "application/json",
        "X-QQplay-Event": delivery.event,
        "X-QQplay-Delivery": str(delivery.pk),
        "X-QQplay-Signature": webhooks.signature(body, integration.secret),
    }
    previous = [secret for secret in integration.secrets_in_force() if secret != integration.secret]
    if previous:
        # While a replaced secret is still accepted, a server that has not
        # moved to the new one yet can check this instead.
        headers["X-QQplay-Signature-Previous"] = webhooks.signature(body, previous[0])
    delivery.attempts += 1
    try:
        answer = net.request("POST", delivery.url, body=body, headers=headers, max_bytes=64 * 1024, follow=False)
        delivery.status_code = answer.status
        delivery.ok = 200 <= answer.status < 300
        delivery.error = "" if delivery.ok else answer.body[:300].decode("utf-8", "replace")
    except net.NetError as exc:
        delivery.ok = False
        delivery.error = str(exc)[:300]
    if delivery.ok:
        delivery.delivered_at = timezone.now()
    delivery.save(update_fields=["attempts", "status_code", "ok", "error", "delivered_at"])
    if not delivery.ok and delivery.event != "test" and self.request.retries < len(WEBHOOK_BACKOFF):
        raise self.retry(countdown=WEBHOOK_BACKOFF[self.request.retries])
    return "delivered" if delivery.ok else "failed"


#: A rebuild still owed this long after it was asked for is done by the sweep.
SCHOOL_REBUILD_SWEEP_AFTER = timedelta(minutes=5)


@shared_task(
    name="integrations.rebuild_school_playlists", ignore_result=True,
    autoretry_for=(Exception,), retry_backoff=30, retry_backoff_max=30 * 60, retry_jitter=False, max_retries=6,
)
def rebuild_school_playlists(integration_id: int, external_id: str) -> str:
    """The school's playlists that list a media item which just arrived
    (school_events.media_arrived). Retried with exponential backoff (30 s, 60 s, ...
    up to 30 min, six times); after that the mark stays for the sweep. The mark
    (SchoolRebuild) is removed only when a rebuild succeeds, and only if no newer
    arrival re-marked it meanwhile. Idempotent: a second run changes nothing."""
    from . import school_events

    mark = SchoolRebuild.objects.filter(integration_id=integration_id, external_id=external_id).first()
    if mark is None:
        return "nothing owed"
    integration = Integration.objects.filter(pk=integration_id).first()
    if integration is None:
        return "gone"
    school_events.rebuild_for_media(integration, external_id)
    SchoolRebuild.objects.filter(pk=mark.pk, requested_at=mark.requested_at).delete()
    return "rebuilt"


@shared_task(name="integrations.sweep_school_rebuilds", ignore_result=True)
def sweep_school_rebuilds() -> int:
    """Does again the school rebuilds still owed after SCHOOL_REBUILD_SWEEP_AFTER:
    the task did not run, failed for good, or its message was lost. Each one runs
    the same task as the arrival (so it is idempotent); one that fails again is
    logged and its mark stays for the next sweep."""
    cutoff = timezone.now() - SCHOOL_REBUILD_SWEEP_AFTER
    done = 0
    for mark in list(SchoolRebuild.objects.filter(requested_at__lt=cutoff).order_by("requested_at")[:200]):
        try:
            rebuild_school_playlists(mark.integration_id, mark.external_id)
        except Exception:  # noqa: BLE001 - the mark stays; the next sweep tries again
            logger.exception("school rebuild of %s is still owed", mark.external_id)
        else:
            done += 1
    return done


@shared_task(name="integrations.purge_school_receipts", ignore_result=True)
def purge_school_receipts() -> int:
    """Remove the answers kept for school events older than 30 days (school_events.py)."""
    from . import school_events

    return school_events.purge_receipts()


@shared_task(name="integrations.send_login_code", ignore_result=True, autoretry_for=(OSError,), retry_backoff=5,
             max_retries=3)
def send_login_code(email: str, code: str, school: str, language: str) -> None:
    """The code someone asked for to sign in by e-mail (login.py)."""
    from . import login

    login.send(email, code, school, language)
