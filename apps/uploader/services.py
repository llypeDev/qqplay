"""The steps of a resumable upload, shared by the browser's routes (views.py)
and the school's server (apps/integrations/content_api.py): start a session,
append its parts in order, check that every byte arrived, and attach the
finished file to a media item.

Each step raises :class:`UploadRefused` with the reason, the HTTP status it
deserves and any extra fields the answer carries, so each caller shapes its
own JSON.
"""
import logging

from django.core.files import File
from django.db import transaction
from django.utils.translation import gettext as _

from .models import UploadSession

logger = logging.getLogger(__name__)

MIN_CHUNK = 1024 * 1024
MAX_CHUNK = 32 * 1024 * 1024
DEFAULT_CHUNK = 5 * 1024 * 1024


class UploadRefused(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "", **extra):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.extra = extra


def start(owner, *, filename: str, total_size: int, chunk_size: int = DEFAULT_CHUNK,
          content_type: str = "") -> UploadSession:
    if not MIN_CHUNK <= chunk_size <= MAX_CHUNK:
        raise UploadRefused(_("chunk_size out of range"), 400, "invalid", field="chunk_size")
    return UploadSession.objects.create(
        owner=owner,
        filename=filename[:255],
        content_type=content_type[:120],
        total_size=total_size,
        chunk_size=chunk_size,
    )


def write_part(session: UploadSession, index: int, stream, declared: int = 0) -> None:
    """Append part ``index`` read from ``stream``. Parts must arrive in order.

    The body is read first, then the order is checked and the part written
    under a row lock in one transaction. Checking before reading (as this
    used to) let two requests for the same index both pass the check and both
    append. Now the second one finds ``next_index`` already moved on and gets
    409. Every part is ``chunk_size`` bytes, except the last one, which may be
    shorter: resuming (``realign``) depends on that.
    """
    if session.completed:
        raise UploadRefused(_("This upload was already completed."), 400, "completed")
    if declared > MAX_CHUNK:
        raise UploadRefused(_("Chunk too large."), 413, "too_large")

    # Read the raw stream rather than the body accessor: the body accessor
    # enforces DATA_UPLOAD_MAX_MEMORY_SIZE, which is smaller than the largest
    # chunk accepted here.
    payload = stream.read(MAX_CHUNK + 1)
    if not payload:
        raise UploadRefused(_("Empty chunk."), 400, "empty")
    if len(payload) > MAX_CHUNK:
        raise UploadRefused(_("Chunk too large."), 413, "too_large")

    with transaction.atomic():
        locked = UploadSession.objects.select_for_update().get(pk=session.pk)
        if locked.completed:
            raise UploadRefused(_("This upload was already completed."), 400, "completed")
        if index != locked.next_index:
            raise UploadRefused(
                _("Chunk out of order."), 409, "out_of_order", expected_index=locked.next_index,
            )
        end = locked.received_bytes + len(payload)
        if end > locked.total_size:
            raise UploadRefused(_("The chunk goes past the declared file size."), 400, "past_size")
        if len(payload) > locked.chunk_size:
            raise UploadRefused(_("A part is at most chunk_size bytes."), 400, "invalid", field="chunk")
        if len(payload) < locked.chunk_size and end < locked.total_size:
            raise UploadRefused(
                _("Every part but the last is exactly chunk_size bytes."), 400, "invalid", field="chunk",
            )

        with locked.part_path.open("ab") as handle:
            handle.write(payload)
        locked.next_index = index + 1
        locked.received_bytes = end
        locked.save(update_fields=["next_index", "received_bytes", "updated_at"])

    session.next_index = locked.next_index
    session.received_bytes = locked.received_bytes
    session.updated_at = locked.updated_at


def ensure_complete(session: UploadSession) -> None:
    """Refuse unless the part file holds every byte declared at the start."""
    if session.completed:
        raise UploadRefused(_("This upload was already completed."), 400, "completed")
    part = session.part_path
    on_disk = part.stat().st_size if part.exists() else 0
    if on_disk != session.total_size:
        raise UploadRefused(
            _("The upload is incomplete."), 400, "incomplete",
            received_bytes=on_disk, total_size=session.total_size,
        )


def attach(session: UploadSession, media) -> None:
    """Move the finished bytes into ``media``'s file and mark the session
    completed. The caller drops the part file with :func:`discard` once the
    surrounding transaction has committed."""
    with session.part_path.open("rb") as handle:
        media.file.save(session.filename, File(handle), save=True)
    session.completed = True
    session.media_uid = media.uid
    session.save(update_fields=["completed", "media_uid", "updated_at"])


def discard(session: UploadSession) -> None:
    """The bytes now live with the media item; the part file is a duplicate."""
    session.discard_part()


def queue_processing(media_pk) -> None:
    """Start the encoder on a media item. It is called once the completion has
    committed (transaction.on_commit), by the browser's routes and the school's API.
    If the queue refuses the job, the item is marked failed with the reason, so a
    new upload may replace it."""
    from apps.media.models import Media
    from apps.media.tasks import process_media

    try:
        process_media.delay(str(media_pk))
    except Exception:  # noqa: BLE001 - whatever the broker raised, the item must not stay pending
        logger.exception("media %s could not be queued for processing", media_pk)
        Media.objects.filter(pk=media_pk).update(
            state=Media.State.FAILED,
            failure_reason=_("The file arrived, but it could not be queued for processing: send it again."),
        )
