"""What a person of a site watched of a video, and whether they completed it.

The player in the site's frame says, every few seconds while it plays, where
it is and which stretch of the video it played since it last spoke. Nothing
of that is taken on trust: a browser is its owner's to script.

- Only time really played counts. The stretches are kept as a union, so the
  same minute watched twice is one minute, and dragging the bar to the end
  adds nothing: no stretch was played on the way.
- A video may be in several lessons: each lesson keeps its own record of it
  (``context``, the lesson's id from the site's token), so finishing one does
  not finish another. The clock below is still one per person and video.
- What is counted keeps pace with the server's clock. Each person has, for
  each video, a moment up to which their notices are paid for
  (``paced_until``, the latest of their records of it): what a notice adds to the count moves it forward by
  that much divided by ``MAX_RATE`` (the fastest the player goes), and a
  notice that adds nothing (one sent again because its answer was lost on
  the way back) costs nothing. A new stretch is
  worth what the clock has run past that moment, times ``MAX_RATE``, plus
  ``SLACK``. So from their first notice on, everything counted for them is at
  most ``MAX_RATE`` times the time that really passed, plus ``SLACK`` once:
  many small notices in a hurry are worth no more than one, and the slack is
  not given again with each of them. What goes beyond is cut off. Time away
  is not saved up either, beyond what one notice carries.
- A notice that says more than one notice can (``MAX_SPAN``), or that names a
  moment outside the video, is refused whole.

A video is completed when the stretches add up to ``COMPLETE_PERCENT`` of its
length. That is written once, and told once to the school's server
(webhooks.py). Lives are another matter: their attendance is in apps.live.

The record is the person's: it goes when they are forgotten
(identities.erase), with the rest.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.media.models import Media
from apps.rbac import permissions as policy

from .models import ExternalIdentity, VideoProgress

#: The share of a video's length, really watched, that completes it. The one
#: place it is written: the player, the pages and the API all read it here.
COMPLETE_PERCENT = 90
#: The fastest the player plays (static/js/player.js, SPEEDS).
MAX_RATE = 2.0
#: Seconds of video forgiven on top of the clock: two requests never take
#: exactly as long to arrive. Once in all, not with every notice.
SLACK = 1.5
#: Seconds the player waits between two notices while it plays.
REPORT_EVERY = 10
#: The longest stretch one notice may carry: REPORT_EVERY at the fastest
#: speed, and room for a notice whose timer ran late. Also the most that time
#: away adds up to: someone back after an hour is owed one notice, not sixty.
MAX_SPAN = 30.0
#: How far past the length we know a moment may be: the browser and ffprobe
#: do not measure a file to the same hundredth.
END_TOLERANCE = 1.0
#: Stretches kept for one person and video. Nobody watching gets near it; a
#: script scattering crumbs loses the smallest ones.
MAX_RANGES = 400
#: Notices one person may send in a minute, every video together: many times
#: what watching and dragging the bar about make.
REPORTS_A_MINUTE = 90
#: The largest body a notice may have.
MAX_BODY = 2048
KINDS = (Media.Kind.VIDEO, Media.Kind.AUDIO)


class ProgressError(Exception):
    """Why a notice was refused, in words for whoever is writing a player."""

    def __init__(self, message: str, code: str = "bad"):
        super().__init__(message)
        self.code = code


@dataclass
class Outcome:
    progress: VideoProgress
    #: Seconds this notice added to what was watched.
    credited: float = 0.0
    #: This notice is the one that completed the video.
    completed_now: bool = False


def _now():
    return timezone.now()


def tracks(media: Media) -> bool:
    """Whether there is anything to measure: a video or an audio whose length
    is known."""
    return media.kind in KINDS and media.state == Media.State.READY and (media.duration_seconds or 0) > 0


def complete_at(duration: float) -> float:
    """The seconds of a video of this length that complete it."""
    return duration * COMPLETE_PERCENT / 100


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:  # JSON takes integers of any length
        return None
    return value if math.isfinite(value) else None


def total(ranges) -> float:
    return round(sum(end - start for start, end in ranges), 2)


def merge(ranges, start: float, end: float) -> list[list[float]]:
    """The union of the stretches with one more, in order."""
    pieces = [[float(a), float(b)] for a, b in ranges if b > a]
    if end > start:
        pieces.append([start, end])
    pieces.sort()
    merged: list[list[float]] = []
    for a, b in pieces:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    while len(merged) > MAX_RANGES:
        merged.remove(min(merged, key=lambda piece: piece[1] - piece[0]))
    return [[round(a, 2), round(b, 2)] for a, b in merged]


def _clip(ranges, duration: float) -> list[list[float]]:
    """The stretches that still fit a video whose file got shorter."""
    return [[a, min(b, duration)] for a, b in ranges if a < duration]


def lock_person(identity: ExternalIdentity) -> bool:
    """Holds the person's row until the transaction ends, and says whether they
    still exist. The one order for locks, on PostgreSQL: whatever changes a
    person's records takes the person first and the records after, so a notice
    and the forgetting of the person cannot each wait for the other. The
    deletion of a person does the same (webhooks.connect, a pre_delete hook),
    whichever way it is asked for. Needs a transaction around it."""
    return ExternalIdentity.objects.select_for_update().filter(pk=identity.pk).first() is not None


def _locked(identity: ExternalIdentity, media: Media, context: str = "") -> tuple[VideoProgress, bool]:
    """The person's record for the video in this lesson, held until the
    transaction ends, so two notices at once are taken one after the other.
    The person themselves is held first: every record of theirs shares one
    clock (report), so their notices about any video and lesson are taken one
    at a time. Made empty the first time, and then ``fresh`` is True: its clock
    is given it by the caller, once the record is held (see report). Nothing
    about the time is read here."""
    if not lock_person(identity):
        raise ProgressError("The record is gone: send the notice again.", "retry")

    def held():
        return VideoProgress.objects.select_for_update().filter(
            identity=identity, media=media, context=context,
        ).first()

    row = held()
    fresh = False
    if row is None:
        try:
            with transaction.atomic():
                VideoProgress.objects.create(
                    identity=identity, media=media, context=context, duration=media.duration_seconds,
                )
            fresh = True
        except IntegrityError:  # their other tab made it first
            pass
        row = held()
    if row is None:  # forgotten between the two looks
        raise ProgressError("The record is gone: send the notice again.", "retry")
    return row, fresh


def read(data) -> tuple[float, float, float]:
    """(start, end, position) from a notice's body, or ProgressError."""
    if not isinstance(data, dict):
        raise ProgressError("Send a JSON object with position, from and to.")
    position = _number(data.get("position"))
    if position is None:
        raise ProgressError("position is a number of seconds.")
    start, end = data.get("from"), data.get("to")
    if start is None and end is None:  # only where the player is
        return position, position, position
    start, end = _number(start), _number(end)
    if start is None or end is None:
        raise ProgressError("from and to are numbers of seconds.")
    return start, end, position


def report(identity: ExternalIdentity, media: Media, start: float, end: float, position: float, now=None,
           context: str = "") -> Outcome:
    """Take one notice from the player: the stretch [start, end] it played
    since the last one, and where it is now. ``context`` is the lesson it was
    played in ("" for none): each lesson keeps its own record of the video."""
    duration = float(media.duration_seconds or 0)
    if not tracks(media):
        raise ProgressError("This media has no length to measure.", "untracked")
    limit = duration + END_TOLERANCE
    if not (0 <= position <= limit):
        raise ProgressError("position is outside the video.", "range")
    if not (0 <= start <= end <= limit):
        raise ProgressError("from and to are outside the video, or out of order.", "range")
    if end - start > MAX_SPAN:
        raise ProgressError(f"One notice carries at most {MAX_SPAN:g} seconds of video.", "span")
    start, end, position = min(start, duration), min(end, duration), min(position, duration)

    completed_now = False
    with transaction.atomic():
        row, fresh = _locked(identity, media, context)
        # The clock is read once the record is held, and everything below uses
        # that one reading. A notice that waited for the lock was taken at an
        # earlier moment, and the notice ahead of it may have written since:
        # judged by the earlier clock, it would move their pacing back and
        # count the same time again.
        now = _now() if now is None else now
        row.identity, row.media = identity, media  # known already: not asked for again
        # The person's clock for this video is the latest moment paid up to
        # by any of their records of it, whichever lesson it was in: two
        # lessons playing the same video at once are paid as one player.
        # What the clock, here and not there, has run past that moment is what
        # is owed. Time away counts for one notice at the most.
        latest = VideoProgress.objects.filter(identity=identity, media=media).aggregate(
            latest=Max("paced_until"),
        )["latest"]
        base = max(latest or now, now - timedelta(seconds=MAX_SPAN / MAX_RATE))
        # It is never further ahead than one notice could carry (MAX_SPAN at
        # MAX_RATE). A notice written by a server whose clock ran ahead would
        # otherwise leave the person with nothing counted for as long as that
        # clock was wrong; and a clock that is only a little ahead, from one
        # process to another, costs at most that much waiting.
        base = min(base, now + timedelta(seconds=MAX_SPAN / MAX_RATE))
        allowed = min(MAX_SPAN, max(0.0, (now - base).total_seconds() * MAX_RATE + SLACK))
        if end - start > allowed:
            start = end - allowed
        before = total(_clip(row.ranges or [], duration))
        row.ranges = merge(_clip(row.ranges or [], duration), start, end)
        row.seconds = min(total(row.ranges), duration)
        # Only what the notice added is paid for. One sent again because its
        # answer was lost adds nothing and costs nothing: charged for, at
        # twice the speed, it would leave an honest student short of the end.
        row.paced_until = base + timedelta(seconds=max(0.0, row.seconds - before) / MAX_RATE)
        row.position = round(position, 2)
        row.duration = duration
        if fresh:
            row.first_seen = row.last_seen = now
        row.last_seen = max(now, row.last_seen)
        if row.completed_at is None and row.seconds + 0.01 >= complete_at(duration):
            row.completed_at = now
            completed_now = True
        fields = ["ranges", "seconds", "position", "duration", "last_seen", "paced_until", "completed_at"]
        if fresh:
            fields.append("first_seen")
        row.save(update_fields=fields)
        if completed_now:
            from . import webhooks  # it imports the models this module shares

            webhooks.notify_completed(row)
    return Outcome(row, credited=round(max(0.0, row.seconds - before), 2), completed_now=completed_now)


def find(identity: ExternalIdentity, media: Media, context: str = "") -> VideoProgress | None:
    return VideoProgress.objects.filter(identity=identity, media=media, context=context).first()


def reached(row: VideoProgress | None) -> float:
    """The furthest point of the video the person has played in this lesson: the
    end of the furthest stretch they watched (0 for nobody). A player whose school
    keeps people from passing it (the claim's "seek") lets them go up to here."""
    if row is None or not row.ranges:
        return 0.0
    return round(max(float(end) for _start, end in row.ranges), 1)


def as_data(row: VideoProgress | None, media: Media) -> dict:
    """A record as the frame and the API give it; an empty one for nobody."""
    duration = float((row.duration if row else 0) or media.duration_seconds or 0)
    return {
        "seconds": round(row.seconds, 1) if row else 0.0,
        "duration": round(duration, 1),
        "percent": row.percent if row else 0.0,
        "position": round(row.position, 1) if row else 0.0,
        "completed": bool(row and row.completed_at),
        "completed_at": row.completed_at.isoformat() if row and row.completed_at else None,
    }


def people(media: Media, integration=None, context: str | None = None):
    """Everyone who watched the video, most seconds first: the people of one
    integration, or of every integration when none is given (the studio).
    With a ``context``, only the records of that lesson (and "" for none);
    without one, the records of every lesson."""
    found = VideoProgress.objects.filter(media=media).select_related("identity", "identity__integration")
    if integration is not None:
        found = found.filter(identity__integration=integration)
    if context is not None:
        found = found.filter(context=context)
    return found.order_by("-seconds", "first_seen", "pk")


def readable_by(user, media: Media) -> bool:
    """Who may read the list of a video's students: who may open the pages of
    the integration they came through (views._mine), its creator and whoever
    configures the portal. Editing someone else's video, as a curator does,
    is not enough to read a school's list of names."""
    return bool(user.is_authenticated) and (media.owner_id == user.id or policy.can_configure_portal(user))


def erase(identity: ExternalIdentity) -> int:
    """Forget what a person watched (identities.erase), and the news of it
    kept for sending again: each names them and says what they watched. The
    person is held first (lock_person), as every writer does."""
    from . import webhooks  # it imports the models this module shares

    with transaction.atomic():
        lock_person(identity)
        webhooks.forget_person(identity)
        return VideoProgress.objects.filter(identity=identity).delete()[0]
