"""A school's page transmits its live from the browser (contract, section 6).

The school's token says so with the claim ``broadcast``: the session that token opens
may then start, feed and end the live of that token from the page, for as long as the
token runs. The right stays in that session: other sessions of the same person (a
viewer's, say) neither give it nor take it away.
Everything else is refused: no session (401), no right or a right that ran out
(403), another school's live or another class's (404), a live that has ended (409),
a second stream on the server (409). The studio's own casts keep their cookie and
CSRF token, and are not refused by that limit.
"""
import os
import shutil
import tempfile
import time
from datetime import datetime
from datetime import timezone as dt_timezone
from pathlib import Path
from unittest import mock

from django.test import Client, override_settings
from django.urls import reverse

from apps.live import relay, views
from apps.live.models import Live

from . import sessions, tokens
from .models import ExternalIdentity, Integration
from .tests import SITE, IntegrationTestCase, make_user

CHUNK = "application/octet-stream"


class ClaimTests(IntegrationTestCase):
    def test_the_claim_gives_the_right_until_the_token_expires(self):
        exp = int(time.time()) + 300
        person = tokens.verify(self.token(broadcast=True, exp=exp, groups=["ev-x"]))
        self.assertEqual(person.broadcast_until, datetime.fromtimestamp(exp, tz=dt_timezone.utc))

    def test_an_absent_or_false_claim_gives_no_right(self):
        self.assertIsNone(tokens.verify(self.token()).broadcast_until)
        self.assertIsNone(tokens.verify(self.token(broadcast=False)).broadcast_until)

    def test_a_claim_that_is_not_a_boolean_is_refused(self):
        now = int(time.time())
        for bad in ("yes", 1, [], {"on": True}):
            with self.subTest(claim=bad):
                with self.assertRaises(tokens.TokenError) as caught:
                    tokens.verify(self.token(broadcast=bad))
                self.assertIn("broadcast", str(caught.exception))
        # null is not an absent claim either: it is not a boolean.
        null = tokens.sign({"sub": "42", "name": "Ana", "iat": now, "exp": now + 300, "broadcast": None},
                           self.integration)
        with self.assertRaises(tokens.TokenError):
            tokens.verify(null)

    def test_the_right_lasts_at_most_ten_minutes(self):
        now = int(time.time())
        with self.assertRaises(tokens.TokenError) as caught:
            tokens.verify(self.token(broadcast=True, exp=now + 3600))
        self.assertIn("ten minutes", str(caught.exception))
        # Without the claim the token may be as long as any person's may be.
        self.assertIsNone(tokens.verify(self.token(exp=now + 3600)).broadcast_until)


class SessionRightTests(IntegrationTestCase):
    def test_the_right_rides_in_the_session_of_its_token(self):
        exp = int(time.time()) + 300
        transmit = self.session(broadcast=True, exp=exp, groups=["ev-x"])
        self.assertEqual(sessions.load_full(transmit)[3], (float(exp), ["ev-x"]))
        # A session from a token without the claim holds no right.
        self.assertIsNone(sessions.load_full(self.session(groups=["ev-x"]))[3])

    def test_another_session_of_the_same_person_does_not_take_the_right(self):
        exp = int(time.time()) + 300
        transmit = self.session(broadcast=True, exp=exp, groups=["ev-x"])
        viewer = self.session(groups=["ev-x"])  # the same person, watching in another tab
        self.assertEqual(sessions.load_full(transmit)[3], (float(exp), ["ev-x"]))
        self.assertIsNone(sessions.load_full(viewer)[3])

    def test_the_person_keeps_no_right_of_their_own(self):
        self.assertFalse(hasattr(ExternalIdentity, "broadcast_until"))


def _starting(folder, target, cwd=None, height=720):
    """What the relay does when it starts: the status says so at once."""
    relay.write_status(folder, "starting")


def later(seconds):
    """Run the code inside as if ``seconds`` had passed: the session's clock."""
    return mock.patch("apps.integrations.sessions.time.time", return_value=time.time() + seconds)


@override_settings(LIVE_HOOK_SECRET="hook-secret", LIVE_CONTROL_URL="",
                   LIVE_RTMP_INTERNAL_URL="rtmp://ingest.internal:1935/live")
class TransmitTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="akon-transmit-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        dirs = override_settings(LIVE_BROWSER_DIR=str(self.root))
        dirs.enable()
        self.addCleanup(dirs.disable)
        Live.objects.filter(pk=self.live.pk).update(status=Live.Status.SCHEDULED, publishing=False, groups="ev-x")
        self.live.refresh_from_db()
        patcher = mock.patch("apps.live.relay.start", side_effect=_starting)
        self.relay_start = patcher.start()
        self.addCleanup(patcher.stop)

    def transmitter(self, **claims):
        """The session of a page whose school signed the person in with the right to transmit."""
        claims.setdefault("broadcast", True)
        claims.setdefault("groups", ["ev-x"])
        return self.session(**claims)

    def bearer(self, session):
        return {"Authorization": f"Bearer {session}"}

    def start(self, session=None, live=None):
        url = reverse("integrations:live_transmit_start", args=[(live or self.live).uid])
        return self.client.post(url, {}, headers=self.bearer(session) if session else {})

    def end(self, session=None):
        url = reverse("integrations:live_transmit_end", args=[self.live.uid])
        return self.client.post(url, {}, headers=self.bearer(session) if session else {})

    def post_chunk(self, url, session, data=b"chunk"):
        return self.client.post(url, data, content_type=CHUNK, headers=self.bearer(session))

    def running_elsewhere(self, ended=False):
        """A stream from a browser already on air, for another live on this server."""
        other = Live.objects.create(owner=self.owner, title="Outra aula", groups="ev-q")
        folder = self.root / other.playback_id / "0123456789abcdef"
        folder.mkdir(parents=True)
        relay.write_status(folder, "running")
        if ended:
            (folder / "end").touch()
        return folder


class RightTests(TransmitTestCase):
    def context(self, session):
        identity, context, player, broadcast = sessions.load_full(session)
        return sessions.EmbedContext(self.integration, identity, context, player, broadcast)

    def test_the_right_covers_the_live_of_the_token_while_it_runs(self):
        self.assertTrue(self.context(self.transmitter()).broadcasts(self.live))

    def test_no_right_without_the_claim(self):
        self.assertFalse(self.context(self.session(groups=["ev-x"])).broadcasts(self.live))

    def test_the_right_runs_out_with_the_token(self):
        embed = self.context(self.transmitter())
        self.assertTrue(embed.broadcasts(self.live))
        with later(700):
            self.assertFalse(embed.broadcasts(self.live))

    def test_the_right_is_for_the_live_the_token_names(self):
        session = self.transmitter()
        Live.objects.filter(pk=self.live.pk).update(groups="ev-y")
        self.live.refresh_from_db()
        self.assertFalse(self.context(session).broadcasts(self.live))
        # A live for everyone is not one a token names.
        Live.objects.filter(pk=self.live.pk).update(groups="")
        self.live.refresh_from_db()
        self.assertFalse(self.context(session).broadcasts(self.live))

    def test_another_schools_live_is_not_broadcast(self):
        other = make_user("outra@example.com")
        Integration.objects.create(owner=other, name="Outra escola", origins="https://outra.example.com")
        theirs = Live.objects.create(owner=other, title="Outra aula", groups="ev-x")
        self.assertFalse(self.context(self.transmitter()).broadcasts(theirs))


class TransmitApiTests(TransmitTestCase):
    def test_no_session_is_401(self):
        response = self.start()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "session")
        self.relay_start.assert_not_called()

    def test_the_studio_cookie_does_not_open_the_school_routes(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.start().status_code, 401)
        self.relay_start.assert_not_called()

    def test_a_session_without_the_right_is_403(self):
        response = self.start(self.session(groups=["ev-x"]))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "broadcast")
        self.relay_start.assert_not_called()

    def test_another_schools_live_or_another_class_is_404(self):
        other = make_user("outra@example.com")
        Integration.objects.create(owner=other, name="Outra escola", origins="https://outra.example.com")
        theirs = Live.objects.create(owner=other, title="Outra aula", groups="ev-x")
        self.assertEqual(self.start(self.transmitter(), live=theirs).status_code, 404)
        Live.objects.filter(pk=self.live.pk).update(groups="ev-z")
        self.assertEqual(self.start(self.transmitter()).status_code, 404)
        self.relay_start.assert_not_called()

    def test_a_page_starts_feeds_stops_and_ends_the_live(self):
        session = self.transmitter()
        response = self.start(session)
        self.assertEqual(response.status_code, 201, response.content)
        payload = response.json()
        self.assertTrue(payload["chunk_url"].startswith(f"/embed/api/live/{self.live.uid}/transmitir/"))
        self.assertTrue(payload["stop_url"].startswith(f"/embed/api/live/{self.live.uid}/transmitir/"))
        folder, target = self.relay_start.call_args.args[:2]
        self.assertEqual(target, f"rtmp://ingest.internal:1935/live/{self.live.encoder_key}")

        chunk = self.post_chunk(payload["chunk_url"], session, b"first")
        self.assertEqual(chunk.status_code, 202)
        self.assertEqual((folder / "00000000.chunk").read_bytes(), b"first")

        self.assertEqual(self.client.post(payload["stop_url"], {}, headers=self.bearer(session)).status_code, 200)
        self.assertTrue((folder / "end").exists())

        again = self.start(session)
        self.assertEqual(again.status_code, 201)
        folder = Path(self.relay_start.call_args.args[0])
        self.assertEqual(self.end(session).json(), {"state": "ended"})
        self.live.refresh_from_db()
        self.assertEqual(self.live.status, Live.Status.ENDED)
        self.assertTrue((folder / "end").exists())  # the browser's stream stops with the live

        self.assertEqual(self.end(session).status_code, 409)
        self.assertEqual(self.end(session).json()["code"], "ended")
        self.assertEqual(self.start(session).status_code, 409)

    def test_a_right_that_runs_out_mid_stream_stops_the_chunks(self):
        session = self.transmitter()
        payload = self.start(session).json()
        with later(700):
            refused = self.post_chunk(payload["chunk_url"], session)
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["code"], "broadcast")

    def test_the_same_person_watching_in_another_tab_does_not_stop_the_stream(self):
        session = self.transmitter()
        payload = self.start(session).json()
        viewer = self.session(groups=["ev-x"])  # the viewer's session, without the claim
        self.assertEqual(self.post_chunk(payload["chunk_url"], session).status_code, 202)
        self.assertEqual(self.start(viewer).status_code, 403)  # the viewer may not transmit
        self.assertEqual(self.post_chunk(payload["chunk_url"], session, b"more").status_code, 202)

    def test_a_viewer_session_cannot_transmit(self):
        viewer = self.session(groups=["ev-x"])
        self.assertEqual(self.start(viewer).status_code, 403)
        self.relay_start.assert_not_called()
        # The same person's transmitting session still can.
        self.assertEqual(self.start(self.transmitter()).status_code, 201)

    def test_a_renewed_token_keeps_the_stream_going(self):
        first = self.transmitter()
        payload = self.start(first).json()
        renewed = self.transmitter()  # the school's page asked for a new token before the old ran out
        self.assertEqual(self.post_chunk(payload["chunk_url"], renewed).status_code, 202)
        self.assertEqual(self.post_chunk(payload["chunk_url"], first).status_code, 202)

    def test_an_encoder_already_connected_refuses_the_start(self):
        Live.objects.filter(pk=self.live.pk).update(status=Live.Status.LIVE, publishing=True)
        self.assertEqual(self.start(self.transmitter()).status_code, 409)
        self.relay_start.assert_not_called()

    def test_a_chunk_of_a_stream_that_was_stopped_is_refused(self):
        session = self.transmitter()
        payload = self.start(session).json()
        self.client.post(payload["stop_url"], {}, headers=self.bearer(session))
        self.assertEqual(self.post_chunk(payload["chunk_url"], session).status_code, 409)

    def test_only_posts_are_accepted(self):
        session = self.transmitter()
        url = reverse("integrations:live_transmit_start", args=[self.live.uid])
        self.assertEqual(self.client.get(url, headers=self.bearer(session)).status_code, 405)

    def test_the_server_limit_refuses_a_second_stream(self):
        self.running_elsewhere()
        response = self.start(self.transmitter())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "limit")
        self.relay_start.assert_not_called()

    def test_the_limit_is_a_setting(self):
        self.running_elsewhere()
        with override_settings(LIVE_BROWSER_MAX_STREAMS=2):
            self.assertEqual(self.start(self.transmitter()).status_code, 201)

    def test_streams_that_stopped_do_not_count(self):
        self.running_elsewhere(ended=True)
        self.assertEqual(self.start(self.transmitter()).status_code, 201)

    def test_the_studio_is_not_refused_by_the_limit(self):
        self.running_elsewhere()
        self.client.force_login(self.owner)
        Live.objects.filter(pk=self.live.pk).update(status=Live.Status.SCHEDULED, publishing=False)
        response = self.client.post(reverse("live:cast_start", args=[self.live.uid]))
        self.assertEqual(response.status_code, 201)

    def test_a_start_in_progress_holds_the_limit(self):
        lock = self.root / views.START_LOCK
        lock.touch()
        response = self.start(self.transmitter())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "limit")
        self.assertTrue(lock.exists())  # somebody else's start is not undone
        # A start that died holding the lock gives it up after a while.
        old = time.time() - views.START_LOCK_SECONDS - 5
        os.utime(lock, (old, old))
        self.assertEqual(self.start(self.transmitter()).status_code, 201)
        self.assertFalse(lock.exists())

    def test_the_studio_still_needs_its_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        Live.objects.filter(pk=self.live.pk).update(status=Live.Status.SCHEDULED, publishing=False)
        response = client.post(reverse("live:cast_start", args=[self.live.uid]))
        self.assertEqual(response.status_code, 403)
        self.relay_start.assert_not_called()

    def test_the_school_ends_the_live_only_for_its_own(self):
        other = make_user("outra@example.com")
        Integration.objects.create(owner=other, name="Outra escola", origins="https://outra.example.com")
        theirs = Live.objects.create(owner=other, title="Outra aula", groups="ev-x")
        url = reverse("integrations:live_transmit_end", args=[theirs.uid])
        self.assertEqual(self.client.post(url, {}, headers=self.bearer(self.transmitter())).status_code, 404)
        theirs.refresh_from_db()
        self.assertNotEqual(theirs.status, Live.Status.ENDED)


class PageTests(TransmitTestCase):
    def page(self, live=None, school=None, query=""):
        url = reverse("live:transmit", args=[(live or self.live).uid])
        key = self.integration.key if school is None else school
        return self.client.get(f"{url}?school={key}{query}")

    def test_the_page_is_framed_by_the_school_and_may_use_the_devices(self):
        response = self.page()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Permissions-Policy"], views.TRANSMIT_PERMISSIONS)
        self.assertIn("frame-ancestors", response["Content-Security-Policy"])
        self.assertIn("https://escola.example.com", response["Content-Security-Policy"])
        self.assertContains(response, 'data-cast-transport="bearer"')
        self.assertContains(response, 'data-transmit')
        self.assertContains(response, reverse("integrations:live_transmit_start", args=[self.live.uid]))
        # The page is open to whoever has the key and the address: the live's title stays out of it.
        self.assertNotContains(response, self.live.title)

    def test_the_devices_are_not_granted_to_other_pages(self):
        url = reverse("live:embed", args=[self.live.uid])
        response = self.client.get(f"{url}?school={self.integration.key}")
        self.assertNotIn("Permissions-Policy", response)

    def test_another_schools_live_or_no_school_is_missing(self):
        other = make_user("outra@example.com")
        Integration.objects.create(owner=other, name="Outra escola", origins="https://outra.example.com")
        theirs = Live.objects.create(owner=other, title="Outra aula", groups="ev-x")
        self.assertEqual(self.page(live=theirs).status_code, 404)
        self.assertEqual(self.page(school="").status_code, 404)
        self.assertEqual(self.page(school="nenhuma").status_code, 404)

    def test_the_page_speaks_the_language_the_frame_asked_for(self):
        response = self.page(query="&lang=en")
        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, "jsi18n/?lang=en")
