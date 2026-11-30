"""Who watched a video and who completed it: the count that takes no browser
at its word, the frame's notices, the school's API, its webhook, the studio's
page and forgetting someone."""
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.live.models import Live
from apps.media.models import Media
from apps.users.models import User

from . import identities, net, progress, tokens
from .models import ExternalIdentity, Integration, VideoProgress, WebhookDelivery
from .tests import SITE, IntegrationTestCase, make_user

HOOK = "https://escola.example.com/qqplay"
NODE = shutil.which("node")
PLAYER = Path(settings.BASE_DIR) / "tools" / "e2e" / "progress-player.mjs"


class ProgressTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.media = self.video("Aula gravada", 100.0)
        # Ahead of the clock, so the moments the tests name are the only ones.
        self.start = timezone.now() + timedelta(minutes=5)

    def video(self, title, duration, owner=None, visibility=Media.Visibility.PRIVATE, **more):
        return Media.objects.create(
            owner=owner or self.owner, title=title, state=Media.State.READY, visibility=visibility,
            file=f"media/x/{title.lower().replace(' ', '-')}.mp4", duration_seconds=duration, **more,
        )

    def person(self, sub="42", name="Ana Lima", integration=None, **claims):
        """Someone signed in through the site: (session, identity)."""
        integration = integration or self.integration
        response = self.client.post(
            reverse("integrations:session"),
            json.dumps({"token": self.token(integration=integration, sub=sub, name=name, **claims), "origin": SITE}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["session"], ExternalIdentity.objects.get(integration=integration, external_id=sub)

    def at(self, seconds):
        return self.start + timedelta(seconds=seconds)

    def play(self, identity, start, end, at, position=None, media=None):
        """One notice, ``at`` seconds into the test's clock."""
        return progress.report(identity, media or self.media, start, end, end if position is None else position,
                               now=self.at(at))

    def watch(self, identity, upto, media=None, begin=0, step=10, clock=0):
        """Really watch from ``begin`` to ``upto``, a notice every ``step``
        seconds; the last outcome."""
        outcome = self.play(identity, begin, begin, clock, media=media)
        moment = begin
        while moment < upto:
            following = min(upto, moment + step)
            clock += step
            outcome = self.play(identity, moment, following, clock, media=media)
            moment = following
        return outcome


class CountingTests(ProgressTestCase):
    """What a notice is worth."""

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()

    def test_stretches_watched_twice_count_once(self):
        self.play(self.ana, 0, 0, 0)
        self.assertEqual(self.play(self.ana, 0, 10, 10).credited, 10)
        self.assertEqual(self.play(self.ana, 5, 15, 20).credited, 5)  # half of it seen already
        again = self.play(self.ana, 0, 10, 30)
        self.assertEqual((again.credited, again.progress.seconds), (0, 15))
        self.assertEqual(again.progress.ranges, [[0, 15]])
        # A stretch further on is a piece of its own until the gap is watched.
        self.play(self.ana, 40, 50, 40)
        row = VideoProgress.objects.get()
        self.assertEqual((row.ranges, row.seconds, row.percent), ([[0, 15], [40, 50]], 25, 25.0))
        self.assertEqual(self.play(self.ana, 15, 40, 60).progress.ranges, [[0, 50]])

    def test_dragging_the_bar_to_the_end_completes_nothing(self):
        self.play(self.ana, 0, 0, 0)
        jumped = self.play(self.ana, 100, 100, 5)  # where it is, nothing played
        self.assertEqual((jumped.progress.seconds, jumped.progress.position, jumped.progress.completed), (0, 100, False))
        only_position = progress.report(self.ana, self.media, *progress.read({"position": 99}), now=self.at(6))
        self.assertEqual(only_position.progress.seconds, 0)
        tail = self.play(self.ana, 98, 100, 15)  # the last two seconds, really played
        self.assertEqual((tail.progress.seconds, tail.completed_now), (2, False))
        self.assertIsNone(VideoProgress.objects.get().completed_at)
        self.assertFalse(WebhookDelivery.objects.exists())

    def test_a_notice_is_worth_what_the_clock_allows(self):
        self.play(self.ana, 0, 0, 0)
        # Two seconds went by: 2 x 2 + 1.5 of video at most, however much it claims.
        greedy = self.play(self.ana, 0, 30, 2)
        self.assertEqual((greedy.credited, greedy.progress.ranges), (5.5, [[24.5, 30]]))
        # ...and at once again: nothing. The slack was spent, and is not given twice.
        self.assertEqual(self.play(self.ana, 30, 60, 2).credited, 0)
        self.assertEqual(VideoProgress.objects.get().seconds, 5.5)
        # A second later, a second's worth.
        self.assertEqual(self.play(self.ana, 30, 60, 3).credited, progress.MAX_RATE)

    def test_an_hour_cannot_be_claimed_in_a_minute(self):
        lecture = self.video("Palestra", 3600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        for second in range(1, 61):
            self.play(self.ana, (second - 1) * 30, second * 30, second, media=lecture)
        row = VideoProgress.objects.get(media=lecture)
        self.assertEqual(row.seconds, 60 * progress.MAX_RATE + progress.SLACK)  # the slack, once
        self.assertIsNone(row.completed_at)

    def test_the_first_notice_of_all_has_no_clock_behind_it(self):
        first = self.play(self.ana, 0, 30, 0)
        self.assertEqual(first.credited, progress.SLACK)

    def test_twice_the_speed_counts_in_full_and_a_long_pause_adds_nothing(self):
        self.play(self.ana, 0, 0, 0)
        self.assertEqual(self.play(self.ana, 0, 20, 10).credited, 20)  # ten seconds at 2x
        # An hour away, then one notice: no more than a notice carries.
        self.assertEqual(self.play(self.ana, 20, 50, 3610).credited, 30)
        with self.assertRaises(progress.ProgressError) as refused:
            self.play(self.ana, 50, 81, 7200)
        self.assertEqual(refused.exception.code, "span")

    def test_two_tabs_share_one_clock(self):
        self.play(self.ana, 0, 0, 0)
        self.assertEqual(self.play(self.ana, 0, 10, 10).credited, 10)
        # The other tab, playing another part in the same ten seconds: together
        # they are the fastest one player goes, and that is all there is.
        self.assertEqual(self.play(self.ana, 50, 60, 10).credited, 10)
        # A third one is left with the slack, and a fourth with nothing.
        self.assertEqual(self.play(self.ana, 70, 80, 10).credited, progress.SLACK)
        self.assertEqual(self.play(self.ana, 85, 95, 10).credited, 0)
        self.assertEqual(VideoProgress.objects.get().seconds, 10 * progress.MAX_RATE + progress.SLACK)

    def test_notices_out_of_the_video_are_refused_whole(self):
        self.play(self.ana, 0, 0, 0)
        for start, end, position in ((0, 10, 150), (0, 10, -1), (-5, 5, 5), (10, 5, 10), (95, 102, 100), (0, 31, 31)):
            with self.assertRaises(progress.ProgressError, msg=(start, end, position)):
                self.play(self.ana, start, end, 60, position=position)
        self.assertEqual(VideoProgress.objects.get().seconds, 0)
        # The browser's idea of the length may be a breath past ours.
        self.assertEqual(self.play(self.ana, 95, 100.6, 60).progress.ranges, [[95, 100]])

    def test_what_a_notice_must_look_like(self):
        for body in (None, [], "x", {}, {"position": "10"}, {"position": True}, {"position": float("nan")},
                     {"position": 5, "from": 1}, {"position": 5, "from": "1", "to": 5},
                     {"position": 5, "from": 1, "to": float("inf")}):
            with self.assertRaises(progress.ProgressError, msg=body):
                progress.read(body)
        self.assertEqual(progress.read({"position": 12, "from": 2.5, "to": 12}), (2.5, 12.0, 12.0))

    def test_media_with_no_length_is_not_measured(self):
        for media in (self.video("Sem duração", 0), self.video("Imagem", 30.0, kind=Media.Kind.IMAGE)):
            self.assertFalse(progress.tracks(media))
            with self.assertRaises(progress.ProgressError):
                self.play(self.ana, 0, 0, 0, media=media)
        self.assertFalse(VideoProgress.objects.exists())

    def test_crumbs_do_not_pile_up(self):
        ranges = []
        for index in range(progress.MAX_RANGES + 50):
            ranges = progress.merge(ranges, index * 2, index * 2 + (1 if index < 50 else 1.5))
        self.assertEqual(len(ranges), progress.MAX_RANGES)
        self.assertNotIn([0, 1], ranges)  # the smallest went
        self.assertEqual(progress.merge([[0, 5], [10, 15]], 4, 11), [[0, 15]])
        self.assertEqual(progress.merge([[0, 5]], 7, 7), [[0, 5]])


class CompletionTests(ProgressTestCase):
    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()

    def test_ninety_percent_really_watched_completes_once(self):
        self.assertEqual(progress.COMPLETE_PERCENT, 90)
        almost = self.watch(self.ana, 89)
        self.assertEqual((almost.progress.seconds, almost.progress.completed, almost.completed_now), (89, False, False))
        done = self.play(self.ana, 89, 90, 100)
        self.assertEqual((done.progress.seconds, done.progress.completed, done.completed_now), (90, True, True))
        completed_at = VideoProgress.objects.get().completed_at
        self.assertEqual(completed_at, self.at(100))
        # The rest of the video, and the whole of it again: still the same completion.
        later = self.play(self.ana, 90, 100, 110)
        self.assertEqual((later.progress.seconds, later.completed_now), (100, False))
        self.assertFalse(self.watch(self.ana, 100, clock=200).completed_now)
        self.assertEqual(VideoProgress.objects.get().completed_at, completed_at)

    def test_watching_the_same_part_over_and_over_does_not_complete(self):
        for turn in range(20):
            self.watch(self.ana, 10, clock=turn * 100)
        row = VideoProgress.objects.get()
        self.assertEqual((row.seconds, row.completed), (10, False))

    def test_each_person_and_each_video_has_its_own_record(self):
        _session, rui = self.person(sub="7", name="Rui")
        other = self.video("Outra aula", 50.0)
        self.watch(self.ana, 95)
        self.watch(rui, 30)
        self.watch(self.ana, 20, media=other)
        found = {(row.identity.external_id, row.media.title): (row.seconds, row.completed)
                 for row in VideoProgress.objects.select_related("identity", "media")}
        self.assertEqual(found, {
            ("42", "Aula gravada"): (95, True), ("7", "Aula gravada"): (30, False), ("42", "Outra aula"): (20, False),
        })

    def test_a_video_that_got_shorter_keeps_what_still_fits(self):
        self.watch(self.ana, 60)
        Media.objects.filter(pk=self.media.pk).update(duration_seconds=50.0)
        self.media.refresh_from_db()
        outcome = self.play(self.ana, 0, 0, 500)
        self.assertEqual((outcome.progress.ranges, outcome.progress.seconds, outcome.progress.duration),
                         ([[0, 50]], 50, 50))
        self.assertTrue(outcome.completed_now)


class FrameTests(ProgressTestCase):
    """The notices as the player in the frame sends them."""

    def setUp(self):
        super().setUp()
        self.url = reverse("integrations:media_progress", args=[self.media.uid])

    def send(self, body, session=None, at=None, url=None, raw=None):
        headers = {"Authorization": f"Bearer {session}"} if session else {}
        payload = raw if raw is not None else json.dumps(body)
        if at is None:
            return self.client.post(url or self.url, payload, content_type="application/json", headers=headers)
        with mock.patch.object(progress, "_now", return_value=self.at(at)):
            return self.client.post(url or self.url, payload, content_type="application/json", headers=headers)

    def read(self, session=None, url=None):
        headers = {"Authorization": f"Bearer {session}"} if session else {}
        return self.client.get(url or self.url, headers=headers)

    def test_a_student_watches_and_the_answers_say_where_they_are(self):
        session, ana = self.person()
        empty = self.read(session).json()
        self.assertEqual((empty["seconds"], empty["percent"], empty["completed"], empty["complete_at"]),
                         (0, 0, False, 90))
        self.assertFalse(VideoProgress.objects.exists())  # asking makes no record
        self.assertEqual(self.send({"position": 0}, session, at=0).status_code, 200)
        answer = self.send({"position": 10, "from": 0, "to": 10}, session, at=10)
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(answer["Cache-Control"], "no-store")
        data = answer.json()
        self.assertEqual((data["seconds"], data["duration"], data["percent"], data["position"], data["credited"]),
                         (10, 100, 10, 10, 10))
        self.assertEqual((data["completed"], data["completed_at"], data["completed_now"]), (False, None, False))
        for step in range(1, 9):
            data = self.send({"position": 10 * step + 10, "from": 10 * step, "to": 10 * step + 10}, session,
                             at=10 * step + 10).json()
        self.assertEqual((data["seconds"], data["completed"], data["completed_now"]), (90, True, True))
        self.assertEqual(data["completed_at"], self.at(90).isoformat())
        after = self.send({"position": 95, "from": 90, "to": 95}, session, at=100).json()
        self.assertEqual((after["completed"], after["completed_now"]), (True, False))
        self.assertEqual(self.read(session).json()["completed_at"], self.at(90).isoformat())
        self.assertEqual(VideoProgress.objects.get().identity, ana)

    def test_the_client_cannot_just_say_it_is_done(self):
        session, _ana = self.person()
        self.send({"position": 0}, session, at=0)
        claimed = self.send({"position": 100, "from": 0, "to": 100, "completed": True, "seconds": 100,
                             "percent": 100}, session, at=1)
        self.assertEqual((claimed.status_code, claimed.json()["code"]), (400, "span"))
        jumped = self.send({"position": 100, "completed": True, "seconds": 100}, session, at=2).json()
        self.assertEqual((jumped["seconds"], jumped["completed"]), (0, False))
        self.assertIsNone(VideoProgress.objects.get().completed_at)

    def test_a_visitor_leaves_no_record(self):
        # A private video is not there at all for someone not signed in...
        self.assertEqual(self.send({"position": 5, "from": 0, "to": 5}).status_code, 404)
        self.assertEqual(self.read().status_code, 404)
        # ...and a public one plays, but who watches it is nobody.
        public = self.video("Aberta", 100.0, visibility=Media.Visibility.PUBLIC)
        url = reverse("integrations:media_progress", args=[public.uid])
        refused = self.send({"position": 5, "from": 0, "to": 5}, url=url)
        self.assertEqual((refused.status_code, refused.json()["code"]), (403, "signin"))
        self.assertEqual(self.read(url=url).status_code, 403)
        expired = self.send({"position": 5, "from": 0, "to": 5}, session="not-a-session", url=url)
        self.assertEqual((expired.status_code, expired["X-QQplay-Session"]), (403, "expired"))
        self.assertFalse(VideoProgress.objects.exists())

    def test_the_browsers_own_account_is_not_a_student(self):
        public = self.video("Aberta", 100.0, visibility=Media.Visibility.PUBLIC)
        self.client.force_login(self.owner)  # cookies mean nothing in the frame's API
        url = reverse("integrations:media_progress", args=[public.uid])
        self.assertEqual(self.send({"position": 5, "from": 0, "to": 5}, url=url).status_code, 403)
        self.assertFalse(VideoProgress.objects.exists())

    def test_another_creators_video_keeps_nothing_of_this_sites_people(self):
        session, _ana = self.person()
        other = make_user("outro@example.com")
        theirs = self.video("Deles", 100.0, owner=other, visibility=Media.Visibility.PUBLIC)
        url = reverse("integrations:media_progress", args=[theirs.uid])
        self.assertEqual(self.send({"position": 5, "from": 0, "to": 5}, session, url=url).status_code, 403)
        hidden = self.video("Deles, privado", 100.0, owner=other)
        url = reverse("integrations:media_progress", args=[hidden.uid])
        self.assertEqual(self.send({"position": 5, "from": 0, "to": 5}, session, url=url).status_code, 404)
        self.assertFalse(VideoProgress.objects.exists())

    def test_a_recording_for_other_classes_is_closed(self):
        Live.objects.create(owner=self.owner, title="Aula da turma B", groups="turma-b", recording=self.media,
                            status=Live.Status.ENDED)
        outsider, _a = self.person(sub="a1", name="Da turma A", groups=["turma-a"])
        insider, _b = self.person(sub="b1", name="Da turma B", groups=["turma-b"])
        self.assertEqual(self.send({"position": 0}, outsider).status_code, 404)
        self.assertEqual(self.send({"position": 0}, insider).status_code, 200)
        self.assertEqual([row.identity.external_id for row in VideoProgress.objects.all()], ["b1"])

    def test_a_blocked_student_stops_counting(self):
        session, ana = self.person()
        self.assertEqual(self.send({"position": 0}, session).status_code, 200)
        identities.block(ana)
        self.assertEqual(self.send({"position": 1}, session).status_code, 404)  # the private video closed too

    def test_bad_notices_and_other_methods(self):
        session, _ana = self.person()
        self.assertEqual(self.send(None, session, raw="{not json").status_code, 400)
        self.assertEqual(self.send(None, session, raw='{"position": NaN}').status_code, 400)
        self.assertEqual(self.send(["position", 5], session).status_code, 400)
        self.assertEqual(self.send({"position": 500}, session).json()["code"], "range")
        self.assertEqual(self.send({"position": 5, "from": 5, "to": 1}, session).status_code, 400)
        huge = self.send({"position": 5, "padding": "x" * progress.MAX_BODY}, session)
        self.assertEqual(huge.status_code, 413)
        headers = {"Authorization": f"Bearer {session}"}
        self.assertEqual(self.client.put(self.url, "{}", content_type="application/json", headers=headers).status_code,
                         405)
        still = self.video("Foto", 0, kind=Media.Kind.IMAGE)
        url = reverse("integrations:media_progress", args=[still.uid])
        self.assertEqual((self.send({"position": 0}, session, url=url).status_code), 409)
        self.assertFalse(VideoProgress.objects.exclude(seconds=0).exists())

    def test_a_loop_of_notices_is_slowed_down(self):
        session, _ana = self.person()
        codes = [self.send({"position": 0}, session).status_code for _ in range(progress.REPORTS_A_MINUTE + 3)]
        self.assertEqual((codes.count(200), codes.count(429)), (progress.REPORTS_A_MINUTE, 3))
        slowed = self.send({"position": 0}, session)
        self.assertEqual((slowed.json()["code"], slowed["Retry-After"]), ("rate", "10"))
        # Someone else in the same class is not held back by it.
        other, _rui = self.person(sub="7", name="Rui")
        self.assertEqual(self.send({"position": 0}, other).status_code, 200)

    def test_the_frame_of_a_site_carries_what_the_player_needs(self):
        page = self.client.get(reverse("core:embed", args=[self.media.uid]), {"school": self.integration.key})
        html = page.content.decode()
        self.assertIn(f'data-progress-url="{self.url}"', html)
        self.assertIn(f'data-progress-every="{progress.REPORT_EVERY}"', html)
        self.assertIn(f'data-progress-span="{progress.MAX_SPAN:g}" data-progress-rate="{progress.MAX_RATE:g}"', html)
        self.assertIn("js/embed-progress.js", html)
        self.assertLess(html.index("js/embed-progress.js"), html.index("js/embed-comments.js"))
        # A frame with no school behind it counts nothing and loads nothing for it.
        public = self.video("Aberta", 100.0, visibility=Media.Visibility.PUBLIC)
        plain = self.client.get(reverse("core:embed", args=[public.uid])).content.decode()
        self.assertNotIn("data-progress-url", plain)
        self.assertNotIn("embed-progress.js", plain)

    def test_the_script_passes_the_news_on_to_the_page(self):
        script = self.client.get(reverse("integrations:sdk")).content.decode()
        for name in ("qqplay:progress", "qqplay:completed"):
            self.assertIn(f'data.type === "{name}"', script)
            self.assertIn(f'emit(widget, "{name}"', script)


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class WebhookTests(ProgressTestCase):
    def setUp(self):
        super().setUp()
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url=HOOK)
        self.integration.refresh_from_db()
        self.session, self.ana = self.person()
        self.sent = []

    def answer(self, status=200):
        def fake(method, url, body=None, headers=None, **kwargs):
            self.sent.append({"url": url, "body": body, "headers": headers})
            return net.Answer(status, b"ok")
        return fake

    def test_the_school_is_told_once_when_someone_completes_a_video(self):
        with mock.patch.object(net, "request", side_effect=self.answer()), \
                self.captureOnCommitCallbacks(execute=True):
            self.watch(self.ana, 80)
            self.assertEqual(self.sent, [])  # not yet
            self.watch(self.ana, 100, begin=80, clock=100)
            self.watch(self.ana, 100, clock=1000)  # the whole of it again
        self.assertEqual(len(self.sent), 1)
        first = self.sent[0]
        self.assertEqual(first["url"], HOOK)
        self.assertEqual(first["headers"]["X-QQplay-Event"], "video.completed")
        expected = "sha256=" + hmac.new(self.integration.secret.encode(), first["body"], hashlib.sha256).hexdigest()
        self.assertEqual(first["headers"]["X-QQplay-Signature"], expected)
        body = json.loads(first["body"])
        delivery = WebhookDelivery.objects.get()
        self.assertEqual((body["event"], body["student"], body["delivery"]), ("video.completed", "42", str(delivery.pk)))
        self.assertEqual(body["video"]["id"], self.media.uid)
        self.assertEqual((body["video"]["title"], body["video"]["duration"]), ("Aula gravada", 100))
        self.assertTrue(body["video"]["url"].endswith(reverse("core:media", args=[self.media.uid])))
        row = VideoProgress.objects.get()
        self.assertEqual(body["progress"], {
            "seconds": 90, "duration": 100, "percent": 90, "position": 90, "completed": True,
            "completed_at": row.completed_at.isoformat(),
        })
        self.assertEqual((delivery.ok, delivery.attempts), (True, 1))

    def test_each_student_and_each_video_is_news_of_its_own(self):
        _session, rui = self.person(sub="7", name="Rui")
        other = self.video("Outra aula", 50.0)
        with mock.patch.object(net, "request", side_effect=self.answer()), \
                self.captureOnCommitCallbacks(execute=True):
            self.watch(self.ana, 100)
            self.watch(rui, 100)
            self.watch(self.ana, 50, media=other)
            self.watch(rui, 20, media=other)  # not enough
        told = sorted((json.loads(item["body"])["student"], json.loads(item["body"])["video"]["id"])
                      for item in self.sent)
        self.assertEqual(told, sorted([("42", self.media.uid), ("7", self.media.uid), ("42", other.uid)]))

    def test_only_the_integration_the_student_came_through_is_told(self):
        other_site = Integration.objects.create(owner=self.owner, name="Outra escola", origins=SITE,
                                                webhook_url="https://outra.example.com/hook")
        _session, theirs = self.person(sub="9", name="De lá", integration=other_site)
        with mock.patch.object(net, "request", side_effect=self.answer()), \
                self.captureOnCommitCallbacks(execute=True):
            self.watch(theirs, 100)
        self.assertEqual([item["url"] for item in self.sent], ["https://outra.example.com/hook"])
        self.assertEqual(json.loads(self.sent[0]["body"])["student"], "9")

    def test_no_address_no_news_and_the_completion_is_kept_all_the_same(self):
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url="")
        self.ana.integration.refresh_from_db()
        with mock.patch.object(net, "request", side_effect=self.answer()), \
                self.captureOnCommitCallbacks(execute=True):
            self.watch(self.ana, 100)
        self.assertEqual(self.sent, [])
        self.assertFalse(WebhookDelivery.objects.exists())
        self.assertTrue(VideoProgress.objects.get().completed)

    def test_a_failed_delivery_is_tried_again_and_can_be_sent_again(self):
        with mock.patch.object(net, "request", side_effect=net.NetError("connection refused")), \
                self.captureOnCommitCallbacks(execute=True):
            self.watch(self.ana, 100)
        delivery = WebhookDelivery.objects.get()
        self.assertEqual((delivery.event, delivery.ok, delivery.attempts), ("video.completed", False, 5))
        self.client.force_login(self.owner)
        with mock.patch.object(net, "request", side_effect=self.answer()):
            self.client.post(reverse("integrations:webhook_resend", args=[self.integration.pk, delivery.pk]))
        delivery.refresh_from_db()
        self.assertTrue(delivery.ok)
        self.assertEqual(json.loads(self.sent[0]["body"])["event"], "video.completed")


class ServerApiTests(ProgressTestCase):
    def setUp(self):
        super().setUp()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui")
        self.other_site = Integration.objects.create(owner=self.owner, name="Outra escola", origins=SITE)
        _session, self.theirs = self.person(sub="42", name="Homônimo", integration=self.other_site)
        self.watch(self.ana, 95)
        self.watch(self.rui, 30, clock=1000)
        self.watch(self.theirs, 60, clock=2000)

    def api_token(self, integration=None):
        now = int(time.time())
        return tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, integration or self.integration)

    def call(self, uid=None, query="", token=None, method="get"):
        url = reverse("integrations:api_video_progress", args=[uid or self.media.uid]) + query
        return getattr(self.client, method)(url, headers={"Authorization": f"Bearer {token or self.api_token()}"})

    def test_who_watched_and_who_completed(self):
        response = self.call()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response["Cache-Control"], "no-store")
        data = response.json()
        self.assertEqual((data["video"], data["duration"], data["complete_at"], data["total"], data["page"]),
                         (self.media.uid, 100, 90, 2, 1))
        self.assertEqual(data["ctx"], "")  # no lesson asked for: the records with none
        ana, rui = data["progress"]  # most watched first
        row = VideoProgress.objects.get(identity=self.ana)
        self.assertEqual(ana, {
            "student": "42", "name": "Ana Lima", "ctx": "", "seconds": 95, "duration": 100, "percent": 95, "position": 95,
            "completed": True, "completed_at": row.completed_at.isoformat(),
            "started_at": row.first_seen.isoformat(), "last_seen_at": row.last_seen.isoformat(),
        })
        self.assertEqual((rui["student"], rui["seconds"], rui["percent"], rui["completed"], rui["completed_at"]),
                         ("7", 30, 30, False, None))

    def test_a_lesson_asks_for_its_own_records(self):
        lesson = "aula.Ab3dEf-_0123456789xyzQ"
        progress.report(self.ana, self.media, 0, 0, 0, now=self.at(5000), context=lesson)
        progress.report(self.ana, self.media, 0, 10, 10, now=self.at(5010), context=lesson)
        mine = self.call(query=f"?student=42&ctx={lesson}").json()
        self.assertEqual(mine["ctx"], lesson)
        self.assertEqual([(row["ctx"], row["seconds"]) for row in mine["progress"]], [(lesson, 10)])
        # Without a lesson: the records that have none, as before the lessons.
        self.assertEqual(self.call(query="?student=42").json()["progress"][0]["seconds"], 95)
        # A lesson with no record of this student: an empty list, not an error.
        self.assertEqual(self.call(query="?ctx=aula.nenhuma").json()["progress"], [])
        bad = self.call(query="?ctx=aula%20com%20espaco")
        self.assertEqual((bad.status_code, bad.json()["field"]), (400, "ctx"))

    def test_only_the_integrations_own_students(self):
        mine = self.call().json()["progress"]
        self.assertEqual(sorted(row["student"] for row in mine), ["42", "7"])
        self.assertNotIn("Homônimo", json.dumps(mine, ensure_ascii=False))
        theirs = self.call(token=self.api_token(self.other_site)).json()
        self.assertEqual([(row["student"], row["name"], row["seconds"]) for row in theirs["progress"]],
                         [("42", "Homônimo", 60)])
        self.assertEqual(theirs["total"], 1)

    def test_one_student(self):
        one = self.call(query="?student=7").json()
        self.assertEqual((one["total"], [row["student"] for row in one["progress"]]), (1, ["7"]))
        # The same id on the other site is someone else: theirs is not shown.
        same_id = self.call(query="?student=42").json()["progress"]
        self.assertEqual([(row["name"], row["seconds"]) for row in same_id], [("Ana Lima", 95)])
        nobody = self.call(query="?student=nobody").json()
        self.assertEqual((nobody["total"], nobody["progress"]), (0, []))

    def test_only_who_completed_or_who_did_not(self):
        self.assertEqual([row["student"] for row in self.call(query="?completed=1").json()["progress"]], ["42"])
        self.assertEqual([row["student"] for row in self.call(query="?completed=0").json()["progress"]], ["7"])

    def test_pages(self):
        with mock.patch("apps.integrations.api.PROGRESS_PAGE", 1):
            first = self.call().json()
            second = self.call(query="?page=2").json()
            third = self.call(query="?page=3").json()
            odd = self.call(query="?page=abc").json()
        self.assertEqual((first["total"], [row["student"] for row in first["progress"]]), (2, ["42"]))
        self.assertEqual((second["page"], [row["student"] for row in second["progress"]]), (2, ["7"]))
        self.assertEqual(third["progress"], [])
        self.assertEqual(odd["page"], 1)

    def test_only_the_creators_videos_and_only_with_an_api_token(self):
        url = reverse("integrations:api_video_progress", args=[self.media.uid])
        self.assertEqual(self.client.get(url).status_code, 401)
        student = self.token()
        self.assertEqual(self.client.get(url, headers={"Authorization": f"Bearer {student}"}).status_code, 401)
        stranger = Integration.objects.create(owner=make_user("x@example.com"), name="De outro", origins=SITE)
        self.assertEqual(self.call(token=self.api_token(stranger)).status_code, 404)
        self.assertEqual(self.call(uid="doesnotexist").status_code, 404)
        self.assertEqual(self.call(method="post").status_code, 405)

    def test_the_list_of_videos_gives_each_ones_length(self):
        response = self.client.get(reverse("integrations:api_videos"),
                                   headers={"Authorization": f"Bearer {self.api_token()}"})
        videos = response.json()["videos"]
        self.assertEqual([(video["id"], video["duration"]) for video in videos], [(self.media.uid, 100.0)])


class ForgettingTests(ProgressTestCase):
    def setUp(self):
        super().setUp()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui")
        self.watch(self.ana, 95)
        self.watch(self.rui, 30)

    def left(self):
        return [row.identity.external_id for row in VideoProgress.objects.select_related("identity")]

    def test_forgetting_someone_takes_what_they_watched(self):
        identities.erase(self.ana)
        self.assertEqual(self.left(), ["7"])

    def test_keeping_their_messages_does_not_keep_what_they_watched(self):
        user = self.ana.user
        identities.erase(self.ana, keep_messages=True)
        self.assertEqual(self.left(), ["7"])
        user.refresh_from_db()  # the account stays, unnamed, with nothing watched behind it
        self.assertFalse(VideoProgress.objects.filter(identity__user=user).exists())

    def test_the_api_and_the_studio_forget_the_same_way(self):
        now = int(time.time())
        token = tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, self.integration)
        url = reverse("integrations:api_student", args=["42"])
        self.assertEqual(self.client.delete(url, headers={"Authorization": f"Bearer {token}"}).status_code, 200)
        self.assertEqual(self.left(), ["7"])
        self.client.force_login(self.owner)
        self.client.post(reverse("integrations:person", args=[self.integration.pk, self.rui.pk]), {"action": "erase"})
        self.assertFalse(VideoProgress.objects.exists())

    def test_someone_who_comes_back_starts_from_nothing(self):
        identities.erase(self.ana)
        _session, again = self.person()
        self.assertNotEqual(again.pk, self.ana.pk)
        self.assertIsNone(progress.find(again, self.media))

    def test_deleting_the_integration_or_the_video_takes_the_records(self):
        other = self.video("Outra aula", 50.0)
        self.watch(self.ana, 20, media=other)
        other.delete()
        self.assertEqual(VideoProgress.objects.count(), 2)
        identities.erase_all(self.integration)
        self.assertFalse(VideoProgress.objects.exists())


class TwiceTests(ProgressTestCase):
    """Two notices of the same person at once are taken one after the other
    (the record is locked), and the completion is one however it is seen."""

    def setUp(self):
        super().setUp()
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url=HOOK)
        self.integration.refresh_from_db()
        _session, self.ana = self.person()

    def test_the_record_is_locked_while_a_notice_is_taken(self):
        self.play(self.ana, 0, 0, 0)
        with mock.patch.object(VideoProgress.objects, "select_for_update",
                               wraps=VideoProgress.objects.select_for_update) as locked:
            self.play(self.ana, 0, 10, 10)
        self.assertTrue(locked.called)

    def test_two_first_notices_make_one_record(self):
        # The other tab's record appears between this one's look and its own try.
        row = VideoProgress.objects.create(identity=self.ana, media=self.media, first_seen=self.at(0),
                                           last_seen=self.at(0), paced_until=self.at(0))
        real = VideoProgress.objects.select_for_update

        def blind_once(*args, **kwargs):
            patched.side_effect = real
            return VideoProgress.objects.none()

        with mock.patch.object(VideoProgress.objects, "select_for_update", side_effect=blind_once) as patched:
            outcome = self.play(self.ana, 0, 10, 10)
        self.assertEqual((outcome.progress.pk, outcome.credited), (row.pk, 10))
        self.assertEqual(VideoProgress.objects.count(), 1)

    def test_a_notice_that_waited_for_the_lock_is_judged_by_the_clock_it_gets(self):
        # The notice ahead of this one takes the lock and writes while this one
        # waits, so the clock it writes at is later than this one's clock was
        # when it arrived. Judged by that older clock, this one would move their
        # pacing back and be paid again for time already counted.
        lecture = self.video("Longa", 100000.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        wall = {"t": 0.0}
        ahead = {}
        real = VideoProgress.objects.select_for_update

        def take_the_lock(*args, **kwargs):
            notice = ahead.pop("first", None)
            if notice is not None:  # it gets the lock, writes, and lets go before this one
                wall["t"], start, end = notice
                progress.report(self.ana, lecture, start, end, end)
            return real(*args, **kwargs)

        gaps = (0.02, 0.05, 0.2, 1.0)
        clock, position = 0.0, 0.0
        with mock.patch.object(progress, "_now", side_effect=lambda: self.at(wall["t"])), \
                mock.patch.object(VideoProgress.objects, "select_for_update", side_effect=take_the_lock):
            for cycle in range(200):
                clock += 0.67
                wall["t"] = clock - gaps[cycle % len(gaps)]  # the clock this one read before it waited
                ahead["first"] = (clock, position, position + 30)
                progress.report(self.ana, lecture, position + 30, position + 60, position + 60)
                position += 60
                watched = VideoProgress.objects.get(media=lecture).seconds
                self.assertLessEqual(watched, clock * progress.MAX_RATE + progress.SLACK + 0.01, cycle)
        self.assertEqual(ahead, {})  # every notice ahead went first
        self.assertGreater(watched, clock * progress.MAX_RATE * 0.5)  # and it was counted, not refused

    def test_the_completion_is_told_once_whoever_sees_it(self):
        from . import webhooks

        with self.captureOnCommitCallbacks(execute=False) as queued:
            done = self.watch(self.ana, 90)
            self.assertTrue(done.completed_now)
            self.assertIsNone(webhooks.notify_completed(done.progress))  # a second process, a moment later
        self.assertEqual(len(queued), 1)
        self.assertEqual(WebhookDelivery.objects.filter(event="video.completed").count(), 1)


class StudioTests(ProgressTestCase):
    def setUp(self):
        super().setUp()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui Souza")
        self.watch(self.ana, 95)
        self.watch(self.rui, 30)
        self.url = reverse("integrations:video_progress", args=[self.media.uid])

    def test_the_creator_sees_who_watched_and_who_completed(self):
        self.client.force_login(self.owner)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertEqual((page.context["people"], page.context["completed"], page.context["average"]), (2, 1, 62))
        self.assertEqual([(row["name"], row["site_id"], row["watched"], row["percent"], bool(row["completed_at"]))
                          for row in page.context["rows"]],
                         [("Ana Lima", "42", "1:35", 95.0, True), ("Rui Souza", "7", "0:30", 30.0, False)])
        html = page.content.decode()
        self.assertIn("Ana Lima", html)
        self.assertIn("Escola Virtual", html)
        self.assertIn("?format=csv", html)

    def test_a_person_is_one_line_with_the_best_of_their_records(self):
        # Ana watched it outside any lesson (setUp) and in one lesson: one line, the
        # best record, one lesson counted (the visit outside a lesson is not one).
        lesson = "aula.Ab3dEf-_0123456789xyzQ"
        for moment in range(0, 30, 10):
            progress.report(self.ana, self.media, moment, moment + 10, moment + 10,
                            now=self.at(5010 + moment), context=lesson)
        self.client.force_login(self.owner)
        page = self.client.get(self.url)
        self.assertEqual((page.context["people"], page.context["completed"]), (2, 1))
        self.assertEqual([(row["name"], row["lessons"], row["percent"], bool(row["completed_at"]))
                          for row in page.context["rows"]],
                         [("Ana Lima", 1, 95.0, True), ("Rui Souza", 0, 30.0, False)])

    def test_the_spreadsheet_has_a_line_per_lesson(self):
        lesson = "aula.Ab3dEf-_0123456789xyzQ"
        progress.report(self.ana, self.media, 0, 10, 10, now=self.at(5010), context=lesson)
        self.client.force_login(self.owner)
        response = self.client.get(self.url, {"format": "csv"})
        lines = response.content.decode("utf-8-sig").splitlines()
        self.assertEqual(len(lines), 4)
        # Name, site, id on the site, lesson: one line for each record.
        self.assertEqual(sorted((line.split(",")[2], line.split(",")[3]) for line in lines[1:]),
                         sorted([("42", ""), ("42", lesson), ("7", "")]))
        self.assertIn("Aula", lines[0].split(",")[3])

    def test_the_spreadsheet(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url, {"format": "csv"})
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(f"progress-{self.media.uid}.csv", response["Content-Disposition"])
        lines = response.content.decode("utf-8-sig").splitlines()
        self.assertEqual(len(lines), 3)
        ana = lines[1].split(",")
        self.assertEqual((ana[0], ana[1], ana[2], ana[6]), ("Ana Lima", "Escola Virtual", "42", "95"))
        self.assertTrue(ana[-1])  # when she completed it
        self.assertTrue(lines[2].endswith(","))  # Rui did not

    def test_only_who_may_edit_the_video(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)  # to the sign-in
        self.client.force_login(make_user("nosy@example.com"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"format": "csv"}).status_code, 404)

    def test_an_empty_list_and_the_way_in(self):
        self.client.force_login(self.owner)
        other = self.video("Outra aula", 50.0)
        page = self.client.get(reverse("integrations:video_progress", args=[other.uid]))
        self.assertEqual((page.status_code, page.context["people"]), (200, 0))
        self.assertNotIn("?format=csv", page.content.decode())
        edit = self.client.get(reverse("core:media_edit", args=[self.media.uid])).content.decode()
        self.assertIn(self.url, edit)

    def test_the_page_speaks_portuguese(self):
        self.client.force_login(self.owner)
        html = self.client.get(self.url).content.decode()
        for text in ("Quem assistiu", "Concluíram", "assistiram a 90% ou mais", "Pular para a frente não soma nada"):
            self.assertIn(text, html)
        edit = self.client.get(reverse("core:media_edit", args=[self.media.uid])).content.decode()
        self.assertIn("Quem assistiu", edit)

    def test_a_name_cannot_become_a_formula_in_the_spreadsheet(self):
        ExternalIdentity.objects.filter(pk=self.rui.pk).update(name='=HYPERLINK("https://evil.example.com")')
        self.client.force_login(self.owner)
        text = self.client.get(self.url, {"format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", text)
        self.assertNotIn("\n=HYPERLINK", text)
        self.assertNotIn(',=HYPERLINK', text)


class PaceTests(ProgressTestCase):
    """What was found by someone trying to complete a video without watching
    it: the clock is one for all of a person's notices about a video, and its
    slack is given once, not with each of them."""

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()

    def test_the_slack_does_not_come_back_with_every_notice(self):
        self.play(self.ana, 0, 0, 0)
        for index in range(61):  # sixty-one small claims in a quarter of a second
            self.play(self.ana, index * 1.5, index * 1.5 + 1.5, 0.25)
        row = VideoProgress.objects.get()
        self.assertLessEqual(row.seconds, 0.25 * progress.MAX_RATE + progress.SLACK)
        self.assertIsNone(row.completed_at)
        self.assertFalse(WebhookDelivery.objects.exists())

    def test_ten_minutes_of_video_take_half_of_that_at_the_least(self):
        lecture = self.video("Palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        cursor = 0.0
        for second in range(1, 266):  # as fast as the rule lets anyone go
            self.play(self.ana, cursor, cursor + 2, second, media=lecture)
            cursor += 2
        row = VideoProgress.objects.get(media=lecture)
        self.assertLessEqual(row.seconds, 265 * progress.MAX_RATE + progress.SLACK)
        self.assertIsNone(row.completed_at)
        # ...and notices twice as often, each asking for the slack on top, get
        # no further: this is what used to finish ten minutes in two.
        hurried = self.video("Outra palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=hurried)
        for tick in range(1, 2 * 265 + 1):
            start = (tick * 2.5) % 590
            self.play(self.ana, start, start + 2.5, tick / 2, media=hurried)
        row = VideoProgress.objects.get(media=hurried)
        self.assertLessEqual(row.seconds, 265 * progress.MAX_RATE + progress.SLACK)
        self.assertIsNone(row.completed_at)

    def test_whatever_is_sent_the_credit_follows_the_clock(self):
        import random

        lecture = self.video("Palestra", 3600.0)
        chance = random.Random(6)
        self.play(self.ana, 0, 0, 0, media=lecture)
        clock = 0.0
        for _turn in range(300):
            clock += chance.choice((0, 0, 0.05, 0.3, 1, 4))
            start = chance.uniform(0, 3500)
            self.play(self.ana, start, start + chance.choice((5, 20, 30)), clock, media=lecture)
            watched = VideoProgress.objects.get(media=lecture).seconds
            # (a hundredth for each stretch kept: they are rounded to that)
            self.assertLessEqual(watched, clock * progress.MAX_RATE + progress.SLACK + 0.5, clock)

    def test_time_away_is_not_time_saved_up(self):
        self.play(self.ana, 0, 0, 0)
        # An hour later: one notice's worth has gathered, and no more.
        self.assertEqual(self.play(self.ana, 0, 30, 3600).credited, 30)
        self.assertEqual(self.play(self.ana, 30, 60, 3600).credited, progress.SLACK)
        self.assertEqual(self.play(self.ana, 60, 90, 3600).credited, 0)
        self.assertEqual(self.play(self.ana, 60, 90, 3601).credited, progress.MAX_RATE)

    def test_an_honest_student_completes_at_the_normal_speed(self):
        lecture = self.video("Palestra", 600.0)
        done = self.watch(self.ana, 540, media=lecture)
        self.assertEqual((done.progress.seconds, done.completed_now), (540, True))
        self.assertEqual(done.progress.completed_at, self.at(540))

    def test_an_honest_student_completes_at_twice_the_speed(self):
        lecture = self.video("Palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        outcome = None
        for turn in range(1, 28):  # ten seconds of clock, twenty of video
            # Notices never arrive exactly on the beat.
            late = (0.3, -0.2, 0.1)[turn % 3]
            outcome = self.play(self.ana, (turn - 1) * 20, turn * 20, turn * 10 + late, media=lecture)
        self.assertEqual((outcome.progress.seconds, outcome.progress.completed), (540, True))
        self.assertLess((outcome.progress.completed_at - self.at(0)).total_seconds(), 271)

    def test_pausing_and_dragging_the_bar_cost_an_honest_student_nothing(self):
        lecture = self.video("Palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        self.assertEqual(self.play(self.ana, 0, 4, 4, media=lecture).credited, 4)        # paused after 4 s
        self.assertEqual(self.play(self.ana, 100, 103, 67, media=lecture).credited, 3)   # a minute later, elsewhere
        self.assertEqual(self.play(self.ana, 300, 301, 68, media=lecture).credited, 1)   # dragged again
        self.assertEqual(self.play(self.ana, 301, 311, 78, media=lecture).credited, 10)

    def test_two_notices_at_once_are_both_taken_when_the_time_was_there(self):
        # The stretch sent as the tab is left, with the one before still on its way.
        self.play(self.ana, 0, 0, 0)
        self.assertEqual(self.play(self.ana, 0, 10, 14).credited, 10)
        self.assertEqual(self.play(self.ana, 10, 14, 14).credited, 4)


class ForgottenNewsTests(ProgressTestCase):
    """Forgetting someone takes the news that named them too."""

    def setUp(self):
        super().setUp()
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url=HOOK)
        self.integration.refresh_from_db()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui")
        self.watch(self.ana, 95)
        self.watch(self.rui, 95)

    def deliveries(self):
        return sorted(delivery.payload["student"] for delivery in WebhookDelivery.objects.filter(event="video.completed"))

    def test_the_deliveries_about_a_forgotten_person_go_with_them(self):
        self.assertEqual(self.deliveries(), ["42", "7"])
        theirs = next(item for item in WebhookDelivery.objects.all() if item.payload["student"] == "42")
        # Other people's news, and other news, are not touched: not even one
        # whose subject ends with the same digits.
        lookalike = WebhookDelivery.objects.create(
            integration=self.integration, event="video.completed", subject=f"{self.media.uid}:9{self.ana.pk}",
            url=HOOK, payload={"event": "video.completed", "student": "lookalike"},
        )
        started = WebhookDelivery.objects.create(
            integration=self.integration, event="live.started", subject=self.live.uid, url=HOOK, payload={},
        )
        identities.erase(self.ana, keep_messages=True)
        self.assertEqual(self.deliveries(), ["7", "lookalike"])
        self.assertTrue(WebhookDelivery.objects.filter(pk__in=[lookalike.pk, started.pk]).count() == 2)
        # Nothing of theirs is left to send again.
        self.client.force_login(self.owner)
        with mock.patch.object(net, "request") as sent:
            again = self.client.post(reverse("integrations:webhook_resend", args=[self.integration.pk, theirs.pk]))
        self.assertEqual(again.status_code, 404)
        sent.assert_not_called()

    def test_every_way_of_forgetting_does_it(self):
        identities.erase(self.rui)
        self.assertEqual(self.deliveries(), ["42"])
        now = int(time.time())
        token = tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, self.integration)
        self.client.delete(reverse("integrations:api_student", args=["42"]), headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(self.deliveries(), [])


class StudioAccessTests(ProgressTestCase):
    """The list of who watched names a school's students: it opens to who may
    open the integration's own pages, the creator and the administrators."""

    def setUp(self):
        super().setUp()
        _session, self.ana = self.person()
        self.watch(self.ana, 95)
        self.url = reverse("integrations:video_progress", args=[self.media.uid])

    def test_an_editor_who_is_not_the_owner_does_not_see_the_students(self):
        from apps.rbac.roles import Role

        self.client.force_login(make_user("editor@example.com", role=Role.EDITOR))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(self.url, {"format": "csv"}).status_code, 404)
        # They may still edit the video, as a curator, with no way in to the list.
        edit = self.client.get(reverse("core:media_edit", args=[self.media.uid]))
        self.assertEqual(edit.status_code, 200)
        self.assertNotIn(self.url, edit.content.decode())

    def test_a_manager_neither_and_an_administrator_does(self):
        from apps.rbac.roles import Role

        self.client.force_login(make_user("manager@example.com", role=Role.MANAGER))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(make_user("admin@example.com", role=Role.ADMIN))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.get(self.url, {"format": "csv"}).status_code, 200)
        self.assertIn(self.url, self.client.get(reverse("core:media_edit", args=[self.media.uid])).content.decode())


class OddInputTests(ProgressTestCase):
    def test_a_number_too_large_to_be_a_moment_is_a_bad_notice(self):
        session, _ana = self.person()
        url = reverse("integrations:media_progress", args=[self.media.uid])
        headers = {"Authorization": f"Bearer {session}"}
        huge = "1" + "0" * 400
        for raw in ('{"position": %s}' % huge, '{"position": 5, "from": 0, "to": %s}' % huge,
                    '{"position": 5, "from": -%s, "to": 5}' % huge):
            response = self.client.post(url, raw, content_type="application/json", headers=headers)
            self.assertEqual(response.status_code, 400, raw[:40])
        with self.assertRaises(progress.ProgressError):
            progress.read({"position": 10 ** 400})
        self.assertFalse(VideoProgress.objects.exclude(seconds=0).exists())

    def test_a_page_too_far_is_an_empty_page(self):
        _session, ana = self.person()
        self.watch(ana, 30)
        now = int(time.time())
        token = tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, self.integration)
        headers = {"Authorization": f"Bearer {token}"}
        far = "9" * 40
        watched = self.client.get(reverse("integrations:api_video_progress", args=[self.media.uid]) + f"?page={far}",
                                  headers=headers)
        self.assertEqual(watched.status_code, 200)
        self.assertEqual((watched.json()["total"], watched.json()["progress"]), (1, []))
        enrolled = self.client.get(reverse("integrations:api_enrolments") + f"?page={far}", headers=headers)
        self.assertEqual(enrolled.status_code, 200)
        self.assertEqual(enrolled.json()["enrolments"], [])
        for odd in ("-3", "0", "abc", ""):
            first = self.client.get(reverse("integrations:api_video_progress", args=[self.media.uid]) + f"?page={odd}",
                                    headers=headers)
            self.assertEqual((first.status_code, first.json()["page"], len(first.json()["progress"])), (200, 1, 1))


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class OutsideATransactionTests(TransactionTestCase):
    """As a request really runs: nothing around ``report`` holds a transaction
    open, so its own is what makes a notice whole (the record locked, changed
    and its news queued together, or none of it)."""

    def setUp(self):
        cache.clear()
        self.owner = make_user("prof@example.com")
        self.integration = Integration.objects.create(owner=self.owner, name="Escola Virtual", origins=SITE,
                                                      webhook_url=HOOK)
        self.media = Media.objects.create(owner=self.owner, title="Aula gravada", state=Media.State.READY,
                                          visibility=Media.Visibility.PRIVATE, file="media/x/aula.mp4",
                                          duration_seconds=100.0)
        self.ana = identities.sync(tokens.Person(self.integration, "42", "Ana Lima", "", "", False, []))
        self.start = timezone.now() + timedelta(minutes=5)

    def play(self, start, end, at):
        return progress.report(self.ana, self.media, start, end, end, now=self.start + timedelta(seconds=at))

    def watch(self, upto):
        self.play(0, 0, 0)
        outcome = None
        for moment in range(0, upto, 10):
            outcome = self.play(moment, min(upto, moment + 10), moment + 10)
        return outcome

    def test_a_notice_is_taken_with_no_transaction_around_it(self):
        from django.db import connection

        self.assertFalse(connection.in_atomic_block)
        self.play(0, 0, 0)
        self.assertEqual(self.play(0, 10, 10).credited, 10)
        self.assertEqual(VideoProgress.objects.get().seconds, 10)

    def test_the_news_goes_out_when_the_completion_is_written(self):
        sent = []

        def fake(method, url, body=None, headers=None, **kwargs):
            # By now the completion is there for anyone who asks.
            sent.append((json.loads(body)["event"], VideoProgress.objects.get().completed))
            return net.Answer(200, b"ok")

        with mock.patch.object(net, "request", side_effect=fake):
            done = self.watch(90)
        self.assertTrue(done.completed_now)
        self.assertEqual(sent, [("video.completed", True)])
        self.assertTrue(WebhookDelivery.objects.get().ok)

    def test_a_notice_that_cannot_be_finished_leaves_nothing_half_done(self):
        from . import webhooks

        self.watch(80)
        before = VideoProgress.objects.values("ranges", "seconds", "position", "completed_at", "paced_until").get()
        with mock.patch.object(webhooks, "notify_completed", side_effect=RuntimeError("no queue")):
            with self.assertRaises(RuntimeError):
                self.play(80, 90, 90)
        after = VideoProgress.objects.values("ranges", "seconds", "position", "completed_at", "paced_until").get()
        self.assertEqual(after, before)  # not completed with nobody told, not counted twice later
        self.assertFalse(WebhookDelivery.objects.exists())
        with mock.patch.object(net, "request", return_value=net.Answer(200, b"ok")):
            self.assertTrue(self.play(80, 90, 100).completed_now)
        self.assertEqual(WebhookDelivery.objects.count(), 1)


@unittest.skipUnless(NODE, "node is not installed: the player's own test (tools/e2e/progress-player.mjs) was not run")
class PlayerTests(ProgressTestCase):
    """The player's side (static/js/embed-progress.js), run by Node with a
    clock and a network of its own, and what the portal's count makes of the
    notices it sends: an honest student must end up with all they watched,
    whatever happened to the connection on the way."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ran = subprocess.run([NODE, str(PLAYER)], capture_output=True, text=True, encoding="utf-8", timeout=180)
        cls.result = json.loads(cls.ran.stdout) if cls.ran.stdout.strip().startswith("{") else {}

    def counted(self, name):
        """(what the portal counts, what was watched) in a scenario."""
        scenario = self.result["scenarios"][name]
        lecture = self.video("Palestra", 600.0)
        _session, ana = self.person()
        for notice in scenario["notices"]:
            body = {key: notice[key] for key in ("position", "from", "to") if key in notice}
            progress.report(ana, lecture, *progress.read(body), now=self.at(notice["at"]))
        return VideoProgress.objects.get(media=lecture).seconds, scenario["watched"]

    def assertAllCounted(self, name):
        counted, watched = self.counted(name)
        # Half a second: the crumbs at the ends of a stretch.
        self.assertAlmostEqual(counted, watched, delta=0.5, msg=name)

    def test_the_player_keeps_its_own_rules(self):
        self.assertEqual(self.result.get("problems"), [], self.ran.stderr)
        self.assertEqual(self.ran.returncode, 0, self.ran.stderr)

    def test_what_was_played_while_the_connection_was_down_is_counted_in_full(self):
        self.assertAllCounted("outage")

    def test_and_while_the_portal_asked_to_slow_down(self):
        self.assertAllCounted("throttled")

    def test_a_new_token_for_the_student_already_there_loses_nothing(self):
        self.assertAllCounted("tokenAgain")
        self.assertAllCounted("tokenAgainWhileHeld")

    def test_putting_the_tab_away_and_closing_it_lose_nothing(self):
        self.assertAllCounted("tabAway")


class LostAnswerTests(ProgressTestCase):
    """A notice whose answer was lost on the way back is sent again by the
    player: the portal counted it the first time, and the second must cost
    the student nothing, or at twice the speed they would never complete."""

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()
        self.lecture = self.video("Palestra", 600.0)

    def test_a_notice_sent_twice_is_paid_for_once(self):
        self.play(self.ana, 0, 0, 0)
        self.assertEqual(self.play(self.ana, 0, 20, 10).credited, 20)
        self.assertEqual(self.play(self.ana, 0, 20, 10.2).credited, 0)  # its answer was lost
        self.assertEqual(self.play(self.ana, 20, 40, 20).credited, 20)

    def at_twice_the_speed(self, again):
        """Ten minutes at 2x, a notice every ten seconds; ``again(turn)`` says
        how long after each notice it is sent once more (None: it is not)."""
        self.play(self.ana, 0, 0, 0, media=self.lecture)
        for turn in range(1, 31):
            self.play(self.ana, (turn - 1) * 20, turn * 20, turn * 10, media=self.lecture)
            later = again(turn)
            if later is not None:
                self.play(self.ana, (turn - 1) * 20, turn * 20, turn * 10 + later, media=self.lecture)
        row = VideoProgress.objects.get(media=self.lecture)
        self.assertEqual((row.seconds, row.completed), (600, True))

    def test_one_answer_in_four_lost_and_the_notice_sent_again_at_once(self):
        self.at_twice_the_speed(lambda turn: 0.2 if turn % 4 == 0 else None)

    def test_one_in_four_sent_again_as_the_next_one_is_due(self):
        self.at_twice_the_speed(lambda turn: 9.9 if turn % 4 == 0 else None)

    def test_one_in_two_sent_again_a_while_later(self):
        self.at_twice_the_speed(lambda turn: 5 if turn % 2 == 0 else None)

    def test_every_notice_sent_twice(self):
        self.at_twice_the_speed(lambda turn: 0.5)

    def test_sending_old_stretches_again_buys_nothing(self):
        import random

        chance = random.Random(11)
        self.play(self.ana, 0, 0, 0, media=self.lecture)
        claims = []
        clock = 0.0
        worst = 0.0
        for _turn in range(400):
            clock += chance.choice((0, 0, 0.1, 0.5, 1, 3))
            if claims and chance.random() < 0.5:
                start, end = chance.choice(claims)  # one that was sent before
            else:
                start = chance.uniform(0, 570)
                end = start + chance.choice((2, 10, 29))
                claims.append((start, end))
            self.play(self.ana, start, end, clock, media=self.lecture)
            watched = VideoProgress.objects.get(media=self.lecture).seconds
            worst = max(worst, watched - clock * progress.MAX_RATE)
        # (a tenth for the hundredths each stretch kept is rounded to)
        self.assertLessEqual(worst, progress.SLACK + 0.1)


class ClockAheadTests(ProgressTestCase):
    """One of the portal's servers had its clock ahead for a moment."""

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()

    def test_a_clock_that_ran_ahead_does_not_lock_the_student_out(self):
        self.play(self.ana, 0, 0, 0)
        VideoProgress.objects.update(paced_until=self.at(24 * 3600))  # written by the server that was a day ahead
        self.assertEqual(self.play(self.ana, 0, 20, 10).credited, 0)
        row = VideoProgress.objects.get()
        # Held back for one notice's worth of clock at the most: from t=10 to t=25.
        self.assertLessEqual(row.paced_until, self.at(10 + progress.MAX_SPAN / progress.MAX_RATE))
        # Once the clock has run up to that moment, what it allows, as for anyone.
        resumed = 10 + progress.MAX_SPAN / progress.MAX_RATE
        self.assertEqual(self.play(self.ana, 0, 20, 30).credited, (30 - resumed) * progress.MAX_RATE + progress.SLACK)

    def test_and_the_slack_is_not_given_again_for_it(self):
        lecture = self.video("Palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        VideoProgress.objects.update(paced_until=self.at(24 * 3600))
        for index in range(20):  # many notices at the moment the mistake is found
            self.assertEqual(self.play(self.ana, index * 3, index * 3 + 3, 10, media=lecture).credited, 0)
        resumed = 10 + progress.MAX_SPAN / progress.MAX_RATE
        for second in range(11, 31):
            self.play(self.ana, 100 + second * 3, 103 + second * 3, second, media=lecture)
            watched = VideoProgress.objects.get().seconds
            # The slack is given once, from the moment it resumes: no more than that.
            self.assertLessEqual(watched, max(0.0, (second - resumed) * progress.MAX_RATE + progress.SLACK) + 0.01)
        self.assertGreater(watched, (30 - resumed) * progress.MAX_RATE)  # ...and counted again all the while

    def test_a_clock_a_day_ahead_counts_again_within_fifteen_seconds(self):
        lecture = self.video("Palestra", 600.0)
        self.play(self.ana, 0, 0, 0, media=lecture)
        VideoProgress.objects.update(paced_until=self.at(24 * 3600))
        # The first notice that sees the clock a day ahead starts the wait:
        # one notice's worth of clock (MAX_SPAN at MAX_RATE), and then the slack, once.
        resumed = 1 + progress.MAX_SPAN / progress.MAX_RATE
        first_credit = None
        for second in range(1, 61):  # a notice each second of clock, each asking for all it can
            outcome = self.play(self.ana, (second - 1) * 3, second * 3, second, media=lecture)
            if outcome.credited and first_credit is None:
                first_credit = second
            watched = VideoProgress.objects.get(media=lecture).seconds
            # Never more than the clock allows from the moment it resumes (excess <= the slack).
            self.assertLessEqual(watched, max(0.0, (second - resumed) * progress.MAX_RATE + progress.SLACK) + 0.01,
                                 second)
        self.assertIsNotNone(first_credit)
        self.assertLessEqual(first_credit - 1, progress.MAX_SPAN / progress.MAX_RATE)
        self.assertGreater(watched, 80)  # ...and at the normal speed from then on


class PersonKeyTests(ProgressTestCase):
    """The frame is told who is signed in by a key of its own, so it never
    takes two people of the same name for one."""

    def signed(self, sub, name, integration=None):
        response = self.client.post(
            reverse("integrations:session"),
            json.dumps({"token": self.token(integration=integration, sub=sub, name=name), "origin": SITE}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["user"]

    def test_the_same_person_has_the_same_key_and_a_namesake_another(self):
        ana = self.signed("42", "Ana Lima")
        self.assertEqual(self.signed("42", "Ana Lima")["id"], ana["id"])
        self.assertEqual(self.signed("42", "Ana Lima de Souza")["id"], ana["id"])  # renamed: still her
        namesake = self.signed("43", "Ana Lima")
        self.assertNotEqual(namesake["id"], ana["id"])
        elsewhere = Integration.objects.create(owner=self.owner, name="Outra escola", origins=SITE)
        self.assertNotEqual(self.signed("42", "Ana Lima", integration=elsewhere)["id"], ana["id"])

    def test_the_key_says_nothing_about_the_person(self):
        key = self.signed("42", "Ana Lima")["id"]
        identity = ExternalIdentity.objects.get(external_id="42")
        self.assertRegex(key, r"^[0-9a-f]{20}$")
        self.assertNotIn(key, (str(identity.pk), identity.external_id, str(identity.user_id)))
        self.assertEqual(key, identities.person_key(identity))
        # Someone forgotten who comes back is someone new, here too.
        identities.erase(identity)
        self.assertNotEqual(self.signed("42", "Ana Lima")["id"], key)


class DeletedElsewhereTests(ProgressTestCase):
    """A person taken away in the Admin, or with their account, is forgotten
    by the news kept about them all the same."""

    def setUp(self):
        super().setUp()
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url=HOOK)
        self.integration.refresh_from_db()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui")
        self.watch(self.ana, 95)
        self.watch(self.rui, 95)

    def students(self):
        return sorted(item.payload["student"] for item in WebhookDelivery.objects.filter(event="video.completed"))

    def test_deleting_the_identity_by_itself(self):
        self.assertEqual(self.students(), ["42", "7"])
        self.ana.delete()
        self.assertEqual(self.students(), ["7"])

    def test_deleting_the_account_behind_it(self):
        self.rui.user.delete()
        self.assertFalse(ExternalIdentity.objects.filter(pk=self.rui.pk).exists())
        self.assertEqual(self.students(), ["42"])

    def test_deleting_many_at_once_as_the_admin_does(self):
        ExternalIdentity.objects.filter(pk__in=[self.ana.pk, self.rui.pk]).delete()
        self.assertEqual(self.students(), [])


class LessonTests(ProgressTestCase):
    """The same video in two lessons of a site is two records: each lesson's
    progress and completion is its own, and the clock they are paid by is one."""

    LESSON_A = "aula.Ab3dEf-_0123456789xyzQ"
    LESSON_B = "aula.Zz9yX-_0123456789abcde"

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()

    def play_in(self, context, start, end, at, media=None):
        return progress.report(self.ana, media or self.media, start, end, end, now=self.at(at), context=context)

    def watch_in(self, context, upto, clock=0, media=None):
        """Really watch from 0 to ``upto`` in one lesson, a notice every ten seconds."""
        outcome = self.play_in(context, 0, 0, clock, media=media)
        moment = 0
        while moment < upto:
            following = min(upto, moment + 10)
            clock += 10
            outcome = self.play_in(context, moment, following, clock, media=media)
            moment = following
        return outcome

    def test_the_same_video_in_two_lessons_is_two_records(self):
        self.watch_in(self.LESSON_A, 30)
        self.watch_in(self.LESSON_B, 10, clock=100)
        found = {row.context: row.seconds for row in VideoProgress.objects.filter(identity=self.ana, media=self.media)}
        self.assertEqual(found, {self.LESSON_A: 30, self.LESSON_B: 10})
        self.assertIsNone(progress.find(self.ana, self.media, "aula.nenhuma"))

    def test_completing_one_lesson_does_not_complete_the_other(self):
        self.watch_in(self.LESSON_A, 90)
        self.watch_in(self.LESSON_B, 50, clock=200)
        self.assertTrue(progress.find(self.ana, self.media, self.LESSON_A).completed)
        self.assertFalse(progress.find(self.ana, self.media, self.LESSON_B).completed)
        self.assertEqual(progress.find(self.ana, self.media, self.LESSON_B).seconds, 50)

    def test_the_lessons_share_one_clock(self):
        self.play_in(self.LESSON_A, 0, 0, 0)
        self.assertEqual(self.play_in(self.LESSON_A, 0, 10, 10).credited, 10)
        # The other lesson, in the same ten seconds: the same player, the same clock.
        self.assertEqual(self.play_in(self.LESSON_B, 50, 60, 10).credited, 10)
        self.assertEqual(self.play_in(self.LESSON_B, 70, 80, 10).credited, progress.SLACK)
        self.assertEqual(self.play_in(self.LESSON_A, 85, 95, 10).credited, 0)
        total = sum(VideoProgress.objects.filter(identity=self.ana, media=self.media).values_list("seconds", flat=True))
        self.assertEqual(total, 10 * progress.MAX_RATE + progress.SLACK)

    def test_two_lessons_at_twice_the_speed_are_paid_as_one_player(self):
        lecture = self.video("Palestra", 3600.0)
        self.play_in(self.LESSON_A, 0, 0, 0, media=lecture)
        self.play_in(self.LESSON_B, 1200, 1200, 0, media=lecture)
        for second in range(1, 41):  # forty seconds of clock, two seconds of video in each lesson every second
            self.play_in(self.LESSON_A, (second - 1) * 2, second * 2, second, media=lecture)
            self.play_in(self.LESSON_B, 1200 + (second - 1) * 2, 1200 + second * 2, second, media=lecture)
        total = sum(VideoProgress.objects.filter(identity=self.ana, media=lecture).values_list("seconds", flat=True))
        self.assertLessEqual(total, 40 * progress.MAX_RATE + progress.SLACK + 0.01)
        self.assertGreater(total, 40 * progress.MAX_RATE * 0.5)  # and it was counted, not refused

    def test_the_person_is_locked_while_a_notice_is_taken(self):
        self.play_in(self.LESSON_A, 0, 0, 0)
        with mock.patch.object(ExternalIdentity.objects, "select_for_update",
                               wraps=ExternalIdentity.objects.select_for_update) as locked:
            self.play_in(self.LESSON_B, 0, 10, 10)
        self.assertTrue(locked.called)

    def frame(self, session, body, at, media=None):
        url = reverse("integrations:media_progress", args=[(media or self.media).uid])
        with mock.patch.object(progress, "_now", return_value=self.at(at)):
            return self.client.post(url, json.dumps(body), content_type="application/json",
                                    headers={"Authorization": f"Bearer {session}"})

    def read_by_frame(self, session, media=None):
        url = reverse("integrations:media_progress", args=[(media or self.media).uid])
        return self.client.get(url, headers={"Authorization": f"Bearer {session}"}).json()

    def test_the_frame_counts_each_lesson_apart(self):
        # The same student, in two lessons: the session says which one it is.
        session_a, _ = self.person(ctx=self.LESSON_A)
        session_b, _ = self.person(ctx=self.LESSON_B)
        self.assertEqual(self.frame(session_a, {"position": 0}, 0).status_code, 200)
        clock, moment = 0, 0
        while moment < 90:
            following = min(90, moment + 10)
            clock += 10
            answer = self.frame(session_a, {"position": following, "from": moment, "to": following}, clock)
            self.assertEqual(answer.status_code, 200, answer.content)
            moment = following
        self.assertTrue(answer.json()["completed_now"])
        self.assertEqual(self.frame(session_b, {"position": 50, "from": 0, "to": 50}, 200).status_code, 400)  # too long a notice
        for second in range(0, 50, 10):
            answer = self.frame(session_b, {"position": second + 10, "from": second, "to": second + 10}, 200 + second)
            self.assertEqual(answer.status_code, 200, answer.content)
        self.assertTrue(self.read_by_frame(session_a)["completed"])
        self.assertEqual((self.read_by_frame(session_b)["completed"], self.read_by_frame(session_b)["seconds"]),
                         (False, 50))


class LessonNewsTests(ProgressTestCase):
    """A completion in a lesson is news of its own, one per lesson, and
    forgetting someone takes all of it."""

    LESSON_A = "aula.Ab3dEf-_0123456789xyzQ"
    LESSON_B = "aula.Zz9yX-_0123456789abcde"

    def setUp(self):
        super().setUp()
        Integration.objects.filter(pk=self.integration.pk).update(webhook_url=HOOK)
        self.integration.refresh_from_db()
        _session, self.ana = self.person()
        _session, self.rui = self.person(sub="7", name="Rui")

    def complete(self, identity, context, clock=0):
        """Really watch the whole video in one lesson (or none), from ``clock``
        on: one person's lessons share one clock, so each starts later."""
        progress.report(identity, self.media, 0, 0, 0, now=self.at(clock), context=context)
        for moment in range(0, 100, 10):
            clock += 10
            last = progress.report(identity, self.media, moment, moment + 10, moment + 10,
                                   now=self.at(clock), context=context)
        return last

    def test_each_lesson_is_told_once_and_its_subject_keeps_it_apart(self):
        with self.captureOnCommitCallbacks(execute=False):
            self.complete(self.ana, self.LESSON_A, clock=0)
            self.complete(self.ana, self.LESSON_B, clock=1000)
            self.complete(self.ana, "", clock=2000)
            self.complete(self.rui, self.LESSON_A, clock=0)
        news = {item.subject: item for item in WebhookDelivery.objects.filter(event="video.completed")}
        self.assertEqual(len(news), 4)
        for subject in news:
            self.assertLessEqual(len(subject), 64)
        mine = sorted(subject for subject in news if subject.startswith(f"{self.media.uid}:{self.ana.pk}"))
        self.assertEqual(len(mine), 3)
        self.assertEqual(sorted(news[s].payload.get("ctx") for s in mine if "ctx" in news[s].payload),
                         sorted([self.LESSON_A, self.LESSON_B]))
        self.assertNotIn("ctx", news[f"{self.media.uid}:{self.ana.pk}"].payload)  # no lesson: no ctx in the news

    def test_forgetting_someone_takes_their_news_of_every_lesson(self):
        with self.captureOnCommitCallbacks(execute=False):
            self.complete(self.ana, self.LESSON_A, clock=0)
            self.complete(self.ana, self.LESSON_B, clock=1000)
            self.complete(self.ana, "", clock=2000)
            self.complete(self.rui, self.LESSON_A, clock=0)
        self.ana.delete()
        left = list(WebhookDelivery.objects.filter(event="video.completed").values_list("payload", flat=True))
        self.assertEqual([payload["student"] for payload in left], ["7"])


class AdminTests(ProgressTestCase):
    """The Admin lists the lesson of each record and filters by it."""

    def test_the_admin_shows_and_filters_the_lesson(self):
        lesson = "aula.Ab3dEf-_0123456789xyzQ"
        _session, ana = self.person()
        progress.report(ana, self.media, 0, 10, 10, now=self.at(10), context=lesson)
        admin = User.objects.create_superuser(email="admin@example.com", password="x" * 20)
        self.client.force_login(admin)
        page = self.client.get(reverse("admin:integrations_videoprogress_changelist"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("context", page.context["cl"].list_display)
        found = self.client.get(reverse("admin:integrations_videoprogress_changelist"), {"context__exact": lesson})
        self.assertEqual([row.context for row in found.context["cl"].result_list], [lesson])


def events_of(call):
    """What a call does, in order: "lock person" when the person is held
    (progress.lock_person), "delete records" when their progress records are
    deleted. SQLite sends no FOR UPDATE, so the hold is seen as the call."""
    events = []
    real_lock = getattr(progress, "lock_person", lambda identity: True)  # absent before the fix: no event then

    def lock(identity):
        events.append("lock person")
        return real_lock(identity)

    def record(execute, sql, params, many, context):
        if sql.lstrip().upper().startswith("DELETE") and '"integrations_videoprogress"' in sql:
            events.append("delete records")
        return execute(sql, params, many, context)

    with mock.patch.object(progress, "lock_person", side_effect=lock, create=True), \
            connection.execute_wrapper(record):
        call()
    return events


def held_before_records(events) -> bool:
    """The person is held before their records go, and they do go."""
    if "delete records" not in events or "lock person" not in events:
        return False
    return events.index("lock person") < events.index("delete records")


class LockOrderTests(ProgressTestCase):
    """Whatever changes a person's records takes the person first: a notice
    and the forgetting of the person must not wait for each other (PostgreSQL
    deadlock, found by review). The order is checked here, as sent."""

    def setUp(self):
        super().setUp()
        self.session, self.ana = self.person()
        self.watch(self.ana, 20)

    def test_erasing_holds_the_person_before_their_records(self):
        events = events_of(lambda: progress.erase(self.ana))
        self.assertTrue(held_before_records(events), events)
        self.assertFalse(VideoProgress.objects.filter(identity=self.ana).exists())

    def test_deleting_the_person_holds_them_before_their_records(self):
        events = events_of(self.ana.delete)
        self.assertTrue(held_before_records(events), events)
        self.assertFalse(VideoProgress.objects.exists())

    def test_deleting_the_integration_holds_each_person_before_their_records(self):
        events = events_of(self.integration.delete)
        self.assertTrue(held_before_records(events), events)
        self.assertFalse(VideoProgress.objects.exists())


requires_postgres = unittest.skipUnless(
    os.environ.get("POSTGRES_HOST"),
    "needs PostgreSQL: set POSTGRES_HOST, POSTGRES_PORT and POSTGRES_USER (the settings read them)",
)


@requires_postgres
class PostgresConcurrencyTests(TransactionTestCase):
    """Threads with connections of their own, on committed data: only PostgreSQL
    has the row locks these depend on, so they run with POSTGRES_HOST set."""

    def setUp(self):
        cache.clear()
        self.owner = make_user("prof@example.com")
        self.integration = Integration.objects.create(owner=self.owner, name="Escola Virtual", origins=SITE)
        self.media = Media.objects.create(
            owner=self.owner, title="Aula gravada", state=Media.State.READY, visibility=Media.Visibility.PRIVATE,
            file="media/x/aula.mp4", duration_seconds=100.0,
        )
        self.start = timezone.now() + timedelta(minutes=5)
        now = int(time.time())
        token = tokens.sign({"sub": "42", "name": "Ana Lima", "iat": now, "exp": now + 600}, self.integration)
        self.ana = identities.sync(tokens.verify(token))

    def at(self, seconds):
        return self.start + timedelta(seconds=seconds)

    def test_erase_and_a_notice_at_once(self):
        progress.report(self.ana, self.media, 0, 10, 10, now=self.at(10), context=LessonTests.LESSON_A)
        results = {}
        real_erase = progress.erase

        def slow_erase(identity):
            count = real_erase(identity)  # the records go; the person is held until the transaction ends
            time.sleep(1.5)
            return count

        def forget():
            try:
                with mock.patch.object(progress, "erase", slow_erase):
                    identities.erase(ExternalIdentity.objects.get(pk=self.ana.pk))
                results["erase"] = "ok"
            except Exception as error:  # noqa: BLE001 - reported below
                results["erase"] = repr(error)
            finally:
                connection.close()

        def notice():
            try:
                time.sleep(0.5)  # after the forgetting has begun, before it is done
                progress.report(ExternalIdentity.objects.get(pk=self.ana.pk), self.media, 10, 20, 20,
                                now=self.at(40), context=LessonTests.LESSON_A)
                results["notice"] = "ok"
            except progress.ProgressError as error:
                results["notice"] = error.code  # the person is gone by then: sent again, not counted
            except Exception as error:  # noqa: BLE001 - a deadlock would show here
                results["notice"] = repr(error)
            finally:
                connection.close()

        threads = [threading.Thread(target=forget), threading.Thread(target=notice)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(results.get("erase"), "ok", results)
        self.assertEqual(results.get("notice"), "retry", results)
        self.assertFalse(VideoProgress.objects.exists())

    def test_two_threads_in_two_lessons_pay_the_clock_once(self):
        progress.report(self.ana, self.media, 0, 0, 0, now=self.at(0), context=LessonTests.LESSON_A)
        barrier = threading.Barrier(2)
        credited = []

        def slow_clock(execute, sql, params, many, context):
            result = execute(sql, params, many, context)
            if "MAX(" in sql.upper() and "paced_until" in sql:
                time.sleep(0.7)  # the other thread reads the clock before this one writes it
            return result

        def notice(lesson):
            try:
                person = ExternalIdentity.objects.get(pk=self.ana.pk)
                barrier.wait()
                with connection.execute_wrapper(slow_clock):
                    outcome = progress.report(person, self.media, 0, 30, 30, now=self.at(100), context=lesson)
                credited.append(outcome.credited)
            except Exception as error:  # noqa: BLE001
                credited.append(repr(error))
            finally:
                connection.close()

        threads = [threading.Thread(target=notice, args=(lesson,))
                   for lesson in (LessonTests.LESSON_A, LessonTests.LESSON_B)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        total = sum(VideoProgress.objects.filter(identity=self.ana, media=self.media).values_list("seconds", flat=True))
        self.assertFalse(any(isinstance(value, str) for value in credited), credited)  # errors come as text
        # One clock for the person: 30 s at most for the first, and the second is
        # paid what the clock allows after it: 1.5 s of slack. Read in parallel,
        # both would be paid 30 s (60 in all).
        self.assertLessEqual(total, 30 + progress.SLACK + 0.01, f"credited {total}, {credited}")


class LessonCountTests(ProgressTestCase):
    """The studio counts the lessons a person watched the video in: a visit
    outside any lesson is not one of them."""

    def test_a_visit_outside_a_lesson_is_not_counted_as_a_lesson(self):
        from . import views

        _session, ana = self.person()
        progress.report(ana, self.media, 0, 10, 10, now=self.at(10))  # outside any lesson
        progress.report(ana, self.media, 0, 10, 10, now=self.at(100), context=LessonTests.LESSON_A)
        rows = views._people_lines(self.media)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["lessons"], 1)
